# Copyright 2026 Michael Still and contributors

"""The quiesce guard's queue depth read, when it cannot be read.

The guard sums the network queue family's depth and skips the pass when
it exceeds MAINTAIN_QUEUE_DEPTH_THRESHOLD. Before issue 5215 a failed
read answered zeros -- the servicer caught every exception and returned
QueueLengthReply(0, 0, 0) with an OK status, and the direct path
returned (0, 0, 0) on OperationalError -- so the guard read a database
failure as an idle queue and went on enqueueing reconciliation. The
other half of the same defect was a transport failure: the read is made
outside any try, so a DatabaseUnavailable ended Job.execute() and the
monitor restarted the pass every 30 seconds for the length of the
outage.

Both are now the same answer: None from the depth read, and the pass is
skipped rather than ended.

The pass itself is driven through the harness in
test_daemon_network_maintain, which is referred to through its module so
that the loader does not collect its test case a second time here.
"""

from unittest import mock

from shakenfist.daemons.network import maintain
from shakenfist.exceptions import DatabaseCallFailed
from shakenfist.exceptions import DatabaseUnavailable
from shakenfist.tests import base
from shakenfist.tests import test_daemon_network_maintain as pipeline


class CombinedQueueDepthTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()

        def _clear():
            maintain.QUEUE_DEPTH_READ_FAILING = False

        _clear()
        self.addCleanup(_clear)

        self.job = maintain.Job.__new__(maintain.Job)
        self.job.name = 'test-maintain'

        patches = {
            'config': mock.patch(
                'shakenfist.daemons.network.maintain.config'),
            'mariadb': mock.patch(
                'shakenfist.daemons.network.maintain.mariadb'),
            'log': mock.patch('shakenfist.daemons.network.maintain.LOG'),
            'node_queues': mock.patch(
                'shakenfist.daemons.network.maintain'
                '.get_node_network_queues'),
            'all_queues': mock.patch(
                'shakenfist.daemons.network.maintain'
                '.get_all_network_queues'),
        }
        self.active = {name: p.start() for name, p in patches.items()}
        for p in patches.values():
            self.addCleanup(p.stop)

        self.active['config'].NODE_IS_NETWORK_NODE = False
        self.active['config'].NODE_UUID = 'node-uuid-test'
        self.active['node_queues'].return_value = ['q-node-a', 'q-node-b']
        self.active['all_queues'].return_value = ['q-cluster-a']

    def test_a_readable_depth_is_summed(self):
        # The negative control: without it every assertion below would
        # pass against a function which answered None unconditionally.
        self.active['mariadb'].get_work_queue_length.return_value = (
            1, 2, 3)
        self.assertEqual(12, self.job._combined_network_queue_depth())

    def test_an_unreadable_depth_is_none_not_a_partial_sum(self):
        # The second queue cannot be read. A sum of the first alone is
        # indistinguishable from a shallower queue family, which is
        # what the caller then compares against its threshold.
        self.active['mariadb'].get_work_queue_length.side_effect = [
            (10, 0, 0), DatabaseUnavailable('tier is gone')]
        self.assertIsNone(self.job._combined_network_queue_depth())

    def test_a_failed_call_is_also_unreadable(self):
        # DatabaseCallFailed subclasses DatabaseUnavailable, which is
        # how the servicer's INTERNAL arrives, and an sf-database too
        # old to answer GetQueueLength at all arrives the same way.
        self.active['mariadb'].get_work_queue_length.side_effect = (
            DatabaseCallFailed('servicer raised'))
        self.assertIsNone(self.job._combined_network_queue_depth())

    def test_the_failure_is_logged_once_per_episode(self):
        self.active['mariadb'].get_work_queue_length.side_effect = (
            DatabaseUnavailable('tier is gone'))

        self.assertIsNone(self.job._combined_network_queue_depth())
        self.assertIsNone(self.job._combined_network_queue_depth())
        self.assertIsNone(self.job._combined_network_queue_depth())

        warnings = (self.active['log'].with_fields.return_value
                    .warning.call_args_list)
        self.assertEqual(1, len(warnings))

    def test_recovery_is_logged_and_the_latch_clears(self):
        # A latch which never cleared would silence the next episode
        # for the life of the process.
        self.active['mariadb'].get_work_queue_length.side_effect = (
            DatabaseUnavailable('tier is gone'))
        self.assertIsNone(self.job._combined_network_queue_depth())

        self.active['mariadb'].get_work_queue_length.side_effect = None
        self.active['mariadb'].get_work_queue_length.return_value = (
            0, 0, 0)
        self.assertEqual(0, self.job._combined_network_queue_depth())
        self.assertFalse(maintain.QUEUE_DEPTH_READ_FAILING)

        self.active['mariadb'].get_work_queue_length.side_effect = (
            DatabaseUnavailable('tier is gone again'))
        self.assertIsNone(self.job._combined_network_queue_depth())
        warnings = (self.active['log'].with_fields.return_value
                    .warning.call_args_list)
        self.assertEqual(2, len(warnings))


class UnreadableDepthPassTestCase(base.ShakenFistTestCase):
    """What the pass does with a depth it could not read."""

    _run_one_iteration = pipeline.MaintainPipelineTest._run_one_iteration

    def setUp(self):
        super().setUp()

        def _clear():
            maintain.QUEUE_DEPTH_READ_FAILING = False
            maintain.QUIESCE_REPORTED.clear()
            maintain.HEALTH_CHECK_LAST.clear()
            maintain.EXTRA_VLANS_HISTORY.clear()
            maintain.EXTRA_VLANS_WARNED.clear()

        _clear()
        self.addCleanup(_clear)

    def test_an_unreadable_depth_skips_the_pass(self):
        active = self._run_one_iteration(
            network_node=True,
            networks=[pipeline._build_mock_network()],
            queue_depth_error=DatabaseUnavailable('tier is gone'),
        )

        # Skipped before discovery, exactly as an over-threshold depth
        # is: nothing new is enqueued onto a queue family whose depth
        # the database tier could not report.
        active['network'].Network.from_db.assert_not_called()
        active['net_create_and_enqueue'].assert_not_called()
        active['nn_create_and_enqueue'].assert_not_called()
        active['net_ip_create_and_enqueue'].assert_not_called()

    def test_an_unreadable_depth_does_not_end_the_pass(self):
        # The error must not escape Job.execute(): the monitor restarts
        # a pass which has exited, so an escaping error becomes a
        # restart every 30 seconds for the length of the outage. The
        # harness would re-raise, so reaching the assertions is the
        # test; the node event is deliberately not attempted either,
        # since that write goes to the tier which just failed.
        active = self._run_one_iteration(
            network_node=True,
            networks=[pipeline._build_mock_network()],
            queue_depth_error=DatabaseUnavailable('tier is gone'),
        )

        node = active['node'].from_db.return_value
        node.add_event.assert_not_called()
