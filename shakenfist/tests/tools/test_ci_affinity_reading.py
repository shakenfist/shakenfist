# Copyright 2026 Michael Still and contributors
"""Whether an affinity run can be asserted on, decided here.

``cluster_ci_tests/test_scheduler.py``'s ``_assert_affinity_tier()``
cannot assert on every run: a scorer handed one candidate has nothing to
say, and a pass there would be a false green. Until issue 5110 both of
those degeneracies skipped unconditionally, so a regression which
collapsed the candidate set, or which stopped publishing
``affinity_detail`` at all, arrived as a green merge run -- and because a
skip is green, nothing anywhere counted how often it happened.

The verdict now separates the two by *attribution*: a candidate a
resource filter took away is scarcity and skips, a candidate which went
away with no filter stage owning the drop is the scheduler misbehaving
and fails. That decision is a pure function of two payloads the
scheduler already publishes, so it lives in ``shakenfist_ci/sizing.py``
and is exercised here -- in ``pre-commit`` rather than in a merge-queue
cluster job, which is the only place the cluster suite itself runs.

The step *before* that verdict is here for the same reason:
``unforced_affinity_event()`` picks which of an instance's events it is
reached from, and gets it wrong in two directions which are both
expensive. A forced pass skips every affinity run in the suite forever,
and the instance's half of a split decision fails every one as a
scheduler regression -- and each is only observable in the merge queue.

The payload shapes below are taken from ``shakenfist/scheduler.py``:
``affinity_detail`` from the ``schedule have highest affinity`` event
and ``dropped`` from the per-stage events
``_log_and_raise_on_error()`` publishes. Both now ride the half
``_publish_decision()`` addresses to the node the decision was made on
rather than the half addressed to the instance (issue 5128), so the
fixtures carrying them are that node's shape, and
``test_both_halves_of_one_stage_read_as_one_drop`` is what pins the
reading over the pair ``_scheduler_events()`` actually hands it.

The stage names and the two event messages are duplicated here rather
than imported, deliberately: a stage or a message renamed in the
scheduler without this file noticing is exactly the drift that should
fail, and the two tests in ``StageVocabularyTestCase`` are what fail on
it.
"""

import importlib.util
import os
import re

from shakenfist.tests import base


SIZING_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    'deploy', 'shakenfist_ci', 'sizing.py')
SCHEDULER_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    'scheduler.py')


def _load_sizing():
    spec = importlib.util.spec_from_file_location(
        'shakenfist_ci_sizing_affinity_under_test', SIZING_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sizing = _load_sizing()


def _detail(*nodes):
    """An ``affinity_detail`` payload with one entry per node named."""
    return {
        node: {'score': 0, 'instance_count': 0, 'considered': []}
        for node in nodes}


def _stage_event(stage, candidates, dropped=None, request_id='rq1',
                 aborted=False):
    """One per-stage audit event, in either of its two spellings."""
    extra = {'candidates': candidates}
    if dropped:
        extra['dropped'] = dropped
    message = ('schedule has no candidates at stage %s, aborting' % stage
               if aborted else 'schedule at stage %s' % stage)
    return {'message': message, 'request_id': request_id, 'extra': extra}


class StageDropsTestCase(base.ShakenFistTestCase):
    def test_both_event_spellings_are_read(self):
        drops = sizing.stage_drops([
            _stage_event('sufficient_idle_cpu', ['hv1'],
                         dropped={'hv2': 'would exceed hard max CPUs'}),
            _stage_event('sufficient_idle_memory', [],
                         dropped={'hv1': 'insufficient memory'},
                         aborted=True),
        ])
        self.assertEqual(
            {'hv1': ('sufficient_idle_memory', 'insufficient memory'),
             'hv2': ('sufficient_idle_cpu', 'would exceed hard max CPUs')},
            drops)

    def test_events_which_are_not_stages_are_ignored(self):
        # 'schedule initial candidates' and the affinity event itself
        # both carry a candidate list and no stage, and neither is a
        # drop. A reading which folded them in would attribute an
        # absence to a stage that never ran.
        self.assertEqual({}, sizing.stage_drops([
            {'message': 'schedule initial candidates',
             'request_id': 'rq1',
             'extra': {'candidates': ['hv1', 'hv2']}},
            {'message': 'schedule have highest affinity',
             'request_id': 'rq1',
             'extra': {'candidates': ['hv1'],
                       'affinity_detail': _detail('hv1', 'hv2')}},
        ]))

    def test_another_passs_drops_are_excluded_by_request_id(self):
        # The preflight pass runs in the queue daemon with no flask
        # request and so no request id, and it forces a single
        # candidate. Folding its drops in would excuse the create
        # pass's missing candidates with a filter which never saw them.
        events = [
            _stage_event('is_hypervisor', ['hv1'],
                         dropped={'hv2': 'not a hypervisor'},
                         request_id=None),
            _stage_event('sufficient_idle_cpu', ['hv1', 'hv3'],
                         dropped={'hv4': 'would exceed hard max CPUs'}),
        ]
        self.assertEqual(
            {'hv4': ('sufficient_idle_cpu', 'would exceed hard max CPUs')},
            sizing.stage_drops(events, request_id='rq1'))

        # With no id to confine the reading to, every pass is read. That
        # is the honest answer rather than a safe one, and saying so is
        # why the fallback is tested.
        self.assertEqual(
            {'hv2': ('is_hypervisor', 'not a hypervisor'),
             'hv4': ('sufficient_idle_cpu', 'would exceed hard max CPUs')},
            sizing.stage_drops(events))

    def test_both_halves_of_one_stage_read_as_one_drop(self):
        # Since issue 5128 each stage publishes twice: the candidates
        # which survived to the instance, and the same message with the
        # ``dropped`` map to the node the decision was made on.
        # ``_scheduler_events()`` hands this function both, so the
        # reading has to be a merge rather than a first match -- a
        # reader which took the first event with the message would take
        # the instance's half, whose absent ``dropped`` is
        # indistinguishable from a stage which excluded nothing.
        tenant = _stage_event('sufficient_idle_cpu', ['hv1'])
        admin = _stage_event('sufficient_idle_cpu', ['hv1'],
                             dropped={'hv2': 'would exceed hard max CPUs'})
        admin['extra']['instance'] = 'bd3b5d53-0000-4000-8000-000000000001'

        expected = {
            'hv2': ('sufficient_idle_cpu', 'would exceed hard max CPUs')}
        # In either order the API happens to return them in.
        self.assertEqual(expected, sizing.stage_drops([tenant, admin]))
        self.assertEqual(expected, sizing.stage_drops([admin, tenant]))

    def test_no_events_is_no_drops(self):
        self.assertEqual({}, sizing.stage_drops(None))
        self.assertEqual({}, sizing.stage_drops([]))


class AffinityReadingTestCase(base.ShakenFistTestCase):
    def test_a_scored_run_is_asserted_on(self):
        status, because = sizing.affinity_reading(
            _detail('hv1', 'hv2', 'hv3'), 'hv1', {})
        self.assertEqual(sizing.AFFINITY_SCORED, status)
        self.assertIn('hv1', because)

    def test_a_missing_payload_fails_rather_than_skipping(self):
        # The regression the old count guard swallowed: the scheduler
        # stops publishing affinity_detail and every affinity test in
        # the suite goes green.
        for detail in (None, {}):
            status, because = sizing.affinity_reading(detail, 'hv1', {
                'hv2': ('sufficient_idle_cpu', 'would exceed hard max CPUs')})
            self.assertEqual(sizing.AFFINITY_UNEXPLAINED, status)
            self.assertIn('no affinity_detail', because)

    def test_one_candidate_through_scarcity_skips(self):
        status, because = sizing.affinity_reading(_detail('hv1'), 'hv1', {
            'hv2': ('sufficient_idle_cpu', 'would exceed hard max CPUs'),
            'hv3': ('sufficient_free_disk', 'insufficient disk')})
        self.assertEqual(sizing.AFFINITY_SCARCE, status)
        # The skip names every drop which took a choice away, which is
        # the whole of what the old message did not say.
        self.assertIn('hv2 was dropped at stage sufficient_idle_cpu', because)
        self.assertIn('hv3 was dropped at stage sufficient_free_disk', because)

    def test_one_candidate_with_no_resource_drop_fails(self):
        # A collapsed candidate set no resource filter accounts for.
        # slim-primary drops its primary at is_hypervisor on every run,
        # so a non-scarcity drop is not itself the signal -- the absence
        # of any scarcity drop is.
        status, because = sizing.affinity_reading(_detail('hv1'), 'hv1', {
            'hv2': ('is_hypervisor', 'not a hypervisor')})
        self.assertEqual(sizing.AFFINITY_UNEXPLAINED, status)
        self.assertIn('did not collapse through scarcity', because)

    def test_one_candidate_with_no_drops_at_all_fails(self):
        status, _ = sizing.affinity_reading(_detail('hv1'), 'hv1', {})
        self.assertEqual(sizing.AFFINITY_UNEXPLAINED, status)

    def test_the_affine_node_dropped_for_resources_skips(self):
        # Issue 3565's documented mechanism, which is not an affinity
        # defect: the target was ejected before scoring ran, and two
        # other candidates remained so no count guard sees it.
        status, because = sizing.affinity_reading(
            _detail('hv2', 'hv3'), 'hv1',
            {'hv1': ('sufficient_idle_cpu', 'would exceed hard max CPUs')})
        self.assertEqual(sizing.AFFINITY_SCARCE, status)
        self.assertIn('affine node hv1 was dropped at stage '
                      'sufficient_idle_cpu', because)

    def test_the_affine_node_dropped_elsewhere_fails(self):
        # The affine node hosts the instance the scored one is affine
        # to, so it is a hypervisor by construction and these tests set
        # no hard affinity constraint. A drop at either stage is the
        # scheduler refusing a node it should not have.
        for stage in ('is_hypervisor', 'affinity_constraints'):
            status, because = sizing.affinity_reading(
                _detail('hv2', 'hv3'), 'hv1', {'hv1': (stage, 'because')})
            self.assertEqual(sizing.AFFINITY_UNEXPLAINED, status)
            self.assertIn('not a resource shortage', because)
            self.assertIn(stage, because)

    def test_the_affine_node_vanishing_unattributed_fails(self):
        status, because = sizing.affinity_reading(
            _detail('hv2', 'hv3'), 'hv1',
            {'hv4': ('sufficient_idle_cpu', 'would exceed hard max CPUs')})
        self.assertEqual(sizing.AFFINITY_UNEXPLAINED, status)
        self.assertIn('no filter stage recorded dropping it', because)

    def test_the_affine_node_is_decided_before_the_count(self):
        # One candidate, and it is not the affine node. Both
        # degeneracies hold at once; the affine node's absence is the
        # more specific reading and is the one reported.
        status, because = sizing.affinity_reading(
            _detail('hv2'), 'hv1',
            {'hv1': ('sufficient_idle_cpu', 'would exceed hard max CPUs')})
        self.assertEqual(sizing.AFFINITY_SCARCE, status)
        self.assertIn('affine node hv1', because)

    def test_every_verdict_explains_itself(self):
        # The reason is quoted verbatim into a skip or a failure, so an
        # empty one would leave a job's output saying nothing at all.
        readings = (
            ({}, 'hv1', {}),
            (_detail('hv1'), 'hv1', {}),
            (_detail('hv1'), 'hv1',
             {'hv2': ('sufficient_idle_cpu', 'full')}),
            (_detail('hv1', 'hv2'), 'hv3', {}),
            (_detail('hv1', 'hv2'), 'hv3',
             {'hv3': ('sufficient_idle_cpu', 'full')}),
            (_detail('hv1', 'hv2'), 'hv1', {}),
        )
        for detail, affine_node, drops in readings:
            status, because = sizing.affinity_reading(
                detail, affine_node, drops)
            self.assertIn(status, (sizing.AFFINITY_SCORED,
                                   sizing.AFFINITY_SCARCE,
                                   sizing.AFFINITY_UNEXPLAINED))
            self.assertTrue(because.strip())


def _inputs_event(forced=False, request_id='rq1', timestamp=1.0):
    """A ``schedule inputs`` event, as one pass of the pipeline emits it."""
    return {'message': sizing.SCHEDULE_INPUTS_EVENT,
            'request_id': request_id, 'timestamp': timestamp,
            'extra': {'forced_candidates': forced}}


def _affinity_halves(nodes, request_id='rq1', timestamp=2.0,
                     instance='bd3b5d53-0000-4000-8000-000000000001'):
    """Both copies of one ``schedule have highest affinity`` event.

    The tenant's half carries the winning score and tier; the deciding
    node's carries the per-candidate breakdown and names the instance it
    is about, because the object it is addressed to is a node.
    """
    tenant = {'message': sizing.AFFINITY_EVENT, 'request_id': request_id,
              'timestamp': timestamp,
              'extra': {'candidates': list(nodes)[:1],
                        'highest_affinity': 0}}
    admin = {'message': sizing.AFFINITY_EVENT, 'request_id': request_id,
             'timestamp': timestamp,
             'extra': {'candidates': list(nodes)[:1],
                       'highest_affinity': 0,
                       'instance': instance,
                       'affinity_detail': _detail(*nodes)}}
    return tenant, admin


class UnforcedAffinityEventTestCase(base.ShakenFistTestCase):
    def test_the_deciding_nodes_half_is_the_one_returned(self):
        tenant, admin = _affinity_halves(['hv1', 'hv2'])
        event, problem = sizing.unforced_affinity_event(
            [tenant, _inputs_event(), admin])
        self.assertEqual('', problem)
        self.assertIs(admin, event)

    def test_a_pass_with_no_request_id_still_takes_the_admin_half(self):
        # The preflight passes run in the queue daemon with no flask
        # request, so they carry no request id and this branch is the
        # one which reads them. Before issue 5128 every copy of the
        # message had the breakdown on it and adjacency over the whole
        # stream was safe; now the tenant's half is in that stream too,
        # and returning it makes affinity_reading() read the absent
        # affinity_detail as a scheduler which stopped publishing and
        # fail the run.
        tenant, admin = _affinity_halves(
            ['hv1', 'hv2'], request_id=None)
        events = [tenant, admin, _inputs_event(request_id=None)]
        event, problem = sizing.unforced_affinity_event(events)
        self.assertEqual('', problem)
        self.assertIs(admin, event)
        self.assertIn('affinity_detail', event['extra'])

    def test_a_forced_pass_is_not_mistaken_for_the_create_path(self):
        # A forced pass publishes an affinity event with one candidate,
        # which looks like a scorer that ignored the request and is
        # really one that was given no choice -- so an assertion read
        # from it skips forever rather than ever failing.
        #
        # The forced pass here is the *older* of the two, which is what
        # makes forced_candidates a discriminator rather than
        # decoration. These events are an instance's whole audit trail,
        # not one create's, and an unforced pass can follow a forced
        # one: find_candidates() is called forced when the instance is
        # already placed, and the preflight redirect publishes a fresh
        # unforced event whenever excluding the current node empties its
        # candidate list. Taking the oldest inputs event regardless of
        # the flag would then pair against the forced pass.
        _, forced = _affinity_halves(['hv1'], request_id='rq-forced',
                                     timestamp=2.0)
        _, create = _affinity_halves(['hv1', 'hv2'], request_id='rq1',
                                     timestamp=9.0)
        event, problem = sizing.unforced_affinity_event([
            _inputs_event(forced=True, request_id='rq-forced',
                          timestamp=1.0),
            forced,
            _inputs_event(request_id='rq1', timestamp=8.0),
            create,
        ])
        self.assertEqual('', problem)
        self.assertIs(create, event)
        # Not merely "an event": the one with a choice in it.
        self.assertEqual(2, len(event['extra']['affinity_detail']))

    def test_the_oldest_unforced_pass_is_the_create_path(self):
        # forced_candidates is bool(candidates) rather than "an argument
        # was supplied", so the preflight redirect publishes a second
        # unforced event whenever excluding the current node empties its
        # list -- as it does on a single node cluster.
        _, create = _affinity_halves(['hv1', 'hv2'], request_id='rq1',
                                     timestamp=2.0)
        _, later = _affinity_halves(['hv1'], request_id='rq2',
                                    timestamp=9.0)
        event, problem = sizing.unforced_affinity_event([
            _inputs_event(request_id='rq2', timestamp=8.0),
            later,
            _inputs_event(request_id='rq1', timestamp=1.0),
            create,
        ])
        self.assertEqual('', problem)
        self.assertIs(create, event)

    def test_only_the_tenants_half_reads_as_a_wrong_read(self):
        # A deciding node whose events this caller could not reach looks
        # exactly like a scheduler which published nothing, and the
        # message has to say which it believes.
        tenant, _ = _affinity_halves(['hv1', 'hv2'])
        event, problem = sizing.unforced_affinity_event(
            [_inputs_event(), tenant])
        self.assertIsNone(event)
        self.assertIn('0 affinity', problem)
        self.assertIn('the read is wrong', problem)

    def test_no_events_at_all_is_a_wrong_read_too(self):
        for events in (None, []):
            event, problem = sizing.unforced_affinity_event(events)
            self.assertIsNone(event)
            self.assertIn('0 inputs', problem)

    def test_an_unpairable_request_id_says_so(self):
        _, admin = _affinity_halves(['hv1', 'hv2'], request_id='rq-other')
        event, problem = sizing.unforced_affinity_event(
            [_inputs_event(request_id='rq1'), admin])
        self.assertIsNone(event)
        self.assertIn('rq1', problem)

    def test_an_admin_half_before_the_inputs_event_is_not_adjacent(self):
        # Adjacency is still adjacency: an event from an earlier pass is
        # not this pass's, and reporting the problem beats returning it.
        _, admin = _affinity_halves(['hv1', 'hv2'], request_id=None,
                                    timestamp=1.0)
        event, problem = sizing.unforced_affinity_event(
            [admin, _inputs_event(request_id=None, timestamp=2.0)])
        self.assertIsNone(event)
        self.assertIn('no deciding-node affinity event follows it', problem)


class TruncationNoteTestCase(base.ShakenFistTestCase):
    def test_a_complete_read_says_nothing(self):
        for truncated in (None, [], ()):
            self.assertEqual('', sizing.truncation_note(truncated))

    def test_a_truncated_read_is_named_and_distinguished(self):
        note = sizing.truncation_note(['node sf-1', 'node sf-2'])
        self.assertIn('node sf-1, node sf-2', note)
        # The whole point: it must not read as a missing event.
        self.assertIn('rather than a missing event', note)

    def test_a_failed_read_reads_the_same_way_as_a_capped_one(self):
        # _scheduler_events() contains a read which raised rather than
        # propagating it, and reports it here, so the note has to say
        # "not a missing event" for a 404 or a client signature change
        # as well as for a read which came back at the API's cap --
        # those are the shapes a cluster being torn down under the
        # suite produces, and the whole reason the read is contained.
        note = sizing.truncation_note(
            ['node sf-2 unreadable (APIException: 404)'])
        self.assertIn('node sf-2 unreadable (APIException: 404)', note)
        self.assertIn('rather than a missing event', note)

    def test_the_note_composes_onto_a_problem_sentence(self):
        # The caller writes '%s: %s.%s' % (name, problem, note), so the
        # note has to begin with its own separator and end its sentence.
        tenant, _ = _affinity_halves(['hv1', 'hv2'])
        _, problem = sizing.unforced_affinity_event(
            [_inputs_event(), tenant])
        message = 'inst2: %s.%s' % (
            problem, sizing.truncation_note(['instance abc']))
        self.assertNotIn('..', message)
        self.assertNotIn('  ', message)
        self.assertTrue(message.endswith('event.'))


class _FakeClient:
    """The three reads sizing.scheduler_events() makes, scripted.

    A value raises when it is an exception instance, which is how the
    failure shapes a cluster being torn down under the suite produces --
    a 404 for a node which has just gone away, a TypeError from a client
    whose signature moved -- are expressed.
    """

    def __init__(self, instance_events=None, nodes=None, node_events=None):
        self.instance_events = instance_events or []
        self.nodes = nodes or []
        self.node_events = node_events or {}
        self.limits = []

    def _answer(self, value):
        if isinstance(value, BaseException):
            raise value
        return value

    def get_instance_events(self, uuid, event_type=None, limit=None):
        self.limits.append(('instance', event_type, limit))
        return self._answer(self.instance_events)

    def get_nodes(self):
        return self._answer(self.nodes)

    def get_node_events(self, name, event_type=None, limit=None):
        self.limits.append((name, event_type, limit))
        return self._answer(self.node_events.get(name, []))


def _row(message, instance=None):
    extra = {} if instance is None else {'instance': instance}
    return {'message': message, 'extra': extra}


class SchedulerEventsTestCase(base.ShakenFistTestCase):
    """The read which feeds every affinity assertion.

    Its two wrong answers are the ones the whole reading path is written
    around: returning nothing while saying nothing about why, which
    reads as a scheduler that stopped publishing, and raising, which
    fails the test as a scheduler regression. Both are only reachable
    from a cluster job, which is why the read is in sizing.py.
    """

    def test_both_halves_are_read_and_the_rest_left_out(self):
        client = _FakeClient(
            instance_events=[_row('schedule inputs'),
                             _row('instance created')],
            nodes=[{'name': 'sf-1'}, {'name': 'sf-2'}],
            node_events={
                'sf-1': [_row('schedule at stage queue_state', 'i1'),
                         # Another instance's decision on the same node.
                         _row('schedule at stage queue_state', 'i2'),
                         # And a node row which is not a decision at all.
                         _row('resources updated', 'i1')],
                'sf-2': [_row('schedule final candidates', 'i1')]})

        events, incomplete = sizing.scheduler_events(client, 'i1')

        self.assertEqual([], incomplete)
        self.assertEqual(
            ['schedule inputs', 'schedule at stage queue_state',
             'schedule final candidates'],
            [e['message'] for e in events])
        # Audit-filtered and at the cap, on every read: the rows come
        # back newest first and a decision's events are an instance's
        # oldest, so a default read of 100 returns exactly the wrong
        # hundred.
        self.assertEqual(
            [('instance', 'audit', 1000), ('sf-1', 'audit', 1000),
             ('sf-2', 'audit', 1000)], client.limits)

    def test_a_read_at_the_cap_is_reported_rather_than_trusted(self):
        client = _FakeClient(
            instance_events=[_row('schedule inputs')] * 4,
            nodes=[{'name': 'sf-1'}],
            node_events={'sf-1': [_row('schedule inputs', 'i1')] * 4})

        events, incomplete = sizing.scheduler_events(client, 'i1', limit=4)

        self.assertEqual(8, len(events))
        self.assertEqual(['instance i1', 'node sf-1'], incomplete)
        self.assertIn('rather than a missing event',
                      sizing.truncation_note(incomplete))

    def test_one_unreadable_node_does_not_lose_the_others(self):
        # The shape this containment exists for: a node which went away
        # between the node list and its own read. The decision may well
        # have been made on another node, so the read must carry on --
        # and must say that it did not see everything.
        client = _FakeClient(
            instance_events=[_row('schedule inputs')],
            nodes=[{'name': 'sf-1'}, {'name': 'sf-2'}],
            node_events={'sf-1': ValueError('404 not found'),
                         'sf-2': [_row('schedule final candidates', 'i1')]})

        events, incomplete = sizing.scheduler_events(client, 'i1')

        self.assertEqual(['schedule inputs', 'schedule final candidates'],
                         [e['message'] for e in events])
        self.assertEqual(1, len(incomplete))
        self.assertIn('node sf-1 unreadable (ValueError: 404 not found)',
                      incomplete[0])

    def test_an_unreadable_instance_still_reads_the_deciding_node(self):
        client = _FakeClient(
            instance_events=TypeError('unexpected keyword event_type'),
            nodes=[{'name': 'sf-1'}],
            node_events={'sf-1': [_row('schedule final candidates', 'i1')]})

        events, incomplete = sizing.scheduler_events(client, 'i1')

        self.assertEqual(['schedule final candidates'],
                         [e['message'] for e in events])
        self.assertIn('instance i1 unreadable (TypeError:', incomplete[0])

    def test_an_unreadable_node_list_says_so_rather_than_reading_none(self):
        # Without the node list there is no deciding node to read, so
        # every admin half is missing -- which is indistinguishable from
        # a scheduler which stopped publishing them unless the read says
        # which of the two happened.
        client = _FakeClient(
            instance_events=[_row('schedule inputs')],
            nodes=ValueError('503 service unavailable'))

        events, incomplete = sizing.scheduler_events(client, 'i1')

        self.assertEqual(['schedule inputs'],
                         [e['message'] for e in events])
        self.assertEqual(1, len(incomplete))
        self.assertIn('the node list is unreadable', incomplete[0])
        self.assertIn('no deciding node was read at all', incomplete[0])

    def test_a_read_which_fails_everywhere_still_returns(self):
        # The worst case has to be a verdict of "the read did not
        # complete" and not a traceback out of the harness.
        client = _FakeClient(
            instance_events=ValueError('boom'), nodes=ValueError('boom'))

        events, incomplete = sizing.scheduler_events(client, 'i1')

        self.assertEqual([], events)
        self.assertEqual(2, len(incomplete))
        self.assertNotEqual('', sizing.truncation_note(incomplete))


class StageVocabularyTestCase(base.ShakenFistTestCase):
    def test_the_event_messages_exist_in_the_scheduler(self):
        """Both message literals are messages the scheduler publishes.

        Same drift as the stage names below, with a worse failure: a
        renamed message makes every affinity run report "the read is
        wrong" and fails the whole lane, so it is pinned against
        scheduler.py's own literals rather than trusted.
        """
        with open(SCHEDULER_PATH) as f:
            scheduler_source = f.read()
        for message in (sizing.AFFINITY_EVENT, sizing.SCHEDULE_INPUTS_EVENT):
            self.assertIn(
                "'%s'" % message, scheduler_source,
                '%r is not a message scheduler.py publishes' % message)

    def test_affinity_stage_names_exist_in_the_scheduler(self):
        """Every scarcity stage is a stage the scheduler really publishes.

        The tuple is prose in a test-support module, and a stage renamed
        in ``find_candidates()`` would silently stop matching: every
        drop at the renamed stage would then read as "not a resource
        shortage" and fail every affinity run on a merely busy cluster.
        That is the failure direction which costs a merge queue, so it
        is pinned against the scheduler's own literals.
        """
        with open(SCHEDULER_PATH) as f:
            scheduler_source = f.read()
        published = set(re.findall(
            r"_log_and_raise_on_error\(\s*\n?\s*[a-z_]+,\s*'([a-z_]+)'",
            scheduler_source))
        self.assertTrue(
            published,
            'no stage literals were found in scheduler.py, so this test '
            'is not reading what it believes it is')
        for stage in sizing.AFFINITY_SCARCITY_STAGES:
            self.assertIn(stage, published)
