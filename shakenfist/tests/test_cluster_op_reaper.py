# Copyright 2026 Michael Still and contributors
#
# Tests for the stuck-job reaper. The reaper walks mariadb
# work_queue rows whose claim has gone stale and either returns
# them to the queue or rejects them after max_attempts claims.

import time
from unittest import mock

from prometheus_client import REGISTRY

from shakenfist.config import config
from shakenfist.daemons.cluster import scheduled_tasks
from shakenfist.exceptions import InvalidStateException
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


def _counter_value(name):
    return REGISTRY.get_sample_value(name) or 0.0


class StuckJobReaperTestCase(base.ShakenFistTestCase):
    """Exercises the reaper against MockMariaDB's work_queue_store."""

    def setUp(self):
        super().setUp()

        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

        self.config_patches = [
            mock.patch.object(
                config, 'CLUSTER_OP_STUCK_THRESHOLD', 1800),
            mock.patch.object(
                config, 'CLUSTER_OP_MAX_ATTEMPTS', 5),
        ]
        for p in self.config_patches:
            p.start()
            self.addCleanup(p.stop)

        self.requeued_start = _counter_value(
            'cluster_op_reaper_requeued_total')
        self.rejected_start = _counter_value(
            'cluster_op_reaper_rejected_total')
        self.orphaned_start = _counter_value(
            'cluster_op_reaper_orphaned_total')

    def _add_row(self, row_id, queue_name, claimed_at,
                 claimed_by='worker-a', attempts=1, payload=None):
        row = {
            'id': row_id,
            'queue_name': queue_name,
            'scheduled_at': claimed_at - 5.0,
            'claimed_at': claimed_at,
            'claimed_by': claimed_by,
            'attempts': attempts,
            'payload': payload or {},
            'created_at': claimed_at - 10.0,
        }
        self.mock_mariadb.work_queue_store.append(row)
        return row

    def _requeued_delta(self):
        return (_counter_value('cluster_op_reaper_requeued_total')
                - self.requeued_start)

    def _rejected_delta(self):
        return (_counter_value('cluster_op_reaper_rejected_total')
                - self.rejected_start)

    def _orphaned_delta(self):
        return (_counter_value('cluster_op_reaper_orphaned_total')
                - self.orphaned_start)

    def _add_op_state(self, op_uuid, operation_type='net_op',
                      state_value='queued', update_time=None):
        """Seed an operation's object_states row in the mock store."""
        if update_time is None:
            update_time = time.time() - 3600.0
        self.mock_mariadb.mariadb_states[
            f'{operation_type}/{op_uuid}'] = {
            'object_type': operation_type,
            'object_uuid': op_uuid,
            'state_value': state_value,
            'update_time': update_time,
            'message': None,
        }

    def test_empty_store_is_a_noop(self):
        scheduled_tasks.reap_stuck_cluster_operation_jobs()
        self.assertEqual(0, self._requeued_delta())
        self.assertEqual(0, self._rejected_delta())

    def test_fresh_claim_is_skipped(self):
        now = time.time()
        row = self._add_row(
            row_id=1, queue_name='q', claimed_at=now - 1.0,
            attempts=1)

        scheduled_tasks.reap_stuck_cluster_operation_jobs()

        self.assertEqual(0, self._requeued_delta())
        self.assertEqual(0, self._rejected_delta())
        # Row untouched.
        self.assertEqual(row['claimed_at'], now - 1.0)

    def test_stuck_under_max_attempts_is_requeued(self):
        now = time.time()
        row = self._add_row(
            row_id=42, queue_name='q',
            claimed_at=now - 3600.0, attempts=2,
            payload={
                'operation_type': 'node_blob_op',
                'operation_uuid': 'aaaa',
            })

        scheduled_tasks.reap_stuck_cluster_operation_jobs()

        self.assertEqual(1, self._requeued_delta())
        self.assertEqual(0, self._rejected_delta())
        # The reaper clears claim but does NOT touch attempts.
        self.assertIsNone(row['claimed_at'])
        self.assertIsNone(row['claimed_by'])
        self.assertEqual(2, row['attempts'])
        # And it did NOT delete the row.
        self.assertEqual(1, len(self.mock_mariadb.work_queue_store))

    @mock.patch(
        'shakenfist.daemons.cluster.scheduled_tasks.get_object_class')
    def test_stuck_at_max_attempts_is_rejected_and_errored(
            self, mock_get_class):
        mock_op = mock.MagicMock()
        mock_class = mock.MagicMock()
        mock_class.from_db.return_value = mock_op
        mock_get_class.return_value = mock_class

        now = time.time()
        self._add_row(
            row_id=42, queue_name='q',
            claimed_at=now - 3600.0, attempts=5,
            payload={
                'operation_type': 'node_blob_op',
                'operation_uuid': 'aaaa',
            })

        scheduled_tasks.reap_stuck_cluster_operation_jobs()

        self.assertEqual(0, self._requeued_delta())
        self.assertEqual(1, self._rejected_delta())
        # Row is gone.
        self.assertEqual(0, len(self.mock_mariadb.work_queue_store))
        # State transition and audit event fired on the op.
        mock_class.from_db.assert_called_once_with('aaaa')
        self.assertEqual(
            BaseClusterOperation.STATE_ERROR,
            mock_op.enter_error_state.call_args[0][0])
        self.assertIn(
            'exceeded', mock_op.enter_error_state.call_args[0][1])
        mock_op.add_event.assert_called_once()
        event_args = mock_op.add_event.call_args
        self.assertIn('exceeded', event_args[0][1])
        self.assertEqual(5, event_args.kwargs['extra']['attempts'])

    @mock.patch(
        'shakenfist.daemons.cluster.scheduled_tasks.get_object_class')
    def test_rejection_handles_invalid_state_gracefully(
            self, mock_get_class):
        # If the underlying operation is already in a terminal
        # state, the state transition raises. The reaper should
        # log and continue, not abort the whole tick.
        mock_op = mock.MagicMock()
        type(mock_op).state = mock.PropertyMock(
            side_effect=InvalidStateException('already terminal'))
        mock_class = mock.MagicMock()
        mock_class.from_db.return_value = mock_op
        mock_get_class.return_value = mock_class

        now = time.time()
        self._add_row(
            row_id=1, queue_name='q', claimed_at=now - 3600.0,
            attempts=5,
            payload={
                'operation_type': 'node_blob_op',
                'operation_uuid': 'xyz',
            })
        self._add_row(
            row_id=2, queue_name='q', claimed_at=now - 3600.0,
            attempts=2,
            payload={
                'operation_type': 'node_blob_op',
                'operation_uuid': 'pqr',
            })

        scheduled_tasks.reap_stuck_cluster_operation_jobs()

        # Row 1 was rejected (counter incremented, row deleted)
        # even though the state transition raised.
        self.assertEqual(1, self._rejected_delta())
        # Row 2 continued to be re-queued.
        self.assertEqual(1, self._requeued_delta())
        remaining_ids = [
            r['id'] for r in self.mock_mariadb.work_queue_store]
        self.assertEqual([2], remaining_ids)

    def test_persistently_crashing_job_is_rejected_on_cycle_n(self):
        # Simulates a persistently-crashing job: every cycle it
        # gets dequeued, crashes (claimed_at stays stuck), the
        # reaper notices, re-queues it. On the Nth cycle its
        # attempts column reaches CLUSTER_OP_MAX_ATTEMPTS and
        # the reaper rejects it.
        now = time.time()
        row = self._add_row(
            row_id=99, queue_name='q',
            claimed_at=now - 3600.0, attempts=1,
            payload={
                'operation_type': 'node_blob_op',
                'operation_uuid': 'crashy',
            })

        with mock.patch(
                'shakenfist.daemons.cluster.scheduled_tasks'
                '.get_object_class') as mock_get_class:
            mock_op = mock.MagicMock()
            mock_class = mock.MagicMock()
            mock_class.from_db.return_value = mock_op
            mock_get_class.return_value = mock_class

            for cycle in range(1, config.CLUSTER_OP_MAX_ATTEMPTS):
                # Row currently has attempts=cycle, under the limit.
                scheduled_tasks.reap_stuck_cluster_operation_jobs()
                # Reaper re-queued it. Now simulate "a worker
                # picked it up again and immediately crashed"
                # by advancing attempts and re-stamping
                # claimed_at into the stuck past.
                self.assertIsNone(row['claimed_at'])
                row['claimed_at'] = time.time() - 3600.0
                row['claimed_by'] = 'worker-retry'
                row['attempts'] = cycle + 1

            self.assertEqual(
                config.CLUSTER_OP_MAX_ATTEMPTS - 1,
                self._requeued_delta())
            self.assertEqual(0, self._rejected_delta())

            # Final cycle: attempts has now reached max.
            scheduled_tasks.reap_stuck_cluster_operation_jobs()

            self.assertEqual(1, self._rejected_delta())
            self.assertEqual(
                0, len(self.mock_mariadb.work_queue_store))
            self.assertEqual(
                BaseClusterOperation.STATE_ERROR,
                mock_op.enter_error_state.call_args[0][0])

    # The orphan pass (issue 4303): operations sitting in a
    # non-terminal state with no work_queue row referencing them at
    # all. The stuck-row walk cannot see these, and until the
    # enqueue-side dedup learned to skip them, ensure_mesh adopted
    # them forever.

    @mock.patch(
        'shakenfist.daemons.cluster.scheduled_tasks.get_object_class')
    def test_orphaned_op_is_errored(self, mock_get_class):
        mock_op = mock.MagicMock()
        mock_class = mock.MagicMock()
        mock_class.from_db.return_value = mock_op
        mock_get_class.return_value = mock_class

        self._add_op_state('orphan-uuid')

        scheduled_tasks.reap_stuck_cluster_operation_jobs()

        self.assertEqual(1, self._orphaned_delta())
        mock_class.from_db.assert_called_once_with('orphan-uuid')
        self.assertEqual(
            BaseClusterOperation.STATE_ERROR,
            mock_op.enter_error_state.call_args[0][0])
        self.assertIn(
            'no work queue row', mock_op.enter_error_state.call_args[0][1])
        mock_op.add_event.assert_called_once()
        event_args = mock_op.add_event.call_args
        self.assertIn('no work queue row', event_args[0][1])
        self.assertEqual(
            'queued', event_args.kwargs['extra']['orphaned_state'])

    @mock.patch(
        'shakenfist.daemons.cluster.scheduled_tasks.get_object_class')
    def test_orphaned_executing_op_is_errored(self, mock_get_class):
        mock_op = mock.MagicMock()
        mock_class = mock.MagicMock()
        mock_class.from_db.return_value = mock_op
        mock_get_class.return_value = mock_class

        self._add_op_state('orphan-uuid', state_value='executing')

        scheduled_tasks.reap_stuck_cluster_operation_jobs()

        self.assertEqual(1, self._orphaned_delta())
        self.assertEqual(
            BaseClusterOperation.STATE_ERROR,
            mock_op.enter_error_state.call_args[0][0])

    @mock.patch(
        'shakenfist.daemons.cluster.scheduled_tasks.get_object_class')
    def test_op_with_a_work_queue_row_is_not_orphaned(
            self, mock_get_class):
        self._add_op_state('live-uuid')
        row = self._add_row(
            row_id=1, queue_name='q', claimed_at=time.time(),
            claimed_by=None, attempts=0,
            payload={
                'operation_type': 'net_op',
                'operation_uuid': 'live-uuid',
            })
        # An unclaimed row is never stuck either.
        row['claimed_at'] = None

        scheduled_tasks.reap_stuck_cluster_operation_jobs()

        self.assertEqual(0, self._orphaned_delta())
        mock_get_class.assert_not_called()

    @mock.patch(
        'shakenfist.daemons.cluster.scheduled_tasks.get_object_class')
    def test_fresh_rowless_op_is_left_alone(self, mock_get_class):
        self._add_op_state('orphan-uuid', update_time=time.time() - 1.0)

        scheduled_tasks.reap_stuck_cluster_operation_jobs()

        self.assertEqual(0, self._orphaned_delta())
        mock_get_class.assert_not_called()

    @mock.patch(
        'shakenfist.daemons.cluster.scheduled_tasks.get_object_class')
    def test_orphan_transition_failure_is_tolerated(
            self, mock_get_class):
        # An orphan whose state write races a dispatcher's fold (or is
        # otherwise refused) must not abort the tick for the others.
        mock_racing_op = mock.MagicMock()
        mock_racing_op.enter_error_state.side_effect = (
            InvalidStateException('already terminal'))
        mock_op = mock.MagicMock()

        mock_class = mock.MagicMock()
        mock_class.from_db.side_effect = lambda u: {
            'racing-uuid': mock_racing_op,
            'orphan-uuid': mock_op}[u]
        mock_get_class.return_value = mock_class

        self._add_op_state('racing-uuid', update_time=time.time() - 7200.0)
        self._add_op_state('orphan-uuid', update_time=time.time() - 3600.0)

        scheduled_tasks.reap_stuck_cluster_operation_jobs()

        # Only the op that actually transitioned is counted.
        self.assertEqual(1, self._orphaned_delta())
        self.assertEqual(
            BaseClusterOperation.STATE_ERROR,
            mock_op.enter_error_state.call_args[0][0])


class UnclaimedJobReportTestCase(base.ShakenFistTestCase):
    """The pass which says when nothing is draining a queue.

    The reaper above sees rows whose claim has gone stale. A row nobody
    has claimed has no claim to go stale, so until this pass existed an
    enqueued task which was never picked up produced no event, no
    metric and no log line -- the shape issue 3493 reported.
    """

    def setUp(self):
        super().setUp()

        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

        for p in [mock.patch.object(
                config, 'CLUSTER_OP_UNCLAIMED_THRESHOLD', 300)]:
            p.start()
            self.addCleanup(p.stop)

        self.seen_start = _counter_value('cluster_op_unclaimed_total')

        self.events = mock.patch.object(
            scheduled_tasks.eventlog, 'add_event_multi')
        self.mock_events = self.events.start()
        self.addCleanup(self.events.stop)

    def _seen_delta(self):
        return _counter_value('cluster_op_unclaimed_total') - self.seen_start

    def _gauge(self):
        return REGISTRY.get_sample_value(
            'cluster_op_unclaimed_oldest_age_seconds') or 0.0

    def _add_row(self, row_id, age, payload=None, claimed=False):
        now = time.time()
        self.mock_mariadb.work_queue_store.append({
            'id': row_id,
            'queue_name': 'a-queue',
            'scheduled_at': now - age,
            'claimed_at': now - 1.0 if claimed else None,
            'claimed_by': 'worker-a' if claimed else None,
            'attempts': 1 if claimed else 0,
            'payload': payload or {},
            'created_at': now - age,
        })

    def _run(self):
        with mock.patch.object(scheduled_tasks, 'LOG') as mock_log:
            scheduled_tasks.report_unclaimed_cluster_operation_jobs()
        return mock_log

    def test_nothing_unclaimed_is_a_noop(self):
        self._add_row(1, age=9999.0, claimed=True)

        self._run()

        self.assertEqual(0, self._seen_delta())
        self.assertEqual(0, self._gauge())
        self.mock_events.assert_not_called()

    def test_a_row_within_the_threshold_is_left_alone(self):
        self._add_row(1, age=10.0)

        self._run()

        self.assertEqual(0, self._seen_delta())
        self.assertEqual(0, self._gauge())
        self.mock_events.assert_not_called()

    @mock.patch(
        'shakenfist.daemons.cluster.scheduled_tasks.get_object_class')
    def test_a_row_which_just_crossed_is_evented(self, mock_get_class):
        op = mock.MagicMock()
        op.event_references.return_value = [
            ('artifact_op', 'op-uuid'), ('artifact', 'artifact-uuid')]
        mock_get_class.return_value.from_db.return_value = op
        self._add_row(1, age=301.0, payload={
            'operation_type': 'artifact_op',
            'operation_uuid': 'op-uuid',
        })

        self._run()

        self.assertEqual(1, self._seen_delta())
        self.assertGreater(self._gauge(), 300)
        # Against the operation and the artifact a client is waiting
        # on, which is where issue 3493's reporter went looking and
        # found nothing.
        references = self.mock_events.call_args[0][1]
        self.assertEqual(
            [('artifact_op', 'op-uuid'), ('artifact', 'artifact-uuid')],
            references)
        self.assertIn('not been claimed', self.mock_events.call_args[0][2])
        extra = self.mock_events.call_args[1]['extra']
        self.assertEqual('a-queue', extra['queue_name'])
        self.assertEqual(300, extra['threshold'])

    @mock.patch(
        'shakenfist.daemons.cluster.scheduled_tasks.get_object_class')
    def test_a_row_past_the_window_is_not_evented_again(self, mock_get_class):
        # One event per row, not one per pass: a periodic re-event of
        # every row in a backlog is how a 15 minute loop over 4,151
        # rows became two thirds of a cluster's events.
        mock_get_class.return_value.from_db.return_value = mock.MagicMock()
        self._add_row(1, age=5000.0, payload={
            'operation_type': 'artifact_op',
            'operation_uuid': 'op-uuid',
        })

        self._run()

        self.assertEqual(0, self._seen_delta())
        self.mock_events.assert_not_called()
        # But the queue's state is still reported.
        self.assertGreater(self._gauge(), 4999)

    def test_the_gauge_returns_to_zero_once_the_queue_drains(self):
        # A gauge which is only ever set upwards alarms forever after
        # one backlog, so the pass has to write the zero as well as the
        # number.
        self._add_row(1, age=5000.0)
        self._run()
        self.assertGreater(self._gauge(), 4999)

        self.mock_mariadb.work_queue_store.clear()
        self._run()

        self.assertEqual(0, self._gauge())

    def test_the_gauge_reads_the_oldest_row(self):
        self._add_row(1, age=400.0)
        self._add_row(2, age=5000.0)
        self._add_row(3, age=1000.0)

        self._run()

        self.assertGreater(self._gauge(), 4999)

    def test_a_zero_threshold_disables_the_pass(self):
        # And disabled means no database call, not a call whose rows
        # are then ignored.
        self._add_row(1, age=5000.0)

        with mock.patch.object(config, 'CLUSTER_OP_UNCLAIMED_THRESHOLD', 0), \
                mock.patch.object(
                    scheduled_tasks.mariadb,
                    'list_unclaimed_work_queue_rows') as mock_list:
            self._run()

        mock_list.assert_not_called()
        self.assertEqual(0, self._seen_delta())

    def test_the_log_line_says_what_it_saw(self):
        # The aggregate is the complete statement, since the page is
        # bounded and the per-row events are not exhaustive.
        self._add_row(1, age=400.0)

        mock_log = self._run()

        fields = mock_log.with_fields.call_args[0][0]
        self.assertEqual(1, fields['rows'])
        self.assertFalse(fields['more_available'])
        self.assertEqual(['a-queue'], fields['queues'])
