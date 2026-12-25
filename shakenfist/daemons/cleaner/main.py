import errno
import os
import pathlib
import time

import schedule
from shakenfist_utilities import logs  # noreorder

from shakenfist import exceptions
from shakenfist import instance
from shakenfist import mariadb
from shakenfist import node
from shakenfist.blob import Blob
from shakenfist.blob import observe_local_blobs
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import get_object_class
from shakenfist.constants import NoSuchObject
from shakenfist.daemons.cleaner import scheduled_tasks
from shakenfist.daemons import daemon
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.operations import baseclusteroperation as bco_schema
from shakenfist.schema.operations import node_blob_op as nbo_schema
from shakenfist.util import caller_identity
from shakenfist.util import exceptions as util_exceptions
from shakenfist.util import general as util_general
from shakenfist.util import storage as util_storage


LOG, _ = logs.setup(__name__)


# How long to wait before asking for a blob to be fetched back again,
# doubling from the first value up to the second. The first request is
# made the moment the gap is found; only the repeats are spaced out, so
# a blob which can be fetched is fetched as promptly as before and a
# blob which cannot costs one attempt an hour instead of one every five
# minutes. The initial value is the find_missing_blobs cadence, so the
# first repeat is the next pass.
REFETCH_RETRY_INITIAL = 300
REFETCH_RETRY_MAX = 3600

# How many rebuild requests a blob's transcode gets before the gap is
# reported as unrepaired rather than requested. On the backoff the repair
# is asked for under, this is a few hours: long enough that a slow convert
# is not called a failure, short enough that a node which cannot convert
# says so the same day.
CACHE_REPAIR_ESCALATE_AFTER = 5


def _observe_local_blobs_if_in_service():
    """Record this node's blob locations, unless the node is out of service.

    What sf-cluster does with an inactive node's locations differs by state:
    a deleted node's are dropped on every maintenance pass, so re-recording
    them would only fight that; an errored node's are dropped once per error
    episode, and only when the diagnosis names blobs, so re-recording would
    resurrect what the cascade removed; a missing node's are not dropped at
    all. The gate covers all three because maintain_blobs counts every
    recorded location toward the replication delta whatever state the node is
    in (Blob.request_replication() filters by state, maintain_blobs does not).

    A node which cannot be read, such as one not yet registered on first
    boot, is treated as in service: it must record the blobs on its disk, a
    wrongly suppressed pass is silent, and a wrongly run one costs a fight
    sf-cluster wins on its next pass. A failed read of the state itself
    raises, losing this pass to _resilient_job; the next one is five minutes
    away.
    """
    n = node.Node.from_db(config.NODE_NAME, suppress_failure_audit=True)
    if n and n.state.value in node.Node.INACTIVE_STATES:
        return 0
    return observe_local_blobs()


def _resilient_job(task, job_func, *args):
    """Wrap a scheduled task so a failure cannot starve the scheduler.

    ``task`` names the pass in database_requests_total, so that a
    scheduled task's database load is separable from the rest of the
    cleaner's (issue 4399). It is a literal rather than
    job_func.__name__ because the server counts only a name in
    caller_identity.KNOWN_TASKS, and a rename must fail the test which
    pins the two together rather than silently lose the label.

    schedule.Job.run() only sets last_run and reschedules after job_func
    returns, so a job which raises is left permanently overdue: it sorts
    first in run_pending() and its exception aborts the tick before any
    other due job runs, killing every scheduled task forever (github
    issue 3490). Catching here means a failing task is logged and all
    jobs always reschedule.
    """
    def wrapper():
        try:
            with caller_identity.caller_task(task):
                job_func(*args)
        except Exception as e:
            util_exceptions.ignore_exception(
                f'cleaner scheduled task {job_func.__name__}', e)
    return wrapper


def _blob_op_pending_on_node(blob_uuid, node_uuid):
    """Whether an outstanding cluster operation on this blob targets a node.

    The same best effort lookup the cluster daemon's checksum scheduler
    uses to avoid duplicate work: an operation can be hard deleted
    between reading its target row and reading the operation itself, and
    an absent operation is correctly not a pending one.

    An unreadable list is not an empty one, so a failed read answers
    "busy" rather than "idle". The cost of being wrong that way is one
    pass of delay; the cost of the other way is a second transfer of the
    same blob.
    """
    try:
        targets = mariadb.get_cluster_operation_targets_for_object(
            ObjectType.BLOB, str(blob_uuid), pending_only=True,
            raise_on_error=True)
    except exceptions.DatabaseUnavailable:
        return True

    for target in targets:
        try:
            op_class = get_object_class(target.operation_type)
        except NoSuchObject:
            # An operation type this version of the code does not know
            # cannot be read, and an unreadable row is not evidence of
            # work under way on this node. That is the same reading this
            # function already gives an operation which has been hard
            # deleted. Letting the raise out instead would defer the blob
            # to the next pass, and to every pass after it for as long as
            # the target row existed, with no re-fetch and no loss report
            # -- an indefinite stall visible only as an ignored
            # exception.
            continue

        op = op_class.from_db(
            target.operation_uuid, suppress_failure_audit=True)
        if not op or not op.is_outstanding():
            continue
        if str(getattr(op, 'node_uuid', '')) == node_uuid:
            return True
    return False


class Monitor(daemon.Daemon):
    def __init__(self, name):
        super().__init__(name)

        # Blobs this daemon has already written an event about. The error
        # and warning logs repeat every pass because they are the loud
        # channel, but an event is durable, so each is written once per
        # discovery rather than 288 times a day for as long as the gap
        # lasts. _reported_unfetchable_blobs maps a blob to which
        # conclusion was reported about it, not merely that one was, so a
        # blob which moves between the two -- a deleted blob with peer
        # copies whose last peer then loses it -- is reported again. All
        # three memos here are pruned to the blobs this node's instances
        # still need at the end of every pass, so a blob which is
        # restored, hard deleted or no longer used by anything here does
        # not stay for the life of the process.
        self._reported_unfetchable_blobs = {}
        self._requested_refetch_blobs = set()

        # Blob uuid to (earliest next request, the interval which
        # produced it). A re-fetch request has to repeat, because an
        # operation which terminated without fetching anything leaves the
        # gap open, but a blob whose only remaining copies are on
        # unreachable nodes fails every attempt immediately -- so asking
        # once a pass forever is 288 operations and several hundred blob
        # events a day, per blob, which is the flooding the memo above
        # exists to prevent arriving by another route.
        self._refetch_backoff = {}

        # The same shape for image cache repairs: a blob whose store copy
        # is here but whose transcode is not is repaired by an operation
        # which transcodes it, and that takes long enough that asking every
        # pass would start a second conversion of the same blob while the
        # first is still running. _requested_cache_repairs is the event
        # memo, so an operator hears about the gap once.
        self._requested_cache_repairs = set()
        self._cache_repair_backoff = {}
        # How many times a rebuild has been asked for, and whether the gap
        # has been reported as one this node cannot close. A repair which
        # cannot succeed -- no disk space, a blob whose backing reference
        # does not resolve -- would otherwise retry for ever having said
        # only that a rebuild was requested.
        self._cache_repair_attempts = {}
        self._reported_unrepaired_cache = set()

        # The blob store and the image cache, provisioned once and reported
        # once per change rather than once per pass (issue 5285).
        self._storage_directories = util_storage.StorageDirectories()

    def _maintain_blobs(self):
        # Find orphaned and deleted blobs still on disk
        blob_path = os.path.join(config.STORAGE_PATH, 'blobs')
        cache_path = os.path.join(config.STORAGE_PATH, 'image_cache')

        # Either path is created if it is merely absent, and anything else
        # about either abandons the pass. A blob store which cannot be
        # stat'ed cannot be enumerated either, and the sweep below unlinks
        # every file it does not find in the active list -- so "I could not
        # look" must never be allowed to become "there was nothing there",
        # exactly as for the unreadable active list below. Both paths are
        # asked before the test, so a second broken path is reported rather
        # than hidden by the first. Before issue 5285 the os.makedirs()
        # which created these raised FileExistsError on a dead mount, out of
        # _maintain_blobs() and out of the daemon, so a dead blob store
        # crash-looped sf-cleaner and was reported as a traceback about
        # makedirs.
        blobs_usable = self._storage_directories.ensure(blob_path)
        cache_usable = self._storage_directories.ensure(cache_path)
        if not (blobs_usable and cache_usable):
            return

        # This list is used below as a complement set: any blob file on
        # disk whose uuid is absent from it is deleted. That makes an
        # unreadable list actively dangerous rather than merely
        # unhelpful, so skip the pass entirely -- the blobs are still
        # there next time round, and a delayed sweep costs nothing that
        # a wrongly emptied blob store does not cost far more of.
        #
        # It is a set for the same reason: the membership test below runs
        # once per file in the blob store, and the reply that motivated
        # #3638 held on the order of 10^5 uuids.
        #
        # Returning here abandons the whole pass, including the
        # transcoded-image-cache sweep further down which does not itself
        # need the active list. That is deliberate: the cache sweep
        # deletes an entry when Blob.from_db() comes back falsy, which
        # during a database outage would be a second, smaller version of
        # the same complement-set hazard. The `if not n: return` below
        # already skips it for the same reason.
        #
        # Unlike the cluster daemon's sweeps this skip has no metric, so
        # a persistently failing read shows up only in this log line and
        # as disk that stops being reclaimed. sf-cleaner exports no
        # Prometheus endpoint at all today, so giving it one is its own
        # change rather than a rider on this fix -- see the future work
        # section of docs/plans/PLAN-grpc-bounded-replies.md.
        try:
            active_blob_uuids = set(mariadb.get_active_blob_uuids())
        except exceptions.DatabaseUnavailable as e:
            LOG.with_fields({'error': str(e)}).warning(
                'Could not read the active blob list, skipping blob '
                'maintenance this pass')
            return

        n = node.Node.from_db(config.NODE_NAME, suppress_failure_audit=True)
        if not n:
            # We have not started up enough yet to exist in the database.
            # That's an expected startup race, not an error, so the lookup
            # failure audit is suppressed above.
            return

        # The second operand of the deletion decision below, and it needs
        # exactly the same protection as the first: the test is an OR, so
        # an empty answer from either list unlinks the whole blob store.
        # Node.blobs is not used here because it routes through the
        # tolerant get_references_from(), which cannot tell a node with no
        # blobs from a read that did not happen.
        try:
            all_node_blobs = set(mariadb.get_node_blob_uuids(n.fqdn))
        except exceptions.DatabaseUnavailable as e:
            LOG.with_fields({'error': str(e)}).warning(
                'Could not read this node\'s blob locations, skipping blob '
                'maintenance this pass')
            return

        try:
            p = pathlib.Path(blob_path)
            for entpath in p.glob('**/*'):
                self.pet_watchdog()

                entpath = str(entpath)
                if not os.path.isfile(entpath):
                    continue

                # Blob files are named for their UUID, with a .partial
                # suffix during transfer. Anything else in the store
                # (_version markers, the resource health _heartbeat
                # sentinel) is not ours to garbage collect.
                blob_uuid = entpath.split('/')[-1].replace('.partial', '')
                if not util_general.valid_uuid4(blob_uuid):
                    continue

                st = os.stat(entpath)

                # If we've had this file for more than two cleaner delays...
                if time.time() - st.st_mtime > config.CLEANER_DELAY * 2:
                    log = LOG.with_fields({'blob_uuid': blob_uuid})
                    if entpath.endswith('.partial'):
                        # ... and its a stale partial transfer
                        log.warning(
                            'Deleting stale partial transfer')
                        os.unlink(entpath)

                    else:
                        if (blob_uuid not in active_blob_uuids
                                or blob_uuid not in all_node_blobs):
                            log.debug(
                                'Removing deleted blob from disk')
                            os.unlink(entpath)
                            cached = util_general.file_permutation_exists(
                                os.path.join(cache_path, blob_uuid),
                                ['iso', 'qcow2'])
                            if cached:
                                os.unlink(cached)

                        entdir = os.path.dirname(entpath)
                        if len(os.listdir(entdir)) == 0:
                            LOG.with_fields({'path': entpath}).debug(
                                'Removing now empty directory')
                            os.rmdir(entdir)
        except FileNotFoundError:
            ...

        # Find transcoded blobs in the image cache which are no longer in use
        for ent in os.listdir(cache_path):
            self.pet_watchdog()
            entpath = os.path.join(cache_path, ent)

            # Image cache entries are named for the UUID of their source
            # blob plus a format extension; skip anything else, such as
            # the resource health _heartbeat sentinel. This filter must
            # come before the broken symlink check so a dangling
            # non-object entry is skipped, not deleted.
            blob_uuid = ent.split('.')[0]
            if not util_general.valid_uuid4(blob_uuid):
                continue

            log = LOG.with_fields({'blob_uuid': blob_uuid, 'cache_entry': ent})
            # Broken symlinks will report an error here that we have to catch
            try:
                st = os.stat(entpath)
            except OSError as e:
                if e.errno == errno.ENOENT:
                    log.warning('Deleting broken symlinked image cache entry')
                    try:
                        os.unlink(entpath)
                    except FileNotFoundError:
                        # The entry vanished between listdir and here.
                        pass
                    continue
                else:
                    raise e

            # If we haven't seen this file in use for more than two cleaner delays...
            if time.time() - st.st_mtime > config.CLEANER_DELAY * 2:
                if (ent.endswith('.partial')
                        and ('.qcow2.' in ent or '.iso.' in ent)):
                    # Only the names ensure_image_cache() writes, which are
                    # <uuid>.qcow2.<pid>-<uuid4>.partial. util_image.snapshot()
                    # also leaves a working file in this directory, as
                    # <uuid>.partial, and moving it to the blob store does
                    # not refresh its mtime, so matching on the suffix alone
                    # would reclaim a live snapshot's file. A conversion
                    # still running is not at risk either way: qemu-img
                    # keeps the mtime current.
                    log.warning(
                        'Deleting stale partial image cache entry')
                    os.unlink(entpath)
                    continue

                b = Blob.from_db(blob_uuid)
                if not b:
                    log.warning('Deleting orphaned image cache entry')
                    os.unlink(entpath)
                    continue

                this_node = len(instance.instance_usage_for_blob_uuid(
                    b.uuid, node=config.NODE_UUID))
                log.with_fields({'this_node': this_node}).info(
                    'Blob users on this node')
                if this_node == 0:
                    log.warning('Deleting unused image cache entry')
                    os.unlink(entpath)
                else:
                    # Record that this file is in use for the benefit of
                    # the above time check.
                    pathlib.Path(entpath).touch(exist_ok=True)

    def _find_missing_blobs(self):
        # Find blobs which should be on this node but are not.
        n = node.Node.from_db(config.NODE_NAME, suppress_failure_audit=True)
        if not n:
            # Not in the database yet, or removed from the cluster. Either
            # way there is nothing to check and it isn't an error.
            return

        for blob_uuid in n.blobs:
            self.pet_watchdog()
            if not os.path.exists(Blob.filepath(blob_uuid)):
                # The location is wrong either way: the file is not here,
                # and that was settled above with no database involved.
                # The blob read decides only which of the two things has
                # happened and therefore what to say about it, which is
                # why a read that cannot tell an absent blob from an
                # unreadable one is tolerable here -- both arms remove
                # the same row.
                b = Blob.from_db(blob_uuid, suppress_failure_audit=True)
                if b:
                    LOG.with_fields({
                        'blob': blob_uuid}).warning('Blob missing from node')
                    b.drop_node_location(config.NODE_NAME)
                else:
                    # A location whose blob has been hard deleted. Nothing
                    # else collects it: remove_all_references_from() in the
                    # delete path removes only the references the blob
                    # holds, and before issue 5431 the hard delete removed
                    # none of those which name it -- so this location
                    # survived, and every pass of this loop read the
                    # missing blob again for ever.
                    LOG.with_fields({'blob': blob_uuid}).warning(
                        'Dropping the location of a deleted blob')
                    Blob.remove_location_reference(
                        config.NODE_NAME, blob_uuid)

        self._recover_blobs_instances_need(n)

    def _recover_blobs_instances_need(self, n):
        """Ask for a copy of every blob an instance here needs and this node lacks.

        The loop above makes the database honest about what this node
        holds, and that is all it does. It is also the moment a blob loss
        becomes final, twice over: dropping the last location leaves
        nothing to replicate from, and dropping *this* location takes the
        blob out of n.blobs, so the honest answer is the last thing ever
        said about it.

        So this asks the other question, which nothing asked: which blobs
        do the instances on this node need? That question survives the
        location being dropped, and it is the one with an answer worth
        acting on. docs/operator_guide/artifacts.md, under "When a blob
        goes missing from a node", is the single account of how that gap
        opens on a running cluster and of what each answer means for an
        operator (issue 5273).

        A copy which still exists on another node is re-fetched through
        an ordinary node blob operation rather than transferred inline,
        because a cleaner pass must not block on a multi-gigabyte
        transfer. A copy which exists nowhere, and a copy which exists but
        is in a state nothing will replicate, are reported against the
        node, the blob and every local instance which needs it -- as two
        separate conclusions, because only the first is data loss -- at
        error: a warning here is indistinguishable from the hundreds of
        benign cleaner warnings around it, and an operator who finds out
        at the next reboot finds out too late to do anything.

        What this restores is the blob store copy, which is not by itself
        what an instance boots from: the backing chain points at the
        transcode of the blob in image_cache, and _maintain_blobs()
        removes both together, so a lost disk takes both. Fetching the
        blob back does not rebuild the transcode, so the pass which finds
        the blob present asks for that as well
        (_maybe_repair_image_cache()), which is why the queues daemon's
        restore reports those two halves separately rather than promising
        a start (issue 5279).

        One instance walk per pass rather than one per blob, because
        instance_blob_usage() reads every healthy instance on this node
        and each of its disks' dependency chains (issues 3502 and 3876).

        Nothing here deletes anything, so a partial read can only
        under-act. A failed one is still skipped rather than acted on: the
        answer to "which instances are here" decides whether a blob is
        worth fetching, and an unreadable answer is not a node with no
        instances.
        """
        node_uuid = str(n.uuid)
        try:
            usage = instance.instance_blob_usage(node=node_uuid)
        except exceptions.DatabaseUnavailable as e:
            LOG.with_fields({'error': str(e)}).warning(
                'Could not read which blobs this node\'s instances need, '
                'skipping blob recovery this pass')
            return

        for blob_uuid, users in usage.items():
            self.pet_watchdog()
            try:
                self._recover_one_needed_blob(n, node_uuid, blob_uuid, users)
            except exceptions.DatabaseUnavailable as e:
                # One unreadable blob does not abandon the rest, and in
                # particular does not become a "no copy remains" report:
                # that is the one conclusion here which must never be
                # drawn from a read that did not happen.
                LOG.with_fields({'blob_uuid': blob_uuid, 'error': str(e)}).warning(
                    'Could not decide whether a blob needs fetching back, '
                    'deferring it to the next pass')
            except Exception as e:
                # Anything else -- a blob uuid the operation schema
                # rejects, an eventlog write which fails -- is one blob's
                # problem, not the pass's. Letting it out of here aborts
                # the remaining blobs and then the daemon, because
                # _run_inner()'s caller does not catch it either.
                util_exceptions.ignore_exception(
                    'cleaner blob recovery', e)

        # The memos only ever hold blobs this node's instances need, so
        # a blob which is restored, hard deleted or no longer used by
        # anything here is forgotten rather than carried for the life of
        # the daemon.
        needed = set(usage)
        self._reported_unfetchable_blobs = {
            blob_uuid: reported
            for blob_uuid, reported in self._reported_unfetchable_blobs.items()
            if blob_uuid in needed}
        self._requested_refetch_blobs &= needed
        self._refetch_backoff = {
            blob_uuid: backoff
            for blob_uuid, backoff in self._refetch_backoff.items()
            if blob_uuid in needed}
        self._requested_cache_repairs &= needed
        self._cache_repair_backoff = {
            blob_uuid: backoff
            for blob_uuid, backoff in self._cache_repair_backoff.items()
            if blob_uuid in needed}
        self._reported_unrepaired_cache &= needed
        self._cache_repair_attempts = {
            blob_uuid: attempts
            for blob_uuid, attempts in self._cache_repair_attempts.items()
            if blob_uuid in needed}

    def _forget_blob(self, blob_uuid):
        """This blob is here or on its way, so start its memos over.

        A blob which is lost, restored by an operator and lost again is
        two discoveries and should be reported twice; the memos only
        suppress the repeats within one gap. The backoff is reset for the
        same reason: a blob which arrived and went missing again is a new
        gap, and asking for it back should not wait out the interval the
        previous gap had reached.
        """
        self._reported_unfetchable_blobs.pop(blob_uuid, None)
        self._requested_refetch_blobs.discard(blob_uuid)
        self._refetch_backoff.pop(blob_uuid, None)
        # The cache repair memos are deliberately not cleared here: this
        # method is about the blob store copy arriving, and a blob which
        # arrives with its transcode still missing is a gap that continues.
        # _maybe_repair_image_cache() clears them when the entry is there.

    def _maybe_repair_image_cache(self, node_uuid, blob_uuid, users):
        """Rebuild the transcode of a blob whose store copy is here.

        The other half of issue 5279. An instance's disks chain to the
        transcode in the image cache, not to the blob store copy, so a node
        which lost only the transcode has a blob that looks present and an
        instance that still cannot start. Nothing else repairs it: the
        fetch path writes the transcode only while creating an instance,
        and a restored instance does not re-run the block device
        configuration which would ask for it.

        Two other paths can also fetch a lost blob back before this pass
        sees it missing -- the cluster maintainer's under-replication
        sweep and Blob.ensure_local()'s own request -- and both enqueue
        only ensure_local, so waiting for the blob to be missing would
        miss exactly the case where the fetch already happened.
        """
        cache_dir = os.path.join(config.STORAGE_PATH, 'image_cache')
        if util_general.file_permutation_exists(
                os.path.join(cache_dir, str(blob_uuid)), ['iso', 'qcow2']):
            self._requested_cache_repairs.discard(blob_uuid)
            self._cache_repair_backoff.pop(blob_uuid, None)
            self._cache_repair_attempts.pop(blob_uuid, None)
            self._reported_unrepaired_cache.discard(blob_uuid)
            return

        # The same guard the re-fetch branch uses: two of the branches of
        # ensure_image_cache() leave nothing at the entry's name for far
        # longer than the first backoff interval, so without this a pass can
        # ask for a second repair while the first is still running and two
        # of them can write the same path at once.
        if _blob_op_pending_on_node(blob_uuid, node_uuid):
            return

        # The same state check the re-fetch branch makes, for the same
        # reason: a blob which is deleted or errored is one ensure_local()
        # refuses, and instance_blob_usage() reads uuids off disk
        # specifications which can name a blob that has since been deleted,
        # so without this a deleted blob whose file is still on disk buys a
        # conversion of several gigabytes whose output the next sweep
        # unlinks as an orphan.
        b = Blob.from_db(blob_uuid, suppress_failure_audit=True)
        if not b or b.state.value != Blob.STATE_CREATED:
            return

        now = time.time()
        backoff = self._cache_repair_backoff.get(blob_uuid)
        if backoff:
            next_attempt, interval = backoff
            if now < next_attempt:
                return
            interval = min(interval * 2, REFETCH_RETRY_MAX)
        else:
            interval = REFETCH_RETRY_INITIAL
        self._cache_repair_backoff[blob_uuid] = (now + interval, interval)

        log_ctx = LOG.with_fields({'blob_uuid': blob_uuid, 'instances': users})
        log_ctx.warning(
            'Rebuilding the image cache transcode of a blob instances on '
            'this node need')

        # The event does not repeat, for the same reason the loss report
        # does not: it is durable, and one fact repeated for as long as the
        # gap lasts is the eventlog flooding the memo exists to prevent.
        # The memo is set only once the event is actually written, so a read
        # which failed does not silence the gap for ever.
        if blob_uuid not in self._requested_cache_repairs:
            b.add_event(
                EVENT_TYPE_AUDIT,
                'image cache transcode missing for a blob instances on '
                'this node boot from, rebuild requested')
            self._requested_cache_repairs.add(blob_uuid)

        nbo_schema.create_and_enqueue(
            node_uuid, blob_uuid,
            [nbo_schema.model_tasks.ensure_image_cache],
            bco_schema.PRIORITY.background_high_io)

        # A repair which keeps failing is the case the operator guide's
        # manual recipe is for, so it is reported once as unrepaired rather
        # than retried silently for ever.
        attempts = self._cache_repair_attempts.get(blob_uuid, 0) + 1
        self._cache_repair_attempts[blob_uuid] = attempts
        if (attempts >= CACHE_REPAIR_ESCALATE_AFTER
                and blob_uuid not in self._reported_unrepaired_cache):
            self._reported_unrepaired_cache.add(blob_uuid)
            log_ctx.error(
                'Could not rebuild the image cache transcode of a blob '
                'instances on this node need after %d attempts'
                % attempts)
            b.add_event(
                EVENT_TYPE_AUDIT,
                'image cache transcode of a blob instances on this node boot '
                'from could not be rebuilt after %d attempts, an operator is '
                'needed' % attempts)

    def _recover_one_needed_blob(self, n, node_uuid, blob_uuid, users):
        """Fetch back one blob this node's instances need, or report it lost."""
        blob_path = Blob.filepath(blob_uuid)
        if os.path.exists(blob_path):
            self._forget_blob(blob_uuid)
            self._maybe_repair_image_cache(node_uuid, blob_uuid, users)
            return

        # A transfer which is under way writes to <uuid>.partial and only
        # renames it into place at the end, so the final path being absent
        # is also what an arriving blob looks like. ensure_local() reads
        # the same sentinel to tell an arriving copy from a stale one, and
        # not every transfer is a cluster operation this node can see --
        # an image fetch during instance creation is inline -- so the
        # pending operation lookup below would not cover this case.
        if os.path.exists(blob_path + '.partial'):
            self._forget_blob(blob_uuid)
            return

        log_ctx = LOG.with_fields({'blob_uuid': blob_uuid, 'instances': users})
        b = Blob.from_db(blob_uuid, suppress_failure_audit=True)

        # A blob which has not finished being registered is arriving, not
        # lost: instance_blob_usage() reads the uuid off an instance's
        # disk specification, which can name a blob -- a snapshot still in
        # flight, say -- before any copy of it exists anywhere. Reporting
        # that as permanent data loss would put a durable and false "your
        # instance cannot start" in a tenant's eventlog.
        if b and b.state.value in (Blob.STATE_INITIAL, Blob.STATE_CREATING):
            self._forget_blob(blob_uuid)
            return

        # locations raises rather than answering an empty list when the
        # read fails, so an empty one here really is no copies left. This
        # node's own entry is not a copy of anything: the loop above drops
        # it when the file is gone, but that loop reads n.blobs through
        # the tolerant get_references_from(), which answers an empty list
        # for a read which did not happen, so a stale self location can
        # reach here. Acting on one would enqueue a transfer from this
        # node to itself -- _attempt_transfer() filters its candidate
        # sources for inactive nodes, not for the local one -- and would
        # report a blob as fetchable which is not.
        peers = [loc for loc in b.locations if loc != n.fqdn] if b else []

        # The state is part of the same question: a blob which is deleted
        # or errored is one ensure_local() refuses to replicate, so
        # enqueueing for it would be an operation per pass which cannot do
        # anything.
        if peers and b.state.value == Blob.STATE_CREATED:
            self._reported_unfetchable_blobs.pop(blob_uuid, None)
            if _blob_op_pending_on_node(blob_uuid, node_uuid):
                return

            # The request has to repeat, because an operation which
            # terminated without fetching anything -- too little disk
            # space, say -- has to be made again or the gap never closes.
            # It repeats on a backoff rather than every pass, because the
            # other reason an operation terminates without fetching
            # anything is that every remaining copy is on a node which is
            # down, and that one does not get better by being asked 288
            # times a day.
            now = time.time()
            backoff = self._refetch_backoff.get(blob_uuid)
            if backoff:
                next_attempt, interval = backoff
                if now < next_attempt:
                    return
                interval = min(interval * 2, REFETCH_RETRY_MAX)
            else:
                interval = REFETCH_RETRY_INITIAL
            self._refetch_backoff[blob_uuid] = (now + interval, interval)

            log_ctx.warning('Re-fetching a blob instances on this node need')

            # The event does not repeat, for the same reason the loss
            # report does not: it is durable, and one fact repeated for as
            # long as the gap lasts is the eventlog flooding this memo
            # exists to prevent.
            if blob_uuid not in self._requested_refetch_blobs:
                self._requested_refetch_blobs.add(blob_uuid)
                b.add_event(
                    EVENT_TYPE_AUDIT,
                    'blob missing from a node whose instances need it, '
                    're-fetch requested')
            # Both halves of what the instance needs, in this order: the
            # blob store copy, then the image cache transcode its disks
            # actually chain to. Fetching only the first is what left the
            # instance unable to start after a loss (issue 5279).
            nbo_schema.create_and_enqueue(
                node_uuid, blob_uuid,
                [nbo_schema.model_tasks.ensure_local,
                 nbo_schema.model_tasks.ensure_image_cache],
                bco_schema.PRIORITY.background_high_io)
            return

        # Two conclusions, which need two different things from an
        # operator and must not be confused with each other. A blob with
        # copies left but a state which stops them being replicated is not
        # lost -- restoring the blob's state brings it back, and telling
        # an operator the data is gone would send them looking for backups
        # they do not need. Only an empty peer list is data loss.
        self._requested_refetch_blobs.discard(blob_uuid)
        if peers:
            reported = 'unreplicable'
            message = ('blob needed by an instance here is not in a '
                       'replicable state')
            extra = {'blob': blob_uuid, 'instances': users,
                     'state': b.state.value, 'locations': len(peers)}
            log_ctx = log_ctx.with_fields({
                'state': b.state.value, 'locations': len(peers)})
            log_message = ('A blob instances on this node need is not in a '
                           'replicable state')
        else:
            reported = 'lost'
            message = 'blob lost, no copy remains in the cluster'
            extra = {'blob': blob_uuid, 'instances': users}
            log_message = ('No copy remains of a blob instances on this node '
                           'need')

        # The log line goes out with the events, once per gap, rather than
        # ahead of the memo on every pass. A gap only an operator can close
        # lasts for as long as they take -- 36 hours and 860 ERRORs in
        # issue 5326 -- and a discovery repeated 288 times a day is buried
        # rather than reported. "Events and logs are different channels":
        # the eventlogs below are the durable record that the gap is open,
        # and this is the notice that it opened.
        if self._reported_unfetchable_blobs.get(blob_uuid) == reported:
            return
        self._reported_unfetchable_blobs[blob_uuid] = reported
        log_ctx.error(log_message)

        # The node's events are admin only, so they carry the detail. The
        # blob's are readable by any authenticated caller and the
        # instance's by its own namespace, so neither names a node or
        # another tenant's instance.
        n.add_event(EVENT_TYPE_AUDIT, message, extra=extra)
        if b:
            b.add_event(EVENT_TYPE_AUDIT, message)
        for instance_uuid in users:
            inst = instance.Instance.from_db(
                instance_uuid, suppress_failure_audit=True)
            if inst:
                inst.add_event(
                    EVENT_TYPE_AUDIT,
                    'instance cannot start until its backing blob is '
                    'restored', extra={'blob': blob_uuid})

    def _run_inner(self):
        schedule.every(1).minutes.do(_resilient_job(
            'update_power_states', scheduled_tasks.update_power_states,
            self.pet_watchdog))
        schedule.every(5).minutes.do(_resilient_job(
            'remove_stale_uploads',
            scheduled_tasks.remove_stale_uploads_for_this_node))
        schedule.every(5).minutes.do(_resilient_job(
            'observe_local_blobs', _observe_local_blobs_if_in_service))

        last_defer_message = 0

        last_missing_blob_check = 0
        last_libvirt_log_clean = 0

        # This is only used to attribute recorded operations to this node, and
        # the node record might not exist yet this early in startup. That's
        # expected, so don't audit the miss -- just retry once a pass until
        # the record shows up.
        n = node.Node.from_db(config.NODE_NAME, suppress_failure_audit=True)
        while daemon.check_abort_path(self.abort_path):
            self.wait_for_nodelock()

            if not n:
                n = node.Node.from_db(
                    config.NODE_NAME, suppress_failure_audit=True)

            if not self.cluster_stable():
                if time.time() - last_defer_message > 10:
                    LOG.info('Cluster not yet stable, deferring maintenance')
                    last_defer_message = time.time()
                self.idle(60)
                continue

            # Pet before the scheduled tasks below; they are not instrumented
            # with their own pets and run before _maintain_blobs's per-loop pets.
            self.pet_watchdog()
            try:
                with util_general.RecordedOperation(
                        'scheduled node operations', None, threshold=10):
                    schedule.run_pending()
            except Exception as e:
                util_exceptions.ignore_exception('node', e)

            with util_general.RecordedOperation('maintain blobs', n,
                                                threshold=1):
                with caller_identity.caller_task('maintain_blobs'):
                    self._maintain_blobs()

            if time.time() - last_missing_blob_check > 300:
                with util_general.RecordedOperation('find missing blobs', n,
                                                    threshold=1):
                    with caller_identity.caller_task('find_missing_blobs'):
                        self._find_missing_blobs()
                    last_missing_blob_check = time.time()

            # Cleanup libvirt logs, but less frequently
            if time.time() - last_libvirt_log_clean > 1800:
                with util_general.RecordedOperation('libvirt log cleanup', n,
                                                    threshold=1):
                    with caller_identity.caller_task('libvirt_log_cleanup'):
                        scheduled_tasks.clear_old_libvirt_logs()
                    last_libvirt_log_clean = time.time()

            self.idle(60)


def main():
    util_exceptions.install_exception_tracking()
    daemon.write_pid_file('cleaner')
    m = Monitor('cleaner')

    while not daemon.health_check_nodelock():
        LOG.info('Waiting for nodelock daemon to be healthy')
        time.sleep(1)
    LOG.info('nodelock daemon reports healthy')

    m.run()

    daemon.force_clean_exit()
