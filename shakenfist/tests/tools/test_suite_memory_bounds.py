# Copyright 2026 Michael Still and contributors

"""The unit test suite polices its own memory use.

A stestr worker runs many tests in one long-lived process, and nothing
bounded how much it could allocate: a leaking test passed, the worker
carried the leak forward, and one reached 16.3 GB resident plus 5.9 GB
of swap before a human killed it (issue #4928). Two things now stop
that -- ``tools/bounded-test-run.sh`` bounds the run, and
``shakenfist/tests/memory.py`` names the test which grew the worker.

Both are tested here, including the wiring: a guard which is correct but
not reached from tox.ini protects nothing, and the only full-suite runs
anybody makes go through tox.
"""

import configparser
import gc
import json
import os
import re
import resource
import signal
import subprocess
import sys
import time
from unittest import mock

import fixtures
import testtools

from shakenfist.tests import base
from shakenfist.tests import memory


REPO_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
WRAPPER = os.path.join(REPO_ROOT, 'tools', 'bounded-test-run.sh')
TOX_INI = os.path.join(REPO_ROOT, 'tox.ini')
MEGABYTE = 1024 * 1024
RLIMIT_PROBE = 'import resource; print(resource.getrlimit(resource.RLIMIT_DATA))'
# Burns about a second of cpu, so a cost record has something to hold.
# process_time() rather than a sleep: the record measures cpu, and a
# sleeping command would record none of it.
CPU_BURN = ('import time\n'
            'start = time.process_time()\n'
            'while time.process_time() - start < 1.0:\n'
            '    pass\n')

# A `stestr run` in a tox.ini command line, and the wrapper it has to be
# reached through.
STESTR_RUN_RE = re.compile(r'^(?!\s*#).*\bstestr\s+run\b')
WRAPPER_RE = re.compile(r'bash tools/bounded-test-run\.sh stestr run')


class _UnlatchedCeiling(fixtures.Fixture):
    """Clear the once-per-worker ceiling latch for one test."""

    def _setUp(self):
        self.useFixture(
            fixtures.MockPatchObject(memory, '_ceiling_reported', False))


def _touch(megabytes):
    """A bytearray with a byte written in every page, so it is resident."""
    held = bytearray(megabytes * MEGABYTE)
    held[::4096] = b'x' * len(held[::4096])
    return held


class ResidentBytesTestCase(base.ShakenFistTestCase):
    def test_a_reading_is_a_plausible_size(self):
        resident = memory.resident_bytes()
        self.assertIsNotNone(resident)
        # A CPython process which has imported this suite is well over a
        # megabyte and nowhere near a terabyte.
        self.assertGreater(resident, MEGABYTE)
        self.assertLess(resident, 1024 * 1024 * MEGABYTE)

    def test_an_allocation_moves_the_reading(self):
        before = memory.resident_bytes()
        held = _touch(64)
        self.assertGreater(memory.resident_bytes() - before, 32 * MEGABYTE)
        del held

    def test_an_unreadable_proc_reads_as_unknown(self):
        # Not every platform has /proc, and a reading which cannot be
        # taken must not fail the test it was taken for.
        self.assertIsNone(
            memory.resident_bytes(path='/proc/self/no-such-thing'))

    def test_a_malformed_proc_reads_as_unknown(self):
        self.assertIsNone(memory.resident_bytes(path=os.devnull))


class LimitParsingTestCase(base.ShakenFistTestCase):
    def test_an_unset_variable_is_the_default_not_disabled(self):
        self.assertEqual(memory.DEFAULT_GROWTH_LIMIT_MB * MEGABYTE,
                         memory.growth_limit_bytes({}))
        self.assertEqual(memory.DEFAULT_CEILING_MB * MEGABYTE,
                         memory.ceiling_bytes({}))

    def test_an_explicit_value_is_honoured(self):
        self.assertEqual(
            17 * MEGABYTE,
            memory.growth_limit_bytes({'SF_TEST_MEMORY_GROWTH_MB': ' 17 '}))
        self.assertEqual(
            18 * MEGABYTE,
            memory.ceiling_bytes({'SF_TEST_MEMORY_CEILING_MB': '18'}))

    def test_none_and_zero_disable_the_limit(self):
        for value in ('none', '0', '-1'):
            self.assertIsNone(
                memory.growth_limit_bytes(
                    {'SF_TEST_MEMORY_GROWTH_MB': value}),
                'SF_TEST_MEMORY_GROWTH_MB=%s should disable the limit'
                % value)
            self.assertIsNone(
                memory.ceiling_bytes({'SF_TEST_MEMORY_CEILING_MB': value}),
                'SF_TEST_MEMORY_CEILING_MB=%s should disable the limit'
                % value)

    def test_a_typo_falls_back_to_the_default_rather_than_off(self):
        # A guard a typo silently switches off is not a guard.
        self.assertEqual(
            memory.DEFAULT_GROWTH_LIMIT_MB * MEGABYTE,
            memory.growth_limit_bytes({'SF_TEST_MEMORY_GROWTH_MB': '256MB'}))

    def test_the_defaults_leave_room_for_the_suite_as_it_stands(self):
        # The worst-behaved test in the suite grew a worker by 63MB, and
        # a worker peaked at about 225MB. A threshold without margin over
        # those is a flake generator, not a guard.
        self.assertGreater(memory.DEFAULT_GROWTH_LIMIT_MB, 2 * 63)
        self.assertGreater(memory.DEFAULT_CEILING_MB, 2 * 225)
        self.assertGreater(memory.DEFAULT_CEILING_MB,
                           memory.DEFAULT_GROWTH_LIMIT_MB)


class ProblemSinceTestCase(base.ShakenFistTestCase):
    def test_a_test_within_both_bounds_is_no_problem(self):
        self.assertIsNone(memory.problem_since(
            memory.resident_bytes(),
            {'SF_TEST_MEMORY_GROWTH_MB': '512',
             'SF_TEST_MEMORY_CEILING_MB': '65536'}))

    def test_growth_over_the_limit_names_the_growth(self):
        # The fabricated starting point is far below the real one on
        # purpose. problem_since() re-reads after a gc.collect(), and
        # that collect can hand tens of megabytes back to the kernel --
        # which is the whole reason it is there, and which made an
        # earlier 64MB version of this test fail under coverage.
        problem = memory.problem_since(
            memory.resident_bytes() - 4096 * MEGABYTE,
            {'SF_TEST_MEMORY_GROWTH_MB': '1',
             'SF_TEST_MEMORY_CEILING_MB': '1048576'})
        self.assertIn('grew the worker', problem)
        self.assertIn('SF_TEST_MEMORY_GROWTH_MB', problem)

    def _over_the_ceiling(self):
        # Growth is within its limit, so only the ceiling is breached.
        return memory.problem_since(
            memory.resident_bytes(),
            {'SF_TEST_MEMORY_GROWTH_MB': '512',
             'SF_TEST_MEMORY_CEILING_MB': '1'})

    def test_a_worker_over_the_ceiling_says_it_may_be_a_victim(self):
        self.useFixture(_UnlatchedCeiling())
        problem = self._over_the_ceiling()
        self.assertIn('not necessarily', problem)
        self.assertIn('SF_TEST_MEMORY_CEILING_MB', problem)

    def test_the_ceiling_is_reported_once_per_worker(self):
        # A worker over the ceiling stays over it, so every test after
        # the first would otherwise fail for the same reason and bury
        # the one reading which locates the growth.
        self.useFixture(_UnlatchedCeiling())
        self.assertIsNotNone(self._over_the_ceiling())
        self.assertIsNone(self._over_the_ceiling())

    def test_both_limits_disabled_reports_nothing(self):
        self.assertIsNone(memory.problem_since(
            0, {'SF_TEST_MEMORY_GROWTH_MB': 'none',
                'SF_TEST_MEMORY_CEILING_MB': 'none'}))

    def test_an_unknown_starting_point_reports_nothing(self):
        self.assertIsNone(memory.problem_since(
            None, {'SF_TEST_MEMORY_GROWTH_MB': '1',
                   'SF_TEST_MEMORY_CEILING_MB': '1'}))


class BaseClassEnforcementTestCase(base.ShakenFistTestCase):
    """The check is wired into ShakenFistTestCase, not merely available.

    The inner test cases are defined inside the test methods on purpose:
    a TestCase subclass at module scope is collected and run by stestr
    like any other, and one of these is meant to fail.
    """

    def _run_inner(self, body, limit_mb):
        patcher = mock.patch.dict(
            os.environ, {'SF_TEST_MEMORY_GROWTH_MB': str(limit_mb),
                         'SF_TEST_MEMORY_CEILING_MB': 'none'})
        patcher.start()
        self.addCleanup(patcher.stop)

        class Inner(base.ShakenFistTestCase):
            def test_inner(inner_self):
                body(inner_self)

        # Collect before the inner test samples its starting point.
        # problem_since() collects before it blames a test, so garbage
        # an earlier test in this worker left in the oldest generation
        # would otherwise be resident in the starting sample and freed
        # before the final one. 64MB of it hid the 64MB leak below
        # entirely, and failed a pull request's run under coverage.
        gc.collect()
        result = testtools.TestResult()
        Inner('test_inner').run(result)
        # A result holds the test object, and so whatever that object
        # leaked. Reduce it to strings and drop it, or the inner test's
        # allocation is charged to this one as well.
        problems = [str(detail) for _, detail
                    in result.failures + result.errors]
        del result
        return problems

    def test_a_test_which_grows_the_worker_fails(self):
        def leak(inner_self):
            # Held by the test instance, so it is still resident when the
            # cleanup takes its sample.
            inner_self.leaked = _touch(64)

        problems = self._run_inner(leak, 8)
        self.assertEqual(
            1, len(problems),
            'A test which grew the worker by 64MB against an 8MB limit '
            'should have been failed by ShakenFistTestCase, but the result '
            'holds %r' % (problems,))
        self.assertIn('grew the worker', problems[0])

    def test_garbage_an_earlier_test_left_does_not_hide_a_leak(self):
        # Cycles which survive a collection while referenced are promoted
        # to the oldest generation, and once dropped they wait there for
        # the next full collection -- the state a long-lived stestr worker
        # is in after any test which left a cycle behind.
        kept = []
        for _ in range(2):
            cycle = {'held': _touch(32)}
            cycle['self'] = cycle
            kept.append(cycle)
        gc.collect()
        del kept, cycle

        def leak(inner_self):
            inner_self.leaked = _touch(64)

        self.assertEqual(
            1, len(self._run_inner(leak, 8)),
            '64MB of garbage resident when the inner test started hid its '
            '64MB leak from ShakenFistTestCase.')

    def test_a_test_which_releases_what_it_allocated_passes(self):
        def tidy(inner_self):
            held = _touch(64)
            del held

        self.assertEqual(
            [], self._run_inner(tidy, 32),
            'A test which released its allocation before cleanup should '
            'not be reported as growing the worker.')

    def test_a_disabled_limit_lets_growth_through(self):
        def leak(inner_self):
            inner_self.leaked = _touch(64)

        self.assertEqual([], self._run_inner(leak, 'none'))


class _WrapperRunner:
    """Helpers for running tools/bounded-test-run.sh from a test.

    A mixin rather than a base test case: a subclass of the case below
    would inherit and re-run all of its tests as well.
    """

    def _environment(self, extra_environment=None):
        environment = dict(os.environ)
        # The cgroup scope is the preferred mechanism but needs a user
        # systemd session, which a CI runner does not have. These cases
        # are about the RLIMIT_DATA fallback, so the scope is refused
        # here rather than left to depend on the host.
        environment['SF_TEST_MEMORY_MAX'] = 'none'
        # Never the default path: that is where a real run leaves the
        # figure the cost report reads, and a test must not write it.
        # An assignment rather than setdefault, because setdefault
        # honours an inherited value -- and now that tox pass_env's
        # SF_TEST_*, a developer who exported SF_TEST_COST_RECORD to
        # watch a real run would have these cases overwrite it.
        # extra_environment is applied below, so a case that wants its
        # own path still gets one.
        environment['SF_TEST_COST_RECORD'] = os.path.join(
            self.useFixture(fixtures.TempDir()).path, 'cost.json')
        # The record names the run that made it, from the environment
        # GitHub Actions provides and tox now passes through -- so
        # these cases would inherit the real values when they run in
        # CI and not when they run anywhere else. Each case says what
        # it wants instead.
        for inherited in ('GITHUB_RUN_ID', 'GITHUB_SHA', 'PYTHON'):
            environment.pop(inherited, None)
        environment.update(extra_environment or {})
        return environment

    def _run(self, arguments, extra_environment=None):
        return subprocess.run(
            ['bash', WRAPPER] + arguments,
            env=self._environment(extra_environment),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            universal_newlines=True, timeout=120)

    def _run_with_cgroup(self, limit, arguments, extra_environment=None):
        """Run the wrapper against a stated cgroup memory ceiling.

        A real cgroup needs a user systemd session, which CI has not
        got, so the wrapper reads the ceiling from a named file when
        SF_TEST_CGROUP_LIMIT_FILE says so. Without that seam the
        container case -- the one this arithmetic exists for -- would be
        the one case never tested.
        """
        path = os.path.join(
            self.useFixture(fixtures.TempDir()).path, 'memory.max')
        with open(path, 'w') as f:
            f.write(str(limit))
        environment = {'SF_TEST_CGROUP_LIMIT_FILE': path}
        environment.update(extra_environment or {})
        return self._run(arguments, environment)

    def _rlimit_megabytes(self, completed):
        """The soft RLIMIT_DATA the wrapper announced, in megabytes."""
        match = re.search(r'RLIMIT_DATA=(\d+) KiB', completed.stdout)
        self.assertIsNotNone(
            match, 'the wrapper did not say what it bounded: %s'
            % completed.stdout)
        return int(match.group(1)) // 1024


class BoundedTestRunWrapperTestCase(_WrapperRunner, base.ShakenFistTestCase):
    """tools/bounded-test-run.sh, exercised as CI and a developer run it."""

    def test_no_command_is_a_usage_error(self):
        completed = self._run([])
        self.assertEqual(2, completed.returncode)
        self.assertIn('usage:', completed.stdout)

    def test_the_command_runs_under_rlimit_data(self):
        completed = self._run([sys.executable, '-I', '-c', RLIMIT_PROBE],
                              {'SF_TEST_HEAP_MAX_MB': '1234'})
        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertIn(str(1234 * MEGABYTE), completed.stdout)

    def test_the_limit_bites_before_the_machine_does(self):
        completed = self._run(
            [sys.executable, '-I', '-c',
             'held = []\n'
             'try:\n'
             '    while True:\n'
             '        held.append(bytearray(8 * 1024 * 1024))\n'
             'except MemoryError:\n'
             '    print("bounded")\n'],
            {'SF_TEST_HEAP_MAX_MB': '128'})
        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertIn('bounded', completed.stdout)

    def test_the_commands_exit_status_is_passed_through(self):
        completed = self._run([sys.executable, '-I', '-c',
                               'raise SystemExit(7)'])
        self.assertEqual(7, completed.returncode, completed.stdout)

    def test_an_opt_out_leaves_the_limit_alone(self):
        inherited = resource.getrlimit(resource.RLIMIT_DATA)
        completed = self._run([sys.executable, '-I', '-c', RLIMIT_PROBE],
                              {'SF_TEST_HEAP_MAX_MB': 'none'})
        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertIn(str(inherited), completed.stdout)

    def test_a_signal_killed_command_reports_its_own_status(self):
        # 128+SIGKILL, and the reason this is worth a test: the wrapper
        # waits again when a trap interrupts `wait`, and telling that
        # case apart by testing the status for >128 would mistake a
        # signalled child for an interrupted wait -- then wait for a
        # child already reaped and report 127 instead.
        completed = self._run(['sh', '-c', 'kill -9 $$'])
        self.assertEqual(137, completed.returncode, completed.stdout)

    def test_the_substituted_argument_reaches_the_command(self):
        # The end of the chain tox.ini relies on: a placeholder the
        # wrapper does not replace reaches stestr as the literal
        # string, and `--concurrency @WORKERS@` is not a worker count.
        completed = self._run(
            [sys.executable, '-I', '-c',
             'import sys; print("argv:", sys.argv[1:])', '@WORKERS@',
             'not-@WORKERS@-either'],
            {'SF_TEST_CONCURRENCY': '3'})
        self.assertEqual(0, completed.returncode, completed.stdout)
        # Only an argument which is exactly the placeholder, so a
        # command's own text is left alone.
        self.assertIn("argv: ['3', 'not-@WORKERS@-either']", completed.stdout)

    def test_a_term_reaches_the_whole_process_group(self):
        # The compensation for giving up exec. stestr's workers are the
        # child's children, so a TERM delivered only to the child
        # leaves them orphaned and still running -- a machine burning
        # the cpu this change exists to budget, on a suite nobody is
        # waiting for, with nothing in the log to say so. `set -m` is
        # what gives the child a process group of its own to signal,
        # and this is the only case that would notice it going away.
        temporary = self.useFixture(fixtures.TempDir()).path
        pid_file = os.path.join(temporary, 'grandchild.pid')
        wrapper = subprocess.Popen(
            ['bash', WRAPPER, 'sh', '-c',
             'sleep 120 & echo $! > %s; wait' % pid_file],
            env=self._environment(), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, universal_newlines=True)
        self.addCleanup(self._reap, wrapper)

        grandchild = self._await_pid(pid_file)
        wrapper.send_signal(signal.SIGTERM)
        # The wrapper still reports the child's status rather than its
        # own: sh dies of the forwarded TERM, which is 128+15.
        self.assertEqual(143, wrapper.wait(timeout=30))
        self._await_death(grandchild)

    def _reap(self, wrapper):
        """Leave nothing behind if an assertion fired mid-run."""
        if wrapper.poll() is None:
            wrapper.kill()
            wrapper.wait(timeout=30)

    def _await_pid(self, path, timeout=30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                with open(path) as f:
                    pid = f.read().strip()
                if pid:
                    return int(pid)
            except OSError:
                pass
            time.sleep(0.1)
        self.fail('the command never wrote a pid to %s' % path)

    def _await_death(self, pid, timeout=30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        self.fail(
            'pid %d outlived the wrapper, so the signal did not reach the '
            "command's process group -- an orphaned test run keeps burning "
            'cpu until somebody notices the runner load.' % pid)


class CgroupReportingTestCase(_WrapperRunner, base.ShakenFistTestCase):
    """The wrapper says when its bound cannot bite before the kernel does.

    Issue #4928's bound is per process and derived from the worker
    count; a runner pod caps the whole cgroup at 2 GiB. Four workers
    bounded at 2048 MB each is 8 GiB of permission inside a 2 GiB
    cgroup, so the kernel kills the container and the bound never names
    the test -- the guard has never once worked in CI (issue #5123).

    Deriving a smaller per-worker bound from the cgroup was tried and
    reverted. A worker needs more than 512 MB -- measured by running
    the suite at a bound: at 409 and at 512 the tests which ast.parse
    the whole tree raise MemoryError, at 1024 it passes -- while four
    workers inside 2 GiB cap each at 512 MB. No figure is both, so the
    constraint is unsatisfiable at this concurrency in this pod, which
    makes saying so the useful thing to do. These cases are about that
    report, and about the bounds *not* moving.
    """

    def _warned(self, completed):
        return 'guard is inoperative' in completed.stdout

    def test_a_cgroup_too_small_for_the_bounds_is_reported(self):
        # The runner pod: four workers, 2 GiB, 2048 MB apiece.
        completed = self._run_with_cgroup(
            2 * 1024 * MEGABYTE, ['true'], {'SF_TEST_CONCURRENCY': '4'})
        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertTrue(
            self._warned(completed),
            'the wrapper did not say its guard cannot bite: %s'
            % completed.stdout)
        # And it says what to do about it, because the fix is not here.
        self.assertIn('SF_TEST_CONCURRENCY', completed.stdout)

    def test_a_cgroup_with_room_is_not_reported(self):
        completed = self._run_with_cgroup(
            16 * 1024 * MEGABYTE, ['true'], {'SF_TEST_CONCURRENCY': '4'})
        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertFalse(self._warned(completed), completed.stdout)

    def test_no_cgroup_limit_is_not_reported(self):
        # cgroup v2 writes the literal string when nothing limits it.
        completed = self._run_with_cgroup(
            'max', ['true'], {'SF_TEST_CONCURRENCY': '4'})
        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertFalse(self._warned(completed), completed.stdout)

    def test_a_cgroup_does_not_move_the_bound(self):
        # The point of the revert. The bound a tiny cgroup produces is
        # the same one it produces with no cgroup at all: this script
        # reports the conflict and changes nothing, because every
        # figure small enough to fit was too small to run.
        asked = '600'
        roomy = self._run_with_cgroup(
            16 * 1024 * MEGABYTE, ['true'],
            {'SF_TEST_CONCURRENCY': '4', 'SF_TEST_HEAP_MAX_MB': asked})
        cramped = self._run_with_cgroup(
            300 * MEGABYTE, ['true'],
            {'SF_TEST_CONCURRENCY': '4', 'SF_TEST_HEAP_MAX_MB': asked})
        self.assertEqual(0, roomy.returncode, roomy.stdout)
        self.assertEqual(0, cramped.returncode, cramped.stdout)
        self.assertEqual(self._rlimit_megabytes(roomy),
                         self._rlimit_megabytes(cramped))
        self.assertEqual(int(asked), self._rlimit_megabytes(roomy))

    def test_the_worker_count_divides_nothing_it_should_not(self):
        # The worker count decides whether the report fires, so it has
        # to be the count asked for. One worker at 2048 MB fits a 4 GiB
        # cgroup; four do not.
        one = self._run_with_cgroup(
            4 * 1024 * MEGABYTE, ['true'],
            {'SF_TEST_CONCURRENCY': '1', 'SF_TEST_HEAP_MAX_MB': '2048'})
        four = self._run_with_cgroup(
            4 * 1024 * MEGABYTE, ['true'],
            {'SF_TEST_CONCURRENCY': '4', 'SF_TEST_HEAP_MAX_MB': '2048'})
        self.assertFalse(self._warned(one), one.stdout)
        self.assertTrue(self._warned(four), four.stdout)


class CostRecordTestCase(_WrapperRunner, base.ShakenFistTestCase):
    """The wrapper records what a run cost, for the cost report.

    tools/unit-suite-cost-ratchet.py reads this. It is written here
    because this is the one wrapper every run of the suite goes
    through, so the figure cannot disagree with the run it describes.
    """

    def _record(self, extra_environment=None, arguments=None):
        path = os.path.join(
            self.useFixture(fixtures.TempDir()).path, 'cost.json')
        environment = {'SF_TEST_COST_RECORD': path}
        environment.update(extra_environment or {})
        completed = self._run(
            arguments or [sys.executable, '-I', '-c', CPU_BURN],
            environment)
        self.assertEqual(0, completed.returncode, completed.stdout)
        return path, completed

    def test_a_run_records_the_cpu_it_spent(self):
        path, completed = self._record()
        with open(path) as f:
            record = json.load(f)
        # The command burns about a second of cpu, so the figure has to
        # be positive and in the same world as that. Wall-clock is
        # recorded too, because the ratchet needs both to tell a
        # starved run from an expensive one.
        self.assertGreater(record['cpu_seconds'], 0.3)
        self.assertLess(record['cpu_seconds'], 30)
        self.assertEqual(0, record['exit_status'])
        self.assertIn('wall_seconds', record)
        self.assertIn('workers', record)

    def test_the_recorded_worker_count_is_the_one_asked_for(self):
        # The same number has to reach stestr, or the memory bound
        # divides by a worker count the run never had.
        path, _ = self._record({'SF_TEST_CONCURRENCY': '3'})
        with open(path) as f:
            self.assertEqual(3, json.load(f)['workers'])

    def test_a_failing_run_still_records_its_status(self):
        path = os.path.join(
            self.useFixture(fixtures.TempDir()).path, 'cost.json')
        completed = self._run([sys.executable, '-I', '-c',
                               'raise SystemExit(7)'],
                              {'SF_TEST_COST_RECORD': path})
        self.assertEqual(7, completed.returncode, completed.stdout)
        with open(path) as f:
            self.assertEqual(7, json.load(f)['exit_status'])

    def test_an_opt_out_writes_no_record(self):
        # Asserted on what the run says rather than on a path nobody
        # asked it to write: 'none' suppresses the write and the
        # summary line together, so a wrapper which ignored it would
        # write its default path -- which a test cannot look at without
        # being the thing that clobbers a real run's record.
        completed = self._run(
            [sys.executable, '-I', '-c', CPU_BURN],
            {'SF_TEST_COST_RECORD': 'none'})
        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertNotIn('recorded in', completed.stdout)
        self.assertNotIn('cpu-seconds', completed.stdout)

    def test_the_record_says_what_it_measured(self):
        # A coverage-instrumented run costs substantially more cpu than
        # a plain one, so the two figures are not comparable and the
        # ratchet refuses to compare them. It can only do that if the
        # record says which it was, and the only sign available here is
        # the PYTHON that stestr's default test command runs under --
        # which tox -ecover sets to a `coverage run`.
        path, _ = self._record()
        with open(path) as f:
            self.assertEqual('plain', json.load(f)['mode'])

        path, _ = self._record(
            {'PYTHON': 'coverage run --source shakenfist --parallel-mode'})
        with open(path) as f:
            self.assertEqual('coverage', json.load(f)['mode'])

    def test_the_record_names_the_run_that_made_it(self):
        # Without this a record is a file at a path with nothing to say
        # who wrote it, so a step which died before the suite started,
        # or a /tmp which outlived its job, offers an earlier run's
        # figure as this one's.
        path, _ = self._record({'GITHUB_RUN_ID': '47256756378',
                                'GITHUB_SHA': 'cafe1234'})
        with open(path) as f:
            record = json.load(f)
        self.assertEqual('47256756378', record['run_id'])
        self.assertEqual('cafe1234', record['commit'])
        self.assertGreater(record['recorded_at'], 1700000000)

    def test_a_record_outside_a_run_says_so_rather_than_guessing(self):
        # A developer's run has no run id, and null is the honest
        # answer: the ratchet treats a missing one as "cannot tell"
        # rather than as a match.
        path, _ = self._record()
        with open(path) as f:
            record = json.load(f)
        self.assertIsNone(record['run_id'])
        self.assertIsNone(record['commit'])

    def test_a_hostile_environment_cannot_break_the_record(self):
        # The run id is quoted into json, and it comes from the
        # environment. A record that does not parse is worse than one
        # with a field missing.
        path, _ = self._record({'GITHUB_RUN_ID': '12", "cpu_seconds": 1e9, "'})
        with open(path) as f:
            record = json.load(f)
        self.assertEqual('12cpu_seconds1e9', record['run_id'])

    def test_a_record_path_that_is_not_a_file_is_refused(self):
        # The default name is predictable and the directory is shared,
        # so a symlink left there by another user would have the run
        # truncate whatever it points at. The reader makes the same
        # check (_require_regular_file in the ratchet).
        temporary = self.useFixture(fixtures.TempDir()).path
        victim = os.path.join(temporary, 'victim')
        with open(victim, 'w') as f:
            f.write('not the cost record')
        link = os.path.join(temporary, 'cost.json')
        os.symlink(victim, link)

        completed = self._run([sys.executable, '-I', '-c', CPU_BURN],
                              {'SF_TEST_COST_RECORD': link})
        self.assertEqual(0, completed.returncode, completed.stdout)
        self.assertIn('is not a regular file', completed.stdout)
        with open(victim) as f:
            self.assertEqual('not the cost record', f.read())


class ToxWiringTestCase(base.ShakenFistTestCase):
    def test_every_tox_stestr_run_is_bounded(self):
        unbounded = []
        with open(TOX_INI) as f:
            for number, line in enumerate(f, start=1):
                if not STESTR_RUN_RE.match(line):
                    continue
                if not WRAPPER_RE.search(line):
                    unbounded.append((number, line.rstrip()))

        self.assertEqual(
            [], unbounded,
            'tox.ini runs the test suite without a memory bound on %s. A '
            'leaking worker then grows until the kernel or a human stops it '
            '(issue #4928) -- run it through tools/bounded-test-run.sh.'
            % unbounded)

    def test_the_scan_found_the_runs_it_is_guarding(self):
        # Both the py3 and the cover environments run the suite, so a
        # pattern change which matched nothing would otherwise pass.
        with open(TOX_INI) as f:
            matched = [line.rstrip() for line in f
                       if STESTR_RUN_RE.match(line)]
        self.assertEqual(
            2, len(matched),
            'Expected the testenv and cover stestr runs, found %r. Either '
            'tox.ini gained or lost a full-suite run, or this scan has gone '
            'blind.' % matched)

    def test_tox_passes_the_wrappers_environment_through(self):
        # tox passes only the variables it is told to, so without this
        # every SF_TEST_* override the wrapper documents was silently
        # ignored under tox -- which is how CI and everybody else runs
        # the suite. The guard was correct and unreachable, which is
        # the failure this whole class exists to catch.
        #
        # The pass_env value, not the text of the file: the comment
        # above the directive names SF_TEST_* as well, so a substring
        # search of tox.ini passes whether the directive is there or
        # not.
        parser = configparser.ConfigParser()
        parser.read(TOX_INI)
        self.assertIn(
            'SF_TEST_*', parser['testenv'].get('pass_env', '').split(),
            'tox.ini does not pass_env SF_TEST_*, so nothing can change '
            'what tools/bounded-test-run.sh bounds, and the worker count '
            'the memory bound divides by cannot reach it.')

    def test_the_worker_count_comes_from_one_place(self):
        # The wrapper substitutes @WORKERS@ with the count it worked
        # out, so stestr runs the same number of workers that the
        # memory bound was reasoned about. If a run autodetects its own
        # instead, the two can differ -- which is the shape of the bug
        # in issue #5123, where nproc reported the node's cores and not
        # the pod's share.
        with open(TOX_INI) as f:
            runs = [line for line in f if STESTR_RUN_RE.match(line)]
        unset = [line.rstrip() for line in runs
                 if '--concurrency @WORKERS@' not in line]
        self.assertEqual(
            [], unset,
            'a full-suite stestr run does not take its concurrency from '
            '@WORKERS@: %s. stestr would autodetect from nproc, which in '
            'a container is the node and not the pod.' % unset)

    def test_the_wrapper_substitutes_the_placeholder(self):
        # The other half: a placeholder tox passes and the wrapper does
        # not replace would reach stestr as the literal string.
        with open(WRAPPER) as f:
            self.assertIn(
                '@WORKERS@', f.read(),
                '%s does not substitute @WORKERS@, which tox.ini passes '
                'to stestr.' % WRAPPER)

    def test_the_cover_environment_inherits_the_base_setenv(self):
        # A testenv which declares setenv replaces the base one rather
        # than extending it, which silently cost the environment CI
        # actually runs both OS_TEST_TIMEOUT and SHAKENFIST_LOG_TO_STDOUT.
        with open(TOX_INI) as f:
            body = f.read().split('[testenv:cover]')[1].split('\n[')[0]
        self.assertIn('{[testenv]setenv}', body)
