# Copyright 2026 Michael Still and contributors
#
# A blob with a pending cluster operation against it is not reapable.
#
# The reapers delete an unreferenced blob 300 seconds after
# last_used or fetched_at. http_fetch() keeps last_used moving while
# bytes flow (issue 4000), but that only covers a writer which is
# already running and remembers to tick: an operation sitting in the
# queue ticks nothing, and queue latency alone can outlast the grace
# period, so the blob was deleted before the work which would attach
# its reference ever started (issue 5182).
#
# The guard is has_pending_cluster_operation_target(), which excludes
# operations whose every task is observational. The first class here
# drives the real enqueue path and the real reader over sqlite -- rather
# than mocking the answer -- so it also pins that classification for the
# two production blob tasks: a queued ensure_local holds a blob, and a
# queued verify_size_and_checksum does not. The second mocks the answer
# to reach the arms that would cost more to set up than they are worth.
#
# The cluster daemon's own blob reaper takes the same guard, and is
# covered in test_daemon_cluster_blob_reaper.

import time
from unittest import mock

from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.daemons.cluster import scheduled_tasks as st
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.operations import node_blob_op
from shakenfist.schema.operations import util as op_util
from shakenfist.tests import base
from shakenfist.tests.test_daemon_cluster_scheduled_tasks import FakeBlob
from shakenfist.tests.test_observational_current_state import BLOB_UUID
from shakenfist.tests.test_observational_current_state import (
    ClusterOperationTablesFixture)
from shakenfist.tests.test_observational_current_state import _FakeObjectType
from shakenfist.tests.test_observational_current_state import MUTATING_OP
from shakenfist.tests.test_observational_current_state import NODE_UUID
from shakenfist.tests.test_observational_current_state import OBSERVING_OP


class BlobSweepPendingOperationTestCase(
        ClusterOperationTablesFixture, base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        while not st.BLOB_CHECKS_QUEUE.empty():
            st.BLOB_CHECKS_QUEUE.get(block=False)
        # The fixture's sqlite schema carries the cluster operation
        # tables and nothing else, so the sweep's instance-usage gate
        # reads a table which is not there. That used to answer an empty
        # usage map, which these tests silently depended on; since issue
        # 5471 the accessor raises and the gate holds every candidate.
        # The premise belongs in the test rather than in a missing table.
        mock.patch(
            'shakenfist.daemons.cluster.scheduled_tasks'
            '.instance_blob_usage', return_value={}).start()
        self.addCleanup(mock.patch.stopall)

    def _enqueue_blob_op(self, op_uuid, tasks):
        op_util.enqueue_cluster_operation(
            _FakeObjectType('NODE_BLOB_OP'),
            {
                'uuid': op_uuid,
                'node_uuid': NODE_UUID,
                'blob_uuid': BLOB_UUID,
                'priority': 'background',
                'tasks': [t.name for t in tasks],
            },
            model_class=node_blob_op.model)

    def _sweep_unreferenced_blob(self):
        """One sweep over an unreferenced blob well outside the grace period."""
        blob = FakeBlob(
            BLOB_UUID, ref_count=0,
            last_used=time.time() - 400, fetched_at=time.time() - 600)
        st.BLOB_CHECKS_QUEUE.put(blob)
        st._process_per_blob_queue(execution_limit=5)
        return blob

    def test_queued_ensure_local_stops_the_sweep_deleting_the_blob(self):
        self._enqueue_blob_op(
            MUTATING_OP, [node_blob_op.model_tasks.ensure_local])

        blob = self._sweep_unreferenced_blob()

        self.assertEqual(dbo.STATE_CREATED, blob._state_value)
        self.assertEqual([], blob.events)

    def test_queued_checksum_verification_does_not_stop_the_sweep(self):
        # Deliberate: verify_size_and_checksum only measures a replica of
        # a blob which already has its data, and it is scheduled against
        # every replica on a cadence, so counting it would stop the
        # reaper reclaiming anything. See node_blob_op.py.
        self._enqueue_blob_op(
            OBSERVING_OP, [node_blob_op.model_tasks.verify_size_and_checksum])

        blob = self._sweep_unreferenced_blob()

        self.assertEqual(dbo.STATE_DELETED, blob._state_value)
        self.assertEqual(1, len(blob.events))

    def test_completed_operation_does_not_stop_the_sweep(self):
        # The guard is "in flight", not "has ever been targeted": a blob
        # whose producing operation finished without attaching a
        # reference is still garbage.
        self._enqueue_blob_op(
            MUTATING_OP, [node_blob_op.model_tasks.ensure_local])
        self._set_op_state(MUTATING_OP, 'complete')

        blob = self._sweep_unreferenced_blob()

        self.assertEqual(dbo.STATE_DELETED, blob._state_value)


class BlobSweepPendingOperationMockedTestCase(base.ShakenFistTestCase):
    """The same guard, with the answer mocked rather than enqueued.

    These cover the arms the sqlite tests above cannot reach cheaply: the
    errored-blob retention sweep, and the assertion that the guard is
    asked only of a blob the sweep would otherwise delete.
    """

    def setUp(self):
        super().setUp()
        while not st.BLOB_CHECKS_QUEUE.empty():
            st.BLOB_CHECKS_QUEUE.get(block=False)
        self.mock_pending = mock.patch(
            'shakenfist.daemons.cluster.scheduled_tasks.mariadb'
            '.has_pending_cluster_operation_target',
            return_value=False).start()
        self.mock_usage = mock.patch(
            'shakenfist.daemons.cluster.scheduled_tasks'
            '.instance_blob_usage', return_value={}).start()
        self.addCleanup(mock.patch.stopall)

    @mock.patch('shakenfist.daemons.cluster.scheduled_tasks.nbo_schema.create_and_enqueue')
    @mock.patch('shakenfist.daemons.cluster.scheduled_tasks.mariadb.get_cluster_operation_targets_for_object')
    @mock.patch('shakenfist.daemons.cluster.scheduled_tasks.mariadb.get_blob_hashes')
    def test_zero_ref_count_with_pending_operation_is_not_deleted(
            self, mock_get_hashes, mock_get_targets,
            mock_create_and_enqueue):
        """A blob an operation is still working on is not reapable.

        Issue 5182: the grace period is measured from last_used, which
        only moves while a writer is running and remembering to tick. An
        operation which has been enqueued but not started ticks nothing,
        and queue latency alone can outlast the grace period, so the
        sweep would delete the blob the operation is about to write to.
        """
        self.mock_pending.return_value = True
        blob = FakeBlob(BLOB_UUID, ref_count=0)
        st.BLOB_CHECKS_QUEUE.put(blob)

        st._process_per_blob_queue(execution_limit=5)

        self.assertEqual(dbo.STATE_CREATED, blob._state_value)
        self.assertEqual([], blob.events)
        self.mock_pending.assert_called_once_with(
            ObjectType.BLOB, BLOB_UUID)

    @mock.patch('shakenfist.daemons.cluster.scheduled_tasks.nbo_schema.create_and_enqueue')
    @mock.patch('shakenfist.daemons.cluster.scheduled_tasks.mariadb.get_cluster_operation_targets_for_object')
    @mock.patch('shakenfist.daemons.cluster.scheduled_tasks.mariadb.get_blob_hashes')
    def test_errored_blob_with_pending_operation_is_not_deleted(
            self, mock_get_hashes, mock_get_targets,
            mock_create_and_enqueue):
        """The retention sweep is a reaper too, and takes the same guard.

        An errored blob is the state a failed writer leaves behind, and
        a retry targeting it is a pending operation. Deleting under that
        retry is the same data loss as deleting under the first attempt.
        """
        self.mock_pending.return_value = True
        blob = FakeBlob(
            BLOB_UUID, state='error', ref_count=0,
            state_update_time=time.time() - st.BLOB_ERROR_RETENTION - 1)
        st.BLOB_CHECKS_QUEUE.put(blob)

        st._process_per_blob_queue(execution_limit=5)

        self.assertEqual(dbo.STATE_ERROR, blob._state_value)
        self.assertEqual([], blob.events)

    @mock.patch('shakenfist.daemons.cluster.scheduled_tasks.nbo_schema.create_and_enqueue')
    @mock.patch('shakenfist.daemons.cluster.scheduled_tasks.mariadb.get_cluster_operation_targets_for_object')
    @mock.patch('shakenfist.daemons.cluster.scheduled_tasks.mariadb.get_blob_hashes')
    def test_blob_within_grace_period_is_not_asked_about_operations(
            self, mock_get_hashes, mock_get_targets,
            mock_create_and_enqueue):
        # The guard costs a query, so it is asked only of a blob this
        # sweep would otherwise delete -- not of every blob it visits.
        blob = FakeBlob(
            BLOB_UUID, ref_count=0,
            last_used=time.time(), fetched_at=time.time())
        st.BLOB_CHECKS_QUEUE.put(blob)

        st._process_per_blob_queue(execution_limit=5)

        self.assertEqual(dbo.STATE_CREATED, blob._state_value)
        self.mock_pending.assert_not_called()
