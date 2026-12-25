# Copyright 2019 Michael Still and contributors
"""Regression tests for ``NodeInstNetdescOp`` preflight redirects.

The reschedule branch of ``_instance_preflight`` used to call
``NodeInstNetdescOp.new()``, which does not exist -- cluster operations
are created in database transactions and only the schema-layer
``create_and_enqueue`` helper can mint one. The resulting
AttributeError was swallowed by ``dispatch_task``'s generic exception
handler, which then blindly assigned ``STATE_ERROR`` to an operation
already in ``abort`` and raised InvalidStateException out of the
handler, killing the queue worker thread (observed during the first
in-flight sfcbr upgrade on 2026-07-12). These tests pin both fixes:
the redirect must go via ``schema.create_and_enqueue``, and the error
handler must tolerate operations already in a terminal state.
"""

import json
from unittest import mock
from uuid import uuid4

from shakenfist import constants
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist import scheduler
from shakenfist.instance import Instance
from shakenfist.operations.node_inst_netdesc_op import AbortInstanceStart
from shakenfist.operations.node_inst_netdesc_op import NodeInstNetdescOp
from shakenfist.schema.object_state import State
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.operations.node_inst_netdesc_op import create_and_enqueue
from shakenfist.schema.operations.node_inst_netdesc_op import model_tasks
from shakenfist.schema.operations.baseclusteroperation import dependency
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class FakeInstance:
    """An instance double with a state machine we control."""

    def __init__(self, state_value, reject=(), deny=(), deny_demand=(),
                 fetch_dependencies=None, namespace='system',
                 capacity_claim=(1, 1024, 8)):
        self._state_value = state_value
        self._reject = reject
        # Nodes whose capacity guard refuses this instance, as the
        # admission RPC would. ``deny`` refuses on a real
        # dimension in every mode; ``deny_demand`` refuses on the D13
        # demand term alone, so it admits when the walker's second pass
        # waives that clause.
        self._deny = set(deny)
        self._deny_demand = set(deny_demand)
        # place_on_candidates() names the instance in the refusal event
        # it addresses to the refusing node, so the double needs one.
        self.uuid = str(uuid4())
        # The two facts the candidate walk is handed rather than reading
        # off this double: whose shape bookings to resolve, and the
        # triple the admission would charge. They are arguments to
        # place_on_candidates() so that the walk still reads nothing but
        # place_instance() from the object it is walking for -- but the
        # *preflight* reads them from the instance it is redirecting, so
        # the double carries them.
        self.namespace = namespace
        self._capacity_claim = capacity_claim
        self.state_sets = []
        self.delete_errors = []
        self.delete_error_stages = []
        self.placement = {'placement_attempts': 0}
        self.requested_placement = None
        self.placed_on = []
        self.fetch_dependencies = fetch_dependencies or []
        self.disk_fetch_calls = []
        self.placement_attempts = []
        # The booking each attempt was asked to consume, parallel to
        # placement_attempts, so a test can assert that the walk tried
        # the node a hold sits on *with* that hold.
        self.hold_attempts = []

    @property
    def state(self):
        return State(value=self._state_value, update_time=1.0)

    @state.setter
    def state(self, new_value):
        if new_value in self._reject:
            raise exceptions.InvalidStateException(
                'Invalid state change from %s to %s'
                % (self._state_value, new_value))
        self.state_sets.append(new_value)
        self._state_value = new_value

    def add_event(self, *args, **kwargs):
        pass

    def enqueue_delete_due_error(self, message, stage=None):
        self.delete_errors.append(message)
        self.delete_error_stages.append(stage)

    def place_instance(self, node, enforce_demand=True, hold_uuid=''):
        self.placement_attempts.append(node)
        self.hold_attempts.append(hold_uuid)
        if node in self._deny:
            raise exceptions.CapacityAdmissionDenied(
                'node', [{'dimension': 'cpus', 'limit': 16.0, 'used': 16.0,
                          'requested': 1.0, 'exceeded': True}])
        if enforce_demand and node in self._deny_demand:
            raise exceptions.CapacityAdmissionDenied(
                'node', [{'dimension': 'cpus', 'limit': 16.0, 'used': 0.0,
                          'requested': 1.0, 'exceeded': False},
                         {'dimension': 'demand', 'limit': 6.0, 'used': 9.2,
                          'requested': 2.5, 'exceeded': True}])
        self.placed_on.append(node)

    def place_on_candidates(self, candidates, refusal_message, *,
                            namespace, shape, log_targets=None):
        # The candidate walk itself lives on the real Instance; run it
        # against this double's controllable place_instance so the
        # redirect behaviour this suite pins exercises the shared helper.
        return Instance.place_on_candidates(
            self, candidates, refusal_message, namespace=namespace,
            shape=shape, log_targets=log_targets)

    def enqueue_disk_fetches(self, target_node, priority, request_id=None,
                             artifact_event=None):
        self.disk_fetch_calls.append(
            (target_node, priority, request_id, artifact_event))
        return self.fetch_dependencies


class PreflightRedirectTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

    def _make_op(self):
        _, op_uuid = create_and_enqueue(
            node_uuid=str(uuid4()),
            instance_uuid=str(uuid4()),
            net_desc=[],
            tasks=[model_tasks.instance_preflight,
                   model_tasks.instance_start],
            priority=PRIORITY.user_waiting,
        )
        op = NodeInstNetdescOp.from_db(op_uuid)
        self.assertIsNotNone(op)
        op.state = NodeInstNetdescOp.STATE_EXECUTING
        return op

    def _redirect(self, inst, candidates):
        """Run a preflight whose local placement fails, over `candidates`."""
        op = self._make_op()
        fake_scheduler = mock.MagicMock()
        fake_scheduler.find_candidates.side_effect = [
            exceptions.LowResourceException('full here'),
            scheduler.PlacementCandidates(
                candidates=list(candidates), dropped_at={}),
        ]
        fake_scheduler.metrics = {c: {} for c in candidates}
        self.last_scheduler = fake_scheduler

        with mock.patch(
                'shakenfist.operations.node_inst_netdesc_op.scheduler.'
                'Scheduler', return_value=fake_scheduler):
            with mock.patch(
                    'shakenfist.operations.node_inst_netdesc_op.schema.'
                    'create_and_enqueue') as mock_enqueue:
                with mock.patch(
                        'shakenfist.operations.node_inst_netdesc_op.'
                        'add_event_multi') as op_events:
                    # The candidate-walk events now come from the shared
                    # Instance helper, so silence them at their new home
                    # too (the FakeInstance is not a real evented object).
                    # Captured so a test can assert the refusal event's
                    # targets without the double raising on a real write.
                    with mock.patch(
                            'shakenfist.instance.add_event_multi') as events:
                        try:
                            op._instance_preflight(inst)
                            raised = None
                        except AbortInstanceStart as e:
                            raised = e
        self.last_instance_events = events
        self.last_op_events = op_events
        return op, mock_enqueue, raised

    def test_only_the_redirect_consumes_holds(self):
        # The start self-check consumes nothing, so it must not be
        # exempted from the room it never takes; the redirect does.
        inst = FakeInstance('created')
        self._redirect(inst, [str(uuid4())])

        calls = self.last_scheduler.find_candidates.call_args_list
        self.assertEqual(2, len(calls))
        self.assertNotIn('consuming_holds', calls[0].kwargs)
        self.assertIs(True, calls[1].kwargs.get('consuming_holds'))

    def test_redirect_uses_schema_create_and_enqueue(self):
        inst = FakeInstance('created')
        target_node = str(uuid4())

        op, mock_enqueue, raised = self._redirect(inst, [target_node])

        self.assertIsNone(raised)
        mock_enqueue.assert_called_once_with(
            target_node, op.instance_uuid, op.net_desc, op.tasks,
            op.priority, op.request_id, depends_on=None)
        self.assertEqual([target_node], inst.placed_on)
        self.assertEqual(NodeInstNetdescOp.STATE_ABORT, op.state.value)

    def test_redirect_enqueues_fetches_for_new_node(self):
        # The artifact fetches minted at create time targeted the original
        # placement, so a redirect must mint fresh fetches against the new
        # node and gate the redirected start on them -- otherwise the new
        # node's image cache is never populated and instance create raises
        # ImageMissingFromCache (issue 3720). Since the pick-then-claim
        # walk, the fetches must target the node the capacity guard
        # actually admitted, not merely the scheduler's first preference.
        fetch_deps = [dependency(op_type=ObjectType.ARTIFACT_FETCH_OP,
                                 op_uuid=str(uuid4()))]
        denied = str(uuid4())
        admitted = str(uuid4())
        inst = FakeInstance('created', deny=[denied],
                            fetch_dependencies=fetch_deps)

        op, mock_enqueue, raised = self._redirect(inst, [denied, admitted])

        self.assertIsNone(raised)
        self.assertEqual(
            [(admitted, op.priority, op.request_id,
              'fetch requested by instance start redirect')],
            inst.disk_fetch_calls)
        mock_enqueue.assert_called_once_with(
            admitted, op.instance_uuid, op.net_desc, op.tasks,
            op.priority, op.request_id, depends_on=fetch_deps)

    def test_redirect_honours_a_shape_hold(self):
        # The redirect walk is Instance.place_on_candidates(), so the
        # booking resolution and the reorder are not a second
        # implementation here. What this pins is that the redirect hands
        # that walk the namespace and the size of the request, which is
        # all it needs to find a booking: without them the walk would
        # silently place this instance as an unheld create on whichever
        # candidate the ranker preferred.
        candidates = [str(uuid4()) for _ in range(3)]
        claim = self.mock_mariadb.set_namespace_claim(
            'system', limit_cpus=16, limit_memory_mb=65536,
            limit_disk_gb=500)
        self.mock_mariadb.set_node_capacity(
            candidates[2], limit_cpus=16, limit_memory_mb=65536,
            limit_disk_gb=500)
        booked = mariadb.book_claim_holds(
            claim['uuid'], [{'node_uuid': candidates[2], 'cpus': 1,
                             'memory_mb': 1024, 'disk_gb': 8}])
        self.assertTrue(booked['booked'], booked)
        hold = booked['holds'][0]['uuid']

        inst = FakeInstance('created')

        op, mock_enqueue, raised = self._redirect(inst, candidates)

        self.assertIsNone(raised)
        # The third-ranked candidate was tried first, carrying its
        # booking, and nothing else was tried.
        self.assertEqual([candidates[2]], inst.placement_attempts)
        self.assertEqual([hold], inst.hold_attempts)
        mock_enqueue.assert_called_once_with(
            candidates[2], op.instance_uuid, op.net_desc, op.tasks,
            op.priority, op.request_id, depends_on=None)

    def test_redirect_walks_past_a_denied_candidate(self):
        # The scheduler's candidate list is ordered by preference, but
        # the capacity guard is what admits: a refusal from the head of
        # the list is a genuine reschedule onto the next candidate, not
        # a failure (D7).
        first = str(uuid4())
        second = str(uuid4())
        inst = FakeInstance('created', deny=[first])

        op, mock_enqueue, raised = self._redirect(inst, [first, second])

        self.assertIsNone(raised)
        self.assertEqual([first, second], inst.placement_attempts)
        self.assertEqual([second], inst.placed_on)
        mock_enqueue.assert_called_once_with(
            second, op.instance_uuid, op.net_desc, op.tasks,
            op.priority, op.request_id, depends_on=None)
        self.assertEqual(NodeInstNetdescOp.STATE_ABORT, op.state.value)

    def test_redirect_events_refusal_against_operation_and_instance(self):
        # The shared walk must event each refused candidate against both
        # the operation and the instance ([op, inst]) for the redirect
        # caller -- the one behaviour log_targets exists to preserve for
        # this call site. Deny the first candidate so a refusal event is
        # emitted, then admit the second so the preflight completes.
        first = str(uuid4())
        second = str(uuid4())
        inst = FakeInstance('created', deny=[first])

        op, _, raised = self._redirect(inst, [first, second])

        self.assertIsNone(raised)
        refusals = [
            c for c in self.last_instance_events.call_args_list
            if c.args[2] == 'reschedule candidate refused by capacity guard']
        # Two events for the one refusal: the tenant-facing one against
        # [operation, instance], and the detailed one against the node.
        self.assertEqual(2, len(refusals))
        # args: (event_type, log_targets, message, ...); log_targets is
        # the ordered [operation, instance] list.
        self.assertEqual([op, inst], refusals[0].args[1])
        self.assertEqual(
            [(ObjectType.NODE, first)], refusals[1].args[1])
        # And the guard's working goes only to the node (issue 5111).
        # The tenant's copy carries claim_dimensions, which is empty
        # here because a node refused: only a claim denial's figures
        # are the namespace's own data (tenant_claim_dimensions()).
        self.assertNotIn('dimensions', refusals[0].kwargs['extra'])
        self.assertEqual([], refusals[0].kwargs['extra']['claim_dimensions'])
        self.assertIn('dimensions', refusals[1].kwargs['extra'])

    def test_redirect_exhaustion_events_the_summary_not_the_walk(self):
        # The set level event this call site writes when every
        # candidate refused. It reaches the instance, whose event log
        # its namespace reads, so it publishes tenant_denial_extra()'s
        # verdict rather than the denials dict -- which holds each
        # candidate's own capacity figures -- or the candidate list,
        # which is which nodes exist (issue 5111). The helper is tested
        # directly in test_instance.py; this pins the call site, which
        # is the half that regressed.
        first = str(uuid4())
        second = str(uuid4())
        inst = FakeInstance('created', deny=[first, second])

        op, _, raised = self._redirect(inst, [first, second])

        self.assertIsInstance(raised, AbortInstanceStart)

        exhausted = [
            c for c in self.last_op_events.call_args_list
            if c.args[2] == ('reschedule failed, every candidate refused '
                             'by capacity guard')]
        self.assertEqual(1, len(exhausted))
        self.assertEqual([op, inst], exhausted[0].args[1])
        extra = exhausted[0].kwargs['extra']
        self.assertEqual(
            {'candidates_refused': 2, 'failing_stages': ['node'],
             'claims': [], 'claim_dimensions': []},
            extra)
        self.assertNotIn('denials', extra)
        self.assertNotIn('candidates', extra)
        self.assertNotIn(first, json.dumps(extra))
        self.assertNotIn(second, json.dumps(extra))

    def test_demand_only_refusals_are_waived_on_a_second_pass(self):
        # The D13 demand feedforward spreads bursts across nodes; when
        # the redirect walk admits nowhere and the refusals were on
        # demand alone, it re-walks with the clause waived rather than
        # aborting a start the cluster has real capacity for.
        target = str(uuid4())
        inst = FakeInstance('created', deny_demand=[target])

        op, mock_enqueue, raised = self._redirect(inst, [target])

        self.assertIsNone(raised)
        # Two attempts: the enforced walk, then the waived one.
        self.assertEqual([target, target], inst.placement_attempts)
        self.assertEqual([target], inst.placed_on)
        mock_enqueue.assert_called_once_with(
            target, op.instance_uuid, op.net_desc, op.tasks,
            op.priority, op.request_id, depends_on=None)
        self.assertEqual(NodeInstNetdescOp.STATE_ABORT, op.state.value)

    def test_the_waiver_reaches_past_a_genuinely_full_node(self):
        # Mixed exhaustion: one node full on real capacity, another
        # refused on demand alone. The second pass must run, and only
        # the demand refusal is waivable.
        full = str(uuid4())
        demand_hot = str(uuid4())
        inst = FakeInstance('created', deny=[full],
                            deny_demand=[demand_hot])

        op, mock_enqueue, raised = self._redirect(inst, [full, demand_hot])

        self.assertIsNone(raised)
        self.assertEqual(
            [full, demand_hot, full, demand_hot],
            inst.placement_attempts)
        self.assertEqual([demand_hot], inst.placed_on)
        mock_enqueue.assert_called_once_with(
            demand_hot, op.instance_uuid, op.net_desc, op.tasks,
            op.priority, op.request_id, depends_on=None)

    def test_requested_placement_aborts_rather_than_redirects(self):
        # A targeted create is honoured-or-error: when the requested
        # node cannot take the instance at preflight, the create must
        # abort rather than fall through to open scheduling on another
        # node (issue 3496). The production guard reads the node uuid
        # string _db_create stored; it fires on any truthy value.
        inst = FakeInstance('created')
        inst.requested_placement = str(uuid4())
        other_node = str(uuid4())

        _, mock_enqueue, raised = self._redirect(inst, [other_node])

        self.assertIsNotNone(raised)
        self.assertIn('Requested node lacks resources', str(raised))
        self.assertEqual([], inst.placement_attempts)
        self.assertEqual([], inst.placed_on)
        mock_enqueue.assert_not_called()

    def test_every_candidate_denied_aborts_the_start(self):
        # An exhausted candidate list means the cluster really is full,
        # which is the same outcome as the scheduler finding no
        # candidates at all -- and it must not enqueue work anywhere.
        first = str(uuid4())
        second = str(uuid4())
        inst = FakeInstance('created', deny=[first, second])

        _, mock_enqueue, raised = self._redirect(inst, [first, second])

        self.assertIsNotNone(raised)
        self.assertIn('Unable to find suitable node', str(raised))
        self.assertEqual([first, second], inst.placement_attempts)
        self.assertEqual([], inst.placed_on)
        mock_enqueue.assert_not_called()
        self.assertEqual([], inst.disk_fetch_calls)

    def test_every_candidate_denied_carries_the_capacity_guard_stage(self):
        # The preflight redirect's own exhaustion raise is the same fact
        # the create path publishes as the capacity_guard stage, so it
        # carries the stage too and no handler has to parse the message.
        # The abort is
        # raised from inside the ``except LowResourceException`` suite,
        # so the refusal is reachable as the abort's implicit context.
        first = str(uuid4())
        second = str(uuid4())
        inst = FakeInstance('created', deny=[first, second])

        _, _, raised = self._redirect(inst, [first, second])

        self.assertIsNotNone(raised)
        refusal = raised.__context__
        self.assertIsInstance(refusal, exceptions.LowResourceException)
        self.assertEqual('capacity_guard', refusal.stage)
        self.assertEqual(
            'No node had capacity for this instance, 2 candidates refused it',
            str(refusal))

    def _redirect_raising(self, inst, exc, candidates=(), second=None):
        """As _redirect(), but choosing what the local placement raised.

        The three aborts below are reached after the ``except
        LowResourceException as e:`` suite has exited, so they cannot
        read ``e`` -- Python deletes the ``as`` target when the suite
        ends (PEP 3110), and reading it there is a NameError. They test
        an ``affinity_failure`` flag captured inside the suite instead.
        That flag is only exercised in the queue daemon, which runs
        under cluster CI and not on a pull request, so these tests are
        the only thing between a mistake in it and the merge queue.
        """
        op = self._make_op()
        fake_scheduler = mock.MagicMock()
        fake_scheduler.find_candidates.side_effect = [
            exc,
            second if second is not None else scheduler.PlacementCandidates(
                candidates=list(candidates), dropped_at={})]
        fake_scheduler.metrics = {c: {} for c in candidates}

        with mock.patch(
                'shakenfist.operations.node_inst_netdesc_op.scheduler.'
                'Scheduler', return_value=fake_scheduler):
            with mock.patch(
                    'shakenfist.operations.node_inst_netdesc_op.schema.'
                    'create_and_enqueue'):
                with mock.patch(
                        'shakenfist.operations.node_inst_netdesc_op.'
                        'add_event_multi'):
                    try:
                        op._instance_preflight(inst)
                        return None
                    except AbortInstanceStart as e:
                        return e

    def test_attempt_limit_abort_names_affinity(self):
        # The ":166" guard. Without the flag this abort says "Too many
        # start attempts", which reads as a busy cluster to an operator
        # whose constraint simply cannot be met anywhere.
        inst = FakeInstance('created')
        inst.placement = {'placement_attempts': 4}

        raised = self._redirect_raising(
            inst,
            exceptions.AffinityConstraintUnsatisfiable(
                'no node carries require_with_tag=[\'database\']'))

        self.assertIsNotNone(raised)
        self.assertIn('affinity constraints', str(raised))
        self.assertIn('require_with_tag', str(raised))

    def test_attempt_limit_abort_still_says_attempts_for_capacity(self):
        inst = FakeInstance('created')
        inst.placement = {'placement_attempts': 4}

        raised = self._redirect_raising(
            inst, exceptions.LowResourceException('full here'))

        self.assertIsNotNone(raised)
        self.assertIn('Too many start attempts', str(raised))
        self.assertNotIn('affinity', str(raised))

    def test_requested_placement_abort_names_affinity(self):
        # The ":170" guard. An operator who pinned a node is otherwise
        # told it lacks resources when what it lacks is a matching tag.
        inst = FakeInstance('created')
        inst.requested_placement = str(uuid4())

        raised = self._redirect_raising(
            inst,
            exceptions.AffinityConstraintUnsatisfiable(
                'node carries require_without_tag=[\'batch\']'))

        self.assertIsNotNone(raised)
        self.assertIn('affinity constraints', str(raised))
        self.assertNotIn('lacks resources', str(raised))

    def test_requested_placement_abort_still_says_resources_for_capacity(self):
        inst = FakeInstance('created')
        inst.requested_placement = str(uuid4())

        raised = self._redirect_raising(
            inst, exceptions.LowResourceException('full here'))

        self.assertIsNotNone(raised)
        self.assertIn('Requested node lacks resources', str(raised))

    def test_exhausted_redirect_abort_names_affinity(self):
        # The third abort site, and the only one of the three inside an
        # except suite -- so it tests the exception directly rather than
        # a carried flag. It is reached when the redirect walks every
        # other node and the last find_candidates() refuses them all,
        # which for a require_with_tag naming a tag nothing in the
        # namespace carries is every node, always.
        inst = FakeInstance('created')

        raised = self._redirect_raising(
            inst,
            exceptions.AffinityConstraintUnsatisfiable('first'),
            second=exceptions.AffinityConstraintUnsatisfiable(
                'no node carries require_with_tag=[\'database\']'))

        self.assertIsNotNone(raised)
        self.assertIn('affinity constraints', str(raised))
        self.assertNotIn('Unable to find suitable node', str(raised))

    def test_exhausted_redirect_still_says_suitable_node_for_capacity(self):
        inst = FakeInstance('created')

        raised = self._redirect_raising(
            inst, exceptions.LowResourceException('full here'),
            second=exceptions.LowResourceException('all full'))

        self.assertIsNotNone(raised)
        self.assertIn('Unable to find suitable node', str(raised))
        self.assertNotIn('affinity', str(raised))

    def test_inactive_self_redirects_rather_than_deletes(self):
        # A restarting node is invisible to the active-node prefilter
        # until sentinel-last returns it to an active state, so its own
        # preflight raises CandidateNodeNotFoundException -- while its
        # queue daemon is already dequeuing placement work. That used to
        # escape into dispatch_task's catch-all and delete the instance
        # the cluster had just placed; it must redirect to another node
        # instead (issue 4113).
        inst = FakeInstance('created')
        target_node = str(uuid4())

        raised = self._redirect_raising(
            inst,
            exceptions.CandidateNodeNotFoundException(
                'candidate node barry is not in the active node list, or '
                'its metrics were unreadable'),
            candidates=[target_node])

        self.assertIsNone(raised)
        self.assertEqual([target_node], inst.placed_on)
        self.assertEqual([], inst.delete_errors)

    def test_requested_placement_abort_names_unavailable_node(self):
        # An operator who pinned a node that is mid-restart is otherwise
        # told it lacks resources when what it lacks is an active
        # lifecycle state.
        inst = FakeInstance('created')
        inst.requested_placement = str(uuid4())

        raised = self._redirect_raising(
            inst,
            exceptions.CandidateNodeNotFoundException(
                'candidate node barry is not in the active node list, or '
                'its metrics were unreadable'))

        self.assertIsNotNone(raised)
        self.assertIn('not currently an active node', str(raised))
        self.assertNotIn('lacks resources', str(raised))

    def test_attempt_limit_abort_for_unavailable_node(self):
        # The attempt-limit guard runs before the redirect, so it must
        # tolerate the carried node_unavailable flag too.
        inst = FakeInstance('created')
        inst.placement = {'placement_attempts': 4}

        raised = self._redirect_raising(
            inst,
            exceptions.CandidateNodeNotFoundException(
                'candidate node barry is not in the active node list, or '
                'its metrics were unreadable'))

        self.assertIsNotNone(raised)
        self.assertIn('Too many start attempts', str(raised))

    def test_the_redirect_itself_is_unchanged_by_the_subclass(self):
        # AffinityConstraintUnsatisfiable subclasses
        # LowResourceException precisely so this keeps working: another
        # node may satisfy a constraint this one does not, so preflight
        # must still redirect rather than escaping as a traceback.
        inst = FakeInstance('created')
        target_node = str(uuid4())

        raised = self._redirect_raising(
            inst, exceptions.AffinityConstraintUnsatisfiable('not here'),
            candidates=[target_node])

        self.assertIsNone(raised)
        self.assertEqual([target_node], inst.placed_on)

    def test_exhausted_redirect_abort_carries_the_stage(self):
        # Issue 4568: the abort used to publish nothing but the message,
        # so a client had to match 'Unable to find suitable node' to
        # recognise a capacity refusal. The stage now rides on the
        # exception, which is what reaches the instance.
        inst = FakeInstance('created')

        raised = self._redirect_raising(
            inst, exceptions.LowResourceException('full here'),
            second=exceptions.LowResourceException(
                'all full', stage='sufficient_idle_cpu'))

        self.assertIsNotNone(raised)
        self.assertEqual('sufficient_idle_cpu', raised.stage)

    def test_every_candidate_denied_abort_carries_the_guard_stage(self):
        # The guard exhaustion path raises its own LowResourceException
        # and then aborts on it, so the stage has to survive two hops.
        first = str(uuid4())
        second = str(uuid4())
        inst = FakeInstance('created', deny=[first, second])

        _, _, raised = self._redirect(inst, [first, second])

        self.assertIsNotNone(raised)
        self.assertEqual('capacity_guard', raised.stage)

    def test_attempt_limit_abort_carries_the_stage(self):
        # The ":166" guard is outside the except suite, so the stage is
        # carried in a local the same way affinity_failure is. Getting
        # that wrong is a NameError which only the merge queue would see.
        inst = FakeInstance('created')
        inst.placement = {'placement_attempts': 4}

        raised = self._redirect_raising(
            inst, exceptions.LowResourceException(
                'full here', stage='sufficient_idle_memory'))

        self.assertIsNotNone(raised)
        self.assertIn('Too many start attempts', str(raised))
        self.assertEqual('sufficient_idle_memory', raised.stage)

    def test_requested_placement_abort_carries_the_stage(self):
        inst = FakeInstance('created')
        inst.requested_placement = str(uuid4())

        raised = self._redirect_raising(
            inst, exceptions.LowResourceException(
                'full here', stage='sufficient_free_disk'))

        self.assertIsNotNone(raised)
        self.assertIn('Requested node lacks resources', str(raised))
        self.assertEqual('sufficient_free_disk', raised.stage)

    def test_unavailable_node_abort_carries_no_stage(self):
        # A node missing from the scheduler's metrics is not a placement
        # refusal, so it publishes no stage and so reads as not worth
        # waiting out rather than as a capacity shortage.
        inst = FakeInstance('created')
        inst.requested_placement = str(uuid4())

        raised = self._redirect_raising(
            inst, exceptions.CandidateNodeNotFoundException('restarting'))

        self.assertIsNotNone(raised)
        self.assertIn('not currently an active node', str(raised))
        self.assertEqual('', raised.stage)

    def test_affinity_abort_carries_the_affinity_stage(self):
        # An affinity refusal is a real stage, and one in neither
        # classification set, so the instance publishes it as a stage
        # which is not worth waiting out.
        inst = FakeInstance('created')

        raised = self._redirect_raising(
            inst,
            exceptions.AffinityConstraintUnsatisfiable('first'),
            second=exceptions.AffinityConstraintUnsatisfiable(
                'no node carries require_with_tag', stage='affinity_constraints'))

        self.assertIsNotNone(raised)
        self.assertEqual('affinity_constraints', raised.stage)
        self.assertFalse(
            constants.capacity_refusal_is_transient(raised.stage))

    def _dispatch_failing_preflight(self, op):
        inst = FakeInstance('created')
        with mock.patch(
                'shakenfist.operations.node_inst_netdesc_op.util_exceptions.'
                'ignore_exception'):
            with mock.patch(
                    'shakenfist.operations.node_inst_netdesc_op.Instance.'
                    'from_db', return_value=inst):
                with mock.patch(
                        'shakenfist.operations.node_inst_netdesc_op.'
                        'NodeInstNetdescOp._instance_preflight',
                        side_effect=RuntimeError('boom')):
                    op.dispatch_task(model_tasks.instance_preflight)
        return inst

    def test_failed_task_sets_operation_error(self):
        op = self._make_op()
        inst = self._dispatch_failing_preflight(op)

        self.assertEqual(NodeInstNetdescOp.STATE_ERROR, op.state.value)
        self.assertEqual(['Unhandled error: boom'], inst.delete_errors)

    def test_failed_task_tolerates_aborted_operation(self):
        # An operation already in abort (for example from a previous
        # execution of the same work item) cannot legally transition to
        # error. The handler must not raise out of the worker thread.
        op = self._make_op()
        op.state = NodeInstNetdescOp.STATE_ABORT

        inst = self._dispatch_failing_preflight(op)

        self.assertEqual(NodeInstNetdescOp.STATE_ABORT, op.state.value)
        self.assertEqual(['Unhandled error: boom'], inst.delete_errors)

    def test_dispatch_hands_the_abort_stage_to_the_instance(self):
        # The one hop issue 4568 was actually about: dispatch_task used
        # to pass e.message alone, so everything above was discarded
        # before it reached the instance.
        op = self._make_op()
        inst = FakeInstance('created')
        with mock.patch(
                'shakenfist.operations.node_inst_netdesc_op.Instance.'
                'from_db', return_value=inst):
            with mock.patch(
                    'shakenfist.operations.node_inst_netdesc_op.'
                    'NodeInstNetdescOp._instance_preflight',
                    side_effect=AbortInstanceStart(
                        op, 'Unable to find suitable node',
                        stage='sufficient_idle_cpu')):
                op.dispatch_task(model_tasks.instance_preflight)

        self.assertEqual(['Unable to find suitable node'], inst.delete_errors)
        self.assertEqual(['sufficient_idle_cpu'], inst.delete_error_stages)

    def test_dispatch_passes_no_stage_for_a_stageless_abort(self):
        # An abort which is not a placement refusal must clear any stage
        # an earlier refusal left on the instance, rather than leave the
        # new error annotated with the old refusal.
        op = self._make_op()
        inst = FakeInstance('created')
        with mock.patch(
                'shakenfist.operations.node_inst_netdesc_op.Instance.'
                'from_db', return_value=inst):
            with mock.patch(
                    'shakenfist.operations.node_inst_netdesc_op.'
                    'NodeInstNetdescOp._instance_preflight',
                    side_effect=AbortInstanceStart(op, 'Missing network')):
                op.dispatch_task(model_tasks.instance_preflight)

        self.assertEqual([None], inst.delete_error_stages)
