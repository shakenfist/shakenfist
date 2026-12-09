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
from shakenfist.exceptions import TooManyMatches
from shakenfist import images
from shakenfist import mariadb
from shakenfist.instance import Instance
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

    def progress_token(self) -> Optional[str]:
        """This fetch's live transfer progress, or None.

        Issue 4748. A fetch which is replicating a blob from another
        node in the cluster can take as long as the blob is large and
        the source is slow -- a 443 MB blob crossing sfcbr at 0.46 MB/s
        took 675 seconds, where its dependant's whole budget was 355.5
        -- so the dependants of a fetch need to be able to tell a slow
        transfer from a dead one. The transfers daemon on the source
        node already writes the answer: ``blob_transfers.percentage``,
        updated every ten percent.

        The reply is the set of in-flight transfers of the blob this
        fetch is bringing in, as ``node:percentage`` pairs in a stable
        order. It changes when any of them advances, which is all
        ``dependency_wait_exhausted()`` compares.

        None, meaning "no progress to show", is returned whenever there
        is no transfer to read: a fetch from outside the cluster has no
        ``blob_transfers`` row (it is an HTTP GET, and its slowness is
        a different problem), and an artifact with no version yet has
        no blob to transfer. In both cases the dependant's budget
        behaves exactly as it did before this existed.

        Two reads at most, and ``dependency_wait_exhausted()`` only
        asks once a dependant's budget has run out -- about once per
        six minutes per waiting operation -- so this adds no fixed-rate
        polling to the database tier.
        """
        blob_uuid = self._transferring_blob_uuid()
        if not blob_uuid:
            return None

        transfers = mariadb.get_blob_transfers_for_blob(str(blob_uuid))
        if not transfers:
            return None

        # Sorted so that the order two transfers of the same blob come
        # back in cannot read as progress on its own.
        return ';'.join(
            sorted(f'{t.requesting_node}:{t.percentage}' for t in transfers))

    def _transferring_blob_uuid(self):
        """Which blob this fetch is bringing in, if that is knowable.

        A disk which named a blob outright carries it in the URL, and
        costs nothing to read. Otherwise the fetch is resolving a URL
        or a label, and the blob is the artifact's most recent version
        -- which is the one an intra-cluster replication copies, and
        the case issue 4748 measured. A URL with no version in the
        cluster yet has no blob and no transfer, and says so.
        """
        if self.url and self.url.startswith(BLOB_URL):
            return self.url[len(BLOB_URL):]

        if not self.artifact_uuid:
            return None

        a = Artifact.from_db(self.artifact_uuid)
        if not a:
            return None
        return a.most_recent_index.get('blob_uuid')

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
        except Exception as e:
            util_exceptions.ignore_exception('artifact_fetch_op', e)

            # A failure here must also drive the instance to an error state.
            # The dependent instance start operation is aborted by the queue
            # dispatcher without ever executing, so nothing downstream will --
            # without this the instance sits in state initial forever
            # (issue 3494).
            if inst:
                inst.enqueue_delete_due_error(f'failed to fetch image: {e}')

            # The op might not be in executing if it has been aborted because
            # the instance start request which created it has been aborted.
            if self.state.value == ArtifactFetchOp.STATE_EXECUTING:
                self.enter_error_state(
                    ArtifactFetchOp.STATE_ERROR,
                    f'failed to fetch image: {e}')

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
            images.ImageFetchHelper(inst, a).get_image()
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

            if inst:
                inst.enqueue_delete_due_error(
                    f'failed to replicate image to target node: {msg}')

            # The op might not be in executing if it has been aborted
            # because the instance start request which created it has been
            # aborted.
            if self.state.value == ArtifactFetchOp.STATE_EXECUTING:
                self.enter_error_state(
                    ArtifactFetchOp.STATE_ERROR,
                    f'failed to replicate image to target node: {msg}')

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
                    images.ImageFetchHelper(inst, a).get_image(
                        cached_only=True)
                    a.add_event(
                        EVENT_TYPE_AUDIT,
                        'updating image failed, using already cached version',
                        extra={'message': msg})
                    return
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

            if inst:
                inst.enqueue_delete_due_error(
                    f'failed to fetch image: {msg}')

            # The op might not be in executing if it has been aborted
            # because the instance start request which created it has been
            # aborted.
            if self.state.value == ArtifactFetchOp.STATE_EXECUTING:
                self.enter_error_state(
                    ArtifactFetchOp.STATE_ERROR,
                    f'failed to fetch image: {msg}')
