# Copyright 2026 Michael Still and contributors
"""The dependency-wait silence budget, and the progress which resets it.

Issue 4748. Before this, both dispatchers gave up on a dependency at a
flat ``current_defer_count >= DEPENDENCY_DEFER_BUDGET``, which spends
355.5 seconds of wall clock and asks nothing about whether the
dependency is doing anything. A 443 MB blob transfer moving at
0.46 MB/s and a transfer which had died were given up on at exactly the
same moment, and five scheduled image rebuilds died of the first while
being indistinguishable from the second.
"""
from unittest import mock

from shakenfist.daemons.queues.workitem import dependency_defer_delay
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.operations.baseoperation import DEPENDENCY_DEFER_BUDGET
from shakenfist.operations.baseoperation import \
    DEPENDENCY_DEFER_BUDGET_SECONDS
from shakenfist.operations.baseoperation import DEPENDENCY_WAIT_CEILING
from shakenfist.operations.baseoperation import dependency_wait_exhausted
from shakenfist.operations.net_op import NetOp
from shakenfist.schema.object_state import State
from shakenfist.schema.operations import net_op as net_op_schema
from shakenfist.tests import base


OP_UUID = '11111111-1111-4111-8111-111111111111'
NETWORK_UUID = '22222222-2222-4222-8222-222222222222'
DEP_UUID = '77777777-7777-4777-8777-777777777777'
OTHER_DEP_UUID = '99999999-9999-4999-8999-999999999999'


def _make_net_op():
    return NetOp({
        'uuid': OP_UUID,
        'network_uuid': NETWORK_UUID,
        'node_uuid': None,
        'priority': 'user_facing_high_io',
        'request_id': None,
        'depends_on': None,
        'runs_after': None,
        'tasks': ['network_ensure_mesh'],
        'version': net_op_schema.current_version,
    })


def _dependency(uuid=DEP_UUID, token=None):
    dep = mock.MagicMock()
    dep.uuid = uuid
    dep.progress_token.return_value = token
    return dep


class DeferBudgetSecondsTestCase(base.ShakenFistTestCase):
    """The budget is stated in defers; this is what that costs.

    DEPENDENCY_DEFER_BUDGET_SECONDS exists because the comment above the
    budget claimed "roughly six minutes" for years while the ladder
    actually sums to 355.5s, and every triage of this issue family had
    to re-derive the real figure by hand. A constant nobody checks is
    the same comment with a different syntax, so it is checked.
    """

    def test_the_stated_seconds_are_the_ladder_it_actually_walks(self):
        spent = sum(dependency_defer_delay(n)
                    for n in range(DEPENDENCY_DEFER_BUDGET))
        self.assertAlmostEqual(DEPENDENCY_DEFER_BUDGET_SECONDS, spent,
                               places=4)

    def test_the_ceiling_is_longer_than_the_measured_worst_transfer(self):
        """Issue 4748 measured 675s from fetch executing to transfer
        complete. A ceiling under that would make the progress term
        decorative."""
        spent = sum(dependency_defer_delay(n)
                    for n in range(DEPENDENCY_WAIT_CEILING))
        self.assertGreater(spent, 675)


class ProgressTokenDefaultTestCase(base.ShakenFistTestCase):
    """The seam's default, which is what made it a no-op on landing."""

    def test_a_cluster_operation_shows_no_progress_by_default(self):
        self.assertIsNone(_make_net_op().progress_token())


class DependencyWaitExhaustedTestCase(base.ShakenFistTestCase):

    def setUp(self):
        super().setUp()
        self.get_state_patcher = mock.patch(
            'shakenfist.mariadb.get_state',
            return_value=State(value=BaseClusterOperation.STATE_QUEUED,
                               update_time=0))
        self.get_state_patcher.start()
        self.addCleanup(self.get_state_patcher.stop)

    def test_a_dependency_which_cannot_show_progress_gives_up_as_before(self):
        """The behaviour every operation had before this existed, which
        is issue 3992's bound and must stay exactly where it was."""
        op = _make_net_op()
        dep = _dependency(token=None)

        op.current_defer_count = DEPENDENCY_DEFER_BUDGET - 1
        self.assertFalse(dependency_wait_exhausted(op, dep))

        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        self.assertTrue(dependency_wait_exhausted(op, dep))

    def test_progress_resets_the_silence_budget(self):
        """The fix. A dependency past the old budget but still moving
        keeps its dependants waiting."""
        op = _make_net_op()

        op.current_defer_count = DEPENDENCY_DEFER_BUDGET - 1
        self.assertFalse(
            dependency_wait_exhausted(op, _dependency(token='10%')))

        # One more defer, and the transfer has reached 20%. Under the old
        # rule this is exactly where the wait was abandoned.
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        self.assertFalse(
            dependency_wait_exhausted(op, _dependency(token='20%')))
        self.assertEqual(DEPENDENCY_DEFER_BUDGET,
                         op.dependency_progress_seen_at)

    def test_a_dependency_which_stops_moving_still_gives_up(self):
        """The silence budget is spent from the last sign of life, not
        waived by there having once been one."""
        op = _make_net_op()

        op.current_defer_count = 5
        self.assertFalse(
            dependency_wait_exhausted(op, _dependency(token='10%')))

        # Still 10% a whole budget later: wedged, not slow.
        op.current_defer_count = 5 + DEPENDENCY_DEFER_BUDGET - 1
        self.assertFalse(
            dependency_wait_exhausted(op, _dependency(token='10%')))

        op.current_defer_count = 5 + DEPENDENCY_DEFER_BUDGET
        self.assertTrue(
            dependency_wait_exhausted(op, _dependency(token='10%')))

    def test_the_ceiling_bounds_a_dependency_which_progresses_forever(self):
        """Otherwise the fix reintroduces issue 3992 by another road."""
        op = _make_net_op()

        for n in range(0, DEPENDENCY_WAIT_CEILING, 7):
            op.current_defer_count = n
            self.assertFalse(
                dependency_wait_exhausted(op, _dependency(token=f'{n}%')))

        op.current_defer_count = DEPENDENCY_WAIT_CEILING
        self.assertTrue(dependency_wait_exhausted(
            op, _dependency(token=f'{DEPENDENCY_WAIT_CEILING}%')))

    def test_the_token_is_scoped_to_the_dependency_it_came_from(self):
        """An operation may wait on several dependencies and the walk
        stops at the first unmet one. One dependency completing and
        handing the wait to the next is progress, and two dependencies
        which happen to report the same token are not one dependency
        standing still."""
        op = _make_net_op()

        op.current_defer_count = 1
        self.assertFalse(
            dependency_wait_exhausted(op, _dependency(DEP_UUID, '50%')))
        first = op.dependency_progress_token

        op.current_defer_count = DEPENDENCY_DEFER_BUDGET + 1
        self.assertFalse(dependency_wait_exhausted(
            op, _dependency(OTHER_DEP_UUID, '50%')))
        self.assertNotEqual(first, op.dependency_progress_token)
        self.assertEqual(DEPENDENCY_DEFER_BUDGET + 1,
                         op.dependency_progress_seen_at)

    def test_an_unchanged_token_does_not_move_the_baseline(self):
        op = _make_net_op()

        op.current_defer_count = 3
        dependency_wait_exhausted(op, _dependency(token='10%'))
        self.assertEqual(3, op.dependency_progress_seen_at)

        op.current_defer_count = 4
        dependency_wait_exhausted(op, _dependency(token='10%'))
        self.assertEqual(3, op.dependency_progress_seen_at)


class ProgressRecordSurvivesADeferTestCase(base.ShakenFistTestCase):
    """The record lives in the work item, for the reason
    current_defer_count does: a dispatcher restart must not hand a
    progressing dependency a fresh silence budget, nor a wedged one."""

    def setUp(self):
        super().setUp()
        self.state_patcher = mock.patch.object(
            BaseClusterOperation, '_state_update')
        self.state_patcher.start()
        self.addCleanup(self.state_patcher.stop)

        self.add_event_patcher = mock.patch.object(
            BaseClusterOperation, 'add_event')
        self.add_event_patcher.start()
        self.addCleanup(self.add_event_patcher.stop)

        self.get_state_patcher = mock.patch(
            'shakenfist.mariadb.get_state',
            return_value=State(value=BaseClusterOperation.STATE_QUEUED,
                               update_time=0))
        self.get_state_patcher.start()
        self.addCleanup(self.get_state_patcher.stop)

        self.enqueue_patcher = mock.patch('shakenfist.mariadb.enqueue_work_item')
        self.mock_enqueue = self.enqueue_patcher.start()
        self.addCleanup(self.enqueue_patcher.stop)

    def _defer_and_read_work_item(self, op):
        op.queue_name = 'a-queue'
        op.defer(delay=1.0)
        return self.mock_enqueue.call_args.args[1]

    def test_the_record_is_carried_into_the_next_work_item(self):
        op = _make_net_op()
        op.current_defer_count = 4
        dependency_wait_exhausted(op, _dependency(token='30%'))

        work_item = self._defer_and_read_work_item(op)

        self.assertEqual(f'{DEP_UUID}:30%',
                         work_item['dep_progress_token'])
        self.assertEqual(4, work_item['dep_progress_seen_at'])

    def test_a_work_item_with_nothing_to_carry_is_unchanged(self):
        """Every operation whose dependency cannot show progress still
        enqueues the work item it always did."""
        op = _make_net_op()
        op.current_defer_count = 4
        dependency_wait_exhausted(op, _dependency(token=None))

        work_item = self._defer_and_read_work_item(op)

        self.assertNotIn('dep_progress_token', work_item)
        self.assertNotIn('dep_progress_seen_at', work_item)
