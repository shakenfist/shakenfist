# Copyright 2026 Michael Still
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may
# not use this file except in compliance with the License. You may obtain
# a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
# WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
# License for the specific language governing permissions and limitations
# under the License.

"""What a node out of service may and may not have written about it.

Error, deleted and missing are each reached deliberately -- by a health
probe, by an operator, or by the cluster daemon -- and none of them clear
on their own. The tests here are about the two ways that was got wrong:

* A daemon recording its own state moved the node to `degraded`, which is
  schedulable, from any state a hand-maintained denylist failed to name.
  From `deleted` that transition is refused, so the exception escaped the
  daemon's record_start() and systemd restarted it forever -- 461 restarts
  on one daemon before an operator looked (issue 5302). From `stopping` it
  was permitted, and the `stopped` that followed was not (issue 4507).
* Nothing implemented the return from `deleted`, although the state table
  documents it as the reason a node is deleted at all, so a repaired node
  could only be recovered with a hand-written database write.

The enumerations over state_targets are the point of the file: a node
state added to the table later is covered on the day it is added, rather
than the day it reaches a cluster.
"""

from unittest import mock

from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.node import Node
from shakenfist.schema.object_state import State
from shakenfist.tests import base


TEST_UUID = 'd9ac0a9f-1a6c-4e7a-b7cf-0d7e1f3f2b11'
TEST_FQDN = 'test-node.example.com'
TEST_IP = '192.168.1.100'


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


class NodeDegradedReconcileTestCase(base.ShakenFistTestCase):
    """set_daemon_state()'s reconcile acts only from RECONCILE_DEGRADED_FROM."""

    @mock.patch('shakenfist.baseobject.mariadb.set_state', return_value=True)
    @mock.patch('shakenfist.mariadb.set_node_daemon_state')
    def test_reconcile_dropped_when_state_changes_underneath(
            self, mock_set_daemon_state, mock_set_node_state):
        n = _make_node()
        n._log_attribute_mutation = mock.MagicMock()
        reads = [State(value=dbo.STATE_CREATED, update_time=1.0),
                 State(value=dbo.STATE_DELETED, update_time=2.0)]
        with mock.patch.object(Node, '_state_read', side_effect=reads), \
                mock.patch.object(
                    Node, 'get_degraded_daemons', return_value=['queues']):
            n.set_daemon_state('queues', Node.DAEMON_STATE_STOPPED)

        mock_set_node_state.assert_not_called()
        events = [c.args[1] for c in n.add_event.call_args_list]
        self.assertTrue(
            any('the reconcile was dropped' in e for e in events), events)

    @mock.patch('shakenfist.baseobject.mariadb.set_state', return_value=True)
    @mock.patch('shakenfist.mariadb.set_node_daemon_state')
    def test_no_node_state_crashes_a_daemon_recording_itself(
            self, mock_set_daemon_state, mock_set_node_state):
        """Recording a daemon's own state must not raise, from any node state.

        A daemon calls set_daemon_state() from record_start() and again from
        record_exit(), so an InvalidStateException raised by the degraded
        reconcile escapes into the daemon's exit code and systemd restarts it
        forever. `stopping` did this on every rolling restart (issue 4507) and
        `deleted` did it for two and a half days on a node whose blob store
        disk had just been replaced (issue 5302), because the reconcile ran
        from every state a hand-maintained denylist failed to name.

        The real transition validation runs here -- only the database writes
        are mocked -- so this fails if RECONCILE_DEGRADED_FROM ever names a
        state state_targets will not accept `degraded` from. Enumerating
        state_targets means a node state added later is covered the day it is
        added, which is the point.
        """
        states = [s for s in Node.state_targets if s is not None]
        # Not in state_targets, which is itself suspect (sf-cluster tests for
        # it), so it is exactly the kind of state this must survive.
        states.append(dbo.STATE_CREATING)

        # [] exercises the un-degrade arm (degraded -> created), ['queues'] the
        # degrade arm.
        for degraded in (['queues'], []):
            for state in states:
                n = _make_node()
                n._log_attribute_mutation = mock.MagicMock()
                with mock.patch.object(
                        Node, '_state_read',
                        return_value=State(
                            value=state, update_time=1234567890.0)), \
                        mock.patch.object(
                            Node, 'get_degraded_daemons',
                            return_value=degraded):
                    # Raises if the reconcile attempts a transition the
                    # node state machine refuses.
                    n.set_daemon_state('queues', Node.DAEMON_STATE_RUNNING)
                mock_set_daemon_state.assert_called()

    @mock.patch('shakenfist.baseobject.mariadb.set_state', return_value=True)
    @mock.patch('shakenfist.mariadb.set_node_daemon_state')
    def test_deleted_node_is_not_reconciled_to_degraded(
            self, mock_set_daemon_state, mock_set_node_state):
        """A deleted node must not become schedulable again on a daemon start.

        `degraded` is in NODE_ACTIVE_STATES and the scheduler places on active
        nodes, so reconciling a deleted node into it would hand a
        decommissioned node -- one whose instances have just been marked gone
        and whose blob locations have just been dropped -- back to the
        scheduler. It returns only through return_to_service().
        """
        n = _make_node()
        with mock.patch.object(
                Node, '_state_read',
                return_value=State(
                    value=Node.STATE_DELETED, update_time=1234567890.0)), \
                mock.patch.object(
                    Node, 'get_degraded_daemons', return_value=['queues']):
            n.set_daemon_state('queues', Node.DAEMON_STATE_RUNNING)

        mock_set_node_state.assert_not_called()
        self.assertIn(
            Node.STATE_DEGRADED, Node.ACTIVE_STATES,
            'this test is only meaningful while degraded is schedulable')


class NodeStopHandshakeTestCase(base.ShakenFistTestCase):
    """set_lifecycle_state() declines rather than raising into a unit's stop."""

    def _set_lifecycle_state(self, state, target):
        """Run set_lifecycle_state() with real transition validation.

        Only the reads and database writes are mocked, so a write the state
        table refuses raises InvalidStateException out of _state_update().
        Returns (result, mock_set_node_state).
        """
        n = _make_node()
        with mock.patch('shakenfist.baseobject.mariadb.set_state',
                        return_value=True) as mock_set_node_state, \
                mock.patch.object(
                    Node, '_state_read',
                    return_value=State(
                        value=state, update_time=1234567890.0)):
            result = n.set_lifecycle_state(target)
        return n, result, mock_set_node_state

    def test_deleted_node_declines_the_stop_handshake(self):
        """A deleted node cannot reach stopping or stopped.

        Every SF unit's ExecStop is `sf-ctl stop <daemon>`, and sf-ctl catches
        only DatabaseUnavailable, so an InvalidStateException raised here fails
        the unit's stop. On sf-1 that left sf-nodelock, sf-privexec and
        sf-sentinel-last in systemd's failed state while the node was deleted
        (issue 5302) -- the stop path's half of the same bug.
        """
        for target in [Node.STATE_STOPPING, Node.STATE_STOPPED]:
            n, result, mock_set_node_state = self._set_lifecycle_state(
                Node.STATE_DELETED, target)

            self.assertFalse(result, target)
            mock_set_node_state.assert_not_called()
            n.add_event.assert_called_once()

    def test_target_already_held_is_a_no_op_that_succeeds(self):
        """sentinel-first sets degraded straight after a reconcile did.

        _state_update() returns early for a state already held, so declining
        it would report failure and write a false audit event on the normal
        start path.
        """
        for state in [Node.STATE_CREATED, Node.STATE_DEGRADED]:
            n, result, mock_set_node_state = self._set_lifecycle_state(
                state, state)

            self.assertTrue(result, state)
            n.add_event.assert_not_called()

    def test_transition_allowed_without_a_state_table(self):
        """A type with no state_targets answers False rather than raising."""
        with mock.patch.object(Node, 'state_targets', None):
            self.assertFalse(Node.transition_allowed('created', 'degraded'))

    def test_sticky_states_decline_every_lifecycle_target(self):
        """sentinel-last must not return an error or deleted node to created.

        state_targets permits error->created and deleted->created, and
        sentinel-last asks for created on every start, so only the policy
        guard stands between a restart and a node an operator took out of
        service becoming schedulable again.
        """
        for state in [Node.STATE_ERROR, Node.STATE_DELETED]:
            for target in [Node.STATE_CREATED, Node.STATE_DEGRADED,
                           Node.STATE_STOPPING, Node.STATE_STOPPED]:
                n, result, mock_set_node_state = self._set_lifecycle_state(
                    state, target)

                self.assertFalse(result, f'{state} -> {target}')
                mock_set_node_state.assert_not_called()
                n.add_event.assert_called_once()

    def test_missing_node_is_recovered_by_the_start_handshake(self):
        """missing -> created from sentinel-last is how a returning node heals."""
        self.assertNotIn(Node.STATE_MISSING, Node.LIFECYCLE_STICKY_STATES)
        n, result, mock_set_node_state = self._set_lifecycle_state(
            Node.STATE_MISSING, Node.STATE_CREATED)

        self.assertTrue(result)
        mock_set_node_state.assert_called_once()

    def test_every_state_and_target_pair_is_safe(self):
        """set_lifecycle_state() declines rather than raising, always.

        The sentinels call this on start and on stop, so a pair it cannot
        satisfy must come back False rather than out of main(). The real
        transition validation runs, so a divergence between
        transition_allowed() and _state_update() raises here. Enumerating
        the table covers a node state added later on the day it is added.
        """
        targets = [
            Node.STATE_CREATED, Node.STATE_DEGRADED, Node.STATE_STOPPING,
            Node.STATE_STOPPED]
        for state in [s for s in Node.state_targets if s is not None]:
            for target in targets:
                _, result, mock_set_node_state = self._set_lifecycle_state(
                    state, target)

                if result and state != target:
                    mock_set_node_state.assert_called_once()
                elif not result:
                    mock_set_node_state.assert_not_called()


class NodeStateTableTestCase(base.ShakenFistTestCase):
    """state_targets and the two allowlists read from it must agree."""

    def test_every_state_targets_entry_is_a_collection(self):
        """A bare string makes `in` a substring test, not a membership test.

        `(dbo.STATE_CREATED)` is a string; a one-element tuple needs the
        trailing comma. `'created' in 'created'` is true, so the intended
        transition still works and nothing looks wrong -- which is why
        Node.state_targets[deleted] carried one until issue 5302 made
        set_lifecycle_state() read the table and this test was written.
        Issue 3804 was the same mistake in Instance.state_targets, closed
        without a guard; issue 5303 covers the entries still carrying it in
        the other classes.
        """
        for state, targets in Node.state_targets.items():
            self.assertNotIsInstance(
                targets, str,
                f'state_targets[{state!r}] is a bare string, so transition '
                'validation for it is a substring test; it needs a trailing '
                'comma')
            for target in targets:
                self.assertIn(
                    target, [s for s in Node.state_targets if s is not None],
                    f'state_targets[{state!r}] names {target!r}, which is '
                    'not a node state')

    def test_reconcile_allowlist_is_a_subset_of_the_state_machine(self):
        """Every state the reconcile acts from must allow `degraded`.

        The allowlist and state_targets are two statements about the same
        thing; if they disagree the reconcile raises rather than reconciles.
        """
        for state in Node.RECONCILE_DEGRADED_FROM:
            self.assertIn(
                state, Node.state_targets,
                f'{state} is not a node state')
            self.assertTrue(
                Node.transition_allowed(state, Node.STATE_DEGRADED),
                f'{state} -> degraded is not an allowed transition')

    def test_return_to_service_states_are_not_schedulable(self):
        """A state an operator returns from is one the node was taken out in.

        If one of these were schedulable there would be nothing to return the
        node from.
        """
        for state in Node.RETURN_TO_SERVICE_FROM:
            self.assertNotIn(state, Node.ACTIVE_STATES, state)
            self.assertTrue(
                Node.transition_allowed(state, Node.STATE_CREATED),
                f'{state} -> created is not an allowed transition')


class NodeReturnToServiceTestCase(base.ShakenFistTestCase):
    """return_to_service() is the only way out of error and deleted.

    Before issue 5302 there was no way out of `deleted` at all: the state
    machine documented the transition and nothing implemented it, so a
    repaired node could only be recovered by a hand-written database write.
    """

    def test_returns_from_each_out_of_service_state(self):
        for state in sorted(Node.RETURN_TO_SERVICE_FROM):
            n = _make_node()
            with mock.patch.object(
                    Node, 'state',
                    new_callable=mock.PropertyMock) as mock_state:
                mock_state.return_value = mock.Mock(value=state)
                result = n.return_to_service()

            self.assertEqual(state, result)
            self.assertIn(
                mock.call(Node.STATE_CREATED), mock_state.mock_calls, state)
            n.add_event.assert_called_once()

    def test_refuses_every_other_state(self):
        others = [s for s in Node.state_targets
                  if s is not None and s not in Node.RETURN_TO_SERVICE_FROM]
        self.assertNotEqual([], others)

        for state in others:
            n = _make_node()
            with mock.patch.object(
                    Node, 'state',
                    new_callable=mock.PropertyMock) as mock_state:
                mock_state.return_value = mock.Mock(value=state)
                result = n.return_to_service()

            self.assertIsNone(result, state)
            self.assertNotIn(
                mock.call(Node.STATE_CREATED), mock_state.mock_calls, state)
            # Refused, but still recorded: an operator asking to return a node
            # to service is worth a durable record on the node either way.
            n.add_event.assert_called_once()
