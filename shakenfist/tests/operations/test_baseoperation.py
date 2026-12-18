# Copyright 2026 Michael Still and contributors
from unittest import mock

import sqlalchemy as sa

from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import EVENT_TYPE_USAGE
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.operations.baseoperation import CannotDeferUnqueued
from shakenfist.operations.baseoperation import DEPENDENCY_DEFER_BUDGET
from shakenfist.operations.baseoperation import DEPENDENCY_FAILED_STATES
from shakenfist.operations.baseoperation import DEPENDENCY_PENDING_STATES
from shakenfist.operations.net_op import NetOp
from shakenfist.operations.node_inst_netdesc_op import NodeInstNetdescOp
from shakenfist.schema.object_state import State
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.operations import artifact_fetch_op as fetch_schema
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.schema.operations import net_op as net_op_schema
from shakenfist.schema.operations import node_inst_netdesc_op
from shakenfist.tests import base
from shakenfist.tests.test_observational_current_state import ClusterOperationTablesFixture


OP_UUID = '11111111-1111-4111-8111-111111111111'
NETWORK_UUID = '22222222-2222-4222-8222-222222222222'
NODE_UUID = '55555555-5555-4555-8555-555555555555'
OTHER_NODE_UUID = '66666666-6666-4666-8666-666666666666'
DEP_UUID = '77777777-7777-4777-8777-777777777777'
INSTANCE_UUID = '88888888-8888-4888-8888-888888888888'


class _StubOp(BaseClusterOperation):
    object_type = ObjectType.ARTIFACT_FETCH_OP
    initial_version = 1
    current_version = 1

    def __init__(self, static_values):
        self.upgrade(static_values)
        super().__init__(static_values, fetch_schema)


def _make_static_values():
    return {
        'uuid': OP_UUID,
        'priority': 'background',
        'request_id': None,
        'depends_on': None,
        'runs_after': None,
        'tasks': ['image_fetch'],
        'version': 1,
    }


def _make_net_op_static_values(tasks, node_uuid=None):
    return {
        'uuid': OP_UUID,
        'network_uuid': NETWORK_UUID,
        'node_uuid': node_uuid,
        'priority': 'user_facing_high_io',
        'request_id': None,
        'depends_on': None,
        'runs_after': None,
        'tasks': tasks,
        'version': net_op_schema.current_version,
    }


class DependencyStateClassificationTestCase(base.ShakenFistTestCase):
    """Every state a cluster operation can hold must be classified.

    Both dispatchers walk depends_on and runs_after against
    DEPENDENCY_FAILED_STATES, DEPENDENCY_PENDING_STATES and
    STATE_COMPLETE. The walks name the satisfied arm rather than
    falling through to it, so an unclassified state is held rather
    than treated as finished -- but a state added to the vocabulary and
    not classified here would then hold every dependent on it until the
    defer budget aborted them, which is a test failure's worth of
    warning (issue 4910).
    """

    @staticmethod
    def _vocabulary():
        # Every state a transition leaves from or arrives at. Today each
        # target is also a key, but a state reachable only as a target
        # is one an operation can hold, so it is counted either way.
        vocabulary = set()
        for source, targets in BaseClusterOperation.state_targets.items():
            vocabulary.add(source)
            vocabulary.update(targets or ())
        vocabulary.discard(None)
        return vocabulary

    def test_every_cluster_operation_state_is_classified(self):
        classified = (set(DEPENDENCY_FAILED_STATES)
                      | set(DEPENDENCY_PENDING_STATES)
                      | {BaseClusterOperation.STATE_COMPLETE})
        vocabulary = self._vocabulary()

        self.assertEqual(
            set(), vocabulary - classified,
            'a state no arm of the dependency walk classifies')

    def test_no_state_is_classified_twice(self):
        self.assertEqual(
            len(DEPENDENCY_FAILED_STATES) + len(DEPENDENCY_PENDING_STATES) + 1,
            len(set(DEPENDENCY_FAILED_STATES)
                | set(DEPENDENCY_PENDING_STATES)
                | {BaseClusterOperation.STATE_COMPLETE}),
            'a state is classified twice, so which arm handles it '
            'depends on the order the walk tests them in')

    def test_only_the_unreachable_base_states_are_spare(self):
        # initial and preflight are classified as pending although
        # state_targets reaches neither, because they are base-object
        # states a row could physically carry and waiting is the right
        # answer for both. Anything else spare is a classification of a
        # state no operation can hold, which is dead code.
        classified = (set(DEPENDENCY_FAILED_STATES)
                      | set(DEPENDENCY_PENDING_STATES)
                      | {BaseClusterOperation.STATE_COMPLETE})
        vocabulary = self._vocabulary()

        self.assertEqual(
            {BaseClusterOperation.STATE_INITIAL,
             BaseClusterOperation.STATE_PREFLIGHT},
            classified - vocabulary)


class DeferWithBackoffTestCase(base.ShakenFistTestCase):
    """Tests for the retry-with-backoff helper on cluster operations.

    defer() and defer_with_backoff() touch MariaDB (state, work queue)
    and the eventlog. We patch all three so we can assert purely on the
    payloads handed to mariadb.enqueue_work_item.
    """

    def setUp(self):
        super().setUp()

        self.add_event_patcher = mock.patch.object(
            BaseClusterOperation, 'add_event')
        self.add_event_patcher.start()
        self.addCleanup(self.add_event_patcher.stop)

        self.state_patcher = mock.patch.object(
            BaseClusterOperation, '_state_update')
        self.state_patcher.start()
        self.addCleanup(self.state_patcher.stop)

        self.enqueue_patcher = mock.patch(
            'shakenfist.operations.baseoperation.mariadb.enqueue_work_item')
        self.mock_enqueue = self.enqueue_patcher.start()
        self.addCleanup(self.enqueue_patcher.stop)

    def _make_op(self):
        op = _StubOp(_make_static_values())
        op.queue_name = 'test-queue'
        return op

    def test_defer_without_queue_name_raises(self):
        op = _StubOp(_make_static_values())
        self.assertRaises(CannotDeferUnqueued, op.defer)

    def test_defer_writes_initial_defer_count(self):
        op = self._make_op()
        op.defer(delay=15)

        self.mock_enqueue.assert_called_once()
        args, kwargs = self.mock_enqueue.call_args
        self.assertEqual('test-queue', args[0])
        work_item = args[1]
        self.assertEqual(OP_UUID, work_item['operation_uuid'])
        self.assertEqual(
            ObjectType.ARTIFACT_FETCH_OP, work_item['operation_type'])
        self.assertEqual(1, work_item['defer_count'])
        self.assertEqual(15, kwargs['delay'])

    def test_defer_increments_existing_defer_count(self):
        op = self._make_op()
        op.current_defer_count = 2
        op.defer(delay=42)

        work_item = self.mock_enqueue.call_args.args[1]
        self.assertEqual(3, work_item['defer_count'])

    def test_defer_with_backoff_schedules_first_retry(self):
        op = self._make_op()
        self.assertTrue(op.defer_with_backoff())

        args, kwargs = self.mock_enqueue.call_args
        self.assertEqual(15, kwargs['delay'])
        self.assertEqual(1, args[1]['defer_count'])

    def test_defer_with_backoff_uses_default_schedule_in_order(self):
        delays_seen = []
        for n in range(3):
            op = self._make_op()
            op.current_defer_count = n
            self.mock_enqueue.reset_mock()
            self.assertTrue(op.defer_with_backoff())
            delays_seen.append(self.mock_enqueue.call_args.kwargs['delay'])
        self.assertEqual([15, 30, 60], delays_seen)

    def test_defer_with_backoff_exhausts_budget(self):
        op = self._make_op()
        op.current_defer_count = 3

        self.assertFalse(op.defer_with_backoff(reason='upstream 503'))
        self.mock_enqueue.assert_not_called()

    def test_defer_with_backoff_honours_custom_delays(self):
        op = self._make_op()
        op.current_defer_count = 1

        self.assertTrue(op.defer_with_backoff(delays=(5, 10, 20, 40)))
        self.assertEqual(10, self.mock_enqueue.call_args.kwargs['delay'])

    def test_defer_event_extra_carries_numeric_delay_matching_message(self):
        op = self._make_op()
        op.defer(delay=7.5)

        args, kwargs = op.add_event.call_args
        extra = kwargs['extra']
        self.assertEqual(7.5, extra['delay'])
        # Pinned against the literal as well as against the field, so the
        # message format is anchored independently of the thing it is
        # meant to cross-check. Retained Loki history is matched on this
        # exact prose (tools/operation-timeline.py's fallback parser).
        self.assertEqual('Execution deferred for 7.5 seconds', args[1])
        self.assertEqual(
            f'Execution deferred for {extra["delay"]} seconds', args[1])

    def test_current_defer_count_starts_at_zero(self):
        # The dispatcher relies on this being a sensible default for
        # ops loaded outside the queue dispatch path.
        op = self._make_op()
        self.assertEqual(0, op.current_defer_count)


class DeferTerminalOperationTestCase(base.ShakenFistTestCase):
    """What ``defer()`` does when something ends the op underneath it.

    Both dispatchers check that an op is still runnable before they walk
    its dependencies, and that check is a read made before the walk's own
    round trips. An instance delete aborting the operations which target
    it is what lands in that window, and ``abort`` has no transition back
    to ``queued`` -- so the deferral of a ``node_inst_netdesc_op`` logged
    a traceback for what is a normal race (issue 4888, the same defect as
    issue 4722 at the sibling call site in ``execute()``).
    """

    def setUp(self):
        super().setUp()

        # The state property stands in for MariaDB: reads answer with
        # whatever was last written, and a write of ``queued`` is refused
        # while ``refuse_queued`` is set, exactly as the real transition
        # validation refuses it from ``abort``.
        self.state_value = BaseClusterOperation.STATE_QUEUED
        self.events = []
        self.refuse_queued = False

        def state_property(*args):
            if not args:
                return State(value=self.state_value, update_time=0)

            if (args[0] == BaseClusterOperation.STATE_QUEUED
                    and self.refuse_queued):
                self.state_value = BaseClusterOperation.STATE_ABORT
                self.events.append(('state', BaseClusterOperation.STATE_ABORT))
                raise exceptions.InvalidStateException(
                    'Invalid state change from %s to %s' % ('abort', 'queued'))

            self.state_value = args[0]
            self.events.append(('state', args[0]))

        self.state_patcher = mock.patch.object(
            BaseClusterOperation, 'state', new_callable=mock.PropertyMock,
            side_effect=state_property)
        self.state_patcher.start()
        self.addCleanup(self.state_patcher.stop)

        self.add_event_patcher = mock.patch.object(
            BaseClusterOperation, 'add_event')
        self.mock_add_event = self.add_event_patcher.start()
        self.addCleanup(self.add_event_patcher.stop)

        self.enqueue_patcher = mock.patch(
            'shakenfist.operations.baseoperation.mariadb.enqueue_work_item',
            side_effect=lambda *a, **kw: self.events.append(('enqueue',)))
        self.mock_enqueue = self.enqueue_patcher.start()
        self.addCleanup(self.enqueue_patcher.stop)

    def _make_op(self):
        op = _StubOp(_make_static_values())
        op.queue_name = 'test-queue'
        return op

    def _event_messages(self):
        return [c.args[1] for c in self.mock_add_event.call_args_list]

    def test_a_refused_defer_is_recorded_not_raised(self):
        self.refuse_queued = True
        op = self._make_op()
        dep = _StubOp(_make_static_values())

        op.defer(waiting_on=[dep], delay=0.2)

        # No work item: the retry would only have been discarded by the
        # next dispatch, which skips a terminal op.
        self.mock_enqueue.assert_not_called()
        # The state whoever ended this op wrote stands.
        self.assertEqual(BaseClusterOperation.STATE_ABORT, self.state_value)

        self.assertEqual(
            ['operation ended before it could be deferred, not deferring it'],
            self._event_messages())
        call = self.mock_add_event.call_args
        self.assertEqual(EVENT_TYPE_AUDIT, call.args[0])
        self.assertEqual(BaseClusterOperation.STATE_ABORT,
                         call.kwargs['extra']['state'])
        self.assertEqual(1, call.kwargs['extra']['defer_count'])
        self.assertEqual(0.2, call.kwargs['extra']['delay'])
        self.assertEqual([dep.unique_label()],
                         call.kwargs['extra']['waiting_on'])

    def test_a_defer_which_is_allowed_still_enqueues(self):
        op = self._make_op()
        op.defer(delay=0.2)

        self.mock_enqueue.assert_called_once()
        self.assertEqual(
            ['Execution deferred for 0.2 seconds'], self._event_messages())

    def test_the_state_write_precedes_the_enqueue(self):
        # A deferral from executing (an sf-net coalescing sibling, or a
        # defer_with_backoff() from inside a task) is a real transition.
        # It happens before the work item exists so that a refusal
        # enqueues nothing, and so that a failed enqueue leaves the op
        # queued -- which the next dispatch will run -- rather than
        # executing, which sf-queues skips.
        op = self._make_op()
        self.state_value = BaseClusterOperation.STATE_EXECUTING
        self.events = []

        op.defer(delay=0.2)

        self.assertEqual(
            [('state', BaseClusterOperation.STATE_QUEUED), ('enqueue',)],
            self.events)

    def test_defer_with_backoff_reports_true_for_an_ended_operation(self):
        # Deliberate: False is read by callers as "error this operation
        # out", and that error write is the very one defer() just
        # declined to make.
        self.refuse_queued = True
        op = self._make_op()

        self.assertTrue(op.defer_with_backoff(reason='terminal underneath us'))
        self.mock_enqueue.assert_not_called()


class DeferTerminalOperationSqlTestCase(
        ClusterOperationTablesFixture, base.ShakenFistTestCase):
    """The same race against the real tables and the real state machine.

    The mocked case above stubs the transition validation; this one runs
    an aborted ``node_inst_netdesc_op`` through the real ``state`` setter
    and the real work queue, so the guard is pinned against what
    ``state_targets`` actually permits rather than against a stub which
    agrees with it.
    """

    def _work_queue_rows(self, queue_name):
        work_queue = mariadb._get_work_queue_table()
        with self.engine.connect() as conn:
            return conn.execute(
                sa.select(sa.func.count())
                .select_from(work_queue)
                .where(work_queue.c.queue_name == queue_name)).scalar()

    def test_deferring_an_aborted_operation_enqueues_nothing(self):
        _, op_uuid = node_inst_netdesc_op.create_and_enqueue(
            NODE_UUID, INSTANCE_UUID, [],
            [node_inst_netdesc_op.model_tasks.instance_create],
            PRIORITY.user_facing)
        queue_name = f'{NODE_UUID}-clusteroperation-user_facing'
        self.assertEqual(1, self._work_queue_rows(queue_name))

        op = NodeInstNetdescOp.from_db(op_uuid)
        op.queue_name = queue_name
        self._set_op_state(op_uuid, BaseClusterOperation.STATE_ABORT)

        with mock.patch.object(BaseClusterOperation, 'add_event') as add_event:
            op.defer(delay=0.2)

        self.assertEqual(BaseClusterOperation.STATE_ABORT,
                         self._op_state(op_uuid))
        self.assertEqual(1, self._work_queue_rows(queue_name))
        self.assertEqual(
            ['operation ended before it could be deferred, not deferring it'],
            [c.args[1] for c in add_event.call_args_list])

    def test_deferring_a_queued_operation_enqueues_a_retry(self):
        # The floor the guard must not lower: the ordinary deferral still
        # re-queues, and queued -> queued is not a state write at all.
        _, op_uuid = node_inst_netdesc_op.create_and_enqueue(
            NODE_UUID, INSTANCE_UUID, [],
            [node_inst_netdesc_op.model_tasks.instance_create],
            PRIORITY.user_facing)
        queue_name = f'{NODE_UUID}-clusteroperation-user_facing'

        op = NodeInstNetdescOp.from_db(op_uuid)
        op.queue_name = queue_name

        with mock.patch.object(BaseClusterOperation, 'add_event') as add_event:
            op.defer(delay=0.2)

        self.assertEqual(BaseClusterOperation.STATE_QUEUED,
                         self._op_state(op_uuid))
        self.assertEqual(2, self._work_queue_rows(queue_name))
        self.assertEqual(
            ['Execution deferred for 0.2 seconds'],
            [c.args[1] for c in add_event.call_args_list])


class AbandonDependencyWaitTestCase(base.ShakenFistTestCase):
    """The give-up path for a dependency which never goes terminal.

    Issue 3992: an instance_create op re-deferred at 15 second intervals
    forever behind a stuck network op, with nothing recorded against the
    instance the client was awaiting. Once the dispatchers exhaust the
    defer budget they call abandon_dependency_wait(), which must abort
    the operation and mirror a diagnosable event onto the operation's
    target objects (which outlive the op's thirty second post-terminal
    hard delete, #3864).
    """

    def setUp(self):
        super().setUp()

        self.state_patcher = mock.patch.object(
            BaseClusterOperation, '_state_update')
        self.mock_state_update = self.state_patcher.start()
        self.addCleanup(self.state_patcher.stop)

        self.add_event_patcher = mock.patch.object(
            BaseClusterOperation, 'add_event')
        self.mock_add_event = self.add_event_patcher.start()
        self.addCleanup(self.add_event_patcher.stop)

        self.add_event_multi_patcher = mock.patch(
            'shakenfist.operations.baseoperation.eventlog.add_event_multi')
        self.mock_add_event_multi = self.add_event_multi_patcher.start()
        self.addCleanup(self.add_event_multi_patcher.stop)

        self.get_state_patcher = mock.patch(
            'shakenfist.mariadb.get_state',
            return_value=State(value=BaseClusterOperation.STATE_QUEUED,
                               update_time=0))
        self.mock_get_state = self.get_state_patcher.start()
        self.addCleanup(self.get_state_patcher.stop)

    def _make_op(self):
        op = NetOp(_make_net_op_static_values(['network_ensure_mesh']))
        op.current_defer_count = DEPENDENCY_DEFER_BUDGET
        return op

    def _make_dep_op(self):
        dep_op = mock.MagicMock()
        dep_op.object_type = 'net_op'
        dep_op.uuid = DEP_UUID
        dep_op.state.value = BaseClusterOperation.STATE_QUEUED
        return dep_op

    def test_event_names_the_dependency_and_lands_on_the_target(self):
        op = self._make_op()
        op.abandon_dependency_wait(self._make_dep_op())

        self.mock_add_event_multi.assert_called_once()
        args = self.mock_add_event_multi.call_args
        self.assertEqual(EVENT_TYPE_AUDIT, args.args[0])
        references = args.args[1]
        self.assertIn((str(ObjectType.NET_OP), OP_UUID), references)
        # The network is the op's target_fields object; the event has to
        # land there because the operation itself is hard deleted thirty
        # seconds after going terminal.
        self.assertIn(('network', NETWORK_UUID), references)
        self.assertEqual(
            'aborting operation, as dependency wait defer budget is '
            'exhausted', args.args[2])
        extra = args.kwargs['extra']
        self.assertEqual('net_op', extra['dep_object_type'])
        self.assertEqual(DEP_UUID, extra['dep_object_uuid'])
        self.assertEqual(
            BaseClusterOperation.STATE_QUEUED, extra['dep_object_state'])
        self.assertEqual(DEPENDENCY_DEFER_BUDGET, extra['defer_count'])

    def test_operation_is_aborted(self):
        op = self._make_op()
        op.abandon_dependency_wait(self._make_dep_op())

        self.mock_state_update.assert_called_once_with(
            BaseClusterOperation.STATE_ABORT)

    def test_an_ending_event_is_recorded_for_the_timeline_tool(self):
        # Issue 4640: the abandoned operation never emits 'execution
        # duration', so without this tools/operation-timeline.py counted
        # it as "ran after the window, or not yet", which hid exactly
        # the six-minute-tail population the tool exists to explain.
        op = self._make_op()
        op._BaseClusterOperation__created_at = 100.0
        op.queue_name = 'a-queue'
        with mock.patch('shakenfist.operations.baseoperation.time.time',
                        return_value=160.0):
            op.abandon_dependency_wait(self._make_dep_op())

        self.mock_add_event.assert_called_once_with(
            EVENT_TYPE_USAGE, 'ended without executing',
            extra={
                'outcome': 'abandoned',
                'defer_count': DEPENDENCY_DEFER_BUDGET,
                'reason': (
                    f'gave up waiting for dependency net_op {DEP_UUID}, '
                    f'which was still {BaseClusterOperation.STATE_QUEUED} '
                    'having never reported progress'),
                'wait_seconds': 60.0,
                'queue_name': 'a-queue',
            })

    def test_the_ending_event_follows_the_state_write(self):
        # Recorded once the operation has actually ended, so a failed
        # write (below) leaves no event claiming it did.
        op = self._make_op()
        self.mock_state_update.side_effect = (
            lambda state: self.mock_add_event.assert_not_called())
        op.abandon_dependency_wait(self._make_dep_op())
        self.mock_add_event.assert_called_once()

    def test_no_ending_event_for_an_operation_which_already_started(self):
        # A redelivery after a crash: the operation ran, or started to,
        # so it is not one which never executed.
        self.mock_get_state.return_value = State(
            value=BaseClusterOperation.STATE_EXECUTING, update_time=0)
        op = self._make_op()
        op.abandon_dependency_wait(self._make_dep_op())

        self.mock_state_update.assert_called_once_with(
            BaseClusterOperation.STATE_ABORT)
        self.mock_add_event.assert_not_called()

    def test_queue_fields_omitted_without_created_at(self):
        # As for execution_duration_extra: an operation constructed
        # outside the dispatch path has no enqueue time to wait from.
        op = self._make_op()
        extra = op.ended_without_executing_extra('abandoned', 'why')

        self.assertEqual('abandoned', extra['outcome'])
        self.assertEqual('why', extra['reason'])
        self.assertEqual(DEPENDENCY_DEFER_BUDGET, extra['defer_count'])
        self.assertNotIn('wait_seconds', extra)
        self.assertNotIn('queue_name', extra)

    def test_failed_abort_is_recorded_not_raised(self):
        self.mock_state_update.side_effect = exceptions.InvalidStateException(
            'no such transition')

        op = self._make_op()
        op.abandon_dependency_wait(self._make_dep_op())

        self.mock_add_event.assert_called_once_with(
            EVENT_TYPE_AUDIT, 'failed to abort operation')

    def test_event_lands_on_the_op_alone_when_the_target_is_unset(self):
        op = self._make_op()
        with mock.patch.object(
                NetOp, 'network_uuid',
                new_callable=mock.PropertyMock, return_value=None):
            op.abandon_dependency_wait(self._make_dep_op())

        references = self.mock_add_event_multi.call_args.args[1]
        self.assertEqual([(str(ObjectType.NET_OP), OP_UUID)], references)

    def test_targets_are_told_when_the_wait_is_abandoned(self):
        """Issue 4542: aborting the operation alone left its instance in
        initial forever, so the targets must hear about it too."""
        op = self._make_op()
        with mock.patch.object(NetOp, '_dependency_failed') as mock_failed:
            op.abandon_dependency_wait(self._make_dep_op())

        mock_failed.assert_called_once_with(
            f'gave up waiting for dependency net_op {DEP_UUID}, which was '
            f'still {BaseClusterOperation.STATE_QUEUED} having never '
            'reported progress')

    def test_targets_are_told_even_when_the_abort_fails(self):
        self.mock_state_update.side_effect = exceptions.InvalidStateException(
            'no such transition')

        op = self._make_op()
        with mock.patch.object(NetOp, '_dependency_failed') as mock_failed:
            op.abandon_dependency_wait(self._make_dep_op())

        mock_failed.assert_called_once()

    def test_targets_are_told_before_the_abort(self):
        """Both dispatchers skip a terminal op, so a hook which raised
        after the abort would never be retried. Told first, a raise
        leaves the op queued for the stuck-row reaper."""
        op = self._make_op()
        with mock.patch.object(NetOp, '_dependency_failed') as mock_failed:
            mock_failed.side_effect = (
                lambda reason: self.mock_state_update.assert_not_called())
            op.abandon_dependency_wait(self._make_dep_op())

        mock_failed.assert_called_once()
        self.mock_state_update.assert_called_once_with(
            BaseClusterOperation.STATE_ABORT)

    def test_hook_raising_leaves_the_operation_queued(self):
        op = self._make_op()
        with mock.patch.object(NetOp, '_dependency_failed') as mock_failed:
            mock_failed.side_effect = exceptions.DatabaseUnavailable('gone')
            self.assertRaises(
                exceptions.DatabaseUnavailable,
                op.abandon_dependency_wait, self._make_dep_op())

        self.mock_state_update.assert_not_called()

    def test_retryable_hook_failure_leaves_the_operation_queued(self):
        """Both dispatchers hand these two to the stuck-row reaper."""
        for exc in [exceptions.DatabaseUnavailable('gone'),
                    exceptions.StateWriteFailed('lost')]:
            with self.subTest(exc=type(exc).__name__):
                self.mock_state_update.reset_mock()
                op = self._make_op()
                with mock.patch.object(
                        NetOp, '_dependency_failed', side_effect=exc):
                    self.assertRaises(
                        type(exc), op.abandon_dependency_wait,
                        self._make_dep_op())

                self.mock_state_update.assert_not_called()

    def test_other_hook_failure_still_ends_the_operation(self):
        """Any other exception would resolve the work item with the op
        still queued and nothing left to retry it, so the op must end
        anyway. A concurrent delete makes the instance hook raise
        InvalidStateException from enqueue_delete_due_error."""
        op = self._make_op()
        with mock.patch.object(
                NetOp, '_dependency_failed',
                side_effect=exceptions.InvalidStateException('moved')):
            op.abandon_dependency_wait(self._make_dep_op())

        self.mock_state_update.assert_called_once_with(
            BaseClusterOperation.STATE_ABORT)
        self.mock_add_event.assert_any_call(
            EVENT_TYPE_AUDIT,
            'failed to tell targets the operation will never run',
            extra={'error': 'moved'})
        # The op ended all the same, so the ending is still recorded.
        self.assertEqual(
            ('ended without executing',),
            self.mock_add_event.call_args_list[-1].args[1:])

    def test_started_operation_does_not_tell_targets(self):
        """Only a queued op has never run. One already executing, or
        finished, was not prevented from running by its dependency."""
        for state in [BaseClusterOperation.STATE_EXECUTING,
                      BaseClusterOperation.STATE_COMPLETE,
                      BaseClusterOperation.STATE_ABORT,
                      BaseClusterOperation.STATE_ERROR]:
            with self.subTest(state=state):
                self.mock_get_state.return_value = State(
                    value=state, update_time=0)
                op = self._make_op()
                with mock.patch.object(
                        NetOp, '_dependency_failed') as mock_failed:
                    op.abandon_dependency_wait(self._make_dep_op())

                mock_failed.assert_not_called()


class DependencyFailedTestCase(base.ShakenFistTestCase):
    """The two other ways a depends_on dependency ends an operation.

    A dependency which is missing, or which errored, aborted or was
    deleted, ends the waiting operation just as an abandoned wait does,
    and must tell the operation's targets in the same way (issue 4542).
    """

    def setUp(self):
        super().setUp()

        self.state_patcher = mock.patch.object(
            BaseClusterOperation, '_state_update')
        self.mock_state_update = self.state_patcher.start()
        self.addCleanup(self.state_patcher.stop)

        self.add_event_patcher = mock.patch.object(
            BaseClusterOperation, 'add_event')
        self.mock_add_event = self.add_event_patcher.start()
        self.addCleanup(self.add_event_patcher.stop)

        self.failed_patcher = mock.patch.object(NetOp, '_dependency_failed')
        self.mock_failed = self.failed_patcher.start()
        self.addCleanup(self.failed_patcher.stop)

        self.get_state_patcher = mock.patch(
            'shakenfist.mariadb.get_state',
            return_value=State(value=BaseClusterOperation.STATE_QUEUED,
                               update_time=0))
        self.mock_get_state = self.get_state_patcher.start()
        self.addCleanup(self.get_state_patcher.stop)

    def _make_op(self):
        return NetOp(_make_net_op_static_values(['network_ensure_mesh']))

    def _make_dep_op(self, state):
        dep_op = mock.MagicMock()
        dep_op.object_type = 'net_op'
        dep_op.uuid = DEP_UUID
        dep_op.state.value = state
        return dep_op

    def test_unsuitable_dependency_aborts_and_tells_the_targets(self):
        op = self._make_op()
        op.abort_for_unsuitable_dependency(
            self._make_dep_op(BaseClusterOperation.STATE_ERROR))

        self.assertEqual(
            [mock.call(
                EVENT_TYPE_AUDIT,
                'aborting operation, as dependency is unsuitable',
                extra={
                    'dep_object_type': 'net_op',
                    'dep_object_uuid': DEP_UUID,
                    'dep_object_state': BaseClusterOperation.STATE_ERROR
                }),
             mock.call(
                EVENT_TYPE_USAGE, 'ended without executing',
                extra={
                    'outcome': 'aborted',
                    'defer_count': 0,
                    'reason': (f'dependency net_op {DEP_UUID} is '
                               f'{BaseClusterOperation.STATE_ERROR}'),
                })],
            self.mock_add_event.call_args_list)
        self.mock_state_update.assert_called_once_with(
            BaseClusterOperation.STATE_ABORT)
        self.mock_failed.assert_called_once_with(
            f'dependency net_op {DEP_UUID} is '
            f'{BaseClusterOperation.STATE_ERROR}')

    def test_unsuitable_dependency_failed_abort_is_recorded_not_raised(self):
        self.mock_state_update.side_effect = exceptions.InvalidStateException(
            'no such transition')

        op = self._make_op()
        op.abort_for_unsuitable_dependency(
            self._make_dep_op(BaseClusterOperation.STATE_ABORT))

        self.mock_add_event.assert_called_with(
            EVENT_TYPE_AUDIT, 'failed to abort operation')
        self.mock_failed.assert_called_once()

    def test_missing_dependency_errors_and_tells_the_targets(self):
        op = self._make_op()
        op.cancel_for_missing_dependency(
            {'op_type': 'net_op', 'op_uuid': DEP_UUID})

        self.assertEqual(
            [mock.call(
                EVENT_TYPE_AUDIT,
                'cancelling operation, as dependency does not exist',
                extra={
                    'dep_object_type': 'net_op',
                    'dep_object_uuid': DEP_UUID
                }),
             mock.call(
                EVENT_TYPE_USAGE, 'ended without executing',
                extra={
                    'outcome': 'cancelled',
                    'defer_count': 0,
                    'reason': f'dependency net_op {DEP_UUID} does not exist',
                })],
            self.mock_add_event.call_args_list)
        # The reason is written with the state. Without it the
        # operation read back as 'no reason recorded', though the
        # reason was in hand.
        self.mock_state_update.assert_called_once_with(
            BaseClusterOperation.STATE_ERROR,
            message=f'dependency net_op {DEP_UUID} does not exist',
            skip_transition_validation=False)
        self.mock_failed.assert_called_once_with(
            f'dependency net_op {DEP_UUID} does not exist')

    def test_missing_dependency_failed_error_is_recorded_not_raised(self):
        self.mock_state_update.side_effect = exceptions.InvalidStateException(
            'no such transition')

        op = self._make_op()
        op.cancel_for_missing_dependency(
            {'op_type': 'net_op', 'op_uuid': DEP_UUID})

        self.mock_add_event.assert_called_with(
            EVENT_TYPE_AUDIT, 'failed to mark operation as errored')
        self.mock_failed.assert_called_once()

    def test_an_errored_operation_keeps_its_own_reason(self):
        # Re-dispatched after it failed for a reason of its own, then
        # found its dependency gone. The bare setter this replaced was
        # a no-op here; enter_error_state() records the newer reason,
        # which would have replaced the real one with the dependency's.
        self.mock_get_state.return_value = State(
            value=BaseClusterOperation.STATE_ERROR, update_time=0,
            message='its own failure')
        with mock.patch('shakenfist.mariadb.set_state') as set_state:
            self._make_op().cancel_for_missing_dependency(
                {'op_type': 'net_op', 'op_uuid': DEP_UUID})
        self.mock_state_update.assert_not_called()
        set_state.assert_not_called()

    def test_started_operation_does_not_tell_targets(self):
        """A COMPLETE instance_create re-dispatched after a failed
        resolve, whose dependency has since been deleted, must not error
        the instance it already started."""
        paths = {
            'unsuitable': lambda op: op.abort_for_unsuitable_dependency(
                self._make_dep_op(BaseClusterOperation.STATE_DELETED)),
            'missing': lambda op: op.cancel_for_missing_dependency(
                {'op_type': 'net_op', 'op_uuid': DEP_UUID}),
        }
        for state in [BaseClusterOperation.STATE_EXECUTING,
                      BaseClusterOperation.STATE_COMPLETE,
                      BaseClusterOperation.STATE_ABORT,
                      BaseClusterOperation.STATE_ERROR]:
            for name, call in paths.items():
                with self.subTest(state=state, path=name):
                    self.mock_failed.reset_mock()
                    self.mock_get_state.return_value = State(
                        value=state, update_time=0)
                    call(self._make_op())

                    self.mock_failed.assert_not_called()


class CoalescingExecuteTestCase(base.ShakenFistTestCase):
    """Tests for the within-job and cross-op coalescing branches in
    ``BaseClusterOperation.execute``.

    The two passes are wired in ``execute()`` itself rather than the
    dispatcher, so a unit test against a real NetOp class is enough --
    no need to stand up either of the daemon workers.
    """

    def setUp(self):
        super().setUp()

        # State writes hit MariaDB; the test only cares about the
        # behavioural surface (tasks dispatched, events emitted,
        # fold_coalescible_siblings called with the right shape).
        self.state_patcher = mock.patch.object(
            BaseClusterOperation, '_state_update')
        self.state_patcher.start()
        self.addCleanup(self.state_patcher.stop)
        self.state_value_patcher = mock.patch.object(
            BaseClusterOperation, 'state',
            new_callable=mock.PropertyMock)
        mock_state = self.state_value_patcher.start()
        # The post-dispatch loop in execute() short-circuits if
        # state.value is in {ABORT, DELETED, ERROR, QUEUED}. We want
        # the loop to run every task, so return EXECUTING -- the
        # value execute() itself set before iterating.
        mock_state.return_value = mock.MagicMock(
            value=BaseClusterOperation.STATE_EXECUTING)
        self.addCleanup(self.state_value_patcher.stop)

        self.add_event_patcher = mock.patch.object(
            BaseClusterOperation, 'add_event')
        self.mock_add_event = self.add_event_patcher.start()
        self.addCleanup(self.add_event_patcher.stop)

        # The cross-op fold emits through eventlog.add_event_multi
        # rather than the object's own add_event, so that the event
        # lands on the coalescing target as well as the survivor.
        self.add_event_multi_patcher = mock.patch(
            'shakenfist.operations.baseoperation.eventlog.add_event_multi')
        self.mock_add_event_multi = self.add_event_multi_patcher.start()
        self.addCleanup(self.add_event_multi_patcher.stop)

        self.fold_patcher = mock.patch(
            'shakenfist.operations.baseoperation.mariadb.'
            'fold_coalescible_siblings')
        self.mock_fold = self.fold_patcher.start()
        self.mock_fold.return_value = []
        self.addCleanup(self.fold_patcher.stop)

        # A successful survivor loads each sibling it folded to complete
        # it. These tests fold made-up uuids with no row behind them, so
        # the load finds nothing; test_mariadb_coalescing.py drives the
        # completion against real rows.
        self.from_db_patcher = mock.patch.object(
            NetOp, 'from_db', return_value=None)
        self.mock_from_db = self.from_db_patcher.start()
        self.addCleanup(self.from_db_patcher.stop)

    def _make_net_op(self, task_names, queue_name=None, node_uuid=None):
        op = NetOp(_make_net_op_static_values(task_names, node_uuid=node_uuid))
        # ``dispatch_task`` is wired by the concrete op; patch it so
        # we observe which tasks would actually run.
        op.dispatch_task = mock.MagicMock()
        # The cross-op fold only runs when the op was dequeued from a
        # cluster-wide ``networknode-*`` queue, or from a per-node queue
        # whose key names ``node_uuid``. Default the tests to the
        # cluster-wide case so the legacy assertions still exercise the
        # fold; tests that want to exercise the per-node cases pass an
        # explicit ``queue_name`` (and usually ``node_uuid``).
        if queue_name is None:
            queue_name = 'networknode-clusteroperation-user_facing'
        op.queue_name = queue_name
        return op

    def test_within_job_drops_duplicate_coalescible_tasks(self):
        # update_dnsmasq is coalescible, so [update, update, update]
        # collapses to one dispatch.
        op = self._make_net_op([
            'network_apply_update_dnsmasq',
            'network_apply_update_dnsmasq',
            'network_apply_update_dnsmasq',
        ])
        op.execute()

        self.assertEqual(1, op.dispatch_task.call_count)
        # Two "dropped duplicate" events for the two skipped tasks.
        drop_events = [
            c for c in self.mock_add_event.call_args_list
            if c.args[1].startswith('within-job: dropped duplicate')]
        self.assertEqual(2, len(drop_events))

    def test_within_job_does_not_drop_non_coalescible_duplicates(self):
        # network_remove_dnsmasq is *not* coalescible -- a repeat would
        # be intentional, so the loop runs it twice.
        op = self._make_net_op([
            'network_remove_dnsmasq',
            'network_remove_dnsmasq',
        ])
        op.execute()

        self.assertEqual(2, op.dispatch_task.call_count)

    def test_cross_op_coalescing_calls_mariadb_with_target(self):
        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.execute()

        self.mock_fold.assert_called_once()
        kwargs = self.mock_fold.call_args.kwargs
        self.assertEqual(ObjectType.NET_OP, kwargs['operation_type'])
        # The key is every declared column, including the ones unset on
        # this operation: a cluster-wide NetOp has no node_uuid, and
        # None binds IS NULL so it folds only the other cluster-wide
        # operations on this network.
        self.assertEqual(
            [('network_uuid', NETWORK_UUID), ('node_uuid', None)],
            kwargs['keys'])
        self.assertEqual(
            ['network_apply_update_dnsmasq'], kwargs['task_names'])
        self.assertEqual(OP_UUID, kwargs['exclude_op_uuid'])

    def _coalesced_events(self):
        return [
            c for c in self.mock_add_event_multi.call_args_list
            if c.args[2] == 'coalesced sibling ops']

    def test_cross_op_coalescing_records_sibling_uuids(self):
        sibling = '33333333-3333-4333-8333-333333333333'
        self.mock_fold.return_value = [sibling]

        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.execute()

        coalesced_events = self._coalesced_events()
        self.assertEqual(1, len(coalesced_events))
        extra = coalesced_events[0].kwargs['extra']
        self.assertEqual(1, extra['sibling_count'])
        self.assertEqual([sibling], extra['sibling_uuids'])

    def test_fold_event_lands_on_the_target_as_well(self):
        # The survivor operation is eligible for hard delete
        # CLUSTER_OPERATION_RETENTION seconds after it completes and takes
        # its event_objects rows with it (#3864), so an event recorded
        # only against the
        # operation is unreadable soon after -- which is how #3878 hid.
        # The network outlives the operation, so the event has to land
        # there too for anything to be able to assert on it.
        self.mock_fold.return_value = [
            '33333333-3333-4333-8333-333333333333']

        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.execute()

        coalesced_events = self._coalesced_events()
        self.assertEqual(1, len(coalesced_events))
        references = coalesced_events[0].args[1]
        self.assertIn((str(ObjectType.NET_OP), OP_UUID), references)
        self.assertIn(('network', NETWORK_UUID), references)

    def test_fold_target_object_type_comes_from_the_schema(self):
        # Resolved through the schema model's target_fields map rather
        # than hard-coded. The multi-column key adds nothing to that
        # map -- it declares its columns in
        # ``coalescible_key_columns`` and resolves the event reference
        # from the first of them.
        op = self._make_net_op(['network_apply_update_dnsmasq'])
        self.assertEqual(
            ('network', NETWORK_UUID),
            op._coalescible_target_reference())

    def test_target_reference_is_none_without_a_key(self):
        # An operation type which declares no coalescing key at all.
        # The fold cannot run for it, but the helper is public enough
        # that it must degrade rather than raise.
        op = _StubOp(_make_static_values())
        self.assertIsNone(op._coalescible_target_reference())

    def test_target_reference_is_none_when_the_target_is_unset(self):
        # network_uuid is a read only property, so this stands in for an
        # operation loaded with no target recorded against it.
        op = self._make_net_op(['network_apply_update_dnsmasq'])
        with mock.patch.object(
                NetOp, 'network_uuid',
                new_callable=mock.PropertyMock, return_value=None):
            self.assertIsNone(op._coalescible_target_reference())

    def test_target_reference_is_none_when_the_schema_omits_the_column(self):
        # A column the schema's target_fields map does not name. The
        # event then lands on the operation alone: it loses its
        # durability past the operation's thirty second hard delete
        # (#3864), but nothing raises and the fold still happens.
        op = self._make_net_op(['network_apply_update_dnsmasq'])
        with mock.patch.object(
                net_op_schema.model, 'target_fields', {}):
            self.assertIsNone(op._coalescible_target_reference())

    def test_no_fold_event_when_nothing_was_folded(self):
        self.mock_fold.return_value = []

        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.execute()

        self.assertEqual([], self._coalesced_events())

    def test_no_coalescing_call_when_task_not_coalescible(self):
        # network_remove_dnsmasq isn't in COALESCIBLE_TASKS, so the
        # mariadb call must not happen at all.
        op = self._make_net_op(['network_remove_dnsmasq'])
        op.execute()

        self.mock_fold.assert_not_called()

    def test_no_coalescing_call_when_dispatcher_batch_was_one(self):
        # Dispatcher hint says we were the only item in the batch, so
        # no sibling can possibly be ready. Skip the SQL round-trip.
        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.dispatcher_batch_size = 1
        op.execute()

        self.mock_fold.assert_not_called()

    def test_coalescing_runs_when_dispatcher_batch_was_multiple(self):
        # Dispatcher hint says >1 ready items, so contention is
        # possible -- the fold runs.
        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.dispatcher_batch_size = 5
        op.execute()

        self.mock_fold.assert_called_once()

    def test_coalescing_runs_when_dispatcher_batch_unknown(self):
        # ``None`` means the op was loaded outside the queue path
        # (e.g. a unit test or REST endpoint); be conservative and
        # run the fold.
        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.dispatcher_batch_size = None
        op.execute()

        self.mock_fold.assert_called_once()

    def test_no_coalescing_call_when_queue_is_per_node(self):
        # A per-node queue (``<node_uuid>-network-*`` and
        # ``<node_uuid>-clusteroperation-*``) MUST NOT fold across
        # sibling ops when this operation carries no ``node_uuid`` of its
        # own: a sibling on a different node's queue is doing different
        # work (mesh apply on hypervisor B vs hypervisor A) and folding
        # would mark B's op complete without ever running it. NetOp's key
        # names ``node_uuid`` here, but this op's own ``node_uuid`` is
        # unset (``None``), so the key still cannot tell this queue's
        # work apart from another node's and the guard fires. Setting
        # ``node_uuid`` to match the queue is what lets this case
        # through -- see the "runs on a per-node queue" test below and
        # the comment in ``BaseClusterOperation.execute`` for the full
        # story.
        op = self._make_net_op(
            ['network_apply_update_dnsmasq'],
            queue_name=(
                '11111111-1111-4111-8111-111111111111'
                '-network-user_facing'))
        op.execute()

        self.mock_fold.assert_not_called()

    def test_no_coalescing_call_when_queue_name_unset(self):
        # An op loaded outside the dispatch path (e.g. by a unit test
        # that doesn't set ``queue_name``) has ``None`` for the queue,
        # and with a network-only key there is nothing else to say the
        # fold is safe. The conservative choice is to skip it -- the
        # fold is a cost optimisation, not a correctness requirement.
        # (A key naming ``node_uuid`` would decide this on its own,
        # without consulting the queue name at all.)
        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.queue_name = None
        op.execute()

        self.mock_fold.assert_not_called()

    def test_outcome_records_that_the_fold_ran(self):
        # "The fold ran and found nothing" has to be distinguishable
        # from "the fold never ran". While the join was broken (#3878)
        # those two looked identical from outside, which is why the
        # defect survived three months and a green test suite.
        self.mock_fold.return_value = []

        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.execute()

        self.assertEqual('ran', op.coalesce_outcome)
        self.assertEqual(0, op.coalesce_folded)
        self.assertIsNotNone(op.coalesce_seconds)

    def test_outcome_records_how_many_siblings_were_folded(self):
        self.mock_fold.return_value = [
            '33333333-3333-4333-8333-333333333333',
            '44444444-4444-4444-8444-444444444444',
        ]

        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.execute()

        self.assertEqual('ran', op.coalesce_outcome)
        self.assertEqual(2, op.coalesce_folded)

    def test_outcome_records_the_batch_size_guard(self):
        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.dispatcher_batch_size = 1
        op.execute()

        self.assertEqual('batch_size_one', op.coalesce_outcome)
        self.assertIsNone(op.coalesce_seconds)

    def test_outcome_records_the_per_node_queue_guard(self):
        op = self._make_net_op(
            ['network_apply_update_dnsmasq'],
            queue_name=(
                '11111111-1111-4111-8111-111111111111'
                '-network-user_facing'))
        op.execute()

        self.assertEqual(
            'key_cannot_distinguish_queue', op.coalesce_outcome)
        self.assertIsNone(op.coalesce_seconds)

    def test_outcome_records_that_coalescing_was_unavailable(self):
        # A rolling upgrade against an sf-database predating the fold
        # RPC raises CoalescingUnavailable. The optimistic
        # 'ran' has to be overwritten: a fold which never happened,
        # reported as 'ran' with zero siblings folded, reads in
        # queue-wait-report.py exactly like a fold which ran and
        # matched nothing -- the ambiguity #3878 hid behind. The task
        # itself must still be dispatched.
        self.mock_fold.side_effect = exceptions.CoalescingUnavailable(
            'not implemented by this database service')

        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.execute()

        self.assertEqual('coalescing_unavailable', op.coalesce_outcome)
        self.assertEqual(0, op.coalesce_folded)
        self.assertIsNotNone(op.coalesce_seconds)
        op.dispatch_task.assert_called_once()

    def test_a_key_column_the_operation_lacks_skips_the_fold(self):
        # The fold used to build its key with getattr(self, column, None),
        # which cannot raise: a column named in coalescible_key_columns but
        # absent from the class bound IS NULL, and since it is NULL on every
        # row too, the key degenerated to the columns which did resolve --
        # for a NetOp, back to the network alone, which lets one
        # hypervisor's fold mark another hypervisor's node-local work
        # complete without it ever running. Skip loudly instead, with an
        # outcome of its own so a mis-declaration is visible as one.
        op = self._make_net_op(
            ['network_ensure_mesh'],
            queue_name=f'{NODE_UUID}-network-user_facing',
            node_uuid=NODE_UUID)
        # The realistic mis-declaration: a column added to the tuple
        # which the class does not carry, alongside the two that do.
        # node_uuid stays in the key so this reaches the new guard
        # rather than being stopped earlier by
        # key_cannot_distinguish_queue, which is the safety guard and
        # correctly takes precedence.
        #
        # Patched on the class, because execute() reads the
        # declaration with type(self).coalescible_key_columns -- it is
        # a property of the operation type, not of one instance.
        with mock.patch.object(
                NetOp, 'coalescible_key_columns',
                ('network_uuid', 'node_uuid', 'no_such_column')):
            op.execute()

        self.assertEqual('key_column_missing', op.coalesce_outcome)
        self.mock_fold.assert_not_called()
        self.assertIsNone(op.coalesce_seconds)
        op.dispatch_task.assert_called_once()

    def test_a_key_column_which_is_none_still_folds(self):
        # The other half of the pair above, and the reason the check is
        # hasattr rather than "is the value set". A cluster-wide NetOp
        # has a real node_uuid attribute whose value is None; that
        # binds IS NULL, which is a narrower key and must not be
        # confused with a mis-declared column.
        op = self._make_net_op(['network_apply_update_dnsmasq'])
        self.assertIsNone(op.node_uuid)
        op.execute()

        self.assertEqual('ran', op.coalesce_outcome)
        self.mock_fold.assert_called_once()
        self.assertEqual(
            [('network_uuid', NETWORK_UUID), ('node_uuid', None)],
            self.mock_fold.call_args.kwargs['keys'])

    # -- The per-node fold guard ---------------------------------------
    #
    # ``key_distinguishes_node`` in ``BaseClusterOperation.execute``
    # requires three things at once: the key names ``node_uuid``, this
    # operation carries one, and the queue name is that same node's own
    # ``{node_uuid}-network-*`` queue. Each test below removes exactly
    # one of those and checks the fold still refuses -- except the one
    # where all three hold, which is the case the guard exists to allow.

    def test_coalescing_runs_on_a_per_node_queue_with_a_node_aware_key(self):
        # All three conditions hold: the key names node_uuid, this op
        # carries one, and the queue is that node's own network queue.
        # That is safe because such a key only matches operations for
        # this node, all of which are on this node's own queue, which
        # one sf-net process drains with one worker thread per network.
        op = self._make_net_op(
            ['network_ensure_mesh'],
            queue_name=f'{NODE_UUID}-network-user_facing',
            node_uuid=NODE_UUID)
        op.execute()

        self.mock_fold.assert_called_once()
        kwargs = self.mock_fold.call_args.kwargs
        self.assertEqual(
            [('network_uuid', NETWORK_UUID), ('node_uuid', NODE_UUID)],
            kwargs['keys'])
        self.assertEqual('ran', op.coalesce_outcome)

    def test_fold_skipped_on_a_per_node_clusteroperation_family_queue(self):
        # The case that must never regress: a per-node queue on the
        # *clusteroperation* family is drained by sf-queues, which has no
        # per-target worker partitioning. A node-aware key is necessary but
        # not sufficient -- the queue name's family half has to be checked
        # too, or two of sf-queues' workers could hold two operations for
        # the same (network, node) at once and one's fold could flip the
        # other's operation to complete mid-dequeue.
        op = self._make_net_op(
            ['network_ensure_mesh'],
            queue_name=f'{NODE_UUID}-clusteroperation-user_facing',
            node_uuid=NODE_UUID)
        op.execute()

        self.mock_fold.assert_not_called()
        self.assertEqual(
            'key_cannot_distinguish_queue', op.coalesce_outcome)

    def test_fold_skipped_when_queue_belongs_to_a_different_node(self):
        # The queue name's node half must match this operation's own
        # node_uuid, not just any node's ``*-network-*`` queue -- an op
        # cannot be safely folded against a queue it was not enqueued
        # to.
        op = self._make_net_op(
            ['network_ensure_mesh'],
            queue_name=f'{OTHER_NODE_UUID}-network-user_facing',
            node_uuid=NODE_UUID)
        op.execute()

        self.mock_fold.assert_not_called()
        self.assertEqual(
            'key_cannot_distinguish_queue', op.coalesce_outcome)

    def test_fold_skipped_when_queue_name_is_none_with_node_set(self):
        # An op loaded outside the dispatch path has no queue_name at
        # all, even when its node_uuid is set (e.g. read back from the
        # database by something other than the dispatcher). With no
        # queue to check against, the conservative choice is to skip.
        op = self._make_net_op(
            ['network_ensure_mesh'], node_uuid=NODE_UUID)
        op.queue_name = None
        op.execute()

        self.mock_fold.assert_not_called()
        self.assertEqual(
            'key_cannot_distinguish_queue', op.coalesce_outcome)

    def test_fold_runs_for_a_cluster_wide_queue_with_node_uuid_unset(self):
        # The other side of the per-node key: a cluster-wide op
        # (node_uuid unset) on the cluster-wide queue still folds, with
        # ('node_uuid', None) in the key so it binds IS NULL and only
        # matches other cluster-wide siblings.
        op = self._make_net_op(['network_apply_update_dnsmasq'])
        op.execute()

        self.mock_fold.assert_called_once()
        kwargs = self.mock_fold.call_args.kwargs
        self.assertEqual(
            [('network_uuid', NETWORK_UUID), ('node_uuid', None)],
            kwargs['keys'])
        self.assertEqual('ran', op.coalesce_outcome)

    def test_fold_skipped_for_a_network_only_key_on_a_per_node_queue(self):
        # Even with a node_uuid set on the operation and on the queue name,
        # a key which does not name node_uuid at all -- the older
        # network-only shape -- must still refuse the per-node fold.
        # ``key_distinguishes_node`` tests the key's columns, not just the
        # operation's attributes.
        with mock.patch.object(
                NetOp, 'coalescible_key_columns', ('network_uuid',)):
            op = self._make_net_op(
                ['network_apply_update_dnsmasq'],
                queue_name=f'{NODE_UUID}-network-user_facing',
                node_uuid=NODE_UUID)
            op.execute()

        self.mock_fold.assert_not_called()
        self.assertEqual(
            'key_cannot_distinguish_queue', op.coalesce_outcome)

    def test_outcome_records_a_job_with_nothing_coalescible(self):
        op = self._make_net_op(['network_remove_dnsmasq'])
        op.execute()

        self.assertEqual('no_coalescible_tasks', op.coalesce_outcome)
        self.assertIsNone(op.coalesce_seconds)

    def test_a_type_which_cannot_coalesce_is_a_different_outcome(self):
        # 'this operation type declares no coalescing at all' is the
        # overwhelming majority of cluster operations, and reporting it
        # as 'no_coalescible_tasks' would bury the interesting case --
        # a type which could have coalesced and did not -- underneath
        # it in the by-queue-class table.
        op = _StubOp(_make_static_values())
        op.dispatch_task = mock.MagicMock()
        op.queue_name = 'networknode-clusteroperation-user_facing'
        op.dispatcher_batch_size = 4
        op.execute()

        self.mock_fold.assert_not_called()
        self.assertEqual('type_not_coalescible', op.coalesce_outcome)
        self.assertIsNone(op.coalesce_seconds)

    def test_outcome_survives_a_fold_which_raised(self):
        # Recorded before the call rather than after it. A caller which
        # catches and continues would otherwise emit an event with no
        # outcome, which the report classifies as an uninstrumented
        # build rather than as a fold which was attempted and failed.
        self.mock_fold.side_effect = Exception('database unavailable')

        op = self._make_net_op(['network_apply_update_dnsmasq'])
        self.assertRaises(Exception, op.execute)

        self.assertEqual('ran', op.coalesce_outcome)
        self.assertIsNone(op.coalesce_seconds)
        self.assertIsNone(op.coalesce_folded)

    def test_emptying_the_coalescible_set_silences_both_signals(self):
        # The mutation the functional test in
        # cluster_ci_tests/test_coalescing.py is calibrated against: with
        # nothing declared coalescible, the fold never runs and the
        # 'coalesced sibling ops' event never fires, so a cluster run
        # asserting on that event must fail. Proving it here means the
        # calibration does not depend on someone remembering to try it by
        # hand against a real cluster.
        self.mock_fold.return_value = [
            '33333333-3333-4333-8333-333333333333']

        with mock.patch.object(NetOp, 'coalescible_tasks', frozenset()):
            op = self._make_net_op(['network_apply_update_dnsmasq'])
            op.execute()

        self.mock_fold.assert_not_called()
        self.assertEqual([], self._coalesced_events())
        self.assertEqual('type_not_coalescible', op.coalesce_outcome)


class ExecuteCompletionTestCase(base.ShakenFistTestCase):
    """What ``execute()`` does when something ends the op underneath it.

    The post-dispatch check is a read and the completion write is a
    write, so another process can take the operation terminal between
    the two. An instance delete aborting the operations which target it
    is the one which does, and the refused ``abort -> complete`` then
    logged a traceback for a job which had done its work (issue 4722).
    """

    def setUp(self):
        super().setUp()

        # The state property stands in for MariaDB: reads answer with
        # whatever was last written, and a write of ``complete`` is
        # refused once ``refuse_complete`` is set, exactly as the real
        # transition validation refuses it from ``abort``.
        self.state_value = None
        self.writes = []
        self.refuse_complete = False

        def state_property(*args):
            if not args:
                return State(value=self.state_value, update_time=0)

            if (args[0] == BaseClusterOperation.STATE_COMPLETE
                    and self.refuse_complete):
                self.state_value = BaseClusterOperation.STATE_ABORT
                raise exceptions.InvalidStateException(
                    'Invalid state change from %s to %s' % ('abort', 'complete'))

            self.writes.append(args[0])
            self.state_value = args[0]

        self.state_patcher = mock.patch.object(
            BaseClusterOperation, 'state', new_callable=mock.PropertyMock,
            side_effect=state_property)
        self.state_patcher.start()
        self.addCleanup(self.state_patcher.stop)

        self.add_event_patcher = mock.patch.object(
            BaseClusterOperation, 'add_event')
        self.mock_add_event = self.add_event_patcher.start()
        self.addCleanup(self.add_event_patcher.stop)

        self.siblings_patcher = mock.patch.object(
            BaseClusterOperation, '_complete_folded_siblings')
        self.mock_siblings = self.siblings_patcher.start()
        self.addCleanup(self.siblings_patcher.stop)

    def _make_op(self):
        op = _StubOp(_make_static_values())
        op.dispatch_task = mock.MagicMock()
        return op

    def _end_events(self):
        return [c for c in self.mock_add_event.call_args_list
                if c.args[1].startswith('operation ended while')]

    def test_a_job_which_ran_is_completed(self):
        op = self._make_op()
        op.execute()

        self.assertEqual(1, op.dispatch_task.call_count)
        self.assertEqual(
            [BaseClusterOperation.STATE_EXECUTING,
             BaseClusterOperation.STATE_COMPLETE], self.writes)
        self.assertEqual([], self._end_events())
        self.mock_siblings.assert_called_once_with([])

    def test_a_refused_completion_is_recorded_not_raised(self):
        self.refuse_complete = True

        op = self._make_op()
        op.execute()

        # The work was done, and the state the other process wrote stands.
        self.assertEqual(1, op.dispatch_task.call_count)
        self.assertEqual(
            [BaseClusterOperation.STATE_EXECUTING], self.writes)
        self.assertEqual(
            BaseClusterOperation.STATE_ABORT, self.state_value)

        events = self._end_events()
        self.assertEqual(1, len(events))
        self.assertEqual(EVENT_TYPE_AUDIT, events[0].args[0])
        self.assertEqual(
            {'state': BaseClusterOperation.STATE_ABORT},
            events[0].kwargs['extra'])

        # The operation was not completed, so neither are the siblings it
        # folded: each of them runs itself instead.
        self.mock_siblings.assert_not_called()


class ExecutionDurationExtraTestCase(base.ShakenFistTestCase):
    """The end-of-op event payload both dispatchers emit.

    It is built on the operation rather than in each dispatcher so the
    two cannot drift apart on field names: tools/queue-wait-report.py
    reads a single stream carrying events from both, and a field only
    one of them spells correctly silently halves whatever it measures.
    """

    def _make_op(self, created_at=None):
        static_values = _make_net_op_static_values(
            ['network_apply_update_dnsmasq'])
        op = NetOp(static_values)
        op._BaseClusterOperation__created_at = created_at
        return op

    def test_queue_fields_omitted_without_created_at(self):
        # An op constructed outside the dispatch path has no insert
        # time, so there is no queue wait to report.
        extra = self._make_op().execution_duration_extra(0.0, 'a-queue')

        self.assertIn('seconds', extra)
        self.assertNotIn('wait_seconds', extra)
        self.assertNotIn('queue_name', extra)

    def test_queue_fields_present_with_created_at(self):
        op = self._make_op(created_at=100.0)
        op.current_defer_count = 3

        extra = op.execution_duration_extra(160.0, 'a-queue')

        self.assertEqual(60.0, extra['wait_seconds'])
        self.assertEqual(3, extra['defer_count'])
        self.assertEqual('a-queue', extra['queue_name'])

    def test_event_references_name_the_op_and_its_targets(self):
        # An event about an operation has to be readable once the
        # operation has been swept, and the object an operator looks at
        # is the target.
        op = self._make_op()

        references = op.event_references()

        self.assertIn((str(op.object_type), str(op.uuid)), references)
        self.assertIn(('network', str(op.network_uuid)), references)

    def test_the_wait_splits_into_queue_sit_and_dispatch_time(self):
        """``wait_seconds`` conflated two different things: time the row
        sat in the database queue unclaimed, and time this daemon held
        it after claiming it. An operation which never deferred emits no
        intermediate events at all, so its whole wait was one bracket
        with nothing inside it and the two could not be told apart
        (issue 3974).
        """
        op = self._make_op(created_at=100.0)

        extra = op.execution_duration_extra(
            160.0, 'a-queue', dequeued_at=145.0)

        self.assertEqual(60.0, extra['wait_seconds'])
        self.assertEqual(145.0, extra['dequeued_at'])
        # Deliberately unequal: with both halves the same, a fix which
        # swapped them would still sum correctly and no assertion here
        # would notice.
        self.assertEqual(45.0, extra['queue_seconds'])
        self.assertEqual(15.0, extra['dispatch_seconds'])
        self.assertEqual(
            extra['wait_seconds'],
            extra['queue_seconds'] + extra['dispatch_seconds'])

    def test_the_split_is_omitted_without_a_dequeue_time(self):
        """A caller which does not know when the claim returned reports
        the wait as it always did, rather than a split which would be
        wrong. Events from a build predating this carry neither field.
        """
        op = self._make_op(created_at=100.0)

        extra = op.execution_duration_extra(160.0, 'a-queue')

        self.assertEqual(60.0, extra['wait_seconds'])
        self.assertNotIn('dequeued_at', extra)
        self.assertNotIn('queue_seconds', extra)
        self.assertNotIn('dispatch_seconds', extra)

    def test_the_split_needs_an_enqueue_time_too(self):
        """Without a ``created_at`` there is no wait to divide, so a
        dequeue time on its own reports nothing.
        """
        extra = self._make_op().execution_duration_extra(
            160.0, 'a-queue', dequeued_at=130.0)

        self.assertNotIn('queue_seconds', extra)
        self.assertNotIn('dispatch_seconds', extra)
        self.assertNotIn('dequeued_at', extra)

    def test_deliveries_reported_when_the_tier_knows_it(self):
        """``defer_count`` counts deliberate deferrals only, so without
        a delivery count a redelivery after a crashed or lost worker
        reads exactly like a first delivery.
        """
        op = self._make_op(created_at=100.0)

        extra = op.execution_duration_extra(
            160.0, 'a-queue', deliveries=3)

        self.assertEqual(3, extra['deliveries'])

    def test_deliveries_omitted_when_the_tier_did_not_report_it(self):
        """An sf-database too old to send the field leaves it zero, and
        zero is not a delivery count -- reporting it as one would claim
        a first delivery for an item which may well have had several.
        """
        op = self._make_op(created_at=100.0)

        extra = op.execution_duration_extra(
            160.0, 'a-queue', deliveries=0)

        self.assertNotIn('deliveries', extra)

    def test_coalescing_fields_omitted_when_unset(self):
        # Events from a build predating the instrumentation carry none
        # of these, and the report tool has to be able to tell that
        # apart from a zero.
        extra = self._make_op().execution_duration_extra(0.0, None)

        self.assertNotIn('coalesce_outcome', extra)
        self.assertNotIn('coalesce_seconds', extra)
        self.assertNotIn('coalesce_folded', extra)

    def test_coalescing_fields_reported_when_the_fold_ran(self):
        op = self._make_op()
        op.coalesce_outcome = 'ran'
        op.coalesce_seconds = 0.25
        op.coalesce_folded = 0

        extra = op.execution_duration_extra(0.0, None)

        self.assertEqual('ran', extra['coalesce_outcome'])
        self.assertEqual(0.25, extra['coalesce_seconds'])
        # Zero is a real measurement -- "ran and folded nothing" -- and
        # must survive into the payload rather than being dropped as
        # falsey.
        self.assertEqual(0, extra['coalesce_folded'])

    def test_skip_reason_reported_without_a_duration(self):
        op = self._make_op()
        op.coalesce_outcome = 'batch_size_one'

        extra = op.execution_duration_extra(0.0, None)

        self.assertEqual('batch_size_one', extra['coalesce_outcome'])
        self.assertNotIn('coalesce_seconds', extra)
