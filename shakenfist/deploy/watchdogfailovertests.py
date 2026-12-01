# Copyright 2026 Michael Still and contributors

"""Assertions for the watchdog-to-lock-failover chain, against a stalled daemon.

Issue 4964: the systemd watchdog exists so that a daemon which is still
running but has stopped making progress gets killed and restarted, and
so that a wedged elected ``sf-cluster`` lets its cluster lock move to a
standby. Every link of that chain had coverage of its own --
``shakenfist/tests/test_daemon_watchdog.py`` for the pet logic, the
lease protocol's unit tests for the steal, ``tools/ci_drain_check.sh``
in shakenfist/actions for a clean sf-api stop -- and nothing at all
touched more than one link. The chain is four links long and its
runtime is the sum of two timeouts nobody had ever observed together,
which is why the number in the operator guide was arithmetic rather
than a measurement.

This runs from nodelifecycletests.sh for the same reason
noderesourcehealthtests.py and apivalidationrollbacktests.py do: the
stestr cluster suite runs many tests concurrently against one shared
cluster, and this one leaves that cluster without an elected
maintenance daemon for a minute and SIGABRTs a daemon on one node. It
is also slow by construction -- ``WatchdogSec`` for ``sf-cluster`` is
300s and cannot be shortened without measuring something other than
what is deployed -- so it belongs in a weekly lane rather than in
anything which gates a merge. The cheap half of the same chain, that
every armed unit really is armed and that exactly one node holds the
lock, is ``cluster_ci_tests/test_watchdog_arming.py``, so the merge
queue still notices an arm which was lost.

The stall is ``SIGSTOP`` on the elected daemon's main process. What
that does and does not reproduce is worth being exact about, because
the issue's own sketch was not:

* It reproduces the watchdog link exactly. A stopped process emits no
  ``WATCHDOG=1``, so systemd kills it with SIGABRT at ``WatchdogSec``
  and ``Restart=on-failure`` brings it back -- the link which, if the
  unit ever lost its arm, would silently never happen.
* It does not reproduce a *wedged main loop*, because SIGSTOP freezes
  every thread, the lease refresher included. The real wedge keeps
  refreshing the lease from a live thread until the kill, which is the
  gap the watchdog was added to close; under SIGSTOP the lease lapses
  from the stall instead. So the failover measured here is bounded by
  the lease, and the real worst case is the two measurements composed:
  the kill, and then the steal. Both are printed, and the composition
  is what is asserted against the documented worst case.

Only shakenfist_client is imported from outside this directory, because
this runs from the deployed /srv/shakenfist/venv, which does not carry
the test tree's dependencies. ``sf_node_name()`` comes from the sibling
script rather than being copied: reading the SF node name out of
/etc/sf/config instead of asking the kernel for a hostname is the trap
which once had the lifecycle script halt its own host, and one tested
parser is better than two. The pure helpers here are exercised by
shakenfist/tests/test_watchdogfailover_script.py.
"""

import os
import re
import shlex
import subprocess
import sys
import time

from noderesourcehealthtests import sf_node_name
from shakenfist_client import apiclient


# The systemd EnvironmentFile the daemons read; SHAKENFIST_NODE_NAME in
# it is the SF-level node name, which need not be the kernel hostname.
SF_CONFIG = '/etc/sf/config'

# The elected daemon's unit, and the key its election lock is stored
# under -- shakenfist/daemons/cluster/main.py passes 'cluster' to
# ClusterLock, and the API reports the row as 'cluster/'.
CLUSTER_UNIT = 'sf-cluster.service'
CLUSTER_LOCK_KEY = 'cluster/'

# shakenfist.node.Node.DAEMON_STATE_RUNNING, as the nodes API spells a
# daemon's state in its 'daemon-<name>-state' field.
DAEMON_RUNNING = 'daemon-running'

# shakenfist.constants.CLUSTER_LOCK_LEASE_SECONDS, which
# locks.LEASE_SECONDS is, and the longest a candidate waits between
# acquire attempts (cluster/main.py ELECTION_POLL_MAXIMUM_SECONDS).
# Together they bound how long after the lease lapses a standby has the
# lock.
LEASE_SECONDS = 60
ELECTION_POLL_MAXIMUM_SECONDS = 7.5

# sf.service's TimeoutStopSec and RestartSec: how long systemd allows
# between the watchdog's SIGABRT and SIGKILL, and how long it waits
# before starting the unit again. The watchdog timeout itself is read
# from the deployed unit rather than hardcoded, so this measures what
# is installed; TEMPLATE_WATCHDOG_SECONDS is only what sf.service is
# expected to say, and is reported when the two disagree.
TIMEOUT_STOP_SECONDS = 30
RESTART_SECONDS = 5
TEMPLATE_WATCHDOG_SECONDS = 300

# Added to each deadline. These are failure deadlines, not settle
# waits: a healthy cluster never spends the slack, and the slack is
# what keeps a loaded under-cloud from reading as a broken chain.
SLACK_SECONDS = 60

# The poll interval, which is also this script's measurement
# resolution. Each poll costs one API read and one command on the
# victim, for about five minutes, so it is not free.
POLL_INTERVAL = 5

# How long the stall itself is given to show up in the victim's process
# table. SIGSTOP is synchronous for the signaller, so this is only the
# command round trip.
STALL_VISIBLE_TIMEOUT = 20

# The two views of the elected role -- the lock row and the nodes
# listing's is_cluster_maintainer -- are both read after the failover,
# and are allowed this long to agree. They are one read of one table
# apart, so disagreement past this is a real disagreement.
AGREEMENT_TIMEOUT = 30

# Command timeout for anything run on a node. Longer than any of these
# commands should take, short enough that a hung ssh does not eat a
# whole deadline in one poll.
COMMAND_TIMEOUT = 60

# systemctl reports a disarmed watchdog as a zero or infinite timespan.
# Anything else -- '5min', '300s', a raw microsecond count -- is armed.
# Only "armed or not" is read from systemd, so no timespan parsing is
# needed here; the number comes from the unit text instead.
WATCHDOG_DISARMED = frozenset({'', '0', '0s', '0us', 'infinity'})

# WatchdogSec as sf.service writes it, allowing the other spellings
# systemd would accept so that a reformatted unit is read rather than
# rejected.
WATCHDOG_SEC_RE = re.compile(
    r'^WatchdogSec\s*=\s*(\d+)\s*(s|sec|secs|seconds|m|min|mins|minutes)?$',
    re.IGNORECASE)
WATCHDOG_SEC_UNITS = {'m': 60, 'min': 60, 'mins': 60, 'minutes': 60}

# A process state letter which means "stopped". 'T' is SIGSTOP; 't' is
# the tracing stop, which nothing here should produce but which is
# equally not running.
STOPPED_STATES = frozenset({'T', 't'})


def log(msg):
    print(msg, flush=True)


def fail(msg):
    log('FAIL: %s' % msg)
    sys.exit(1)


def parse_show(text):
    """``systemctl show``'s KEY=VALUE lines as a dict.

    A value may itself contain '=', so the split is on the first one
    only. A line without one is not a property. Returns an empty dict
    for empty input, which is what a command that could not run looks
    like -- every caller polls, and treats an absent property as "no
    answer yet" rather than as an answer.
    """
    found = {}
    for line in text.splitlines():
        key, sep, value = line.partition('=')
        if not sep:
            continue
        found[key.strip()] = value.strip()
    return found


def show_int(show, key):
    """One ``systemctl show`` property as an int, or None."""
    try:
        return int(show.get(key, ''))
    except ValueError:
        return None


def watchdog_armed(show):
    """Whether systemd itself says the unit arms a watchdog."""
    return show.get('WatchdogUSec', '').strip().lower() \
        not in WATCHDOG_DISARMED


def configured_watchdog_seconds(unit_text):
    """The WatchdogSec the deployed unit arms, in seconds, or None.

    Read from ``systemctl cat``, so drop-ins are included and the later
    assignment wins -- which is how systemd resolves them, and is also
    what makes an override visible here rather than silently measured
    against the template's number. A commented assignment is not one.
    """
    found = None
    for line in unit_text.splitlines():
        match = WATCHDOG_SEC_RE.match(line.strip())
        if not match:
            continue
        found = int(match.group(1)) * WATCHDOG_SEC_UNITS.get(
            (match.group(2) or '').lower(), 1)
    return found


def journal_blames_the_watchdog(text):
    """Whether the journal attributes the unit's death to the watchdog.

    Checked because the restart alone does not say what caused it. If
    something other than the watchdog -- a deploy, an operator, a
    supervisor nobody remembered -- restarts a stalled daemon, the
    timing assertions would pass while the link under test was dead.
    Both of the shapes systemd logs are accepted: the timeout notice
    and the unit result.
    """
    lowered = (text or '').lower()
    return ('watchdog timeout' in lowered
            or "result 'watchdog'" in lowered
            or 'result=watchdog' in lowered)


def process_is_stopped(ps_output):
    """Whether ``ps -o stat=`` reported a stopped process.

    The state is the first letter of the field; the rest are modifiers
    ('l' for multi-threaded, '+' for foreground). Empty output means ps
    found no such process, which is not stopped -- it is gone, and the
    caller has something else to say about that.
    """
    fields = (ps_output or '').split()
    if not fields:
        return False
    return fields[0][0] in STOPPED_STATES


def cluster_lock_holder(existing_locks):
    """(node, pid) for the cluster maintenance lock, or (None, None).

    An unheld lock has no row at all, so an absent key and a row
    without a node both read as nobody holding it.
    """
    row = (existing_locks or {}).get(CLUSTER_LOCK_KEY) or {}
    return row.get('node'), row.get('pid')


def maintainer_names(nodes):
    """Every node the nodes API flags as the cluster maintainer.

    A list rather than a single name because the number of them is
    itself an assertion: that field is computed from the one lock row,
    so two of them would mean two rows claiming one key.
    """
    return sorted(n['name'] for n in nodes or []
                  if n.get('is_cluster_maintainer') and n.get('name'))


def cluster_daemon_nodes(nodes):
    """Every node reporting a running sf-cluster daemon.

    These are the election's candidates, and there has to be more than
    the victim among them for a failover to have anywhere to go.
    """
    return sorted(n['name'] for n in nodes or []
                  if n.get('daemon-cluster-state') == DAEMON_RUNNING
                  and n.get('name'))


def composed_worst_case(restart_elapsed, failover_elapsed):
    """The worst case for a real wedge, from the two measurements.

    Under SIGSTOP the lease refresher freezes with the main loop, so
    the lease lapses from the stall and the steal can land before the
    kill does. A wedged main loop keeps refreshing until the kill, so
    its worst case is the kill followed by a whole lease -- the sum of
    the two numbers measured here. When the steal landed after the
    restart the refresher outlived the stall and the measurement is
    already the whole chain, so it stands as it is.
    """
    if failover_elapsed < restart_elapsed:
        return restart_elapsed + failover_elapsed
    return failover_elapsed


def run(args, check=True):
    """Run a command locally, returning its stdout.

    A command which times out is reported as having no output, which
    every polling caller reads as "no answer yet"; with check set it is
    fatal, like any other failure.
    """
    try:
        result = subprocess.run(args, capture_output=True, text=True,
                                timeout=COMMAND_TIMEOUT)
    except subprocess.TimeoutExpired:
        if check:
            fail('%s did not finish within %d seconds'
                 % (' '.join(args), COMMAND_TIMEOUT))
        return ''

    if check and result.returncode != 0:
        fail('%s exited %d\n  stdout: %s\n  stderr: %s'
             % (' '.join(args), result.returncode, result.stdout,
                result.stderr))
    return result.stdout


def node_run(node_name, command, local, check=True):
    """Run a shell command as root on a cluster node.

    Locally when the node is this host -- unlike the storage fault in
    noderesourcehealthtests.py, the victim here is whichever node holds
    the election and that can perfectly well be this one; stalling the
    local sf-cluster is harmless, because the assertions talk to sf-api
    rather than to it. Otherwise ``sudo ssh`` to ``debian@<node>`` over
    the management mesh, the same channel nodelifecycletests.sh uses.
    """
    if local:
        return run(['sudo', 'bash', '-c', command], check=check)
    return run([
        'sudo', 'ssh', '-o', 'StrictHostKeyChecking=no',
        '-o', 'UserKnownHostsFile=/dev/null', '-o', 'LogLevel=ERROR',
        '-o', 'ConnectTimeout=10', 'debian@%s' % node_name, '--',
        'sudo bash -c %s' % shlex.quote(command)], check=check)


def unit_show(node_name, local, check=True):
    """The unit properties this script reads, as a dict."""
    return parse_show(node_run(
        node_name,
        'systemctl show -p MainPID -p ActiveState -p WatchdogUSec '
        '-p NRestarts %s' % CLUSTER_UNIT, local, check=check))


def assert_controls(client, nodes, victim, victim_pid, local):
    """Everything the stall is supposed to change is true beforehand.

    Each of these is a control. "A standby holds the lock afterwards"
    says nothing if there was no standby; "systemd restarted it" says
    nothing if the unit never armed a watchdog, because then the
    timeout would simply have been this script's own patience; and
    stalling a process which is not the one holding the lock would
    prove nothing about the lock at all.
    """
    candidates = cluster_daemon_nodes(nodes)
    if len(candidates) < 2:
        # A failure, not a skip. Every topology this lane runs against
        # has five nodes and sf-cluster is deployed to all of them, so
        # having no standby means the topology or the deploy changed
        # under us, and the failover assertion would otherwise pass
        # having waited for something that could not happen.
        fail('Only %s report a running sf-cluster, so there is no standby '
             'for the lock to fail over to' % (candidates or 'no nodes'))
    log('OK: the election has %d candidates: %s'
        % (len(candidates), ', '.join(candidates)))

    maintainers = maintainer_names(nodes)
    if maintainers != [victim]:
        fail('The cluster/ lock is held by %s but the nodes API flags %s as '
             'the maintainer, so the two views of the elected role already '
             'disagree' % (victim, maintainers or 'nobody'))
    log('OK: %s holds the cluster/ lock and is the reported maintainer'
        % victim)

    show = unit_show(victim, local)
    if show.get('ActiveState') != 'active':
        fail('%s on %s is %r, not active, before the stall'
             % (CLUSTER_UNIT, victim, show.get('ActiveState')))

    main_pid = show_int(show, 'MainPID')
    if not main_pid:
        fail('%s on %s reports no main process (MainPID=%r)'
             % (CLUSTER_UNIT, victim, show.get('MainPID')))
    if victim_pid != main_pid:
        fail('The cluster/ lock on %s names pid %r, but %s runs as pid %d. '
             'Only the elected sf-cluster takes that lock, so stalling the '
             'unit would not stall the holder'
             % (victim, victim_pid, CLUSTER_UNIT, main_pid))
    log('OK: the lock holder is %s main process %d' % (CLUSTER_UNIT, main_pid))

    if not watchdog_armed(show):
        fail('systemd reports WatchdogUSec=%r for %s on %s, so nothing will '
             'kill it however long it stops petting. The arm is sf.service\'s '
             'cluster branch' % (show.get('WatchdogUSec'), CLUSTER_UNIT,
                                 victim))

    watchdog_seconds = configured_watchdog_seconds(
        node_run(victim, 'systemctl cat %s' % CLUSTER_UNIT, local))
    if not watchdog_seconds:
        fail('The unit text for %s on %s carries no WatchdogSec this script '
             'can read, so there is no deadline to measure against'
             % (CLUSTER_UNIT, victim))
    if watchdog_seconds != TEMPLATE_WATCHDOG_SECONDS:
        # Not fatal: the deployed value is the one under test, and an
        # override is a legitimate thing for an operator to have. Said
        # out loud so a measurement taken against a different timeout
        # is not read as a measurement of the shipped one.
        log('NOTE: %s on %s arms WatchdogSec=%ds, where sf.service ships '
            '%ds. The deadlines below follow the deployed value.'
            % (CLUSTER_UNIT, victim, watchdog_seconds,
               TEMPLATE_WATCHDOG_SECONDS))
    log('OK: %s on %s arms a %ds watchdog'
        % (CLUSTER_UNIT, victim, watchdog_seconds))

    return main_pid, watchdog_seconds


def stall(victim, pid, local):
    """SIGSTOP the elected daemon and wait for the stop to be visible."""
    node_run(victim, 'kill -STOP %d' % pid, local)
    deadline = time.time() + STALL_VISIBLE_TIMEOUT
    while time.time() < deadline:
        if process_is_stopped(node_run(
                victim, 'ps -o stat= -p %d' % pid, local, check=False)):
            return
        time.sleep(1)
    fail('pid %d on %s is not stopped %d seconds after SIGSTOP, so whatever '
         'happens next is not a stalled daemon being killed'
         % (pid, victim, STALL_VISIBLE_TIMEOUT))


def resume(victim, local):
    """Undo the stall, and leave sf-cluster running whatever happened.

    Signals the unit rather than the pid, so a pid systemd has already
    reaped and reused cannot be resumed by mistake. On the happy path
    the unit's process is the restarted one and SIGCONT is a no-op; on
    the path where the watchdog never fired it is the still-stopped
    original, and resuming it is the difference between a failed
    assertion and a cluster with no elected maintainer for the rest of
    the lane. Nothing here may raise or exit: on the failure path it
    must not replace the diagnosis with its own.
    """
    node_run(victim, 'systemctl kill --signal=CONT %s' % CLUSTER_UNIT, local,
             check=False)
    state = node_run(victim, 'systemctl is-active %s' % CLUSTER_UNIT, local,
                     check=False).strip()
    if state != 'active':
        log('WARNING: %s on %s is %r after the stall; restarting it so the '
            'rest of this job has an election to join'
            % (CLUSTER_UNIT, victim, state or 'unknown'))
        node_run(victim, 'systemctl restart %s' % CLUSTER_UNIT, local,
                 check=False)


def await_chain(client, victim, victim_pid, local, started, budget):
    """Watch for the restart and the lock steal, and time both.

    One loop for both links, because they are concurrent and each is a
    measurement rather than a step: polling them in sequence would
    charge whichever was watched second the other's waiting time. The
    poll interval is the resolution, and the command round trip is on
    top of it.
    """
    deadline = started + budget
    restart_elapsed = None
    failover_elapsed = None
    new_holder = None
    last_state = None

    while time.time() < deadline:
        if restart_elapsed is None:
            show = unit_show(victim, local, check=False)
            pid = show_int(show, 'MainPID')
            last_state = show.get('ActiveState')
            if pid and pid != victim_pid and last_state == 'active':
                restart_elapsed = time.time() - started
                log('  ... %s on %s is active again as pid %d after %.1fs '
                    '(NRestarts=%s)'
                    % (CLUSTER_UNIT, victim, pid, restart_elapsed,
                       show.get('NRestarts')))

        if failover_elapsed is None:
            try:
                holder, holder_pid = cluster_lock_holder(
                    client.get_existing_locks())
            except apiclient.APIException as e:
                # One refused read is not an answer about the lock.
                log('  ... could not read the lock table: %s' % e)
                holder = None
            if holder and holder != victim:
                failover_elapsed = time.time() - started
                new_holder = holder
                log('  ... the cluster/ lock is held by %s (pid %s) after '
                    '%.1fs' % (holder, holder_pid, failover_elapsed))

        if restart_elapsed is not None and failover_elapsed is not None:
            break
        time.sleep(POLL_INTERVAL)

    return restart_elapsed, failover_elapsed, new_holder, last_state


def await_agreement(client, victim, new_holder):
    """The operator-visible view of the role agrees with the lock row."""
    deadline = time.time() + AGREEMENT_TIMEOUT
    maintainers = None
    while time.time() < deadline:
        try:
            maintainers = maintainer_names(client.get_nodes())
        except apiclient.APIException as e:
            log('  ... could not list nodes: %s' % e)
        else:
            if len(maintainers) == 1 and maintainers[0] != victim:
                log('OK: the nodes API reports %s as the cluster maintainer'
                    % maintainers[0])
                return
        time.sleep(POLL_INTERVAL)
    fail('%d seconds after the cluster/ lock moved to %s, the nodes API '
         'reports %s as the maintainer. is_cluster_maintainer is computed '
         'from that one row, so this is the two views disagreeing'
         % (AGREEMENT_TIMEOUT, new_holder, maintainers or 'nobody'))


def main():
    if not os.access(SF_CONFIG, os.R_OK):
        fail('%s is not readable, so this script cannot tell which node it '
             'is running on' % SF_CONFIG)
    with open(SF_CONFIG) as f:
        script_host = sf_node_name(f.read())
    if not script_host:
        fail('SHAKENFIST_NODE_NAME is not set in %s' % SF_CONFIG)

    # Configured from the environment, the way every other CI client is
    # (sfrc: SHAKENFIST_API_URL, SHAKENFIST_NAMESPACE, SHAKENFIST_KEY).
    client = apiclient.Client(async_strategy=apiclient.ASYNC_PAUSE)
    nodes = client.get_nodes()
    victim, victim_lock_pid = cluster_lock_holder(client.get_existing_locks())
    if not victim:
        fail('No node holds the %s lock, so there is no elected sf-cluster '
             'to stall' % CLUSTER_LOCK_KEY)

    local = victim == script_host
    log('Script host is %s; the elected sf-cluster is on %s (%s)'
        % (script_host, victim, 'this host' if local else 'over the mesh'))

    victim_pid, watchdog_seconds = assert_controls(
        client, nodes, victim, victim_lock_pid, local)

    # The restart is bounded by the watchdog, the stop grace systemd
    # allows between SIGABRT and SIGKILL, and RestartSec. The whole
    # chain adds a lease and the longest a standby waits between
    # acquire attempts on top of that.
    restart_budget = (watchdog_seconds + TIMEOUT_STOP_SECONDS
                      + RESTART_SECONDS + SLACK_SECONDS)
    chain_budget = (watchdog_seconds + TIMEOUT_STOP_SECONDS + RESTART_SECONDS
                    + LEASE_SECONDS + ELECTION_POLL_MAXIMUM_SECONDS
                    + SLACK_SECONDS)

    log('=== Stalling %s (pid %d) on %s ==='
        % (CLUSTER_UNIT, victim_pid, victim))
    log('Budgets: restart within %ds, the whole chain within %.1fs'
        % (restart_budget, chain_budget))

    try:
        stall(victim, victim_pid, local)
        started = time.time()
        log('OK: pid %d is stopped; it will emit no more keepalives'
            % victim_pid)

        restart_elapsed, failover_elapsed, new_holder, last_state = \
            await_chain(client, victim, victim_pid, local, started,
                        chain_budget)
    finally:
        resume(victim, local)

    if restart_elapsed is None:
        fail('systemd did not restart %s on %s within %.0f seconds of it '
             'stopping its keepalives (it is %r). The watchdog is armed, so '
             'either it is not being honoured or the daemon kept petting '
             'while stopped' % (CLUSTER_UNIT, victim, chain_budget,
                                last_state or 'unreadable'))
    if restart_elapsed > restart_budget:
        fail('%s on %s took %.1fs to be killed and restarted, past the %ds '
             'budget for a %ds watchdog'
             % (CLUSTER_UNIT, victim, restart_elapsed, restart_budget,
                watchdog_seconds))
    log('OK: the stalled %s was killed and restarted in %.1fs'
        % (CLUSTER_UNIT, restart_elapsed))

    # From the stall rather than a line count, and the first lines of
    # that range rather than the last: the stalled process logs nothing
    # while it is stopped, so the kill and the restart are at the
    # *start* of the window and the restarted daemon's own output is
    # after them. Bounded so that a chatty restart does not send a
    # journal across the mesh.
    journal = node_run(
        victim, 'journalctl -u %s --since @%d --no-pager | head -n 400'
        % (CLUSTER_UNIT, int(started) - 1), local, check=False)
    if not journal_blames_the_watchdog(journal):
        fail('The journal for %s on %s since the stall does not attribute '
             'its death to the watchdog, so something else restarted it and '
             'this measures that instead:\n%s'
             % (CLUSTER_UNIT, victim, journal.strip() or '(no output)'))
    log('OK: the journal attributes the kill to the watchdog')

    if failover_elapsed is None:
        # Two things look like this and they are worth telling apart by
        # hand, because nothing here can: the lease never lapsed, or it
        # lapsed and the victim's own restarted daemon won the election
        # back before any standby's next attempt. The second is why the
        # restarted candidate idles before its first acquire (issue
        # 3663), so a run which lands there is a finding about that
        # rather than about the lease.
        holder, holder_pid = cluster_lock_holder(client.get_existing_locks())
        fail('No node other than %s held the %s lock within %.0f seconds of '
             'the stall; it is now held by %r (pid %s). Either the lease '
             'never lapsed, or %s won its own election back before a standby '
             'tried' % (victim, CLUSTER_LOCK_KEY, chain_budget, holder,
                        holder_pid, victim))
    await_agreement(client, victim, new_holder)

    composed = composed_worst_case(restart_elapsed, failover_elapsed)
    if composed > chain_budget:
        fail('The failover chain composes to %.1fs, past its %.1fs budget '
             '(watchdog %ds + stop %ds + restart %ds + lease %ds + election '
             '%.1fs + %ds slack)'
             % (composed, chain_budget, watchdog_seconds,
                TIMEOUT_STOP_SECONDS, RESTART_SECONDS, LEASE_SECONDS,
                ELECTION_POLL_MAXIMUM_SECONDS, SLACK_SECONDS))

    log('=== Measurements (resolution: one %ds poll plus a command round '
        'trip) ===' % POLL_INTERVAL)
    log('MEASURED: systemd killed and restarted the stalled %s after %.1fs '
        '(WatchdogSec=%ds)' % (CLUSTER_UNIT, restart_elapsed,
                               watchdog_seconds))
    log('MEASURED: the %s lock moved from %s to %s after %.1fs'
        % (CLUSTER_LOCK_KEY, victim, new_holder, failover_elapsed))
    if failover_elapsed < restart_elapsed:
        log('MEASURED: the steal landed before the kill, so SIGSTOP froze '
            'the lease refresher too and the lease lapsed from the stall. A '
            'wedged main loop refreshes until the kill, so its worst case '
            'is the two composed: %.1fs of a %.1fs budget'
            % (composed, chain_budget))
    else:
        log('MEASURED: the steal landed after the restart, so the refresher '
            'outlived the stall and %.1fs is the chain end to end, of a '
            '%.1fs budget' % (composed, chain_budget))
    log('Watchdog lock failover assertions passed')


if __name__ == '__main__':
    main()
