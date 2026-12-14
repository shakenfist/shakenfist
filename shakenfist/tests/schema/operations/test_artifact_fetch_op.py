from unittest import mock
from uuid import uuid4

from pydantic import ValidationError

from shakenfist.artifact import Artifact
from shakenfist.constants import OBJECT_NAMES_TO_CLASSES
from shakenfist.constants import OPERATION_NAMES_TO_CLASSES
from shakenfist.exceptions import BlobFetchFailed
from shakenfist.exceptions import BlobMissing
from shakenfist.exceptions import BlobTransferSetupFailed
from shakenfist.exceptions import HTTPError
from shakenfist.exceptions import LockException
from shakenfist.exceptions import LockWaitAbandoned
from shakenfist.instance import Instance
from shakenfist.namespace import Namespace
from shakenfist.schema.operations.artifact_fetch_op import create_and_enqueue
from shakenfist.schema.operations.artifact_fetch_op import current_version
from shakenfist.schema.operations.artifact_fetch_op import model
from shakenfist.schema.operations.artifact_fetch_op import model_tasks
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.operations.baseclusteroperation import dependency
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.operations.artifact_fetch_op import ArtifactFetchOp
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class ArtifactFetchOpTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

    def test_model(self):
        u1 = str(uuid4())
        u2 = str(uuid4())
        u3 = str(uuid4())

        d = model(
            uuid=u1,
            namespace='system',
            url='http://www.shakenfist.com',
            instance_uuid=None,
            priority=PRIORITY.user_facing,
            request_id=None,
            tasks=[model_tasks.image_fetch],
            depends_on=[
                dependency(
                    op_type=ObjectType.NODE_BLOB_OP,
                    op_uuid=u2
                )
            ],
            runs_after=[
                dependency(
                    op_type=ObjectType.NODE_BLOB_OP,
                    op_uuid=u3
                )
            ],
            version=current_version
        )

        serialized = d.model_dump(mode='json')
        self.assertEqual(u1, serialized['uuid'])
        self.assertEqual('system', serialized['namespace'])
        self.assertEqual('http://www.shakenfist.com', serialized['url'])
        self.assertEqual(None, serialized['instance_uuid'])
        self.assertEqual('user_facing', serialized['priority'])
        self.assertEqual(None, serialized['request_id'])
        self.assertEqual(['image_fetch'], serialized['tasks'])
        self.assertEqual(
            [
                {
                    'op_type': 'node_blob_op',
                    'op_uuid': u2
                }
            ],
            serialized['depends_on']
        )
        self.assertEqual(
            [
                {
                    'op_type': 'node_blob_op',
                    'op_uuid': u3
                }
            ],
            serialized['runs_after']
        )
        self.assertEqual(current_version, serialized['version'])

    def test_model_bad_version(self):
        u1 = str(uuid4())
        u2 = str(uuid4())
        u3 = str(uuid4())

        self.assertRaises(
            ValidationError,
            model,
            uuid=u1,
            namespace='system',
            url='http://www.shakenfist.com',
            instance_uuid=None,
            priority=PRIORITY.user_facing,
            request_id=None,
            tasks=[model_tasks.image_fetch],
            depends_on=[
                dependency(
                    op_type=ObjectType.NODE_BLOB_OP,
                    op_uuid=u2
                )
            ],
            runs_after=[
                dependency(
                    op_type=ObjectType.NODE_BLOB_OP,
                    op_uuid=u3
                )
            ],
            version=current_version + 1
        )

    @mock.patch(
        'shakenfist_utilities.random.random_id',
        return_value='asdjfhkjadsfh'
    )
    @mock.patch('time.time', return_value=123.0)
    def test_create_and_enqueue(self, _mock_time, _mock_id):
        op_type, op_uuid = create_and_enqueue(
            'system',
            'http://www.shakenfist.com',
            None,
            [model_tasks.image_fetch],
            PRIORITY.user_facing
        )

        self.assertEqual(ObjectType.ARTIFACT_FETCH_OP, op_type)

        self.assertEqual(
            {
                'artifact_uuid': None,
                'depends_on': None,
                'runs_after': None,
                'instance_uuid': None,
                'namespace': 'system',
                'priority': 'user_facing',
                'request_id': None,
                'tasks': ['image_fetch'],
                'url': 'http://www.shakenfist.com',
                'uuid': op_uuid,
                'version': 1
            },
            self.mock_mariadb.get_cluster_operation_metadata(op_uuid)
        )
        self.assertEqual(
            {
                'value': 'queued',
                'update_time': 123.0
            },
            self.mock_mariadb.get_mariadb_state('artifact_fetch_op', op_uuid)
        )
        self.assertEqual(
            {
                'operation_type': 'artifact_fetch_op',
                'operation_uuid': op_uuid
            },
            self.mock_mariadb.get_work_queue_payload(
                'any-clusteroperation-user_facing')
        )

    def test_load_from_etcd(self):
        _, op_uuid = create_and_enqueue(
            'system',
            'http://www.shakenfist.com',
            None,
            [model_tasks.image_fetch],
            PRIORITY.user_facing
        )

        afo = ArtifactFetchOp.from_db(op_uuid)
        self.assertNotEqual(None, afo)
        self.assertEqual('queued', afo.state.value)

    def test_object_mapping(self):
        self.assertTrue(
            ArtifactFetchOp.object_type in OPERATION_NAMES_TO_CLASSES)
        self.assertTrue(
            ArtifactFetchOp.object_type in OBJECT_NAMES_TO_CLASSES)


class ArtifactFetchOpResolutionTestCase(base.ShakenFistTestCase):
    """Which artifact the fetch operation writes into.

    This is where the write actually lands: get_image ends in
    add_index, and add_index ends in delete_old_versions. Both routes
    which enqueue this operation resolve by ownership before they do,
    so in practice it re-resolves to the artifact they already settled
    on -- but "in practice" is an inspection of every caller, and this
    is one line in the operation.
    """

    URL = 'https://example.com/an-image.qcow2'

    def setUp(self):
        super().setUp()

        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()
        for ns in ['system', 'owner', 'stranger']:
            self.mock_mariadb.create_namespace(ns, 'key1', '%skey' % ns)

        self.theirs = Artifact.new(
            Artifact.TYPE_IMAGE, self.URL, name='an-image',
            namespace='owner')
        self.theirs.state = Artifact.STATE_CREATED
        self.theirs.shared = True

    def _fetch_for(self, namespace):
        """Run the resolution, and report the artifact it chose.

        The download itself is stubbed: what this asks is which object
        ImageFetchHelper was pointed at, not whether it can fetch.
        """
        _, op_uuid = create_and_enqueue(
            namespace, self.URL, None, [model_tasks.image_fetch],
            PRIORITY.user_facing)
        afo = ArtifactFetchOp.from_db(op_uuid)

        with mock.patch(
                'shakenfist.operations.artifact_fetch_op.images') as images:
            afo._image_fetch(None)

        images.ImageFetchHelper.assert_called_once()
        return images.ImageFetchHelper.call_args.args[1]

    def test_a_shared_artifact_is_not_fetched_into(self):
        # The regression. Resolution by visibility landed here, and the
        # operator guide says a non-system namespace should not be able
        # to update a shared artifact.
        a = self._fetch_for('stranger')

        self.assertNotEqual(str(self.theirs.uuid), str(a.uuid))
        self.assertEqual('stranger', a.namespace)

    def test_our_own_artifact_is_fetched_into(self):
        # The control. Ownership resolution has to still find the
        # artifact the enqueueing route created, or every fetch would
        # mint a second artifact for the same URL.
        a = self._fetch_for('owner')

        self.assertEqual(str(self.theirs.uuid), str(a.uuid))


class ArtifactFetchOpFailureScaffold(base.ShakenFistTestCase):
    """Shared scaffolding for the fetch-failure test cases below. Holds
    no tests of its own."""

    URL = 'https://example.com/an-image.qcow2'
    QUEUE = 'test-clusteroperation-user_facing'

    def setUp(self):
        super().setUp()

        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()
        self.mock_mariadb.create_namespace('system', 'key1', 'systemkey')

    def _make_op(self, defer_count=0, instance_uuid=None,
                 namespace='system'):
        _, op_uuid = create_and_enqueue(
            namespace, self.URL, instance_uuid, [model_tasks.image_fetch],
            PRIORITY.user_facing)
        afo = ArtifactFetchOp.from_db(op_uuid)
        afo.state = ArtifactFetchOp.STATE_EXECUTING
        afo.queue_name = self.QUEUE
        afo.current_defer_count = defer_count
        return afo


class ArtifactFetchOpBlobReplicationFailureTestCase(
        ArtifactFetchOpFailureScaffold):
    """Blob replication failures retry with backoff, and once the retry
    budget is exhausted the instance is driven to an error state.

    Issue 3494: every replication source timed out awaiting the fetching
    node's transfer connection, the fetch op errored in under a minute
    with no retry, and the instance sat in state initial forever because
    the dependent instance start operation was aborted by the dispatcher
    without ever executing.
    """

    def _fetch_with_failure(self, afo, inst, exc):
        with mock.patch(
                'shakenfist.operations.artifact_fetch_op.images') as images:
            images.ImageFetchHelper.return_value.get_image.side_effect = exc
            afo._image_fetch(inst)

    def test_transient_replication_failure_defers(self):
        afo = self._make_op()
        inst = mock.MagicMock()

        self._fetch_with_failure(
            afo, inst, BlobFetchFailed('no connection before timeout'))

        payload = self.mock_mariadb.get_work_queue_payload(self.QUEUE)
        self.assertEqual(1, payload['defer_count'])
        self.assertEqual('queued', afo.state.value)
        inst.enqueue_delete_due_error.assert_not_called()

    def test_transfer_setup_failure_defers_too(self):
        afo = self._make_op()

        self._fetch_with_failure(
            afo, None, BlobTransferSetupFailed('state is missing'))

        payload = self.mock_mariadb.get_work_queue_payload(self.QUEUE)
        self.assertEqual(1, payload['defer_count'])
        self.assertEqual('queued', afo.state.value)

    def test_exhausted_retries_error_the_instance_and_op(self):
        afo = self._make_op(defer_count=3)
        inst = mock.MagicMock()

        self._fetch_with_failure(
            afo, inst, BlobFetchFailed('no connection before timeout'))

        inst.enqueue_delete_due_error.assert_called_once()
        self.assertEqual('error', afo.state.value)
        self.assertIsNone(self.mock_mariadb.get_work_queue_payload(self.QUEUE))

    def test_exhausted_retries_leave_a_created_artifact_alone(self):
        # The artifact is not bad just because this node could not
        # replicate its blob -- other nodes still hold valid copies.
        a = Artifact.new(
            Artifact.TYPE_IMAGE, self.URL, name='an-image',
            namespace='system')
        a.state = Artifact.STATE_CREATED

        afo = self._make_op(defer_count=3)
        self._fetch_with_failure(
            afo, None, BlobFetchFailed('no connection before timeout'))

        self.assertEqual(
            Artifact.STATE_CREATED, Artifact.from_db(str(a.uuid)).state.value)

    def test_exhausted_retries_error_a_never_fetched_artifact(self):
        a = Artifact.new(
            Artifact.TYPE_IMAGE, self.URL, name='an-image',
            namespace='system')

        afo = self._make_op(defer_count=3)
        self._fetch_with_failure(
            afo, None, BlobFetchFailed('no connection before timeout'))

        self.assertEqual(
            Artifact.STATE_ERROR, Artifact.from_db(str(a.uuid)).state.value)

    def test_unexpected_dispatch_failure_errors_the_instance(self):
        # The dispatch_task catch-all previously errored the op without
        # telling the instance, which is how issue 3494's instance was
        # abandoned in state initial.
        inst = mock.MagicMock()
        # A fetch only errors an instance which is still there to be
        # errored, so a mocked one has to say which state it is in
        # (issue 5286).
        inst.state.value = Instance.STATE_CREATING
        afo = self._make_op(instance_uuid=str(uuid4()))

        with mock.patch.object(
                ArtifactFetchOp, '_image_fetch',
                side_effect=Exception('boom')), \
            mock.patch(
                'shakenfist.operations.artifact_fetch_op.Instance.from_db',
                return_value=inst):
            afo.dispatch_task(model_tasks.image_fetch)

        inst.enqueue_delete_due_error.assert_called_once()
        self.assertEqual('error', afo.state.value)

    def test_dispatch_failure_of_an_aborted_op_stays_aborted(self):
        # An op aborted because its instance start request was aborted
        # must not be forced to error (an invalid transition), and the
        # abort must survive the failure.
        inst = mock.MagicMock()
        inst.state.value = Instance.STATE_CREATING
        afo = self._make_op(instance_uuid=str(uuid4()))
        afo.state = ArtifactFetchOp.STATE_ABORT

        with mock.patch.object(
                ArtifactFetchOp, '_image_fetch',
                side_effect=Exception('boom')), \
            mock.patch(
                'shakenfist.operations.artifact_fetch_op.Instance.from_db',
                return_value=inst):
            afo.dispatch_task(model_tasks.image_fetch)

        self.assertEqual('abort', afo.state.value)


class ArtifactFetchOpDependantGoneTestCase(ArtifactFetchOpFailureScaffold):
    """What a fetch answers when it is asked if it is still wanted.

    Issue 5286: nothing re-read the instance or the namespace during a
    thirty minute wait for the artifact lock, so a fetch spent twenty
    one minutes of it working for an instance which had already been
    deleted with its namespace.
    """

    def _instance(self, state):
        return self.mock_mariadb.create_instance(
            'an-instance', namespace='system', set_state=state)

    def test_a_healthy_instance_is_still_wanted(self):
        inst = self._instance(Instance.STATE_CREATING)
        afo = self._make_op(instance_uuid=str(inst.uuid))

        self.assertIsNone(afo.dependant_gone())

    def test_a_deleted_instance_has_gone(self):
        inst = self._instance(Instance.STATE_DELETED)
        afo = self._make_op(instance_uuid=str(inst.uuid))

        self.assertIn('is deleted', afo.dependant_gone())

    def test_an_instance_being_deleted_has_gone(self):
        # The delete has been enqueued, which is enough: nothing is going
        # to boot this instance from the image when the fetch lands.
        inst = self._instance(Instance.STATE_DELETE_WAIT)
        afo = self._make_op(instance_uuid=str(inst.uuid))

        self.assertIn('is delete-wait', afo.dependant_gone())

    def test_an_errored_instance_has_gone(self):
        inst = self._instance(Instance.STATE_CREATING_ERROR)
        afo = self._make_op(instance_uuid=str(inst.uuid))

        self.assertIn('is creating-error', afo.dependant_gone())

    def test_a_hard_deleted_instance_has_gone(self):
        afo = self._make_op(instance_uuid=str(uuid4()))

        self.assertIn('no longer exists', afo.dependant_gone())

    def test_a_fetch_with_no_instance_is_still_wanted(self):
        # The artifact API route enqueues a fetch with no instance at
        # all, and its namespace is the only thing which can take its
        # reason to exist away.
        afo = self._make_op()

        self.assertIsNone(afo.dependant_gone())

    def test_a_deleted_namespace_has_gone(self):
        # The coarser of the two checks, and the one which fired in the
        # episode: a namespace cannot be deleted while it still has
        # undeleted instances.
        self.mock_mariadb.create_namespace('tenant', 'key1', 'tenantkey')
        afo = self._make_op(namespace='tenant')
        Namespace.from_db('tenant').state = Namespace.STATE_DELETED

        self.assertIn('is deleted', afo.dependant_gone())

    def test_a_missing_namespace_has_gone(self):
        afo = self._make_op(namespace='never-existed')

        self.assertIn('no longer exists', afo.dependant_gone())


class ArtifactFetchOpLockWaitTestCase(ArtifactFetchOpFailureScaffold):
    """A fetch which could not get the artifact lock.

    Issue 5286: the lock wait's only outcome was a timeout, and the
    timeout's only outcome was the error arm -- which deletes the
    dependent instance. The holder's fetch in the reported episode went
    on to complete normally, so the deletion was the cost of waiting
    behind a slow mirror and nothing else.
    """

    def _dispatch_with(self, afo, exc, inst=None):
        with mock.patch.object(
                ArtifactFetchOp, '_image_fetch', side_effect=exc), \
            mock.patch(
                'shakenfist.operations.artifact_fetch_op.Instance.from_db',
                return_value=inst):
            afo.dispatch_task(model_tasks.image_fetch)

    def _live_instance(self):
        inst = mock.MagicMock()
        inst.state.value = Instance.STATE_CREATING
        return inst

    def test_an_abandoned_wait_aborts_and_spares_the_instance(self):
        inst = self._live_instance()
        afo = self._make_op(instance_uuid=str(uuid4()))

        self._dispatch_with(
            afo, LockWaitAbandoned(
                'Abandoned wait for lock a1 after 30.00 seconds: instance '
                'x is deleted'),
            inst=inst)

        # Abort, not error: nothing failed, the work stopped being
        # wanted. And nothing is told the instance failed, because the
        # instance going is why the wait ended.
        self.assertEqual('abort', afo.state.value)
        inst.enqueue_delete_due_error.assert_not_called()
        self.assertIsNone(self.mock_mariadb.get_work_queue_payload(self.QUEUE))

    def test_a_lock_timeout_retries_rather_than_erroring(self):
        inst = self._live_instance()
        afo = self._make_op(instance_uuid=str(uuid4()))

        self._dispatch_with(
            afo, LockException(
                'Cannot acquire lock a1, timed out after 1800.00 seconds'),
            inst=inst)

        payload = self.mock_mariadb.get_work_queue_payload(self.QUEUE)
        self.assertEqual(1, payload['defer_count'])
        self.assertEqual('queued', afo.state.value)
        inst.enqueue_delete_due_error.assert_not_called()

    def test_an_exhausted_lock_timeout_errors_the_instance_and_op(self):
        # The floor this fix does not lower: a fetch which cannot get the
        # lock for the whole of its retry budget has genuinely failed to
        # start the instance, and leaving the instance in initial forever
        # is issue 3494.
        inst = self._live_instance()
        afo = self._make_op(defer_count=3, instance_uuid=str(uuid4()))

        self._dispatch_with(
            afo, LockException(
                'Cannot acquire lock a1, timed out after 1800.00 seconds'),
            inst=inst)

        inst.enqueue_delete_due_error.assert_called_once()
        self.assertIn(
            'timed out waiting for a lock',
            inst.enqueue_delete_due_error.call_args.args[0])
        self.assertEqual('error', afo.state.value)

    def test_a_failure_after_the_instance_has_gone_spares_it(self):
        # Any failure arm, not just the lock ones: ``inst`` was read
        # before the fetch began and may be half an hour stale, so the
        # decision to error it is made against a fresh read.
        inst = mock.MagicMock()
        inst.state.value = Instance.STATE_DELETED
        afo = self._make_op(instance_uuid=str(uuid4()))

        self._dispatch_with(afo, Exception('boom'), inst=inst)

        inst.enqueue_delete_due_error.assert_not_called()
        # The operation itself still errors: it did fail.
        self.assertEqual('error', afo.state.value)

    def test_the_lock_wait_is_handed_the_dependant_check(self):
        # The plumbing, which is the half of the fix a unit test of the
        # failure arms cannot see: a fetch tells the lock how to ask
        # whether it is still wanted.
        afo = self._make_op()

        with mock.patch(
                'shakenfist.operations.artifact_fetch_op.images') as images:
            afo._image_fetch(None)

        self.assertEqual(
            afo.dependant_gone,
            images.ImageFetchHelper.call_args.kwargs['abandon_if'])


class ArtifactFetchOpUpstreamFailureTestCase(ArtifactFetchOpFailureScaffold):
    """Upstream (source URL) fetch failures fall back to the version the
    cluster has already cached when the artifact has one.

    Issue 3603: the fallback previously only logged 'using already cached
    version' without fetching anything, so a node which had never seen
    the image completed the operation with nothing in its image cache.
    It also classified every failure as a DNS error, because it tested
    str.find() truthiness (-1, and so true, when the substring is
    absent).
    """

    def test_upstream_failure_falls_back_to_cached_version(self):
        # Issue 3603: an artifact with a previously fetched good version
        # must serve instances from the cache when the source cannot be
        # reached -- and the fallback has to actually fetch the cached
        # version, because this node may never have seen it.
        a = Artifact.new(
            Artifact.TYPE_IMAGE, self.URL, name='an-image',
            namespace='system')
        a.state = Artifact.STATE_CREATED

        inst = mock.MagicMock()
        afo = self._make_op()
        with mock.patch(
                'shakenfist.operations.artifact_fetch_op.images') as images:
            get_image = images.ImageFetchHelper.return_value.get_image
            get_image.side_effect = [
                HTTPError('Failed to fetch HEAD of x (status code 404)'),
                None]
            afo._image_fetch(inst)

        self.assertEqual(
            [mock.call(), mock.call(cached_only=True)],
            get_image.call_args_list)
        inst.enqueue_delete_due_error.assert_not_called()
        self.assertIsNone(self.mock_mariadb.get_work_queue_payload(self.QUEUE))
        self.assertEqual(
            Artifact.STATE_CREATED, Artifact.from_db(str(a.uuid)).state.value)

    def test_upstream_failure_with_unusable_cache_defers(self):
        a = Artifact.new(
            Artifact.TYPE_IMAGE, self.URL, name='an-image',
            namespace='system')
        a.state = Artifact.STATE_CREATED

        afo = self._make_op()
        with mock.patch(
                'shakenfist.operations.artifact_fetch_op.images') as images:
            get_image = images.ImageFetchHelper.return_value.get_image
            get_image.side_effect = [
                HTTPError('Failed to fetch HEAD of x (status code 404)'),
                BlobMissing('no cached version to fall back to')]
            afo._image_fetch(None)

        payload = self.mock_mariadb.get_work_queue_payload(self.QUEUE)
        self.assertEqual(1, payload['defer_count'])
        self.assertEqual('queued', afo.state.value)

    def test_upstream_failure_exhausted_leaves_created_artifact_alone(self):
        # Exhausting the retry budget errors the instance and the op, but
        # not an artifact which still has a good version -- the source
        # being gone does not make the cached copies bad.
        a = Artifact.new(
            Artifact.TYPE_IMAGE, self.URL, name='an-image',
            namespace='system')
        a.state = Artifact.STATE_CREATED

        inst = mock.MagicMock()
        afo = self._make_op(defer_count=3)
        with mock.patch(
                'shakenfist.operations.artifact_fetch_op.images') as images:
            get_image = images.ImageFetchHelper.return_value.get_image
            get_image.side_effect = [
                HTTPError('Failed to fetch HEAD of x (status code 404)'),
                BlobMissing('no cached version to fall back to')]
            afo._image_fetch(inst)

        inst.enqueue_delete_due_error.assert_called_once()
        self.assertIn(
            'status code 404',
            inst.enqueue_delete_due_error.call_args.args[0])
        self.assertEqual('error', afo.state.value)
        self.assertEqual(
            Artifact.STATE_CREATED, Artifact.from_db(str(a.uuid)).state.value)

    def test_upstream_failure_of_never_fetched_artifact_skips_fallback(self):
        # An artifact with no good version has nothing to fall back to,
        # and once retries are exhausted it is errored as before.
        a = Artifact.new(
            Artifact.TYPE_IMAGE, self.URL, name='an-image',
            namespace='system')

        afo = self._make_op(defer_count=3)
        with mock.patch(
                'shakenfist.operations.artifact_fetch_op.images') as images:
            get_image = images.ImageFetchHelper.return_value.get_image
            get_image.side_effect = HTTPError(
                'Failed to fetch HEAD of x (status code 404)')
            afo._image_fetch(None)

        self.assertEqual([mock.call()], get_image.call_args_list)
        self.assertEqual('error', afo.state.value)
        errored = Artifact.from_db(str(a.uuid))
        self.assertEqual(Artifact.STATE_ERROR, errored.state.value)
        self.assertIn('status code 404', errored.error)

    def test_dns_errors_are_still_classified(self):
        # The str.find() truthiness bug classified every failure as a DNS
        # error; real DNS failures must still be cleaned for the event log.
        a = Artifact.new(
            Artifact.TYPE_IMAGE, self.URL, name='an-image',
            namespace='system')

        afo = self._make_op(defer_count=3)
        with mock.patch(
                'shakenfist.operations.artifact_fetch_op.images') as images:
            get_image = images.ImageFetchHelper.return_value.get_image
            get_image.side_effect = HTTPError(
                'gaierror: [Errno -2] Name or service not known')
            afo._image_fetch(None)

        self.assertEqual(
            'DNS error', Artifact.from_db(str(a.uuid)).error)
