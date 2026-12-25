#!/bin/bash
# Mutation rig for the placeable-capacity push-audit fixes (PR #5420).
#
# Each mutation breaks one property the round's tests claim to enforce
# and asserts the named test fails. Mutants are restored from a saved
# copy rather than with git checkout, which would discard uncommitted
# work in the directory; every run is under timeout, and a timeout
# counts as killed.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# What tox.ini exports: without it logs.setup() installs a SysLogHandler
# and every test in every mutant run logs to the host journal, which the
# CI runners ship to Loki (issue #4725).
export SHAKENFIST_LOG_TO_STDOUT=1
PY=.tox/py3/bin/python
TMP=$(mktemp -d)
CURRENT=''

# Put back whatever file is mid-mutation before the backup goes, so an
# interrupt cannot strand a mutant in the tree.
cleanup() {
    if [ -n "$CURRENT" ] && [ -f "$TMP/saved" ]; then
        cp "$TMP/saved" "$CURRENT"
    fi
    rm -rf "$TMP"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

declare -i killed=0 survived=0

mutate() {
    local name="$1" file="$2" test="$3" old="$4" new="$5"
    cp "$file" "$TMP/saved"
    CURRENT="$file"
    "$PY" - "$file" <<PYEOF
import io, sys
p = sys.argv[1]
s = io.open(p, encoding='utf-8').read()
old = '''$old'''
new = '''$new'''
assert s.count(old) == 1, 'anchor count %d for %s' % (s.count(old), p)
io.open(p, 'w', encoding='utf-8').write(s.replace(old, new))
PYEOF
    if [ $? -ne 0 ]; then
        echo "ANCHOR FAILED: $name"
        cp "$TMP/saved" "$file"
        CURRENT=''
        survived+=1
        return
    fi
    find . -name '*.pyc' -path '*/shakenfist/*' -delete 2>/dev/null
    timeout 900 "$PY" -B -m stestr run --no-subunit-trace "$test" \
        >"$TMP/out" 2>&1
    local rc=$?
    cp "$TMP/saved" "$file"
    CURRENT=''
    find . -name '*.pyc' -path '*/shakenfist/*' -delete 2>/dev/null
    if [ $rc -ne 0 ]; then
        echo "KILLED   $name"
        killed+=1
    else
        echo "SURVIVED $name  (expected $test to fail)"
        tail -5 "$TMP/out"
        survived+=1
    fi
}

echo '=== Mutation 1: the live memory exemption takes the whole booking ==='
mutate 'ram-exempts-whole-booking' shakenfist/scheduler.py \
  'test_scheduler.HasSufficientRAMPredicateTestCase' \
  "            other_held_mb = max(
                0, held_mb - min(booking['memory_mb'], memory))" \
  "            other_held_mb = max(0, held_mb - booking['memory_mb'])"

echo '=== Mutation 2: the cpu exemption reaches the measured branch ==='
mutate 'cpu-exemption-on-measured-branch' shakenfist/scheduler.py \
  'test_scheduler.HasSufficientCPUPredicateTestCase' \
  "        if max(measured_cpus + cpus,
               committed_cpus + held_cpus + charged_cpus) > limit_cpus:" \
  "        if current_cpu + charged_cpus > limit_cpus:"

echo '=== Mutation 3: the mock gates the stranded clear on an active claim ==='
mutate 'mock-stranded-clear-claim-gated' shakenfist/tests/mock_mariadb.py \
  'test_instance.InstanceHoldConsumingWalkTestCase' \
  "            stranded_rows = [
                row for row in self.namespace_claim_holds.values()
                if row['instance_uuid'] == str(instance_uuid)
                and (wanted is None or row['node_uuid'] in wanted)]" \
  "            stranded_rows = ([] if self._claim_for_namespace(namespace)
                             is None else [
                row for row in self.namespace_claim_holds.values()
                if row['instance_uuid'] == str(instance_uuid)
                and (wanted is None or row['node_uuid'] in wanted)])"

echo '=== Mutation 4: the mock stranded clear ignores the named node ==='
mutate 'mock-stranded-clear-ignores-node' shakenfist/tests/mock_mariadb.py \
  'test_instance.InstanceHoldConsumingWalkTestCase' \
  "            wanted = {str(node_uuid)} if node_uuid else None" \
  "            wanted = None"

echo '=== Mutation 5: the pre-filter has no 503 arm ==='
mutate 'handler-prefilter-arm-removed' shakenfist/external_api/instance.py \
  'test_external_api.ExternalApiCreateAdmissionWalkTestCase' \
  "        except exceptions.DatabaseUnavailable as e:
            # The capacity pre-filter could not read this namespace's
            # bookings, so it could not tell which candidates this
            # create is already holding room on. Answered exactly as the
            # walk's own failed hold read is -- see _hold_read_failure().
            return _hold_read_failure(inst, log, e)

" \
  ""

echo '=== Mutation 6: the failed-hold-read cleanup is not best effort ==='
mutate 'hold-read-cleanup-not-guarded' shakenfist/external_api/instance.py \
  'test_external_api.ExternalApiCreateAdmissionWalkTestCase' \
  "    try:
        inst.enqueue_delete_due_error('placement hold read failed')
    except exceptions.DatabaseException as cleanup_error:
        log.error(
            'Could not clean up instance after failed capacity '
            f'hold read: {cleanup_error}')" \
  "    inst.enqueue_delete_due_error('placement hold read failed')"

echo '=== Mutation 7: best_fit_holds swallows an unreadable read ==='
mutate 'best-fit-holds-swallows' shakenfist/instance.py \
  'test_scheduler.ConsumingHoldPrefilterTestCase' \
  "    cpus, memory_mb, disk_gb = shape
    best = {}
    for hold in mariadb.get_consumable_claim_holds(
            namespace, list(candidates), cpus, memory_mb, disk_gb):
        best.setdefault(hold['node_uuid'], hold)
    return best" \
  "    cpus, memory_mb, disk_gb = shape
    best = {}
    try:
        for hold in mariadb.get_consumable_claim_holds(
                namespace, list(candidates), cpus, memory_mb, disk_gb):
            best.setdefault(hold['node_uuid'], hold)
    except exceptions.DatabaseUnavailable:
        return {}
    return best"

echo
echo "killed=$killed survived=$survived"
[ $survived -eq 0 ]
