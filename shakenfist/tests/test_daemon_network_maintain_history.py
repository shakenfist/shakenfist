# Copyright 2026 Michael Still and contributors

"""The reconciliation guards when the history cannot be read.

The cooldown and circuit breaker read a network's recent terminal
operations. Since issue 5019 a read which fails raises rather than
answering an empty history, and an older sf-database in a rolling
upgrade fails it on every call (UNIMPLEMENTED). Nothing between the
guard and Job.execute() catches that, so before the guard caught it
the pass died there and was restarted by the monitor every 30 seconds
for the length of the window, taking every later network, the mesh and
route repairs and the stray vxlan handling with it.

Driven through the pass harness in test_daemon_network_maintain, which
is referred to through its module so that the loader does not collect
its test case a second time here.
"""

import grpc

from shakenfist import exceptions
from shakenfist.daemons.network import maintain
from shakenfist.tests import base
from shakenfist.tests import test_daemon_network_maintain as pipeline


def _history_unreadable_for(refusal, uuids, limits=(1, 5)):
    """A history read which raises for these networks and limits."""
    def _history(*, target_object_type, target_uuid, limit, op_type=None):
        if target_uuid in uuids and limit in limits:
            raise refusal
        return []
    return _history


class UnreadableHistoryTestCase(base.ShakenFistTestCase):
    _run_one_iteration = pipeline.MaintainPipelineTest._run_one_iteration

    def setUp(self):
        super().setUp()

        def _clear():
            maintain.RECONCILE_HISTORY_READ_FAILING = False
            maintain.QUIESCE_REPORTED.clear()
            maintain.HEALTH_CHECK_LAST.clear()
            maintain.EXTRA_VLANS_HISTORY.clear()
            maintain.EXTRA_VLANS_WARNED.clear()

        _clear()
        self.addCleanup(_clear)

    def _assert_only_net_a_is_skipped(self, refusal, limits):
        nets = [pipeline._build_mock_network(uuid='net-a', vxid=1),
                pipeline._build_mock_network(uuid='net-b', vxid=2)]
        active = self._run_one_iteration(
            network_node=True,
            networks=nets,
            recent_history_side_effect=_history_unreadable_for(
                refusal, {'net-a'}, limits))

        # The network whose history could not be read is left for a
        # later pass, the one after it is still repaired, and the pass
        # runs to its end rather than dying in the guard.
        enqueued = {
            call.kwargs['network_uuid'] for call in
            active['net_create_and_enqueue'].call_args_list}
        self.assertEqual({'net-b'}, enqueued)
        self.assertIsNotNone(pipeline._pass_cost_fields(active))

    def test_an_older_database_does_not_end_the_pass(self):
        refusal = exceptions.DatabaseCallFailed(
            'Method not found', code=grpc.StatusCode.UNIMPLEMENTED)
        self._assert_only_net_a_is_skipped(refusal, limits=(1,))

    def test_an_exhausted_retry_budget_skips_the_network(self):
        # The base class too: a tier which did not answer is no more a
        # history than one which refused. Failing only the circuit
        # breaker's read shows that read is guarded as well as the
        # cooldown's.
        self._assert_only_net_a_is_skipped(
            exceptions.DatabaseUnavailable('retries exhausted'), limits=(5,))

    def test_it_is_logged_once_per_episode(self):
        # Every drifted network fails the same way on every pass, so the
        # failure is logged on the way in and on the way out.
        refusal = exceptions.DatabaseUnavailable('retries exhausted')
        nets = [pipeline._build_mock_network(uuid='net-a', vxid=1),
                pipeline._build_mock_network(uuid='net-b', vxid=2)]
        active = self._run_one_iteration(
            network_node=True, networks=nets,
            recent_history_side_effect=_history_unreadable_for(
                refusal, {'net-a', 'net-b'}))

        warnings = [
            call for call in
            active['log'].with_fields.return_value.warning.call_args_list
            if 'reconciliation history' in call.args[0]]
        self.assertEqual(1, len(warnings))
        self.assertTrue(maintain.RECONCILE_HISTORY_READ_FAILING)
        active['net_create_and_enqueue'].assert_not_called()

        active = self._run_one_iteration(network_node=True, networks=nets)
        self.assertFalse(maintain.RECONCILE_HISTORY_READ_FAILING)
        recovered = [
            call for call in active['log'].info.call_args_list
            if call.args and 'reconciliation history' in call.args[0].lower()]
        self.assertEqual(1, len(recovered))
        self.assertEqual(
            {'net-a', 'net-b'},
            {call.kwargs['network_uuid'] for call in
             active['net_create_and_enqueue'].call_args_list})

