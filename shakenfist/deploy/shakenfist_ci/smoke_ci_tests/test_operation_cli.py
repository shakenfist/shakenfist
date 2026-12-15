# Copyright 2026 Michael Still and contributors
"""The "sf-ctl operation" family, run on a node against real operations.

Issue 5282: there was no supported way for an operator to list, inspect
or resolve a cluster operation, so clearing a stuck one meant an UPDATE
against ``object_states`` as MariaDB root. The unit suite drives these
commands against a mocked database client; this asserts that they work
on a real node, against operations the cluster actually enqueued, with
the config and the gRPC routing a deployed node has.

In the smoke suite rather than the cluster suite because nothing here is
multi-node -- one node, one operation -- and a cluster-only test would
run for the first time in the merge queue.
"""

import json

from shakenfist_ci import base
from shakenfist_ci import process


# sf-ctl is a venv entry point, on neither PATH nor sudo's secure_path,
# so it has to be named by its absolute path -- the same way
# cluster_ci_tests/test_nodes.py names it.
SF_CTL = '/srv/shakenfist/venv/bin/sf-ctl'


class TestClusterOperationCli(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'opcli'
        super().__init__(*args, **kwargs)

    def _ctl(self, node, args, check_exit_code=True):
        return self._node_exec(
            node, [SF_CTL, 'operation', *args], sudo=True,
            check_exit_code=check_exit_code)

    def _a_node(self):
        node = self._network_node()
        self._require_node_exec(node)
        self._require_node_sudo(node)
        return node

    def _a_completed_network_operation(self):
        """A network, and one completed cluster operation which targeted it.

        Deploying a network enqueues at least one operation, and the
        await helper does not return until every one of them has
        finished, so there is always one to read back -- for the
        CLUSTER_OPERATION_RETENTION window, which is fifteen minutes by
        default and far longer than this test.
        """
        net = self.test_client.allocate_network(
            '192.168.243.0/24', True, True, '%s-net' % self.namespace)
        self._await_networks_ready([net['uuid']])
        self._await_network_operations_complete(net['uuid'])

        every = self.test_client.get_network_clusteroperations(
            net['uuid'], all=True)
        finished = [op for op in every
                    if op['state'] in ('complete', 'abort', 'deleted')]
        self.assertNotEqual(
            [], finished,
            'Deploying a network reported no finished cluster operation, '
            'so there is nothing for sf-ctl to be asked about: %s' % every)
        return net, finished[0]

    def test_operation_list_runs_on_a_node(self):
        node = self._a_node()

        out, _ = self._ctl(node, ['list', '--json'])
        report = json.loads(out)

        for key in ('states', 'operations', 'matched', 'not_shown',
                    'unclaimed_threshold'):
            self.assertIn(key, report)
        # The default selection is the in-flight states, and nothing else.
        self.assertEqual(
            ['queued', 'preflight', 'executing'], report['states'])

    def test_operation_list_stuck_runs_on_a_node(self):
        # --stuck is the verb an operator reaches for first, and it reads
        # the node roster as well as the operation rows, so it is worth
        # exercising separately from the plain listing.
        node = self._a_node()

        out, _ = self._ctl(node, ['list', '--stuck', '--json'])
        report = json.loads(out)

        for op in report['operations']:
            self.assertNotEqual(
                [], op['stuck_reasons'],
                '--stuck listed an operation with no reason to be in it: '
                '%s' % json.dumps(op, sort_keys=True))

    def test_operation_show_reports_all_three_rows(self):
        node = self._a_node()
        net, op = self._a_completed_network_operation()

        out, _ = self._ctl(node, ['show', op['uuid'], '--json'])
        detail = json.loads(out)

        self.assertEqual(op['uuid'], detail['uuid'])
        self.assertEqual(op['operation_type'], detail['operation_type'])
        self.assertTrue(
            detail['has_header'],
            'A finished operation inside the retention window has no '
            'cluster_operations row: %s' % json.dumps(detail, sort_keys=True))
        self.assertIn(
            net['uuid'], [t['target_uuid'] for t in detail['targets']],
            'The operation does not report the network it targeted: %s'
            % json.dumps(detail, sort_keys=True))
        self.assertEqual(
            ['All three rows agree.'], detail['consistency'],
            'A healthy finished operation did not read as consistent: %s'
            % json.dumps(detail, sort_keys=True))

    def test_operation_show_refuses_an_unknown_operation(self):
        node = self._a_node()

        self.assertRaises(
            process.ProcessExecutionError, self._ctl, node,
            ['show', '11111111-2222-3333-4444-555555555555'])

    def test_operation_abort_refuses_a_finished_operation(self):
        # Deliberately the only abort this suite performs. The cluster is
        # shared, so aborting something in flight would break whichever
        # test was waiting on it; a refusal still proves the verb resolves
        # the operation, reads its state and declines through the same
        # path a real abort takes.
        node = self._a_node()
        _, op = self._a_completed_network_operation()

        _, err = self._ctl(node, ['abort', op['uuid']], check_exit_code=False)
        out, _ = self._ctl(node, ['show', op['uuid'], '--json'])

        self.assertIn('not in flight', err)
        self.assertEqual(op['state'], json.loads(out)['state'])
