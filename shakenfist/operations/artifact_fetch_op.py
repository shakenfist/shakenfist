import requests

from shakenfist_utilities import logs  # noreorder

from typing import Optional

from shakenfist.artifact import Artifact
from shakenfist.artifact import BLOB_URL
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.schema.operations import artifact_fetch_op as schema
from shakenfist.eventlog import add_event_multi
from shakenfist.exceptions import BlobFetchFailed
from shakenfist.exceptions import BlobMissing
from shakenfist.exceptions import BlobTransferSetupFailed
from shakenfist.exceptions import HTTPError
from shakenfist.exceptions import InvalidStateException
from shakenfist.exceptions import LockException
from shakenfist.exceptions import LockWaitAbandoned
from shakenfist.exceptions import TooManyMatches
from shakenfist import images
from shakenfist import mariadb
from shakenfist.instance import Instance
from shakenfist.namespace import Namespace
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.operations.baseoperation import BaseOperationException
from shakenfist.util import exceptions as util_exceptions


LOG, HANDLER = logs.setup(__name__)


class NodeBlobOpException(BaseOperationException):
    def __init__(self, op, message):
        super().__init__(message)
        self.op_type = op.object_type
        self.op_uuid = op.uuid
        self.tasks = op.tasks
        self.url = op.url
        self.instance_uuid = op.instance_uuid


class NoSuchTask(NodeBlobOpException):
    def __init__(self, op, task):
        super().__init__(op, f'no such task {task}')


class ArtifactFetchOp(BaseClusterOperation):
    object_type = schema.object_type
    initial_version = schema.initial_version
    current_version = schema.current_version

    def __init__(self, static_values):
        self.upgrade(static_values)
        super().__init__(static_values, schema)

        self.__namespace = static_values['namespace']
        self.__url = static_values['url']
        self.__instance_uuid = static_values['instance_uuid']
        # Carried by the schema model since this operation was added and
        # read by nothing until progress_token() needed it. Optional in
        # the model, so optional here.
        self.__artifact_uuid = static_values.get('artifact_uuid')

        self.log = LOG.with_fields({
            'operation_type': self.object_type,
            'operation_uuid': self.uuid,
            'namespace': self.namespace,
            'url': self.url,
            'instance_uuid': self.instance_uuid,
            'tasks': self.tasks
        })

    # Static values
    @property
    def url(self):
        return self.__url

    @property
    def instance_uuid(self):
        return self.__instance_uuid

    @property
    def namespace(self):
        return self.__namespace

    @property
    def artifact_uuid(self):
        return self.__artifact_uuid

    def dependant_gone(self) -> Optional[str]:
        """Why this fetch has nothing left to fetch for, or None.

        An image fetch is the one operation an instance delete
        deliberately leaves running: the blob is cluster wide, is mostly
        paid for already, and aborting it only stopped the operation
        recording its own result (issue 5253). That decision is about a
        fetch which is *moving bytes*. A fetch which is queued behind
        another fetch of the same artifact is moving nothing, and
        whoever holds that lock is putting a version into the very
        artifact this operation wanted, so waiting on behalf of a
        deleted instance buys the cluster nothing at all (issue 5286).

        Two things can take the reason away, and both are read live:

        * the instance whose create asked for this image. Anything
          outside ``HEALTHY_STATES`` is an instance which is on its way
          out or has already failed -- the predicate is the existing
          one rather than a second list of states, and ``delete-wait``
          counts, because the delete has been enqueued.
        * the namespace the fetch runs for. A namespace cannot be
          deleted while it has undeleted instances, so this is the
          coarser of the two and catches a fetch with no instance of its
          own as well. It matters beyond the wasted wait: ``_image_fetch``
          below resolves ``owned_from_url_or_new``, which would mint a
          new artifact in a namespace nobody owns any more (issue 4847).

        Raises rather than answering None if either read fails, as the
        dependency walk's own ``from_db()`` does: a blip is not evidence
        that anything has gone.
        """
        if self.instance_uuid:
            inst = Instance.from_db(
                self.instance_uuid, suppress_failure_audit=True)
            if inst is None:
                return f'instance {self.instance_uuid} no longer exists'
            if inst.state.value not in Instance.HEALTHY_STATES:
                return (f'instance {self.instance_uuid} is '
                        f'{inst.state.value}')

        ns = Namespace.from_db(self.namespace, suppress_failure_audit=True)
        if ns is None:
            return f'namespace {self.namespace} no longer exists'
        if ns.state.value not in Namespace.ACTIVE_STATES:
            return f'namespace {self.namespace} is {ns.state.value}'

        return None

    def progress_token(self) -> Optional[str]:
        """This fetch's live transfer progress, or None.

        An intra-cluster replication answers with the in-flight
        transfers of the blob this fetch is bringing in, as
        ``node:percentage`` pairs in a stable order, read from
        ``blob_transfers.percentage``, which the source node's
        transfers daemon updates every ten percent. It changes when any
        of them advances, so a dependant can tell a slow replication
        from a dead one (issue 4748).

        A fetch from outside the cluster is an HTTP GET with no
        ``blob_transfers`` row at all, so it answers with the byte
        count ``blob.http_fetch()`` records on the artifact as the
        download proceeds (issue 5272). Without it every external fetch
        answered None, which spends the dependant's whole silence
        budget whatever the mirror is doing: an episode of 20 to 115
        minute fetches from a throughput collapse abandoned six
        instances at around 362 seconds each, every one of them
        waiting on a fetch which went on to complete normally.

        None when there is neither: an artifact with no version yet and
        no fetch which has reported anything has nothing to show, and
        once a dependant's silence budget is spent that ends the wait
        just as an unchanged token does.

        The byte count is not cleared when a fetch ends, so the value
        read here may be what the last fetch of this artifact left
        behind. That cannot manufacture progress -- a dependant only
        resets its budget when the token *changes* -- it only costs a
        wedged fetch one extra silence budget before it is given up on,
        which ``DEPENDENCY_WAIT_CEILING`` bounds.

        A failed read raises ``DatabaseUnavailable`` rather than
        answering None, as the dependency walk's own ``from_db()`` does
        (issue 4910): the dispatcher leaves the work item claimed for
        the stuck-row reaper, so a database blip retries the wait rather
        than ending it. Only a direct MariaDB connection, which no
        dispatcher uses once a database tier is configured, answers an
        error with no rows and so with None.
        """
        if self.url and self.url.startswith(BLOB_URL):
            # A disk which named a blob outright carries it in the URL,
            # and costs nothing to read. Such a fetch is a replication
            # from within the cluster and never an HTTP GET, so a
            # transfer row is the only progress it can have.
            return self._transfer_token(self.url[len(BLOB_URL):])

        if not self.artifact_uuid:
            return None
        a = Artifact.from_db(self.artifact_uuid)
        if not a:
            return None

        # Otherwise the fetch is resolving a URL or a label. The blob an
        # intra-cluster replication copies is the artifact's most recent
        # version, which is the case issue 4748 measured; a URL with no
        # version in the cluster yet has no blob and no transfer.
        blob_uuid = a.most_recent_index.get('blob_uuid')
        if blob_uuid:
            token = self._transfer_token(blob_uuid)
            if token:
                return token

        # No transfer to read, so this is a fetch from a mirror -- the
        # first fetch of this URL, or one refreshing a version the
        # cluster already holds. Either way the bytes arriving are the
        # progress there is.
        if a.fetch_progress:
            return f'fetched:{a.fetch_progress}'

        return None

    def _transfer_token(self, blob_uuid) -> Optional[str]:
        """The in-flight transfers of a blob, or None if there are none.

        ``node:percentage`` pairs in a stable order, sorted so that the
        order two transfers of the same blob come back in cannot read as
        progress on its own.
        """
        transfers = mariadb.get_blob_transfers_for_blob(str(blob_uuid))
        if not transfers:
            return None
        return ';'.join(
            sorted(f'{t.requesting_node}:{t.percentage}' for t in transfers))

    # API
    def external_view(self):
        retval = super().external_view()
        retval.update({
            'namespace': self.namespace,
            'url': self.url,
            'instance_uuid': self.instance_uuid
        })
        return retval

    # Tasks
    def dispatch_task(self, task):
        if task not in schema.model_tasks:
            self.log.warning(f'Task {task} not in {schema.model_tasks}')
            raise NoSuchTask(self, task)

        inst = None
        if self.instance_uuid:
            inst = Instance.from_db(self.instance_uuid)

        try:
            self.__getattribute__(f'_{task.name}')(inst)
        except LockWaitAbandoned as e:
            # The wait for the artifact lock was given up on because this
            # fetch has nothing left to fetch for -- see dependant_gone().
            # Nothing was transferred and nothing failed, so neither the
            # artifact nor the instance is told anything happened to it.
            self._abandon_fetch(str(e))
        except LockException as e:
            # A lock this fetch needed was held by somebody else for the
            # whole of its timeout -- typically the artifact lock, held
            # for MAX_IMAGE_TRANSFER_SECONDS by another fetch putting a
            # version into the same artifact, slowly. That is a capacity
            # condition rather than a broken fetch, and the holder may
            # well succeed, so it is retried on the shared budget rather
            # than erroring the operation and deleting the instance on
            # the first timeout (issue 5286). The exception names the
            # lock and how long it waited, so the message does not.
            msg = f'timed out waiting for a lock: {e}'
            if not self.defer_with_backoff(reason=msg):
                self._fail_fetch(inst, msg)
        except Exception as e:
            util_exceptions.ignore_exception('artifact_fetch_op', e)
            self._fail_fetch(inst, f'failed to fetch image: {e}')

    def _abandon_fetch(self, reason):
        """End this fetch without blaming it, or anything else, for ending.

        Abort rather than error, because nothing failed: the work simply
        stopped being wanted. An operation in error carries a reason a
        client reads as a fault, and the dependants of an aborted
        operation are aborted rather than errored too.
        """
        self.add_event(
            EVENT_TYPE_AUDIT, 'abandoning image fetch, as it is no longer '
            'wanted', extra={'reason': reason})
        try:
            self.state = ArtifactFetchOp.STATE_ABORT
        except InvalidStateException:
            # Already terminal, which is to say already ended by
            # somebody else, which is the outcome this wanted anyway.
            self.add_event(EVENT_TYPE_AUDIT, 'failed to abort operation')

    def _fail_fetch(self, inst, message):
        """End this fetch in error, and tell the instance it was for.

        Every failure arm in this operation ends here, and differs only
        in the message it carries.

        The instance is told because the dependent instance start
        operation is aborted by the queue dispatcher without ever
        executing, so nothing downstream will -- without this the
        instance sits in state initial forever (issue 3494). It is not
        told if it has gone: a fetch which fails after its instance was
        deleted is a fetch whose failure cost nobody anything.
        ``enqueue_delete_due_error`` guards only against an instance
        already in ``deleted``, so without this one in ``delete-wait``
        was driven to ``delete-wait-error`` and had a second delete
        enqueued on top of the one already running (issue 5286).

        The op might not be in executing if it has been aborted because
        the instance start request which created it has been aborted.

        An unreadable database raises out of here rather than guessing,
        which leaves the work item to the stuck-row reaper. That is what
        ``enqueue_delete_due_error`` already did with the same outage --
        it only guards its own enqueue -- so this adds no new way to
        fail, and a database we cannot read is one we cannot error an
        instance into either.
        """
        if inst:
            gone = self.dependant_gone()
            if gone:
                self.add_event(
                    EVENT_TYPE_AUDIT,
                    'not erroring the instance this fetch was for, as it '
                    'has gone', extra={'reason': gone, 'error': message})
            else:
                inst.enqueue_delete_due_error(message)

        if self.state.value == ArtifactFetchOp.STATE_EXECUTING:
            self.enter_error_state(ArtifactFetchOp.STATE_ERROR, message)

    def _image_fetch(self, inst):
        try:
            # By ownership. This operation ends in add_index, which ends in
            # delete_old_versions, so it must never land on an artifact
            # belonging to a namespace other than the one it runs for. Both
            # routes which enqueue it resolve by ownership too, so in practice
            # this finds the artifact they already settled on -- but it is the
            # layer where the write actually happens, and the invariant is
            # cheaper to make true here than to keep true by inspection of
            # every caller.
            a = Artifact.owned_from_url_or_new(
                Artifact.TYPE_IMAGE, self.url, namespace=self.namespace)
        except TooManyMatches as e:
            self.add_event(
                EVENT_TYPE_AUDIT,
                (f'too many matches for URL {self.url} in namespace '
                 f'{self.namespace}'))
            raise e

        add_event_multi(
            EVENT_TYPE_AUDIT,
            [self, a],
            (f'URL {self.url} in namespace {self.namespace} maps to artifact '
             f'{a.uuid}.'))

        try:
            images.ImageFetchHelper(
                inst, a, abandon_if=self.dependant_gone).get_image()
            a.add_event(EVENT_TYPE_AUDIT, 'artifact fetch complete')

        except (BlobFetchFailed, BlobMissing, BlobTransferSetupFailed) as e:
            # Replicating a blob from within the cluster failed -- for
            # example every source node timed out awaiting our transfer
            # connection because this node was too loaded to connect
            # (issue 3494). This is usually transient, so retry with
            # backoff before erroring out.
            msg = str(e)
            if self.defer_with_backoff(reason=msg):
                a.add_event(
                    EVENT_TYPE_AUDIT,
                    'transient blob replication failure, will retry',
                    extra={
                        'message': msg,
                        'defer_count': self.current_defer_count + 1
                    })
                return

            # Unlike an upstream fetch failure, a replication failure does
            # not mean the artifact itself is bad -- other nodes still hold
            # valid copies -- so only error the artifact if it has never had
            # a good version.
            if a.state.value in [Artifact.STATE_INITIAL,
                                 Artifact.STATE_CREATING]:
                a.enter_error_state(Artifact.STATE_ERROR, msg)

            self._fail_fetch(
                inst, f'failed to replicate image to target node: {msg}')

        except (HTTPError, requests.exceptions.RequestException,
                requests.exceptions.ConnectionError) as e:
            # Clean common problems to store in events. These used to test
            # str.find() truthiness, which is -1 (true) when the substring
            # is absent, so every failure was classified as a DNS error.
            msg = str(e)
            if ('Name or service not known' in msg or
                    'No address associated with hostname' in msg):
                msg = 'DNS error'

            # If the artifact has previously downloaded successfully, then
            # a source which cannot be reached -- a transient upstream
            # outage, or a source which has been removed entirely -- must
            # not break instances we can serve from the cached version.
            # Falling back means actually fetching that version, which
            # might not be local to this node, not just declaring it
            # usable (issue 3603).
            if a.state.value not in [Artifact.STATE_INITIAL,
                                     Artifact.STATE_CREATING]:
                try:
                    images.ImageFetchHelper(
                        inst, a, abandon_if=self.dependant_gone).get_image(
                            cached_only=True)
                    a.add_event(
                        EVENT_TYPE_AUDIT,
                        'updating image failed, using already cached version',
                        extra={'message': msg})
                    return
                except LockWaitAbandoned:
                    # Not a failure of the cached copy: the wait for the
                    # lock was abandoned because this fetch is no longer
                    # wanted at all. Recording it as an unusable cache and
                    # deferring would bury the only interesting fact.
                    raise
                except Exception as cache_error:
                    a.add_event(
                        EVENT_TYPE_AUDIT,
                        ('updating image failed and the cached version was '
                         'not usable'),
                        extra={
                            'message': msg,
                            'cache_error': str(cache_error)
                        })

            # Transient network/upstream failures are common during
            # OS patch reboots and brief upstream outages. Retry a
            # handful of times before declaring the artifact dead.
            if self.defer_with_backoff(reason=msg):
                a.add_event(
                    EVENT_TYPE_AUDIT,
                    'transient fetch failure, will retry',
                    extra={
                        'message': msg,
                        'defer_count': self.current_defer_count + 1
                    })
                return

            # As with the replication failures above, an unreachable
            # source does not make an artifact with a good version bad.
            if a.state.value in [Artifact.STATE_INITIAL,
                                 Artifact.STATE_CREATING]:
                a.enter_error_state(Artifact.STATE_ERROR, msg)

            self._fail_fetch(inst, f'failed to fetch image: {msg}')
