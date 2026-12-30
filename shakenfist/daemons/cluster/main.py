# The cluster daemon is for cluster level maintenance tasks which are not
# urgent. Hard deleting data for example. Its therefore pretty relaxed about
# obtaining the lock to do work et cetera. There is only one active cluster
# maintenance daemon per cluster.
from collections import defaultdict
import datetime
import os
import random
import time

from prometheus_client import start_http_server
import schedule
from shakenfist_utilities import logs  # noreorder

from shakenfist import artifact
from shakenfist import eventlog
from shakenfist import locks
from shakenfist import mariadb
from shakenfist import instance
from shakenfist import ipam
from shakenfist import node_health
from shakenfist.network import network
from shakenfist.schema.ipam_reservation import ReservationType
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.blob import Blob
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import get_object_class
from shakenfist.constants import NoSuchObject
from shakenfist.daemons import daemon
from shakenfist.daemons.cluster import scheduled_tasks
from shakenfist import exceptions
from shakenfist.exceptions import InvalidStateException
from shakenfist.node import Node
from shakenfist.node import Nodes
from shakenfist.node import nodes_by_free_disk_descending
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.operations.baseoperation import get_node_background_node_queues
from shakenfist.operations.baseoperation import get_node_network_queues
from shakenfist.operations.baseoperation import get_node_user_facing_node_queues
from shakenfist.schema.object_types import ObjectType
from shakenfist.upload import remove_abandoned_uploads
from shakenfist.util import concurrency as util_concurrency
from shakenfist.util import exceptions as util_exceptions
from shakenfist.util import general as util_general


LOG, _ = logs.setup(__name__)

# Prefix for the cluster_config keys recording when each long-period
# maintenance task last ran, cluster-wide. cluster_config already holds
# non-configuration operational state (the Kerbside signing key).
SCHEDULED_TASK_LAST_RUN_PREFIX = 'SCHEDULED_TASK_LAST_RUN_'

# How long the elected maintenance loop sleeps between passes. Named
# because it is not only a sleep: this loop polls its own daemon state row
# once per iteration rather than once per DAEMON_STATE_POLL_INTERVAL from
# idle(), so the value sets the elected node's GetNodeDaemonState rate and
# is what the cluster_base_qps term of that pair in
# shakenfist/data/database_load_budget.yaml is arithmetic about. Change it
# and the budget entry, the functional suite's positive control, and the
# generated Prometheus rules are all wrong together -- which is why
# test_elected_cluster_daemon_poll_matches_the_daemon_code reads this
# constant rather than restating the number.
ELECTED_LOOP_POLL_SECONDS = 5

# Marks the "no capacity rows at all" half of a forced-reconcile
# condition, so that state can never compare equal to the partly
# populated one. See _force_capacity_reconcile().
CAPACITY_TABLE_EMPTY = 'capacity-table-empty'

# The candidate election poll: how long an unelected cluster daemon waits
# between attempts to acquire the cluster maintenance lock. The wait is
# drawn uniformly from this range rather than being a fixed five seconds
# because a fixed cadence made the election unfair: candidates whose
# daemons start together (the deployer restarts sf-cluster on every node
# in one parallel task) keep an almost stable relative poll order for
# minutes, so a freed lock always went to whichever candidate's standing
# phase came next -- the same one or two nodes every time, never a fair
# draw (issue 3663). The jitter re-randomises the order on every cycle.
# The mean of the range must stay at five seconds: the
# AcquireLock/cluster entry in shakenfist/data/database_load_budget.yaml
# is arithmetic over one attempt per candidate per five seconds.
ELECTION_POLL_MINIMUM_SECONDS = 2.5
ELECTION_POLL_MAXIMUM_SECONDS = 7.5

# How many blobs in a row may fail to have their reference count read
# before the cluster-wide cleanup gives up on the pass. Skipping one
# blob and ending the pass are each right for one of two failures a
# client cannot tell apart; this bounds the skipping instead. See "What
# stops a reaper deleting work in flight" in
# docs/developer_guide/subsystem_internals.md.
#
# The worst case this buys is five full _grpc_call budgets in a pass. A
# dead tier answers UNAVAILABLE fast, so that is six attempts and ~7.5s
# of backoff per blob; a tier which is up but wedged consumes the 30s
# deadline and stops after GRPC_RETRIES slow failures, so up to ~90s per
# blob and ~7.5 minutes before the pass gives up. The watchdog is safe
# either way because _grpc_call() pets before each attempt. Deliberately
# a module constant rather than config: the number only has to be small
# enough that a dead tier is noticed within a pass, which does not vary
# by deployment the way a timeout does.
MAX_CONSECUTIVE_BLOB_COUNT_FAILURES = 5


def replication_target_available(locations, candidate_fqdns):
    """Whether any node could hold another copy of a blob.

    ``locations`` is where the blob already is, counting healthy transfers
    in flight, and ``candidate_fqdns`` is every node which could hold a
    copy -- both named the way blob locations are named, by FQDN.

    This is the cheap half of the give-up test
    Blob.request_replication() makes for itself. That one is exact on a roster it
    could read, and it is also expensive: it lists the node roster twice, takes the
    blob's locations lock and reads each location's node back before
    concluding it has run out of nodes to replicate to. Asking it per
    blob per maintenance pass is therefore pure database load whenever
    the answer cannot change, and on a single node deployment the answer
    never changes: with the default replication factor of two, every
    in-use blob is permanently one copy short and there is nowhere for
    the second copy to go. That spun at 0.48 calls/s on the one-node CI
    lane, growing with the blob count, and was the cluster daemon's
    largest source of fixed-rate database traffic (issue 4741).

    Deliberately conservative: it only reports "nowhere to go" when
    every candidate already holds a copy. A candidate which is active
    but errored, or which has no disk left, still looks like a target
    here, so request_replication() keeps the final say over those.
    """
    return bool(set(candidate_fqdns) - set(locations))


class MaintenancePassAbandoned(Exception):
    """The daemon is stopping, so the rest of this maintenance pass is skipped.

    Raised from _maintenance_checkpoint() at item boundaries in the pass, and
    caught by the elected loop, which then sees the abort path and exits.
    """


class Monitor(daemon.Daemon):
    # Set by _run_inner() when the maintenance schedule is registered.
    # Declared here as well because the maintenance hook which forces a
    # capacity pass reads it, and a Monitor built by a test which never
    # registers a schedule would otherwise raise rather than no-op.
    _capacity_reconcile_job = None

    # The unguarded condition the last forced capacity reconcile was
    # issued for, so the same one is not forced again on every
    # maintenance pass. Process-local and reset on election; a daemon
    # restart re-forcing once is correct rather than a bug, which is why
    # this is never persisted.
    _forced_capacity_reconcile_for = None

    def __init__(self, name):
        super().__init__(name)
        self.lock = None
        self.is_elected = False
        # Nodes whose STATE_ERROR cascade has already run, so a
        # persistently-errored node is not re-processed every maintenance
        # pass. Entries are dropped when the node is next seen out of error.
        self._cascaded_error_nodes = set()
        start_http_server(config.CLUSTER_METRICS_PORT)

    def _await_election(self):
        # Attempt to acquire the cluster maintenance lock forever. The
        # lock is leased -- if we hold it, the refresher thread keeps
        # extending the lease; if we crash or get partitioned, the
        # lease expires and a candidate steals the row here. So only
        # one node at a time is performing cluster maintenance.
        #
        # Never overwrite a lock object we still hold: the orphaned
        # object's refresher thread would keep renewing the lease
        # forever, and this process would then wait indefinitely to
        # steal a lock from itself (issue 3802).
        if self.lock is not None and self.lock.is_acquired():
            try:
                self.lock.release()
            except exceptions.LockNotHeld:
                ...
        self.lock = None

        while daemon.check_abort_path(self.abort_path):
            # Idle before the first attempt as well as between attempts.
            # A daemon entering the election -- freshly restarted, or the
            # just-unseated holder re-entering after a lease loss -- must
            # not race ahead of the established candidates, which are on
            # average half a poll interval away from their next attempt.
            # Without this a restarted holder's immediate first acquire
            # won the lock straight back often enough that restarting it
            # was nearly a no-op as a way of moving the role (issue
            # 3663).
            self.idle(random.uniform(
                ELECTION_POLL_MINIMUM_SECONDS, ELECTION_POLL_MAXIMUM_SECONDS))
            self.check_daemon_state()
            if not daemon.check_abort_path(self.abort_path):
                return

            self.lock = locks.ClusterLock(
                'cluster', None, None, timeout=10, op='Cluster maintenance')
            if self.lock.acquire():
                self.is_elected = True
                return

    def _maintenance_checkpoint(self):
        """Pet the watchdog, and abandon the pass if the daemon is stopping.

        The elected loop used to look at its abort path only between
        maintenance passes, so a SIGTERM during a pass waited for the rest
        of it -- and a pass could even start the cluster-wide cleanup after
        the abort file was set. A slow pass outlived systemd's 30 second
        TimeoutStopSec and sf-cluster was SIGKILLed (#4576). Every caller
        sits at an item boundary, before the next item's work starts, so
        abandoning there leaves nothing half done: the cleanup is
        idempotent and the next pass, or the next elected node, picks up
        the rest. Loops whose items are already claimed when they pet --
        the dead node's dequeue loop, and the errored-node cascade -- pet
        the watchdog directly instead.
        """
        self.pet_watchdog()
        if os.path.exists(self.abort_path):
            raise MaintenancePassAbandoned()

    def _cluster_wide_cleanup(self, last_loop_run):
        # Bail out before doing anything destructive if our lease has
        # already lapsed -- another node may be running this same loop
        # in parallel and we should not double up on the cleanup work.
        # The outer wait() will see lost_event and re-elect.
        if self.lock and self.lock.lost_event.is_set():
            LOG.warning(
                'Skipping cluster maintenance pass; lease lost')
            return
        LOG.info('Running cluster maintenance')

        # Pet before the preamble below (stale-transfer cleanup + history
        # prune) which runs before the first per-item loop's pet.
        self._maintenance_checkpoint()

        # NOTE: The per-node blob cache is now maintained by each node's
        # cleaner daemon calling observe() on local blobs. The cleaner also
        # handles hard-deleting blobs with no locations. This is more accurate
        # since each node knows definitively what files exist on its local disk.

        # Cleanup stale blob transfers (transfers that haven't been updated in
        # more than 10 minutes are likely abandoned)
        deleted = mariadb.delete_stale_transfers(max_age=600)
        if deleted > 0:
            LOG.info(f'Deleted {deleted} stale blob transfers')

        # Prune the cluster_operation_targets table. Rows normally go when
        # their operation is hard-deleted (eligible
        # CLUSTER_OPERATION_RETENTION seconds after it goes terminal); this
        # is a backstop for rows which outlive their
        # operation, removing those older than
        # CLUSTER_OPERATION_TARGET_RETENTION. Operations still in flight
        # (queued/preflight/executing) are never pruned regardless of age.
        # Set the config to 0 to disable.
        if config.CLUSTER_OPERATION_TARGET_RETENTION > 0:
            deleted = mariadb.delete_stale_cluster_operation_targets(
                max_age=config.CLUSTER_OPERATION_TARGET_RETENTION)
            if deleted > 0:
                LOG.info(
                    f'Deleted {deleted} stale cluster_operation_targets rows')

        # Cleanup IPAMs whose network is absent
        for ipm in ipam.IPAMs([], prefilter='active'):
            self._maintenance_checkpoint()
            if time.time() - ipm.state.update_time < 300:
                continue

            n = network.Network.from_db(
                ipm.network_uuid, suppress_failure_audit=True)
            if not n and ipm.state.value != dbo.STATE_DELETED:
                ipm.add_event(
                    EVENT_TYPE_AUDIT,
                    ('the cluster wide cleanup daemon is deleting this '
                     'IPAM as leaked because the associated network is '
                     'missing'))
                ipm.state = dbo.STATE_DELETED

        # Cleanup floating IP reservations which refer to deleted objects
        fn = network.floating_network()
        if fn:
            # One read for the whole table rather than one per address
            # (issue 3655); this sweep runs every 60 seconds. Iterate the
            # snapshot for the reservation bodies, but still iterate
            # fn.ipam.in_use: an address in use with no reservation row is a
            # state this sweep must still see, so the second read buys
            # robustness for one round trip per pass.
            reservations = fn.ipam.get_all_reservations()
            for addr in fn.ipam.in_use:
                self._maintenance_checkpoint()
                reservation = reservations.get(addr)
                if not reservation:
                    continue
                if reservation.reservation_type not in [ReservationType.GATEWAY,
                                                        ReservationType.FLOATING,
                                                        ReservationType.ROUTED]:
                    continue

                leaked = False
                if not reservation.user_type or not reservation.user_uuid:
                    leaked = True
                else:
                    obj = get_object_class(reservation.user_type).from_db(
                        str(reservation.user_uuid))
                    if not obj:
                        leaked = True
                    else:
                        s = obj.state
                        if (s.value == dbo.STATE_DELETED and
                                time.time() - s.update_time > 300):
                            leaked = True

                if leaked:
                    fn.ipam.release(addr)
                    eventlog.add_event_multi(
                        EVENT_TYPE_AUDIT,
                        [fn.ipam, (reservation.user_type, reservation.user_uuid)],
                        'cleaned up an address which refers to a deleted object')

        remove_abandoned_uploads()

        # Cleanup orphan artifacts, delete old versions, and record blobs used
        # by artifacts.
        #
        # The namespace names are read once for the whole sweep rather than
        # once per artifact. Namespace.from_db() overrides the cached base
        # implementation and its mariadb.get_namespace() caches on
        # OBJECT_CACHE_TTL_MUTABLE, which is 30s -- half this loop's 60s
        # period -- so every lookup here was a guaranteed cache miss and the
        # pair cost one GetNamespace per distinct namespace per pass forever.
        # On a deployed cluster that is small because namespaces are few and
        # long lived, which is why it sits under the load budget's 0.10/s
        # inclusion cut and is absent from that file. In the functional suite
        # it is not small: every test class creates its own uniquified
        # namespace, so the sweep sees as many namespaces as there are
        # concurrent tests holding artifacts and the pair read 0.33/s against
        # the unbudgeted ceiling of 0.25/s -- which is what
        # test_no_unbudgeted_fixed_rate_database_polling ejected this branch
        # from the merge queue for. One call per pass regardless of artifact
        # count is both the cheaper thing and the honest one.
        namespace_names = set(mariadb.get_all_namespace_names())
        if not namespace_names:
            # Never possible on a healthy cluster -- the system namespace
            # always exists -- so an empty answer means the read failed
            # rather than that every namespace is gone. The direct MariaDB
            # path returns [] on OperationalError, and this loop is the one
            # caller whose reaction to "no namespaces" is destructive: it
            # would delete every artifact in the cluster.
            #
            # The whole pass is abandoned rather than just this section,
            # which is the opposite of the choice made for an unreadable
            # active blob list below. The reason is the blob accounting the
            # sweep feeds: the loop below records artifact-backed blobs in
            # in_use_blobs, and record_usage() further down is the only
            # thing that refreshes last_used for a blob nothing reopens.
            # Running on with an empty in_use_blobs would let the reaper
            # treat every artifact-backed blob as unused, which is the
            # failure the blobs_readable flag exists to avoid one section
            # further down.
            LOG.warning(
                'No namespaces returned; abandoning this maintenance pass')
            return

        # Which instances use which blobs, read once for the whole pass.
        # Version retention below and the blob reaper further down both need
        # it, and reading it per artifact or per blob repeats the instance
        # walk and its per-disk dependency chain reads (issue 3502). This is
        # the same read the reaper already trusted enough to skip deleting
        # on, so a failure here abandons the pass rather than treating every
        # blob as unused.
        try:
            blob_usage = instance.instance_blob_usage()
        except exceptions.DatabaseUnavailable as e:
            LOG.with_fields({'error': str(e)}).warning(
                'Could not read which blobs instances are using; abandoning '
                'this maintenance pass')
            return

        in_use_blobs = defaultdict(int)
        for a in artifact.Artifacts([]):
            self._maintenance_checkpoint()

            # If the artifact's namespace is deleted then we should remove the
            # artifact
            if a.namespace not in namespace_names:
                a.delete()
                continue

            # Prune artifacts which might have too many versions. Retention
            # defers rather than evicting when it cannot read what instances
            # use, and one unreadable artifact must not abandon the rest of
            # the pass (the same reasoning as
            # MAX_CONSECUTIVE_BLOB_COUNT_FAILURES below).
            try:
                a.delete_old_versions(usage=blob_usage, audit=False)
            except exceptions.DatabaseUnavailable as e:
                LOG.with_fields(
                    {'artifact': a.uuid, 'error': str(e)}).warning(
                    'Could not prune artifact versions, skipping this '
                    'artifact for now')

            # Record usage for blobs used by artifacts
            for blob_index in a.get_all_indexes():
                blob_uuid = blob_index['blob_uuid']
                b = Blob.from_db(blob_uuid, suppress_failure_audit=True)
                if b:
                    in_use_blobs[b.uuid] += 1

        # Inspect current state of blobs, the actual changes are done below outside
        # the read only cache. We define being low on disk as having less than two
        # reservations of headroom left (the helper already subtracts each node's
        # own reservation, so a headroom band of 2x the reservation is equivalent
        # to raw free disk below 3x the reservation at the default reservation --
        # preserving the historical "three times the minimum" trigger). This is a
        # rebalancing heuristic, so keying the band off this daemon's own default
        # reservation is acceptable. We omit a lower bound (minimum=None) so a
        # node that has already dropped below its own reservation -- negative
        # headroom, the most urgent to relieve -- is still caught. We rearrange
        # blobs before scheduling fails.
        overreplicated = {}
        underreplicated = []
        low_disk_nodes = nodes_by_free_disk_descending(
            maximum=(2 * config.NODE_DISK_RESERVATION_GB),
            intention='blobs')

        # Node UUID to name lookups for the pruner below, cached for the
        # pass because many blobs share the same few nodes.
        node_names = {}

        # We count fetches currently requested (or under way) as having completed
        # in order to stop over-replication for large blobs.
        #
        # This pass only ever iterates the list, so an unreadable one
        # degrades to "no reaping or rebalancing this time" -- unlike
        # the cleaner's complement-set use of the same call, where the
        # equivalent failure would delete blobs off disk (#3638). Skip
        # just this section so the rest of the cleanup still runs.
        #
        # "Just this section" is not quite true, which is why the flag
        # exists: the loop below is what records instance-backed blobs
        # in in_use_blobs, and record_usage() further down is the only
        # thing that refreshes last_used for a blob whose instance is
        # long running and never reopens it. The transcode reaper
        # selects on exactly that column, so a degraded pass which
        # still reaped would drop transcodes of blobs that are in use.
        # Artifact-backed blobs are unaffected -- they are recorded
        # before this read -- but the reaper cannot tell the two apart,
        # so it sits out the whole pass.
        blobs_readable = True
        try:
            active_blob_uuids = mariadb.get_active_blob_uuids()
        except exceptions.DatabaseUnavailable as e:
            LOG.with_fields({'error': str(e)}).warning(
                'Could not read the active blob list, skipping blob reaping '
                'and replication this pass')
            active_blob_uuids = []
            blobs_readable = False

        # Every node which could hold a copy of a blob, named as blob
        # locations name them. Read once for the pass rather than per
        # blob: replication_target_available() below is asked about every
        # blob, and the call it guards reads this same roster twice on
        # each invocation. Read after the list above, and only when there
        # is something to decide about, so a degraded pass -- which does
        # no replication at all -- does not pay for a node listing it
        # cannot use.
        replication_candidates = []
        if active_blob_uuids:
            replication_candidates = [
                n.fqdn for n in Nodes([], prefilter='active')]

        # Blobs in a row whose reference count could not be read. See
        # MAX_CONSECUTIVE_BLOB_COUNT_FAILURES.
        consecutive_count_failures = 0

        for blob_uuid in active_blob_uuids:
            self._maintenance_checkpoint()

            b = Blob.from_db(blob_uuid)
            if not b:
                continue
            instances = blob_usage.get(str(b.uuid), [])
            if instances:
                in_use_blobs[b.uuid] += 1

            # If the blob's reference count is zero and it hasn't been used
            # recently, we can reap it. The grace period prevents race
            # conditions where a relationship is being created while the
            # cleanup runs. With the MariaDB-based object_references table,
            # ref_count is computed dynamically from actual relationships.
            #
            # A count which could not be read is not a count of zero
            # (issue 5181), so skip the blob rather than reap it. Every
            # way the read can fail is caught, including the transient
            # MariaDB error the issue was filed about, which arrives as
            # plain DatabaseUnavailable rather than DatabaseCallFailed.
            # Only the consecutive-failure budget ends the pass; see
            # MAX_CONSECUTIVE_BLOB_COUNT_FAILURES.
            try:
                reference_count = b.ref_count
            except exceptions.DatabaseUnavailable as e:
                consecutive_count_failures += 1
                LOG.with_fields({
                    'blob_uuid': str(b.uuid), 'error': str(e),
                    'consecutive_failures': consecutive_count_failures
                }).warning(
                    'Could not count references to blob, leaving it alone '
                    'this pass')
                if (consecutive_count_failures
                        >= MAX_CONSECUTIVE_BLOB_COUNT_FAILURES):
                    raise
                continue

            consecutive_count_failures = 0

            log = LOG.with_fields({'blob_uuid': str(b.uuid)})
            if reference_count < 1:
                # Use fetched_at as fallback for last_used. This handles new
                # blobs that haven't been registered yet - they get a 300s
                # grace period from creation time instead of appearing unused
                # since epoch (which caused race conditions during downloads).
                # For fetches which outlive that grace period, http_fetch()
                # refreshes last_used as a heartbeat while data is flowing
                # (issue 4000), so reaching here with a stale last_used means
                # the fetcher is dead or stalled, not merely slow.
                last_used = b.last_used or b.fetched_at
                age = time.time() - last_used
                if age > 300:
                    # A blob a running instance is booted from is not
                    # unused, whatever the count says -- an instance
                    # created before _record_disk_blob_references()
                    # landed never referenced the image it boots from,
                    # and the artifact which supplied it drops its own
                    # reference when a newer version of the image lands.
                    # The heartbeat below this loop is all that kept such
                    # a blob alive, and a timer is not a guard (issue
                    # 5326, and the per-blob sweep's
                    # _instance_usage_defers_reaping()). Free here: the
                    # map was read once for the pass, above.
                    if instances:
                        log.with_fields({
                            'last_used': last_used,
                            'age': age,
                            'instances': instances
                        }).info('Not reaping unreferenced blob, instances '
                                'are using it')
                        continue

                    # The heartbeat only covers a writer which is
                    # running and remembers to tick, so a blob which is
                    # the target of a pending mutating cluster operation
                    # is never reaped, however long that operation takes
                    # -- the operation is what will attach the reference
                    # this count is missing (issue 5182, and "A grace
                    # period is not a guard" in coding_rules.md). Asked
                    # only of a blob we would otherwise delete, so the
                    # pass does not pay a query per active blob. Blob
                    # has the mixin's has_pending_cluster_operation()
                    # reader, but the primitive is called directly as
                    # the network maintain pass does: the reader answers
                    # False for an in_memory_only object, which is a
                    # fail-open this guard must not have.
                    if mariadb.has_pending_cluster_operation_target(
                            ObjectType.BLOB, str(b.uuid)):
                        log.with_fields({
                            'last_used': last_used,
                            'age': age
                        }).info('Not reaping unreferenced blob, it has a '
                                'pending cluster operation')
                        continue
                    b.add_event(
                        EVENT_TYPE_AUDIT,
                        'reference count is zero and unused for >300s, '
                        'cascading delete initiated',
                        extra={'last_used': last_used, 'age': age})
                    b.state = dbo.STATE_DELETED
                continue

            # Each locations read is a database round trip, so read once
            # and reuse below. A read which did not happen must not reach
            # the arithmetic: "no locations" is what marks a created blob
            # errored for having no replication source, which is not
            # recoverable, so a failed read answered as an empty list
            # would condemn every blob here (#5186). Skip just this blob.
            try:
                blob_locations = b.locations
                incomplete_nodes = [
                    loc['node'] for loc in b.incomplete_healthy_locations]
            except exceptions.DatabaseUnavailable as e:
                log.with_fields({'error': str(e)}).warning(
                    'Could not read blob locations, skipping replication '
                    'decision for this blob')
                continue
            locations = blob_locations + incomplete_nodes
            delta = len(locations) - config.BLOB_REPLICATION_FACTOR
            if delta > 0:
                # So... The blob replication factor is a target not a limit.
                # Specifically, if there are more locations than the target
                # but we aren't low on disk, we don't clean them up. That's
                # because its hard for us to predict which machine will run
                # out of disk first, and copying a blob back to a machine if
                # its needed there is slow and annoying.

                # Work out where the blob is in active use. Blob
                # locations are node names, but an instance's placement
                # is a node UUID, so resolve the placement before
                # comparing. Comparing the two directly never matched,
                # so copies backing running instances were pruned and
                # those instances could not start again (issue 4626).
                excess_locations = list(blob_locations)
                in_use_locations = []

                for instance_uuid in instances:
                    i = instance.Instance.from_db(instance_uuid)
                    if not i:
                        continue
                    node = self._node_name(
                        i.placement.get('node'), node_names)
                    if node in excess_locations:
                        excess_locations.remove(node)
                        in_use_locations.append(node)

                # Only remove excess copies from nodes which are running
                # low on disk. Do not end up with too few replicas: the
                # removal budget is the number of completed copies beyond
                # what must survive, not the number we want to keep. delta
                # counts in-flight transfers so we don't request yet more
                # copies of a large blob, but a transfer can fail, so it
                # cannot pay for the removal of a copy which exists
                # (issue 4226: this destroyed every copy of three blobs).
                overreplicated[b.uuid] = []
                must_survive = max(
                    0, config.BLOB_REPLICATION_FACTOR - len(in_use_locations))
                removable = len(excess_locations) - must_survive
                for n in low_disk_nodes:
                    if len(overreplicated[b.uuid]) >= removable:
                        break
                    if n in excess_locations:
                        overreplicated[b.uuid].append(n)

            elif delta < 0:
                if not locations and b.state.value == dbo.STATE_CREATED:
                    # No completed copies and no healthy transfers in
                    # flight: the blob's data no longer exists anywhere,
                    # so replication has no source to copy from. Record
                    # the loss and stop retrying every pass forever.
                    b.add_event(
                        EVENT_TYPE_AUDIT,
                        'blob has no remaining locations and no possible '
                        'replication source, marking as errored')
                    b.enter_error_state(
                        dbo.STATE_ERROR,
                        'blob has no remaining locations and no possible '
                        'replication source')
                elif not replication_target_available(
                        locations, replication_candidates):
                    # The blob is short of the replication factor, but
                    # every node which could hold another copy already
                    # has one, so the factor cannot be met on a cluster
                    # this size and asking again next pass will not
                    # change that. See replication_target_available().
                    #
                    # Debug rather than a warning because this is the
                    # routine state of a cluster smaller than the
                    # replication factor, not a fault. It does not quiet
                    # the case worth hearing about -- a blob whose only
                    # copies sit on nodes which have left -- because that
                    # blob still has somewhere to replicate to, so it
                    # does not reach here and still gets
                    # request_replication()'s "No available replicas,
                    # giving up".
                    log.with_fields({
                        'locations': locations,
                        'candidates': replication_candidates
                    }).debug('Blob under replicated, but every node which '
                             'could hold a copy already has one')
                else:
                    # The tuple is blob UUID, and how much to over
                    # replicate by.
                    underreplicated.append((b.uuid, 0))

            else:
                # We have exactly the right number of copies, but what if
                # the blob is on a really full node? Only worth asking when
                # there is a node to put the temporary copy on: "elsewhere"
                # below has to be somewhere. See
                # replication_target_available().
                if replication_target_available(
                        locations, replication_candidates):
                    for n in low_disk_nodes:
                        if n in blob_locations:
                            # We have at least one space constrained node
                            # with this blob. Request an extra temporary
                            # copy of the blob elsewhere so we can hopefully
                            # clean up one of these next pass. The tuple is
                            # blob UUID, and how much to over replicate by.
                            underreplicated.append((b.uuid, 1))
                            break

        # Record blobs in use
        for blob_uuid in in_use_blobs:
            self._maintenance_checkpoint()
            b = Blob.from_db(blob_uuid, suppress_failure_audit=True)
            if b:
                b.record_usage()

        # Find expired blobs (database-level filtering)
        for blob_uuid in mariadb.get_expired_blob_uuids():
            self._maintenance_checkpoint()
            b = Blob.from_db(blob_uuid)
            if b:
                b.add_event(EVENT_TYPE_AUDIT, 'blob has expired')
                b.state = dbo.STATE_DELETED

        # Prune over replicated blobs
        for blob_uuid in overreplicated:
            self._maintenance_checkpoint()
            b = Blob.from_db(blob_uuid, suppress_failure_audit=True)
            if b:
                for node in overreplicated[blob_uuid]:
                    LOG.with_fields({
                        'blob_uuid': str(b.uuid),
                        'node_name': node
                    }).info('Blob over replicated, removing from node with no users')
                    b.drop_node_location(node)

        # Replicate under replicated blobs, but only if we don't have heaps of
        # queued replications already
        for blob_uuid, excess in underreplicated:
            self._maintenance_checkpoint()
            b = Blob.from_db(blob_uuid, suppress_failure_audit=True)
            if b:
                LOG.with_fields({
                    'blob_uuid': str(b.uuid)
                }).info('Blob under replicated, attempting to correct')
                b.request_replication(allow_excess=excess)

        # Find transcodes of not recently used blobs and reap them
        # (database-level filtering). Only when this pass was able to
        # refresh last_used -- see the comment on blobs_readable above.
        if blobs_readable:
            for blob_uuid in mariadb.get_stale_transcoded_blob_uuids(
                    config.BLOB_TRANSCODE_MAXIMUM_IDLE_TIME):
                self._maintenance_checkpoint()
                b = Blob.from_db(blob_uuid)
                if b:
                    b.remove_transcodes()
        else:
            LOG.info('Skipping stale transcode reaping, last_used was not '
                     'refreshed this pass')

        # Node management
        for n in Nodes([]):
            self._maintenance_checkpoint()

            age = round(time.time() - n.last_seen, 2)

            LOG.with_fields(
                {
                    'node': n.fqdn,
                    'status_age': age,
                    'last_seen': n.last_seen,
                    'state': n.state.value
                }).debug('Considering node status')

            # Drop the cascade guard for any node not currently errored, so a
            # node that recovers and later re-fails is cascaded afresh.
            if n.state.value != Node.STATE_ERROR:
                self._cascaded_error_nodes.discard(str(n.uuid))

            # Find nodes which are now missing or have returned from being missing
            if n.state.value in [Node.STATE_INITIAL, Node.STATE_CREATED,
                                 Node.STATE_DEGRADED]:
                if age > config.NODE_CHECKIN_MAXIMUM:
                    n.state = Node.STATE_MISSING
                    n.add_event(EVENT_TYPE_AUDIT, 'node has gone missing',
                                extra={
                                    'checkin_at': n.last_seen,
                                    'checkin_age': age
                                })
            elif n.state.value == Node.STATE_MISSING:
                if age < config.NODE_CHECKIN_MAXIMUM:
                    n.state = Node.STATE_CREATED
                    n.add_event(EVENT_TYPE_AUDIT,
                                'node returned from being missing')
            elif n.state.value == Node.STATE_DELETED:
                self._delete_instances_on_deleted_node(n)

                # Cleanup any blob locations (use Node.blobs property)
                self._drop_blob_locations(
                    n, 'deleting blob location as hosting node has been deleted')

                # Clean up any lingering queue tasks. Per-node queues are
                # named by node uuid, not fqdn, and the shared any-* queues
                # carry live work belonging to other nodes, so drain only
                # the dead node's own queues (issue 4655, the sf-cluster
                # sibling of #4543 and #4652). Drain in batches of
                # 100 -- this only runs once per deleted node, so a
                # larger batch amortises the dequeue cost without
                # growing the orphan window noticeably (this code path
                # is the only consumer of the dead node's queues, so a
                # crash mid-batch just leaves the rows for the next
                # cluster pass).
                #
                # Both of a node's queue families are drained: the
                # {uuid}-clusteroperation-* ones every node has, and the
                # {uuid}-network-* ones a per-node network operation is
                # routed to. Nothing but the named node's own dispatcher
                # drains either family and no reaper reclaims an unclaimed
                # item, so work left in one freezes whatever its operation
                # targets for as long as the operation exists -- see "A
                # per-node queue has exactly one drainer" in
                # docs/developer_guide/coding_rules.md (issue 5281).
                node_queues = (
                    get_node_user_facing_node_queues(str(n.uuid)) +
                    get_node_background_node_queues(str(n.uuid)) +
                    get_node_network_queues(str(n.uuid)))
                while items := mariadb.dequeue_work_items(
                        node_queues, limit=100):
                    self.pet_watchdog()
                    for queue_name, jobname, workitem, _ in items:
                        n.add_event(
                            EVENT_TYPE_AUDIT,
                            'deleting work item for deleted node',
                            extra={
                                'jobname': jobname,
                                'queue': queue_name
                            })

                        # Cluster operations might have dependencies.
                        # Which items carry one is read from the payload
                        # rather than from the queue's name, which named
                        # one of the two families and so left the other's
                        # operations unaborted.
                        op_type = workitem.get('operation_type')
                        op_uuid = workitem.get('operation_uuid')
                        op = None
                        if op_type and op_uuid:
                            try:
                                # The failure audit is suppressed for the
                                # reason the network dispatcher gives:
                                # from_db() would write it onto an operation
                                # which has no row to read it back from.
                                op = get_object_class(op_type).from_db(
                                    op_uuid, suppress_failure_audit=True)
                            except NoSuchObject:
                                # An operation type this node does not have,
                                # which a rolling upgrade produces, caught
                                # for the reason the reaper next door
                                # catches it: it would unwind the pass.
                                pass

                        if op is None:
                            # Nothing left to abort: the operation's own row
                            # has gone, which is the half-deleted shape
                            # issue 5281 ended in, and dereferencing it
                            # raised an AttributeError out of the whole
                            # maintenance pass, every pass, for as long as
                            # the node row sat deleted.
                            LOG.with_fields({
                                'node': str(n.uuid),
                                'queue': queue_name,
                                'job': jobname,
                                'operation_type': op_type,
                                'operation_uuid': op_uuid,
                            }).warning(
                                'Work item for deleted node names an '
                                'operation which no longer exists')
                        else:
                            try:
                                op.state = BaseClusterOperation.STATE_ABORT
                                eventlog.add_event_multi(
                                    EVENT_TYPE_AUDIT,
                                    [n, op],
                                    'aborted operation for deleted node',
                                    extra={
                                        'jobname': jobname,
                                        'queue': queue_name
                                    })

                            except InvalidStateException:
                                eventlog.add_event_multi(
                                    EVENT_TYPE_AUDIT,
                                    [n, op],
                                    'failed to abort operation'
                                )

                        mariadb.resolve_work_item(queue_name, jobname)

            elif n.state.value == Node.STATE_ERROR:
                self._cascade_errored_node(n)

        # And we're done
        LOG.info('Cluster maintenance loop complete')

    def _delete_instances_on_deleted_node(self, n):
        """Delete every instance which has not left a deleted node.

        Every instance on the node which is not already deleted, not
        just the healthy ones. An instance whose node failed is often
        exactly the one in an error state -- the resource health
        cascade below puts it there -- or one stuck in delete-wait
        because the delete it was asked to do was enqueued for a node
        which has since gone. Sweeping only HEALTHY_STATES left those
        behind with their placement, interfaces and row intact, and
        nothing else would ever move them to deleted: their own delete
        is enqueued for the node which no longer exists, and the
        cleaner's delete-wait escalation runs on that same node. Since
        issue 4847 an instance in any state but deleted also blocks its
        namespace's delete, so such an instance made its namespace
        undeletable with no operator recovery path (issue 4868).
        """
        for i in instance.undeleted_instances_on_node(n):
            self.pet_watchdog()
            n.add_event(
                EVENT_TYPE_AUDIT, 'deleting instance as hosting node has been deleted',
                extra={'instance_uuid': i.uuid})
            i.add_event(
                EVENT_TYPE_AUDIT, 'deleting instance as hosting node has been deleted')

            # _delete_globally() moves an instance in a *-error
            # transition state to error rather than deleted, because a
            # caller is normally expected to acknowledge the error
            # before the instance goes away. There is nobody to
            # acknowledge it to here: the node is gone, so the instance
            # can never run again, and a second delete is the only thing
            # which would take it from error to deleted -- one it could
            # not perform itself, for the same reason this sweep exists.
            # So delete twice, in this pass. The node row is hard
            # deleted on the deleted object sweep's own schedule, after
            # which this branch never runs again, so an instance left in
            # error here is one left in error for good.
            i.delete(global_only=True)
            if i.state.value != dbo.STATE_DELETED:
                i.delete(global_only=True)

            # Cleanup the instance's interfaces
            for ni in i.interfaces:
                ni.delete()

    def _cascade_errored_node(self, n):
        # React to a node that sf-resources' health evaluator marked
        # STATE_ERROR because its storage is unhealthy. Mirrors the
        # deleted-node cleanup above, but *errors* the hosted instances
        # rather than deleting them (an errored instance is
        # terminal-but-snapshottable, left for the operator), and both
        # cascades are gated on which object type the failure actually
        # affected (an uploads-only failure marks the node error but must
        # not kill instances or drop blob replicas).
        #
        # Runs here, on the surviving cluster maintenance node, not on the
        # (possibly dying) affected node, which does only the one fast
        # self-mark from sf-resources.
        if str(n.uuid) in self._cascaded_error_nodes:
            return

        affected = node_health.errored_node_affected_types(n)
        if affected is None:
            # Blast radius unknown (no diagnosis event yet); do nothing and
            # retry next pass without recording the node as cascaded.
            return

        if ObjectType.INSTANCE in affected:
            for i in instance.healthy_instances_on_node(n):
                self.pet_watchdog()
                reason = (
                    'erroring instance as hosting node storage is unhealthy')
                n.add_event(
                    EVENT_TYPE_AUDIT, reason, extra={'instance_uuid': i.uuid})
                i.add_event(EVENT_TYPE_AUDIT, reason)
                i.enter_error_state(i.state.value + '-error', reason)

        if ObjectType.BLOB in affected:
            self._drop_blob_locations(
                n, 'dropping blob location as hosting node storage is '
                'unhealthy')

        self._cascaded_error_nodes.add(str(n.uuid))

    def _drop_blob_locations(self, n, reason):
        # Drop every blob replica hosted on node n and ask the replicator to
        # re-establish the copies elsewhere. Shared by the deleted-node cleanup
        # and the errored-node cascade -- the only difference between the two
        # callers is the audit reason string. A blob deleted between reading
        # n.blobs and processing it is skipped.
        for blob_uuid in n.blobs:
            self.pet_watchdog()
            b = Blob.from_db(blob_uuid)
            if not b:
                continue
            eventlog.add_event_multi(EVENT_TYPE_AUDIT, [n, b], reason)
            b.remove_location(n.fqdn)
            b.request_replication()

    def _node_name(self, identifier, cache):
        # Resolve a node UUID (or a name, which Node.from_db() also accepts)
        # to the node name that blob locations are recorded under. A node
        # which no longer exists cannot hold a copy of anything, so an
        # unresolvable identifier is returned unchanged and simply matches
        # no location.
        if not identifier:
            return None
        if identifier not in cache:
            n = Node.from_db(identifier, suppress_failure_audit=True)
            cache[identifier] = n.fqdn if n else identifier
        return cache[identifier]

    def _register_anchored_job(self, interval, task_name, func):
        """Register a maintenance job whose cadence is anchored in the database.

        schedule computes a job's next run from the moment it is
        registered, which is process start. There are two ways that
        hurts, and a task with either one belongs here.

        A task whose period is longer than the typical daemon lifetime
        never comes due at all: on a cluster which redeploys daily, the
        daily prune_events effectively never ran and the events tables
        grew without bound (issue 3869).

        A task which is the sole creator of state something else
        depends on leaves that dependency unmet for one whole period
        after every process start, however short the period is. The
        capacity reconciler is the only thing which creates
        scheduler_node_capacity rows, and admission fails open on a
        node which has none, so a five minute process-local timer
        meant every placement in a new cluster's first minutes was
        admitted against nothing -- and the reconciler's first pass
        then wrote the resulting over-limit usage onto the row it
        created, leaving a node refusing every create while measuring
        completely idle (issue 4087).

        Each run of an anchored task therefore records a cluster-wide
        last-run stamp in cluster_config, and _anchor_scheduled_jobs()
        re-reads the stamps on election. A persisted RecurringOperation
        would fix this by construction; until PLAN-recurring-operations
        lands, the stamp is the anchor.
        """
        key = SCHEDULED_TASK_LAST_RUN_PREFIX + task_name.upper()

        def stamped_task():
            ret = func()
            # A task which raises propagates before the stamp is
            # written, matching schedule's own behaviour of leaving a
            # raising job due. The stamp write itself is best-effort:
            # the task has already run, so failing to record that must
            # not re-run the whole task on the next 60 second cycle.
            try:
                mariadb.set_cluster_config(key, time.time())
            except Exception as e:
                LOG.with_fields({
                    'task': task_name,
                    'error': str(e)
                }).warning('Could not record scheduled task last-run stamp')
            return ret

        job = interval.do(stamped_task)
        self._anchored_jobs.append((job, key))
        return job

    def _anchor_scheduled_jobs(self):
        """Re-anchor long-period jobs to their persisted last-run stamps.

        Called on each election, before the elected loop's first
        scheduled pass. A job whose stamp is missing (first election
        since this code landed) or older than its period becomes due
        immediately; a job another node ran recently is pushed out to
        one period after that run, so a lock handover does not re-fire
        it either.
        """
        try:
            # Keyed reads rather than the whole cluster_config table:
            # the full-table read transits every cluster secret to a
            # daemon that only wants a few timestamps (issue 4096).
            stamps = {
                key: mariadb.get_cluster_config_value(key)
                for _, key in self._anchored_jobs}
        except Exception as e:
            # Better a process-local timer -- the status quo ante --
            # than no maintenance node at all.
            LOG.with_fields({'error': str(e)}).warning(
                'Could not read scheduled task last-run stamps, keeping '
                'process-local timers')
            return

        now = datetime.datetime.now()
        for job, key in self._anchored_jobs:
            stamp = stamps.get(key)
            try:
                if stamp is None:
                    job.next_run = now
                else:
                    # schedule 1.2.2 computes a job's period inside
                    # _schedule_next_run() without retaining it, so
                    # rebuild it. Exact because our jobs never use the
                    # randomised `latest` bound.
                    period = datetime.timedelta(**{job.unit: job.interval})
                    job.next_run = (
                        datetime.datetime.fromtimestamp(stamp) + period)
            except (TypeError, ValueError, OSError, OverflowError) as e:
                LOG.with_fields({
                    'key': key,
                    'stamp': stamp,
                    'error': str(e)
                }).warning('Ignoring unusable scheduled task last-run stamp')

    def _force_capacity_reconcile_if_unguarded(self):
        """Make the capacity reconcile due now if placement is not guarded.

        A node with no scheduler_node_capacity row is admitted against
        nothing at all, so every placement onto it fails open.
        Anchoring the reconcile covers the case which produced issue
        4087 -- a fresh cluster, whose stamp is missing, waiting out a
        five minute process-local timer -- but a stamp is a proxy for
        the condition rather than the condition itself. A cluster whose
        MariaDB outlived its nodes has a recent stamp and no row for any
        node uuid which now exists. Read the table and act on what it
        says.

        Both an empty table and a partly populated one matter, which is
        why this is no longer only an election-time check. Election
        happens before any hypervisor on a cold cluster has published
        metrics, so the pass it forced had nothing to size and the table
        stayed empty until the next cadence tick anyway. Asking the
        sharper question -- is there an active hypervisor with fresh
        metrics and still no row? -- from the maintenance pass closes
        the window about a minute after the first metrics appear.

        The unguarded set deliberately mirrors the predicate
        _direct_reconcile_scheduler_capacity() applies when it decides
        which nodes get a row, because a check which asks a *broader*
        question than the pass can answer would demand a pass on every
        cycle for the life of the cluster. The active-node intersection
        is the clause which cannot be dropped: a node_metrics row which
        outlived its node reads as a fresh hypervisor forever (the
        phantom the reconciler's own comment describes), and without
        that clause it would silently turn a five minute job into a
        sixty second one. The reconciler's fourth clause -- a row in the
        nodes table -- is not restated here because
        Nodes([], prefilter='active') hydrates each node from that table
        and drops anything it cannot find, so a stateless zombie is
        already excluded.

        A failed read is not an empty table, and this must not confuse
        the two: get_scheduler_node_capacity() reports which it was, and
        only an authoritative empty result forces a pass. A degraded
        read leaves the anchored cadence alone rather than scheduling
        work on a guess -- and if the database service is unreachable
        the reconcile RPC would fail anyway.

        Finally, a forced pass which does not clear the condition must
        not be re-forced every minute forever, so the condition last
        forced for is remembered and the same one is never forced twice.
        If some node qualifies here but the reconciler declines to size
        it anyway, that costs one pass rather than a permanent load
        regression; the ordinary five minute cadence still runs.
        """
        if self._capacity_reconcile_job is None:
            return

        try:
            rows, degraded = mariadb.get_scheduler_node_capacity()
        except Exception as e:
            LOG.with_fields({'error': str(e)}).warning(
                'Could not read scheduler capacity counters, leaving the '
                'capacity reconcile on its anchored cadence')
            return

        if degraded:
            return

        unguarded = self._unguarded_hypervisors(rows)

        if not rows:
            # Nothing at all is guarded, which is worth saying in the
            # words it has always been said in. The condition still
            # carries the unguarded set, because a cold cluster forces a
            # pass here before any hypervisor has published metrics: the
            # pass finds nothing to size, the table stays empty, and
            # without the set in the condition the arrival of the first
            # hypervisor would look like the same condition and force
            # nothing. A failed metrics read reads as the empty set,
            # which is the right answer for this branch -- the empty
            # table alone justifies the pass.
            self._force_capacity_reconcile(
                (CAPACITY_TABLE_EMPTY, frozenset(unguarded or set())),
                'No scheduler capacity rows exist, so every placement is '
                'being admitted unguarded; reconciling capacity now',
                fields={'nodes': sorted(unguarded)} if unguarded else None)
            return

        if unguarded is None:
            return

        if not unguarded:
            self._forced_capacity_reconcile_for = None
            return

        self._force_capacity_reconcile(
            frozenset(unguarded),
            'Active hypervisors have no scheduler capacity row, so their '
            'placements are being admitted unguarded; reconciling capacity '
            'now',
            fields={'nodes': sorted(unguarded)})

    def _unguarded_hypervisors(self, rows):
        """Active hypervisors with fresh metrics and no capacity row.

        Returns None if a read failed or could not be trusted, which is a
        different answer from the empty set for the same reason
        ``degraded`` is different from an empty table: it means this
        process does not know.
        """
        try:
            metrics = mariadb.get_all_node_metrics()  # nopushdown: every node wanted
        except Exception as e:
            LOG.with_fields({'error': str(e)}).warning(
                'Could not read node metrics, leaving the capacity '
                'reconcile on its anchored cadence')
            return None

        if not metrics:
            # An empty list is not an authoritative "this cluster has no
            # nodes". Since issue 5019 the gRPC path raises on a failed
            # read, so it lands in the clause above and never reaches
            # here; the direct path still logs an OperationalError and
            # returns [], so this is the shape a direct deployment's
            # failed read arrives in and both answers must be the same
            # None. And sf-resources publishes from every node
            # whatever its roles, so a running cluster with no
            # node_metrics rows at all is a cluster whose metrics could
            # not be read rather than one with nothing to report.
            #
            # Reading that as the empty set would clear the
            # once-per-condition memory below, so a cluster with a
            # genuine unguarded hypervisor and an intermittently failing
            # metrics read would forget what it had forced and re-force
            # the five minute pass every time the read flapped -- the
            # load regression the memory exists to bound.
            LOG.warning(
                'Read no node metrics at all, which a running cluster '
                'does not produce; treating it as an unknown answer and '
                'leaving the capacity reconcile on its anchored cadence')
            return None

        # is_hypervisor lives inside the metrics blob rather than being a
        # top level field of the record, and is compared against True
        # rather than tested for truth: the reconciler leaves a node
        # whose value is missing or NULL (mid-upgrade, before the
        # resources daemon repopulates the column) out of both its
        # hypervisor set and its non-hypervisor set, and so do we.
        #
        # The two do read the fact from different storage. The
        # reconciler filters on the typed is_hypervisor column projected
        # at upsert time by NODE_METRICS_EXTRACTION_SPEC; this reads the
        # JSON blob that column is derived from. They agree because
        # sf-resources re-derives the column from this same JSON on every
        # publication cycle, so a row whose column is still NULL from
        # before the projection existed disagrees for at most one cycle.
        # In that window this can qualify a node the reconciler will not
        # size, which the once-per-condition memory bounds to a single
        # forced pass.
        #
        # RECONCILE_METRICS_MAX_AGE_SECONDS is imported rather than
        # restated because a check carrying its own copy of that number
        # would drift from the pass it is trying to trigger.
        fresh_after = time.time() - mariadb.RECONCILE_METRICS_MAX_AGE_SECONDS
        candidates = set()
        for record in metrics:
            if (record.get('metrics') or {}).get('is_hypervisor') is not True:
                continue
            if (record.get('timestamp') or 0) <= fresh_after:
                continue
            candidates.add(str(record.get('node_uuid')))

        candidates -= {str(row.get('node_uuid')) for row in rows}
        if not candidates:
            return set()

        # Only now is the active node set worth reading. In the steady
        # state every fresh hypervisor already has a row, so this costs
        # nothing on the overwhelming majority of maintenance passes.
        #
        # Note what the once-per-condition memory does and does not
        # bound. It suppresses the forced pass and its warning, not this
        # read: while a disagreement persists (a phantom row, a node the
        # reconciler declines to size) this hydration runs on every
        # maintenance pass for the life of the condition. At one read a
        # minute that sits well under the unbudgeted ceiling
        # test_no_unbudgeted_fixed_rate_database_polling enforces, but do
        # not read the memory as making the whole check go quiet.
        try:
            active = {str(n.uuid) for n in Nodes([], prefilter='active')}
        except Exception as e:
            LOG.with_fields({'error': str(e)}).warning(
                'Could not read the active node set, leaving the capacity '
                'reconcile on its anchored cadence')
            return None

        return candidates & active

    def _force_capacity_reconcile(self, condition, message, fields=None):
        """Mark the capacity reconcile due, once per distinct condition.

        ``condition`` is the thing observed -- the empty table paired
        with whatever was unguarded at the time, or the frozenset of
        unguarded node uuids on their own -- and forcing is skipped when
        it has not changed since the last force. That bounds a
        disagreement between this check and the reconciler to one pass
        and one log line rather than one of each per minute.
        """
        if self._forced_capacity_reconcile_for == condition:
            return

        self._forced_capacity_reconcile_for = condition
        log = LOG.with_fields(fields) if fields else LOG
        log.warning(message)
        scheduled_tasks.SCHEDULER_CAPACITY_FORCED.inc()
        self._capacity_reconcile_job.next_run = datetime.datetime.now()

    def _run_due_scheduled_jobs(self):
        """Run every due maintenance job, petting between each one.

        This is schedule.run_pending() with a watchdog pet before each
        job. The batch matters because job timers run continuously while
        a node is idle but only fire while it is elected, so a node that
        has been up for hours and is then elected finds every job
        overdue at once -- including the three heaviest (prune_events,
        reconcile_orphaned_objects, per_blob_checks). Petting only
        around the batch, with WatchdogSec at 60s, makes that first
        elected pass the most likely place to be killed for
        unresponsiveness. A pet between jobs bounds the exposure to one
        job rather than nine.

        Sorting, the should_run check and the CancelJob handling mirror
        run_pending() and _run_job() themselves, so job ordering and
        semantics are unchanged. A job that raises propagates to the
        caller's ignore_exception, skipping the rest of this batch; the
        raising job never reached _schedule_next_run() so it stays due
        and retries on the next 60 second cycle, exactly as it would
        under run_pending().

        DatabaseCallFailed is the exception. It means the tier answered
        and refused one call, which is usually permanent for that call
        and says nothing about the next job's. Propagating it would
        leave the failing job due, so it would sort first and end every
        batch, and no other maintenance job -- the stuck-row reaper
        included -- would run again (issue 3373). It is logged and the
        batch continues; the job stays due, as above, and fails fast.
        An unreachable tier still ends the batch, since every job after
        would spend a whole retry budget learning the same thing.
        """
        for job in sorted(schedule.jobs):
            if not job.should_run:
                continue
            self._maintenance_checkpoint()
            try:
                ret = job.run()
            except exceptions.DatabaseCallFailed as e:
                util_exceptions.ignore_exception(
                    f'scheduled maintenance job {job}', e)
                continue
            if isinstance(ret, schedule.CancelJob) or ret is schedule.CancelJob:
                schedule.cancel_job(job)
        self.pet_watchdog()

    def _maintenance_pass(self, last_loop_run):
        """One elected maintenance pass, checking for a stop between phases.

        Each phase still swallows its own errors, but not
        MaintenancePassAbandoned, which ends the whole pass.
        """
        self._maintenance_checkpoint()
        try:
            self._force_capacity_reconcile_if_unguarded()
        except MaintenancePassAbandoned:
            raise
        except Exception as e:
            util_exceptions.ignore_exception('cluster', e)

        self._maintenance_checkpoint()
        try:
            with util_general.RecordedOperation(
                    'scheduled cluster operations',
                    None, threshold=10):
                self._run_due_scheduled_jobs()
        except MaintenancePassAbandoned:
            raise
        except Exception as e:
            util_exceptions.ignore_exception('cluster', e)

        # _run_due_scheduled_jobs() above and the cleanup below are unbounded
        # maintenance phases; check between them so a slow scheduled task
        # does not eat the whole watchdog budget before the cleanup's own
        # per-loop checkpoints start, and so a stop requested during the
        # scheduled jobs does not start the cleanup.
        self._maintenance_checkpoint()
        try:
            with util_general.RecordedOperation(
                    'cluster wide cleanup', None, threshold=10):
                self._cluster_wide_cleanup(last_loop_run)
        except MaintenancePassAbandoned:
            raise
        except Exception as e:
            util_exceptions.ignore_exception('cluster', e)

    def _register_deleted_object_jobs(self, scheduler):
        # The deleted-object sweep runs within its own
        # DELETED_OBJECT_SWEEP_SECONDS budget, rather than in a thread of its
        # own. Its cost is database commits, so a thread would only add
        # concurrency against the tier that is already the bottleneck, and
        # would need its own answer to what stops a node which has just lost
        # the election from sweeping alongside the new leader -- which this
        # loop already answers. The watchdog is petted between jobs (see
        # _run_due_scheduled_jobs), so a budget of tens of seconds is well
        # inside its window; the other one-minute jobs just run that much
        # later. The interval is 30 seconds, not a minute, because the loop
        # runs due jobs once per 60 seconds and schedule sets a job's next
        # run to its interval after the job finishes: a sweep which uses its
        # whole budget and is registered every minute is not yet due at the
        # next pass, and so runs only every other one.
        scheduler.every(30).seconds.do(
            scheduled_tasks.per_deleted_object_checks)
        scheduler.every(60).minutes.do(
            scheduled_tasks.publish_deleted_object_backlog)

    # Every leader-only metric this daemon publishes, and the call
    # which stops it publishing. They are listed in one place because
    # the failure they share is invisible: a demoted node which keeps
    # answering contradicts whichever node takes over, and an alert on
    # a gauge nothing will ever write again fires forever against work
    # this node is no longer doing. Each entry's own reasoning is in
    # the function it names. A new leader-only gauge belongs here, and
    # test_demotion_stops_publishing_every_leader_metric is what says
    # so when it is forgotten.
    LEADER_METRIC_RESETS = (
        'clear_scheduler_capacity_metrics',
        'clear_sweep_failure_metrics',
        'clear_deleted_object_metrics',
        'clear_namespace_key_health_metrics',
        'clear_unclaimed_metrics',
    )

    def _stop_publishing_leader_metrics(self):
        """Stop answering for the metrics only the leader publishes."""
        for name in self.LEADER_METRIC_RESETS:
            getattr(scheduled_tasks, name)()

    def _run_inner(self):
        last_defer_message = 0

        # Initialised here, outside the election loop below, and the
        # unguarded-capacity check now depends on that: the first
        # maintenance pass after any election finds
        # now - last_loop_run >= 60 true and therefore runs immediately,
        # which is the only reason it is safe for
        # _force_capacity_reconcile_if_unguarded() to live in that pass
        # rather than on the election path. Do not move it inside the
        # loop.
        last_loop_run = 0

        # Set up the maintenance schedule once, for the life of the
        # daemon, rather than on each election. schedule.every() appends
        # to a module-global job list and computes each job's next run
        # from the moment it is registered, so registering inside the
        # election loop had two problems: a node elected twice ran every
        # task twice per cadence (three times after a third election, and
        # so on), and re-registering restarted every period from zero, so
        # on a cluster where the maintenance lock changes hands often the
        # long-period tasks -- prune_events daily, reconcile_orphaned
        # _objects hourly -- could go indefinitely without ever running.
        # Registering once fixes both: run_pending() below is only called
        # while elected, so an idle node still does no maintenance, but
        # the timers are continuous and a newly elected node promptly
        # runs whatever fell due while it was idle.
        #
        # Continuous timers are still process-local, though, so three
        # tasks are additionally anchored to a persisted cluster-wide
        # last-run stamp (see _register_anchored_job) so that a process
        # restart does not restart their period from zero either. Two
        # are anchored because their period outlives the daemon (issue
        # 3869); the capacity reconciler is anchored because it is the
        # only thing which creates the rows admission guards against,
        # and a process-local timer left a new cluster with no guard at
        # all for five minutes (issue 4087).
        self._anchored_jobs = []
        schedule.every(1).minutes.do(
            scheduled_tasks.log_cluster_queue_lengths)
        schedule.every(1).minutes.do(
            scheduled_tasks.reap_stuck_cluster_operation_jobs)
        # Its own period is what the pass uses to decide which rows
        # crossed the threshold since the last one, so it is read from
        # there rather than written twice.
        schedule.every(
            scheduled_tasks.UNCLAIMED_REPORT_INTERVAL).seconds.do(
                scheduled_tasks.report_unclaimed_cluster_operation_jobs)
        schedule.every(5).minutes.do(
            scheduled_tasks.per_blob_checks)
        schedule.every(5).minutes.do(
            scheduled_tasks.per_instance_checks_and_usage)
        self._register_deleted_object_jobs(schedule)
        schedule.every(15).minutes.do(
            scheduled_tasks.reap_expired_namespace_keys)
        schedule.every(15).minutes.do(
            scheduled_tasks.publish_namespace_key_health)
        schedule.every(15).minutes.do(
            scheduled_tasks.reap_federation_records)
        self._capacity_reconcile_job = self._register_anchored_job(
            schedule.every(5).minutes, 'reconcile_scheduler_capacity',
            scheduled_tasks.reconcile_scheduler_capacity)
        self._register_anchored_job(
            schedule.every(60).minutes, 'reconcile_orphaned_objects',
            scheduled_tasks.reconcile_orphaned_objects)
        self._register_anchored_job(
            schedule.every(60).minutes, 'reconcile_namespace_trust',
            scheduled_tasks.reconcile_namespace_trust)
        self._register_anchored_job(
            schedule.every(60).minutes,
            'reconcile_instance_address_reservations',
            scheduled_tasks.reconcile_instance_address_reservations)
        self._register_anchored_job(
            schedule.every(1).days, 'prune_events',
            scheduled_tasks.prune_events)

        while daemon.check_abort_path(self.abort_path):
            util_concurrency.set_thread_name('idle')
            LOG.debug('This cluster thread is now idle and awaiting election')
            self._await_election()

            util_concurrency.set_thread_name('active')
            LOG.debug('This cluster thread is now active')

            # Anchor the long-period jobs to the cluster-wide record of
            # when they last ran, wherever they ran. Guarded on
            # is_elected because _await_election also returns on the
            # abort path, where a database read would only delay
            # shutdown.
            if self.is_elected:
                self._anchor_scheduled_jobs()

                # Forget which unguarded condition we last forced a
                # capacity reconcile for. A node taking over maintenance
                # has no reason to trust the previous holder's
                # observations, and the check itself runs from the
                # maintenance pass below rather than from here.
                self._forced_capacity_reconcile_for = None

            # And then do regular cluster maintenance things
            while self.is_elected and not os.path.exists(self.abort_path):
                # This elected loop sleeps via lock.lost_event.wait() rather
                # than idle(), so it must pet the systemd watchdog itself
                # (rate-limited internally) to stay alive between maintenance
                # passes and during the cleanup below. For the same reason it
                # must poll its own daemon state row (also rate-limited
                # internally): an externally written stop request -- sf-ctl
                # stop cluster -- is only noticed by check_daemon_state(),
                # and without this call the elected node ignored it until it
                # lost election (issue 3874). The wait below bounds the
                # added stop latency at ELECTED_LOOP_POLL_SECONDS, inside
                # TimeoutStopSec=30s.
                self.pet_watchdog()
                self.check_daemon_state()

                # An unstable cluster (mixed object versions during an
                # upgrade, or no fresh node metrics at all just after a
                # whole-cluster restart) defers maintenance, but we stay
                # elected and keep the lock while we re-check on every
                # pass. Deferring by re-entering the election used to
                # orphan the held lock object -- its refresher thread
                # kept renewing the lease forever, so the daemon
                # deadlocked against itself and all cluster maintenance
                # silently stopped (issue 3802).
                if not self.cluster_stable():
                    if time.time() - last_defer_message > 10:
                        LOG.info('Cluster not yet stable, deferring maintenance')
                        last_defer_message = time.time()

                else:
                    now = time.time()
                    if now - last_loop_run >= 60:
                        # Placement onto a node with no capacity row is
                        # admitted against nothing, so re-ask that
                        # question every maintenance pass rather than
                        # once per election -- on a cold cluster no
                        # hypervisor has published metrics by the time
                        # election happens. This sits ahead of
                        # _run_due_scheduled_jobs() so a pass forced
                        # here runs in this same maintenance pass. Note
                        # it is now behind cluster_stable(), which
                        # compares object versions across nodes and
                        # reads no metric freshness at all, so it defers
                        # this check during a mixed-version upgrade.
                        try:
                            self._maintenance_pass(last_loop_run)
                        except MaintenancePassAbandoned:
                            LOG.info('Stopping, so abandoning this maintenance '
                                     'pass; the next pass picks up the rest')
                            break

                        last_loop_run = now

                # Sleep up to ELECTED_LOOP_POLL_SECONDS. Wakes early if
                # the background refresher reports our lease was stolen,
                # OR when the timeout fires so the outer ``not
                # os.path.exists(self.abort_path)`` check runs again. The
                # maintenance work above is gated at 60 s; this short
                # poll is just so SIGTERM during a quiet period gets
                # observed inside the systemd ``TimeoutStopSec=30s``
                # budget (the old wait(60) parked past it and got
                # SIGKILLed).
                if self.lock.lost_event.wait(ELECTED_LOOP_POLL_SECONDS):
                    LOG.warning(
                        'Cluster maintenance lock lost; re-entering election')
                    self.is_elected = False

            # No longer the leader (lock lost, or shutting down).
            self._stop_publishing_leader_metrics()

        # Stop being the cluster maintenance node if we were. Release
        # may raise LockNotHeld if our lease has lapsed -- swallow it,
        # the row is gone either way.
        if self.lock and self.lock.is_acquired():
            try:
                self.lock.release()
            except exceptions.LockNotHeld:
                ...


def main():
    util_exceptions.install_exception_tracking()
    daemon.write_pid_file('cluster')
    m = Monitor('cluster')
    m.run()

    daemon.force_clean_exit()
