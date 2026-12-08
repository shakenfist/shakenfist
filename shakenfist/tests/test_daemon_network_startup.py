# Copyright 2026 Michael Still and contributors

"""sf-net clears the claims its previous process left on its queues.

A claim an sf-net could not give back -- it crashed, or was killed while an
operation ran -- waited for the stuck-row reaper, 30 minutes, and every
request for the same work in the meantime was deduplicated onto the
stranded operation (#4660). Only this node's sf-net drains its queues, so it
clears them at startup, before its dispatcher runs.
"""

from unittest import mock

from shakenfist import exceptions
from shakenfist.daemons.network import main as network_main
from shakenfist.tests import base


NODE_UUID = 'aabbccdd-1234-5678-abcd-000000000002'


class ResetNetworkQueuesTestCase(base.ShakenFistTestCase):
    def _queues_reset(self, is_network_node, side_effect=None):
        with mock.patch.object(network_main.config, 'NODE_IS_NETWORK_NODE', is_network_node), \
                mock.patch.object(network_main, 'mariadb') as mock_mariadb:
            mock_mariadb.restart_work_queue.side_effect = side_effect
            network_main.reset_network_queues(NODE_UUID)
        return [c.args[0] for c in mock_mariadb.restart_work_queue.call_args_list]

    def test_the_dispatchers_queues_are_reset(self):
        for is_network_node in (True, False):
            with self.subTest(is_network_node=is_network_node):
                with mock.patch.object(network_main.config, 'NODE_IS_NETWORK_NODE', is_network_node):
                    expected = network_main.workitem.dispatcher_queue_names(NODE_UUID)
                self.assertEqual(expected, self._queues_reset(is_network_node))

    def test_only_the_network_node_resets_the_shared_queues(self):
        # Every other node's sf-net leaves them alone: only the network node
        # drains them, so only its claims can be there.
        shared = [q for q in self._queues_reset(True) if q.startswith('networknode-')]
        self.assertEqual(5, len(shared))
        self.assertEqual(
            [], [q for q in self._queues_reset(False) if not q.startswith(f'{NODE_UUID}-network-')])

    def test_a_queue_which_cannot_be_reset_does_not_stop_the_rest(self):
        reset = self._queues_reset(
            False, side_effect=[exceptions.DatabaseUnavailable('down'), None, None, None, None])
        self.assertEqual(5, len(reset))


class QueueLengthDoesNotGateWorkerSupervisionTestCase(
        base.ShakenFistTestCase):
    """A metrics read must not stop a dead worker being restarted.

    The queue length feeds one debug log. It used to answer (0, 0, 0) on
    a failed read; since #5019 it raises, and it sits in the same try as
    the worker (re)start loop -- so sharing that handler meant a
    transient database failure abandoned the iteration before any dead
    worker was restarted, and the loop then idled five seconds and tried
    again. Self-healing, but it made worker supervision depend on an
    advisory metric.
    """

    def _one_iteration(self, queue_length_error=None):
        m = network_main.Monitor.__new__(network_main.Monitor)
        m.abort_path = '/nonexistent/sf-test-net-abort-path'
        m.workers = {}
        m.wait_for_nodelock = mock.MagicMock()
        m.reap_workers = mock.MagicMock()
        m.cluster_stable = mock.MagicMock(return_value=True)
        m.start_job = mock.MagicMock()
        # Run the body once, then leave: idle() is the only call after
        # the worker loop, so raising out of it ends the iteration
        # without reaching the next check_abort_path().
        m.idle = mock.MagicMock(side_effect=_StopIterating())

        with mock.patch.object(network_main, 'mariadb') as mock_mariadb, \
                mock.patch.object(network_main, 'node_job_classes',
                                  return_value={'job': object()}):
            if queue_length_error is None:
                mock_mariadb.get_work_queue_length.return_value = (0, 0, 0)
            else:
                mock_mariadb.get_work_queue_length.side_effect = (
                    queue_length_error)
            try:
                m._run_inner()
            except _StopIterating:
                pass

        return m

    def test_a_failed_queue_length_read_still_starts_the_workers(self):
        m = self._one_iteration(
            exceptions.DatabaseUnavailable('tier down'))
        m.start_job.assert_called_once()

    def test_the_workers_start_when_the_read_succeeds_too(self):
        # The control: proves the assertion above is about the failed
        # read and not about a loop which starts nothing either way.
        m = self._one_iteration()
        m.start_job.assert_called_once()


class _StopIterating(Exception):
    """Ends the single loop iteration the test above drives."""


class MainResetsBeforeDispatchTestCase(base.ShakenFistTestCase):
    def _main(self, order, node_uuid):
        """Run sf-net's main() with config.NODE_UUID set to node_uuid, and
        return config.NODE_UUID as the monitor's dispatcher would see it."""
        mock_node = mock.Mock()
        mock_node.from_db.return_value.uuid = NODE_UUID
        with mock.patch.object(network_main, 'reset_network_queues', order.reset), \
                mock.patch.object(network_main, 'Monitor', order.Monitor), \
                mock.patch.object(network_main, 'daemon'), \
                mock.patch.object(network_main, 'Node', mock_node), \
                mock.patch.object(network_main, 'setproctitle'), \
                mock.patch.object(network_main, 'util_exceptions'), \
                mock.patch.object(network_main.config, 'NODE_IS_NETWORK_NODE', False), \
                mock.patch.object(network_main.config, 'NODE_UUID', node_uuid):
            network_main.main()
            return network_main.config.NODE_UUID

    def test_queues_are_reset_before_the_monitor_runs(self):
        order = mock.Mock()
        self._main(order, NODE_UUID)
        calls = [c[0] for c in order.mock_calls]
        self.assertEqual(['reset', 'Monitor', 'Monitor().run'], calls)
        order.reset.assert_called_once_with(NODE_UUID)

    def test_the_queues_reset_are_the_ones_the_dispatcher_drains(self):
        # Without SHAKENFIST_NODE_UUID the monitor only resolves it once it
        # starts, after the reset; the dispatcher names its queues from it.
        order = mock.Mock()
        self.assertEqual(NODE_UUID, self._main(order, None))
        order.reset.assert_called_once_with(NODE_UUID)
