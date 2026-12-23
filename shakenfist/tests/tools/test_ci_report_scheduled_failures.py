# Copyright 2026 Michael Still and contributors

"""Tests for tools/ci_report_scheduled_failures.py.

The weekly lanes block no merge, so this reporter is the only thing which
tells anyone they failed. What it must get right: one issue per failed lane
rather than one per run, a comment rather than a duplicate when that lane's
issue is still open, the last commit the lane passed on, and an issue even
when no lane can be blamed -- a red run must never come back silent.

GitHub is faked: the real thing is gh on a subprocess. The tool is loaded by
path because tools/ is not a package.
"""

import importlib.util
import io
import os
from unittest import mock

from shakenfist.tests import base


TOOL = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    'tools', 'ci_report_scheduled_failures.py')

CALLER = 'Weekly lanes'
UBUNTU = 'Ubuntu 24.04 cluster (collection)'
TIER = 'Debian 13 tier (collection)'
SHA = 'a' * 40
GREEN = 'b' * 40


def _load():
    spec = importlib.util.spec_from_file_location('ci_report_scheduled_failures', TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


report_tool = _load()


def _job(lane, conclusion, steps=None):
    return {'name': '%s / %s / Smoke tests (collection)' % (CALLER, lane),
            'conclusion': conclusion, 'html_url': 'https://example.com/job',
            'steps': steps or []}


class FakeGitHub:
    repo = 'shakenfist/shakenfist'

    def __init__(self, jobs, earlier=None, issues=None, branch='develop'):
        self._branch = branch
        self._jobs = {100: jobs}
        self._earlier = []
        for run_id, sha, run_jobs in earlier or []:
            self._earlier.append({'id': run_id, 'head_sha': sha})
            self._jobs[run_id] = run_jobs
        self._issues = issues or []
        self.comments = []
        self.created = []

    def run(self, run_id):
        return {'id': 100, 'head_sha': SHA, 'head_branch': self._branch,
                'html_url': 'https://example.com/run/100'}

    def default_branch(self):
        return 'develop'

    def jobs(self, run_id, attempt=None):
        return self._jobs[int(run_id)]

    def earlier_runs(self, workflow, branch):
        # Newest first, and including the run being reported, as the API does.
        return [{'id': 100, 'head_sha': SHA}] + self._earlier

    def open_issues(self):
        return self._issues

    def comment(self, number, body):
        self.comments.append((number, body))

    def create(self, title, body):
        self.created.append((title, body))


# The lane which stands an identity provider up, and the two steps it needs,
# exactly as REQUIRED_STEPS names them. The step names below were read off
# runs 46115316781, 46247053568 and 46299313262 rather than invented, which
# is the whole point of the check they exercise: a name which does not match
# the other repository's is the failure mode, so a test which made its own up
# would pass while the tool reported a step missing every week.
PROVIDER_LANE = 'Debian 13 tier (collection)'
JWKS_STEP = 'Trust a throwaway JWKS certificate authority'
PROVIDER_STEP = 'Stand up an identity provider'


def _provider_job(conclusion, jwks, provider, tests=None):
    """The tier lane's job, with the three steps the mechanism reads.

    The three shapes are the three real dispatches: the provider step
    failing (46115316781), both steps skipped because the cluster build
    failed first (46247053568), and both succeeding with the tests failing
    after (46299313262).
    """
    steps = [{'name': 'Build the smoke cluster',
              'conclusion': 'failure' if jwks == 'skipped' else 'success'},
             {'name': JWKS_STEP, 'conclusion': jwks},
             {'name': PROVIDER_STEP, 'conclusion': provider}]
    if tests:
        steps.append({'name': 'Run functional tests', 'conclusion': tests})
    return _job(PROVIDER_LANE, conclusion, steps)


class RequiredStepTestCase(base.ShakenFistTestCase):
    """A lane's result only means something if the steps it needs ran.

    Issue #5145: this lane was dispatched three times, the provider step
    executed on exactly one of them, and what the reporter said was
    indistinguishable across all three.
    """

    def _report(self, github, lanes_result=report_tool.RESULT_FAILURE):
        self.out = io.StringIO()
        return report_tool.report(
            github, 'scheduled-tests.yml', '100', '1', CALLER,
            lanes_result=lanes_result, out=self.out)

    def test_a_lane_which_failed_before_its_steps_says_so(self):
        # Run 46247053568: the cluster build failed, so both steps skipped.
        # The report used to be indistinguishable from a provider which ran
        # and refused a login.
        github = FakeGitHub([_provider_job('failure', 'skipped', 'skipped')])
        self.assertEqual(1, self._report(github))

        [(title, body)] = github.created
        self.assertIn('Scheduled lane failed', title)
        self.assertIn('Steps this lane needs, which did not run:', body)
        self.assertIn('%s (skipped)' % PROVIDER_STEP, body)
        self.assertIn('%s (skipped)' % JWKS_STEP, body)

    def test_a_lane_whose_steps_ran_does_not_say_they_did_not(self):
        # Run 46299313262: both steps succeeded and the tests failed after,
        # which is a failure about the thing the lane is for.
        github = FakeGitHub([
            _provider_job('failure', 'success', 'success', tests='failure')])
        self.assertEqual(1, self._report(github))

        [(_, body)] = github.created
        self.assertNotIn('which did not run', body)
        self.assertIn('Run functional tests', body)

    def test_a_failed_step_is_not_reported_as_one_which_did_not_run(self):
        # Run 46115316781: the provider step itself failed. That is already
        # named by the failed-step list, and calling it "did not run" would
        # be wrong about which of the two happened.
        github = FakeGitHub([_provider_job('failure', 'success', 'failure')])
        self._report(github)

        [(_, body)] = github.created
        self.assertIn('failed at: %s' % PROVIDER_STEP, body)
        self.assertIn('%s (failure)' % PROVIDER_STEP, body)

    def test_a_green_lane_which_skipped_a_step_gets_its_own_issue(self):
        # The case nothing reported at all, and the dangerous one: green
        # reads as "the thing works" where it means "the thing was not
        # tried". Its own issue, so it does not hide behind a failure one.
        github = FakeGitHub([_provider_job('success', 'success', 'skipped')])
        self.assertEqual(1, self._report(
            github, lanes_result=report_tool.RESULT_SUCCESS))

        [(title, body)] = github.created
        self.assertEqual(
            'Scheduled lane did not run a required step: %s' % PROVIDER_LANE,
            title)
        self.assertIn('%s (skipped)' % PROVIDER_STEP, body)
        self.assertIn('did not fail', body)

    def test_a_green_run_with_every_step_run_reports_nothing(self):
        github = FakeGitHub([_provider_job('success', 'success', 'success')])
        self.assertEqual(0, self._report(
            github, lanes_result=report_tool.RESULT_SUCCESS))
        self.assertEqual([], github.created)
        self.assertEqual([], github.comments)

    def test_a_renamed_step_is_reported_as_absent_rather_than_assumed_fine(self):
        # These names are duplicated from a repository this one cannot
        # import, so a rename there can only be caught by noticing the name
        # is gone. Silence would be the wrong answer.
        github = FakeGitHub([_job(PROVIDER_LANE, 'success', [
            {'name': 'Stand up an identity provider, somehow',
             'conclusion': 'success'}])])
        self.assertEqual(1, self._report(
            github, lanes_result=report_tool.RESULT_SUCCESS))

        [(_, body)] = github.created
        self.assertIn('%s (not present in the run)' % PROVIDER_STEP, body)

    def test_a_lane_with_no_required_steps_is_never_incomplete(self):
        github = FakeGitHub([_job(UBUNTU, 'success', [])])
        self.assertEqual(0, self._report(
            github, lanes_result=report_tool.RESULT_SUCCESS))
        self.assertEqual([], github.created)

    def test_the_two_kinds_of_issue_do_not_share_a_dedup_key(self):
        # An open failure issue must not swallow the incomplete report, or
        # the one thing a green run has to say lands as a comment on an
        # issue about something else and closes with it.
        self.assertNotEqual(
            report_tool.dedup_key(PROVIDER_LANE),
            report_tool.dedup_key(PROVIDER_LANE, report_tool.INCOMPLETE))

    def test_an_open_incomplete_issue_gets_a_comment(self):
        github = FakeGitHub(
            [_provider_job('success', 'success', 'skipped')],
            issues=[{'number': 77, 'body': report_tool.dedup_key(
                PROVIDER_LANE, report_tool.INCOMPLETE)}])
        self._report(github, lanes_result=report_tool.RESULT_SUCCESS)

        self.assertEqual([], github.created)
        [(number, _)] = github.comments
        self.assertEqual(77, number)

    def test_a_cancelled_run_which_skipped_everything_stays_quiet(self):
        # A cancellation lost nothing, so every step after the cancel shows
        # as skipped and none of it is worth an issue.
        github = FakeGitHub([_provider_job('cancelled', 'skipped', 'skipped')])
        self.assertEqual(0, self._report(
            github, lanes_result=report_tool.RESULT_CANCELLED))
        self.assertEqual([], github.created)


class ReportTestCase(base.ShakenFistTestCase):
    def _report(self, github):
        return report_tool.report(github, 'scheduled-tests.yml', '100', '1', CALLER, out=io.StringIO())

    def test_one_issue_per_failed_lane(self):
        github = FakeGitHub([_job(UBUNTU, 'failure'), _job(TIER, 'failure'),
                             _job('Debian 13 single machine (collection)', 'success')])
        self.assertEqual(2, self._report(github))
        self.assertEqual(
            ['Scheduled lane failed: %s' % UBUNTU, 'Scheduled lane failed: %s' % TIER],
            [title for title, _ in github.created])
        self.assertEqual([], github.comments)

    def test_an_open_issue_for_the_lane_gets_a_comment_instead(self):
        issues = [{'number': 7, 'body': 'x\n%s\n' % report_tool.dedup_key(UBUNTU)},
                  {'number': 8, 'body': 'x\n%s\n' % report_tool.dedup_key(TIER)}]
        github = FakeGitHub([_job(UBUNTU, 'failure')], issues=issues)
        self._report(github)
        self.assertEqual([], github.created)
        self.assertEqual([7], [number for number, _ in github.comments])

    def test_the_issue_carries_its_own_dedup_key(self):
        # Otherwise the next failure could not find it, and would file again.
        github = FakeGitHub([_job(UBUNTU, 'failure')])
        self._report(github)
        _, body = github.created[0]
        self.assertEqual(7, report_tool.existing_issue([{'number': 7, 'body': body}], UBUNTU))
        self.assertIsNone(report_tool.existing_issue([{'number': 7, 'body': body}], TIER))

    def test_the_last_green_commit_skips_runs_where_the_lane_failed_or_did_not_run(self):
        earlier = [
            (99, 'c' * 40, [_job(UBUNTU, 'failure')]),
            (98, 'd' * 40, [_job(TIER, 'success')]),
            (97, GREEN, [_job(UBUNTU, 'success')]),
        ]
        github = FakeGitHub([_job(UBUNTU, 'failure')], earlier=earlier)
        self._report(github)
        _, body = github.created[0]
        self.assertIn('commit/%s' % GREEN, body)
        self.assertIn('compare/%s...%s' % (GREEN[:12], SHA[:12]), body)

    def test_no_green_commit_is_said_rather_than_guessed(self):
        github = FakeGitHub([_job(UBUNTU, 'failure')], earlier=[(99, 'c' * 40, [_job(UBUNTU, 'failure')])])
        self._report(github)
        _, body = github.created[0]
        self.assertIn('Last passed on: not within', body)
        self.assertNotIn('compare/', body)

    def test_failed_steps_are_named(self):
        steps = [{'name': 'Build the smoke cluster', 'conclusion': 'success'},
                 {'name': 'Run functional tests', 'conclusion': 'failure'}]
        github = FakeGitHub([_job(UBUNTU, 'failure', steps)])
        self._report(github)
        _, body = github.created[0]
        self.assertIn('failed at: Run functional tests', body)
        self.assertNotIn('Build the smoke cluster', body)

    def test_a_failure_outside_any_lane_is_still_reported(self):
        github = FakeGitHub([{'name': 'Something else', 'conclusion': 'failure', 'steps': []},
                             _job(UBUNTU, 'success')])
        self.assertEqual(1, self._report(github))
        self.assertEqual([report_tool.title_for(report_tool.UNATTRIBUTED)],
                         [title for title, _ in github.created])

    def test_a_red_run_with_no_failed_job_is_still_reported(self):
        # The workflow only calls this when the lanes job failed. If the jobs
        # listing cannot say why, that is itself worth an issue.
        github = FakeGitHub([_job(UBUNTU, 'success')])
        self.assertEqual(1, self._report(github))
        self.assertEqual(1, len(github.created))

    def test_a_cancelled_run_which_lost_no_lane_reports_nothing(self):
        # The workflow also calls this on a cancelled lanes job (issue
        # #4869), because a mid-flight cancel buried real failures. The run
        # which tested nothing -- a third overlapping dispatch displacing the
        # pending one, or a hand cancel -- must stay silent, or every one of
        # those files an issue.
        github = FakeGitHub([_job(UBUNTU, 'cancelled'), _job(TIER, 'cancelled')])
        out = io.StringIO()
        self.assertEqual(
            0, report_tool.report(github, 'scheduled-tests.yml', '100', '1', CALLER,
                                  lanes_result='cancelled', out=out))
        self.assertEqual([], github.created)
        self.assertEqual([], github.comments)
        self.assertIn('nothing to report', out.getvalue())

    def test_a_cancelled_run_still_reports_the_lane_which_failed_first(self):
        # The failure this change exists to recover: a lane fails, something
        # cancels the run, and the run concludes cancelled rather than
        # failure. The failed lane is reported and the cancelled one is not.
        github = FakeGitHub([_job(UBUNTU, 'failure'), _job(TIER, 'cancelled')])
        self.assertEqual(
            1, report_tool.report(github, 'scheduled-tests.yml', '100', '1', CALLER,
                                  lanes_result='cancelled', out=io.StringIO()))
        self.assertEqual(['Scheduled lane failed: %s' % UBUNTU],
                         [title for title, _ in github.created])

    def test_a_cancelled_lanes_job_does_not_suppress_the_unattributed_issue(self):
        # Only a cancellation with nothing attributable is quiet. A failed
        # lanes job with no failed job keeps its unattributed issue, which is
        # the guarantee that a red run never comes back silent.
        github = FakeGitHub([_job(UBUNTU, 'cancelled')])
        self.assertEqual(
            1, report_tool.report(github, 'scheduled-tests.yml', '100', '1', CALLER,
                                  lanes_result='failure', out=io.StringIO()))
        self.assertEqual([report_tool.title_for(report_tool.UNATTRIBUTED)],
                         [title for title, _ in github.created])

    def test_an_unrecognised_lanes_result_is_refused_not_read_as_a_failure(self):
        # A mis-expanded expression, a typo or a result this tool has no
        # semantics for would otherwise fall through to failure and file the
        # unattributed issue. argparse refuses it before anything is asked
        # of GitHub.
        for value in ('', 'canceled', 'skipped'):
            with mock.patch('sys.stderr', new_callable=io.StringIO) as err:
                with self.assertRaises(SystemExit) as raised:
                    report_tool.main([
                        '--repo', 'shakenfist/shakenfist', '--run-id', '100',
                        '--workflow', 'scheduled-tests.yml', '--caller', CALLER,
                        '--lanes-result', value])
            self.assertEqual(2, raised.exception.code, value)
            self.assertIn('--lanes-result', err.getvalue())

    def test_dry_run_writes_nothing(self):
        github = FakeGitHub([_job(UBUNTU, 'failure')])
        out = io.StringIO()
        report_tool.report(github, 'scheduled-tests.yml', '100', '1', CALLER, dry_run=True, out=out)
        self.assertEqual([], github.created)
        self.assertIn('new issue', out.getvalue())

    def test_a_run_on_another_branch_files_nothing(self):
        # ci.md suggests dispatching the weekly lanes on a branch to try them.
        # A failure there is the branch's, and must not land on develop's
        # issue for the lane, new or open.
        issues = [{'number': 7, 'body': 'x\n%s\n' % report_tool.dedup_key(UBUNTU)}]
        github = FakeGitHub([_job(UBUNTU, 'failure'), _job(TIER, 'failure')], issues=issues,
                            branch='my-feature')
        out = io.StringIO()
        report_tool.report(github, 'scheduled-tests.yml', '100', '1', CALLER, out=out)
        self.assertEqual([], github.created)
        self.assertEqual([], github.comments)
        self.assertIn('tested my-feature, not the default branch develop', out.getvalue())
        self.assertIn('new issue', out.getvalue())


class LaneOfTestCase(base.ShakenFistTestCase):
    def test_the_lane_is_the_segment_under_the_caller(self):
        self.assertEqual(UBUNTU, report_tool.lane_of('%s / %s / Smoke tests (collection)' % (CALLER, UBUNTU), CALLER))
        # A skipped lane is reported without the called workflow's job.
        self.assertEqual(UBUNTU, report_tool.lane_of('%s / %s' % (CALLER, UBUNTU), CALLER))

    def test_a_job_under_another_caller_is_not_a_lane(self):
        self.assertEqual(report_tool.UNATTRIBUTED,
                         report_tool.lane_of('Functional lanes / %s / Smoke tests (collection)' % UBUNTU, CALLER))
        self.assertEqual(report_tool.UNATTRIBUTED, report_tool.lane_of('Report failures', CALLER))
