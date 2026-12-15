# Copyright 2026 Michael Still and contributors
#
# Tests for the "sf-ctl operation" family: the admin surface for listing,
# inspecting and resolving cluster operations. Before it existed, clearing
# a stuck operation meant an UPDATE against object_states as MariaDB root
# (issue 5282), so the cases which matter most here are the half-deleted
# shapes -- an operation whose cluster_operations row has gone while its
# state row still says "queued" -- and the refusals which keep a failed
# read from reading as "nothing is in flight".

import time
from unittest import mock

from click.testing import CliRunner

from shakenfist.exceptions import DatabaseUnavailable
from shakenfist.exceptions import InvalidStateException
from shakenfist.schema.cluster_operation_target import ClusterOperationTargetData
from shakenfist.schema.object_state import State
from shakenfist.tests import base


OP_UUID = 'aaaaaaaa-1111-2222-3333-444444444444'
NODE_UUID = 'bbbbbbbb-1111-2222-3333-444444444444'
NET_UUID = 'cccccccc-1111-2222-3333-444444444444'


class _FakeNode:
    def __init__(self, fqdn, state_value):
        self.fqdn = fqdn
        self.state = mock.Mock(value=state_value)


def _target(observational=False):
    return ClusterOperationTargetData(
        operation_uuid=OP_UUID, operation_type='net_op',
        target_object_type='network', target_uuid=NET_UUID,
        sequence_number=1, created_at=time.time() - 60.0,
        observational=observational)


def _header(node_uuid=NODE_UUID):
    return {
        'uuid': OP_UUID,
        'operation_type': 'net_op',
        'created_at': time.time() - 60.0,
        'priority': 'user_facing',
        'tasks': ['network_deploy'],
        'node_uuid': node_uuid,
    }


class OperationCommandsTestCase(base.ShakenFistTestCase):
    """Drives the operation group against a mocked database client."""

    def setUp(self):
        super().setUp()
        self.runner = CliRunner()

        self.mariadb = mock.MagicMock()
        self.mariadb.get_objects_by_state.return_value = []
        self.mariadb.get_cluster_operation.return_value = None
        self.mariadb.get_cluster_operation_targets.return_value = []
        self.mariadb.get_cluster_operation_error.return_value = None
        self.mariadb.get_state_checked.return_value = (True, None)
        patcher = mock.patch('shakenfist.client.ctl_operations.mariadb', self.mariadb)
        patcher.start()
        self.addCleanup(patcher.stop)

        config_patcher = mock.patch(
            'shakenfist.client.ctl_operations.config.CLUSTER_OP_UNCLAIMED_THRESHOLD', 300)
        config_patcher.start()
        self.addCleanup(config_patcher.stop)

        node_patcher = mock.patch(
            'shakenfist.client.ctl_operations.Node.from_db',
            return_value=_FakeNode('sf-2', 'created'))
        self.node_from_db = node_patcher.start()
        self.addCleanup(node_patcher.stop)

        event_patcher = mock.patch(
            'shakenfist.client.ctl_operations.eventlog.add_event_multi')
        self.add_event_multi = event_patcher.start()
        self.addCleanup(event_patcher.stop)

    def _only_op(self, state_value='queued', age=60.0, header=_header,
                 targets=None):
        """Make the mocks answer with exactly one net_op."""
        def by_state(object_type, states):
            return [OP_UUID] if object_type.value == 'net_op' else []

        self.mariadb.get_objects_by_state.side_effect = by_state
        self.mariadb.get_cluster_operation.return_value = (
            header() if callable(header) else header)
        self.mariadb.get_state_checked.return_value = (
            True, State(value=state_value, update_time=time.time() - age,
                        message=None))
        self.mariadb.get_cluster_operation_targets.return_value = (
            [_target()] if targets is None else targets)

    # ---- list ------------------------------------------------------

    def test_list_reports_nothing_in_flight(self):
        from shakenfist.client.ctl_operations import operation_list

        result = self.runner.invoke(operation_list)

        self.assertEqual(result.exit_code, 0)
        self.assertIn('No operation matched', result.output)

    def test_list_reports_an_in_flight_operation(self):
        from shakenfist.client.ctl_operations import operation_list

        self._only_op()
        result = self.runner.invoke(operation_list)

        self.assertEqual(result.exit_code, 0)
        self.assertIn(OP_UUID, result.output)
        self.assertIn('net_op', result.output)
        self.assertIn('queued', result.output)
        self.assertIn('sf-2', result.output)
        self.assertIn('network_deploy', result.output)
        self.assertIn(NET_UUID, result.output)

    def test_list_refuses_a_failed_state_read(self):
        # A failed read reported as an empty listing is the answer which
        # sends an operator looking somewhere else entirely.
        from shakenfist.client.ctl_operations import operation_list

        self.mariadb.get_objects_by_state.return_value = None
        result = self.runner.invoke(operation_list)

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('understate', result.output)

    def test_list_refuses_an_unknown_state(self):
        from shakenfist.client.ctl_operations import operation_list

        result = self.runner.invoke(operation_list, ['--state', 'sideways'])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('not a cluster operation state', result.output)

    def test_list_refuses_more_than_it_will_read(self):
        from shakenfist.client.ctl_operations import operation_list

        self.mariadb.get_objects_by_state.return_value = [
            f'{i:08x}-1111-2222-3333-444444444444' for i in range(600)]
        result = self.runner.invoke(operation_list)

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('more than this command reads', result.output)

    def test_list_stuck_finds_the_operation_with_no_header(self):
        from shakenfist.client.ctl_operations import operation_list

        self._only_op(header=None)
        result = self.runner.invoke(operation_list, ['--stuck'])

        self.assertEqual(result.exit_code, 0)
        self.assertIn('no cluster_operations row', result.output)

    def test_list_stuck_finds_an_aged_operation(self):
        from shakenfist.client.ctl_operations import operation_list

        self._only_op(age=4000.0)
        result = self.runner.invoke(operation_list, ['--stuck'])

        self.assertEqual(result.exit_code, 0)
        self.assertIn('CLUSTER_OP_UNCLAIMED_THRESHOLD', result.output)

    def test_list_stuck_finds_an_operation_on_an_inactive_node(self):
        from shakenfist.client.ctl_operations import operation_list

        self._only_op()
        self.node_from_db.return_value = _FakeNode('sf-2', 'missing')
        result = self.runner.invoke(operation_list, ['--stuck'])

        self.assertEqual(result.exit_code, 0)
        self.assertIn('node sf-2 is in state missing', result.output)

    def test_list_stuck_skips_a_healthy_operation(self):
        from shakenfist.client.ctl_operations import operation_list

        self._only_op()
        result = self.runner.invoke(operation_list, ['--stuck'])

        self.assertEqual(result.exit_code, 0)
        self.assertIn('No operation matched', result.output)

    def test_list_filters_by_node_and_target(self):
        from shakenfist.client.ctl_operations import operation_list

        self._only_op()
        kept = self.runner.invoke(
            operation_list, ['--node', 'sf-2', '--target', NET_UUID])
        self.assertEqual(kept.exit_code, 0)
        self.assertIn(OP_UUID, kept.output)

        dropped = self.runner.invoke(operation_list, ['--node', 'sf-9'])
        self.assertEqual(dropped.exit_code, 0)
        self.assertNotIn(OP_UUID, dropped.output)

        other = self.runner.invoke(operation_list, ['--target', OP_UUID])
        self.assertEqual(other.exit_code, 0)
        self.assertNotIn('net_op', other.output)

    def test_list_json_carries_the_stuck_reasons(self):
        from shakenfist.client.ctl_operations import operation_list

        self._only_op(header=None)
        result = self.runner.invoke(operation_list, ['--stuck', '--json'])

        self.assertEqual(result.exit_code, 0)
        self.assertIn('"stuck_reasons"', result.output)
        self.assertIn('"has_header": false', result.output)

    def test_list_says_when_the_age_test_is_disabled(self):
        from shakenfist.client.ctl_operations import operation_list

        with mock.patch(
                'shakenfist.client.ctl_operations.config.'
                'CLUSTER_OP_UNCLAIMED_THRESHOLD', 0):
            result = self.runner.invoke(operation_list, ['--stuck'])

        self.assertEqual(result.exit_code, 0)
        self.assertIn('the age test is', result.output)

    # ---- show ------------------------------------------------------

    def test_show_names_the_half_deleted_shape(self):
        from shakenfist.client.ctl_operations import operation_show

        self.mariadb.get_cluster_operation.return_value = None
        self.mariadb.get_cluster_operation_targets.return_value = [_target()]
        self.mariadb.get_state_checked.return_value = (
            True, State(value='queued', update_time=time.time() - 60.0,
                        message=None))

        result = self.runner.invoke(operation_show, [OP_UUID])

        self.assertEqual(result.exit_code, 0)
        self.assertIn('cluster_operations row is gone', result.output)
        self.assertIn('issue 5281', result.output)
        self.assertIn('cluster_operations=0', result.output)
        self.assertIn('cluster_operation_targets=1', result.output)
        self.assertIn('object_states=1', result.output)

    def test_show_agrees_when_all_three_rows_do(self):
        from shakenfist.client.ctl_operations import operation_show

        self._only_op()
        result = self.runner.invoke(operation_show, [OP_UUID])

        self.assertEqual(result.exit_code, 0)
        self.assertIn('All three rows agree', result.output)

    def test_show_refuses_an_unknown_operation(self):
        from shakenfist.client.ctl_operations import operation_show

        result = self.runner.invoke(operation_show, [OP_UUID])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('is known', result.output)

    def test_show_does_not_claim_an_absence_on_a_failed_read(self):
        from shakenfist.client.ctl_operations import operation_show

        self.mariadb.get_cluster_operation.return_value = _header()
        self.mariadb.get_state_checked.return_value = (False, None)

        result = self.runner.invoke(operation_show, [OP_UUID])

        self.assertEqual(result.exit_code, 0)
        self.assertIn('object_states read failed', result.output)
        self.assertNotIn('All three rows agree', result.output)

    def test_show_refuses_a_type_this_release_does_not_know(self):
        # A rolling upgrade leaves rows written by a newer peer. Saying so
        # beats the KeyError every read below it would raise.
        from shakenfist.client.ctl_operations import operation_show

        header = _header()
        header['operation_type'] = 'from_the_future_op'
        self.mariadb.get_cluster_operation.return_value = header

        result = self.runner.invoke(operation_show, [OP_UUID])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('not an operation type this release knows',
                      result.output)

    def test_show_reports_a_database_failure_rather_than_a_miss(self):
        from shakenfist.client.ctl_operations import operation_show

        self.mariadb.get_cluster_operation.side_effect = DatabaseUnavailable(
            'tier is down')

        result = self.runner.invoke(operation_show, [OP_UUID])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('could not read cluster operation', result.output)

    # ---- abort -----------------------------------------------------

    def _abort_class(self, op):
        """Patch the operation class map so abort finds a stub class."""
        cls = mock.MagicMock()
        cls.from_db.return_value = op
        cls.state_only_handle.return_value = op
        patcher = mock.patch.dict(
            'shakenfist.client.ctl_operations.OPERATION_NAMES_TO_CLASSES',
            {'net_op': cls})
        patcher.start()
        self.addCleanup(patcher.stop)
        return cls

    def test_abort_moves_a_queued_operation(self):
        from shakenfist.client.ctl_operations import operation_abort

        self._only_op()
        op = mock.MagicMock()
        op.state = mock.Mock(value='abort')
        cls = self._abort_class(op)

        result = self.runner.invoke(
            operation_abort, [OP_UUID, '--reason', 'network wedged'])

        self.assertEqual(result.exit_code, 0)
        cls.from_db.assert_called_once_with(
            OP_UUID, suppress_failure_audit=True)
        cls.state_only_handle.assert_not_called()
        op.abort.assert_called_once_with('network wedged')
        references = self.add_event_multi.call_args[0][1]
        self.assertIn(('net_op', OP_UUID), references)
        self.assertIn(('network', NET_UUID), references)

    def test_abort_clears_an_operation_with_no_header(self):
        from shakenfist.client.ctl_operations import operation_abort

        self._only_op(header=None)
        op = mock.MagicMock()
        op.state = mock.Mock(value='abort')
        cls = self._abort_class(op)
        # from_db() reads cluster_operations, so it finds nothing here.
        cls.from_db.return_value = None

        result = self.runner.invoke(operation_abort, [OP_UUID])

        self.assertEqual(result.exit_code, 0)
        self.assertIn('no cluster_operations row', result.output)
        cls.state_only_handle.assert_called_once_with(OP_UUID)
        op.abort.assert_called_once()

    def test_abort_refuses_a_terminal_operation(self):
        from shakenfist.client.ctl_operations import operation_abort

        self._only_op(state_value='complete')
        op = mock.MagicMock()
        self._abort_class(op)

        result = self.runner.invoke(operation_abort, [OP_UUID])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('not in flight', result.output)
        op.abort.assert_not_called()

    def test_abort_refuses_a_failed_state_read(self):
        from shakenfist.client.ctl_operations import operation_abort

        self._only_op()
        self.mariadb.get_state_checked.return_value = (False, None)
        op = mock.MagicMock()
        self._abort_class(op)

        result = self.runner.invoke(operation_abort, [OP_UUID])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('nothing was changed', result.output)
        op.abort.assert_not_called()

    def test_abort_reports_a_refused_transition(self):
        from shakenfist.client.ctl_operations import operation_abort

        self._only_op()
        op = mock.MagicMock()
        op.abort.side_effect = InvalidStateException('already terminal')
        self._abort_class(op)

        result = self.runner.invoke(operation_abort, [OP_UUID])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('would not move to abort', result.output)
        # An event announcing an abort the state machine refused is a
        # record of something that did not happen.
        self.add_event_multi.assert_not_called()

    def test_abort_refuses_an_unknown_operation(self):
        from shakenfist.client.ctl_operations import operation_abort

        result = self.runner.invoke(operation_abort, [OP_UUID])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn('nothing to abort', result.output)
