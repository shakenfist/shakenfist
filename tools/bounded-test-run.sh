#!/bin/bash
# Copyright 2026 Michael Still and contributors
#
# bounded-test-run.sh -- run a test command under a memory bound.
#
# tox.ini sets OS_TEST_TIMEOUT, which bounds how long a single test may
# take. Nothing bounded how much a worker may allocate, so a leaking
# test passed and the worker carried the leak into every test scheduled
# after it. One reached 16.3 GB resident plus 5.9 GB of swap and held a
# workstation in direct reclaim for an hour (issue #4928).
#
# A per-run cgroup is the preferred mechanism: the kernel kills only
# this scope, no library allocation raises a confusing MemoryError, and
# it bounds swap as well as resident memory -- which matters, because
# the worse of the two episodes put about 31 GB into swap. It needs a
# user systemd session, which a CI runner does not have, so where the
# scope cannot be created fall back to RLIMIT_DATA. Since Linux 4.7
# that covers private anonymous mappings as well as the brk heap, so it
# tracks heap growth, and being a per-process limit it is inherited by
# every worker. RLIMIT_AS is deliberately not used: CPython and its
# native extensions reserve far more address space than they ever
# touch, so a bound loose enough not to misfire would not bite until
# the machine already hurt.
#
# Both defaults are per worker, because the legitimate footprint is: a
# worker of this suite peaks at a little over 200 MB and stestr runs one
# per CPU. The scope's bound is therefore that budget times the CPU
# count, which is also the difference between the two mechanisms --
# RLIMIT_DATA bounds each worker and says nothing about their sum, while
# the scope bounds the run as a whole. Capping the machine rather than
# the run (a limit on the session's cgroup) is an operator matter and
# not this repository's.
#
# Set SF_TEST_MEMORY_MAX (the scope's MemoryMax), SF_TEST_SWAP_MAX (its
# MemorySwapMax) or SF_TEST_HEAP_MAX_MB (the RLIMIT_DATA fallback, in
# megabytes) to override, or any of them to 'none' to go without. Two
# more are read: SF_TEST_CONCURRENCY, how many workers the run will
# have (nproc when it says nothing), and SF_TEST_COST_RECORD, where the
# cost record is written ('none' to write none). tox.ini has to
# pass_env SF_TEST_* for any of them to arrive, which it did not, so
# under tox -- which is how CI and everybody else runs the suite --
# none of these knobs could be turned at all.
#
# The cost record says what the run cost, for
# tools/unit-suite-cost-ratchet.py. It names what it measured, because
# a cpu figure is only comparable with another figure of the same kind:
# 'mode' is 'coverage' when the run was instrumented (tox -ecover, the
# environment CI uses) and 'plain' when it was not, and a baseline is
# only comparable with a record of the same mode. 'recorded_at',
# 'run_id' and 'commit' are there so a reader can tell this run's
# record from one left behind by an earlier one. run_id and commit come
# from GITHUB_RUN_ID and GITHUB_SHA, which tox.ini also has to pass_env
# or they arrive empty and the staleness check they exist for is
# silently inoperative.
#
# This script is deliberately no longer an exec (see run_and_record),
# so the command runs as a background job in its own process group.
# That costs an interactive developer something CI never notices: a
# test which reads the terminal -- a pdb breakpoint, or a prompt --
# is reading from a background process group and gets SIGTTIN, which
# stops the run instead of prompting, and bash may add job-control
# notices on stderr. SF_TEST_COST_RECORD=none skips the record but not
# the backgrounding; there is no way back to exec while the cpu time
# has to be read after the run.
#
# An argument of @WORKERS@ is replaced with that worker count. That is
# how the command being run is told the same number this script
# reasoned about, instead of working it out again and possibly
# differently.
#
# Both defaults used to be derived from nproc alone, which is a host
# assumption, and in a container it is the wrong one twice over (issue
# #5123):
#
#  * nproc reports the *node's* cores, not the pod's share. A runner pod
#    on the k3s-static pool requests one cpu and carries no cpu limit on
#    a 4-vcpu node shared with two more pods, so nproc says 4 where the
#    guarantee is 1. SF_TEST_CONCURRENCY is how an environment that
#    knows better says so, and it is also what stestr should be told --
#    the two have to agree or this bounds the wrong number of workers.
#
#  * The resulting bound sits *above* the ceiling that actually kills.
#    nproc 4 gives RLIMIT_DATA 2048M per process inside a pod limited to
#    2 GiB in total, so the kernel OOM-kills the pod -- the confusing
#    MemoryError this script exists to prevent, arriving as an
#    unexplained container kill instead. Deriving a smaller per-worker
#    bound from the cgroup does not fix it, and cannot: a worker needs
#    more than 512 MB (measured -- at 409 and at 512 the tests which
#    ast.parse the whole tree raise MemoryError, at 1024 the suite
#    passes), while four workers inside 2 GiB cap each at 512 MB. There
#    is no figure above 512 and at or below it, so the constraint is
#    unsatisfiable at this concurrency in this pod and trying it broke
#    the suite. This script reports the conflict and leaves the bounds
#    alone. The fix is a
#    bigger memory limit or fewer workers, which is 33fl's call.

set -u

# 0 and unset both mean autodetect, which is what stestr's
# --concurrency does with 0, so the two cannot disagree about what a
# blank setting means.
workers="${SF_TEST_CONCURRENCY:-0}"
case "${workers}" in
    ''|*[!0-9]*|0) workers="$(nproc 2>/dev/null || echo 4)" ;;
esac

# The memory ceiling this run will actually be killed at, in bytes, or
# empty when nothing limits it. cgroup v2 first (memory.max, which is
# the literal string 'max' when unset), then v1, whose
# memory.limit_in_bytes is a near-word-sized number rather than absent
# when there is no limit -- so anything at or above 2^53 is read as no
# limit rather than as a budget to divide up.
#
# SF_TEST_CGROUP_LIMIT_FILE names a file to read instead, and exists so
# that shakenfist/tests/tools/test_suite_memory_bounds.py can exercise this
# arithmetic anywhere. A real cgroup can only be arranged with a user
# systemd session, which is exactly what CI does not have, so without a
# seam the container case would be the one case never tested.
#
# A test naming the seam gets only the seam. That is arranged by
# building the candidate list, rather than by breaking out of a loop
# over all of them: 'max' is not a number, so the reject-and-continue
# below skips the rest of the iteration -- a break among them included
# -- and the next candidate is the host's own cgroup. The runner pod
# this arithmetic exists for has a 2 GiB limit of its own to find, so
# that fallthrough made "no limit" report the pod's limit and the one
# case the seam exists to test unprovable.
cgroup_limit=''
if [ -n "${SF_TEST_CGROUP_LIMIT_FILE:-}" ]; then
    _candidates=("${SF_TEST_CGROUP_LIMIT_FILE}")
else
    _own_cgroup="$(awk -F: '$1 == "0" {print $3; exit}' /proc/self/cgroup \
        2>/dev/null)"
    _candidates=(/sys/fs/cgroup/memory.max \
                 "/sys/fs/cgroup${_own_cgroup}/memory.max" \
                 /sys/fs/cgroup/memory/memory.limit_in_bytes)
fi
for _candidate in "${_candidates[@]}"; do
    if [ -r "${_candidate}" ]; then
        _value="$(cat "${_candidate}" 2>/dev/null)"
        case "${_value}" in
            ''|*[!0-9]*) continue ;;
        esac
        if [ "${_value}" -lt 9007199254740992 ]; then
            cgroup_limit="${_value}"
            break
        fi
    fi
done

# The defaults are the ones this script always used. The cgroup is read
# to *report*, not to clamp, and that is a measured decision rather than
# caution: a worker of this suite needs more than 409 MB of heap -- the
# tests which ast.parse the whole tree fail below that -- so in a 2 GiB
# pod running four workers there is no per-worker figure that is both
# enough for the suite and small enough that four of them fit under the
# limit. Deriving one broke the suite when it was tried. The constraint
# is unsatisfiable at this concurrency in this pod, so the useful thing
# a bound can do is say so.
run_budget_mb=$(( workers * 768 ))
heap_max_mb="${SF_TEST_HEAP_MAX_MB:-2048}"
memory_max="${SF_TEST_MEMORY_MAX:-${run_budget_mb}M}"
swap_max="${SF_TEST_SWAP_MAX:-1G}"

# Say when the guard cannot do its job, because a guard that is
# silently inoperative is worse than none: issue #4928's bound has
# never bitten in a runner pod, and the symptom is an unexplained
# container kill rather than the named test it was built to give.
if [ -n "${cgroup_limit}" ] && [ "${heap_max_mb}" != 'none' ]; then
    cgroup_limit_mb=$(( cgroup_limit / 1048576 ))
    bounded_total_mb=$(( workers * heap_max_mb ))
    if [ "${bounded_total_mb}" -gt "${cgroup_limit_mb}" ]; then
        echo "WARNING: this run is bounded at ${heap_max_mb}MB per worker" \
            "across ${workers} workers (${bounded_total_mb}MB in all)," \
            "but its cgroup is capped at ${cgroup_limit_mb}MB. The kernel" \
            "will kill the cgroup before the bound names a test, so issue" \
            "#4928's guard is inoperative here. Give the cgroup more" \
            "memory, or run fewer workers (SF_TEST_CONCURRENCY)." 1>&2
    fi
fi

# Where the cost record goes, for tools/unit-suite-cost-ratchet.py. The
# measurement is taken here because this is the one wrapper every run of
# the suite goes through, so the figure cannot disagree with the run it
# describes. Cpu-seconds, not wall-clock: see that tool.
#
# The default carries the uid because the name is predictable and the
# directory is shared: /tmp/sf-unit-suite-cost.json is a name any other
# user on a multi-user box can squat. DEFAULT_RECORD in
# unit-suite-cost-ratchet.py is the same expression, and a test pins
# that the two agree -- a reader looking in the wrong place would
# report "no record" for a run that made one. CI does not rely on that
# agreement: it sets SF_TEST_COST_RECORD for both steps.
cost_record="${SF_TEST_COST_RECORD:-${TMPDIR:-/tmp}/sf-unit-suite-cost-$(id -u).json}"

if [ "$#" -lt 1 ]; then
    echo "usage: $0 <command> [argument ...]" 1>&2
    exit 2
fi

# Any argument that is exactly @WORKERS@ becomes the worker count this
# run was sized for. tox.ini uses it to tell stestr the same number the
# memory bound was divided by, which is the invariant issue #5123 broke:
# a run sized for the node's cores while being guaranteed one cpu. Doing
# it here rather than in tox.ini keeps one answer to "how many workers",
# and keeps it out of reach of a set-but-empty variable.
_substituted=()
for _argument in "$@"; do
    if [ "${_argument}" = '@WORKERS@' ]; then
        _substituted+=("${workers}")
    else
        _substituted+=("${_argument}")
    fi
done
set -- "${_substituted[@]}"

# The probe is the only honest test of whether a scope can be created:
# systemd-run may be installed with no session bus to talk to, and
# MemorySwapMax needs swap accounting enabled.
if [ "${memory_max}" != 'none' ] \
        && systemd-run --user --scope -q -p MemoryMax="${memory_max}" \
            -p MemorySwapMax="${swap_max}" -- true >/dev/null 2>&1; then
    echo "Bounding this run: MemoryMax=${memory_max} MemorySwapMax=${swap_max}"
    set -- systemd-run --user --scope -q -p MemoryMax="${memory_max}" \
        -p MemorySwapMax="${swap_max}" -- "$@"
elif [ "${heap_max_mb}" = 'none' ]; then
    echo "Not bounding this run: SF_TEST_HEAP_MAX_MB=none"
else
    ulimit -d "$((heap_max_mb * 1024))" \
        || echo "Could not set RLIMIT_DATA to ${heap_max_mb}MB" 1>&2
    echo "Bounding this run: RLIMIT_DATA=$(ulimit -d) KiB per process"
fi

# Signal the whole process group, not just the child. stestr's workers
# are the child's children, and a TERM delivered only to the child
# leaves them orphaned and still running -- which, for a test run, is a
# machine working on a suite nobody is waiting for. Job control
# (`set -m`) is what puts the child in a process group of its own so
# there is a group to signal; the bare pid is the fallback for a shell
# that cannot provide one.
forward_signal() {
    local signal=$1 child=$2
    kill -"${signal}" -- -"${child}" 2>/dev/null \
        || kill -"${signal}" "${child}" 2>/dev/null \
        || true
}

# Run the command and return its status. This is deliberately not an
# exec any more: the cpu time has to be read after the run, and this is
# the one wrapper every run of the suite already goes through, so it is
# the only place the figure cannot drift from the run it describes. The
# price of giving up exec is a shell sitting between the signal and the
# test run, which is what forward_signal is for -- a timed-out CI step
# must not leave a suite running. (`timeout` cannot do that job here:
# the budget belongs to the CI step, not to this script.)
run_and_record() {
    local child status

    set -m
    "$@" &
    child=$!
    set +m

    # Forward the signals a CI step or a developer actually sends, so
    # the test run dies with this script rather than outliving it.
    trap 'forward_signal TERM "${child}"' TERM
    trap 'forward_signal INT "${child}"' INT
    trap 'forward_signal HUP "${child}"' HUP

    # A trap firing makes `wait` return 128+signal with the child still
    # running, so the status has to be waited for again. Testing the
    # status for >128 is not how to tell those apart: a child *killed*
    # by a signal exits 128+signal too, and waiting again for a child
    # already reaped returns 127 and would hide the real answer. So the
    # question asked is whether the child is still alive, which is the
    # thing that actually decides it.
    while :; do
        wait "${child}"
        status=$?
        kill -0 "${child}" 2>/dev/null || break
    done

    trap - TERM INT HUP
    return "${status}"
}

start_seconds=${SECONDS}
run_and_record "$@"
status=$?
wall_seconds=$(( SECONDS - start_seconds ))

# The shell's own accounting of its children: the second line of `times`
# is their user and system time. A builtin rather than /usr/bin/time,
# which the runner image does not ship.
#
# `times` is redirected to a file rather than read through a command
# substitution, and that is not a style choice: RUSAGE_CHILDREN is reset
# by fork, so a subshell's `times` reports the subshell's own children
# and the figure comes back 0.0. A redirection does not fork.
#
# It accounts for every child this script has reaped, so the figure also
# carries nproc, awk, cat, id and the systemd-run probe. Those are
# milliseconds against a suite costing about 1800 cpu-seconds, which is
# why it is still reported as the run's cost.
if [ "${cost_record}" != 'none' ]; then
    record_cpu_seconds=''
    # A failing mktemp under `set -u` without `set -e` would otherwise
    # become `times > ""` and a confusing error, so say so and write no
    # record instead.
    if times_file="$(mktemp)"; then
        times > "${times_file}"
        record_cpu_seconds="$(tail -n 1 "${times_file}" | awk '
            {
                total = 0
                for (i = 1; i <= NF; i++) {
                    # Fields look like 12m34.567s.
                    if (split($i, part, "m") == 2) {
                        sub("s$", "", part[2])
                        total += part[1] * 60 + part[2]
                    }
                }
                printf "%.1f", total
            }')"
        rm -f "${times_file}"
    else
        echo "Could not create a temporary file, so this run's cost was" \
            "not recorded." 1>&2
    fi
fi

# What the figure measures, because it is only comparable with another
# of the same kind: the cover environment sets PYTHON to a `coverage
# run`, which instruments every test and costs substantially more cpu
# than a plain run of the same suite. stestr's default test command is
# ${PYTHON:-python3}, so this is how the instrumentation arrives.
record_mode='plain'
case "${PYTHON:-}" in
    *coverage*) record_mode='coverage' ;;
esac

# Quote a value from the environment as a json string, or null when
# there is nothing to say. Everything outside [A-Za-z0-9_.-] is dropped:
# these are read from the environment and a record that does not parse
# is worse than one with a field missing.
json_string() {
    local value
    value="$(printf '%s' "${1:-}" | tr -cd 'A-Za-z0-9_.-')"
    if [ -z "${value}" ]; then
        printf 'null'
    else
        printf '"%s"' "${value}"
    fi
}

if [ "${cost_record}" != 'none' ] && [ -n "${record_cpu_seconds:-}" ]; then
    # Refuse a record that is not a plain file of ours. The default name
    # is predictable and sits in a shared directory, so another user can
    # leave a symlink there and have this run truncate whatever it points
    # at. unit-suite-cost-ratchet.py makes the same check when it reads;
    # this is the writing half of it.
    if [ -L "${cost_record}" ] \
            || { [ -e "${cost_record}" ] && [ ! -f "${cost_record}" ]; }; then
        echo "WARNING: ${cost_record} is not a regular file, so this run's" \
            "cost was not recorded. Remove it, or set SF_TEST_COST_RECORD" \
            "to somewhere else." 1>&2
    else
        cat > "${cost_record}" <<RECORD_EOF
{
  "commit": $(json_string "${GITHUB_SHA:-}"),
  "cpu_seconds": ${record_cpu_seconds},
  "exit_status": ${status},
  "mode": "${record_mode}",
  "recorded_at": $(date +%s),
  "run_id": $(json_string "${GITHUB_RUN_ID:-}"),
  "wall_seconds": ${wall_seconds},
  "workers": ${workers}
}
RECORD_EOF
        echo "This run cost ${record_cpu_seconds} cpu-seconds over" \
            "${wall_seconds}s of wall-clock on ${workers} worker(s)," \
            "mode ${record_mode}; recorded in ${cost_record}"
    fi
fi

exit "${status}"
