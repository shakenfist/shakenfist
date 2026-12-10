# Copyright 2019 Michael Still and contributors

from unittest import mock

from shakenfist import exceptions
from shakenfist.daemons.queues import workitem
from shakenfist.operations.baseoperation import BaseClusterOperation
from shakenfist.operations.baseoperation import DEPENDENCY_DEFER_BUDGET
from shakenfist.tests import base


OP_UUID = 'aabbccdd-1234-5678-abcd-000000000001'
DEP_UUID = 'aabbccdd-1234-5678-abcd-000000000002'
QUEUE_NAME = f'{OP_UUID}-clusteroperation-user_waiting'


class DependencyDeferDelayTest(base.ShakenFistTestCase):
    """Unit tests for the stateless dependency-wait back-off schedule.

    sf-net keeps its back-off depth in a per-worker map, but sf-queues jobs
    are one-shot threads, so the delay is derived from the defer_count the
    work item persists (issue 3863).
    """

    def test_first_defer_uses_initial_delay(self):
        self.assertAlmostEqual(
            workitem.INITIAL_DEFER_DELAY, workitem.dependency_defer_delay(0))
        self.assertAlmostEqual(0.1, workitem.INITIAL_DEFER_DELAY)

    def test_defer_schedule_progression(self):
        """The full schedule: 0.1, 0.2, 0.4, 0.8, 1.6, 3.2, 6.4, 12.8, 15.0,
        15.0 -- the last two clamp at MAX_DEFER_DELAY. This matches sf-net's
        schedule in shakenfist/daemons/network/workitem.py."""
        expected_delays = [0.1, 0.2, 0.4, 0.8, 1.6, 3.2, 6.4, 12.8, 15.0, 15.0]
        for defer_count, expected in enumerate(expected_delays):
            self.assertAlmostEqual(
                expected, workitem.dependency_defer_delay(defer_count),
                places=6)

    def test_cap_holds_at_fourteen_defers(self):
        """The 215.69 second maximum in the issue 3863 sample was 14
        consecutive flat 15 second defers; the same depth now sits at the
        15 second cap rather than 15 seconds per defer from the start."""
        self.assertAlmostEqual(
            workitem.MAX_DEFER_DELAY, workitem.dependency_defer_delay(14))

    def test_huge_defer_count_does_not_overflow(self):
        self.assertAlmostEqual(
            workitem.MAX_DEFER_DELAY, workitem.dependency_defer_delay(100000))


class DependencyWaitDeferTest(base.ShakenFistTestCase):
    """Verify _cluster_operation_execute passes the backed-off delay to
    op.defer() for both depends_on and runs_after waits, rather than taking
    defer()'s flat 15 second default."""

    def _run_defer(self, defer_count, dep_kind,
                   dep_state=BaseClusterOperation.STATE_QUEUED,
                   dep_missing=False, dep_error=None, dep_token_error=None,
                   op_state=BaseClusterOperation.STATE_QUEUED,
                   workitem_extra=None):
        mock_op = mock.MagicMock()
        mock_op.state.value = op_state
        mock_op.depends_on = []
        mock_op.runs_after = []

        dep = {'op_type': 'net_op', 'op_uuid': DEP_UUID}
        setattr(mock_op, dep_kind, [dep])

        mock_dep_op = mock.MagicMock()
        mock_dep_op.state.value = dep_state
        # The base default. A MagicMock answers every method with
        # another mock, which dependency_wait_exhausted() would read
        # as a dependency making progress on every single defer.
        mock_dep_op.progress_token.return_value = None
        if dep_token_error is not None:
            mock_dep_op.progress_token.side_effect = dep_token_error

        op_class = mock.MagicMock()
        op_class.from_db.return_value = mock_op
        dep_class = mock.MagicMock()
        if dep_error is not None:
            dep_class.from_db.side_effect = dep_error
        else:
            dep_class.from_db.return_value = (
                None if dep_missing else mock_dep_op)
        classes = {'node_inst_netdesc_op': op_class, 'net_op': dep_class}

        job = workitem.Job.__new__(workitem.Job)
        job.queue_name = QUEUE_NAME
        # Set here because this Job skips __init__; the execution
        # duration event reads both (issue 3974).
        job.dequeued_at = None
        job.deliveries = None
        job.batch_size = None
        job.log = mock.MagicMock()
        job.workitem = {
            'operation_type': 'node_inst_netdesc_op',
            'operation_uuid': OP_UUID,
            'defer_count': defer_count
        }
        job.workitem.update(workitem_extra or {})

        with mock.patch(
                'shakenfist.daemons.queues.workitem.get_object_class',
                side_effect=lambda op_type: classes[op_type]):
            job._cluster_operation_execute()

        return mock_op, mock_dep_op

    def test_depends_on_first_defer_uses_initial_delay(self):
        mock_op, mock_dep_op = self._run_defer(0, 'depends_on')
        mock_op.defer.assert_called_once_with(
            waiting_on=[mock_dep_op], delay=workitem.INITIAL_DEFER_DELAY)

    def test_depends_on_delay_grows_with_defer_count(self):
        mock_op, mock_dep_op = self._run_defer(3, 'depends_on')
        mock_op.defer.assert_called_once_with(
            waiting_on=[mock_dep_op],
            delay=workitem.dependency_defer_delay(3))
        self.assertAlmostEqual(
            0.8, mock_op.defer.call_args.kwargs['delay'], places=6)

    def test_depends_on_delay_caps_at_max(self):
        mock_op, mock_dep_op = self._run_defer(14, 'depends_on')
        mock_op.defer.assert_called_once_with(
            waiting_on=[mock_dep_op], delay=workitem.MAX_DEFER_DELAY)

    def test_runs_after_first_defer_uses_initial_delay(self):
        mock_op, mock_dep_op = self._run_defer(0, 'runs_after')
        mock_op.defer.assert_called_once_with(
            waiting_on=[mock_dep_op], delay=workitem.INITIAL_DEFER_DELAY)

    def test_runs_after_delay_caps_at_max(self):
        mock_op, mock_dep_op = self._run_defer(14, 'runs_after')
        mock_op.defer.assert_called_once_with(
            waiting_on=[mock_dep_op], delay=workitem.MAX_DEFER_DELAY)

    def test_the_progress_record_is_read_back_out_of_the_work_item(self):
        """Progress last seen at defer 10, carried in the work item, so
        at defer 35 the silence budget is not spent and the wait
        continues. A read which lost the record would count the budget
        from the wait's first defer, ask a dependency which has no
        progress to show, and abandon here instead."""
        mock_op, mock_dep_op = self._run_defer(
            DEPENDENCY_DEFER_BUDGET + 5, 'depends_on',
            workitem_extra={
                'dep_progress_token': f'{DEP_UUID}:30%',
                'dep_progress_seen_at': 10,
                'dep_wait_started': 1000.0})

        self.assertEqual(f'{DEP_UUID}:30%', mock_op.dependency_progress_token)
        self.assertEqual(10, mock_op.dependency_progress_seen_at)
        self.assertEqual(1000.0, mock_op.dependency_wait_started)
        mock_op.abandon_dependency_wait.assert_not_called()
        mock_op.defer.assert_called_once()

    def test_depends_on_budget_exhausted_abandons_the_wait(self):
        """Issue 3992: a dependency which never goes terminal must not
        re-defer the waiter forever. At the budget the dispatcher gives
        up loudly instead of deferring again."""
        mock_op, mock_dep_op = self._run_defer(
            DEPENDENCY_DEFER_BUDGET, 'depends_on')

        mock_op.abandon_dependency_wait.assert_called_once_with(mock_dep_op)
        mock_op.defer.assert_not_called()
        mock_op.execute.assert_not_called()

    def test_depends_on_below_budget_still_defers(self):
        mock_op, mock_dep_op = self._run_defer(
            DEPENDENCY_DEFER_BUDGET - 1, 'depends_on')

        mock_op.abandon_dependency_wait.assert_not_called()
        mock_op.defer.assert_called_once_with(
            waiting_on=[mock_dep_op], delay=workitem.MAX_DEFER_DELAY)

    def test_runs_after_budget_exhausted_warns_and_executes(self):
        """runs_after is an ordering hint, so an exhausted budget warns
        and proceeds (matching the missing-dependency branch) rather
        than aborting the operation."""
        mock_op, _ = self._run_defer(DEPENDENCY_DEFER_BUDGET, 'runs_after')

        mock_op.abandon_dependency_wait.assert_not_called()
        mock_op.defer.assert_not_called()
        mock_op.execute.assert_called_once()
        messages = [c.args[1] for c in mock_op.add_event.call_args_list]
        self.assertIn(
            'warning, gave up waiting for runs_after dependency', messages)

    def test_failed_dependency_aborts_through_the_operation(self):
        """Issue 4542: the abort lives on the operation, which is what
        tells the instance it will never start."""
        for state in [BaseClusterOperation.STATE_ERROR,
                      BaseClusterOperation.STATE_ABORT,
                      BaseClusterOperation.STATE_DELETED]:
            with self.subTest(state=state):
                mock_op, mock_dep_op = self._run_defer(
                    0, 'depends_on', dep_state=state)

                mock_op.abort_for_unsuitable_dependency.assert_called_once_with(
                    mock_dep_op)
                mock_op.defer.assert_not_called()
                mock_op.execute.assert_not_called()

    def test_missing_dependency_cancels_through_the_operation(self):
        mock_op, _ = self._run_defer(0, 'depends_on', dep_missing=True)

        mock_op.cancel_for_missing_dependency.assert_called_once_with(
            {'op_type': 'net_op', 'op_uuid': DEP_UUID})
        mock_op.defer.assert_not_called()
        mock_op.execute.assert_not_called()

    def test_a_failed_dependency_read_does_not_cancel(self):
        """Issue 4910: from_db() answers None for an absent dependency
        and raises for a read which did not happen, so a database blip
        during the walk must not cancel the dependent for a dependency
        which is alive. Letting it out is the hold: execute() leaves the
        work item claimed for the stuck-row reaper."""
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            self._run_defer, 0, 'depends_on',
            dep_error=exceptions.DatabaseUnavailable('tier is down'))

    def test_a_failed_progress_read_does_not_abandon(self):
        """The same hold for the progress read at the budget boundary: a
        database blip there must not abandon a dependency which may be
        moving, so the error goes out to execute(), which leaves the
        work item claimed for the stuck-row reaper."""
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            self._run_defer, DEPENDENCY_DEFER_BUDGET, 'depends_on',
            dep_token_error=exceptions.DatabaseUnavailable('tier is down'))

    def test_a_failed_runs_after_read_does_not_warn_past(self):
        self.assertRaises(
            exceptions.DatabaseCallFailed,
            self._run_defer, 0, 'runs_after',
            dep_error=exceptions.DatabaseCallFailed('servicer raised'))

    def test_an_unknown_depends_on_state_defers(self):
        """Issue 4910: a state in neither the failed nor the pending
        tuple used to fall off the end of the loop body and satisfy the
        edge, which is the one direction a fate-sharing edge must never
        fail in."""
        mock_op, mock_dep_op = self._run_defer(
            0, 'depends_on', dep_state='invented-later')

        mock_op.defer.assert_called_once_with(
            waiting_on=[mock_dep_op], delay=workitem.INITIAL_DEFER_DELAY)
        mock_op.execute.assert_not_called()
        mock_op.abort_for_unsuitable_dependency.assert_not_called()
        mock_op.cancel_for_missing_dependency.assert_not_called()

    def test_an_unknown_depends_on_state_past_the_budget_gives_up(self):
        mock_op, mock_dep_op = self._run_defer(
            DEPENDENCY_DEFER_BUDGET, 'depends_on',
            dep_state='invented-later')

        mock_op.abandon_dependency_wait.assert_called_once_with(mock_dep_op)
        mock_op.defer.assert_not_called()
        mock_op.execute.assert_not_called()

    def test_an_unknown_runs_after_state_defers(self):
        mock_op, mock_dep_op = self._run_defer(
            0, 'runs_after', dep_state='invented-later')

        mock_op.defer.assert_called_once_with(
            waiting_on=[mock_dep_op], delay=workitem.INITIAL_DEFER_DELAY)
        mock_op.execute.assert_not_called()

    def test_an_unknown_runs_after_state_past_the_budget_warns(self):
        # Ordering only, so it warns and runs, as a missing runs_after
        # dependency and an exhausted pending wait both do.
        mock_op, _ = self._run_defer(
            DEPENDENCY_DEFER_BUDGET, 'runs_after',
            dep_state='invented-later')

        mock_op.defer.assert_not_called()
        mock_op.execute.assert_called_once()
        messages = [c.args[1] for c in mock_op.add_event.call_args_list]
        self.assertIn(
            'warning, gave up waiting for an unknown runs_after '
            'dependency state', messages)

    def test_a_complete_depends_on_dependency_still_runs(self):
        # The negative control for the arm above: the one state which
        # satisfies the edge still satisfies it.
        mock_op, _ = self._run_defer(
            0, 'depends_on', dep_state=BaseClusterOperation.STATE_COMPLETE)

        mock_op.defer.assert_not_called()
        mock_op.execute.assert_called_once()

    def test_operation_which_has_run_is_skipped_before_its_dependencies(self):
        """A work item the stuck-row reaper re-queued after its op
        started must not have that op's dependencies judged again. A
        dependency cleaned up since would otherwise abort a COMPLETE
        instance_create and error the running instance it started.

        STATE_EXECUTING is in this list because an op in that state has
        also already run, and this dispatcher would never have executed
        it anyway -- the guard below the dependency walk required
        queued, so the walk could only have aborted or deferred an
        operation which had started (issue 4760).
        """
        for op_state in [BaseClusterOperation.STATE_EXECUTING,
                         BaseClusterOperation.STATE_COMPLETE,
                         BaseClusterOperation.STATE_ABORT,
                         BaseClusterOperation.STATE_ERROR,
                         BaseClusterOperation.STATE_DELETED]:
            for dep_missing, dep_state in [
                    (False, BaseClusterOperation.STATE_DELETED),
                    (True, BaseClusterOperation.STATE_QUEUED)]:
                with self.subTest(op_state=op_state, dep_missing=dep_missing):
                    mock_op, _ = self._run_defer(
                        DEPENDENCY_DEFER_BUDGET, 'depends_on',
                        dep_state=dep_state, dep_missing=dep_missing,
                        op_state=op_state)

                    mock_op.add_event.assert_called_once_with(
                        mock.ANY,
                        'skipping op which is no longer queued, it is '
                        f'{op_state}')
                    mock_op.abort_for_unsuitable_dependency.assert_not_called()
                    mock_op.cancel_for_missing_dependency.assert_not_called()
                    mock_op.abandon_dependency_wait.assert_not_called()
                    mock_op.defer.assert_not_called()
                    mock_op.execute.assert_not_called()

    def test_runs_after_below_budget_still_defers(self):
        mock_op, mock_dep_op = self._run_defer(
            DEPENDENCY_DEFER_BUDGET - 1, 'runs_after')

        mock_op.defer.assert_called_once_with(
            waiting_on=[mock_dep_op], delay=workitem.MAX_DEFER_DELAY)
        mock_op.execute.assert_not_called()

    def test_defer_not_called_when_dependency_complete(self):
        mock_op = mock.MagicMock()
        mock_op.state.value = BaseClusterOperation.STATE_QUEUED
        mock_op.depends_on = [{'op_type': 'net_op', 'op_uuid': DEP_UUID}]
        mock_op.runs_after = []

        mock_dep_op = mock.MagicMock()
        mock_dep_op.state.value = BaseClusterOperation.STATE_COMPLETE

        op_class = mock.MagicMock()
        op_class.from_db.return_value = mock_op
        dep_class = mock.MagicMock()
        dep_class.from_db.return_value = mock_dep_op
        classes = {'node_inst_netdesc_op': op_class, 'net_op': dep_class}

        job = workitem.Job.__new__(workitem.Job)
        job.queue_name = QUEUE_NAME
        # Set here because this Job skips __init__; the execution
        # duration event reads both (issue 3974).
        job.dequeued_at = None
        job.deliveries = None
        job.batch_size = None
        job.log = mock.MagicMock()
        job.workitem = {
            'operation_type': 'node_inst_netdesc_op',
            'operation_uuid': OP_UUID,
            'defer_count': 2
        }

        with mock.patch(
                'shakenfist.daemons.queues.workitem.get_object_class',
                side_effect=lambda op_type: classes[op_type]):
            job._cluster_operation_execute()

        mock_op.defer.assert_not_called()
        mock_op.execute.assert_called_once()


class StateReadsPerDispatchTest(base.ShakenFistTestCase):
    """How many times one dispatch reads the operation's state row.

    ``op.state`` is a property over a GetObjectState round trip, and the
    dispatcher used to make two of them for every work item it ran: one
    above the dependency walk and one below it. On sfcbr that was a
    visible step in the daemon's GetObjectState rate from the deploy
    which added the first of them (issue 4760).
    """

    def _state_property(self, *values):
        """A PropertyMock returning values in turn, then the last one.

        Reads past the end repeat the final value rather than raising
        StopIteration, so a test which asserts a read count fails on the
        count it is asserting rather than on an exhausted side effect.
        """
        states = [mock.MagicMock(value=v) for v in values]
        prop = mock.PropertyMock()
        prop.side_effect = lambda: states[
            min(prop.call_count - 1, len(states) - 1)]
        return prop

    def _run(self, state_prop, depends_on=(), runs_after=(),
             dep_state=BaseClusterOperation.STATE_COMPLETE):
        mock_op = mock.MagicMock()
        type(mock_op).state = state_prop
        mock_op.depends_on = list(depends_on)
        mock_op.runs_after = list(runs_after)

        mock_dep_op = mock.MagicMock()
        mock_dep_op.state.value = dep_state
        mock_dep_op.progress_token.return_value = None

        op_class = mock.MagicMock()
        op_class.from_db.return_value = mock_op
        dep_class = mock.MagicMock()
        dep_class.from_db.return_value = mock_dep_op
        classes = {'node_inst_netdesc_op': op_class, 'net_op': dep_class}

        job = workitem.Job.__new__(workitem.Job)
        job.queue_name = QUEUE_NAME
        # Set here because this Job skips __init__; the execution
        # duration event reads both (issue 3974).
        job.dequeued_at = None
        job.deliveries = None
        job.batch_size = None
        job.log = mock.MagicMock()
        job.workitem = {
            'operation_type': 'node_inst_netdesc_op',
            'operation_uuid': OP_UUID,
            'defer_count': 0
        }

        with mock.patch(
                'shakenfist.daemons.queues.workitem.get_object_class',
                side_effect=lambda op_type: classes[op_type]):
            job._cluster_operation_execute()

        return mock_op

    def test_dependency_free_dispatch_reads_state_once(self):
        """Nothing happens between the two checks for an op with no
        dependencies, so the second read cannot see anything the first
        did not."""
        state_prop = self._state_property(BaseClusterOperation.STATE_QUEUED)
        mock_op = self._run(state_prop)

        self.assertEqual(1, state_prop.call_count)
        mock_op.execute.assert_called_once()

    def test_skipped_op_reads_state_once(self):
        state_prop = self._state_property(BaseClusterOperation.STATE_COMPLETE)
        mock_op = self._run(state_prop)

        self.assertEqual(1, state_prop.call_count)
        mock_op.execute.assert_not_called()

    def test_dependency_walk_rereads_state_before_executing(self):
        """The walk does go to the database, so a concurrent writer has a
        window -- the re-read stays for ops which have dependencies."""
        for kind in ['depends_on', 'runs_after']:
            with self.subTest(kind=kind):
                state_prop = self._state_property(
                    BaseClusterOperation.STATE_QUEUED)
                dep = [{'op_type': 'net_op', 'op_uuid': DEP_UUID}]
                mock_op = self._run(state_prop, **{kind: dep})

                self.assertEqual(2, state_prop.call_count)
                mock_op.execute.assert_called_once()

    def test_abort_during_dependency_walk_is_still_caught(self):
        state_prop = self._state_property(
            BaseClusterOperation.STATE_QUEUED,
            BaseClusterOperation.STATE_ABORT)
        mock_op = self._run(
            state_prop,
            depends_on=[{'op_type': 'net_op', 'op_uuid': DEP_UUID}])

        self.assertEqual(2, state_prop.call_count)
        mock_op.execute.assert_not_called()


class MissingOperationTest(base.ShakenFistTestCase):
    """A work item which names an operation with no row any more.

    A work item exists only because its operation existed -- the
    operation, its state and the work item are written in one
    transaction, and a defer re-enqueues an operation it has just read --
    and the deleted-object sweep only hard deletes an object it has
    re-read in a final state. So this is the hard delete of an operation
    which has already finished, racing a work item which had not been
    dequeued yet, rather than lost work. Issue 5056: it was reported at
    ERROR, and the message named neither the operation nor its type, so
    no occurrence of it could be investigated.
    """

    def _run(self, payload):
        """Dispatch ``payload`` against an operation which is not there.

        Returns the mocked operation class and the job, so a caller can
        assert on the lookup and on what was logged.
        """
        op_class = mock.MagicMock()
        op_class.from_db.return_value = None

        job = workitem.Job.__new__(workitem.Job)
        job.queue_name = QUEUE_NAME
        # Set here because this Job skips __init__; the execution
        # duration event reads both (issue 3974).
        job.dequeued_at = None
        job.deliveries = None
        job.jobname = 'test-job'
        job.batch_size = None
        job.log = mock.MagicMock()
        job.workitem = payload

        with mock.patch(
                'shakenfist.daemons.queues.workitem.get_object_class',
                return_value=op_class):
            job._cluster_operation_execute()

        return op_class, job

    def test_missing_operation_warns_with_the_operation_named(self):
        _, job = self._run({
            'operation_type': 'node_inst_netdesc_op',
            'operation_uuid': OP_UUID,
            'defer_count': 3
        })

        job.log.with_fields.assert_called_once_with({
            'operation_type': 'node_inst_netdesc_op',
            'operation_uuid': OP_UUID,
            'defer_count': 3
        })
        job.log.with_fields.return_value.warning.assert_called_once()
        job.log.error.assert_not_called()
        job.log.with_fields.return_value.error.assert_not_called()

    def test_defer_count_defaults_to_zero_in_the_log(self):
        """A work item written by the enqueue carries no defer_count."""
        _, job = self._run({
            'operation_type': 'node_inst_netdesc_op',
            'operation_uuid': OP_UUID
        })

        job.log.with_fields.assert_called_once_with({
            'operation_type': 'node_inst_netdesc_op',
            'operation_uuid': OP_UUID,
            'defer_count': 0
        })

    def test_the_lookup_suppresses_the_generic_failure_audit(self):
        """The audit event would land on an object with no row, so no
        caller can read it back, and its one shared signature is what
        made the generic event untriageable (issue 3906)."""
        op_class, _ = self._run({
            'operation_type': 'node_inst_netdesc_op',
            'operation_uuid': OP_UUID
        })

        op_class.from_db.assert_called_once_with(
            OP_UUID, suppress_failure_audit=True)


class WorkItemResolutionTest(base.ShakenFistTestCase):
    """Which failures resolve the work item and which leave it claimed.

    Issue 3716 established the DatabaseUnavailable half: resolving a
    work item whose operation never ran silently drops the operation.
    Issue 4273 added StateWriteFailed: a state write the database
    reported as failed used to surface as an untyped RuntimeError,
    resolve the work item, and orphan the operation in 'queued' where
    the enqueue-side dedup adopted it forever.
    """

    def _run_job(self, side_effect):
        job = workitem.Job.__new__(workitem.Job)
        job.queue_name = QUEUE_NAME
        # Set here because this Job skips __init__; the execution
        # duration event reads both (issue 3974).
        job.dequeued_at = None
        job.deliveries = None
        job.jobname = 'test-job'
        job.log = mock.MagicMock()
        # Instance attribute shadows the method, as elsewhere in this
        # file.
        job._cluster_operation_execute = mock.MagicMock(
            side_effect=side_effect)

        with mock.patch(
                'shakenfist.daemons.queues.workitem.mariadb'
        ) as mock_mariadb:
            job.execute()
        return mock_mariadb

    def test_success_resolves_work_item(self):
        mock_mariadb = self._run_job(None)
        mock_mariadb.resolve_work_item.assert_called_once_with(
            QUEUE_NAME, 'test-job')

    def test_database_unavailable_leaves_item_claimed(self):
        mock_mariadb = self._run_job(
            exceptions.DatabaseUnavailable('down'))
        mock_mariadb.resolve_work_item.assert_not_called()

    def test_state_write_failed_leaves_item_claimed(self):
        mock_mariadb = self._run_job(
            exceptions.StateWriteFailed(
                'Failed to write state executing for net_op/x to MariaDB'))
        mock_mariadb.resolve_work_item.assert_not_called()

    def test_cannot_enqueue_work_leaves_item_claimed(self):
        """Issue 5215: a defer() whose enqueue the database refused
        leaves the operation queued with no work item to run it, which
        is the same stranding as a worker crash. Resolving this item
        would make the reaper's re-queue impossible. The gRPC path
        raised nothing at all before, so this arm is reachable on both
        transports now rather than on the direct one alone.
        """
        mock_mariadb = self._run_job(
            exceptions.CannotEnqueueWork(
                'work_queue insert failed for q'))
        mock_mariadb.resolve_work_item.assert_not_called()
