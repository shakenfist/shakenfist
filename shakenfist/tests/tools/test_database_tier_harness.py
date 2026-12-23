# Copyright 2026 Michael Still and contributors

"""Tests for shakenfist/deploy/shakenfist_ci/load_budget.py.

The functional CI idle-load check needs a running database tier, but the
budget handling underneath it does not, and it is worth pinning down here
where it runs on every commit rather than only when a cluster gets built.

The assertion which matters is the parity one. The CI suite is standalone
-- it imports the client and nothing from the server -- so it evaluates the
budget's model itself rather than importing BudgetEntry. Two implementations
of the same arithmetic is exactly how a check and the thing it checks stop
agreeing about what normal is, so this asserts they produce the same answer
for every entry in the shipped budget, at four cluster shapes.
"""

import ast
import importlib.util
import json
import os
import textwrap
import tomllib
from unittest import mock

from shakenfist import config
from shakenfist.schema import database_load_budget
from shakenfist.tests import base


def _load_harness():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    root = os.path.dirname(os.path.dirname(here))
    path = os.path.join(root, 'shakenfist', 'deploy', 'shakenfist_ci',
                        'load_budget.py')
    spec = importlib.util.spec_from_file_location('ci_load_budget', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


harness = _load_harness()

# The operations tools/ci_headroom_probe.py's sampling produces, one per
# node per sample, which have no api entry in the budget. Bound once
# because both halves of test_the_headroom_probe_pairs_are_exempt read it
# and a drift between them would quietly stop testing the caller scoping.
PROBE_OPERATIONS = ('GetAllNodeDaemonStates', 'GetNode', 'GetNodeAttributes',
                    'GetNodeMetrics')


def _repository_root():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.dirname(os.path.dirname(here))


def _sleeping_loops(tree):
    """Every loop in a parsed module which calls something named sleep().

    Shared by the two derivation tests below, which both start from "does
    this file still poll?" and then ask different follow-up questions about
    the loops that do.
    """
    found = []
    for loop in ast.walk(tree):
        if not isinstance(loop, (ast.While, ast.For)):
            continue
        for node in ast.walk(loop):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == 'sleep'):
                found.append(loop)
                break
    return found


def _parse(*parts):
    with open(os.path.join(_repository_root(), *parts), encoding='utf-8') as f:
        return ast.parse(f.read())


def _daemon_modules():
    """Every daemon name which has a module behind it, and its path.

    Read from the console scripts in pyproject.toml, because that is what
    actually decides which module a daemon name runs -- and it is where
    the mapping stops being the identity, sf-net being
    shakenfist.daemons.network. A name in Node.VALID_DAEMONS with no entry
    here has no daemon module at all: sf-api is gunicorn over
    external_api, and eventlog and checksums are names nothing implements.
    """
    root = _repository_root()
    with open(os.path.join(root, 'pyproject.toml'), 'rb') as f:
        scripts = tomllib.load(f)['project']['scripts']

    modules = {}
    for script, target in scripts.items():
        module = target.split(':')[0]
        if not script.startswith('sf-'):
            continue
        if not module.startswith('shakenfist.daemons.'):
            continue
        modules[script[len('sf-'):]] = os.path.join(
            root, *module.split('.')) + '.py'
    return modules


def _daemons_which_poll():
    """The daemons whose loop reaches Daemon.check_daemon_state().

    Parsed rather than imported, because importing a daemon's main module
    to ask a question about its shape runs its module level code. A daemon
    polls if it defines a class deriving from the Daemon base class and its
    module reaches the poll -- either through Daemon.idle() or by calling
    check_daemon_state() directly, which the cluster and queues daemons do
    from loops that sleep elsewhere.
    """
    bases = ('Daemon', 'WorkerPoolDaemon')
    polls = set()

    for name, path in _daemon_modules().items():
        if not os.path.exists(path):
            continue
        with open(path, encoding='utf-8') as f:
            source = f.read()

        tree = ast.parse(source)
        subclasses = False
        for statement in ast.walk(tree):
            if not isinstance(statement, ast.ClassDef):
                continue
            for parent in statement.bases:
                if isinstance(parent, ast.Attribute) and parent.attr in bases:
                    subclasses = True
                elif isinstance(parent, ast.Name) and parent.id in bases:
                    subclasses = True

        if not subclasses:
            continue
        if 'check_daemon_state' in source or '.idle(' in source:
            polls.add(name)

    return polls


METRICS = textwrap.dedent("""\
    # HELP database_requests_total Requests by operation and caller
    # TYPE database_requests_total counter
    database_requests_total{caller_daemon="net",operation="GetNode"} 41.0
    database_requests_total{caller_daemon="api",operation="GetNode"} 7.0
    database_requests_total{operation="Dequeue",caller_daemon="queues"} 12.0
    database_get_node_total 48.0
    database_requests_total{caller_daemon="net"} 3.0
    database_requests_total{caller_daemon="cleaner",operation="Sweep"} 5.0 1700000000000
    database_requests_total{caller_daemon="api",operation="Get Node"} 17.0
    database_requests_total{caller_daemon="api",operation="Forge\\",caller_daemon=\\"net"} 13.0
    """)


# One node's sf-resources exposition, trimmed. The gauges carry no
# labels, instances_total sits next to instances_active and shares its
# prefix, and instances_errored is present but zero -- which is a value,
# not an absence.
RESOURCE_METRICS = textwrap.dedent("""\
    # HELP instances_total
    # TYPE instances_total gauge
    instances_total 9.0
    # HELP instances_active
    # TYPE instances_active gauge
    instances_active 3.0
    # HELP instances_errored
    # TYPE instances_errored gauge
    instances_errored 0.0
    # HELP updated_at The last time metrics were updated
    # TYPE updated_at gauge
    updated_at 1.77e+09
    """)


class FakeResponse:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


class DatabaseTierHarnessTestCase(base.ShakenFistTestCase):
    def test_scrape_request_pairs_reads_both_label_orders(self):
        # Prometheus does not promise a label order, and the sample which
        # motivated this parser writes caller_daemon first on some lines
        # and operation first on others.
        with mock.patch.object(harness.requests, 'get',
                               return_value=FakeResponse(METRICS)):
            pairs = harness.scrape_request_pairs('10.0.0.1')
        self.assertEqual(41.0, pairs[('GetNode', 'net')])
        self.assertEqual(7.0, pairs[('GetNode', 'api')])
        self.assertEqual(12.0, pairs[('Dequeue', 'queues')])

    def test_scrape_request_pairs_ignores_unlabelled_samples(self):
        # database_get_node_total is the older per-operation counter and
        # carries no labels; a sample missing either label cannot be
        # attributed to a pair and must not be counted as one.
        with mock.patch.object(harness.requests, 'get',
                               return_value=FakeResponse(METRICS)):
            pairs = harness.scrape_request_pairs('10.0.0.1')
        self.assertEqual(6, len(pairs))

    def test_a_trailing_timestamp_is_not_the_value(self):
        # The exposition format allows a sample to carry a trailing
        # millisecond timestamp. Reading the last whitespace field, which
        # both copies of this parser used to do, returns 1.7e12 as the
        # counter -- and since both copies did it, the parity test below
        # agreed with itself and nothing failed. prometheus_client does
        # not emit timestamps today, so this is the case which would have
        # gone unnoticed until something else served these metrics.
        with mock.patch.object(harness.requests, 'get',
                               return_value=FakeResponse(METRICS)):
            pairs = harness.scrape_request_pairs('10.0.0.1')
        self.assertEqual(5.0, pairs[('Sweep', 'cleaner')])

    def test_expected_qps_matches_the_server_side_model(self):
        # The assertion this file exists for.
        budget = database_load_budget.load_budget()
        raw = {(e['operation'], e['caller_daemon']): e
               for e in harness.load_budget()['entries']}
        self.assertEqual(len(budget.entries), len(raw))
        for entry in budget.entries:
            for nodes, instances in ((1, 0), (3, 8), (6, 47), (12, 200)):
                self.assertAlmostEqual(
                    entry.expected_qps(nodes, instances),
                    harness.expected_qps(raw[entry.key], nodes, instances),
                    msg='%s/%s disagrees at %d nodes, %d instances'
                        % (entry.operation, entry.caller_daemon, nodes,
                           instances))

    def test_enforced_matches_the_server_side_model(self):
        raw = {(e['operation'], e['caller_daemon']): e
               for e in harness.load_budget()['entries']}
        for entry in database_load_budget.load_budget().entries:
            self.assertEqual(entry.enforced, harness.enforced(raw[entry.key]),
                             '%s/%s' % entry.key)

    def test_harness_driven_pairs_are_not_budgeted(self):
        # The two mechanisms answer for different pairs and must not both
        # answer for one. A budgeted pair never reaches the unbudgeted
        # branch, so an entry which is in both places is dead here and
        # silently carries CI-only traffic into the model every consumer
        # of the budget file reads -- which is the thing
        # HARNESS_DRIVEN_PAIRS exists to avoid rather than cause.
        budgeted = {e['operation'] + '/' + e['caller_daemon']
                    for e in harness.load_budget()['entries']}
        overlap = sorted(
            {'%s/%s' % pair for pair in harness.HARNESS_DRIVEN_PAIRS}
            & budgeted)
        self.assertEqual(
            [], overlap,
            'These pairs are exempted as harness traffic and are also in '
            'shakenfist/data/database_load_budget.yaml. Either a real '
            'cluster produces the traffic, and it belongs only in the '
            'budget, or this suite does, and it belongs only in '
            'HARNESS_DRIVEN_PAIRS.')

    def test_harness_driven_reads_a_pair_either_way_round(self):
        self.assertTrue(harness.harness_driven(('GetObjectEvents', 'api')))
        self.assertTrue(harness.harness_driven(['GetObjectEvents', 'api']))
        self.assertFalse(harness.harness_driven(('GetObjectEvents', 'net')))
        self.assertFalse(harness.harness_driven(('GetNodeDaemonState', 'net')))

    def test_request_driven_reads_the_caller_not_the_operation(self):
        self.assertTrue(harness.request_driven(('SetObjectState', 'api')))
        self.assertTrue(harness.request_driven(['FindNetworks', 'api']))
        self.assertFalse(harness.request_driven(('SetObjectState', 'queues')))
        self.assertFalse(harness.request_driven(('FindNetworks', 'net')))

    def test_request_driven_callers_run_no_daemon_loop(self):
        # The exemption's premise is that the caller has no loop of its
        # own. A caller which ran Daemon.idle() would have one, and its
        # pairs are exactly the ones the unbudgeted assertion is for.
        polls = _daemons_which_poll()
        self.assertEqual(
            [], sorted(harness.REQUEST_DRIVEN_CALLERS & polls),
            'These callers are exempted as only ever serving requests, '
            'but they run the Daemon base class loop: %s'
            % json.dumps(sorted(polls)))
        self.assertLessEqual(
            harness.REQUEST_DRIVEN_CALLERS,
            set(harness.NON_POLLING_DAEMONS))

    def test_sf_api_starts_only_the_threads_it_is_known_to_start(self):
        # REQUEST_DRIVEN_CALLERS exempts every api pair on the grounds
        # that sf-api has no timer loop which reaches the database. Derived
        # from external_api rather than asserted about it, so that a thread
        # added there -- a cache refresher, a background sweep -- fails
        # here and has to argue for itself, rather than polling unseen by
        # the CI check that was told it could not.
        #
        # The readiness checker is the one loop, and it is allowed because
        # its only call is the gRPC health service, which the tier's
        # interceptor does not count (test_database_attribution.py holds
        # that half up). The drain thread is not a loop: it waits for
        # SIGTERM, sleeps out the grace period and hands over to
        # gunicorn's own handler, touching no database on the way.
        started = set()
        root = os.path.join(_repository_root(), 'shakenfist', 'external_api')
        for dirpath, _, filenames in os.walk(root):
            for filename in sorted(filenames):
                if not filename.endswith('.py'):
                    continue
                path = os.path.join(dirpath, filename)
                with open(path, encoding='utf-8') as f:
                    tree = ast.parse(f.read())
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call):
                        continue
                    func = node.func
                    name = (func.attr if isinstance(func, ast.Attribute)
                            else getattr(func, 'id', None))
                    if name not in ('Thread', 'Timer'):
                        continue
                    target = None
                    for kw in node.keywords:
                        if kw.arg in ('target', 'function'):
                            target = kw.value
                    if target is None and name == 'Timer' and len(node.args) > 1:
                        target = node.args[1]
                    started.add((os.path.relpath(path, root), name,
                                 getattr(target, 'id', None)))

        self.assertEqual(
            {('health.py', 'Thread', '_checker_loop'),
             ('gunicorn_config.py', 'Thread', '_drain_after_signal')},
            started,
            'sf-api starts a thread this check does not know about. Every '
            'api pair is exempt from the unbudgeted polling assertion '
            'because sf-api has no loop of its own (see '
            'REQUEST_DRIVEN_CALLERS in load_budget.py); if the new thread '
            'reads or writes the database on a timer, that is no longer '
            'true and the exemption must be narrowed.')

    def test_the_readiness_checker_reaches_only_the_health_service(self):
        # The other half of the allowance above: the checker's thread is a
        # loop, and is harmless only while it calls nothing the tier's
        # interceptor counts.
        tree = _parse('shakenfist', 'external_api', 'health.py')
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported.update('%s.%s' % (node.module, a.name)
                                for a in node.names)
            elif isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
        # mariadb is imported for one thing only: the object cache reap,
        # which bounds how long an sf-api worker holds an instance's
        # ssh_key and user_data (issue 3944). It touches nothing but the
        # in-process cache -- the test below proves that -- so the checker
        # stays harmless as long as that is all it uses.
        self.assertEqual(
            ['shakenfist.mariadb'],
            sorted(i for i in imported if 'mariadb' in i),
            'external_api/health.py now imports a database client, so the '
            'readiness checker thread can reach the tier through something '
            'other than the health service.')
        used = {node.attr for node in ast.walk(tree)
                if isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == 'mariadb'}
        self.assertEqual(
            {'reap_expired_object_cache_entries'}, used,
            'external_api/health.py now uses more of mariadb than the object '
            'cache reap, so the readiness checker thread can reach the tier '
            'through something other than the health service.')
        self.assertIn('grpc_health.v1.health_pb2_grpc', imported)

    def test_the_object_cache_reap_reaches_no_database(self):
        # What makes the readiness checker's one mariadb call harmless.
        # Every route to the tier or to a direct connection goes through
        # one of these, so a reap which reached for either would fail here.
        from shakenfist import mariadb
        mariadb._OBJECT_CACHE.clear()
        self.addCleanup(mariadb._OBJECT_CACHE.clear)
        self.addCleanup(setattr, mariadb, '_OBJECT_CACHE_NEXT_REAP', 0.0)
        mariadb._OBJECT_CACHE[('instance', 'expired')] = (0.0, 300, object())

        refuse = mock.Mock(side_effect=AssertionError('reached the database'))
        with mock.patch.object(mariadb, '_use_database_service', refuse), \
                mock.patch.object(mariadb, '_get_database_stub', refuse), \
                mock.patch.object(mariadb, '_get_engine', refuse):
            self.assertEqual(
                1, mariadb.reap_expired_object_cache_entries(force=True))
        refuse.assert_not_called()

    def test_the_suite_still_polls_an_events_endpoint(self):
        # The whole argument for exempting GetObjectEvents/api is that this
        # suite's own await helpers read an events endpoint on a timer. If
        # they stop -- because the waits move onto an operation or a
        # notification -- the exemption stops being an explanation and
        # becomes a hole, and the pair should go back to failing the build.
        # Derived from base.py rather than asserted about it, for the same
        # reason test_non_polling_daemons_do_not_reach_the_tier derives its
        # list: a comment cannot notice that it went stale.
        tree = _parse('shakenfist', 'deploy', 'shakenfist_ci', 'base.py')

        polling_loops = []
        for loop in _sleeping_loops(tree):
            for node in ast.walk(loop):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if (isinstance(func, ast.Attribute)
                        and func.attr.endswith('_events')
                        and func.attr.startswith('get_')):
                    polling_loops.append(loop.lineno)
                    break

        self.assertNotEqual(
            [], polling_loops,
            'No loop in shakenfist_ci/base.py both sleeps and reads an '
            'events endpoint, so this suite no longer polls for events on '
            'a timer. That is the entire justification for exempting '
            'GetObjectEvents/api in HARNESS_DRIVEN_PAIRS -- drop the '
            'exemption and let the idle load check see the pair again.')

    def test_the_agent_operation_pairs_are_exempt(self):
        # The three pairs the smoke topology measured in issue 4014. The
        # api one is the suite's own 1s poll in _await_command(); the two
        # sidechannel ones are the cluster's per-operation cost of serving
        # the agent operation stream that poll paces, which arrives at the
        # harness's rate for the same reason.
        for pair in (('GetAgentOperationAttributes', 'api'),
                     ('GetObjectState', 'sidechannel'),
                     ('RecordEventBatch', 'sidechannel')):
            self.assertTrue(
                harness.harness_driven(pair),
                '%s/%s is not exempt, so a smoke run whose agent operation '
                'tests span the measurement windows will fail '
                'test_no_unbudgeted_fixed_rate_database_polling again '
                '(issue 4014).' % pair)

        # Scoped to the callers which actually carry the harness-paced
        # traffic. The same operations from other daemons are ordinary
        # server side traffic: GetObjectState has a budget entry for every
        # other daemon, and a new fixed-rate poll from one of them must
        # still be visible.
        self.assertFalse(
            harness.harness_driven(('GetObjectState', 'api')))
        self.assertFalse(
            harness.harness_driven(('GetObjectState', 'net')))
        self.assertFalse(
            harness.harness_driven(('RecordEventBatch', 'queues')))
        self.assertFalse(
            harness.harness_driven(('GetAgentOperationAttributes',
                                    'sidechannel')))

    def test_the_suite_still_awaits_agent_operations(self):
        # The argument for exempting the agent operation pairs is that
        # _await_command() in base.py reads an agent operation back on a
        # timer, and that the suite's agent tests pace the cluster's own
        # work through it. If that loop is ever rewritten onto a
        # notification, the exemption stops being an explanation and
        # becomes a hole. Derived rather than asserted, for the same
        # reason as the events check above.
        tree = _parse('shakenfist', 'deploy', 'shakenfist_ci', 'base.py')

        polling_loops = []
        for loop in _sleeping_loops(tree):
            for node in ast.walk(loop):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if (isinstance(func, ast.Attribute)
                        and func.attr == 'get_agent_operation'):
                    polling_loops.append(loop.lineno)
                    break

        self.assertNotEqual(
            [], polling_loops,
            'No loop in shakenfist_ci/base.py both sleeps and reads an '
            'agent operation back, so the suite no longer polls agent '
            'operations on a timer. That is the justification for '
            'exempting GetAgentOperationAttributes/api, '
            'GetObjectState/sidechannel and RecordEventBatch/sidechannel '
            'in HARNESS_DRIVEN_PAIRS -- drop those three and let the idle '
            'load check see the pairs again.')

    def test_the_headroom_probe_pairs_are_exempt(self):
        # The other half of the contract that
        # test_the_suite_still_probes_cluster_headroom holds up. That one
        # fails if the probe goes while these stay; this one fails if these
        # go while the probe stays, which is how issue 3975 read in merge CI
        # -- the probe's pairs at N/15 per second, over the unbudgeted
        # ceiling, on every cluster job big enough to reach it. GetNode is
        # in the list because leaving it out is exactly the mistake the
        # #3975 fix made: the exemption was written from the three RPCs
        # named in that issue's body, and the GetNode the roster iterator's
        # hydration issues came back as issue 4028.
        for operation in PROBE_OPERATIONS:
            self.assertTrue(
                harness.harness_driven((operation, 'api')),
                '%s/api is not exempt, so the node roster sampling done by '
                'tools/ci_headroom_probe.py will fail '
                'test_no_unbudgeted_fixed_rate_database_polling again on any '
                'cluster of four nodes or more at the probe\'s default 15s '
                'interval, where N/15 clears the max(0.25, 0.05N) unbudgeted '
                'ceiling (observed on the six node merge queue cluster, '
                'issues 3975 and 4028).' % operation)

            # Scoped to the caller which actually makes them. The same
            # operations from a daemon are ordinary server side traffic and
            # stay budgeted: sf-queues carries budget entries for three of
            # them, and GetNode is budgeted for sf-net.
            caller = 'net' if operation == 'GetNode' else 'queues'
            self.assertFalse(
                harness.harness_driven((operation, caller)),
                '%s/%s is exempt, but no part of the CI harness makes '
                'that call -- sf-%s does, and the budget is its home.'
                % (operation, caller, caller))

    def test_the_suite_still_probes_cluster_headroom(self):
        # The argument for exempting the four node-state pairs is that
        # tools/ci_headroom_probe.py reads the node roster and the cluster
        # resources on a timer for the whole functional test step. That probe
        # is CI cloud sizing instrumentation (see PLAN-ci-cloud-sizing.md) and
        # is meant to come out once the sizing question it answers is closed,
        # so derive the justification from the file rather than trusting the
        # comment beside the exemption: when the probe goes, or stops reading
        # those two endpoints, the exemption stops being an explanation and
        # becomes a hole.
        path = os.path.join(_repository_root(), 'tools',
                            'ci_headroom_probe.py')

        self.assertTrue(
            os.path.exists(path),
            'tools/ci_headroom_probe.py is gone, so nothing polls the node '
            'roster on a timer during a CI run any more. That is the entire '
            'justification for exempting GetNode/api, GetNodeAttributes/api, '
            'GetAllNodeDaemonStates/api and GetNodeMetrics/api in '
            'HARNESS_DRIVEN_PAIRS, and most of the justification for '
            'GetObjectsByState/api -- drop the four, re-derive the fifth '
            'against the capacity wait, and let the idle load check see the '
            'pairs again.')

        tree = _parse('tools', 'ci_headroom_probe.py')

        # Two findings rather than one loop carrying both, unlike the events
        # check above: the probe's sleeping loop and the calls it samples with
        # live in different functions, because the loop body is take_sample().
        sleeping_loops = _sleeping_loops(tree)

        sampled = set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ('get_nodes',
                                           'get_cluster_resources')):
                sampled.add(node.func.attr)

        self.assertNotEqual(
            [], sleeping_loops,
            'No loop in tools/ci_headroom_probe.py sleeps, so it no longer '
            'samples on a timer and its traffic is not the fixed-rate poll '
            'the api entries in HARNESS_DRIVEN_PAIRS are exempted as.')

        self.assertEqual(
            {'get_cluster_resources', 'get_nodes'}, sampled,
            'tools/ci_headroom_probe.py no longer reads both the node roster '
            'and the cluster resources, so the set of pairs its sampling '
            'explains has changed. Re-derive the api entries in '
            'HARNESS_DRIVEN_PAIRS from what it actually calls.')

        # The rest of the removal obligation is not something this repository
        # can see: the launcher and the workflow steps are in
        # shakenfist/actions, so the probe can stop running without this file
        # changing. What can be held is the note that tells whoever retires
        # the tool to trim the exemption, which is in the probe's docstring
        # precisely because that is the file they will have open.
        self.assertIn(
            'HARNESS_DRIVEN_PAIRS', ast.get_docstring(tree) or '',
            'tools/ci_headroom_probe.py\'s docstring no longer names '
            'HARNESS_DRIVEN_PAIRS, so nothing in the file a decommission '
            'starts from says that retiring the probe means trimming five '
            'pairs from shakenfist/deploy/shakenfist_ci/load_budget.py. Put '
            'the note back, or drop the exemption with the probe.')

    def test_the_iterator_uuid_list_read_is_exempt(self):
        # The fifth probe-driven pair (issue 4359). Unlike the four
        # per-node pairs it is one read per sampled endpoint -- Nodes has
        # no _find override, so the default iterator opens with a
        # get_objects_by_state() for the uuid list the per-node reads then
        # hydrate -- so it does not scale with node count and clears only
        # the 0.25/s floor of the unbudgeted ceiling, which only the
        # one-node smoke topology meets. The #3975 and #4028 fixes each
        # enumerated the reads they could see downstream of the iterator
        # and missed the iterator's own; this is the check that was
        # missing both times.
        self.assertTrue(
            harness.harness_driven(('GetObjectsByState', 'api')),
            'GetObjectsByState/api is not exempt, so the uuid-list read '
            'underneath the headroom probe\'s two endpoints will fail '
            'test_no_unbudgeted_fixed_rate_database_polling again on any '
            'one-node smoke job, where the 0.25/s floor of the unbudgeted '
            'ceiling binds (issue 4359).')

        # Scoped to the caller the harness actually paces. The same
        # operation from the cluster daemon is the elected maintenance
        # sweep, ordinary server-side traffic with a budget entry, and a
        # new fixed-rate GetObjectsByState poll from any other daemon must
        # still be visible.
        self.assertFalse(
            harness.harness_driven(('GetObjectsByState', 'cluster')))
        self.assertFalse(
            harness.harness_driven(('GetObjectsByState', 'queues')))

    def test_the_roster_iterator_still_reads_a_uuid_list(self):
        # The argument for exempting GetObjectsByState/api is that both of
        # the probe's endpoints iterate Nodes, which has no _find override
        # and so takes baseobject.py's default -- whose first act is one
        # get_objects_by_state() for the uuid list it then hydrates.
        # Derived rather than asserted, like the probe checks above: the
        # #3975 and #4028 fixes both went stale because the derivation was
        # only prose, and nothing noticed when it stopped describing the
        # code.
        tree = _parse('shakenfist', 'node.py')
        nodes_class = None
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == 'Nodes':
                nodes_class = node
        self.assertIsNotNone(
            nodes_class,
            'shakenfist/node.py no longer defines a Nodes iterator, so the '
            'derivation behind the GetObjectsByState/api exemption in '
            'HARNESS_DRIVEN_PAIRS no longer describes anything. Re-derive '
            'the exemption from what GET /nodes and GET /admin/resources '
            'now iterate.')

        overrides = [n.name for n in nodes_class.body
                     if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and n.name == '_find']
        self.assertEqual(
            [], overrides,
            'Nodes now overrides _find, so iterating it no longer issues '
            'the default uuid-list GetObjectsByState the probe\'s exemption '
            'is written against -- its samples now produce whatever RPC the '
            'override calls instead, which is unbudgeted for the api caller '
            'and will fail test_no_unbudgeted_fixed_rate_database_polling. '
            'Re-derive: move the GetObjectsByState/api exemption in '
            'HARNESS_DRIVEN_PAIRS onto the new RPC\'s pair (issue 4359).')

        # And the default the iterator therefore takes really does open
        # with the uuid-list read the exemption names.
        tree = _parse('shakenfist', 'baseobject.py')
        default_find_calls = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == '_find':
                for sub in ast.walk(node):
                    if (isinstance(sub, ast.Call)
                            and isinstance(sub.func, ast.Attribute)):
                        default_find_calls.add(sub.func.attr)
        self.assertIn(
            'get_objects_by_state', default_find_calls,
            'The default _find in shakenfist/baseobject.py no longer calls '
            'get_objects_by_state, so iterating Nodes no longer produces '
            'the GetObjectsByState/api traffic HARNESS_DRIVEN_PAIRS exempts '
            '-- drop the exemption, or re-derive it from what the default '
            'iterator now reads (issue 4359).')

    def test_harness_reads_the_shipped_budget_not_a_copy(self):
        # If the harness ever grows its own copy of the numbers this stops
        # being true. The shipped budget must stay the single source of truth
        # for every reader, because a second copy is how two models drift.
        self.assertEqual(
            database_load_budget.load_budget().version,
            harness.load_budget()['version'])

    def test_poll_interval_matches_the_daemon(self):
        # The suite duplicates this constant because it does not import the
        # server package. Duplicated is fine; drifted is not.
        from shakenfist.daemons import daemon

        self.assertEqual(float(daemon.DAEMON_STATE_POLL_INTERVAL),
                         harness.DAEMON_STATE_POLL_INTERVAL)

    def test_the_resources_metrics_port_matches_the_config(self):
        # Where the cluster's shape is read from. The suite duplicates this
        # for the same reason it duplicates the intervals above, and a
        # drift would not raise -- it would refuse a connection on every
        # node, which the load check tolerates by reporting rather than
        # enforcing its per-instance ceilings. A silently unenforced
        # detector is the failure this test exists to prevent.
        self.assertEqual(
            config.SFConfig.model_fields['RESOURCES_METRICS_PORT'].default,
            harness.RESOURCES_METRICS_PORT)

    def test_the_cleaner_task_list_matches_the_server(self):
        # The functional check on caller_task asserts that every task the
        # tier reports for the cleaner is a known pass. That assertion is
        # only as good as this list, and a drift would make it fail a
        # healthy cluster on the day a pass is renamed -- or, worse, pass
        # on one where the label stopped arriving. Read as the set
        # literal in the source, because the suite cannot be imported
        # here: it imports the CI client package.
        from shakenfist.util import caller_identity

        tree = _parse('shakenfist', 'deploy', 'shakenfist_ci',
                      'database_tier.py')
        found = None
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            if not any(getattr(target, 'id', None) == 'CLEANER_TASKS'
                       for target in node.targets):
                continue
            for child in ast.walk(node.value):
                if isinstance(child, ast.Set):
                    found = ast.literal_eval(child)
                    break

        self.assertIsNotNone(
            found, 'CLEANER_TASKS is no longer a set literal in '
                   'database_tier.py, so this test is not reading it')
        self.assertEqual(caller_identity.KNOWN_TASKS, found)

    def test_the_resources_daemon_still_publishes_that_gauge(self):
        # The load check reads the cluster's shape from this gauge, and
        # nothing about a renamed or removed metric raises: the scrape
        # succeeds, the gauge is absent, and every per-instance ceiling
        # quietly stops being enforced. Pinned by name because that is the
        # only thing the scrape knows about it.
        #
        # Read as a key of a dict literal, not as any string in the file:
        # the daemon exports every key of its stats dict as a gauge of the
        # same name (the loop over stats in its metrics update), so a key
        # is what publishing looks like, and a log message or comment
        # naming the gauge is not.
        source = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            'daemons', 'resources', 'main.py')
        with open(source) as f:
            tree = ast.parse(f.read())
        published = {key.value for node in ast.walk(tree)
                     if isinstance(node, ast.Dict)
                     for key in node.keys
                     if isinstance(key, ast.Constant)
                     and isinstance(key.value, str)}
        self.assertIn('instances_active', published)

    def test_instances_active_is_read_from_the_node(self):
        with mock.patch.object(harness.requests, 'get',
                               return_value=FakeResponse(RESOURCE_METRICS)):
            self.assertEqual(
                3.0, harness.scrape_instances_active('10.0.0.1'))

    def test_a_gauge_with_a_similar_name_is_not_the_one_asked_for(self):
        # instances_total counts every instance placed here including the
        # powered off ones, and the budget was not fitted against it.
        # Prefix matching would read it as instances_active on any node
        # whose exposition happened to order them the other way.
        self.assertEqual(
            9.0, harness.parse_gauge(RESOURCE_METRICS, 'instances_total'))

    def test_an_absent_gauge_is_not_zero(self):
        # A node which does not publish the gauge and a node running
        # nothing are different answers, and summing the second over a
        # cluster whose nodes gave the first is how #4039 came to evaluate
        # the model against a cluster that was not there.
        self.assertIsNone(harness.parse_gauge(RESOURCE_METRICS, 'nonesuch'))

    def test_a_sample_with_a_timestamp_is_still_read(self):
        # The exposition format allows a timestamp after the value.
        # prometheus_client does not write one for these gauges, but a node
        # which did would otherwise read as not publishing the gauge at
        # all, and never answering fails the load check.
        self.assertEqual(
            3.0, harness.parse_gauge('instances_active 3.0 1770000000000\n',
                                     'instances_active'))

    def test_a_published_zero_is_a_value_not_an_absence(self):
        # The other half of test_an_absent_gauge_is_not_zero.
        self.assertEqual(
            0.0, harness.parse_gauge(RESOURCE_METRICS, 'instances_errored'))

    def test_the_shape_is_summed_over_created_hypervisors(self):
        # GET /nodes keeps a record after its node has gone, and the sum is
        # all or nothing, so a deleted node's record would otherwise be a
        # node which never answers and unenforce every per-instance ceiling.
        nodes = [
            {'name': 'sf1', 'ip': '10.0.0.1', 'is_hypervisor': True,
             'state': 'created'},
            {'name': 'sf2', 'ip': '10.0.0.2', 'is_hypervisor': True,
             'state': 'created'},
            {'name': 'gone', 'ip': '10.0.0.3', 'is_hypervisor': True,
             'state': 'deleted'},
            {'name': 'db', 'ip': '10.0.0.4', 'is_hypervisor': False,
             'state': 'created'},
        ]
        scraped = []

        def scrape(ip):
            scraped.append(ip)
            return {'10.0.0.1': 2.0, '10.0.0.2': 3.0}[ip]

        self.assertEqual(
            (5, {}), harness.standing_instances(nodes, 3, 0, scrape=scrape,
                                                sleep=lambda s: None))
        self.assertEqual(['10.0.0.1', '10.0.0.2'], scraped)

    def test_one_unread_node_makes_the_shape_unknown_and_names_it(self):
        # A partial sum is a smaller cluster than the real one, and every
        # per-instance ceiling is a multiple of it: #4039 again.
        nodes = [
            {'name': 'sf1', 'ip': '10.0.0.1', 'is_hypervisor': True,
             'state': 'created'},
            {'name': 'sf2', 'ip': '10.0.0.2', 'is_hypervisor': True,
             'state': 'created'},
        ]

        def scrape(ip):
            if ip == '10.0.0.2':
                raise harness.requests.ConnectionError('refused')
            return 4.0

        self.assertEqual(
            (None, {'sf2': repr(harness.requests.ConnectionError('refused'))}),
            harness.standing_instances(nodes, 3, 0, scrape=scrape,
                                       sleep=lambda s: None))

    def test_an_unpublished_gauge_is_retried(self):
        # sf-resources creates its gauges on its first metrics update, so
        # an absent gauge soon after a restart is as transient as a refused
        # connection, and is retried the same way and the same number of
        # times.
        nodes = [{'name': 'sf1', 'ip': '10.0.0.1', 'is_hypervisor': True,
                  'state': 'created'}]
        answers = [None, harness.requests.ConnectionError('refused'), 6.0]
        sleeps = []

        def scrape(ip):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        self.assertEqual(
            (6, {}), harness.standing_instances(nodes, 3, 2, scrape=scrape,
                                                sleep=sleeps.append))
        self.assertEqual([2, 2], sleeps)

        # And when it never appears, the node is named with that as the
        # reason: there is no exception to describe it, and it is the case
        # which says sf-resources is up but not publishing what we read.
        answers[:] = [None, None, None, 6.0]
        self.assertEqual(
            (None, {'sf1': harness.UNPUBLISHED_GAUGE}),
            harness.standing_instances(nodes, 3, 2, scrape=scrape,
                                       sleep=sleeps.append))
        self.assertEqual([6.0], answers)

    def test_the_sampler_keeps_what_survived_and_counts_what_did_not(self):
        # A failed sample is dropped rather than summed, and each unread
        # node is counted per sample it missed with the reason its last
        # attempt failed, which is what makes a degraded run diagnosable
        # from its detail alone.
        nodes = [
            {'name': 'sf1', 'ip': '10.0.0.1', 'is_hypervisor': True,
             'state': 'created'},
            {'name': 'sf2', 'ip': '10.0.0.2', 'is_hypervisor': True,
             'state': 'created'},
        ]
        answers = {'10.0.0.1': [1.0, 2.0, 3.0],
                   '10.0.0.2': [harness.requests.ConnectionError('refused'),
                                4.0, None]}

        def scrape(ip):
            answer = answers[ip].pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        sampler = harness.ShapeSampler(1, 0, scrape=scrape,
                                       sleep=lambda s: None)
        for _ in range(3):
            sampler.sample(nodes)

        self.assertEqual(3, sampler.attempted)
        self.assertEqual([6], sampler.samples)
        self.assertEqual(6, sampler.busiest())
        self.assertEqual(
            {'sf2': {'samples': 2, 'last_error': harness.UNPUBLISHED_GAUGE,
                     'lastseen_age_seconds': None}},
            sampler.unread)
        # sf2 answered one sample, so its port works: transient, tolerated.
        self.assertEqual([], sampler.never_read())

    def test_a_node_which_never_answers_is_not_transient(self):
        # The difference between one refused connection and a port which
        # is never open. The second turns off every per-instance ceiling on
        # every run, so the load check fails on it rather than reporting.
        nodes = [
            {'name': 'sf1', 'ip': '10.0.0.1', 'is_hypervisor': True,
             'state': 'created'},
            {'name': 'sf2', 'ip': '10.0.0.2', 'is_hypervisor': True,
             'state': 'created'},
        ]

        def scrape(ip):
            if ip == '10.0.0.2':
                raise harness.requests.ConnectionError('refused')
            return 1.0

        sampler = harness.ShapeSampler(2, 0, scrape=scrape,
                                       sleep=lambda s: None)
        self.assertEqual([], sampler.never_read())
        for _ in range(5):
            sampler.sample(nodes)
        self.assertEqual(['sf2'], sampler.never_read())
        self.assertIsNone(sampler.busiest())

    def test_an_unread_node_says_how_long_since_it_checked_in(self):
        # A node which died during the measurement misses every sample
        # just as a closed port does. Its lastseen age is what tells the
        # two apart, so it is recorded at each miss rather than once.
        nodes = [
            {'name': 'sf1', 'ip': '10.0.0.1', 'is_hypervisor': True,
             'state': 'created', 'lastseen': 1000.0},
            {'name': 'sf2', 'ip': '10.0.0.2', 'is_hypervisor': True,
             'state': 'created', 'lastseen': 700.0},
        ]
        now = [1010.0]

        def scrape(ip):
            if ip == '10.0.0.2':
                raise harness.requests.ConnectionError('refused')
            return 1.0

        sampler = harness.ShapeSampler(1, 0, scrape=scrape,
                                       sleep=lambda s: None,
                                       clock=lambda: now[0])
        sampler.sample(nodes)
        self.assertEqual(310, sampler.unread['sf2']['lastseen_age_seconds'])
        now[0] = 1070.0
        sampler.sample(nodes)
        self.assertEqual(370, sampler.unread['sf2']['lastseen_age_seconds'])
        self.assertNotIn('sf1', sampler.unread)

    def test_the_sampler_reads_the_roster_it_is_given_each_time(self):
        # A node deleted part way through leaves the created state, and a
        # roster fixed at the start would carry it as a node which never
        # answers -- failing the check for a node that is simply gone.
        alive = {'name': 'sf1', 'ip': '10.0.0.1', 'is_hypervisor': True,
                 'state': 'created'}
        going = {'name': 'sf2', 'ip': '10.0.0.2', 'is_hypervisor': True,
                 'state': 'created'}

        def scrape(ip):
            if ip == '10.0.0.2':
                raise harness.requests.ConnectionError('refused')
            return 2.0

        sampler = harness.ShapeSampler(1, 0, scrape=scrape,
                                       sleep=lambda s: None)
        sampler.sample([alive, going])
        for _ in range(4):
            sampler.sample([alive, dict(going, state='deleted')])
        self.assertEqual([], sampler.never_read())
        self.assertEqual([2, 2, 2, 2], sampler.samples)

    def test_the_busiest_shape_is_the_largest_sample(self):
        # Not the last: the last sample is taken after the suite has tidied
        # up, which is the count that produced #4039. Not the mean either,
        # for the reason busiest_shape() gives.
        self.assertEqual(7, harness.busiest_shape([2, 7, 4, 1, 0]))
        self.assertIsNone(harness.busiest_shape([]))

    def test_an_unknown_shape_unenforces_only_per_instance_entries(self):
        per_instance = {'operation': 'GetInstanceAttributes',
                        'caller_daemon': 'sidechannel',
                        'per_node_base_qps': 0.075,
                        'per_instance_qps': 0.233}
        base_only = {'operation': 'GetNodeDaemonState',
                     'caller_daemon': 'cluster',
                     'per_node_base_qps': 0.5}
        self.assertFalse(harness.enforceable(per_instance, False))
        self.assertTrue(harness.enforceable(per_instance, True))
        self.assertTrue(harness.enforceable(base_only, False))
        # And a known shape does not override the entry's own exemption.
        self.assertFalse(harness.enforceable(
            dict(per_instance, provisional='a known defect'), True))

    def test_elected_loop_interval_matches_the_daemon(self):
        # The other half of the pair above, and the one which was a bare
        # literal in four places until review noticed: the elected cluster
        # daemon polls once per loop, so its loop sleep sets a rate the
        # positive control predicts and the budget encodes.
        from shakenfist.daemons.cluster import main as cluster_main

        self.assertEqual(float(cluster_main.ELECTED_LOOP_POLL_SECONDS),
                         harness.ELECTED_CLUSTER_LOOP_SECONDS)

    def test_the_unbudgeted_ceiling_matches_the_server_side_one(self):
        # Two implementations of the same rule, for the same reason as
        # expected_qps() above. A CI check with a stricter idea of "new
        # poll" than the alert an operator runs is a check which fails
        # builds nobody else can reproduce.
        defaults = database_load_budget.load_budget().defaults
        raw = harness.load_budget()['defaults']
        for nodes in (1, 3, 6, 20, 60):
            self.assertAlmostEqual(defaults.unbudgeted_ceiling_qps(nodes),
                                   harness.unbudgeted_ceiling_qps(raw, nodes),
                                   msg='%d nodes' % nodes)

    def test_the_unbudgeted_ceiling_grows_with_the_cluster(self):
        # The point of the per-node term: the pairs left out of the budget
        # are mostly per-node loops, so a flat threshold is one ordinary
        # traffic crosses on a big enough cluster -- permanently, where
        # nothing is wrong.
        defaults = database_load_budget.load_budget().defaults
        self.assertLess(defaults.unbudgeted_ceiling_qps(6),
                        defaults.unbudgeted_ceiling_qps(60))
        # ... but never below the floor, so a two node cluster does not
        # get a stricter test than the one the budget was derived on.
        self.assertEqual(defaults.unbudgeted_fixed_rate_qps,
                         defaults.unbudgeted_ceiling_qps(1))

    def test_daemon_node_counts_reads_the_external_view(self):
        # The key parsing has to survive a daemon name containing the
        # word it is being stripped of, and has to drop the daemons which
        # never reach the tier -- a count for one of those makes the
        # positive control predict a rate which will never arrive, and
        # fails the build on a perfectly healthy cluster.
        nodes = [
            {'name': 'node1',
             'daemon-net-state': 'daemon-running',
             'daemon-cluster-state': 'daemon-running',
             'daemon-database-state': 'daemon-running',
             'daemon-sentinel-first-state': 'daemon-running',
             'ip': '10.0.0.1'},
            {'name': 'node2',
             'daemon-net-state': 'daemon-running',
             'daemon-cluster-state': 'daemon-stopped',
             'state': 'created'},
        ]
        self.assertEqual({'net': 2, 'cluster': 1},
                         harness.daemon_node_counts(nodes))

    def test_daemon_node_counts_of_nothing_is_empty(self):
        # Which is what the positive control asserts against before it
        # draws any conclusion: no daemons seen means the harness cannot
        # predict a rate, not that the cluster is quiet.
        self.assertEqual({}, harness.daemon_node_counts([]))
        self.assertEqual({}, harness.daemon_node_counts(
            [{'name': 'node1', 'state': 'created'}]))

    def test_non_polling_daemons_do_not_reach_the_tier(self):
        # The positive control predicts a GetNodeDaemonState rate for every
        # daemon a node reports running and not on this list, so a daemon
        # in the wrong half fails the control on a perfectly healthy
        # cluster -- which is what a hand written list of three entries
        # did, because api, nodelock and privexec do not run the base
        # class' loop and so never poll at all.
        #
        # So derive it rather than list it, from the two reasons a daemon
        # has for not appearing in the counter. A new daemon then lands in
        # the right half or fails here, rather than at the end of a cluster
        # build.
        from shakenfist import mariadb
        from shakenfist import node

        polls = _daemons_which_poll()
        direct = set(mariadb.DIRECT_MARIADB_CALLERS)
        expected = (set(node.Node.VALID_DAEMONS) - polls) | (polls & direct)

        self.assertEqual(
            expected, set(harness.NON_POLLING_DAEMONS),
            'NON_POLLING_DAEMONS no longer matches the daemons which '
            'actually poll their own daemon state row over the tier. '
            'Daemons running Daemon.idle(): %s. Daemons with direct '
            'MariaDB access: %s.'
            % (json.dumps(sorted(polls)), json.dumps(sorted(direct))))

    def test_the_poller_derivation_sees_a_real_poller(self):
        # The check above passes vacuously if the derivation finds nothing,
        # so pin two daemons known to sit on opposite sides of it. sf-net
        # is also the case which proves the daemon name and its module
        # directory are not assumed to be the same string.
        polls = _daemons_which_poll()
        self.assertIn('net', polls)
        self.assertNotIn('nodelock', polls)

    def test_a_steady_pair_is_fixed_rate(self):
        steady = harness.fixed_rate([{('GetNode', 'net'): 3.0},
                                     {('GetNode', 'net'): 3.02}])
        self.assertEqual({('GetNode', 'net'): 3.0}, steady)

    def test_a_burst_in_one_window_is_not_fixed_rate(self):
        # This is the case which decides whether the CI check flakes: the
        # suite runs in parallel, so another worker creating instances puts
        # a large rate in one window and nothing in the next.
        steady = harness.fixed_rate([{('CreateInstance', 'api'): 9.0},
                                     {('CreateInstance', 'api'): 0.2}])
        self.assertEqual({}, steady)

    def test_a_pair_absent_from_one_window_is_not_fixed_rate(self):
        steady = harness.fixed_rate([{('DeleteBlob', 'cluster'): 4.0},
                                     {}])
        self.assertEqual({}, steady)

    def test_a_pair_which_stopped_is_not_fixed_rate(self):
        steady = harness.fixed_rate([{('DeleteBlob', 'cluster'): 4.0},
                                     {('DeleteBlob', 'cluster'): 0.0}])
        self.assertEqual({}, steady)

    def test_fixed_rate_reports_the_lowest_observation(self):
        # Everything downstream asserts a rate is too high, so the
        # conservative reading is the one least likely to fail a build over
        # somebody else's test.
        steady = harness.fixed_rate([{('GetNode', 'net'): 3.4},
                                     {('GetNode', 'net'): 2.9}])
        self.assertEqual(2.9, steady[('GetNode', 'net')])

    def test_fixed_rate_of_nothing_is_nothing(self):
        self.assertEqual({}, harness.fixed_rate([]))
        self.assertEqual({}, harness.fixed_rate([{}, {}]))

    def test_a_slow_loop_straddling_a_window_survives(self):
        # A loop with a one minute period measured over two sixty second
        # windows can land one sample in one and two in the other. That is
        # a factor of two, and it must not be read as churn -- doing so
        # would make the check blind to exactly the slow polls which are
        # hardest to spot by reading code.
        per_window = harness.LOAD_WINDOW_SECONDS
        steady = harness.fixed_rate([{('Sweep', 'cluster'): 1.0 / per_window},
                                     {('Sweep', 'cluster'): 2.0 / per_window}])
        self.assertIn(('Sweep', 'cluster'), steady)

    def test_the_spread_admits_the_straddle_and_nothing_much_wider(self):
        # FIXED_RATE_MAX_SPREAD is one constant because the two it
        # replaced were only ever used as a quotient: the code read
        # "high / low > MAX / MIN", so 0.6 and 1.7 meant 2.83, and
        # anybody tuning one of them to reduce flakes would have moved
        # the threshold somewhere they did not predict. Pin what the
        # single number means at both ends.
        self.assertLess(2.0, harness.FIXED_RATE_MAX_SPREAD,
                        'the one-sample-versus-two straddle above is a '
                        'factor of two and has to survive')

        just_inside = harness.FIXED_RATE_MAX_SPREAD - 0.1
        self.assertIn(('Poll', 'net'), harness.fixed_rate(
            [{('Poll', 'net'): 1.0}, {('Poll', 'net'): just_inside}]))

        just_outside = harness.FIXED_RATE_MAX_SPREAD + 0.1
        self.assertNotIn(('Poll', 'net'), harness.fixed_rate(
            [{('Poll', 'net'): 1.0}, {('Poll', 'net'): just_outside}]))

    def test_a_poll_is_independent_of_activity(self):
        # The rate holds while everything around it triples, so its share
        # of the tier's traffic is the measurement which moved.
        windows = [{('Poll', 'net'): 1.5, ('Work', 'api'): 4.0},
                   {('Poll', 'net'): 1.5, ('Work', 'api'): 12.0}]
        self.assertEqual({('Poll', 'net')},
                         harness.independent_of_activity(windows))

    def test_work_which_tracks_the_suite_is_not_independent(self):
        # This is the case the check was getting wrong: a blob heavy test
        # running at a level rate looks fixed-rate to fixed_rate(), and is
        # only distinguishable because it rises and falls with the rest of
        # the suite. Both pairs here are steady enough to survive
        # fixed_rate(); only the poll survives this.
        windows = [{('Poll', 'net'): 1.5, ('UpsertBlobHash', 'queues'): 1.0},
                   {('Poll', 'net'): 1.5, ('UpsertBlobHash', 'queues'): 2.5},
                   {('Poll', 'net'): 1.5, ('UpsertBlobHash', 'queues'): 1.4}]
        self.assertIn(('UpsertBlobHash', 'queues'),
                      harness.fixed_rate(windows))
        self.assertNotIn(('UpsertBlobHash', 'queues'),
                         harness.independent_of_activity(windows))

    def test_nothing_is_independent_when_the_suite_ran_level(self):
        # Dividing every window by the same number cannot change a ratio,
        # so on a level run a pair's share is exactly as steady as its
        # rate and neither measurement decides anything. Erring towards
        # the empty set is what makes the tie-break safe; the caller then
        # notices via activity_spread() and skips rather than reporting
        # whatever fell out.
        windows = [{('Poll', 'net'): 1.5, ('Work', 'api'): 4.0},
                   {('Poll', 'net'): 1.5, ('Work', 'api'): 4.0}]
        self.assertEqual(set(), harness.independent_of_activity(windows))
        self.assertEqual(1.0, harness.activity_spread(windows))

    def test_a_pair_measures_its_share_against_the_other_traffic(self):
        # A pair big enough to dominate the tier is most of its own
        # denominator, so dividing by the total would damp the variation
        # in everything else down to almost nothing and the pair would
        # read as tracking traffic it is not. Here the poll is twenty
        # times the size of the only other pair and perfectly flat while
        # that pair doubles: measured against the total its share moves by
        # 5%, and measured against the rest it moves by the full factor of
        # two.
        #
        # Dividing by the total gets this wrong in the direction which
        # hides a big new polling loop, which is the one thing this check
        # exists to find, so it is worth the subtraction.
        windows = [{('Poll', 'api'): 20.0, ('Small', 'net'): 1.0},
                   {('Poll', 'api'): 20.0, ('Small', 'net'): 2.0}]
        self.assertEqual({('Poll', 'api')},
                         harness.independent_of_activity(windows))

        # And the total moved by so little that the CI test would skip
        # this run rather than trust it -- the subtraction buys headroom
        # for the runs which do clear that gate, it does not replace it.
        self.assertLess(harness.activity_spread(windows),
                        harness.ACTIVITY_DISCRIMINATION_SPREAD)

    def test_a_lone_pair_is_independent_of_nothing(self):
        # There is no activity to be independent of, and the alternative
        # is dividing by zero.
        windows = [{('Poll', 'net'): 1.5}, {('Poll', 'net'): 1.5}]
        self.assertEqual(set(), harness.independent_of_activity(windows))
        self.assertEqual(set(), harness.independent_of_activity([]))

    def test_activity_spread_is_one_when_there_is_nothing_to_compare(self):
        self.assertEqual(1.0, harness.activity_spread([]))
        self.assertEqual(1.0, harness.activity_spread([{}, {}]))

    def test_activity_levels_total_every_pair(self):
        self.assertEqual(
            [3.0, 7.0],
            harness.activity_levels([{('a', 'b'): 1.0, ('c', 'd'): 2.0},
                                     {('a', 'b'): 3.0, ('c', 'd'): 4.0}]))

    def test_the_discrimination_threshold_admits_a_wobbling_poll(self):
        # ACTIVITY_DISCRIMINATION_SPREAD is the gate the CI test skips
        # below, and it has to leave room for a real poll whose own rate
        # is not perfectly flat -- otherwise a healthy cluster measured on
        # a quiet run reports its polls as workload and the check passes
        # vacuously. Pin the arithmetic that choice rests on.
        # A pair which itself rises by p sits in the numerator of its own
        # share, so the share moves by a/p and not by a. The condition is
        # therefore p squared, not p -- which is worth pinning, because
        # the obvious reading of these two constants is out by a square
        # root and would promise twice the headroom that exists.
        self.assertLessEqual(
            1.2 ** 2 * harness.ACTIVITY_INDEPENDENCE_MARGIN,
            harness.ACTIVITY_DISCRIMINATION_SPREAD,
            'a poll whose rate wobbles by a fifth must still be '
            'recognisable on a run which only just cleared the gate')

        # A fifth of wobble, against other traffic which moved by the
        # gate. Pin both sides of it: the boundary itself is exact, so a
        # run a shade busier recognises the poll and a run a shade flatter
        # does not -- which is the behaviour the skip in database_tier.py
        # relies on, since it is what stops a level run reporting its own
        # polls as workload.
        def wobbling_poll(activity_spread):
            base = 10.0
            return [{('Poll', 'net'): 1.0, ('Work', 'api'): base},
                    {('Poll', 'net'): 1.2,
                     ('Work', 'api'): base * activity_spread}]

        just_inside = harness.ACTIVITY_DISCRIMINATION_SPREAD + 0.1
        self.assertIn(
            ('Poll', 'net'),
            harness.independent_of_activity(wobbling_poll(just_inside)))

        just_outside = harness.ACTIVITY_DISCRIMINATION_SPREAD - 0.1
        self.assertNotIn(
            ('Poll', 'net'),
            harness.independent_of_activity(wobbling_poll(just_outside)))

    def test_a_space_in_a_label_value_does_not_truncate_the_sample(self):
        # Label values may contain spaces. Splitting the line on
        # whitespace, which every copy of this parser used to do, cuts the
        # label block in half and then reads the rest of the labels as the
        # value -- so the sample was dropped on the float() rather than
        # misread, which is why nothing noticed.
        with mock.patch.object(harness.requests, 'get',
                               return_value=FakeResponse(METRICS)):
            pairs = harness.scrape_request_pairs('10.0.0.1')
        self.assertEqual(17.0, pairs[('Get Node', 'api')])

    def test_an_escaped_quote_cannot_forge_a_pair(self):
        # The fixture line is api's, and its operation value contains the
        # text of a caller_daemon="net" label. Splitting on ',' and '='
        # without honouring \" reads that text as a real label and credits
        # the sample to a caller which never made it -- which is a way to
        # push a pair over its ceiling, or to dilute a real one under it,
        # from anything that can set an operation name.
        with mock.patch.object(harness.requests, 'get',
                               return_value=FakeResponse(METRICS)):
            pairs = harness.scrape_request_pairs('10.0.0.1')
        self.assertEqual(13.0, pairs[('Forge",caller_daemon="net', 'api')])
        self.assertNotIn(('Forge\\', '\\"net'), pairs)
        self.assertEqual(41.0, pairs[('GetNode', 'net')])

    def test_parser_matches_the_server_side_parser(self):
        # shakenfist/util/metrics_scrape.py is the same parser for
        # sf-ctl database-load. The CI suite carries its own copy because
        # it imports nothing from the server package; a copy which parses
        # differently would make the two disagree about what the tier is
        # serving, which is the whole thing this budget work is trying to
        # prevent.
        from shakenfist.util import metrics_scrape

        with mock.patch.object(harness.requests, 'get',
                               return_value=FakeResponse(METRICS)):
            ci_pairs = harness.scrape_request_pairs('10.0.0.1')
        self.assertEqual(metrics_scrape.parse_request_pairs(METRICS),
                         ci_pairs)
