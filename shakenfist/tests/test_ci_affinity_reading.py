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

The payload shapes below are taken from ``shakenfist/scheduler.py``:
``affinity_detail`` from the ``schedule have highest affinity`` event
(``:1842``) and ``dropped`` from the per-stage events
``_log_and_raise_on_error()`` publishes (``:1322``). The stage names are
duplicated here rather than imported, deliberately: a stage renamed in
the scheduler without this file noticing is exactly the drift that
should fail, and ``test_affinity_stage_names_exist_in_the_scheduler``
below is what fails on it.
"""

import importlib.util
import os
import re

from shakenfist.tests import base


SIZING_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'deploy', 'shakenfist_ci', 'sizing.py')
SCHEDULER_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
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


class StageVocabularyTestCase(base.ShakenFistTestCase):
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
