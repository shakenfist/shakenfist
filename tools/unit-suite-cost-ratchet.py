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

Exit status: 0 clean (or a regression without --strict), 1 a
regression under --strict, 2 the tool could not do its job -- a missing
or malformed record or baseline. A tool failure is never reported as a
cost regression.
"""

import argparse
import json
import os
import stat
import sys

#: Where tools/bounded-test-run.sh leaves its record. Overridable so a
#: developer can point the tool at a run they kept; the default is the
#: one the CI step just wrote.
DEFAULT_RECORD = os.environ.get(
    'SF_TEST_COST_RECORD', '/tmp/sf-unit-suite-cost.json')

#: The baseline, one json object, in the tree.
BASELINE = 'tools/unit-suite-cost-baseline.json'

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


def _write_baseline(record, path):
    """Write the baseline through a temporary file renamed into place."""
    baseline = {
        'cpu_seconds': round(_cost(record, 'record'), 1),
        'note': ('Cpu-seconds (user+sys) of one run of the unit suite, as '
                 'recorded by tools/bounded-test-run.sh. Wall-clock is '
                 'deliberately not the measure here; see '
                 'tools/unit-suite-cost-ratchet.py and issue #5123.'),
    }
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(baseline, f, indent=2, sort_keys=True)
        f.write('\n')
    os.replace(tmp, path)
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

    print('Unit suite cost: %.1f cpu-seconds' % cost)
    if isinstance(wall, (int, float)) and wall > 0:
        print('  wall-clock this run: %.1fs across %s worker(s)'
              % (wall, workers if workers else '?'))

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
    args = parser.parse_args(argv)

    try:
        record = _read_json(args.record, 'cost record')
        cost = _report(record)

        if args.init:
            if _require_regular_file(args.baseline):
                raise ToolFailure(
                    '%s already exists; --update rewrites it'
                    % args.baseline)
            written = _write_baseline(record, args.baseline)
            print('Wrote %s at %.1f cpu-seconds.'
                  % (args.baseline, written['cpu_seconds']))
            return 0

        if args.update:
            written = _write_baseline(record, args.baseline)
            print('Set %s to %.1f cpu-seconds. Commit it with the change that '
                  'spent them.' % (args.baseline, written['cpu_seconds']))
            return 0

        if not _require_regular_file(args.baseline):
            # No baseline yet is the normal state when this tool is
            # first deployed, and the cost of a run is worth printing
            # even then. It is not a failure: the figure has to come
            # from a real run on the pool before anybody can ratchet
            # against it, which is a --init in a later pull request.
            print('')
            print('No baseline at %s yet, so there is nothing to compare.'
                  % args.baseline)
            print('Seed it from a run on the runner pool this step uses:')
            print('    python3 -I %s --init' % os.path.basename(__file__))
            return 1 if args.strict else 0

        baseline = _read_json(args.baseline, 'baseline')
        was = _cost(baseline, 'baseline')
        allowed = was * (1.0 + TOLERANCE)
        change = (cost - was) / was

        print('Baseline: %.1f cpu-seconds (%+.1f%% this run, %.0f%% tolerance)'
              % (was, 100.0 * change, 100.0 * TOLERANCE))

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
