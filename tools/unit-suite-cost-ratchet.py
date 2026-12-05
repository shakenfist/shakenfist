#!/usr/bin/env -S python3 -I

"""Stop the unit suite's cost from eating its CI budget silently.

Issue #5123: the "Run python3 unit tests and gather coverage data" step
timed out nine times in thirty-six runs with no failing test, because
the suite had grown to about 8.5 minutes against a 10 minute budget and
the k3s-static runner pool is contended enough to add half again to
that. Nothing was watching the margin, so the first sign that it had
gone was a red X on a pull request that had not caused it.

This watches the margin. It is the same shape as
tools/source-size-ratchet.py: a baseline in the tree, and a pull
request that costs more than the baseline has to say so in a one-line
edit a reviewer cannot scroll past.

**Cpu-seconds, not wall-clock.** This is the whole reason the tool can
exist, so be careful not to confuse the two figures.

Summing what stestr prints for each test gives *wall* time, and wall
time for this suite is not a property of the suite. The same 5951 tests
summed to 1532 seconds in a run that passed and 2323 in a run that
timed out -- 1.52x apart for identical work -- because the runner pod
sizes its worker pool from the node's core count while being guaranteed
one cpu, so the tests spent that extra time waiting for a core rather
than using one. A ratchet on that number would fire on whichever pull
request happened to run beside a busy neighbour: it would be the flake
it was written to prevent.

Cpu-seconds (user+sys) are what the work actually costs, because
starvation delays cycles without spending more of them. That is the
number this tool ratchets.

It is not immune, though: measured on one machine, idle against 24
spinners, a 3.27x wall-clock slowdown still moved the cpu figure by
26% (1288.9 to 1621.7 cpu-seconds). So rather than widen the tolerance
until it catches nothing, the tool works out whether the run it is
reading was starved at all -- the wall-clock it had against the
wall-clock a core per worker would have given it -- and says the
comparison is meaningless when it was. See STARVATION_LIMIT.

What is measured. tools/bounded-test-run.sh already wraps every run of
the suite, so it is where the measurement is taken: it records the
user+sys cpu time of the test run's children, the wall time, and the
worker count, as json. This tool only reads that record -- it never
runs the suite itself, so `--check` costs nothing and cannot disagree
with the run it is reporting on.

Two things the record carries are about trusting it rather than reading
it, and both are failures this tool refuses to paper over:

* **mode.** 'coverage' for an instrumented run (tox -ecover, which is
  what CI runs) and 'plain' for one that is not. Instrumenting every
  test costs substantially more cpu, so the two are different
  measurements and comparing them would report a regression or conceal
  one. A baseline is only compared with a record of its own mode.
* **run_id.** A record is a file at a fixed path with no owner, so a
  run that died before the suite started, or a /tmp that outlived the
  job which wrote it, leaves a plausible-looking record of somebody
  else's work. Where GITHUB_RUN_ID says which run this is, the record
  has to agree with it.
* **exit_status.** A timed-out step records the cost it had reached,
  which is worth printing and is not what the suite costs: it is what
  the part of it that ran cost, so it is always low. Comparing it would
  report a killed run as cheaper than the baseline, and banking it
  would ratchet the baseline down to a fraction of the real figure.

Why it does not fail the build. A tool that reddens a pull request for
a number it measured on a contended shared runner is the problem this
whole change is about, so --check reports and exits 0. What stops
silent growth is that the report is in the log of the job that grew it,
next to the headroom it has left, and that --update's baseline edit
lands in the diff. Pass --strict for an exit code, which is for a
scheduled job on a quiet runner, not for the pull request path.

Modes:

  --check    Read the record, compare it with the baseline, print the
             cost and the headroom against the step's budget. Exit 0
             unless --strict.
  --update   Rewrite the baseline from the record. The edit is the
             point: it goes in the pull request that spent the cost.
  --init     Write a baseline where there is none.

Neither --update nor --init will bank a figure from a run that was
starved or that did not finish, nor from a record that cannot say
whether either happened, because a baseline nobody measured conceals
real growth for good and does it silently. "Cannot tell" is
deliberately on that list rather than treated as "fine": a record whose
exit_status, worker count or wall-clock is missing is exactly the case
where the record is the thing that went wrong. --force says you know
why this one is right.

Exit status: 0 clean (or a regression without --strict), 1 a
regression under --strict, 2 the tool could not do its job -- a
missing, stale, malformed or incomparable record or baseline, which
under --strict includes a baseline nobody has seeded yet. A tool
failure is never reported as a cost regression.
"""

import argparse
import json
import os
import stat
import sys
import tempfile
import time


#: What SF_TEST_COST_RECORD means when it says "do not record".
#: tools/bounded-test-run.sh writes no record for this value, so it is
#: not a path and must not be stat'ed as one -- the two halves of the
#: seam have to agree about the sentinel or this tool reports "no cost
#: record at none", which is true and tells a reader nothing.
RECORD_DISABLED = 'none'


def default_record(environment=None):
    """Where tools/bounded-test-run.sh leaves its record.

    This has to be the same expression the wrapper uses for its own
    default: a reader looking in the wrong place reports "no record"
    for a run that made one. A test pins that the two agree. The uid is
    in the name because the directory is shared, so the name is
    otherwise another user's to squat; see the wrapper.
    SF_TEST_COST_RECORD overrides it, which is how a developer points
    the tool at a run they kept and how CI names one path for both of
    its steps.
    """
    environment = os.environ if environment is None else environment
    return environment.get('SF_TEST_COST_RECORD') or os.path.join(
        environment.get('TMPDIR') or '/tmp',
        'sf-unit-suite-cost-%d.json' % os.getuid())


#: The record this invocation reads unless --record says otherwise.
DEFAULT_RECORD = default_record()

#: The baseline, one json object, in the tree. Beside this file rather
#: than relative to the current directory: the whole enforcement
#: mechanism is that --update's edit lands in the diff, and a relative
#: path run from a subdirectory writes a stray baseline that does not.
BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        'unit-suite-cost-baseline.json')

#: What a run has to have been measuring for its figure to be
#: comparable. tools/bounded-test-run.sh records which it was.
MODES = ('coverage', 'plain')

#: The mode CI measures, and therefore the only mode a baseline in the
#: tree is useful in. tox -ecover is the environment the "Run python3
#: unit tests and gather coverage data" step runs.
CI_MODE = 'coverage'

#: How much more than the baseline is not worth a comment, for a run
#: that was not starved. Measured: the same suite run twice on one
#: machine, once idle and once against 24 spinners, cost 1288.9 and
#: 1621.7 cpu-seconds -- so even a 3.3x wall-clock slowdown moves the
#: cpu figure by 26%, through cache and scheduler effects. 10% is
#: therefore only meaningful once starvation has been ruled out, which
#: is what STARVATION_LIMIT below is for; it is narrow enough to catch
#: the creep that took this step from 6 minutes to 8.5.
TOLERANCE = 0.10

#: How far a run may be starved before its cpu figure is not worth
#: comparing. The ratio is the run's wall-clock against the wall-clock
#: it would have had with the cores it assumed
#: (cpu_seconds / workers). Measured on the two runs above: 1.05 idle
#: and 2.74 starved. 1.3 sits well clear of a healthy run and well
#: below a starved one.
#:
#: This is the difference between an instrument and a second source of
#: flakes. A cpu figure from a starved run is inflated by up to about a
#: quarter, so comparing it with a baseline from a quiet runner invents
#: a regression -- which is exactly the failure mode this whole change
#: exists to remove.
STARVATION_LIMIT = 1.3

#: The step's budget in tools, so the headroom report means something.
#: Keep in step with timeout-minutes on the "Run python3 unit tests"
#: step in .github/workflows/functional-tests.yml.
BUDGET_SECONDS = 25 * 60

#: The cores a runner pod can actually count on when the pool is busy,
#: which is what the headroom report projects against -- a margin that
#: only exists on an idle runner is not a margin, and that was the
#: state this tool was written in.
#:
#: 33fl packs k3s_ci_runners_per_worker (3) pods onto a
#: k3s_ci_worker_cpus (4) vcpu node, so a pod sharing with two busy
#: neighbours gets about 4/3 of a core however many workers it started.
#: This is the same arithmetic that sized the step's budget; keep the
#: two together.
WORST_CASE_CORES = 4.0 / 3.0


class ToolFailure(Exception):
    """The tool could not do its job. Never a cost regression."""


def _require_regular_file(path):
    """Refuse anything but a real file, as the tree is pull request content."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(mode):
        raise ToolFailure(
            '%s is not a regular file; refusing to read or write it' % path)
    return True


def _read_json(path, what):
    if not _require_regular_file(path):
        raise ToolFailure('no %s at %s' % (what, path))
    try:
        with open(path, encoding='utf-8') as f:
            value = json.load(f)
    except (OSError, ValueError) as e:
        raise ToolFailure('could not read the %s at %s: %s' % (what, path, e))
    if not isinstance(value, dict):
        raise ToolFailure('the %s at %s is not a json object' % (what, path))
    return value


def _cost(record, what):
    """The cpu-seconds in a record, checked."""
    value = record.get('cpu_seconds')
    if not isinstance(value, (int, float)) or value <= 0:
        raise ToolFailure(
            'the %s has no usable cpu_seconds (got %r)' % (what, value))
    return float(value)


def _mode(record, what):
    """What the run was measuring: 'coverage' or 'plain'.

    A figure from an instrumented run is not comparable with one from a
    plain run, so a record which does not say which it was cannot be
    compared with anything. Only an old wrapper writes one.
    """
    value = record.get('mode')
    if value not in MODES:
        raise ToolFailure(
            'the %s does not say what it measured (mode %r, expected one of '
            '%s); it was written by a tools/bounded-test-run.sh that did not '
            'record it, so re-run the suite to make a record this tool can '
            'use' % (what, value, ', '.join(MODES)))
    return value


def _require_this_runs_record(record):
    """Refuse a record left behind by some other run.

    The record is a file at a path, with nothing in the filesystem to
    say which run wrote it: a step that died before the suite started,
    or a /tmp that outlived the job, leaves a perfectly readable record
    of work this invocation did not do. Where the environment says
    which run this is, the record has to agree -- including by having a
    run id at all, because a record without one in CI means
    GITHUB_RUN_ID never reached the wrapper (tox.ini has to pass_env
    it) and this check is quietly doing nothing.
    """
    run_id = os.environ.get('GITHUB_RUN_ID')
    if not run_id:
        return
    recorded = record.get('run_id')
    if recorded == run_id:
        return
    if recorded:
        raise ToolFailure(
            'the cost record is from run %s and this is run %s, so it is not '
            'this run\'s cost; it was left behind by an earlier job'
            % (recorded, run_id))
    raise ToolFailure(
        'the cost record carries no run id while GITHUB_RUN_ID is set, so '
        'nothing can tell it apart from a record an earlier job left behind. '
        'GITHUB_RUN_ID has to reach tools/bounded-test-run.sh, which under '
        'tox means tox.ini has to pass_env it')


def _unfinished(record):
    """Whether the run this records stopped before the suite did.

    The step that matters most is the one that timed out, and the
    wrapper records that run's cost on its way out -- which is wanted,
    because the cost a timed-out run had reached is worth seeing. It is
    not a figure for the *suite*, though: it is the part of the suite
    that got to run, so it is always too low. Comparing it would call a
    killed run cheaper than the baseline, and banking it would ratchet
    the baseline down to a fraction of the real cost.

    None when the record cannot say.
    """
    status = record.get('exit_status')
    if not isinstance(status, int):
        return None
    return status != 0


def _write_baseline(record, path, force=False):
    """Write the baseline through a temporary file renamed into place."""
    unfinished = _unfinished(record)
    if not force and unfinished is None:
        # "Cannot tell" is not "finished". Banking a record whose
        # exit_status is missing or malformed would silently bank a
        # killed run's figure whenever the field is the thing that went
        # wrong, which is the same silent skip the mode check above
        # refuses.
        raise ToolFailure(
            'this record does not say whether the run finished (exit_status '
            '%r), so nothing here can tell a complete run from one that was '
            'killed part way -- and a killed run\'s figure is a fraction of '
            'what the suite costs. Re-run the suite to make a record this '
            'tool can trust, or pass --force if you know why this figure is '
            'the right one.' % record.get('exit_status'))
    if not force and unfinished:
        raise ToolFailure(
            'this run exited %r, so it did not finish the suite and its %.1f '
            'cpu-seconds are a fraction of what the suite costs. Banking them '
            'would ratchet the baseline down to a run that was killed. Take '
            'the measurement from a run that passed, or pass --force if you '
            'know why this figure is the right one.'
            % (record.get('exit_status'), _cost(record, 'record')))
    starvation = _starvation(record)
    if not force and starvation is None:
        # The same "cannot tell" as exit_status above, and the same
        # answer. _starvation needs workers and wall_seconds, so None
        # means the record is missing one of them -- and a figure whose
        # starvation nobody can assess is exactly the figure that must
        # not become the baseline every later run is judged against.
        raise ToolFailure(
            'this record does not carry the worker count and wall-clock '
            'that say whether the run was starved (workers %r, wall_seconds '
            '%r), so nothing here can tell its %.1f cpu-seconds from a '
            'figure a quarter inflated by contention. Re-run the suite to '
            'make a record this tool can trust, or pass --force if you know '
            'why this figure is the right one.'
            % (record.get('workers'), record.get('wall_seconds'),
               _cost(record, 'record')))
    if not force and starvation > STARVATION_LIMIT:
        # A starved run's cpu figure is inflated by up to about a
        # quarter, so banking one hides that much real growth for good
        # -- and silently, because every later comparison then has a
        # baseline nobody measured. The regression path already
        # declines to read such a run; so does this one.
        raise ToolFailure(
            'this run was starved (%.2fx, limit %.1f), so its %.1f '
            'cpu-seconds are inflated and banking them would conceal real '
            'growth. Take the measurement on a quiet runner, or pass --force '
            'if you know why this figure is the right one.'
            % (starvation, STARVATION_LIMIT, _cost(record, 'record')))
    baseline = {
        'cpu_seconds': round(_cost(record, 'record'), 1),
        'mode': _mode(record, 'record'),
        'note': ('Cpu-seconds (user+sys) of one run of the unit suite, as '
                 'recorded by tools/bounded-test-run.sh. Wall-clock is '
                 'deliberately not the measure here; see '
                 'tools/unit-suite-cost-ratchet.py and issue #5123. The mode '
                 'says whether the run was coverage-instrumented, because a '
                 'figure is only comparable with another of the same mode.'),
    }
    # mkstemp rather than path + '.tmp', for the same reason
    # _require_regular_file guards the baseline itself: the tree is pull
    # request content, and a symlink committed at
    # unit-suite-cost-baseline.json.tmp would have open(..., 'w') follow
    # it and os.replace then move the symlink onto the baseline path.
    # mkstemp creates the file itself with O_EXCL, so there is nothing
    # to follow. This is what tools/source-size-ratchet.py's
    # write_baseline already does, and this tool is deliberately the
    # same shape as that one; the two should not differ here.
    directory = os.path.dirname(os.path.abspath(path))
    handle, tmp = tempfile.mkstemp(
        dir=directory, prefix='.' + os.path.basename(path) + '.')
    try:
        # mkstemp creates the file 0600; give it what open() would.
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, 0o666 & ~umask)
        with os.fdopen(handle, 'w', encoding='utf-8') as f:
            json.dump(baseline, f, indent=2, sort_keys=True)
            f.write('\n')
        os.replace(tmp, path)
    except BaseException:
        # Leaving the temporary file behind would be litter in the tree
        # that a reviewer then has to wonder about.
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return baseline


def _starvation(record):
    """How far this run was denied the cores it assumed it had.

    The run's wall-clock against the wall-clock it would have had if
    its workers had each owned a core. 1.0 means it did; higher means
    it spent that multiple of its time waiting, and its cpu figure is
    inflated accordingly. None when the record cannot say.
    """
    cost = _cost(record, 'record')
    workers = record.get('workers')
    wall = record.get('wall_seconds')
    if not isinstance(workers, int) or workers <= 0:
        return None
    if not isinstance(wall, (int, float)) or wall <= 0:
        return None
    unstarved = cost / workers
    if unstarved <= 0:
        return None
    return wall / unstarved


def _report(record):
    """Say what the run cost and what the budget has left."""
    cost = _cost(record, 'record')
    workers = record.get('workers')
    wall = record.get('wall_seconds')

    print('Unit suite cost: %.1f cpu-seconds (mode %s)'
          % (cost, record.get('mode', 'unrecorded')))
    if isinstance(wall, (int, float)) and wall > 0:
        print('  wall-clock this run: %.1fs across %s worker(s)'
              % (wall, workers if workers else '?'))

    # Which run this is a record of, so a reader of a log can see for
    # themselves that it is the run above and not a leftover.
    recorded_at = record.get('recorded_at')
    if isinstance(recorded_at, (int, float)) and recorded_at > 0:
        print('  recorded %.0fs ago%s'
              % (max(0.0, time.time() - recorded_at),
                 '' if not record.get('run_id')
                 else ', by run %s' % record['run_id']))

    if _unfinished(record):
        print('  this run exited %r, so this is what the suite had cost when '
              'it stopped' % record.get('exit_status'))

    starvation = _starvation(record)
    if starvation is not None:
        print('  starvation: %.2fx (1.0 means the workers owned a core '
              'each; over %.1f and the cpu figure is inflated)'
              % (starvation, STARVATION_LIMIT))

    # What the step would take on a runner that owns the cores it
    # thinks it has, and on one that does not. Both are a floor rather
    # than an estimate: they assume the work splits evenly across the
    # workers, and it does not. stestr deals a suite it has no
    # durations for round robin, which on one measured run left the
    # slowest worker 55 seconds (11%) above an even split -- see
    # docs/developer_guide/ci.md on balancing.
    if isinstance(workers, int) and workers > 0:
        ideal = cost / workers
        contended = cost / min(float(workers), WORST_CASE_CORES)
        print('  projected: %.0fs with %d cores to itself, %.0fs on ~%.2f '
              'cores when the pool is busy'
              % (ideal, workers, contended, WORST_CASE_CORES))
        margin = BUDGET_SECONDS - contended
        print('  budget %ds, so %.0fs of headroom in the worst case (%s)'
              % (BUDGET_SECONDS, margin,
                 'comfortable' if margin > 0.10 * BUDGET_SECONDS
                 else 'THIN -- this is how issue #5123 happened'))
    return cost


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Ratchet the cpu cost of the unit suite.')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true',
                      help='compare the record with the baseline and report')
    mode.add_argument('--update', action='store_true',
                      help='rewrite the baseline from the record')
    mode.add_argument('--init', action='store_true',
                      help='write a baseline where there is none')
    parser.add_argument('--record', default=DEFAULT_RECORD,
                        help='the record to read (default: %(default)s)')
    parser.add_argument('--baseline', default=BASELINE,
                        help='the baseline to compare against')
    parser.add_argument('--strict', action='store_true',
                        help='exit 1 on a regression; for a scheduled job on '
                             'a quiet runner, not for the pull request path')
    parser.add_argument('--force', action='store_true',
                        help='with --init or --update: bank a figure from a '
                             'run that was starved or did not finish')
    args = parser.parse_args(argv)

    try:
        if args.record == RECORD_DISABLED:
            # tools/bounded-test-run.sh reads this value as "write no
            # record", so there is no file here and nothing to stat.
            # Saying so beats reporting "no cost record at none", which
            # is honest and leaves a reader hunting for a file called
            # none. Only --check is satisfied by it: an --init or
            # --update that banked nothing and exited 0 would be the
            # silent skip this tool is otherwise careful about.
            if args.check:
                print('Cost recording is disabled '
                      '(SF_TEST_COST_RECORD=%s), so this run wrote no '
                      'record and there is nothing to report.'
                      % RECORD_DISABLED)
                return 0
            raise ToolFailure(
                'cost recording is disabled (SF_TEST_COST_RECORD=%s), so '
                'there is no figure to bank. Re-run the suite with it unset, '
                'or point --record at a record you kept.' % RECORD_DISABLED)

        record = _read_json(args.record, 'cost record')
        cost = _report(record)
        # After the report, not before: what a run cost is worth
        # printing even when it turns out not to be this run's, or not
        # to be comparable with the baseline.
        _require_this_runs_record(record)

        if args.init:
            if _require_regular_file(args.baseline):
                raise ToolFailure(
                    '%s already exists; --update rewrites it'
                    % args.baseline)
            written = _write_baseline(record, args.baseline, args.force)
            print('Wrote %s at %.1f cpu-seconds (mode %s).'
                  % (args.baseline, written['cpu_seconds'], written['mode']))
            if written['mode'] != CI_MODE:
                print('Note: CI measures mode %s (tox -ecover), so a baseline '
                      'in mode %s will not be compared with it. Seed it from '
                      'a %s run.' % (CI_MODE, written['mode'], CI_MODE))
            return 0

        if args.update:
            written = _write_baseline(record, args.baseline, args.force)
            print('Set %s to %.1f cpu-seconds (mode %s). Commit it with the '
                  'change that spent them.'
                  % (args.baseline, written['cpu_seconds'], written['mode']))
            return 0

        if not _require_regular_file(args.baseline):
            # No baseline yet is the normal state when this tool is
            # first deployed, and the cost of a run is worth printing
            # even then. On the pull request path it is not a failure:
            # the figure has to come from a real run on the pool before
            # anybody can ratchet against it, which is issue #5203.
            # Under --strict it is, and exit 2 rather than 1 -- a
            # scheduled job has to be able to tell "nobody has seeded
            # this" from "the suite grew".
            print('')
            print('No baseline at %s yet, so there is nothing to compare.'
                  % args.baseline)
            print('Seed it from a %s run on the runner pool this step uses '
                  '(issue #5203):' % CI_MODE)
            print('    python3 -I %s --init' % os.path.basename(__file__))
            if args.strict:
                raise ToolFailure('no baseline at %s to compare against'
                                  % args.baseline)
            return 0

        baseline = _read_json(args.baseline, 'baseline')
        was = _cost(baseline, 'baseline')
        # Only against a figure of its own kind. An instrumented run
        # costs substantially more cpu than a plain one, so comparing
        # the two reports a regression that is not there or conceals
        # one that is -- the false-positive class this tool exists to
        # remove.
        baseline_mode = _mode(baseline, 'baseline')
        record_mode = _mode(record, 'record')
        if baseline_mode != record_mode:
            raise ToolFailure(
                'this run measured mode %s and the baseline at %s is mode %s, '
                'so the two are not comparable. CI measures %s (tox -ecover); '
                'take the measurement the same way, or reseed the baseline '
                'from a %s run.'
                % (record_mode, args.baseline, baseline_mode, CI_MODE,
                   CI_MODE))
        allowed = was * (1.0 + TOLERANCE)
        change = (cost - was) / was

        print('Baseline: %.1f cpu-seconds (%+.1f%% this run, %.0f%% tolerance)'
              % (was, 100.0 * change, 100.0 * TOLERANCE))

        if _unfinished(record):
            # The timed-out step is exactly when the figure is worth
            # printing and exactly when it must not be compared: a run
            # that stopped early is cheap by definition, so the
            # comparison would say the suite got faster and offer to
            # bank the cost of the part of it that ran.
            print('')
            print('But this run exited %r, so it did not finish the suite '
                  'and this is a' % record.get('exit_status'))
            print('fraction of its cost, not a smaller one. Nothing to '
                  'compare; fix the run first.')
            return 0

        if cost <= allowed:
            if cost < was:
                print('Cheaper than the baseline. Run --update to bank it.')
            return 0

        starvation = _starvation(record)
        starved = starvation is not None and starvation > STARVATION_LIMIT

        print('')
        print('The unit suite now costs %.1f cpu-seconds against a baseline '
              'of %.1f (%+.1f%%).' % (cost, was, 100.0 * change))

        if starved:
            # Not a regression that can be acted on: a starved run's cpu
            # figure is inflated by up to about a quarter, so this
            # comparison is measuring the runner and not the suite.
            print('')
            print('But this run was starved (%.2fx), so that figure is '
                  'inflated and the comparison' % starvation)
            print('says nothing about the suite. Ignore it, or re-read it '
                  'from a quiet runner.')
            return 0

        print('This is the growth that eats the budget of the step. '
              'Either make it cheaper, or run')
        print('    python3 -I %s --update' % os.path.basename(__file__))
        print('and commit %s, so the cost is a line in the diff.'
              % args.baseline)
        return 1 if args.strict else 0

    except ToolFailure as e:
        # Flushed first, or a CI log shows the complaint above the
        # report it is about: stdout is block-buffered into a file and
        # stderr is not.
        sys.stdout.flush()
        print('unit-suite-cost-ratchet: %s' % e, file=sys.stderr)
        if args.check and not args.strict:
            # --check runs next to the suite in the pull request path,
            # where this tool's own exit code must never be the reason
            # a pull request is red. A run that timed out leaves no
            # record, which is the commonest way to arrive here, and it
            # already has a failure of its own to report.
            print('unit-suite-cost-ratchet: reporting only, so not failing '
                  'the job', file=sys.stderr)
            return 0
        return 2


if __name__ == '__main__':
    sys.exit(main())
