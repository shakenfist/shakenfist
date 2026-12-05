# Copyright 2026 Michael Still and contributors

"""Tests for tools/unit-suite-cost-ratchet.py.

The tool reports what the unit suite cost against a baseline in the
tree, and the whole point of it is that it must not become the second
generation of the flake it was written to remove (issue #5123). That
puts almost all of its value in the decisions it makes about figures it
cannot trust:

* a run that was **starved** of cpu measures the runner and not the
  suite, so its figure is neither a regression to report nor a baseline
  to bank;
* a **coverage-instrumented** run costs substantially more cpu than a
  plain one, so the two are different measurements and comparing them
  invents a regression or conceals one;
* a record from **some other run** -- a step that died before stestr
  started, a /tmp that outlived its job -- is somebody else's cost
  wearing this run's name;
* a run that **did not finish** recorded what the part of the suite
  that ran cost, so it is cheap by construction: comparing it says the
  suite got faster, and banking it ratchets the baseline down to a
  killed run;
* and whatever goes wrong, a tool failure is reported as a tool failure
  and never as a cost regression, because `--check` runs on the pull
  request path where this tool's exit code must not be why a change is
  red.

None of those are visible in a passing CI log, which is why they are
tested here rather than observed. The last cases are the wiring
instead: the budget the tool projects headroom against is a copy of the
workflow's `timeout-minutes`, and the staleness check depends on
`GITHUB_RUN_ID` reaching the wrapper through tox -- a guard that
silently never fires is the exact shape of bug this change set out to
fix.
"""

import configparser
import contextlib
import importlib.util
import io
import json
import os
import re
import signal
import subprocess
import sys
import time

import fixtures
import yaml

from shakenfist.tests import base


REPO_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))
TOOL_PATH = os.path.join(REPO_ROOT, 'tools', 'unit-suite-cost-ratchet.py')
WRAPPER = os.path.join(REPO_ROOT, 'tools', 'bounded-test-run.sh')
TOX_INI = os.path.join(REPO_ROOT, 'tox.ini')
WORKFLOW = os.path.join(REPO_ROOT, '.github', 'workflows',
                        'functional-tests.yml')
# Burns about a second of cpu, so the wrapper has something to record.
CPU_BURN = ('import time\n'
            'start = time.process_time()\n'
            'while time.process_time() - start < 1.0:\n'
            '    pass\n')


def tox_pass_env():
    """The variables [testenv] pass_env names, as a list.

    Read as ini rather than looked for as text in the file. The comment
    above pass_env in tox.ini explains what GITHUB_RUN_ID is for and so
    names it, which a substring search finds whether the directive is
    there or not -- a guard defeated by its own explanation, and the
    one mutant that survived the first run of these tests.
    """
    parser = configparser.ConfigParser()
    parser.read(TOX_INI)
    return parser['testenv'].get('pass_env', '').split()


def _load_tool():
    # A standalone script rather than an importable module, as the
    # other tools/*.py checks are, so it is loaded by path.
    spec = importlib.util.spec_from_file_location(
        'unit_suite_cost_ratchet', TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ratchet = _load_tool()


class _ToolRunner:
    """Run the tool on records and baselines written for the case.

    A mixin rather than a base case, so the cases below do not inherit
    each other's.
    """

    def setUp(self):
        super().setUp()
        self.temporary = self.useFixture(fixtures.TempDir()).path
        # The tool reads GITHUB_RUN_ID to tell this run's record from
        # an earlier one's, so a case which says nothing about it must
        # not inherit CI's.
        self.useFixture(fixtures.EnvironmentVariable('GITHUB_RUN_ID'))

    def _record(self, **overrides):
        """A record of a healthy, unstarved, coverage-instrumented run."""
        record = {
            'cpu_seconds': 1800.0,
            # 1800 / 4 workers is 450, so this run had its cores:
            # starvation 1.02, well inside STARVATION_LIMIT.
            'wall_seconds': 460.0,
            'workers': 4,
            'exit_status': 0,
            'mode': 'coverage',
            'recorded_at': time.time(),
            'run_id': None,
            'commit': None,
        }
        record.update(overrides)
        path = os.path.join(self.temporary, 'record.json')
        with open(path, 'w') as f:
            json.dump(record, f)
        return path

    def _baseline(self, cpu_seconds=1800.0, mode='coverage', raw=None):
        path = os.path.join(self.temporary, 'baseline.json')
        with open(path, 'w') as f:
            if raw is not None:
                f.write(raw)
            else:
                json.dump({'cpu_seconds': cpu_seconds, 'mode': mode}, f)
        return path

    def _missing_baseline(self):
        return os.path.join(self.temporary, 'no-such-baseline.json')

    def _main(self, *arguments):
        """main()'s exit status, and everything it printed."""
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = ratchet.main(list(arguments))
        return status, out.getvalue() + err.getvalue()


class CostComparisonTestCase(_ToolRunner, base.ShakenFistTestCase):
    """What the tool does with a figure it can compare."""

    def test_a_run_inside_the_tolerance_is_clean(self):
        status, output = self._main(
            '--check', '--strict',
            '--record', self._record(cpu_seconds=1890.0),
            '--baseline', self._baseline())
        self.assertEqual(0, status, output)
        self.assertIn('Baseline: 1800.0 cpu-seconds', output)
        self.assertIn('+5.0%', output)

    def test_a_cheaper_run_offers_to_bank_itself(self):
        status, output = self._main(
            '--check', '--strict', '--record', self._record(cpu_seconds=900.0),
            '--baseline', self._baseline())
        self.assertEqual(0, status, output)
        self.assertIn('Cheaper than the baseline', output)

    def test_growth_is_reported_but_does_not_redden_a_pull_request(self):
        # The pull request path. The report is the whole mechanism: a
        # tool that failed a change for a figure measured on a
        # contended shared runner is the problem this one exists to
        # answer.
        status, output = self._main(
            '--check', '--record', self._record(cpu_seconds=2160.0),
            '--baseline', self._baseline())
        self.assertEqual(0, status, output)
        self.assertIn('now costs 2160.0 cpu-seconds', output)
        self.assertIn('--update', output)

    def test_growth_fails_a_strict_run(self):
        # What a scheduled job on a quiet runner would get.
        status, output = self._main(
            '--check', '--strict', '--record',
            self._record(cpu_seconds=2160.0),
            '--baseline', self._baseline())
        self.assertEqual(1, status, output)

    def test_growth_on_a_starved_run_is_not_a_regression(self):
        # 2.7x the wall-clock four workers of this cost should have
        # taken, which is the starved run measured in issue #5123. Its
        # cpu figure is inflated by up to a quarter, so comparing it
        # measures the runner and not the suite -- and --strict must
        # not fail on it either, or every contended run is a red pull
        # request on a scheduled job.
        starved = self._record(cpu_seconds=2160.0, wall_seconds=1500.0)
        for arguments in (('--check',), ('--check', '--strict')):
            status, output = self._main(
                *arguments, '--record', starved,
                '--baseline', self._baseline())
            self.assertEqual(0, status, output)
            self.assertIn('was starved', output)
            self.assertNotIn('Either make it cheaper', output)

    def test_a_run_that_did_not_finish_is_not_compared(self):
        # The step that times out is the one whose cost is most worth
        # printing, and the one whose cost means least: it is what the
        # part of the suite that ran cost, so it is always low. The
        # comparison would otherwise call a killed run cheaper than the
        # baseline and offer to bank it.
        for arguments in (('--check',), ('--check', '--strict')):
            status, output = self._main(
                *arguments, '--record',
                self._record(cpu_seconds=900.0, wall_seconds=240.0,
                             exit_status=143),
                '--baseline', self._baseline())
            self.assertEqual(0, status, output)
            self.assertIn('did not finish the suite', output)
            self.assertNotIn('Cheaper than the baseline', output)
            # And the report above says it too, because that is what a
            # human reading the timed-out job's log has in front of
            # them.
            self.assertIn('what the suite had cost when it stopped', output)

    def test_a_run_that_did_not_finish_is_not_banked(self):
        path = self._baseline()
        status, output = self._main(
            '--update', '--record',
            self._record(cpu_seconds=900.0, wall_seconds=240.0,
                         exit_status=143),
            '--baseline', path)
        self.assertEqual(2, status, output)
        self.assertIn('did not finish the suite', output)
        with open(path) as f:
            self.assertEqual(1800.0, json.load(f)['cpu_seconds'])

    def test_a_record_that_cannot_say_whether_it_finished_is_not_banked(self):
        # "Cannot tell" is not "finished". exit_status missing or not a
        # number is exactly the case where the record is the thing that
        # went wrong, so banking it would bank a killed run's figure
        # whenever the field is what broke -- the silent skip the mode
        # check already refuses.
        for broken in ({}, {'exit_status': None}, {'exit_status': 'ok'}):
            record = self._record()
            with open(record) as f:
                contents = json.load(f)
            contents.pop('exit_status', None)
            contents.update(broken)
            with open(record, 'w') as f:
                json.dump(contents, f)
            path = self._baseline()
            status, output = self._main(
                '--update', '--record', record, '--baseline', path)
            self.assertEqual(2, status, output)
            self.assertIn('does not say whether the run finished', output)
            with open(path) as f:
                self.assertEqual(1800.0, json.load(f)['cpu_seconds'])

    def test_the_headroom_is_projected_against_the_contended_packing(self):
        # A margin that only exists on an idle runner is not a margin:
        # the projection is against the cores the pod can count on when
        # all three on its node are busy, not the cores nproc claims.
        status, output = self._main(
            '--check', '--record', self._record(), '--baseline',
            self._baseline())
        self.assertEqual(0, status, output)
        self.assertIn('450s with 4 cores to itself', output)
        self.assertIn('1350s on ~1.33 cores', output)


class ModeTestCase(_ToolRunner, base.ShakenFistTestCase):
    """A figure is only comparable with another of the same kind."""

    def test_a_plain_run_is_not_compared_with_a_coverage_baseline(self):
        # The failure this prevents is silent and expensive: a
        # developer runs --update after `tox -epy3`, the baseline drops
        # to the uninstrumented cost, and every CI run afterwards
        # reports a large regression that is not one.
        status, output = self._main(
            '--check', '--record', self._record(mode='plain'),
            '--baseline', self._baseline(mode='coverage'))
        self.assertEqual(0, status, output)
        self.assertIn('not comparable', output)
        self.assertIn('reporting only', output)
        # And the cost is still reported, because what the run cost is
        # worth knowing even when it cannot be compared.
        self.assertIn('Unit suite cost: 1800.0 cpu-seconds (mode plain)',
                      output)

    def test_an_incomparable_mode_is_a_tool_failure_not_a_regression(self):
        status, output = self._main(
            '--check', '--strict', '--record', self._record(mode='plain'),
            '--baseline', self._baseline(mode='coverage'))
        self.assertEqual(2, status, output)

    def test_a_plain_baseline_compares_with_a_plain_run(self):
        status, output = self._main(
            '--check', '--strict', '--record', self._record(mode='plain'),
            '--baseline', self._baseline(mode='plain'))
        self.assertEqual(0, status, output)

    def test_a_record_without_a_mode_is_refused(self):
        # Only an older wrapper writes one, and it cannot be compared
        # with anything: there is no way to tell which measurement it
        # is.
        record = self._record()
        with open(record) as f:
            value = json.load(f)
        del value['mode']
        with open(record, 'w') as f:
            json.dump(value, f)

        status, output = self._main(
            '--check', '--strict', '--record', record,
            '--baseline', self._baseline())
        self.assertEqual(2, status, output)
        self.assertIn('does not say what it measured', output)

    def test_seeding_a_baseline_in_the_wrong_mode_says_so(self):
        status, output = self._main(
            '--init', '--record', self._record(mode='plain'),
            '--baseline', self._missing_baseline())
        self.assertEqual(0, status, output)
        self.assertIn('CI measures mode coverage', output)


class RecordFreshnessTestCase(_ToolRunner, base.ShakenFistTestCase):
    """The record has to be this run's."""

    def test_an_earlier_runs_record_is_refused(self):
        self.useFixture(
            fixtures.EnvironmentVariable('GITHUB_RUN_ID', '47256756378'))
        status, output = self._main(
            '--check', '--record', self._record(run_id='47248570398'),
            '--baseline', self._baseline())
        self.assertEqual(0, status, output)
        self.assertIn('not this run\'s cost', output)

    def test_this_runs_record_is_accepted(self):
        self.useFixture(
            fixtures.EnvironmentVariable('GITHUB_RUN_ID', '47256756378'))
        status, output = self._main(
            '--check', '--strict', '--record',
            self._record(run_id='47256756378'),
            '--baseline', self._baseline())
        self.assertEqual(0, status, output)

    def test_a_record_with_no_run_id_in_ci_is_refused(self):
        # Which is how the check would be silently inoperative: a
        # wrapper that never saw GITHUB_RUN_ID writes null, every
        # record matches nothing, and a stale one reads as fresh.
        self.useFixture(
            fixtures.EnvironmentVariable('GITHUB_RUN_ID', '47256756378'))
        status, output = self._main(
            '--check', '--strict', '--record', self._record(),
            '--baseline', self._baseline())
        self.assertEqual(2, status, output)
        self.assertIn('pass_env', output)

    def test_a_developer_run_is_not_asked_for_a_run_id(self):
        status, output = self._main(
            '--check', '--strict', '--record', self._record(),
            '--baseline', self._baseline())
        self.assertEqual(0, status, output)

    def test_the_report_says_how_old_the_record_is(self):
        status, output = self._main(
            '--check', '--record', self._record(
                recorded_at=time.time() - 120),
            '--baseline', self._baseline())
        self.assertEqual(0, status, output)
        self.assertIn('recorded 12', output)


class BaselineWritingTestCase(_ToolRunner, base.ShakenFistTestCase):
    """--init and --update, which bank a figure for good."""

    def test_init_writes_a_baseline_where_there_is_none(self):
        path = self._missing_baseline()
        status, output = self._main(
            '--init', '--record', self._record(), '--baseline', path)
        self.assertEqual(0, status, output)
        with open(path) as f:
            written = json.load(f)
        self.assertEqual(1800.0, written['cpu_seconds'])
        self.assertEqual('coverage', written['mode'])
        self.assertIn('note', written)

    def test_init_refuses_to_overwrite_a_baseline(self):
        status, output = self._main(
            '--init', '--record', self._record(cpu_seconds=2700.0),
            '--baseline', self._baseline())
        self.assertEqual(2, status, output)
        self.assertIn('already exists', output)

    def test_update_rewrites_the_baseline(self):
        path = self._baseline()
        status, output = self._main(
            '--update', '--record', self._record(cpu_seconds=2160.0),
            '--baseline', path)
        self.assertEqual(0, status, output)
        with open(path) as f:
            self.assertEqual(2160.0, json.load(f)['cpu_seconds'])

    def test_a_starved_run_is_not_banked(self):
        # The one that matters. A starved figure is up to a quarter
        # high, so banking it conceals that much real growth for good
        # -- and silently, because every comparison afterwards has a
        # baseline nobody measured.
        path = self._baseline()
        status, output = self._main(
            '--update', '--record',
            self._record(cpu_seconds=2160.0, wall_seconds=1500.0),
            '--baseline', path)
        self.assertEqual(2, status, output)
        self.assertIn('--force', output)
        with open(path) as f:
            self.assertEqual(1800.0, json.load(f)['cpu_seconds'])

    def test_a_starved_run_can_be_banked_deliberately(self):
        path = self._baseline()
        status, output = self._main(
            '--update', '--force', '--record',
            self._record(cpu_seconds=2160.0, wall_seconds=1500.0),
            '--baseline', path)
        self.assertEqual(0, status, output)
        with open(path) as f:
            self.assertEqual(2160.0, json.load(f)['cpu_seconds'])

    def test_init_will_not_bank_a_starved_run_either(self):
        path = self._missing_baseline()
        status, output = self._main(
            '--init', '--record',
            self._record(cpu_seconds=2160.0, wall_seconds=1500.0),
            '--baseline', path)
        self.assertEqual(2, status, output)
        self.assertFalse(os.path.exists(path))

    def test_a_record_that_cannot_say_whether_it_was_starved_is_not_banked(
            self):
        # The same "cannot tell" as exit_status, in the other guard:
        # the starvation ratio needs the worker count and the
        # wall-clock, and without either of them a figure a quarter
        # inflated by contention is indistinguishable from a clean one.
        # The baseline is the one place that must not absorb it.
        for missing in ('workers', 'wall_seconds'):
            record = self._record()
            with open(record) as f:
                contents = json.load(f)
            del contents[missing]
            with open(record, 'w') as f:
                json.dump(contents, f)
            path = self._baseline()
            status, output = self._main(
                '--update', '--record', record, '--baseline', path)
            self.assertEqual(2, status, output)
            self.assertIn('whether the run was starved', output)
            with open(path) as f:
                self.assertEqual(1800.0, json.load(f)['cpu_seconds'])

    def test_the_baseline_is_not_written_through_a_symlink(self):
        # _require_regular_file guards the baseline because the tree is
        # pull request content. The temporary file the write goes
        # through is in the same tree and needed the same guard: a
        # symlink committed where it lands would have the write follow
        # it and the rename then move the symlink onto the baseline.
        elsewhere = os.path.join(self.temporary, 'elsewhere.json')
        path = self._missing_baseline()
        # Every name the write could plausibly choose, so a change of
        # scheme does not quietly make this case vacuous.
        for name in (os.path.basename(path) + '.tmp',
                     '.' + os.path.basename(path) + '.tmp'):
            os.symlink(elsewhere, os.path.join(self.temporary, name))
        status, output = self._main(
            '--init', '--record', self._record(), '--baseline', path)
        self.assertEqual(0, status, output)
        self.assertFalse(
            os.path.exists(elsewhere),
            'the baseline was written through a symlink in the tree.')
        self.assertFalse(os.path.islink(path), path)
        with open(path) as f:
            self.assertEqual(1800.0, json.load(f)['cpu_seconds'])

    def test_the_default_baseline_is_beside_the_tool(self):
        # The enforcement mechanism is that --update's edit lands in
        # the diff. A path relative to the current directory does not:
        # run from a subdirectory it writes a stray baseline nobody
        # reviews, and reports "no baseline" for the one in the tree.
        self.assertEqual(
            os.path.join(REPO_ROOT, 'tools', 'unit-suite-cost-baseline.json'),
            ratchet.BASELINE,
            'the default baseline is %s, which is not the file in the tree '
            'unless the tool happens to be run from the repository root.'
            % ratchet.BASELINE)

    def test_disabled_recording_cannot_seed_a_baseline(self):
        # The writer reads 'none' as "write no record", so there is no
        # figure to bank. Exiting 0 having written nothing would be the
        # silent skip this tool is otherwise careful about.
        path = self._missing_baseline()
        status, output = self._main(
            '--init', '--record', ratchet.RECORD_DISABLED,
            '--baseline', path)
        self.assertEqual(2, status, output)
        self.assertIn('cost recording is disabled', output)
        self.assertFalse(os.path.exists(path))


class ToolFailureTestCase(_ToolRunner, base.ShakenFistTestCase):
    """Whatever goes wrong, it is not reported as a cost regression."""

    def test_a_missing_record_is_reported_only_on_the_pull_request_path(self):
        # The commonest way to get here: a step that timed out leaves
        # no record, and it already has a failure of its own to report.
        status, output = self._main(
            '--check', '--record', os.path.join(self.temporary, 'nothing'),
            '--baseline', self._baseline())
        self.assertEqual(0, status, output)
        self.assertIn('no cost record', output)

    def test_disabled_recording_is_said_rather_than_hunted_for(self):
        # SF_TEST_COST_RECORD=none is the wrapper's documented opt-out,
        # and the two halves of the seam have to agree about it: read
        # as a path it produces "no cost record at none", which is true
        # and sends a reader looking for a file called none.
        status, output = self._main(
            '--check', '--record', ratchet.RECORD_DISABLED,
            '--baseline', self._baseline())
        self.assertEqual(0, status, output)
        self.assertIn('Cost recording is disabled', output)
        self.assertNotIn('no cost record', output)

    def test_a_missing_record_fails_a_strict_run(self):
        status, output = self._main(
            '--check', '--strict',
            '--record', os.path.join(self.temporary, 'nothing'),
            '--baseline', self._baseline())
        self.assertEqual(2, status, output)

    def test_a_malformed_baseline_is_a_tool_failure(self):
        for raw in ('not json at all', '[1, 2, 3]', '{"cpu_seconds": 0}',
                    '{"cpu_seconds": "lots", "mode": "coverage"}'):
            status, output = self._main(
                '--check', '--strict', '--record', self._record(),
                '--baseline', self._baseline(raw=raw))
            self.assertEqual(2, status, '%s: %s' % (raw, output))

    def test_a_baseline_that_is_not_a_regular_file_is_refused(self):
        # The tree is pull request content, so a symlink in it must not
        # make this tool read or write whatever it points at.
        victim = os.path.join(self.temporary, 'victim')
        with open(victim, 'w') as f:
            f.write('{"cpu_seconds": 1.0, "mode": "coverage"}')
        link = os.path.join(self.temporary, 'linked-baseline.json')
        os.symlink(victim, link)

        status, output = self._main(
            '--check', '--strict', '--record', self._record(),
            '--baseline', link)
        self.assertEqual(2, status, output)
        self.assertIn('not a regular file', output)

    def test_an_unseeded_baseline_is_not_reported_as_growth(self):
        # The state the tool ships in (issue #5203). On the pull
        # request path it prints the cost and says there is nothing to
        # compare; under --strict it is exit 2, because a scheduled job
        # has to tell "nobody has seeded this" from "the suite grew".
        status, output = self._main(
            '--check', '--record', self._record(),
            '--baseline', self._missing_baseline())
        self.assertEqual(0, status, output)
        self.assertIn('nothing to compare', output)
        self.assertIn('5203', output)

        status, output = self._main(
            '--check', '--strict', '--record', self._record(),
            '--baseline', self._missing_baseline())
        self.assertEqual(2, status, output)


class CostToolingWiringTestCase(base.ShakenFistTestCase):
    """The seams between the tool, the wrapper, tox and the workflow.

    Each of these is a copy of a number or a name that lives somewhere
    else, and every one of them is silent when it drifts.
    """

    def _sanity_checks_job(self):
        with open(WORKFLOW) as f:
            return yaml.safe_load(f)['jobs']['sanity_checks']

    def test_the_budget_is_the_steps_timeout(self):
        # The tool projects headroom against BUDGET_SECONDS, so a
        # workflow timeout that moved without it would report a margin
        # the step does not have -- which is how issue #5123 happened.
        job = self._sanity_checks_job()
        steps = [s for s in job['steps'] if s.get('id') == 'py3_tests']
        self.assertEqual(
            1, len(steps),
            'the unit test step is not in functional-tests.yml under the id '
            'py3_tests, so nothing can check its budget against the one '
            'tools/unit-suite-cost-ratchet.py reports headroom against.')
        self.assertEqual(
            steps[0]['timeout-minutes'] * 60, ratchet.BUDGET_SECONDS,
            'the step allows %s minutes and the tool reports headroom '
            'against %s seconds.'
            % (steps[0]['timeout-minutes'], ratchet.BUDGET_SECONDS))

    def test_the_job_backstop_clears_the_path_it_has_to_cover(self):
        # A per-step budget is only a budget if the job outlives it.
        # Raising the unit step to 25 minutes put the slow path --
        # preamble, the step, the cost report, then the steps that tell
        # the author which test failed -- within four minutes of a 45
        # minute job timeout, which would have turned the new budget
        # into a job kill with no reason attached.
        #
        # Two figures here are not read out of the file, because
        # nothing in the file holds them. PREAMBLE is the measured cost
        # of everything before the unit step -- 9-11 minutes depending
        # on contention (issue #5123) -- plus a margin; the preamble's
        # own timeouts are generous and summing them would demand a
        # backstop nothing needs. TAIL is an allowance for the steps
        # after the cost report, which are mutually exclusive by their
        # `if` conditions, so their budgets do not sum on any one path.
        preamble_minutes = 15
        tail_minutes = 12
        job = self._sanity_checks_job()
        steps = job['steps']
        unit = [i for i, s in enumerate(steps) if s.get('id') == 'py3_tests']
        self.assertEqual(
            1, len(unit), 'the py3_tests step moved or was renamed.')

        untimed = [s.get('name') or s.get('uses') for s in steps[unit[0]:]
                   if 'timeout-minutes' not in s]
        self.assertEqual(
            [], untimed,
            'these steps run on the slow path after the unit suite with no '
            'timeout of their own, so the job backstop is what kills them -- '
            'and a job timeout names nothing: %s' % untimed)

        report = [s for s in steps[unit[0]:]
                  if 'unit-suite-cost-ratchet.py' in str(s.get('run', ''))]
        self.assertEqual(
            1, len(report),
            'the cost report step is not after the unit suite, so its budget '
            'cannot be counted against the job backstop.')
        needed = (preamble_minutes + steps[unit[0]]['timeout-minutes']
                  + report[0]['timeout-minutes'] + tail_minutes)
        self.assertGreaterEqual(
            job['timeout-minutes'], needed,
            'the sanity_checks job is capped at %s minutes, but a %s minute '
            'unit step and a %s minute cost report on top of a %s minute '
            'preamble need %s before the steps that say which test failed '
            'have run. The job would be killed before the author is told.'
            % (job['timeout-minutes'], steps[unit[0]]['timeout-minutes'],
               report[0]['timeout-minutes'], preamble_minutes, needed))

    def test_the_job_names_one_cost_record_for_both_steps(self):
        # The writer is the suite's wrapper and the reader is the step
        # after it. Left to each program's default they could look in
        # different places, and the symptom is a report of "no record"
        # for a run which made one.
        job = self._sanity_checks_job()
        record = (job.get('env') or {}).get('SF_TEST_COST_RECORD')
        self.assertIsNotNone(
            record,
            'the sanity_checks job does not name SF_TEST_COST_RECORD, so the '
            'unit suite and the cost report each use their own default.')
        self.assertIn(
            'github.run_id', record,
            'the cost record path does not name the run (%s), so a runner '
            'whose /tmp outlives a job can offer the last job\'s figure as '
            'this one\'s.' % record)

    def test_tox_passes_the_run_identity_through(self):
        # The staleness check above is only a check if the wrapper can
        # see which run it is in, and tox passes only what it is told
        # to. This is the same failure as the SF_TEST_* one: a guard
        # that silently never fires.
        passed = tox_pass_env()
        for name in ('SF_TEST_*', 'GITHUB_RUN_ID'):
            self.assertIn(
                name, passed,
                'tox.ini does not pass_env %s, so it cannot reach '
                'tools/bounded-test-run.sh; it passes %s.'
                % (name, passed))

    def test_the_wrapper_writes_where_the_tool_reads(self):
        # Two programs and one default path. A reader looking in the
        # wrong place reports "no record" for a run that made one, and
        # a developer's run is the case that depends on the default:
        # CI names a path for both steps.
        environment = dict(os.environ)
        environment.pop('SF_TEST_COST_RECORD', None)
        environment['SF_TEST_MEMORY_MAX'] = 'none'
        environment['TMPDIR'] = self.useFixture(fixtures.TempDir()).path
        completed = subprocess.run(
            ['bash', WRAPPER, sys.executable, '-I', '-c', CPU_BURN],
            env=environment, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, universal_newlines=True, timeout=120)
        self.assertEqual(0, completed.returncode, completed.stdout)
        match = re.search(r'recorded in (\S+)', completed.stdout)
        self.assertIsNotNone(
            match, 'the wrapper did not say where it wrote its record: %s'
            % completed.stdout)
        wrote = match.group(1)
        self.assertEqual(
            os.path.normpath(ratchet.default_record(environment)),
            os.path.normpath(wrote),
            'tools/bounded-test-run.sh writes %s and '
            'tools/unit-suite-cost-ratchet.py reads somewhere else.' % wrote)
        self.assertTrue(os.path.exists(wrote), wrote)

    def test_a_killed_step_still_leaves_a_record(self):
        # The one case the exit_status handling in the wrapper, the
        # tool and several cases above all exist for, and the one that
        # cannot be observed in a passing CI log: a step killed part
        # way through still records what the suite had cost.
        #
        # The signal goes to the wrapper's *own* process group, which
        # is what a runner killing a step's process tree does. `set -m`
        # in the wrapper puts the test command in a group of its own,
        # so the child is not signalled directly: the wrapper's trap
        # has to forward it, reap the child and then write the record.
        # That chain is the thing being tested, and if any link of it
        # broke the record would simply be absent -- handled, but it
        # would make the whole unfinished-run path theatre.
        temporary = self.useFixture(fixtures.TempDir()).path
        record = os.path.join(temporary, 'cost.json')
        environment = dict(os.environ)
        environment['SF_TEST_MEMORY_MAX'] = 'none'
        environment['SF_TEST_HEAP_MAX_MB'] = 'none'
        environment['SF_TEST_CONCURRENCY'] = '1'
        environment['SF_TEST_COST_RECORD'] = record
        environment.pop('PYTHON', None)
        # Burns cpu until it is killed, so the run cannot finish on its
        # own and pass vacuously. It gives up after a minute rather
        # than running until something stops it: the whole point of
        # this case is a wrapper that may fail to forward the signal,
        # and in that case nothing would.
        #
        # It touches a file first, so the signal can be sent once the
        # command is known to be running rather than after a fixed
        # sleep. A sleep long enough to be safe on a starved runner is
        # long enough to be worth not guessing at.
        started = os.path.join(temporary, 'started')
        forever = ('import time\n'
                   'open(%r, "w").close()\n'
                   'start = time.process_time()\n'
                   'while time.process_time() - start < 60.0:\n'
                   '    pass\n' % started)
        child = subprocess.Popen(
            ['bash', WRAPPER, sys.executable, '-I', '-c', forever],
            env=environment, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, universal_newlines=True,
            start_new_session=True)
        try:
            deadline = time.time() + 60.0
            while not os.path.exists(started):
                if child.poll() is not None:    # pragma: no cover
                    self.fail('the wrapper exited before the command ran: %s'
                              % child.communicate()[0])
                if time.time() > deadline:     # pragma: no cover
                    self.fail('the command never started')
                time.sleep(0.05)
            # The traps go on immediately after the command is
            # backgrounded, so this is enough to have them installed
            # and a cpu figure worth recording.
            time.sleep(1.0)
            os.killpg(os.getpgid(child.pid), signal.SIGTERM)
            output = child.communicate(timeout=120)[0]
        finally:
            if child.poll() is None:            # pragma: no cover
                os.killpg(os.getpgid(child.pid), signal.SIGKILL)
                child.wait(timeout=30)

        self.assertTrue(
            os.path.exists(record),
            'a killed run left no cost record, so the wrapper did not '
            'survive the signal long enough to write one and every '
            'exit_status path above is unreachable in CI. Output: %s'
            % output)
        with open(record) as f:
            written = json.load(f)
        self.assertEqual(
            128 + int(signal.SIGTERM), written['exit_status'],
            'the record does not carry the signal the run died of: %s'
            % written)
        self.assertGreater(written['cpu_seconds'], 0, written)
        self.assertTrue(ratchet._unfinished(written), written)

    def test_a_real_record_is_one_the_tool_can_read(self):
        # The round trip, so a field renamed on one side of the seam
        # cannot pass on both sides' own tests. The wrapper's record
        # goes straight into --init, which is how the baseline in
        # issue #5203 will be seeded.
        temporary = self.useFixture(fixtures.TempDir()).path
        record = os.path.join(temporary, 'cost.json')
        environment = dict(os.environ)
        environment['SF_TEST_MEMORY_MAX'] = 'none'
        environment['SF_TEST_COST_RECORD'] = record
        environment['GITHUB_RUN_ID'] = '47256756378'
        environment.pop('PYTHON', None)
        # One worker, because the starvation ratio compares the wall
        # clock against what the recorded cpu would have taken on a
        # core per worker -- and a one-second single-threaded command
        # on a sixteen-worker record looks exactly like a starved run.
        # The suite saturates its workers; this command does not. And
        # --force below, because even at one worker a second of cpu
        # takes more than a second of wall-clock on a machine running
        # this suite's other workers -- which is a starved run by the
        # tool's measure, correctly. What this case is about is whether
        # the two halves of the seam still fit, not what the figure is.
        environment['SF_TEST_CONCURRENCY'] = '1'
        completed = subprocess.run(
            ['bash', WRAPPER, sys.executable, '-I', '-c', CPU_BURN],
            env=environment, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, universal_newlines=True, timeout=120)
        self.assertEqual(0, completed.returncode, completed.stdout)

        baseline = os.path.join(temporary, 'baseline.json')
        out = io.StringIO()
        with fixtures.EnvironmentVariable('GITHUB_RUN_ID', '47256756378'):
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(out):
                status = ratchet.main(
                    ['--init', '--force', '--record', record,
                     '--baseline', baseline])
        self.assertEqual(0, status, out.getvalue())
        with open(baseline) as f:
            written = json.load(f)
        self.assertGreater(written['cpu_seconds'], 0)
        self.assertEqual('plain', written['mode'])
