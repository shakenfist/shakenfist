#!/bin/bash
# Copyright 2026 Michael Still and contributors
#
# ci-enum-widening-test.sh -- run the live MariaDB tests against a
# local MariaDB. The caller must have installed MariaDB first (see
# tools/ci-install-mariadb.sh), with the shakenfist database and user
# from tools/bootstrap-mariadb.sql.
#
# The ENUM widening tests simulate a database created before the newest
# member of each Python enum existed (the failure mode that broke
# namespace key writes when ObjectType.NAMESPACE_KEY shipped without a
# widening migration), then verify ensure_schema()'s reconciliation
# pass widens the ENUM columns and the new values become writable.
#
# It now runs every shakenfist/tests/test_mariadb_*_live.py module,
# not only that one, because standing up MariaDB is the expensive part
# and any test which needs a real server belongs behind the same
# setup. The script and its workflow job keep their ENUM widening
# names because the job, the can_enqueue and can_merge gates and
# shakenfist/tests/tools/test_schema_enum_widening_seams.py name each other;
# the job is required through those gates' needs, not as a protected
# context of its own. Rename them together if that stops being worth it.
#
# Usage:
#
#   bash tools/ci-enum-widening-test.sh <mariadb-password> [budget-minutes]
#   bash tools/ci-enum-widening-test.sh --report-only <budget-minutes> \
#       <step-seconds> <stestr-output-file>
#
# Arguments:
#
#   $1   the MariaDB password for the shakenfist user (required)
#   $2   the calling step's timeout-minutes, so the cost report can say
#        how much of it the step spent (optional; omitted, the cost is
#        reported with no budget to compare it against). The caller passes
#        the same number it sets as the step's timeout-minutes rather than
#        this script restating it, so the budget the report reasons about
#        and the budget GitHub enforces cannot drift apart. Issue #5210.
#
# --report-only prints the cost report for figures given on the command
# line and exits, without touching MariaDB. It exists so
# shakenfist/tests/tools/test_schema_enum_widening_seams.py can exercise the
# report itself -- the sed over stestr's totals line, the arithmetic, the
# warning -- which is otherwise only reachable by standing up a real
# database server.
#
# The tests are DESTRUCTIVE to the shakenfist database (tables are
# dropped during cleanup), which is fine on the ephemeral CI VM this
# script targets. Do not run against a real deployment.

set -euo pipefail

# The headroom the report warns below, in tenths of a factor: 16 means
# 1.6x. That is the measured median cost of an ordinarily busy
# under-cloud for this job (790s against 497s over the runs tabulated
# beside the step's timeout-minutes), so with less than that left a run
# on a busy VM no longer fits the budget -- the state #5210 reported.
# The warning text renders this rather than restating it, so changing
# the threshold cannot leave the message quoting the old factor;
# shakenfist/tests/tools/test_schema_enum_widening_seams.py holds it against
# the factor the budget itself was derived for.
HEADROOM_THRESHOLD_TENTHS=16

# Tenths of a factor as a factor: 16 -> 1.6.
tenths_as_factor() {
    echo "$(($1 / 10)).$(($1 % 10))"
}

require_whole_number() {
    if ! echo "$1" | grep -qE '^[0-9]+$'; then
        echo "ERROR: $2 must be a whole number, got '$1'." >&2
        exit 1
    fi
}

# What the step cost, against the budget the caller is enforcing.
#
# A bigger timeout alone only moves the cliff, so the growth this suite
# has to be watched for is reported in the log of the job which spends
# it (issue #5210; the same framing issue #5203 settled on for the unit
# suite's cost).
#
# Two spans could be reported here and only one of them is the one
# GitHub kills on. The budget was derived from step durations -- the
# kills GitHub recorded at 912s and 913s, and the 497s/790s/838s
# buckets tabulated beside the step's timeout-minutes, are all the
# whole step -- and everything this script does before stestr (the
# apt-get, the venv, the pip installs) is inside the budget as well. So
# the headroom is measured over the step, and stestr's own figure is
# printed beside it, which is what says how much of the step was setup
# rather than tests.
#
# This is wall clock, and a starved VM inflates it without the suite
# having grown at all: the kills in #5210 were a 2.3x-slower VM running
# the same 340 tests. So the figure is not a regression signal on its
# own, and nothing here fails on it. The step's verdict stays about the
# tests, which is the whole complaint #5210 was filed about.
report_cost() {
    local budget_minutes="$1"
    local step_seconds="$2"
    local output="$3"

    require_whole_number "${budget_minutes}" 'budget-minutes'
    require_whole_number "${step_seconds}" 'step-seconds'

    local suite
    suite=$(sed -nE 's/^Ran: [0-9]+ tests in ([0-9]+\.[0-9]+) sec\.$/\1/p' \
        "${output}" | tail -1)
    if [ -z "${suite}" ]; then
        # Not fatal: the suite passed, and its totals line moving is a
        # reporting change rather than a test failure. Said out loud so
        # the silence is not mistaken for a suite that costs nothing.
        echo "WARNING: could not read the suite's duration from stestr's" >&2
        echo "totals, so only the step's own cost is reported below. Has" >&2
        echo "the 'Ran: N tests in X sec.' line changed shape?" >&2
    else
        echo "Live MariaDB suite cost: ${suite}s of the step's" \
             "${step_seconds}s; the rest is this script's setup."
    fi

    if [ "${budget_minutes}" -eq 0 ]; then
        echo "Live MariaDB step cost: ${step_seconds}s (no budget given)."
        return 0
    fi

    local budget=$((budget_minutes * 60))
    # Clamped because the division has to be defined for every step this
    # could run on: a step that finishes inside a second (a trimmed
    # module list, a developer's warm cache) would otherwise abort the
    # script on a division by zero *after* the tests had passed, which
    # is the exact failure #5210 was filed about.
    local spent="${step_seconds}"
    if [ "${spent}" -lt 1 ]; then
        spent=1
    fi
    # Tenths of a factor, in integer arithmetic: 17 means 1.7x.
    local headroom=$((budget * 10 / spent))
    echo "Live MariaDB step cost: ${step_seconds}s of a ${budget}s budget" \
         "($(tenths_as_factor "${headroom}")x headroom)."
    if [ "${headroom}" -lt "${HEADROOM_THRESHOLD_TENTHS}" ]; then
        local factor
        factor=$(tenths_as_factor "${HEADROOM_THRESHOLD_TENTHS}")
        echo "WARNING: less than ${factor}x headroom against the step's" >&2
        echo "${budget_minutes} minute budget. ${factor}x is what an" >&2
        echo "ordinarily busy under-cloud costs this job, so the next" >&2
        echo "merge group on a loaded VM would lose this step." >&2
        echo "A slow under-cloud inflates this figure without the suite" >&2
        echo "having grown, so check whether the Install MariaDB step" >&2
        echo "above was slow before re-deriving the budget or splitting" >&2
        echo "the live modules -- see the schema_enum_widening comments" >&2
        echo "in functional-tests.yml and issue #5210." >&2
    fi
}

if [ "${1:-}" = '--report-only' ]; then
    if [ $# -ne 4 ]; then
        echo "Usage: $0 --report-only <budget-minutes> <step-seconds>" \
             "<stestr-output-file>" >&2
        exit 1
    fi
    report_cost "$2" "$3" "$4"
    exit 0
fi

if [ $# -lt 1 ] || [ $# -gt 2 ]; then
    echo "Usage: $0 <mariadb-password> [budget-minutes]" >&2
    exit 1
fi

DB_PASSWORD="$1"
BUDGET_MINUTES="${2:-0}"

require_whole_number "${BUDGET_MINUTES}" 'budget-minutes'

# The mariadb+mysqldb SQLAlchemy dialect (the one production uses, and
# the only one that supports MariaDB-specific types like INET4) needs
# the system python3-mysqldb bindings, hence --system-site-packages.
echo "Installing system MySQLdb bindings..."
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y python3-mysqldb

echo "Building test venv..."
rm -rf /tmp/venv-enum-widening
python3 -mvenv --system-site-packages /tmp/venv-enum-widening
# shellcheck disable=SC1091
. /tmp/venv-enum-widening/bin/activate
pip3 install uv
uv pip install -e '.[test]'

export SF_MARIADB_TEST_DSN="mariadb+mysqldb://shakenfist:${DB_PASSWORD}@127.0.0.1:3306/shakenfist"

# The live capacity suite only sees ER_CHECKREAD regressions (a plain
# SELECT ahead of a guarded UPDATE, issue #3759) when the server runs
# with innodb_snapshot_isolation ON, the default from MariaDB 11.6.2.
# The suites report the regime but pass either way, because developers
# run them against 10.11 too. Here that would let a runner image
# rebuild or a distro move silently drop the coverage, so the job
# refuses to run against any other regime. On a server too old to know
# the variable the query errors, which fails the same way.
echo "Checking the server runs with innodb_snapshot_isolation ON..."
regime=$(mariadb -h 127.0.0.1 -u shakenfist -p"${DB_PASSWORD}" -N -B \
    -e 'SELECT VERSION(), @@GLOBAL.innodb_snapshot_isolation' 2>&1) || true
echo "Server regime: ${regime}"
if ! echo "${regime}" | grep -qE $'\t1$'; then
    echo "ERROR: innodb_snapshot_isolation is not ON on this server." >&2
    echo "This job exists to run the live suites under it; see the" >&2
    echo "schema_enum_widening comment in functional-tests.yml." >&2
    exit 1
fi

echo "Running live MariaDB tests..."
# stestr runs outside tox here, so tox.ini's setenv does not apply and
# shakenfist_utilities.logs.setup() would default to SysLogHandler --
# putting every test's logging in the CI runner's journal, which sfcbr
# ships to Loki (issue #4725). Export what tox.ini exports so stestr
# captures the logs and shows them only for failing tests.
export SHAKENFIST_LOG_TO_STDOUT=1

# --serial because these share one database and drop their tables on
# cleanup. The regex is anchored on the module name so a live test
# module added later is picked up without touching this script.
stestr run --serial 'shakenfist\.tests\.test_mariadb_.*_live\.' \
    | tee /tmp/live-mariadb-output

# Every test in these modules is @unittest.skipUnless(SF_MARIADB_TEST_DSN),
# so a broken export -- a typo, a rename of the environment variable, a
# shell change that drops it -- turns this job into a clean run of zero
# tests and a green tick, and the guard silently stops guarding.
if ! grep -qE '^ - Passed: [1-9]' /tmp/live-mariadb-output; then
    echo "ERROR: no live MariaDB tests actually ran." >&2
    echo "Is SF_MARIADB_TEST_DSN reaching the test process?" >&2
    exit 1
fi

# ${SECONDS} is this script's own elapsed time, which is the step's to
# within GitHub's step overhead -- the span its timeout-minutes kills
# on. See report_cost above for why that is the span reported.
report_cost "${BUDGET_MINUTES}" "${SECONDS}" /tmp/live-mariadb-output

echo "Live MariaDB tests passed."
