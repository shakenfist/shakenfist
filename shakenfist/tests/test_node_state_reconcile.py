# Copyright 2026 Michael Still and contributors

"""Every node state must survive a daemon state write.

Issue 5302: a node left in state 'deleted' crash looped every daemon on it,
about once every six seconds, because set_daemon_state()'s degraded reconcile
skipped a denylist of node states which did not name 'deleted'. The reconcile
therefore attempted deleted -> degraded, which Node.state_targets does not
declare, and the InvalidStateException escaped record_start(), then
record_exit(), and the unit exited non-zero for systemd to restart.

A denylist is found in production one state at a time -- this was the third
instance of the same collision, after issue 4507 and the message-prefix
workaround which used to live in daemon.record_exit() -- so these tests
enumerate Node.state_targets rather than naming the states that have bitten
us. A node state added later is covered the day it is added.
"""

from unittest import mock
from uuid import UUID

from shakenfist.node import Node
from shakenfist.schema.object_state import State
from shakenfist.tests import base


TEST_UUID = UUID('12345678-1234-4321-8234-123456789012')
TEST_FQDN = 'node1.example.com'
TEST_IP = '10.0.0.1'

# The lifecycle states the sentinels ask for: sentinel-first sets degraded on
# start and stopped on stop, sentinel-last sets created on start and stopping
# on stop.
SENTINEL_TARGETS = (
    Node.STATE_CREATED, Node.STATE_DEGRADED, Node.STATE_STOPPING,
    Node.STATE_STOPPED)


def _make_node():
    n = Node.__new__(Node)
    n._Node__fqdn = TEST_FQDN
    n._Node__ip = TEST_IP
    n._Node__attributes = None
    n._Node__attributes_loaded = False
    n._DatabaseBackedObject__uuid = TEST_UUID
    n._DatabaseBackedObject__version = Node.current_version
    n._DatabaseBackedObject__in_memory_only = False
    n.add_event = mock.MagicMock()
    return n


def _node_states():
    """Every node state the transition table knows, bar the pre-creation one."""
    return sorted(s for s in Node.state_targets if s is not None)


class NodeDaemonStateReconcileTestCase(base.ShakenFistTestCase):
    def _set_daemon_state(self, node_state, degraded, daemon_state):
        """Drive set_daemon_state() with the node in node_state.

        Returns the state values written, which is the real _state_update()
        path -- including its transition validation -- with only the database
        reads and writes mocked. A refused transition therefore raises here
        exactly as it did on sf-1.
        """
        n = _make_node()
        with mock.patch('shakenfist.mariadb.set_node_daemon_state'), \
                mock.patch('shakenfist.mariadb.set_state',
                           return_value=True) as mock_write, \
                mock.patch.object(
                    Node, '_state_read',
                    return_value=State(value=node_state, update_time=1)), \
                mock.patch.object(
                    Node, 'get_degraded_daemons', return_value=degraded):
            n.set_daemon_state('queues', daemon_state)
        return [c.args[2].value for c in mock_write.call_args_list]

    def test_a_down_daemon_never_raises_and_only_degrades_in_service_nodes(self):
        for node_state in _node_states():
            for daemon_state in (Node.DAEMON_STATE_RUNNING,
                                 Node.DAEMON_STATE_STOPPED):
                written = self._set_daemon_state(
                    node_state, ['queues'], daemon_state)
                if node_state in Node.RECONCILE_FROM_STATES:
                    self.assertEqual(
                        [Node.STATE_DEGRADED], written,
                        'node in %s with a down daemon' % node_state)
                else:
                    self.assertEqual(
                        [], written,
                        'node in %s must be left alone, not moved to %s'
                        % (node_state, written))

    def test_no_down_daemons_only_returns_a_degraded_node(self):
        for node_state in _node_states():
            written = self._set_daemon_state(
                node_state, [], Node.DAEMON_STATE_RUNNING)
            if node_state == Node.STATE_DEGRADED:
                self.assertEqual([Node.STATE_CREATED], written)
            else:
                self.assertEqual([], written, 'node in %s' % node_state)

    def test_every_write_the_reconcile_makes_is_a_declared_transition(self):
        # The assertion the crash loop failed: whatever the reconcile decides,
        # state_targets has to declare it from where the node is.
        for node_state in _node_states():
            for degraded in ([], ['queues']):
                written = self._set_daemon_state(
                    node_state, degraded, Node.DAEMON_STATE_STOPPED)
                for target in written:
                    self.assertTrue(
                        Node.transition_permitted(node_state, target),
                        '%s -> %s is not declared' % (node_state, target))

    def test_a_deleted_node_is_left_deleted(self):
        # The issue as reported: sf-1 was deleted so its instances would be
        # marked gone, its disk was replaced, and then every daemon on it
        # crash looped on this one write.
        self.assertEqual(
            [], self._set_daemon_state(
                Node.STATE_DELETED, ['queues'], Node.DAEMON_STATE_RUNNING))
        self.assertNotIn(Node.STATE_DELETED, Node.RECONCILE_FROM_STATES)

    def test_the_allowlist_only_names_states_which_can_degrade(self):
        # Extending RECONCILE_FROM_STATES to a state with no degraded target
        # would reintroduce the crash loop, so the allowlist is checked
        # against the transition table rather than trusted.
        for node_state in Node.RECONCILE_FROM_STATES:
            self.assertTrue(
                Node.transition_permitted(node_state, Node.STATE_DEGRADED),
                '%s is in the allowlist but cannot degrade' % node_state)

    def test_the_operator_return_states_are_not_reconciled(self):
        # Both are schedulable-adjacent hazards rather than mere transition
        # errors: degraded is an ACTIVE_STATE, so reconciling either would
        # hand a failed or decommissioned node back to the scheduler.
        for node_state in Node.OPERATOR_RETURN_STATES:
            self.assertNotIn(node_state, Node.RECONCILE_FROM_STATES)


class NodeLifecycleStateTestCase(base.ShakenFistTestCase):
    def _set_lifecycle_state(self, node_state, target):
        n = _make_node()
        with mock.patch('shakenfist.mariadb.set_state',
                        return_value=True) as mock_write, \
                mock.patch.object(
                    Node, '_state_read',
                    return_value=State(value=node_state, update_time=1)):
            result = n.set_lifecycle_state(target)
        return result, [c.args[2].value for c in mock_write.call_args_list]

    def test_no_sentinel_handshake_raises_from_any_node_state(self):
        # sf-ctl stop is every unit's ExecStop and the sentinels run in the
        # start path, so a refused write here fails a systemd unit rather
        # than returning an error to anyone who can act on it.
        for node_state in _node_states():
            for target in SENTINEL_TARGETS:
                result, written = self._set_lifecycle_state(
                    node_state, target)
                if node_state == target:
                    self.assertEqual((True, []), (result, written))
                elif (node_state in Node.OPERATOR_RETURN_STATES or
                        not Node.transition_permitted(node_state, target)):
                    self.assertEqual(
                        (False, []), (result, written),
                        '%s -> %s' % (node_state, target))
                else:
                    self.assertEqual(
                        (True, [target]), (result, written),
                        '%s -> %s' % (node_state, target))

    def test_a_deleted_node_is_not_returned_to_service_by_a_restart(self):
        # deleted -> created *is* a declared transition, because an operator
        # returns a node that way. sentinel-last must not make that call on
        # the first start after the delete: the node's instances have just
        # been marked gone and its blob locations dropped.
        self.assertEqual(
            (False, []),
            self._set_lifecycle_state(Node.STATE_DELETED, Node.STATE_CREATED))

    def test_an_errored_node_is_not_returned_to_service_by_a_restart(self):
        self.assertEqual(
            (False, []),
            self._set_lifecycle_state(Node.STATE_ERROR, Node.STATE_DEGRADED))

    def test_a_node_already_in_the_target_state_succeeds(self):
        # A state is never declared as a target of itself, so the eligibility
        # test must not read "already there" as a refusal -- sentinel-last
        # sets created on every start.
        result, written = self._set_lifecycle_state(
            Node.STATE_CREATED, Node.STATE_CREATED)
        self.assertTrue(result)
        self.assertEqual([], written)
