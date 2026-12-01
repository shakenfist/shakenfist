#!/bin/bash

# Simple node lifecycle tests. These need to exist outside of the normal CI
# tests because they disturb the underlying fabric of the cloud and would
# cause spurious failures in other tests.

function log {
    echo -e "$(date) $1"
    }

# Filter a `ps -ef` listing on stdin down to Shaken Fist daemon processes.
#
# Match the daemons precisely rather than grepping for the two letters "sf".
# Daemons rename themselves with setproctitle to the "sf-<name>" values in
# DAEMON_NAMES (shakenfist/daemons/daemon.py); nodelock, privexec and the two
# sentinels set theirs literally; sf-queues adds a " startup" suffix; and
# sf-api runs under gunicorn as "gunicorn: master [sf-api]". None of those
# carry a path, so the first alternative anchors on "sf-" at a field, path or
# bracket boundary. The second catches anything still executing out of the
# venv, including the /bin/sh wrapper sf-api.service starts gunicorn from.
#
# A bare `grep sf` used to be the whole test. It matched any command line
# containing those two letters anywhere, which needed an ever-growing
# exclusion list and still failed the job whenever the under-cloud's
# log-shipping hostname guard -- which mentions sfcbr-* -- was still alive.
# That false positive ejected PRs from the merge queue about four times a
# day for two weeks. See issue #4209.
#
# The one exclusion that remains is real: qemu declares the guest agent's
# virtio-serial channel as name=sf-agent (see shakenfist/instance.py), and
# instances legitimately keep running on a node whose Shaken Fist services
# have stopped. Kernel threads such as [ata_sff] and the kvm helpers no
# longer need excluding because they cannot match the pattern.
#
# shakenfist/tests/test_nodelifecycle_shell.py runs this function against a
# recorded listing, including the line from the issue.
function sf_processes {
    grep -E '([/ ]|\[)sf-[a-z]|/srv/shakenfist/venv/bin/' | grep -v 'sf-agent' || true
    }

# Install dependencies
sudo apt-get install -y jq

# Active the venv which has the client
. /srv/shakenfist/venv/bin/activate

# The maintainer victim is terminated later via the under-cloud API,
# not from inside the guest. In-guest kills have proven not durable:
# `halt --force --force` left the QEMU domain running and the guest
# reset itself (merge run 27324192652), and `poweroff --force --force`
# can degrade into a guest crash or reboot, which the under-cloud's
# libvirt template turns straight back into a running domain
# (on_reboot and on_crash are both `restart`; in merge run 28860822981
# the victim was heartbeating again thirteen minutes after the kill).
# An under-cloud poweroff is virDomainDestroy() -- the QEMU process
# dies without any guest cooperation -- and records the 'off' power
# intent at the under-cloud, so nothing brings the domain back until
# the workflow's log-collection teardown powers it on again.
#
# The workflow copies the under-cloud credentials and the
# ci-environment.sh name -> under-cloud-instance-uuid map into our home
# directory. Fail fast, before the long setup phases, if either is
# missing or the under-cloud API does not answer -- silently falling
# back to an in-guest kill would just readmit the resurrection flake.
undercloud_creds="${UNDERCLOUD_CREDS:-${HOME}/undercloud-creds.json}"
undercloud_env="${UNDERCLOUD_ENV:-${HOME}/ci-environment.sh}"
if [ ! -r "${undercloud_creds}" ]; then
    log "Under-cloud credentials ${undercloud_creds} not readable. Aborting."
    exit 1
fi
if [ ! -r "${undercloud_env}" ]; then
    log "Under-cloud environment ${undercloud_env} not readable. Aborting."
    exit 1
fi
. "${undercloud_env}"
uc_apiurl=$(jq --raw-output '.apiurl' "${undercloud_creds}")
uc_namespace=$(jq --raw-output '.namespace' "${undercloud_creds}")
uc_key=$(jq --raw-output '.key' "${undercloud_creds}")

function undercloud_client {
    SHAKENFIST_API_URL="${uc_apiurl}" SHAKENFIST_NAMESPACE="${uc_namespace}" \
        SHAKENFIST_KEY="${uc_key}" sf-client "$@"
}

if ! undercloud_client instance list > /dev/null; then
    log "Cannot reach the under-cloud API at ${uc_apiurl}. Aborting."
    exit 1
fi
log "Under-cloud API at ${uc_apiurl} is reachable (namespace ${uc_namespace})"

# Log nodes
echo
sf-client node list
echo

# Sleep for a little to let nodes start
echo
log "=== Watch nodes boot ==="
started=$(date +%s)
finished=0
while [ ${finished} -lt 1 ]; do
    log "Status check..."
    potential=0
    for status in $(sf-client --json node list | jq --raw-output '.[] | select(.state != "created") | "\(.name)!\(.state)"'); do
        name=$(echo ${status} | cut -f 1 -d "!")
        state=$(echo ${status} | cut -f 2 -d "!")
        log "Node ${name} is in state ${state}"

        if [ "${state}" == "error" ]; then
            log "... error state, aborting"
            finished=1
        else
            potential=$(( $potential + 1 ))
        fi
    done

    if [ ${potential} -lt 1 ]; then
        log "No more nodes!"
        finished=1
    fi

    # This timeout is way too long, and often doesn't need to be this
    # generous, but then again sometimes it does. Its yet another thing I
    # should clamp down one day when CI is a bit more under control.
    now=$(date +%s)
    elapsed=$(( ${now} - ${started} ))
    log "Time elapsed: ${elapsed} seconds"
    if [ ${elapsed} -gt 1200 ]; then
        log "Timed out!"
        finished=1
    fi

    if [ ${finished} -lt 1 ]; then
        sleep 30
    fi
done

# Determine hypervisor nodes
hypervisors=$(sf-client --json node list | jq --raw-output ".[] | select(.is_hypervisor) | .name")

# Remove any instances or networks we might have from previous runs (this should
# only happen during manual testing)
echo
for uuid in $(sf-client --json instance list | jq --raw-output ".instances | .[] | .uuid"); do
    log "Removing stray instance ${uuid}"
    sf-client instance delete ${uuid}
done

for uuid in $(sf-client --json network list | jq --raw-output ".[] | .uuid"); do
    log "Removing stray network ${uuid}"
    sf-client network delete ${uuid}
done

# Exercise the documented API_VALIDATION_MODE rollback (issue 4253). The
# rollback flips a cluster-wide config value and restarts sf-api, which is
# why it lives in this job rather than in the stestr cluster suite: that
# suite runs many tests concurrently against one shared cluster, and a
# mode flip or an API restart mid-suite would fail unrelated tests, while
# this job disturbs its cluster by design. The assertions themselves are
# in apivalidationrollbacktests.py.
echo
log "=== API validation rollback checks ==="

function sf_ctl_config {
    # sf-ctl reads its configuration -- the database gateway address in
    # particular -- from the environment; /etc/sf/config is the systemd
    # EnvironmentFile carrying it. Exported in a subshell so the outer
    # script's environment is unchanged.
    ( set -a; . /etc/sf/config; set +a; sf-ctl "$@" )
}

function restart_local_sf_api {
    # sfrc's SHAKENFIST_API_URL points at this node's own gunicorn (the
    # collection's api_url default is localhost), so restarting the
    # local sf-api restarts the API instance the assertions talk to.
    # The assertion script waits for /readyz itself before asserting.
    sudo systemctl restart sf-api
}

log "The enforce default refuses an undeclared parameter"
if ! python3 apivalidationrollbacktests.py --mode enforce; then
    log "API validation enforce assertions failed"
    exit 1
fi

log "Rolling back: set API_VALIDATION_MODE=warn and restart sf-api"
if ! sf_ctl_config set-config API_VALIDATION_MODE warn; then
    log "sf-ctl set-config failed"
    exit 1
fi
restart_local_sf_api
if ! python3 apivalidationrollbacktests.py --mode warn; then
    log "API validation warn rollback assertions failed"
    exit 1
fi

log "Rolling forward: unset API_VALIDATION_MODE and restart sf-api"
if ! sf_ctl_config unset-config API_VALIDATION_MODE; then
    log "sf-ctl unset-config failed"
    exit 1
fi
restart_local_sf_api
if ! python3 apivalidationrollbacktests.py --mode enforce; then
    log "API validation enforce assertions failed after the roll forward"
    exit 1
fi
log "API validation rollback checks complete"

# Prove that a dead storage path takes a node out of scheduling, and that
# sf-ctl clear-node-error puts it back (issue 4960). This lives here rather
# than in the stestr cluster suite for the same reason the rollback checks
# above do, only more so: it errors a hypervisor, and on slim-tier the three
# nodes are all hypervisors summing to exactly the cluster ledger floor
# cluster_ci_tests/test_nodes.py asserts, so erroring one inside a suite
# which runs concurrently would fail unrelated tests. This job disturbs its
# cluster by design and runs nothing else while it does.
#
# Run before any instances exist, so nothing in the cluster is relying on
# the faulted node, and the script restores the mount and clears the node
# error whatever happens. noderesourcehealthtests.py explains why the fault
# is a read-only bind mount over the uploads path specifically.
echo
log "=== Node resource health checks ==="
if ! python3 noderesourcehealthtests.py; then
    log "Node resource health assertions failed"
    exit 1
fi
log "Node resource health checks complete"

# Prove the watchdog-to-lock-failover chain on a live cluster (issue 4964).
# A wedged elected sf-cluster is SIGSTOPped, systemd is expected to SIGABRT
# and restart it at WatchdogSec, and a standby is expected to steal the
# cluster lock -- and the whole thing is timed, because the worst case in
# docs/operator_guide/locks.md was arithmetic nothing had ever measured.
#
# Here rather than in the stestr cluster suite for the same reason as the
# two checks above, plus one of its own: it takes about six minutes of
# wall clock, which is the deployed WatchdogSec and cannot be shortened
# without measuring a timeout the cluster does not actually run. It leaves
# the cluster with a different maintainer, which the re-election dance
# further down already tolerates, and it must run before that dance so
# that it is stalling an election nothing else has disturbed.
echo
log "=== Watchdog lock failover checks ==="
if ! python3 watchdogfailovertests.py; then
    log "Watchdog lock failover assertions failed"
    exit 1
fi
log "Watchdog lock failover checks complete"

# Launch two instances on each hypervisor, each on its own network
echo
for hypervisor in ${hypervisors}; do
    for i in $(seq 2); do
        sf-client network create ${hypervisor}-${i} 10.0.0.0/24 > /dev/null
	    log "Created network ${hypervisor}-${i}"

        sf-client instance create ${hypervisor}-${i} 1 1024 \
            -d 20@sf://upload/system/debian -f ${hypervisor}-${i} \
            -p ${hypervisor}
	    log "Created instance ${hypervisor}-${i}"
    done
done

# Sleep a tiny bit
echo
sleep 30

# Fail fast if the create commands didn't actually produce the expected
# number of instances (e.g. a missing artifact reference, or a partial
# failure where only some of the creates succeeded). Without this, a
# silent create failure only surfaces later as "No instances in created
# state". We expect two instances per hypervisor.
hypervisor_count=$(echo ${hypervisors} | wc -w)
expected_count=$((hypervisor_count * 2))
created_count=$(sf-client --json instance list | jq '.instances | length')
if [ "${created_count}" -lt "${expected_count}" ]; then
    log "Expected ${expected_count} instances but only ${created_count} were created -- aborting"
    sf-client instance list
    exit 1
fi
log "Created ${created_count} instances"

# List artifacts
echo
log "=== Listing artifacts ==="
sf-client artifact list

# List blobs
echo
log "=== Listing blobs ==="
sf-client blob list

# Sleep for a little to let instances start
echo
log "=== Watch instances boot ==="
started=$(date +%s)
finished=0
while [ ${finished} -lt 1 ]; do
    log "Status check..."
    potential=0
    for status in $(sf-client --json instance list | jq --raw-output '.instances | .[] | select(.state != "created") | "\(.uuid)!\(.name)!\(.state)"'); do
        uuid=$(echo ${status} | cut -f 1 -d "!")
        name=$(echo ${status} | cut -f 2 -d "!")
        state=$(echo ${status} | cut -f 3 -d "!")
        log "Instance ${name} (${uuid}) is in state ${state}"

        if [ "${state}" == "error" ]; then
            log "... error state, aborting"
            finished=1
        else
            potential=$(( $potential + 1 ))
        fi
    done

    if [ ${potential} -lt 1 ]; then
        log "No more instances!"
        finished=1
    fi

    # This timeout is way too long, and often doesn't need to be this
    # generous, but then again sometimes it does. Its yet another thing I
    # should clamp down one day when CI is a bit more under control.
    now=$(date +%s)
    elapsed=$(( ${now} - ${started} ))
    log "Time elapsed: ${elapsed} seconds"
    if [ ${elapsed} -gt 1200 ]; then
        log "Timed out!"
        finished=1
    fi

    if [ ${finished} -lt 1 ]; then
        sleep 30
    fi
done

# List blobs again
echo
log "=== Listing blobs ==="
sf-client blob list

# Ensure we made instances and they started ok
echo
log "=== Boot checks ==="
echo
sf-client instance list
echo
if [ $(sf-client instance list | grep -c created) -lt 1 ]; then
    log "No instances in created state"
    exit 1
fi

# Ensure all instances are now created
echo
failed=$(sf-client --json instance list | jq --raw-output '.instances | .[] | select(.state != "created") | "\(.uuid), \(.name), \(.state)"')
if [ "$failed" != "" ]; then
    log "Some instances failed to start"
    exit 1
fi
log "Instances are in correct state"

# Determine which node is the current cluster maintenance node
echo
log "=== Terminate cluster maintenance node, stop another node ==="

# Two nodes are off limits as victims:
#
# The script's own host -- the script dies when its host halts,
# leaving the CI runner's outer SSH waiting on a connection that will
# never close (no keepalive) until the 60-minute job budget burns out.
#
# The network node -- the cluster-wide networknode-* work queues are
# drained only by the net-worker on the node with the network role
# (see the single-worker safety invariant in
# shakenfist/daemons/network/workitem.py), and there is no failover
# for that role. Stopping and deleting the network node strands every
# subsequently enqueued remove_dhcp_lease cleanup operation, and the
# resulting OperationTimeout tracebacks from sf-cluster and sf-net
# fail the forbidden-strings log check.
#
# Use SHAKENFIST_NODE_NAME -- the SF-level node name registered via
# `--node-name` -- rather than `hostname`: the kernel hostname is
# whatever cloud-init wrote at provision time and does not have to
# match. The two diverged in the smoke CI environment, the guard
# silently never fired, and the script halted its own host.
#
# SHAKENFIST_NODE_NAME lives in /etc/sf/config (the systemd
# EnvironmentFile read by the SF daemons). The workflow sources
# /etc/sf/sfrc before invoking this script, but sfrc only exports
# client-auth variables; the node name is not in it. Source the
# config file directly here so the lookup is self-contained.
if [ ! -r /etc/sf/config ]; then
    log "/etc/sf/config not readable -- cannot determine SF node name. Aborting."
    exit 1
fi
. /etc/sf/config
script_host="${SHAKENFIST_NODE_NAME}"
if [ -z "${script_host}" ]; then
    log "SHAKENFIST_NODE_NAME not set in /etc/sf/config. Aborting."
    exit 1
fi

network_node=$(sf-client --json node list | jq --raw-output \
    '.[] | select(.is_network_node == true) | .name' | head -1)
log "Script host is ${script_host}; network node is ${network_node}"

# The maintainer is hard-halted below, so it must not be the script
# host or the network node. Election is first-acquire-wins on a
# cluster lock so the same node holds the role for the lifetime of a
# fresh cluster, but a `sudo systemctl restart sf-cluster` on the
# holder releases the lock and lets another candidate acquire it. The
# lease is 60 s, so we sleep 90 s -- comfortably past expiry plus a
# couple of refresh cycles -- and then re-read the role. sf-cluster
# runs on every node, so an ineligible node can win again; retry a
# few times before giving up.
maintainer=$(sf-client --json node list | jq --raw-output '.[] | select(.is_cluster_maintainer) | .name')
attempts=0
while [[ "${maintainer}" == "${script_host}" || "${maintainer}" == "${network_node}" ]]; do
    attempts=$((attempts + 1))
    if [ ${attempts} -gt 5 ]; then
        log "No eligible maintainer after ${attempts} re-elections; aborting"
        exit 1
    fi
    log "Maintainer ${maintainer} is the script host or network node; forcing re-election"
    # Restart sf-cluster on BOTH ineligible nodes, not just the current
    # holder. A restarted daemon re-enters the election a couple of
    # seconds behind the standing candidates, so taking both ineligible
    # nodes out of the race at once means the freed lock almost always
    # lands on an eligible node -- restarting only the holder re-raced
    # the same draw with the other ineligible node still holding its
    # standing attempt cadence (issue 3663).
    for ineligible in $(echo -e "${script_host}\n${network_node}" | sort -u); do
        if [ "${ineligible}" == "${script_host}" ]; then
            sudo systemctl restart sf-cluster
        else
            sudo ssh -o StrictHostKeyChecking=no debian@${ineligible} \
                "sudo systemctl restart sf-cluster"
        fi
    done
    log "Pausing for cluster lock to expire and be re-acquired..."
    sleep 90
    maintainer=$(sf-client --json node list | jq --raw-output '.[] | select(.is_cluster_maintainer) | .name')
    log "New maintainer: ${maintainer}"
done

# The graceful-stop victim must equally not be the maintainer (it is
# already being halted), the script host, or the network node.
other_victim=$(sf-client --json node list | jq --raw-output \
    --arg script_host "${script_host}" --arg network_node "${network_node}" \
    '.[] | select(.is_cluster_maintainer != true and .is_network_node != true and .name != $script_host and .name != $network_node) | .name' | head -1)
if [ -z "${other_victim}" ]; then
    log "No eligible node to gracefully stop. Aborting."
    exit 1
fi

log "Will hard stop the cluster maintainer, ${maintainer}"

# Capture node UUIDs while sf-client can still resolve the names; we need
# these later to query the work_queue table, which is keyed on node UUID.
maintainer_uuid=$(sf-client --json node show ${maintainer} | jq --raw-output ".uuid")
other_victim_uuid=$(sf-client --json node show ${other_victim} | jq --raw-output ".uuid")

# Resolve the victim's under-cloud instance uuid from the
# ci-environment.sh map (sf1_uuid, sf2_uuid, ...). The script host can
# never be the victim, so the sfN entries are sufficient, but check the
# lookup actually resolved before pulling the trigger.
maintainer_uc_var="${maintainer//-/_}_uuid"
maintainer_uc_uuid="${!maintainer_uc_var}"
if [ -z "${maintainer_uc_uuid}" ]; then
    log "No under-cloud instance uuid for ${maintainer} (${maintainer_uc_var} is unset). Aborting."
    exit 1
fi

# Terminate ${maintainer} uncleanly, from the outside. See the
# under-cloud kill comment above for why this must be an under-cloud
# poweroff rather than any in-guest halt or poweroff variant.
log "Terminating ${maintainer} via the under-cloud (instance ${maintainer_uc_uuid})"
if ! undercloud_client instance poweroff "${maintainer_uc_uuid}"; then
    log "Under-cloud poweroff of ${maintainer} failed. Aborting."
    exit 1
fi
echo

# Stop SF on ${other_victim}
log "Will gracefully stop another node, ${other_victim}"
sudo ssh -o StrictHostKeyChecking=no debian@${other_victim} \
    "sudo systemctl stop sf.target"
echo

# Wait for SF to actually stop
echo "Copy a helper script to ${other_victim}"
cat - > /tmp/other-target-script << EOF
echo "Target:"
systemctl list-units -all sf.target
echo
echo "Services:"
systemctl list-units -all | grep sf | grep -v sf-agent | grep service || true
EOF
chmod ugo+rx /tmp/other-target-script
sudo scp -o StrictHostKeyChecking=no /tmp/other-target-script \
    debian@${other_victim}:/tmp/other-target-script
echo

log "=== Wait for ${other_victim} to stop ==="
started=$(date +%s)
finished=0
while [ ${finished} -lt 1 ]; do
    log "Status check..."
    sudo ssh -o StrictHostKeyChecking=no debian@${other_victim} \
        sudo /tmp/other-target-script | tee /tmp/other-target-script.out
    active=$( egrep -c "( active|deactivating)" /tmp/other-target-script.out || true )
    failed=$( grep -c "failed" /tmp/other-target-script.out || true )

    if [ ${failed} -gt 0 ]; then
        log "A unit failed to gracefully stop!"
        exit 1
    fi

    if [ ${active} -lt 1 ]; then
        log "No more running services!"
        finished=1
    fi

    now=$(date +%s)
    elapsed=$(( ${now} - ${started} ))
    log "Time elapsed: ${elapsed} seconds"
    if [ ${elapsed} -gt 300 ]; then
        log "Timed out!"
        finished=1
    fi

    if [ ${finished} -lt 1 ]; then
        sleep 30
    fi
done

# Ensure SF really stopped on ${other_victim}. The listing is fetched once and
# filtered here rather than remotely, so that the filter's own command line
# cannot appear in the listing it is filtering -- which is what the old
# check's trailing `grep -v grep` was for.
leftovers=$(sudo ssh -o StrictHostKeyChecking=no debian@${other_victim} \
    'sudo ps -ef' | sf_processes)
running_count=$(echo -n "${leftovers}" | grep -c . || true)
if [ ${running_count} -gt 0 ]; then
    log "SF failed to stop on ${other_victim}, there are ${running_count} processes still running."
    log ""
    echo "${leftovers}"
    exit 1
fi

# Ensure another node is now the maintenance node. The cluster
# maintenance lock has a 60s lease, so we wait 90s here -- comfortably
# past the lease expiry plus a couple of refresh cycles -- before
# expecting a candidate to have stolen the dead maintainer's lock.
echo
log "=== Cluster maintenance failover check ==="
log "Pausing for maintenance node failover..."
sleep 90
new_maintainer=$(sf-client --json node list | jq --raw-output '.[] | select(.is_cluster_maintainer) | .name')
if [ "${maintainer}" == "${new_maintainer}" ]; then
    log "SF failed to select a new maintenance node"
    exit 1
fi

# Wait a bit
log "Pausing so nodes can be noticed as gone..."
sleep 480

# The whole point of the under-cloud kill is that the victim stays
# down. Check that explicitly so a future resurrection fails right
# here with a specific message, not ten minutes later as a generic
# missing-state check failure.
echo
log "=== Terminated node stayed down check ==="
uc_power=$(undercloud_client --json instance show "${maintainer_uc_uuid}" | \
    jq --raw-output '.power_state')
if [ "${uc_power}" != "off" ]; then
    log "Under-cloud power state for ${maintainer} is '${uc_power}', expected 'off'."
    log "The terminated victim was resurrected! See the under-cloud kill comment above."
    exit 1
fi
log "${maintainer} stayed down"

echo
log "=== Node state checks ==="
echo
sf-client node list
echo

# Ensure ${maintainer} is missing and ${other_victim} is stopped
echo
log "Check node state"
if [ $(sf-client --json node show ${maintainer} | jq --raw-output ".state") != "missing" ]; then
    echo "${maintainer} not in missing state"
    exit 1
fi
if [ $(sf-client --json node show ${other_victim} | jq --raw-output ".state") != "stopped" ]; then
    echo "${other_victim} not in stopped state"
    exit 1
fi
log "Nodes are in expected state"

# Delete node
echo
log "=== Delete nodes ==="
log "Deleting ${maintainer}"
sf-client node delete ${maintainer}
log "Deleting ${other_victim}"
sf-client node delete ${other_victim}

# Wait a bit
log "Pausing so node can be noticed as deleted..."
sleep 420

# Ensure ${maintainer} and ${other_victim} are now deleted
echo
log "=== Node state checks ==="
echo
sf-client node list
echo

log "Check node state"
if [ $(sf-client --json node show ${maintainer} | jq --raw-output ".state") != "deleted" ]; then
    echo "${maintainer} not in deleted state"
    exit 1
fi
if [ $(sf-client --json node show ${other_victim} | jq --raw-output ".state") != "deleted" ]; then
    echo "${other_victim} not in deleted state"
    exit 1
fi
log "Nodes are in expected state"

# Ensure the instances on ${maintainer} and ${other_victim} are now absent
echo
log "=== Instance state checks checks ==="
echo
sf-client instance list
echo

log "Ensure there are no instances from ${maintainer} present any more"
if [ $(sf-client instance list | grep -c ${maintainer}) -gt 0 ]; then
    log "Instances remain from ${maintainer}"
    exit 1
fi
log "Ensure there are no instances from ${other_victim} present any more"
if [ $(sf-client instance list | grep -c ${other_victim}) -gt 0 ]; then
    log "Instances remain from ${other_victim}"
    exit 1
fi
log "Instances in expected state"

# Ensure there are no queued jobs for ${maintainer} and ${other_victim}.
# Node-scoped queue names are '{node_uuid}-clusteroperation-{priority}' so
# we match by the UUID prefix we captured before the nodes were deleted.
# Cluster operation headers live in cluster_operations, keyed by node_uuid.
echo
log "=== Queue checks ==="
log "Ensure node queues have been cleared for ${maintainer}"
if [ $(sudo mysql -N shakenfist -e \
        "SELECT COUNT(*) FROM work_queue WHERE queue_name LIKE '${maintainer_uuid}-%'") -gt 0 ]; then
    log "Queue jobs remain for ${maintainer}"
fi
if [ $(sudo mysql -N shakenfist -e \
        "SELECT COUNT(*) FROM cluster_operations WHERE node_uuid='${maintainer_uuid}'") -gt 0 ]; then
    log "Cluster operations remain for ${maintainer}"
fi
log "Ensure node queues have been cleared for ${other_victim}"
if [ $(sudo mysql -N shakenfist -e \
        "SELECT COUNT(*) FROM work_queue WHERE queue_name LIKE '${other_victim_uuid}-%'") -gt 0 ]; then
    log "Queue jobs remain for ${other_victim}"
fi
if [ $(sudo mysql -N shakenfist -e \
        "SELECT COUNT(*) FROM cluster_operations WHERE node_uuid='${other_victim_uuid}'") -gt 0 ]; then
    log "Cluster operations remain for ${other_victim}"
fi
log "Queue jobs in expected state"

# Done
echo
log "=== Test complete ==="