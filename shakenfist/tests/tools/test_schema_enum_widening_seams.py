# Copyright 2026 Michael Still and contributors

"""The seams around the Schema ENUM widening job.

That job is the only place the live MariaDB modules
(``shakenfist/tests/test_mariadb_*_live.py``) run, because they need a real
MariaDB server rather than the sqlite engine the unit suite uses. It used to
run on ``merge_group`` and ``workflow_dispatch`` only, which meant a change to
a schema migration met a real server for the first time *after* it had been
reviewed, approved and queued: #4954 added a UNIQUE constraint over a column a
pre-existing live test drops to roll its table back, passed its pull request
CI, and failed the merge group -- ejecting the entry and cancelling every
functional lane in the group (issue #5005).

It now also runs on a pull request whose diff touches what those modules
cover. That makes the ``live_mariadb`` paths filter load bearing in a way a
paths filter usually is not: a live module the filter does not match is a
module whose pull request CI is silently back to not running it, and the
symptom is an ejected merge group weeks later rather than an error. These
tests hold the filter to the files the job actually runs, and hold the gate's
two arms apart -- the pull request arm is deliberately narrower than the whole
code change, and the merge arm must never be.
"""

import ast
import glob
import os
import re
import subprocess

import fixtures
import yaml

from shakenfist.tests import base


REPO_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
WORKFLOW = os.path.join(
    REPO_ROOT, '.github', 'workflows', 'functional-tests.yml')

JOB = 'schema_enum_widening'
FILTER_STEP = 'live_filter'
FILTER_NAME = 'live_mariadb'
OUTPUT = 'live_mariadb_changed'

SCRIPT = 'tools/ci-enum-widening-test.sh'

# The repository-relative paths of everything the job runs which is not a
# live test module: the two scripts and the bootstrap SQL its steps name.
# Kept explicit rather than scraped from the step text, so that moving one
# fails here with the path in the message.
JOB_SUPPORT_FILES = (
    SCRIPT,
    'tools/ci-install-mariadb.sh',
    'tools/bootstrap-mariadb.sql',
)

# In-repo modules the live modules import which the filter deliberately does
# not match, each with the reason. Every other in-repo import must be
# matched: a shared helper changes what a live test asserts as surely as the
# test module does.
DELIBERATELY_UNFILTERED = {
    # The generic unit test harness. It changes often for reasons unrelated
    # to MariaDB, and would run the job on most test-touching pull requests.
    'shakenfist/tests/base.py': 'generic test harness',
    # Plain constant and exception definitions; a change which alters live
    # behaviour through one of these also touches mariadb.py or schema/.
    'shakenfist/constants.py': 'constants',
    'shakenfist/exceptions.py': 'exception classes',
}

# The glob the live test script hands stestr, as a shell path rather than as
# the module regex 'shakenfist\.tests\.test_mariadb_.*_live\.' it is written
# as in tools/ci-enum-widening-test.sh. Change them together.
LIVE_MODULE_GLOB = 'shakenfist/tests/test_mariadb_*_live.py'

# The two steps whose budgets the job's own timeout has to cover.
SUITE_STEP = 'Run live ENUM widening tests'
INSTALL_STEP = 'Install MariaDB'

# The headroom factor the suite step's budget is derived to leave, and which
# the script warns below. Stated here so a change to one is a change to a
# number this file names, rather than a silent drift between a comment in the
# workflow, a threshold in the script and the budget itself.
ORDINARY_PACKING_FACTOR = 1.6


def _as_regex(pattern):
    """A dorny/paths-filter glob as a regex over a repository-relative path.

    Only the two constructs the filter uses: '**' crosses directory
    separators and '*' does not. Written out rather than reached for through
    fnmatch, which does not distinguish the two, or PurePath.full_match,
    which is 3.13 and later.
    """
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith('**', i):
            out.append('.*')
            i += 2
        elif pattern[i] == '*':
            out.append('[^/]*')
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile('^%s$' % ''.join(out))


class SchemaEnumWideningSeamsTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        with open(WORKFLOW) as f:
            self.workflow = yaml.safe_load(f)
        self.jobs = self.workflow['jobs']
        self.repo_root = REPO_ROOT

    def _filter_patterns(self):
        steps = self.jobs['check_paths']['steps']
        step = [s for s in steps if s.get('id') == FILTER_STEP]
        self.assertEqual(
            1, len(step),
            'check_paths has no step with id %r, so nothing computes the '
            '%s filter the %s gate reads' % (FILTER_STEP, FILTER_NAME, JOB))
        filters = yaml.safe_load(step[0]['with']['filters'])
        self.assertIn(FILTER_NAME, filters)
        return filters[FILTER_NAME]

    def test_the_filter_matches_every_live_test_module(self):
        # The property the gate rests on. A live module the filter does not
        # match runs in the merge queue only, which is the state #5005 was
        # filed about, and nothing else would notice.
        patterns = [_as_regex(p) for p in self._filter_patterns()]
        modules = sorted(
            os.path.relpath(p, self.repo_root)
            for p in glob.glob(os.path.join(self.repo_root, LIVE_MODULE_GLOB)))
        self.assertNotEqual(
            [], modules,
            'No live test modules found at %s, so this test is vacuous'
            % LIVE_MODULE_GLOB)
        unmatched = [m for m in modules
                     if not any(r.match(m) for r in patterns)]
        self.assertEqual(
            [], unmatched,
            'These live MariaDB test modules are not matched by the %s paths '
            'filter, so a pull request changing one would not run them: %s'
            % (FILTER_NAME, ', '.join(unmatched)))

    def test_the_filter_matches_the_files_the_job_runs(self):
        patterns = [_as_regex(p) for p in self._filter_patterns()]
        for path in JOB_SUPPORT_FILES:
            self.assertTrue(
                os.path.exists(os.path.join(self.repo_root, path)),
                '%s no longer exists, so the %s filter names a path which '
                'cannot match' % (path, FILTER_NAME))
            self.assertTrue(
                any(r.match(path) for r in patterns),
                '%s is run by the %s job but is not matched by the %s paths '
                'filter, so changing it would not run the job'
                % (path, JOB, FILTER_NAME))

    def _live_module_imports(self):
        """Every in-repo module a live module imports, as a repository path.

        ``from shakenfist.x import y`` resolves to ``shakenfist/x/y.py`` when
        that is a module and to ``shakenfist/x.py`` (or its package
        ``__init__.py``) when ``y`` is a name inside it.
        """
        def module_path(dotted):
            base_path = os.path.join(*dotted.split('.'))
            for candidate in (base_path + '.py',
                              os.path.join(base_path, '__init__.py')):
                if os.path.exists(os.path.join(self.repo_root, candidate)):
                    return candidate
            return None

        found = {}
        for path in glob.glob(os.path.join(self.repo_root, LIVE_MODULE_GLOB)):
            relative = os.path.relpath(path, self.repo_root)
            with open(path) as f:
                tree = ast.parse(f.read(), filename=relative)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module and \
                        node.module.split('.')[0] == 'shakenfist':
                    for alias in node.names:
                        target = (module_path('%s.%s' % (node.module, alias.name))
                                  or module_path(node.module))
                        self.assertIsNotNone(
                            target, '%s imports %s from %s, which does not '
                            'resolve to a file' % (relative, alias.name, node.module))
                        found.setdefault(target, set()).add(relative)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.split('.')[0] == 'shakenfist':
                            target = module_path(alias.name)
                            self.assertIsNotNone(target, alias.name)
                            found.setdefault(target, set()).add(relative)
        return found

    def test_the_filter_matches_every_in_repo_module_the_live_tests_import(self):
        # A shared helper such as hard_delete_cases.py decides what a live
        # test asserts. One outside the filter is the silent class this file
        # exists to close: changing it would not run the tests it changes.
        patterns = [_as_regex(p) for p in self._filter_patterns()]
        imports = self._live_module_imports()
        self.assertIn(
            'shakenfist/mariadb.py', imports,
            'The import scrape found no live module importing mariadb.py, '
            'so it is probably not reading the imports at all')
        unmatched = sorted(
            '%s (imported by %s)' % (target, ', '.join(sorted(importers)))
            for target, importers in imports.items()
            if target not in DELIBERATELY_UNFILTERED
            and not any(r.match(target) for r in patterns))
        self.assertEqual(
            [], unmatched,
            'These in-repo modules are imported by live MariaDB tests but '
            'are not matched by the %s paths filter, so a pull request '
            'changing one would not run the tests it affects. Add each to '
            'the filter, or to DELIBERATELY_UNFILTERED with the reason: %s'
            % (FILTER_NAME, '; '.join(unmatched)))

    def test_every_deliberate_exclusion_is_still_imported(self):
        # An exclusion for a module nothing imports any more is a stale
        # reason waiting to excuse something else.
        imports = self._live_module_imports()
        stale = sorted(set(DELIBERATELY_UNFILTERED) - set(imports))
        self.assertEqual(
            [], stale,
            'DELIBERATELY_UNFILTERED names modules no live test imports: %s'
            % ', '.join(stale))

    def test_the_pull_request_run_gates_enqueue(self):
        # The pull request arm only helps if its result stops the pull
        # request being enqueued. can_enqueue is what the ruleset requires,
        # so the job has to be among the things it consumes; otherwise a red
        # run is a visible signal and nothing more, and the merge group
        # still ejects the entry (issue #5005).
        self.assertIn(
            JOB, self.jobs['can_enqueue']['needs'],
            'can_enqueue does not need %s, so a failing pull request run of '
            'it does not block enqueue' % JOB)

    def test_check_paths_exports_the_filter(self):
        outputs = self.jobs['check_paths']['outputs']
        self.assertIn(
            OUTPUT, outputs,
            'check_paths does not export %s, so the %s gate reads an empty '
            'string and never runs on a pull request' % (OUTPUT, JOB))
        self.assertIn(
            '%s.outputs.%s' % (FILTER_STEP, FILTER_NAME), outputs[OUTPUT],
            'check_paths exports %s from something other than the %s step'
            % (OUTPUT, FILTER_STEP))
        # The fallback every other output in this job carries: the filter
        # step does not run on workflow_dispatch, where there is no diff to
        # read, and an unset output must mean "run it" rather than "skip it".
        self.assertIn("|| 'true'", outputs[OUTPUT])

    def test_the_gate_runs_on_a_pull_request_touching_the_live_tests(self):
        gate = ' '.join(self.jobs[JOB]['if'].split())
        self.assertIn(
            "github.event_name == 'pull_request'", gate,
            'The %s gate has no pull_request arm, so the live MariaDB tests '
            'first run in the merge queue (issue #5005)' % JOB)
        self.assertIn(
            'needs.check_paths.outputs.%s' % OUTPUT, gate,
            'The %s gate does not consult %s, so it would run on every pull '
            'request or on none' % (JOB, OUTPUT))

    def test_the_merge_arm_is_not_narrowed_by_the_filter(self):
        # can_merge excuses a skipped dependency only when check_paths found
        # no code change at all, so gating the merge arm on the narrower
        # filter would fail every code-changing merge group which did not
        # touch the schema. The merge arm stays on code_changed.
        gate = ' '.join(self.jobs[JOB]['if'].split())
        merge_arm = gate.split("|| (github.event_name == 'pull_request'")[0]
        self.assertIn("github.event_name == 'merge_group'", merge_arm)
        self.assertIn('needs.check_paths.outputs.code_changed', merge_arm)
        self.assertNotIn(
            OUTPUT, merge_arm,
            'The merge_group arm of the %s gate consults %s. The merge gate '
            'must not be narrower than the whole code change' % (JOB, OUTPUT))

    def _step(self, name):
        steps = self.jobs[JOB]['steps']
        found = [s for s in steps if s.get('name') == name]
        self.assertEqual(
            1, len(found),
            'The %s job has no step named %r, so nothing here holds its '
            'budget' % (JOB, name))
        return found[0]

    def test_the_suite_step_tells_the_script_its_own_budget(self):
        # The script reports how much of the step's budget the suite spent,
        # and warns when the headroom no longer covers an ordinarily busy
        # VM. It can only do that against the budget GitHub is actually
        # enforcing, so the number is passed to it rather than restated --
        # a restated one drifts, and the report then reassures about a
        # budget nothing holds (issue #5210).
        step = self._step(SUITE_STEP)
        budget = step['timeout-minutes']
        self.assertIsInstance(
            budget, int,
            '%r has a non-integer timeout-minutes (%r), which the budget '
            'arithmetic below cannot read' % (SUITE_STEP, budget))
        command = step['run'].split()
        self.assertIn(
            'tools/ci-enum-widening-test.sh', command,
            '%r no longer runs the live test script' % SUITE_STEP)
        self.assertEqual(
            str(budget), command[-1],
            '%r sets timeout-minutes: %s but hands the script %r as its '
            'budget. The script would report headroom against a budget '
            'nobody enforces; pass the same number.'
            % (SUITE_STEP, budget, command[-1]))

    def test_the_job_timeout_clears_the_sum_of_its_steps(self):
        # The trap issue #5210 names: raising the suite step's budget
        # without raising the job's leaves the job killing the step first,
        # and a job-level kill says nothing about which step ran long.
        #
        # Summed over every step carrying a budget rather than over the two
        # the job has today, because the invariant is about the job's steps:
        # a third budgeted step added later -- a database dump, a log
        # upload -- would otherwise be outside the sum while this test went
        # on passing.
        job_budget = self.jobs[JOB]['timeout-minutes']
        budgeted = [(s.get('name'), s['timeout-minutes'])
                    for s in self.jobs[JOB]['steps']
                    if 'timeout-minutes' in s]
        for name in (INSTALL_STEP, SUITE_STEP):
            self.assertIn(
                'timeout-minutes', self._step(name),
                '%r has lost its timeout-minutes, so the job timeout is all '
                'that would kill it and the kill would name no step' % name)
        steps = sum(budget for _, budget in budgeted)
        self.assertGreater(
            job_budget, steps,
            'The %s job allows %s minutes but its budgeted steps may take '
            '%s between them (%s), so the job timeout fires first and '
            'reports none of them. Raise the job above the sum.'
            % (JOB, job_budget, steps,
               ', '.join('%s: %s' % b for b in budgeted)))

    def test_the_script_warns_below_the_headroom_the_budget_leaves(self):
        # The budget and the script's warning threshold are two halves of
        # one decision: the budget is the quiet cost times the worst
        # packing measured, and the warning fires when what is left no
        # longer covers an ordinary packing. A threshold above the factor
        # the budget was derived for would warn on every run; one far below
        # it would never warn at all.
        path = os.path.join(self.repo_root, SCRIPT)
        with open(path) as f:
            script = f.read()
        threshold = re.search(
            r'^HEADROOM_THRESHOLD_TENTHS=([0-9]+)$', script, re.MULTILINE)
        self.assertIsNotNone(
            threshold,
            '%s no longer sets HEADROOM_THRESHOLD_TENTHS, so a suite which '
            'has outgrown its budget may pass quietly' % path)
        self.assertIn(
            '[ "${headroom}" -lt "${HEADROOM_THRESHOLD_TENTHS}" ]', script,
            '%s sets HEADROOM_THRESHOLD_TENTHS but no longer compares the '
            'headroom against it, so a suite which has outgrown its budget '
            'passes quietly' % path)
        self.assertEqual(
            int(round(ORDINARY_PACKING_FACTOR * 10)), int(threshold.group(1)),
            'The script warns below %s/10 headroom but the budget is '
            'derived to leave %sx. Change both, and the arithmetic beside '
            'the step in %s, together.'
            % (threshold.group(1), ORDINARY_PACKING_FACTOR, WORKFLOW))

    def test_the_glob_translation_distinguishes_a_star_from_two(self):
        # _as_regex is the only thing standing between these tests and a
        # pattern they silently mis-read, so it is held directly.
        self.assertTrue(_as_regex('shakenfist/schema/**').match(
            'shakenfist/schema/operations/create.py'))
        self.assertTrue(_as_regex('shakenfist/mariadb_*.py').match(
            'shakenfist/mariadb_hard_delete.py'))
        self.assertFalse(_as_regex('shakenfist/mariadb_*.py').match(
            'shakenfist/sub/mariadb_hard_delete.py'))
        self.assertFalse(_as_regex('shakenfist/schema/*').match(
            'shakenfist/schema/operations/create.py'))
        self.assertFalse(_as_regex('tools/ci-install-mariadb.sh').match(
            'tools/ci-install-mariadb-x.sh'))


class LiveSuiteCostReportTestCase(base.ShakenFistTestCase):
    """The cost report tools/ci-enum-widening-test.sh prints.

    Everything else in the script needs a real MariaDB server, so the report
    is run through its ``--report-only`` entry point with the figures given
    on the command line. The report exists because a bigger timeout alone
    only moves the cliff (issue #5210), and it has two properties worth
    holding: it is measured over the span GitHub's timeout kills on, and it
    can never be the reason a step whose tests passed goes red.
    """

    def _report(self, budget_minutes, step_seconds, totals):
        path = os.path.join(
            self.useFixture(fixtures.TempDir()).path, 'live-mariadb-output')
        with open(path, 'w') as f:
            f.write(totals)
        done = subprocess.run(
            ['bash', os.path.join(REPO_ROOT, SCRIPT), '--report-only',
             str(budget_minutes), str(step_seconds), path],
            capture_output=True, text=True, timeout=60)
        return done.returncode, done.stdout + done.stderr

    def test_a_sub_second_step_does_not_fail_a_passing_run(self):
        # The headroom is a division by the span the step spent, and a step
        # which spent less than a second of it -- a trimmed module list, a
        # run where only a couple of fast tests matched -- used to abort the
        # script on a division by zero after the tests had already passed.
        # A red step for a reporting accident is the exact failure #5210 was
        # filed about.
        status, output = self._report(25, 0, 'Ran: 2 tests in 0.512 sec.\n')
        self.assertEqual(
            0, status,
            'the cost report failed the step on a sub-second run: %s'
            % output)
        self.assertIn('0.512s', output)

    def test_the_headroom_is_measured_over_the_step_not_the_suite(self):
        # The budget is a step timeout and was derived from step durations,
        # so the headroom has to be the step's. stestr's own figure is
        # printed beside it, which is what says how much of the step went on
        # the apt-get, the venv and the pip installs rather than on tests.
        status, output = self._report(
            25, 500, 'Ran: 340 tests in 400.123 sec.\n')
        self.assertEqual(0, status, output)
        self.assertIn(
            '500s of a 1500s budget (3.0x headroom)', output,
            'the headroom is not 1500/500 over the step: %s' % output)
        self.assertIn(
            '400.123s', output,
            "the suite's own cost is no longer reported, so nothing says "
            'how much of the step was setup: %s' % output)
        self.assertNotIn('WARNING', output)

    def test_thin_headroom_warns_and_names_the_vm_as_a_cause(self):
        # By this job's own measurements the commonest way to land here is a
        # slow under-cloud rather than a grown suite, so a warning which
        # only offered "re-derive the budget" would send a reader looking
        # for growth that is not there.
        status, output = self._report(
            25, 1000, 'Ran: 340 tests in 900.0 sec.\n')
        self.assertEqual(
            0, status,
            'the cost report failed a step whose tests passed: %s' % output)
        self.assertIn('1.5x headroom', output)
        # The factor the message quotes is rendered from the threshold, so
        # it is read from the same constant here rather than restated.
        self.assertIn(
            'WARNING: less than %sx headroom' % ORDINARY_PACKING_FACTOR,
            output)
        self.assertIn(
            'Install MariaDB', output,
            'the warning does not offer a slow VM as the cause, so it reads '
            'as a report of suite growth: %s' % output)

    def test_an_unreadable_totals_line_still_reports_the_budget(self):
        # stestr's totals line moving shape is a reporting change and not a
        # test failure, and the step's own cost does not depend on it.
        status, output = self._report(25, 500, 'Ran 340 tests in 400 sec\n')
        self.assertEqual(0, status, output)
        self.assertIn("could not read the suite's duration", output)
        self.assertIn('500s of a 1500s budget', output)

    def test_no_budget_reports_the_cost_anyway(self):
        # The budget argument is optional, and a cost with nothing to
        # compare it against is still worth printing.
        status, output = self._report(
            0, 500, 'Ran: 340 tests in 400.1 sec.\n')
        self.assertEqual(0, status, output)
        self.assertIn('(no budget given)', output)

    def test_a_third_argument_is_refused_before_anything_runs(self):
        # The usage check is ahead of the apt-get, so a caller which has
        # grown an argument the script does not take is told so instead of
        # installing a database server and ignoring it.
        done = subprocess.run(
            ['bash', os.path.join(REPO_ROOT, SCRIPT), 'password', '25',
             'surplus'],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(1, done.returncode, done.stdout + done.stderr)
        self.assertIn('Usage:', done.stdout + done.stderr)

    def test_a_budget_which_is_not_a_number_is_refused(self):
        # Before it reaches arithmetic: bash evaluates the operand of $((
        # )), so an unchecked value there is a code execution sink.
        status, output = self._report(
            '25; echo pwned', 500, 'Ran: 340 tests in 400.1 sec.\n')
        self.assertEqual(1, status, output)
        self.assertIn('must be a whole number', output)
        # The refusal quotes the value back, so what says it was not
        # evaluated is that no line of the output is the echo's own.
        self.assertNotIn(
            'pwned', [line.strip() for line in output.splitlines()], output)
