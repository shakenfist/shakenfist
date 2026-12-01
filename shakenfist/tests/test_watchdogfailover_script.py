# Copyright 2026 Michael Still and contributors

"""The watchdog-to-lock-failover check in shakenfist/deploy/.

``watchdogfailovertests.py`` stalls the elected ``sf-cluster`` with
SIGSTOP and asserts that systemd kills and restarts it and that a
standby steals the cluster lock, timing both (issue 4964). It runs once
a week on the node lifecycle lane's own cluster and spends about six
minutes doing it, so a mistake in its parsing or in its arithmetic
would be discovered a long way from the change that caused it -- and a
mistake in its *undo* leaves that cluster with a daemon stopped forever
and no elected maintainer for the rest of the lane.

The decisions worth pinning here are the pure ones: what systemd's
output means, what the deployed unit arms, whether the journal blames
the watchdog, and how the two measurements compose into the worst case
the operator guide quotes. Each is exercised against the real
function. The script imports ``shakenfist_client``, which is not a test
dependency of this repository, so it is loaded by path with that one
import stubbed -- the same treatment ``test_noderesourcehealth_script``
gives its own subject.

The constants it and the cluster suite repeat from the server and from
sf.service are checked against their sources too, because a duplicated
constant which silently stops matching is how a check comes to measure
the wrong thing while still passing: a watchdog budget built from a
300s timeout which the unit no longer arms would pass this chain in any
state at all.
"""

import ast
import importlib.util
import os
import re
import sys
import types

import yaml

from shakenfist import constants
from shakenfist import locks
from shakenfist import mariadb
from shakenfist import node as sf_node
from shakenfist.daemons import daemon
from shakenfist.daemons.cluster import main as cluster_main
from shakenfist.tests import base


DEPLOY = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'deploy')
SCRIPT = os.path.join(DEPLOY, 'watchdogfailovertests.py')
SHELL = os.path.join(DEPLOY, 'nodelifecycletests.sh')
CLUSTER_TEST = os.path.join(
    DEPLOY, 'shakenfist_ci', 'cluster_ci_tests', 'test_watchdog_arming.py')
UNIT_TEMPLATE = os.path.join(
    DEPLOY, 'collection', 'roles', 'node', 'templates', 'sf.service')
UNIT_TASKS = os.path.join(
    DEPLOY, 'collection', 'roles', 'node', 'tasks', 'config.yml')


def _load_script():
    """Import the deploy-time script without shakenfist_client installed.

    Everything mutated here is put back: stestr runs the whole unit
    suite in one process, and a stubbed shakenfist_client left in
    sys.modules would be a trap for a later test rather than a
    convenience for this one. The deploy directory goes on the path
    because the script imports its sibling, which is how it runs for
    real -- nodelifecycletests.sh invokes it from that directory.
    """
    stub_names = ('shakenfist_client', 'shakenfist_client.apiclient',
                  'noderesourcehealthtests', 'watchdogfailovertests')
    saved = {name: sys.modules.get(name) for name in stub_names}
    path_added = DEPLOY not in sys.path

    try:
        client = types.ModuleType('shakenfist_client')
        apiclient = types.ModuleType('shakenfist_client.apiclient')
        apiclient.APIException = type('APIException', (Exception,), {})
        for name in ('InsufficientResourcesException',
                     'ResourceNotFoundException'):
            setattr(apiclient, name,
                    type(name, (apiclient.APIException,), {}))
        apiclient.ASYNC_PAUSE = 'pause'
        apiclient.Client = type(
            'Client', (), {'__init__': lambda self, *a, **kw: None})
        client.apiclient = apiclient
        sys.modules['shakenfist_client'] = client
        sys.modules['shakenfist_client.apiclient'] = apiclient
        if path_added:
            sys.path.insert(0, DEPLOY)

        spec = importlib.util.spec_from_file_location(
            'watchdogfailovertests', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        sys.modules['watchdogfailovertests'] = module
        spec.loader.exec_module(module)
        return module

    finally:
        if path_added and DEPLOY in sys.path:
            sys.path.remove(DEPLOY)
        for name, saved_module in saved.items():
            if saved_module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = saved_module


script = _load_script()


def _literal(value):
    """literal_eval, plus the ``frozenset({...})`` the CI tree spells sets as."""
    if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
            and value.func.id == 'frozenset' and len(value.args) == 1
            and not value.keywords):
        return frozenset(ast.literal_eval(value.args[0]))
    return ast.literal_eval(value)


def _module_constants(path, names):
    """Read module level literal assignments without importing the module.

    The cluster suite imports shakenfist_client, so a test in this
    repository cannot import it; ``test_noderesourcehealth_script.py``
    reads that tree with ``ast`` for the same reason.
    """
    with open(path) as f:
        tree = ast.parse(f.read())

    found = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in names:
                found[target.id] = _literal(node.value)

    missing = sorted(set(names) - set(found))
    if missing:
        raise AssertionError(
            '%s no longer defines %s' % (path, ', '.join(missing)))
    return found


def _unit_template():
    with open(UNIT_TEMPLATE) as f:
        return f.read()


def _branch_watchdog_seconds(template, item):
    """The WatchdogSec armed by the template branch for one daemon.

    The template is Jinja rather than a unit file, so the three arms
    are read by slicing between the branch markers. Anything cleverer
    would be a Jinja renderer, and the point of reading it at all is
    that the number in the deploy and the number in the CI tree must be
    the same one.
    """
    marker = '{%% if item == "%s" %%}' % item
    start = template.find(marker)
    if start < 0:
        marker = '{%% elif item == "%s" %%}' % item
        start = template.find(marker)
    if start < 0:
        raise AssertionError('sf.service has no branch for %r' % item)

    body = template[start + len(marker):]
    end = body.find('{%')
    match = re.search(r'WatchdogSec\s*=\s*(\d+)s', body[:end])
    if not match:
        raise AssertionError(
            'The sf.service branch for %r no longer arms WatchdogSec' % item)
    return int(match.group(1))


class SystemctlOutputTestCase(base.ShakenFistTestCase):
    """What systemd said, read the way the script reads it."""

    def test_properties_are_parsed(self):
        self.assertEqual(
            {'MainPID': '1234', 'ActiveState': 'active'},
            script.parse_show('MainPID=1234\nActiveState=active\n'))

    def test_a_value_may_contain_an_equals_sign(self):
        self.assertEqual(
            {'Environment': 'A=b'}, script.parse_show('Environment=A=b\n'))

    def test_a_line_without_an_equals_sign_is_not_a_property(self):
        self.assertEqual({}, script.parse_show('no properties here\n'))

    def test_no_output_at_all(self):
        # Which is what a command that could not run looks like. Every
        # caller polls, and reads an absent property as "no answer yet"
        # rather than as an answer about the unit.
        self.assertEqual({}, script.parse_show(''))

    def test_an_integer_property(self):
        self.assertEqual(7, script.show_int({'MainPID': '7'}, 'MainPID'))

    def test_a_missing_or_unparsable_integer_is_none(self):
        self.assertIsNone(script.show_int({}, 'MainPID'))
        self.assertIsNone(script.show_int({'MainPID': ''}, 'MainPID'))
        self.assertIsNone(
            script.show_int({'MainPID': 'banana'}, 'MainPID'))


class WatchdogArmedTestCase(base.ShakenFistTestCase):
    """Armed or not, without parsing a timespan.

    systemd pretty-prints WatchdogUSec as a timespan on some versions
    and as a raw microsecond count on others, and the script does not
    need the number -- it gets that from the unit text. What it must
    never do is read a formatting difference as a disarmed watchdog,
    because then the stall below would be waited out against a timeout
    that was never going to fire and the failure would name the wrong
    thing.
    """

    def test_a_timespan_is_armed(self):
        self.assertTrue(script.watchdog_armed({'WatchdogUSec': '5min'}))
        self.assertTrue(script.watchdog_armed({'WatchdogUSec': '1min 30s'}))

    def test_a_microsecond_count_is_armed(self):
        self.assertTrue(
            script.watchdog_armed({'WatchdogUSec': '300000000'}))

    def test_zero_is_disarmed(self):
        for value in ('0', '0s', '0us', 'infinity', ''):
            self.assertFalse(
                script.watchdog_armed({'WatchdogUSec': value}),
                '%r should read as disarmed' % value)

    def test_an_absent_property_is_disarmed(self):
        self.assertFalse(script.watchdog_armed({}))


class ConfiguredWatchdogSecondsTestCase(base.ShakenFistTestCase):
    """The deadline comes from the deployed unit, not from a constant."""

    def test_the_shape_sf_service_writes(self):
        self.assertEqual(
            300,
            script.configured_watchdog_seconds(
                '[Service]\nWatchdogSec=300s\nRestart=on-failure\n'))

    def test_a_bare_number_is_seconds(self):
        self.assertEqual(
            60, script.configured_watchdog_seconds('WatchdogSec=60\n'))

    def test_minutes(self):
        self.assertEqual(
            300, script.configured_watchdog_seconds('WatchdogSec=5min\n'))

    def test_a_drop_in_wins(self):
        # systemctl cat concatenates the unit and then its drop-ins, and
        # the later assignment is the one systemd uses. Reading the
        # first would measure the chain against a timeout the cluster
        # is not running.
        self.assertEqual(
            30,
            script.configured_watchdog_seconds(
                '# /etc/systemd/system/sf-cluster.service\n'
                'WatchdogSec=300s\n'
                '# /etc/systemd/system/sf-cluster.service.d/ci.conf\n'
                'WatchdogSec=30s\n'))

    def test_a_commented_assignment_is_not_one(self):
        self.assertIsNone(
            script.configured_watchdog_seconds('# WatchdogSec=300s\n'))

    def test_no_assignment_at_all(self):
        # Fatal in the script: with no deadline there is nothing to
        # measure against, which is a different finding from a chain
        # which ran slowly.
        self.assertIsNone(
            script.configured_watchdog_seconds('[Service]\nRestart=always\n'))


class JournalAttributionTestCase(base.ShakenFistTestCase):
    """Who killed the daemon, not merely that it came back.

    The restart alone does not say what caused it, so a cluster where
    something else restarts stalled daemons would pass the timing
    assertions while the link under test was dead.
    """

    def test_the_timeout_notice(self):
        self.assertTrue(script.journal_blames_the_watchdog(
            'sf-cluster.service: Watchdog timeout (limit 5min)!'))

    def test_the_unit_result(self):
        self.assertTrue(script.journal_blames_the_watchdog(
            "sf-cluster.service: Failed with result 'watchdog'."))

    def test_an_ordinary_restart_is_not_the_watchdog(self):
        self.assertFalse(script.journal_blames_the_watchdog(
            'sf-cluster.service: Succeeded.\nStarting Shaken Fist cluster '
            'daemon...\n'))

    def test_no_journal_output(self):
        self.assertFalse(script.journal_blames_the_watchdog(''))
        self.assertFalse(script.journal_blames_the_watchdog(None))


class ProcessStateTestCase(base.ShakenFistTestCase):
    """The stall has to be visible before anything else is asserted."""

    def test_a_stopped_process(self):
        self.assertTrue(script.process_is_stopped('T\n'))
        self.assertTrue(script.process_is_stopped('Tl\n'))
        self.assertTrue(script.process_is_stopped('  t  \n'))

    def test_a_running_process(self):
        for state in ('S', 'Ssl', 'R', 'Rl', 'D'):
            self.assertFalse(script.process_is_stopped(state),
                             '%r should not read as stopped' % state)

    def test_a_process_which_is_gone_is_not_stopped(self):
        # ps prints nothing for a pid it cannot find. That is a finding
        # of its own -- the daemon died rather than stalling -- and must
        # not read as a successful stall.
        self.assertFalse(script.process_is_stopped(''))
        self.assertFalse(script.process_is_stopped('\n'))


class LockAndNodeViewTestCase(base.ShakenFistTestCase):
    """Who holds the election, read from both surfaces."""

    def test_the_holder_and_its_pid(self):
        self.assertEqual(
            ('sf3', 1234),
            script.cluster_lock_holder(
                {'cluster/': {'node': 'sf3', 'pid': 1234},
                 'instance/abc': {'node': 'sf1', 'pid': 9}}))

    def test_an_unheld_lock_has_no_row(self):
        self.assertEqual((None, None), script.cluster_lock_holder({}))
        self.assertEqual((None, None), script.cluster_lock_holder(None))
        self.assertEqual(
            (None, None), script.cluster_lock_holder({'cluster/': None}))

    def test_the_maintainers_the_nodes_api_reports(self):
        nodes = [{'name': 'sf1'},
                 {'name': 'sf2', 'is_cluster_maintainer': True},
                 {'name': 'sf3', 'is_cluster_maintainer': False}]
        self.assertEqual(['sf2'], script.maintainer_names(nodes))

    def test_two_maintainers_are_both_reported(self):
        # Because the count is itself an assertion: that field is
        # computed from one lock row, so two of them means two rows
        # claiming one lookup key.
        nodes = [{'name': 'sf2', 'is_cluster_maintainer': True},
                 {'name': 'sf1', 'is_cluster_maintainer': True}]
        self.assertEqual(['sf1', 'sf2'], script.maintainer_names(nodes))

    def test_the_election_candidates(self):
        nodes = [{'name': 'sf1', 'daemon-cluster-state': 'daemon-running'},
                 {'name': 'sf2', 'daemon-cluster-state': 'daemon-stopped'},
                 {'name': 'sf3', 'daemon-cluster-state': 'daemon-running'},
                 {'name': 'sf4'}]
        self.assertEqual(['sf1', 'sf3'], script.cluster_daemon_nodes(nodes))

    def test_no_candidates_at_all(self):
        self.assertEqual([], script.cluster_daemon_nodes([]))
        self.assertEqual([], script.cluster_daemon_nodes(None))


class ComposedWorstCaseTestCase(base.ShakenFistTestCase):
    """The arithmetic the operator guide's worst case is made of.

    SIGSTOP freezes the lease refresher along with the main loop, so
    the lease lapses from the stall and the steal can land before the
    kill. A wedged main loop keeps refreshing until the kill, so its
    worst case is the kill followed by a whole lease. Getting this
    backwards would report a 70 second failover for a chain which takes
    six minutes, which is exactly the understatement issue 4964 was
    filed about.
    """

    def test_a_steal_before_the_kill_composes(self):
        self.assertEqual(370.0, script.composed_worst_case(305.0, 65.0))

    def test_a_steal_after_the_restart_stands_as_measured(self):
        # The refresher outlived the stall, so what was measured is
        # already the whole chain.
        self.assertEqual(360.0, script.composed_worst_case(305.0, 360.0))

    def test_the_boundary_is_the_measurement_itself(self):
        self.assertEqual(305.0, script.composed_worst_case(305.0, 305.0))


class RepeatedConstantsTestCase(base.ShakenFistTestCase):
    """Every value the script repeats, against the thing it repeats.

    The deadlines are arithmetic over the lease, the election poll and
    three systemd timeouts. A term which drifts from its source does
    not fail anything by itself; it quietly widens or narrows the
    window the weekly lane measures against, which is a measurement
    nobody can read.
    """

    def test_the_lease_and_the_election_poll(self):
        self.assertEqual(
            constants.CLUSTER_LOCK_LEASE_SECONDS, script.LEASE_SECONDS)
        self.assertEqual(locks.LEASE_SECONDS, script.LEASE_SECONDS)
        self.assertEqual(
            cluster_main.ELECTION_POLL_MAXIMUM_SECONDS,
            script.ELECTION_POLL_MAXIMUM_SECONDS)

    def test_the_unit_and_the_lock_key(self):
        self.assertEqual(
            '%s.service' % daemon.DAEMON_NAMES['cluster'], script.CLUSTER_UNIT)
        # The elected loop takes ClusterLock('cluster', None, None), and
        # this is the row key that produces -- which is what the admin
        # locks endpoint and is_cluster_maintainer both read.
        self.assertEqual(
            mariadb._cluster_lock_key('cluster', None, None),
            script.CLUSTER_LOCK_KEY)
        self.assertEqual(
            sf_node.Node.DAEMON_STATE_RUNNING, script.DAEMON_RUNNING)

    def test_the_systemd_timeouts_sf_service_sets(self):
        template = _unit_template()
        self.assertEqual(
            script.TEMPLATE_WATCHDOG_SECONDS,
            _branch_watchdog_seconds(template, 'cluster'),
            'sf.service no longer arms the watchdog the script expects for '
            'the elected daemon, so its budget is arithmetic about a '
            'timeout the cluster does not run.')

        stop = re.search(r'TimeoutStopSec\s*=\s*(\d+)s', template)
        restart = re.search(r'RestartSec\s*=\s*(\d+)\s*$', template,
                            re.MULTILINE)
        self.assertIsNotNone(stop, 'sf.service sets no TimeoutStopSec')
        self.assertIsNotNone(restart, 'sf.service sets no RestartSec')
        self.assertEqual(
            script.TIMEOUT_STOP_SECONDS, int(stop.group(1)),
            'The grace systemd allows between the watchdog SIGABRT and '
            'SIGKILL moved, so the restart budget is wrong by the '
            'difference.')
        self.assertEqual(
            script.RESTART_SECONDS, int(restart.group(1)),
            'RestartSec moved, so the restart budget is wrong by the '
            'difference.')

    def test_the_cleaner_shares_the_long_watchdog(self):
        # Not used by the script, but it is the other 300s arm and the
        # operator guide describes the pair. A cleaner quietly dropped
        # to 60s would be SIGABRTed mid-pass while holding the instance
        # placement lock.
        self.assertEqual(
            script.TEMPLATE_WATCHDOG_SECONDS,
            _branch_watchdog_seconds(_unit_template(), 'cleaner'))


class ClusterSuiteUnitListsTestCase(base.ShakenFistTestCase):
    """The armed and unarmed unit lists, against the deploy.

    ``cluster_ci_tests/test_watchdog_arming.py`` asserts that each unit
    in one list arms a watchdog and each unit in the other does not. Had
    it written those lists from memory, a daemon added to the deploy
    would be absent from both and nothing would ever check it -- which
    is the shape of the gap this issue is about, one level down.
    """

    def _installed_items(self):
        """The sf.service items ansible renders a unit for.

        The database node is conditional on node_is_database_node and
        has its own task, so it is added explicitly; sf-api has its own
        template and is in neither list.
        """
        with open(UNIT_TASKS) as f:
            tasks = yaml.safe_load(f)

        items = None
        for task in tasks:
            if task.get('name') == 'Write systemd units on remote host':
                items = task['with_items']
        if items is None:
            raise AssertionError(
                '%s no longer has the task which renders sf.service'
                % UNIT_TASKS)
        return set(items) | {'database'}

    def _excluded_items(self):
        """The items sf.service's last branch refuses to arm."""
        match = re.search(
            r'elif item not in \[([^\]]+)\]', _unit_template())
        if not match:
            raise AssertionError(
                'sf.service no longer excludes any item from the watchdog')
        return {name.strip().strip('"\'')
                for name in match.group(1).split(',')}

    def test_the_lists_are_the_deploys_own_split(self):
        found = _module_constants(
            CLUSTER_TEST, ('ARMED_UNITS', 'UNARMED_UNITS', 'ELECTED_UNIT',
                           'CLUSTER_LOCK_KEY', 'NODE_ACTIVE_STATES'))

        excluded = self._excluded_items()
        installed = self._installed_items()
        self.assertEqual(
            sorted('sf-%s.service' % i for i in installed - excluded),
            sorted(found['ARMED_UNITS']),
            'The cluster suite no longer asserts the watchdog on every '
            'daemon sf.service arms.')
        self.assertEqual(
            sorted('sf-%s.service' % i for i in excluded),
            sorted(found['UNARMED_UNITS']),
            'The cluster suite no longer asserts that the units sf.service '
            'deliberately leaves unarmed are still unarmed.')

    def test_the_cluster_suite_repeats_the_servers_values(self):
        found = _module_constants(
            CLUSTER_TEST, ('ELECTED_UNIT', 'CLUSTER_LOCK_KEY',
                           'NODE_ACTIVE_STATES'))
        self.assertEqual(script.CLUSTER_UNIT, found['ELECTED_UNIT'])
        self.assertEqual(script.CLUSTER_LOCK_KEY, found['CLUSTER_LOCK_KEY'])
        self.assertEqual(
            sorted(constants.NODE_ACTIVE_STATES),
            sorted(found['NODE_ACTIVE_STATES']))


class ShellInvocationTestCase(base.ShakenFistTestCase):
    """The lifecycle script actually runs the assertions.

    A deploy-time assertion script which nothing invokes reads as
    coverage while proving nothing, and the only place that would be
    noticed is a weekly lane nobody watches. Checked the same way
    ``test_noderesourcehealth_script.py`` checks its own: by reading the
    file that is supposed to call it.
    """

    def _shell(self):
        with open(SHELL) as f:
            return f.read()

    def test_the_script_is_invoked_and_its_failure_is_fatal(self):
        body = self._shell()
        self.assertIn(
            'if ! python3 watchdogfailovertests.py; then', body,
            'The lifecycle script must stop on a failed failover assertion; '
            'an unchecked invocation would let it pass.')

    def test_it_runs_before_the_lane_disturbs_the_election(self):
        # The lane's own exercises restart sf-cluster on two nodes to
        # force a re-election and then hard-kill the maintainer. Running
        # this check after any of that would stall an election already
        # in flux, and its controls would read as product faults.
        body = self._shell()
        invocation = body.index('python3 watchdogfailovertests.py')
        reelection = body.index('forcing re-election')
        creates = body.index('sf-client instance create')
        self.assertLess(
            invocation, reelection,
            'The failover check must run before the lane forces its own '
            're-election.')
        self.assertLess(
            invocation, creates,
            'The failover check must run before the lane places any '
            'instances, so the cluster it stalls is an idle one.')
