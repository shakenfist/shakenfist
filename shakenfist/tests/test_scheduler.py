import ast
import collections
import importlib.util
import os
import random
import re
import time
from unittest import mock

from shakenfist import baseobject
from shakenfist import exceptions
from shakenfist import instance
from shakenfist import mariadb
from shakenfist import scheduler
from shakenfist.config import SFConfig
from shakenfist.constants import DISK_BUSY_PER_SECOND_METRIC
from shakenfist.constants import GiB
from shakenfist.node import nodes_by_free_disk_descending
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
SIZING_PATH = os.path.join(
    REPO_ROOT, 'shakenfist', 'deploy', 'shakenfist_ci', 'sizing.py')
HEADROOM_REPORT_PATH = os.path.join(
    REPO_ROOT, 'tools', 'ci_headroom_report.py')
CLUSTER_CI_NODES_PATH = os.path.join(
    REPO_ROOT, 'shakenfist', 'deploy', 'shakenfist_ci', 'cluster_ci_tests',
    'test_nodes.py')

# The cluster_capacity ledger's published key set, in the order
# summarize_resources() publishes it. This is a contract and not an
# implementation detail: the 'cluster-capacity' capability token exists
# so a client can feature-detect this payload, so a figure added or
# removed is an API change and a figure's name is part of it. The list
# scheduler.py ships is derived -- mariadb.CLUSTER_CAPACITY_COUNTERS plus
# the unallocated_* headroom -- which means adding a counter widens the
# published payload with no edit anywhere near the API, which is what
# this pin is for. The same lesson taken from a capability token that
# once shipped missing, and pinned in
# shakenfist/tests/external_api/test_root.py.
PUBLISHED_CLUSTER_CAPACITY_FIGURES = (
    'updated_at',
    'total_cpus', 'total_memory_mb', 'total_disk_gb',
    'claimed_cpus', 'claimed_memory_mb', 'claimed_disk_gb',
    'unclaimed_used_cpus', 'unclaimed_used_memory_mb',
    'unclaimed_used_disk_gb',
    'unallocated_cpus', 'unallocated_memory_mb', 'unallocated_disk_gb',
)


def _load_by_path(name, path):
    """Load a module which cannot be imported, by path.

    Two of the three readers of the published CPU ceiling are
    deliberately unimportable from here. ``shakenfist_ci/sizing.py``
    imports nothing from the functional suite so that it can be loaded
    this way, and ``tools/`` is not a package at all because the headroom
    report has to run under stock python3 on a CI runner. Neither can
    import this server, which is why the agreement between them and it
    needs asserting rather than arranging.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _module_constants(path, names):
    """Read module level literal assignments without importing the module.

    The cluster CI suite imports shakenfist_client, which is not a test
    dependency of this repository, so nothing under
    ``shakenfist/deploy/shakenfist_ci/cluster_ci_tests/`` can be
    imported here. ``test_noderesourcehealth_script.py`` reads that tree
    with ``ast`` for the same reason.
    """
    with open(path) as f:
        tree = ast.parse(f.read())

    found = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in names:
                found[target.id] = ast.literal_eval(node.value)

    missing = sorted(set(names) - set(found))
    if missing:
        raise AssertionError(
            '%s no longer defines %s' % (path, ', '.join(missing)))
    return found


fake_config = SFConfig(
    NODE_NAME='node01',
    # The deciding node, which is where _publish_decision() addresses a
    # decision's per-node working. Set here rather than left at None so
    # that every test in this file exercises the split rather than the
    # fallback a process without a resolved node uuid takes.
    NODE_UUID='7a3c7a0e-2b47-4cf6-9e1a-0b1d9a0f5e01',
    SCHEDULER_CACHE_TIMEOUT=30,
    CPU_OVERCOMMIT_RATIO=16.0,
    RAM_OVERCOMMIT_RATIO=1.5,
    NODE_RAM_RESERVATION_GB=5.0,
    NODE_CPU_RESERVATION_THREADS=2,
    NETWORK_NODE_IP='10.0.0.1',
)


class SchedulerTestCase(base.ShakenFistTestCase):
    # One network node and three hypervisors, which is enough for every
    # test here but the ones which need a node dropped at each of
    # several stages and survivors left over to order.
    NODE_COUNT = 4

    # Where _publish_decision() addresses a decision's per-node working.
    DECIDING_NODE = [(ObjectType.NODE, fake_config.NODE_UUID)]

    def setUp(self):
        super().setUp()

        self.recorded_op = mock.patch(
            'shakenfist.util.general.RecordedOperation')
        self.recorded_op.start()
        self.addCleanup(self.recorded_op.stop)

        self.mock_config = mock.patch(
            'shakenfist.scheduler.config', fake_config)
        self.mock_config.start()
        self.addCleanup(self.mock_config.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=self.NODE_COUNT)
        self.mock_mariadb.setup()

    def _node_uuid(self, fqdn):
        """Helper to get node UUID from FQDN."""
        return self.mock_mariadb.node_uuids[fqdn]

    def _node_uuids_set(self, *fqdns):
        """Helper to get a set of node UUIDs from FQDNs."""
        return {self.mock_mariadb.node_uuids[f] for f in fqdns}

    def _all_hypervisor_uuids(self):
        """Helper to get UUIDs of all hypervisor nodes (excludes node1_net)."""
        return {self.mock_mariadb.node_uuids[n]
                for n in self.mock_mariadb.node_names
                if n != 'node1_net'}

    def _events(self, aem, name):
        """Every call which published this event, in the order published."""
        return [c for c in aem.call_args_list if c.args[2] == name]

    def _figure_events(self, aem, name):
        """Every admin half of this event, in the order published.

        A decision event which carries per-node capacity or load working
        is published twice: the working against the node the decision
        was made on, whose events are admin-only, and a reduced copy
        against the instance, whose event log its own namespace reads.
        A test reading the working reads the node's half. See
        scheduler._publish_decision().
        """
        return [c for c in self._events(aem, name)
                if c.args[1] == self.DECIDING_NODE]

    def _tenant_events(self, aem, name):
        """Every namespace-facing half of this event, in order."""
        return [c for c in self._events(aem, name)
                if c.args[1] != self.DECIDING_NODE]

    def _final_weights(self, aem):
        """The selection weights the decision published, by node uuid.

        The ``schedule final candidates`` event carries the weight the
        ordering gave every candidate, which is the deterministic half
        of the selection -- read it rather than estimating it from a
        sample of draws.
        """
        final = self._figure_events(aem, 'schedule final candidates')
        self.assertEqual(1, len(final))
        return final[0].kwargs['extra']['weights']

    def _snapshot(self, s, capacity=None):
        """The two accounts a filter reads, as the decision hands them over.

        A filter called directly still has to be given both the measured
        figures and the committed counters, because it reads both. The
        counters default to an empty but readable table, which is the
        state of a cluster the reconciler has not sized.
        """
        rows = {} if capacity is None else capacity
        return scheduler.PlacementSnapshot(s.metrics, lambda: (rows, False))


class LowResourceTestCase(SchedulerTestCase):
    """Test low resource exceptions."""

    def test_no_metrics(self):
        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        exc = self.assertRaises(exceptions.LowResourceException,
                                scheduler.Scheduler().find_candidates,
                                fake_inst)
        self.assertEqual(
            'No nodes remaining at scheduling stage is_hypervisor', str(exc))
        self.assertEqual('is_hypervisor', exc.stage)

    def test_requested_too_many_cpu(self):
        self.mock_mariadb.set_node_metrics_same({
            'cpu_max_per_instance': 5,
            'cpu_total_instance_vcpus': 4,
            'cpu_available': 12
        })

        fake_inst = self.mock_mariadb.create_instance('fake-inst', cpus=6)
        exc = self.assertRaises(exceptions.LowResourceException,
                                scheduler.Scheduler().find_candidates,
                                fake_inst)
        self.assertEqual(
            'No nodes remaining at scheduling stage cpu_max_per_instance',
            str(exc))
        self.assertEqual('cpu_max_per_instance', exc.stage)

    def test_not_enough_cpu(self):
        self.mock_mariadb.set_node_metrics_same({
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'cpu_total_instance_vcpus': 4*16,
            'memory_available': 5*1024+1024-1,
            'memory_max': 24000,
            'disk_free_instances': 2000*GiB,
            'cpu_available': 4
        })

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        exc = self.assertRaises(exceptions.LowResourceException,
                                scheduler.Scheduler().find_candidates,
                                fake_inst)
        self.assertEqual(
            'No nodes remaining at scheduling stage sufficient_idle_cpu',
            str(exc))
        self.assertEqual('sufficient_idle_cpu', exc.stage)

    def test_not_enough_ram_for_system(self):
        self.mock_mariadb.set_node_metrics_same({
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'memory_available': 5*1024+1024-1,
            'memory_max': 24000,
            'disk_free_instances': 2000*GiB,
            'cpu_total_instance_vcpus': 4,
            'cpu_available': 12
        })

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        exc = self.assertRaises(exceptions.LowResourceException,
                                scheduler.Scheduler().find_candidates,
                                fake_inst)
        self.assertEqual(
            'No nodes remaining at scheduling stage sufficient_idle_memory',
            str(exc))
        self.assertEqual('sufficient_idle_memory', exc.stage)

    def test_not_enough_ram_on_node(self):
        self.mock_mariadb.set_node_metrics_same({
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'memory_available': 10000,
            'memory_max': 10000,
            'memory_total_instance_actual': 15001,
            'disk_free_instances': 2000*GiB,
            'cpu_total_instance_vcpus': 4,
            'cpu_available': 12
        })

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        exc = self.assertRaises(exceptions.LowResourceException,
                                scheduler.Scheduler().find_candidates,
                                fake_inst)
        self.assertEqual(
            'No nodes remaining at scheduling stage sufficient_idle_memory',
            str(exc))
        self.assertEqual('sufficient_idle_memory', exc.stage)

    def test_not_enough_disk(self):
        # No disk_reservation_gb is published, so admission falls back to the
        # config default NODE_DISK_RESERVATION_GB (20): 20 GiB free - 20 = 0 GB
        # of headroom, and a 21 GB request is rejected. This is numerically
        # identical to the retired MINIMUM_FREE_DISK behaviour.
        self.mock_mariadb.set_node_metrics_same({
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'memory_available': 22000,
            'memory_max': 24000,
            'disk_free_instances': 20*GiB,
            'cpu_total_instance_vcpus': 4,
            'cpu_available': 12
        })

        fake_inst = self.mock_mariadb.create_instance(
            'fake-inst', disk_spec=[{
                    'base': 'cirros',
                            'size': 21
                }])

        exc = self.assertRaises(exceptions.LowResourceException,
                                scheduler.Scheduler().find_candidates,
                                fake_inst)
        self.assertEqual(
            'No nodes remaining at scheduling stage sufficient_free_disk',
            str(exc))
        self.assertEqual('sufficient_free_disk', exc.stage)

    def test_not_enough_disk_bandwidth(self):
        # The resources daemon serialises this metric as a float string, so
        # the value here deliberately isn't int() parseable.
        self.mock_mariadb.set_node_metrics_same({
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'memory_available': 22000,
            'memory_max': 24000,
            'disk_free_instances': 200*GiB,
            'cpu_total_instance_vcpus': 4,
            'cpu_available': 12,
            DISK_BUSY_PER_SECOND_METRIC: '2000.5'
        })

        fake_inst = self.mock_mariadb.create_instance(
            'fake-inst', disk_spec=[{
                'base': 'cirros',
                'size': 21
            }])

        exc = self.assertRaises(exceptions.LowResourceException,
                                scheduler.Scheduler().find_candidates,
                                fake_inst)
        self.assertEqual(
            'No nodes remaining at scheduling stage sufficient_idle_disk',
            str(exc))
        self.assertEqual('sufficient_idle_disk', exc.stage)

    def test_disk_bandwidth_below_threshold(self):
        # The resources daemon publishes this metric as a float (delta divided
        # by sample spacing), which may round-trip as a string like '16.6'.
        # int() would raise ValueError here, so ensure we parse it as a float.
        self.mock_mariadb.set_node_metrics_same({
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'memory_available': 22000,
            'memory_max': 24000,
            'disk_free_instances': 200*GiB,
            'cpu_total_instance_vcpus': 4,
            'cpu_available': 12,
            DISK_BUSY_PER_SECOND_METRIC: '16.6'
        })

        fake_inst = self.mock_mariadb.create_instance(
            'fake-inst', disk_spec=[{
                'base': 'cirros',
                'size': 21
            }])

        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(self._all_hypervisor_uuids(), set(nodes))

    def test_ok(self):
        self.mock_mariadb.set_node_metrics_same()

        fake_inst = self.mock_mariadb.create_instance('fake-inst')

        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(self._all_hypervisor_uuids(), set(nodes))


class CorrectAllocationTestCase(SchedulerTestCase):
    """Test correct node allocation."""

    def test_any_node_but_not_network_node(self):
        self.mock_mariadb.create_instance('instance-1',
                                          place_on_node='node3')
        self.mock_mariadb.set_node_metrics_same()

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(self._all_hypervisor_uuids(), set(nodes))


class ForcedCandidatesTestCase(SchedulerTestCase):
    """Test when we force candidates."""

    def setUp(self):
        super().setUp()
        self.mock_mariadb.set_node_metrics_same()

    def test_only_two(self):
        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        candidates = [self._node_uuid('node1_net'),
                      self._node_uuid('node2')]
        nodes = scheduler.Scheduler().find_candidates(
            fake_inst, candidates=candidates).candidates
        self.assertSetEqual(
            self._node_uuids_set('node2'), set(nodes))

    def test_no_such_node(self):
        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        exc = self.assertRaises(
            exceptions.CandidateNodeNotFoundException,
            scheduler.Scheduler().find_candidates,
            fake_inst, candidates=['barry'])
        # The message is recorded against the user's instance when a
        # forced placement fails, so a bare node UUID is not enough
        # (issue 4113).
        self.assertEqual(
            'candidate node barry is not in the active node list, or its '
            'metrics were unreadable', str(exc))

    def test_empty_forced_list_is_nowhere_not_everywhere(self):
        # The preflight redirect builds "every node except this one",
        # and on a single-node metrics snapshot that set is empty. An
        # empty forced list must mean there is nowhere else to go, not
        # fall open to the whole cluster -- which re-offers the one
        # node the caller built the list to exclude (issue 4001).
        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        exc = self.assertRaises(
            exceptions.LowResourceException,
            scheduler.Scheduler().find_candidates,
            fake_inst, candidates=[])
        self.assertEqual(
            'No nodes remaining at scheduling stage pre_schedule', str(exc))
        self.assertEqual('pre_schedule', exc.stage)

    def test_empty_forced_list_is_published_as_forced(self):
        # The schedule events are the primary diagnostic surface for
        # placement decisions: a redirect with nowhere to go must not
        # publish itself as a fresh whole-cluster decision (issue 4001).
        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            self.assertRaises(
                exceptions.LowResourceException,
                scheduler.Scheduler().find_candidates,
                fake_inst, candidates=[])

        inputs = [c for c in aem.call_args_list
                  if c.args[2] == 'schedule inputs']
        self.assertEqual(1, len(inputs))
        self.assertTrue(inputs[0].kwargs['extra']['forced_candidates'])

        initial = [c for c in aem.call_args_list
                   if c.args[2] == 'schedule initial candidates']
        self.assertEqual(1, len(initial))
        self.assertEqual([], initial[0].kwargs['extra']['candidates'])

    def test_unforced_call_is_published_as_unforced(self):
        # The other side of the discriminator: passing no candidates at
        # all must still read as an open, whole-cluster decision.
        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            scheduler.Scheduler().find_candidates(fake_inst)

        inputs = [c for c in aem.call_args_list
                  if c.args[2] == 'schedule inputs']
        self.assertEqual(1, len(inputs))
        self.assertFalse(inputs[0].kwargs['extra']['forced_candidates'])


class MetricsRefreshTestCase(SchedulerTestCase):
    """Test that we refresh metrics."""

    def test_refresh(self):
        self.mock_mariadb.set_node_metrics_same({
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'memory_available': 22000,
            'memory_max': 24000,
            'disk_free_instances': 2000*GiB,
            'cpu_total_instance_vcpus': 4,
            'cpu_available': 12
        })

        fake_inst = self.mock_mariadb.create_instance('fake-inst')

        net_uuid = self._node_uuid('node1_net')
        s = scheduler.Scheduler()
        s.find_candidates(fake_inst)
        self.assertEqual(22000, s.metrics[net_uuid]['memory_available'])

        self.mock_mariadb.set_node_metrics_same({
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'memory_available': 11000,
            'memory_max': 24000,
            'disk_free_instances': 2000*GiB,
            'cpu_total_instance_vcpus': 4,
            'cpu_available': 12
        })
        s.metrics_updated = time.time() - 400
        s.find_candidates(fake_inst)
        self.assertEqual(11000, s.metrics[net_uuid]['memory_available'])


class ScheduleInputsFreshnessTestCase(SchedulerTestCase):
    """The schedule inputs event describes the metrics the decision used.

    Issue 4521: the event published the age of the cache the decision
    replaced -- measured before the refresh that exceeding the cache
    timeout triggers -- so a routine decision made on freshly loaded
    metrics read from the event log as placement on hour-old data.
    """

    def _schedule_inputs_extra(self, aem):
        inputs = [c for c in aem.call_args_list
                  if c.args[2] == 'schedule inputs']
        self.assertEqual(1, len(inputs))
        return inputs[0].kwargs['extra']

    def test_expired_cache_reports_post_refresh_age(self):
        self.mock_mariadb.set_node_metrics_same()
        fake_inst = self.mock_mariadb.create_instance('fake-inst')

        s = scheduler.Scheduler()
        s.metrics_updated = time.time() - 3415
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            s.find_candidates(fake_inst)

        extra = self._schedule_inputs_extra(aem)
        self.assertTrue(extra['metrics_refreshed'])
        # The age of the snapshot the decision read, not the 3415 second
        # old cache the refresh replaced.
        self.assertLess(extra['metrics_age_seconds'], 30)

    def test_warm_cache_reports_cache_age_without_refresh(self):
        self.mock_mariadb.set_node_metrics_same()
        fake_inst = self.mock_mariadb.create_instance('fake-inst')

        s = scheduler.Scheduler()
        # Within fake_config's 30 second SCHEDULER_CACHE_TIMEOUT, so the
        # decision reads the cached snapshot and the age published is
        # that snapshot's real age.
        s.metrics_updated = time.time() - 10
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            s.find_candidates(fake_inst)

        extra = self._schedule_inputs_extra(aem)
        self.assertFalse(extra['metrics_refreshed'])
        self.assertGreaterEqual(extra['metrics_age_seconds'], 10)
        self.assertLess(extra['metrics_age_seconds'], 30)

    def test_oldest_node_row_bounds_the_decision(self):
        self.mock_mariadb.set_node_metrics_same()
        node2_uuid = self._node_uuid('node2')
        self.mock_mariadb.node_metrics_store[node2_uuid]['timestamp'] = \
            time.time() - 50

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            scheduler.Scheduler().find_candidates(fake_inst)

        extra = self._schedule_inputs_extra(aem)
        oldest = extra['oldest_node_metrics_age_seconds']
        self.assertGreaterEqual(oldest, 50)
        self.assertLess(oldest, 60)

    def test_a_discarded_stale_row_does_not_set_the_bound(self):
        # get_active_node_metrics() discards rows older than 120 seconds
        # rather than offering them, so a node whose daemon has stopped
        # publishing must not drag the bound out either.
        self.mock_mariadb.set_node_metrics_same()
        node2_uuid = self._node_uuid('node2')
        self.mock_mariadb.node_metrics_store[node2_uuid]['timestamp'] = \
            time.time() - 400

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            scheduler.Scheduler().find_candidates(fake_inst)

        extra = self._schedule_inputs_extra(aem)
        self.assertLess(extra['oldest_node_metrics_age_seconds'], 30)

    def test_no_usable_rows_reports_none(self):
        self.mock_mariadb.set_node_metrics_same()
        for row in self.mock_mariadb.node_metrics_store.values():
            row['timestamp'] = time.time() - 400

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            self.assertRaises(
                exceptions.LowResourceException,
                scheduler.Scheduler().find_candidates, fake_inst)

        extra = self._schedule_inputs_extra(aem)
        self.assertIsNone(extra['oldest_node_metrics_age_seconds'])


class WeightedShuffleTestCase(base.ShakenFistTestCase):
    """The draw itself: that an Efraimidis-Spirakis key honours its weight.

    This is arithmetic on ``random`` -- no scheduler, no metrics rows,
    no events -- so thousands of draws cost microseconds.
    LoadAwareOrderingTestCase and RamAwareOrderingTestCase make the
    other half of the claim, that the decision computes the weights it
    means to, by reading the weights out of the event which publishes
    them (issue 4992).
    """

    DRAWS = 20000

    def _first_places(self, weights):
        """How often each candidate led, over many draws."""
        candidates = sorted(weights)
        wins = collections.Counter()
        for _ in range(self.DRAWS):
            ordered = scheduler._weighted_shuffle(candidates, weights)
            wins[ordered[0]] += 1
        return wins

    def test_a_double_weight_leads_about_twice_as_often(self):
        # The load headroom shape from LoadAwareOrderingTestCase: the
        # weights the decision computes there are 6.1 and 12.1, and a
        # candidate's share of first places is its share of the total
        # weight.
        random.seed(42)
        wins = self._first_places({'small': 6.1, 'big': 12.1})
        ratio = wins['big'] / wins['small']
        self.assertTrue(
            1.83 <= ratio <= 2.13,
            f'Expected a 12.1:6.1 weighting to lead {12.1 / 6.1:.3f}x as '
            f'often, got {ratio} ({wins})')

    def test_a_far_larger_weight_dominates(self):
        # The RAM commitment shape from RamAwareOrderingTestCase: 0.01
        # against 0.095, a 9.5x weighting. Small weights mean large key
        # exponents, which is the arm of this arithmetic the ordering
        # tests reach.
        random.seed(42)
        wins = self._first_places({'committed': 0.01, 'free': 0.095})
        ratio = wins['free'] / wins['committed']
        self.assertTrue(
            8.5 <= ratio <= 10.5,
            f'Expected a 0.095:0.01 weighting to lead 9.5x as often, got '
            f'{ratio} ({wins})')

    def test_equal_weights_spread_evenly(self):
        # Nodes which look alike stay interchangeable, which is what
        # keeps a burst scheduled against one stale snapshot from
        # stacking onto a single "best" node.
        random.seed(42)
        wins = self._first_places({'a': 4.0, 'b': 4.0, 'c': 4.0})
        for node in ('a', 'b', 'c'):
            share = wins[node] / self.DRAWS
            self.assertTrue(
                0.31 <= share <= 0.36,
                f'Expected {node} to lead about a third of the time, got '
                f'{share} ({wins})')

    def test_the_whole_list_is_ordered_not_one_winner_drawn(self):
        # Sampling without replacement: the caller walks the tail when a
        # capacity guard refuses the head, so every candidate has to
        # still be there, exactly once, however lopsided the weights.
        random.seed(42)
        weights = {'a': 0.1, 'b': 12.0, 'c': 0.1, 'd': 3.0}
        for _ in range(1000):
            ordered = scheduler._weighted_shuffle(sorted(weights), weights)
            self.assertEqual(['a', 'b', 'c', 'd'], sorted(ordered))
            self.assertEqual(4, len(ordered))

    def test_a_tiny_weight_is_ordered_last_far_more_than_first(self):
        # The tail is weighted too, not merely the head.
        random.seed(42)
        firsts = 0
        lasts = 0
        weights = {'tiny': 0.1, 'big': 9.0, 'bigger': 12.0}
        for _ in range(self.DRAWS):
            ordered = scheduler._weighted_shuffle(sorted(weights), weights)
            if ordered[0] == 'tiny':
                firsts += 1
            if ordered[-1] == 'tiny':
                lasts += 1
        self.assertGreater(lasts, 10 * firsts, f'{firsts} vs {lasts}')

    def test_an_empty_candidate_list_orders_to_nothing(self):
        self.assertEqual([], scheduler._weighted_shuffle([], {}))


class LoadAwareOrderingTestCase(SchedulerTestCase):
    """Test load-per-thread bucketing and headroom-weighted selection.

    The bucketing orders the candidate list; it does not shorten it.
    Every node here has passed every admission filter, so a busier one
    goes to the tail rather than being discarded -- the caller walks
    the list against a capacity guard which can refuse the head of it.
    """

    def test_loaded_small_node_loses_to_idle_big_nodes(self):
        # The sfcbr 2026-07-17 incident shape: a small node already under
        # heavy load must not share the winning bucket with idle large
        # nodes, even though every raw load here rounds to a floor() value
        # that the old bucketing would have needed >= 1.0 differences to
        # separate.
        self.mock_mariadb.set_node_metrics_same()
        self.mock_mariadb.update_node_metrics('node2', {
            'cpu_max': 12, 'cpu_schedulable': 8, 'cpu_load_1': 9.0})
        for n in ['node3', 'node4']:
            self.mock_mariadb.update_node_metrics(n, {
                'cpu_max': 24, 'cpu_schedulable': 22, 'cpu_load_1': 1.0})

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        for seed in range(20):
            random.seed(seed)
            nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
            self.assertSetEqual(
                self._node_uuids_set('node3', 'node4'), set(nodes[:2]))
            self.assertEqual(self._node_uuid('node2'), nodes[-1])

    def test_a_busier_node_is_ordered_last_not_dropped(self):
        # The regression which cost merge CI five creates on
        # 2026-08-14: the busiest node won the bucket ordering, the
        # capacity guard refused it, and because the ordering had
        # discarded the other two viable nodes the walk had nothing left
        # to try and the create 507ed. Ordering must leave them in the
        # list, behind the preferred node, for the walk to fall through
        # to.
        self.mock_mariadb.set_node_metrics_same()
        for n, load in [('node2', 8.0), ('node3', 0.2), ('node4', 4.0)]:
            self.mock_mariadb.update_node_metrics(n, {
                'cpu_max': 12, 'cpu_schedulable': 8, 'cpu_load_1': load})

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        random.seed(1)
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertEqual(
            [self._node_uuid(n) for n in ['node3', 'node4', 'node2']], nodes)

    def test_similar_nodes_share_bucket_and_spread(self):
        # Nodes with similar normalised load land in the same coarse
        # bucket, and every one of them leads the candidate list for some
        # seed -- a burst scheduled against one stale snapshot still
        # spreads rather than stacking on a single "best" node.
        self.mock_mariadb.set_node_metrics_same()
        for n, load in [('node2', 0.3), ('node3', 0.5), ('node4', 0.1)]:
            self.mock_mariadb.update_node_metrics(n, {
                'cpu_max': 24, 'cpu_schedulable': 22, 'cpu_load_1': load})

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        firsts = set()
        for seed in range(50):
            random.seed(seed)
            nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
            self.assertSetEqual(
                self._node_uuids_set('node2', 'node3', 'node4'), set(nodes))
            firsts.add(nodes[0])
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node3', 'node4'), firsts)

    def test_selection_is_weighted_by_headroom(self):
        # Two nodes in the same bucket but with roughly 2x different load
        # headroom: the bigger node is weighted to lead the list about
        # twice as often.
        #
        # The weights are the deterministic half of the decision, and
        # the final-candidates event already publishes them, so this
        # reads the weights the decision computed and asserts the ratio
        # exactly. That the draw honours a weight ratio is arithmetic on
        # random, checked over many cheap draws in
        # WeightedShuffleTestCase rather than by rerunning the whole
        # scheduling pipeline a thousand times (issue 4992).
        self.mock_mariadb.set_node_metrics_same()
        # weight = 0.75 * 12 - 2.9 = 6.1, normalised load 0.24 (bucket 0)
        self.mock_mariadb.update_node_metrics('node2', {
            'cpu_max': 12, 'cpu_schedulable': 12, 'cpu_load_1': 2.9})
        # weight = 0.75 * 22 - 4.4 = 12.1, normalised load 0.2 (bucket 0)
        self.mock_mariadb.update_node_metrics('node3', {
            'cpu_max': 24, 'cpu_schedulable': 22, 'cpu_load_1': 4.4})
        # Push node4 out of the winning bucket entirely.
        self.mock_mariadb.update_node_metrics('node4', {
            'cpu_max': 12, 'cpu_schedulable': 12, 'cpu_load_1': 11.0})

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        random.seed(42)
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates

        # The ordering claim: the two nodes in the winning bucket lead,
        # and the busy node is behind them rather than discarded.
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node3'), set(nodes[:2]))
        self.assertEqual(self._node_uuid('node4'), nodes[-1])

        weights = self._final_weights(aem)
        self.assertAlmostEqual(6.1, weights[self._node_uuid('node2')])
        self.assertAlmostEqual(12.1, weights[self._node_uuid('node3')])
        self.assertAlmostEqual(
            12.1 / 6.1,
            weights[self._node_uuid('node3')] /
            weights[self._node_uuid('node2')])

    def test_missing_cpu_schedulable_falls_back_to_synthetic(self):
        # Metrics rows written by an older resources daemon lack the
        # reservation-aware cpu_schedulable field; those nodes get a
        # synthetic reservation by subtracting the configured per-node
        # thread reservation (2 threads here), per-node, without error.
        self.mock_mariadb.set_node_metrics_same()
        self.mock_mariadb.update_node_metrics('node2', {
            'cpu_max': 12, 'cpu_load_1': 4.0})
        self.mock_mariadb.update_node_metrics('node3', {
            'cpu_max': 12, 'cpu_load_1': 0.5})
        self.mock_mariadb.update_node_metrics('node4', {
            'cpu_max': 12, 'cpu_load_1': 0.4})

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        random.seed(1)
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        # node2 has normalised load 4.0 / 10 = 0.40 (bucket 1); the
        # others are in bucket 0 and so lead the ordering.
        self.assertSetEqual(
            self._node_uuids_set('node3', 'node4'), set(nodes[:2]))
        self.assertEqual(self._node_uuid('node2'), nodes[-1])

    def test_old_dialect_fallback_ignores_infra_role(self):
        # The synthetic fallback no longer applies a role-aware bump: it
        # subtracts the flat per-node thread reservation regardless of the
        # role flags an old-dialect row carries. So an old-dialect
        # infra-role node and an old-dialect plain node with identical
        # cpu_max size identically (max(1, 12 - 2) = 10 schedulable
        # threads) and share a bucket -- the infra node is neither
        # favoured nor penalised. (Under the retired role-aware fallback
        # the infra node would have sized to 8 threads, normalised load
        # 2.0 / 8 = 0.25 -> bucket 1, splitting it from the plain node's
        # 2.0 / 10 = 0.20 -> bucket 0.)
        self.mock_mariadb.set_node_metrics_same()
        self.mock_mariadb.update_node_metrics('node2', {
            'cpu_max': 12, 'cpu_load_1': 2.0, 'is_database_node': True})
        self.mock_mariadb.update_node_metrics('node3', {
            'cpu_max': 12, 'cpu_load_1': 2.0})
        self.mock_mariadb.update_node_metrics('node4', {
            'cpu_max': 12, 'cpu_load_1': 12.0})

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        random.seed(1)
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node3'), set(nodes[:2]))
        self.assertEqual(self._node_uuid('node4'), nodes[-1])


class ReservedCapacityAdmissionTestCase(SchedulerTestCase):
    """Test admission against reserved, schedulable capacity."""

    def _baseline(self, **overrides):
        # A metrics baseline that passes every admission stage, built on
        # the same shapes the LowResourceTestCase tests use. The fake
        # config pins CPU_OVERCOMMIT_RATIO=16.0 and
        # NODE_RAM_RESERVATION_GB=5.0.
        metrics = {
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'memory_available': 22000,
            'memory_max': 24000,
            'disk_free_instances': 2000*GiB,
            'cpu_total_instance_vcpus': 4,
            'cpu_available': 12,
        }
        metrics.update(overrides)
        return metrics

    def test_admission_flips_at_schedulable_boundary(self):
        # cpu_schedulable=2 and a ratio of 16 cap a node at 32 vCPUs,
        # even though cpu_max=4 would historically have allowed 64.
        self.mock_mariadb.set_node_metrics_same(self._baseline(
            cpu_schedulable=2, cpu_total_instance_vcpus=30))

        fits = self.mock_mariadb.create_instance('fits', cpus=2)
        nodes = scheduler.Scheduler().find_candidates(fits).candidates
        self.assertSetEqual(self._all_hypervisor_uuids(), set(nodes))

        does_not_fit = self.mock_mariadb.create_instance('does-not-fit', cpus=3)
        exc = self.assertRaises(exceptions.LowResourceException,
                                scheduler.Scheduler().find_candidates,
                                does_not_fit)
        self.assertEqual(
            'No nodes remaining at scheduling stage sufficient_idle_cpu',
            str(exc))
        self.assertEqual('sufficient_idle_cpu', exc.stage)

    def test_infra_role_node_admits_less(self):
        # Two identically sized machines, but one has an extra core
        # reserved for cluster-wide daemons (smaller cpu_schedulable). A
        # request that fits the plain nodes must not land on the infra
        # node.
        self.mock_mariadb.set_node_metrics_same(self._baseline(
            cpu_max=12, cpu_schedulable=10, cpu_total_instance_vcpus=120))
        self.mock_mariadb.update_node_metrics('node2', {'cpu_schedulable': 8})

        fake_inst = self.mock_mariadb.create_instance('fake-inst', cpus=10)
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node3', 'node4'), set(nodes))

    def test_ram_check_honours_published_reservation(self):
        # memory_reserved_mb=6144 leaves exactly 1024 MB for the default
        # 1024 MB instance; one fewer MB available must reject.
        self.mock_mariadb.set_node_metrics_same(self._baseline(
            memory_available=6144+1024, memory_reserved_mb=6144))
        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(self._all_hypervisor_uuids(), set(nodes))

        self.mock_mariadb.set_node_metrics_same(self._baseline(
            memory_available=6144+1024-1, memory_reserved_mb=6144))
        fake_inst2 = self.mock_mariadb.create_instance('fake-inst2')
        exc = self.assertRaises(exceptions.LowResourceException,
                                scheduler.Scheduler().find_candidates,
                                fake_inst2)
        self.assertEqual(
            'No nodes remaining at scheduling stage sufficient_idle_memory',
            str(exc))
        self.assertEqual('sufficient_idle_memory', exc.stage)

    def test_ram_check_falls_back_to_config_reservation(self):
        # Without a published memory_reserved_mb the check falls back to
        # NODE_RAM_RESERVATION_GB (5 GB in the fake config).
        self.mock_mariadb.set_node_metrics_same(self._baseline(
            memory_available=5*1024+1024))
        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(self._all_hypervisor_uuids(), set(nodes))

        self.mock_mariadb.set_node_metrics_same(self._baseline(
            memory_available=5*1024+1024-1))
        fake_inst2 = self.mock_mariadb.create_instance('fake-inst2')
        self.assertRaises(exceptions.LowResourceException,
                          scheduler.Scheduler().find_candidates,
                          fake_inst2)

    def test_missing_memory_max_rejects_node(self):
        # A metrics row without memory_max must reject the node with a
        # reason, not raise ZeroDivisionError out of find_candidates.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        node2_metrics = self.mock_mariadb.node_metrics_store[
            self._node_uuid('node2')]['metrics']
        del node2_metrics['memory_max']

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node3', 'node4'), set(nodes))

    def test_summarize_totals_exclude_overpacked_nodes(self):
        # A node packed beyond the admission cap reports negative
        # per-node headroom (honestly), but the cluster totals must only
        # sum the genuine headroom of the other nodes.
        self.mock_mariadb.set_node_metrics_same(self._baseline(
            cpu_max=12, cpu_schedulable=10, cpu_total_instance_vcpus=0))
        self.mock_mariadb.update_node_metrics('node2', {
            'cpu_total_instance_vcpus': 500,
            'memory_total_instance_actual': 1000000})

        s = scheduler.Scheduler()
        resources = s.summarize_resources()

        node2 = resources['per_node'][self._node_uuid('node2')]
        self.assertLess(node2['cpu_available'], 0)
        self.assertLess(node2['ram_available'], 0)

        expected_cpu = sum(
            max(0, per_node['cpu_available'])
            for per_node in resources['per_node'].values())
        expected_ram = sum(
            max(0, per_node['ram_available'])
            for per_node in resources['per_node'].values())
        self.assertEqual(expected_cpu, resources['total']['cpu_available'])
        self.assertEqual(expected_ram, resources['total']['ram_available'])
        self.assertGreater(resources['total']['cpu_available'], 0)

    def test_summarize_resources_matches_admission(self):
        # The admin resources API must report numbers computed with the
        # same arithmetic the admission checks use, for both new-dialect
        # and old-dialect (fallback) metrics rows.
        self.mock_mariadb.set_node_metrics_same(self._baseline(
            cpu_max=12, cpu_schedulable=10, cpu_total_instance_vcpus=7,
            memory_reserved_mb=6144))
        self.mock_mariadb.update_node_metrics('node3', {
            'cpu_max': 24, 'cpu_schedulable': 22, 'memory_reserved_mb': 8192})
        # node4 is an old-dialect row: fallback arithmetic applies.
        node4_metrics = self.mock_mariadb.node_metrics_store[
            self._node_uuid('node4')]['metrics']
        del node4_metrics['cpu_schedulable']
        del node4_metrics['memory_reserved_mb']

        s = scheduler.Scheduler()
        resources = s.summarize_resources()

        for n, per_node in resources['per_node'].items():
            metrics = s.metrics[n]
            # The expected base must mirror _schedulable_threads(): the
            # published value when present, otherwise the synthetic
            # reservation subtracting the flat per-node thread reservation
            # (NODE_CPU_RESERVATION_THREADS=2), with no infra-role bump.
            expected_base = metrics.get('cpu_schedulable')
            if not expected_base:
                expected_base = max(1, metrics.get('cpu_max', 0) - 2)
            expected_reserved = metrics.get(
                'memory_reserved_mb', int(5.0 * 1024))

            self.assertEqual(expected_base, per_node['cpu_schedulable'])
            self.assertEqual(expected_reserved, per_node['memory_reserved_mb'])
            self.assertEqual(
                expected_base * 16.0 -
                metrics.get('cpu_total_instance_vcpus', 0),
                per_node['cpu_available'])
            self.assertEqual(
                metrics.get('memory_available', 0) - expected_reserved,
                per_node['ram_max_per_instance'])

    def test_summarize_resources_publishes_clamp_flags(self):
        # A node whose reservation was clamped by the resources daemon
        # (issue 4201) must be distinguishable from one whose published
        # values are the configured reservation's arithmetic; nodes with
        # no flag in their metrics (an old-dialect row mid-upgrade)
        # report False rather than omitting the field.
        self.mock_mariadb.set_node_metrics_same(self._baseline(
            cpu_max=12, cpu_schedulable=10, memory_reserved_mb=6144))
        self.mock_mariadb.update_node_metrics('node3', {
            'cpu_schedulable': 1,
            'cpu_reservation_clamped': True,
            'memory_reserved_mb': 5980,
            'memory_reservation_clamped': True})

        resources = scheduler.Scheduler().summarize_resources()

        clamped = resources['per_node'][self._node_uuid('node3')]
        self.assertTrue(clamped['cpu_reservation_clamped'])
        self.assertTrue(clamped['memory_reservation_clamped'])
        for n, per_node in resources['per_node'].items():
            if n == self._node_uuid('node3'):
                continue
            self.assertFalse(per_node['cpu_reservation_clamped'])
            self.assertFalse(per_node['memory_reservation_clamped'])

    def test_summarize_resources_publishes_ram_measured(self):
        # The measured half of the memory decision, the analogue of
        # cpu_measured: memory_total_instance_actual passed through
        # untouched, so that it can be compared with what the hypervisor
        # is actually running (cluster CI does exactly that). A node
        # whose metrics lack it publishes zero rather than omitting the
        # field, as the other measured figures do.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.update_node_metrics('node3', {
            'memory_total_instance_actual': 3072})

        resources = scheduler.Scheduler().summarize_resources()

        node3 = resources['per_node'][self._node_uuid('node3')]
        self.assertEqual(3072, node3['ram_measured'])
        # Published beside, and independent of, the ledger figure for the
        # same dimension: a reader comparing the two is the point.
        self.assertEqual(0, node3['ram_committed'])
        for n, per_node in resources['per_node'].items():
            if n == self._node_uuid('node3'):
                continue
            self.assertEqual(0, per_node['ram_measured'])

    def test_summarize_resources_publishes_domains_enumerated_at(self):
        # The node's own timestamp for the enumeration behind cpu_measured
        # (issue 4214) is passed through untouched, and a node whose metrics
        # predate the field reports None rather than a fabricated time.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.update_node_metrics('node3', {
            'domains_enumerated_at': 1790581560.25})

        resources = scheduler.Scheduler().summarize_resources()

        self.assertEqual(
            1790581560.25,
            resources['per_node'][self._node_uuid('node3')][
                'domains_enumerated_at'])
        for n, per_node in resources['per_node'].items():
            if n == self._node_uuid('node3'):
                continue
            self.assertIsNone(per_node['domains_enumerated_at'])


class SummaryExclusionsTestCase(SchedulerTestCase):
    """Why an active node is missing from the resources summary's per_node.

    A node can vanish from per_node because its metrics row is stale,
    missing or unreadable, or because its queue is too long. The first
    two used to leave an empty metrics dict with no is_hypervisor, so a
    stale hypervisor was skipped exactly as a network node is and the
    response could not tell the two apart.
    """

    def setUp(self):
        super().setUp()
        self.mock_mariadb.set_node_metrics_same()

    def _make_stale(self, fqdn):
        stale_at = time.time() - 400
        self.mock_mariadb.node_metrics_store[self._node_uuid(fqdn)][
            'timestamp'] = stale_at
        return stale_at

    def _summarize_with_unreadable(self, fqdn):
        """Summarize with one node's metrics read raising ReadException."""
        unreadable = self._node_uuid(fqdn)
        real_get = self.mock_mariadb._mariadb_get_node_metrics

        def get_node_metrics(node_uuid):
            if str(node_uuid) == unreadable:
                raise exceptions.ReadException('injected')
            return real_get(node_uuid)

        with mock.patch('shakenfist.mariadb.get_node_metrics',
                        side_effect=get_node_metrics):
            s = scheduler.Scheduler()
            return s, s.summarize_resources()

    def test_stale_metrics_are_excluded_with_their_timestamp(self):
        node2 = self._node_uuid('node2')
        stale_at = self._make_stale('node2')

        resources = scheduler.Scheduler().summarize_resources()

        self.assertNotIn(node2, resources['per_node'])
        # The row's own timestamp, not an age, so the figure stays true
        # however long the scheduler's metrics cache holds it.
        self.assertEqual(
            {'reason': 'stale metrics', 'metrics_timestamp': stale_at},
            resources['excluded'][node2])

    def test_every_reason_is_in_the_published_set(self):
        # Four hypervisor-shaped nodes are needed for four reasons, and
        # the metrics reasons apply to the network node too.
        self._make_stale('node1_net')
        self.mock_mariadb.update_node_metrics(
            'node2', {'node_queue_waiting': scheduler.UNREASONABLE_QUEUE_LENGTH + 1})
        del self.mock_mariadb.node_metrics_store[self._node_uuid('node3')]

        _, resources = self._summarize_with_unreadable('node4')

        reasons = {r['reason'] for r in resources['excluded'].values()}
        # All four are emitted here, and none falls outside the set.
        self.assertEqual(scheduler.EXCLUSION_REASONS, reasons)
        self.assertEqual(
            frozenset(('queue too long', 'stale metrics', 'no metrics',
                       'metrics unreadable')),
            scheduler.EXCLUSION_REASONS)

    def test_missing_metrics_are_excluded(self):
        node3 = self._node_uuid('node3')
        del self.mock_mariadb.node_metrics_store[node3]

        resources = scheduler.Scheduler().summarize_resources()

        self.assertNotIn(node3, resources['per_node'])
        self.assertEqual({'reason': 'no metrics'}, resources['excluded'][node3])

    def test_unreadable_metrics_are_excluded(self):
        node4 = self._node_uuid('node4')

        s, resources = self._summarize_with_unreadable('node4')

        self.assertNotIn(node4, resources['per_node'])
        self.assertEqual(
            {'reason': 'metrics unreadable'}, resources['excluded'][node4])
        # Placement's view is what it always was: the node is absent.
        self.assertNotIn(node4, s.metrics)

    def test_long_queue_is_excluded_with_the_filters_reason(self):
        node2 = self._node_uuid('node2')
        node3 = self._node_uuid('node3')
        self.mock_mariadb.update_node_metrics(
            'node2', {'node_queue_waiting': scheduler.UNREASONABLE_QUEUE_LENGTH + 1})
        # At the threshold a node is still a candidate.
        self.mock_mariadb.update_node_metrics(
            'node3', {'node_queue_waiting': scheduler.UNREASONABLE_QUEUE_LENGTH})

        s = scheduler.Scheduler()
        resources = s.summarize_resources()

        self.assertNotIn(node2, resources['per_node'])
        self.assertEqual(
            {
                'reason': 'queue too long',
                'node_queue_waiting': scheduler.UNREASONABLE_QUEUE_LENGTH + 1,
                'unreasonable_threshold': scheduler.UNREASONABLE_QUEUE_LENGTH,
            },
            resources['excluded'][node2])
        self.assertIn(node3, resources['per_node'])
        self.assertNotIn(node3, resources['excluded'])

        # The candidate filter reports the same reason for the same node.
        ok, reason = s._has_reasonable_queue_state(
            s.log, node2, self._snapshot(s))
        self.assertFalse(ok)
        self.assertEqual(reason, resources['excluded'][node2])

    def test_fresh_non_hypervisor_is_in_neither(self):
        net = self._node_uuid('node1_net')

        resources = scheduler.Scheduler().summarize_resources()

        self.assertNotIn(net, resources['per_node'])
        self.assertNotIn(net, resources['excluded'])
        self.assertEqual({}, resources['excluded'])

    def test_stale_non_hypervisor_is_excluded(self):
        # Without metrics the server cannot know a node's role, so the
        # metrics reasons are reported for every active node and the
        # reader filters on is_hypervisor from the node list.
        net = self._node_uuid('node1_net')
        self._make_stale('node1_net')

        resources = scheduler.Scheduler().summarize_resources()

        self.assertEqual(
            'stale metrics', resources['excluded'][net]['reason'])

    def test_every_hypervisor_is_in_exactly_one(self):
        self._make_stale('node2')
        self.mock_mariadb.update_node_metrics(
            'node3', {'node_queue_waiting': 100})

        _, resources = self._summarize_with_unreadable('node4')

        per_node = set(resources['per_node'])
        excluded = set(resources['excluded'])
        self.assertEqual(set(), per_node & excluded)
        self.assertEqual(self._all_hypervisor_uuids(), per_node | excluded)
        self.assertEqual(
            self._node_uuids_set('node2', 'node3', 'node4'), excluded)

    def test_recording_reasons_does_not_change_the_metrics(self):
        # find_candidates() reads this mapping, so recording why a node
        # is unusable must not change what it contains.
        self._make_stale('node2')
        del self.mock_mariadb.node_metrics_store[self._node_uuid('node3')]

        unavailable = {}
        recorded = scheduler.get_active_node_metrics(unavailable=unavailable)
        plain = scheduler.get_active_node_metrics()

        self.assertEqual(plain, recorded)
        self.assertEqual({}, recorded[self._node_uuid('node2')])
        self.assertEqual({}, recorded[self._node_uuid('node3')])
        self.assertEqual(
            self._node_uuids_set('node2', 'node3'), set(unavailable))

    def test_refresh_replaces_the_reasons(self):
        node2 = self._node_uuid('node2')
        self._make_stale('node2')
        s = scheduler.Scheduler()
        self.assertIn(node2, s.metrics_unavailable)

        self.mock_mariadb.node_metrics_store[node2]['timestamp'] = time.time()
        s.refresh_metrics()

        self.assertEqual({}, s.metrics_unavailable)
        self.assertNotIn(node2, s.summarize_resources()['excluded'])


class ClusterCapacityFiguresTestCase(base.ShakenFistTestCase):
    """scheduler.CLUSTER_CAPACITY_FIGURES is a published contract.

    It is the key set of the cluster_capacity ledger in
    GET /admin/resources, and it is derived rather than written out, so
    adding a counter to mariadb.CLUSTER_CAPACITY_COUNTERS widens the
    published payload without anybody editing the API. Two readers have
    to follow it when it moves and neither can import it: the cluster CI
    suite, which runs from an installed package against a remote
    cluster, and the OpenAPI example in external_api/admin.py, which
    test_admin.py pins against the live endpoint.
    """

    def test_the_published_figures_are_the_pinned_list(self):
        # Order included: the docstring on the constant promises the
        # order the summary publishes in.
        self.assertEqual(PUBLISHED_CLUSTER_CAPACITY_FIGURES,
                         scheduler.CLUSTER_CAPACITY_FIGURES)

    def test_every_counter_is_published(self):
        # The derivation, asserted from the other end: a counter the
        # ledger stores and the summary does not publish is a figure an
        # operator cannot see.
        for counter in mariadb.CLUSTER_CAPACITY_COUNTERS:
            self.assertIn(counter, scheduler.CLUSTER_CAPACITY_FIGURES)

    def test_the_cluster_ci_suites_copy_of_the_counters_agrees(self):
        # cluster_ci_tests/test_nodes.py asserts every counter is present
        # in the response, against a list it cannot import. A unit run
        # never reaches that suite, so without this the two lists agree
        # only by hand.
        constants = _module_constants(
            CLUSTER_CI_NODES_PATH, ['CLUSTER_CAPACITY_COUNTERS'])
        self.assertEqual(
            list(mariadb.CLUSTER_CAPACITY_COUNTERS),
            constants['CLUSTER_CAPACITY_COUNTERS'])


class SummaryClusterCapacityTestCase(SchedulerTestCase):
    """The cluster_capacity singleton, as the resources summary publishes it."""

    # The published contract, which is what the summary has to emit.
    FIGURES = PUBLISHED_CLUSTER_CAPACITY_FIGURES

    def setUp(self):
        super().setUp()
        self.mock_mariadb.set_node_metrics_same()

    def _row(self, **overrides):
        row = {
            'total_cpus': 64, 'total_memory_mb': 131072, 'total_disk_gb': 2000,
            'claimed_cpus': 16, 'claimed_memory_mb': 32768,
            'claimed_disk_gb': 500,
            'unclaimed_used_cpus': 8, 'unclaimed_used_memory_mb': 16384,
            'unclaimed_used_disk_gb': 100,
            'updated_at': 1790581560.5,
            'unallocated_cpus': 40, 'unallocated_memory_mb': 81920,
            'unallocated_disk_gb': 1400,
        }
        row.update(overrides)
        return row

    def _set_read(self, row, degraded):
        self.mock_mariadb.cluster_capacity_read = \
            scheduler.mariadb.ClusterCapacityRead(row=row, degraded=degraded)

    def _published(self):
        return scheduler.Scheduler().summarize_resources()['cluster_capacity']

    def test_present_row_is_published(self):
        row = self._row()
        self._set_read(row, False)

        published = self._published()

        self.assertEqual(
            {'row_present', 'degraded'} | set(self.FIGURES), set(published))
        self.assertTrue(published['row_present'])
        self.assertFalse(published['degraded'])
        for key in self.FIGURES:
            self.assertEqual(row[key], published[key], key)

    def test_unallocated_is_passed_through(self):
        # Deliberately inconsistent with the counters: the summary copies
        # the read's derived headroom rather than computing its own.
        self._set_read(self._row(
            unallocated_cpus=-3, unallocated_memory_mb=7,
            unallocated_disk_gb=11), False)

        published = self._published()

        self.assertEqual(-3, published['unallocated_cpus'])
        self.assertEqual(7, published['unallocated_memory_mb'])
        self.assertEqual(11, published['unallocated_disk_gb'])

    def test_absent_row_publishes_none_not_zero(self):
        # The mock's default read is an absent, readable singleton.
        published = self._published()

        self.assertEqual(
            {'row_present', 'degraded'} | set(self.FIGURES), set(published))
        self.assertFalse(published['row_present'])
        self.assertFalse(published['degraded'])
        for key in self.FIGURES:
            self.assertIsNone(published[key], key)

    def test_degraded_read_publishes_none(self):
        self._set_read(None, True)

        published = self._published()

        self.assertFalse(published['row_present'])
        self.assertTrue(published['degraded'])
        for key in self.FIGURES:
            self.assertIsNone(published[key], key)

    def test_degraded_read_with_a_row_still_publishes_none(self):
        # Not a combination the accessor returns, but a degraded read is
        # not a ledger to report, whatever came back with it.
        self._set_read(self._row(), True)

        published = self._published()

        self.assertFalse(published['row_present'])
        self.assertTrue(published['degraded'])
        for key in self.FIGURES:
            self.assertIsNone(published[key], key)

    def test_read_once_per_summary_and_never_by_placement(self):
        with mock.patch(
                'shakenfist.mariadb.get_cluster_capacity',
                wraps=self.mock_mariadb._mariadb_get_cluster_capacity) as reads:
            s = scheduler.Scheduler()
            s.find_candidates(self.mock_mariadb.create_instance('fake-inst'))
            self.assertEqual(0, reads.call_count)

            s.summarize_resources()
            self.assertEqual(1, reads.call_count)


class CapacityCounterTestCase(SchedulerTestCase):
    """The pre-filter reads the counters the guard will draw down.

    Admission is the guarded UPDATE against ``scheduler_node_capacity``
    which ``place_instance()`` makes. ``find_candidates()`` is a cheap
    pre-filter standing in front of it, and it charges a node
    ``max(measured, committed)`` -- the issue-3498 arithmetic, but read
    from the counters in one query rather than rebuilt in Python from
    every candidate's placement rows. Reading only the measurement is
    what let a node whose ledger was full stay in the list until the
    guard refused it.
    """

    def _baseline(self, **overrides):
        # cpu_schedulable=1 and the fake config's ratio of 16 cap each
        # node at 16 vCPUs, and the measurement claims none are in use.
        metrics = {
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'cpu_schedulable': 1,
            'memory_available': 22000,
            'memory_max': 24000,
            'disk_free_instances': 2000*GiB,
            'cpu_total_instance_vcpus': 0,
            'cpu_available': 12,
        }
        metrics.update(overrides)
        return metrics

    def test_prefilter_drops_a_node_whose_ledger_is_full(self):
        # node2 has been placed with 16 vCPUs which have not booted yet,
        # so its measurement still reads zero -- the whole time an
        # instance spends fetching its image it is invisible to
        # cpu_total_instance_vcpus. The placement did draw those vCPUs
        # down from node2's counters, and the pre-filter reads those, so
        # node2 leaves the candidate list here rather than surviving to
        # be refused by the guard.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=100000,
            used_cpus=16)

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node3', 'node4'), set(nodes))

    def test_prefilter_keeps_a_node_with_no_capacity_row(self):
        # A node the reconciler has not sized is guarded by
        # nothing: admission will let it through unguarded, so the
        # pre-filter must not refuse it on a ledger which does not
        # exist. Only the measurement applies there.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.create_instance(
            'placed-1', cpus=16, place_on_node='node2')

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node3', 'node4'), set(nodes))

    def test_prefilter_does_not_charge_an_instance_for_itself(self):
        # A reschedule (the start redirect, or preflight) runs against
        # an instance which is already placed, and its vCPUs are already
        # in that node's used_cpus. Charging them a second time would
        # drop the node the instance is on from its own candidate list.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        fake_inst = self.mock_mariadb.create_instance(
            'fake-inst', cpus=4, place_on_node='node2')
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=100000,
            used_cpus=16)

        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertIn(self._node_uuid('node2'), nodes)

    def test_prefilter_reads_the_counters_once(self):
        # One query for the whole decision, not one per candidate: the
        # per-placed-instance reads the issue-3498 stopgap made are the
        # cost the counters exist to remove.
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        with mock.patch(
                'shakenfist.mariadb.get_scheduler_node_capacity',
                side_effect=(
                    self.mock_mariadb._mariadb_get_scheduler_node_capacity
                )) as gsnc:
            nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertEqual(1, gsnc.call_count)
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node3', 'node4'), set(nodes))

    def test_prefilter_reads_the_placement_attribute_once(self):
        # The self-charge check calls placement_filter(), which reads
        # inst.placement -- an instance_attributes fetch. The shape is
        # built once, at the top of the decision, and carries the
        # placement with it, so the read happens once however many
        # candidates there are, and the bound also covers a cluster
        # whose ledgers are all zero.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        for node in ('node2', 'node3', 'node4'):
            self.mock_mariadb.set_node_capacity(
                self._node_uuid(node), limit_cpus=16,
                limit_memory_mb=100000, used_cpus=1)

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        with mock.patch(
                'shakenfist.mariadb.get_instance_attributes',
                side_effect=(
                    self.mock_mariadb._mariadb_get_instance_attributes
                )) as gia:
            nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertLessEqual(gia.call_count, 1)
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node3', 'node4'), set(nodes))

    def test_measurement_still_excludes_a_busy_node(self):
        # What the pre-filter does see it still acts on: a node whose
        # running domains already fill its hard maximum is dropped
        # before the guard is ever asked.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.update_node_metrics(
            'node2', {'cpu_total_instance_vcpus': 16})

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node3', 'node4'), set(nodes))

    def test_summarize_resources_publishes_the_counters(self):
        # The admin resources API must not advertise headroom that
        # admission will refuse to use, and admission is the counters.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=100000,
            used_cpus=5)

        resources = scheduler.Scheduler().summarize_resources()
        node2 = resources['per_node'][self._node_uuid('node2')]
        self.assertEqual(5, node2['cpu_committed'])
        self.assertTrue(node2['cpu_committed_row_present'])
        self.assertEqual(0, node2['cpu_measured'])
        self.assertEqual(16, node2['cpu_limit'])
        self.assertEqual(16.0 - 5, node2['cpu_available'])

    def test_summarize_resources_publishes_the_memory_limit(self):
        # Memory was the one dimension publishing its ledger counters
        # without the ceiling they are charged against (issue 5473), so
        # ledger headroom -- limit less committed less held, which is what
        # the guard refuses on -- could not be computed from the response
        # at all. It is the capacity row's own limit_memory_mb, which is
        # deliberately not ram_max: ram_max is the KSM ceiling and carries
        # no reservation term, so the two differ by the node's
        # reservation.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=30000,
            used_memory_mb=10000, held_memory_mb=4000)

        resources = scheduler.Scheduler().summarize_resources()
        node2 = resources['per_node'][self._node_uuid('node2')]
        self.assertEqual(30000, node2['ram_limit_mb'])
        self.assertEqual(
            30000 - 10000 - 4000,
            node2['ram_limit_mb'] - node2['ram_committed']
            - node2['ram_held_mb'])
        # It is the row's figure and never the live ceiling beside it,
        # because a reader seeing the two disagree is the point.
        self.assertNotEqual(node2['ram_max'], node2['ram_limit_mb'])

    def test_summarize_resources_reports_no_memory_limit_without_a_row(self):
        # The same no-fallback convention cpu_limit and disk_limit_gb
        # follow: None is what distinguishes "this node admits memory
        # unguarded" from a ledger of zero.
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        resources = scheduler.Scheduler().summarize_resources()
        node3 = resources['per_node'][self._node_uuid('node3')]
        self.assertFalse(node3['cpu_committed_row_present'])
        self.assertIsNone(node3['ram_limit_mb'])
        self.assertEqual(0, node3['ram_committed'])

    def test_summarize_resources_publishes_the_disk_counters(self):
        # Disk used to publish only disk_available, which is headroom:
        # it moves whenever a sibling creates or deletes an instance.
        # The ledger's ceiling is the stable figure a reader can size a
        # provably impossible request against (issue 4208), so the
        # capacity row's disk counters are published beside the
        # headroom, exactly as cpu_limit and cpu_committed are.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=100000,
            limit_disk_gb=500, used_disk_gb=12)

        resources = scheduler.Scheduler().summarize_resources()
        node2 = resources['per_node'][self._node_uuid('node2')]
        self.assertEqual(500, node2['disk_limit_gb'])
        self.assertEqual(12, node2['disk_committed_gb'])
        # Publishing the ledger must not move the headroom figure: the
        # disk pre-filter reads live metrics rather than the row, so
        # disk_available stays measurement-derived (2000 GiB free less
        # the 20 GB config default reservation).
        self.assertEqual(2000 - 20, node2['disk_available'])

    def test_summarize_resources_publishes_the_held_figures(self):
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=30000,
            limit_disk_gb=500, used_cpus=5, used_memory_mb=10000,
            used_disk_gb=12, held_cpus=3, held_memory_mb=4000,
            held_disk_gb=40)

        resources = scheduler.Scheduler().summarize_resources()
        node2 = resources['per_node'][self._node_uuid('node2')]
        self.assertEqual(3, node2['cpu_held'])
        self.assertEqual(4000, node2['ram_held_mb'])
        self.assertEqual(40, node2['disk_held_gb'])
        # Committed figures are unchanged by the holds beside them.
        self.assertEqual(5, node2['cpu_committed'])
        self.assertEqual(10000, node2['ram_committed'])
        self.assertEqual(12, node2['disk_committed_gb'])

    def test_summarize_resources_nets_held_out_of_cpu_and_ram(self):
        # Admission refuses against used + held, so headroom must fall
        # by the held amount: 16 - (5 + 3) cpus and 30000 - (10000 +
        # 4000) MB, the ledger term being the binding one for RAM.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=30000,
            used_cpus=5, used_memory_mb=10000, held_cpus=3,
            held_memory_mb=4000)

        resources = scheduler.Scheduler().summarize_resources()
        node2 = resources['per_node'][self._node_uuid('node2')]
        self.assertEqual(16.0 - 5 - 3, node2['cpu_available'])
        self.assertEqual(30000 - 10000 - 4000, node2['ram_available'])

    def test_summarize_resources_does_not_net_held_out_of_disk(self):
        # disk_available is a filesystem measurement with no ledger
        # term. The node books held disk (40 GB) so that netting it
        # out would move the figure: with held disk of zero this
        # assertion would pass whether or not the netting existed.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=100000,
            limit_disk_gb=500, used_disk_gb=12, held_disk_gb=40)

        resources = scheduler.Scheduler().summarize_resources()
        node2 = resources['per_node'][self._node_uuid('node2')]
        self.assertEqual(40, node2['disk_held_gb'])
        self.assertEqual(2000 - 20, node2['disk_available'])

    def _displace(self, node, cpus=4, memory_mb=4096, disk_gb=40):
        """Book a shape and then take its node away, as a pass would.

        A displacement is the reconcile pass clearing a booking's node
        when the node it was on lost its capacity row and no surviving
        node had room. Reached here by booking and then clearing the
        column, because the summary's job is to publish the state the
        rows are left in, whatever produced it.
        """
        self.mock_mariadb.set_namespace_claim(
            'banana', limit_cpus=64, limit_memory_mb=65536,
            limit_disk_gb=2000)
        claim = self.mock_mariadb._claim_for_namespace('banana')
        result = mariadb.book_claim_holds(
            claim['uuid'],
            [{'node_uuid': str(node), 'cpus': cpus, 'memory_mb': memory_mb,
              'disk_gb': disk_gb}])
        self.assertTrue(result['booked'], result)
        hold_uuid = result['holds'][0]['uuid']
        row = self.mock_mariadb.namespace_claim_holds[hold_uuid]
        row['displaced_from'] = row['node_uuid']
        row['node_uuid'] = ''
        return claim['uuid'], hold_uuid

    def test_summarize_resources_publishes_an_empty_displaced_list(self):
        # The field is always there, so a reader does not have to tell
        # "nothing is displaced" from "this cluster does not report it".
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=100000)

        resources = scheduler.Scheduler().summarize_resources()
        self.assertEqual({'count': 0, 'holds': [], 'degraded': False},
                         resources['displaced_holds'])

    def test_summarize_resources_publishes_a_displaced_hold(self):
        # Cluster level and not under a node: a displaced booking is on
        # no node, so there is no node to report it under. The entry is
        # the shape the reconcile pass reports a displacement in, with
        # node empty because the booking is on none and left_node
        # naming the node whose departure cost the holder its slot.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        node2 = self._node_uuid('node2')
        self.mock_mariadb.set_node_capacity(
            node2, limit_cpus=16, limit_memory_mb=100000, limit_disk_gb=500)
        claim_uuid, hold_uuid = self._displace(node2)

        resources = scheduler.Scheduler().summarize_resources()
        self.assertEqual(1, resources['displaced_holds']['count'])
        self.assertEqual([{
            'hold': hold_uuid, 'claim': claim_uuid, 'namespace': 'banana',
            'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
            'left_node': node2, 'node': '',
        }], resources['displaced_holds']['holds'])
        # Nothing names it per node, including the node it was booked
        # on before it was displaced.
        self.assertNotIn(
            'displaced_holds', resources['per_node'][node2])

    def test_summarize_resources_reports_a_failed_displaced_read(self):
        # A summary that 500s tells an operator less than one which
        # says which of its parts it could not fetch -- and without the
        # flag a count of zero would mean either "nothing is displaced"
        # or "nobody knows".
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        with mock.patch('shakenfist.mariadb.get_displaced_claim_holds',
                        side_effect=exceptions.DatabaseUnavailable('nope')):
            resources = scheduler.Scheduler().summarize_resources()

        self.assertEqual({'count': 0, 'holds': [], 'degraded': True},
                         resources['displaced_holds'])

    def test_summarize_resources_names_an_overbooked_node(self):
        # used + held above a limit, which a ground-truth write can do
        # because it is admitted without the guards. Recorded here and
        # nowhere corrected.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=30000,
            limit_disk_gb=500, used_cpus=10, used_memory_mb=20000,
            used_disk_gb=100, held_cpus=12)

        resources = scheduler.Scheduler().summarize_resources()
        self.assertEqual(
            [{'node_uuid': self._node_uuid('node2'), 'dimensions': ['cpus']}],
            resources['overbooked_nodes'])

    def test_summarize_resources_names_every_overbooked_dimension(self):
        # One entry per node however many dimensions are over, which is
        # also how the reconcile pass events it.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=30000,
            limit_disk_gb=500, used_cpus=10, used_memory_mb=20000,
            used_disk_gb=100, held_cpus=12, held_memory_mb=20000,
            held_disk_gb=500)

        resources = scheduler.Scheduler().summarize_resources()
        self.assertEqual(
            [{'node_uuid': self._node_uuid('node2'),
              'dimensions': ['cpus', 'memory_mb', 'disk_gb']}],
            resources['overbooked_nodes'])

    def test_summarize_resources_does_not_call_a_node_at_its_limit_overbooked(self):
        # The boundary. The guard admits used + held + request <=
        # limit, so a node with nothing free refuses the next create
        # without anything having been committed twice: 10 + 6 is
        # exactly 16, and 20000 + 10000 exactly 30000.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=30000,
            limit_disk_gb=500, used_cpus=10, used_memory_mb=20000,
            used_disk_gb=100, held_cpus=6, held_memory_mb=10000,
            held_disk_gb=400)

        resources = scheduler.Scheduler().summarize_resources()
        self.assertEqual([], resources['overbooked_nodes'])

    def test_summarize_resources_totals_do_not_go_negative(self):
        # An overbooked node's own headroom is honest about being
        # negative, but it must not eat into the room other nodes
        # provide, so the cluster totals stay at or above zero.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=30000,
            used_cpus=10, used_memory_mb=20000, held_cpus=12,
            held_memory_mb=20000)
        for node in ('node3', 'node4'):
            self.mock_mariadb.set_node_capacity(
                self._node_uuid(node), limit_cpus=1, limit_memory_mb=1,
                used_cpus=2, used_memory_mb=2)

        resources = scheduler.Scheduler().summarize_resources()
        self.assertEqual(3, len(resources['overbooked_nodes']))
        self.assertLessEqual(0, resources['total']['cpu_available'])
        self.assertLessEqual(0, resources['total']['ram_available'])

    def test_summarize_resources_cluster_totals_floor_held_overshoot(self):
        # A node whose holds exceed its headroom reports negative
        # per-node figures, which must not eat into the totals other
        # nodes provide. Nodes 3 and 4 have no row, so the expected
        # totals are exactly their (unheld) headroom.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=30000,
            used_cpus=10, used_memory_mb=20000, held_cpus=12,
            held_memory_mb=20000)

        resources = scheduler.Scheduler().summarize_resources()
        node2 = resources['per_node'][self._node_uuid('node2')]
        self.assertLess(node2['cpu_available'], 0)
        self.assertLess(node2['ram_available'], 0)
        others = [resources['per_node'][self._node_uuid(n)]
                  for n in ('node3', 'node4')]
        self.assertEqual(sum(o['cpu_available'] for o in others),
                         resources['total']['cpu_available'])
        self.assertEqual(sum(o['ram_available'] for o in others),
                         resources['total']['ram_available'])

    def test_summarize_resources_publishes_capacity_degraded_on_a_failed_read(self):
        # A failed read (D19) is not acted on here -- there is no
        # instance to event against -- but the CI headroom probe (and
        # any other repeat sampler of this endpoint) has exactly the
        # pre-filter's problem: an empty ``capacity`` mapping is
        # indistinguishable from a genuinely unpopulated table unless
        # something in the response says which. This pins that the
        # flag reaches the response body rather than being discarded
        # the way the pre-filter's own read is.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.node_capacity_read_degraded = True

        resources = scheduler.Scheduler().summarize_resources()
        self.assertTrue(resources['total']['capacity_degraded'])

    def test_summarize_resources_reports_capacity_degraded_false_when_readable(self):
        # The counterpart to the case above: a readable table -- whether
        # populated or empty -- publishes the flag as False, so a
        # reader can trust a False here to mean the read genuinely
        # succeeded rather than the field simply being absent.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=100000,
            used_cpus=5)

        resources = scheduler.Scheduler().summarize_resources()
        self.assertFalse(resources['total']['capacity_degraded'])

    def test_summarize_resources_reports_a_node_with_no_row(self):
        # A node the reconciler has not sized yet is guarded by
        # nothing, so it is charged nothing -- but the response says
        # which kind of zero that is.
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        resources = scheduler.Scheduler().summarize_resources()
        node3 = resources['per_node'][self._node_uuid('node3')]
        self.assertEqual(0, node3['cpu_committed'])
        self.assertFalse(node3['cpu_committed_row_present'])
        self.assertIsNone(node3['cpu_limit'])
        self.assertEqual(16.0, node3['cpu_available'])
        # The disk counters come from the same absent row, and follow
        # the same convention: no fallback for the limit, so None is
        # the signal that this node admits disk unguarded.
        self.assertIsNone(node3['disk_limit_gb'])
        self.assertEqual(0, node3['disk_committed_gb'])
        self.assertEqual(0, node3['cpu_held'])
        self.assertEqual(0, node3['ram_held_mb'])
        self.assertEqual(0, node3['disk_held_gb'])

    def test_summarize_resources_takes_the_larger_of_the_two(self):
        # The counters are an allocation ledger and the measurement
        # counts running domains, so either can be the larger. Published
        # headroom is bounded by whichever binds.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.update_node_metrics(
            'node2', {'cpu_total_instance_vcpus': 9})
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=100000,
            used_cpus=3)
        self.mock_mariadb.update_node_metrics(
            'node3', {'cpu_total_instance_vcpus': 2})
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node3'), limit_cpus=16, limit_memory_mb=100000,
            used_cpus=7)

        resources = scheduler.Scheduler().summarize_resources()
        node2 = resources['per_node'][self._node_uuid('node2')]
        node3 = resources['per_node'][self._node_uuid('node3')]
        self.assertEqual(16.0 - 9, node2['cpu_available'])
        self.assertEqual(16.0 - 7, node3['cpu_available'])


class DegradedCapacityReadTestCase(SchedulerTestCase):
    """A read which failed is published; an empty table is not (G5).

    ``mariadb.get_scheduler_node_capacity()`` swallows a database
    outage and returns no rows, deliberately: the read is on the
    instance create hot path and on the queues daemon's preflight
    redirect, so restoring the default retry budget would reopen the
    watchdog window issue 3586 closed. That swallow stays. What it
    cannot be allowed to stay is invisible -- a cluster whose counters
    nobody could read pre-filters on measurement alone, and nothing in
    the instance's event trail said so.

    The other half matters just as much. A cluster the reconciler has
    not reached yet has an empty table, which is an ordinary state -- a
    node with no row admits unguarded rather than refusing every create
    mid-upgrade -- so an implementation which evented on
    emptiness would fire on every single create there.
    """

    EVENT = 'schedule could not read the capacity counters'

    def _capacity_events(self, aem):
        return [c for c in aem.call_args_list if c[0][2] == self.EVENT]

    def _baseline(self):
        # As CapacityCounterTestCase: cpu_schedulable=1 and the fake
        # config's ratio of 16 cap each node at 16 vCPUs, with the
        # measurement claiming none are in use.
        return {
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'cpu_schedulable': 1,
            'memory_available': 22000,
            'memory_max': 24000,
            'disk_free_instances': 2000*GiB,
            'cpu_total_instance_vcpus': 0,
            'cpu_available': 12,
        }

    def test_a_failed_read_publishes_exactly_one_event(self):
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.node_capacity_read_degraded = True

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates

        published = self._capacity_events(aem)
        self.assertEqual(1, len(published), aem.call_args_list)
        extra = published[0][1]['extra']
        self.assertEqual(['sufficient_idle_cpu', 'sufficient_idle_memory'],
                         extra['degraded_stages'])
        self.assertIn('admission is unchanged', extra['effect'])
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node3', 'node4'),
            set(extra['candidates']))

        # Observability only: the same nodes come out as would have with
        # a readable but unpopulated table. Nothing here filters.
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node3', 'node4'), set(nodes))

    def test_an_empty_but_readable_table_publishes_nothing(self):
        # The cluster mid-upgrade, or any cluster before its first
        # reconcile: no rows, no failure, and so no event -- otherwise
        # every create on it would carry a false alarm.
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates

        self.assertEqual([], self._capacity_events(aem), aem.call_args_list)
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node3', 'node4'), set(nodes))

    def test_a_populated_table_publishes_nothing(self):
        # The event is keyed on the read, not on what the counters then
        # do: a row which actually prunes a candidate is a working read.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=16, limit_memory_mb=100000,
            used_cpus=16)

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates

        self.assertEqual([], self._capacity_events(aem), aem.call_args_list)
        self.assertSetEqual(
            self._node_uuids_set('node3', 'node4'), set(nodes))


class RamCapacityCounterTestCase(SchedulerTestCase):
    """The RAM pre-filter reads the counters the guard will draw down.

    Both RAM measurements (memory_available and
    memory_total_instance_actual) lag placement: an instance which has
    not yet booted and faulted its allocation in reduces neither, so a
    burst of near-simultaneous creates passes them all against the same
    stale snapshot -- the issue 3636 OOM shape. The committed ledger
    moves at admission time, so the pre-filter charges it against the
    ledger's own limit, exactly as the guard will.
    """

    def _baseline(self, **overrides):
        metrics = {
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'cpu_schedulable': 2,
            'memory_available': 22000,
            'memory_max': 24000,
            'disk_free_instances': 2000*GiB,
            'cpu_total_instance_vcpus': 0,
            'cpu_available': 12,
        }
        metrics.update(overrides)
        return metrics

    def test_prefilter_drops_a_node_whose_ram_ledger_is_full(self):
        # node2 has been placed with instances filling its memory limit,
        # none of which have booted: both memory measurements still look
        # idle, but the ledger is full and the guard would refuse, so
        # the node leaves the candidate list here instead of attracting
        # the create.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=32, limit_memory_mb=8192,
            used_memory_mb=8192)

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node3', 'node4'), set(nodes))

    def test_prefilter_keeps_a_node_with_ram_ledger_headroom(self):
        # Exactly enough ledger headroom for the default 1024 MB
        # instance admits.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=32, limit_memory_mb=8192,
            used_memory_mb=8192-1024)

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertIn(self._node_uuid('node2'), nodes)

    def test_ram_prefilter_does_not_charge_an_instance_for_itself(self):
        # A reschedule runs against an instance which is already placed,
        # and its memory is already in that node's used_memory_mb.
        # Charging it a second time would drop the node the instance is
        # on from its own candidate list.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        fake_inst = self.mock_mariadb.create_instance(
            'fake-inst', place_on_node='node2')
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=32, limit_memory_mb=8192,
            used_memory_mb=8192)

        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertIn(self._node_uuid('node2'), nodes)

    def test_summarize_resources_bounds_ram_available_by_the_ledger(self):
        # node2's ledger says 25000 of its 30000 MB limit is committed,
        # even though nothing has booted: published headroom is the
        # ledger's 5000, not the measurement's 36000. node3 has no row
        # and keeps the measurement-based figure.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=66, limit_memory_mb=30000,
            used_memory_mb=25000)

        resources = scheduler.Scheduler().summarize_resources()
        node2 = resources['per_node'][self._node_uuid('node2')]
        node3 = resources['per_node'][self._node_uuid('node3')]
        self.assertEqual(25000, node2['ram_committed'])
        self.assertEqual(30000 - 25000, node2['ram_available'])
        self.assertEqual(0, node3['ram_committed'])
        self.assertEqual(24000 * 1.5, node3['ram_available'])


class RamAwareOrderingTestCase(SchedulerTestCase):
    """RAM commitment participates in ranking alongside CPU load.

    The issue 3636 funnel: a node whose instances are RAM-heavy but
    CPU-idle wins the load ranking precisely because of the workload
    that makes it dangerous, and attracts every large instance in a
    burst until the capacity guard finally refuses it -- observed as
    one 64 GB node carrying 96 GB of nominal guest RAM into OOM kills
    while its peers sat a third full. Committed RAM therefore bands
    and weights the ordering too, read from the counters admission
    draws down rather than the stale metrics.
    """

    def _seed_metrics(self):
        self.mock_mariadb.set_node_metrics_same()
        for n in ('node2', 'node3', 'node4'):
            self.mock_mariadb.update_node_metrics(n, {
                'cpu_max': 24, 'cpu_schedulable': 22})

    def test_ram_committed_node_is_ordered_last_not_dropped(self):
        # node2 is the funnel shape: CPU-idle (its RAM-heavy instances
        # contribute almost no load, normalised load 0.02 -> band 0)
        # but 87% RAM committed (band 3). Its peers carry moderate CPU
        # load (band 1) and little RAM. node2 must not win the ordering
        # -- but must stay in the list for the walk to fall through to.
        self._seed_metrics()
        self.mock_mariadb.update_node_metrics('node2', {'cpu_load_1': 0.5})
        for n in ('node3', 'node4'):
            self.mock_mariadb.update_node_metrics(n, {'cpu_load_1': 6.0})
        for n in ('node2', 'node3', 'node4'):
            self.mock_mariadb.set_node_capacity(
                self._node_uuid(n), limit_cpus=66, limit_memory_mb=64000,
                used_memory_mb=56000 if n == 'node2' else 8000)

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        for seed in range(20):
            random.seed(seed)
            nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
            self.assertSetEqual(
                self._node_uuids_set('node3', 'node4'), set(nodes[:2]))
            self.assertEqual(self._node_uuid('node2'), nodes[-1])

    def test_ram_commitment_weights_selection_within_a_band(self):
        # node2 and node3 share the winning band with equal CPU load
        # headroom; node2 is 90% RAM committed, node3 at 5%. node3 is
        # therefore weighted to draw a far larger share of first places.
        #
        # As with the load headroom case, the weights are read from the
        # final-candidates event and the ratio asserted exactly; the
        # draw's own statistics are WeightedShuffleTestCase's
        # (issue 4992).
        self._seed_metrics()
        for n in ('node2', 'node3'):
            self.mock_mariadb.update_node_metrics(n, {'cpu_load_1': 17.6})
        self.mock_mariadb.update_node_metrics('node4', {'cpu_load_1': 25.0})
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=66, limit_memory_mb=64000,
            used_memory_mb=57600)
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node3'), limit_cpus=66, limit_memory_mb=64000,
            used_memory_mb=3200)

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        random.seed(42)
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates

        self.assertSetEqual(
            self._node_uuids_set('node2', 'node3'), set(nodes[:2]))
        self.assertEqual(self._node_uuid('node4'), nodes[-1])

        # Both nodes are above the target load, so the load term floors
        # at 0.1 for each and the RAM headroom alone separates them:
        # 0.1 * 0.1 against 0.1 * 0.95.
        weights = self._final_weights(aem)
        self.assertAlmostEqual(0.01, weights[self._node_uuid('node2')])
        self.assertAlmostEqual(0.095, weights[self._node_uuid('node3')])
        self.assertAlmostEqual(
            9.5,
            weights[self._node_uuid('node3')] /
            weights[self._node_uuid('node2')])

    def test_measured_allocation_also_feeds_the_committed_fraction(self):
        # The ranking charges whichever ledger is larger, as the CPU
        # pre-filter does: a node whose counters have drifted low but
        # whose running domains measure large must still rank as
        # committed.
        self._seed_metrics()
        for n in ('node2', 'node3', 'node4'):
            self.mock_mariadb.update_node_metrics(
                n, {'cpu_load_1': 0.5, 'memory_max': 64000})
            self.mock_mariadb.set_node_capacity(
                self._node_uuid(n), limit_cpus=66, limit_memory_mb=64000,
                used_memory_mb=0)
        self.mock_mariadb.update_node_metrics(
            'node2', {'memory_total_instance_actual': 56000})

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        for seed in range(20):
            random.seed(seed)
            nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
            self.assertEqual(self._node_uuid('node2'), nodes[-1])

    def test_booked_room_bands_a_node_like_used_room(self):
        # The ranking charges what the node guard charges, and the
        # guard charges used memory plus the room a capacity claim has
        # booked and nothing has consumed (issue 5116). node2 is used
        # to an eighth of its limit and has three quarters of it booked,
        # so seven eighths is charged; node3 is used to seven eighths
        # and has booked nothing; node4 is nearly empty. The two
        # charged nodes band together behind node4, because
        # a booking is room the guard will refuse a create for just as
        # surely as a running instance is.
        self._seed_metrics()
        for n in ('node2', 'node3', 'node4'):
            # Generous measured memory, so that the live check -- which
            # treats an unconsumed booking as resident -- keeps every
            # node in the list and this test is about ranking alone.
            self.mock_mariadb.update_node_metrics(n, {
                'cpu_load_1': 0.5, 'memory_available': 120000,
                'memory_max': 80000})
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=66, limit_memory_mb=64000,
            used_memory_mb=8000, held_memory_mb=48000)
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node3'), limit_cpus=66, limit_memory_mb=64000,
            used_memory_mb=56000)
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node4'), limit_cpus=66, limit_memory_mb=64000,
            used_memory_mb=8000)

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates

        self.assertEqual(self._node_uuid('node4'), nodes[0])
        detail = self._figure_events(
            aem, 'schedule have lowest cpu load')[0].kwargs['extra']
        bands = {n: d['bucket'] for n, d in detail['load_detail'].items()}
        self.assertEqual(
            bands[self._node_uuid('node3')], bands[self._node_uuid('node2')])
        self.assertLess(
            bands[self._node_uuid('node4')], bands[self._node_uuid('node2')])
        self.assertEqual(
            48000,
            detail['load_detail'][self._node_uuid('node2')]['ram_held_mb'])

    def test_booked_room_weights_selection_within_a_band(self):
        # And it costs weight as well as band, which is the half of the
        # funnel that concentrates a burst: a node whose limit is mostly
        # booked drew the largest share of a burst and then narrowly
        # passed the guard, one create at a time. node2 is 90% booked
        # and node3 5% used, both with the same load headroom.
        self._seed_metrics()
        for n in ('node2', 'node3', 'node4'):
            self.mock_mariadb.update_node_metrics(n, {
                'memory_available': 120000, 'memory_max': 80000})
        for n in ('node2', 'node3'):
            self.mock_mariadb.update_node_metrics(n, {'cpu_load_1': 17.6})
        self.mock_mariadb.update_node_metrics('node4', {'cpu_load_1': 25.0})
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node2'), limit_cpus=66, limit_memory_mb=64000,
            held_memory_mb=57600)
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node3'), limit_cpus=66, limit_memory_mb=64000,
            used_memory_mb=3200)

        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        random.seed(42)
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            scheduler.Scheduler().find_candidates(fake_inst)

        # Both nodes are above the target load, so the load term floors
        # at 0.1 for each and the RAM headroom alone separates them:
        # 0.1 * 0.1 against 0.1 * 0.95, exactly as it does when the same
        # room is used rather than booked.
        weights = self._final_weights(aem)
        self.assertAlmostEqual(0.01, weights[self._node_uuid('node2')])
        self.assertAlmostEqual(0.095, weights[self._node_uuid('node3')])


class PressureBandScaleTestCase(SchedulerTestCase):
    """Two pressures, one band scale, each full at its own point.

    CPU load per thread is full at SCHEDULER_TARGET_LOAD and charged
    memory is full at the node's memory limit, so neither can be banded
    as a raw figure: the two shared one 0.25-wide scale while
    disagreeing about where full was, which made retuning the target
    load reweight CPU pressure against memory pressure without saying
    so (issue 5116). Each pressure is now a fraction of its own full
    point before it is banded.
    """

    def _band_at_target(self, target_load):
        """The band each node lands in, with the target load retuned.

        node2 sits at three quarters of the target load and node3 at
        three quarters of its memory limit, so the two are under
        identical pressure by the only measure the ranking has.
        """
        self.mock_mariadb.set_node_metrics_same()
        for n in ('node2', 'node3', 'node4'):
            self.mock_mariadb.update_node_metrics(n, {
                'cpu_max': 24, 'cpu_schedulable': 22, 'cpu_load_1': 0.1})
            self.mock_mariadb.set_node_capacity(
                self._node_uuid(n), limit_cpus=66, limit_memory_mb=64000,
                used_memory_mb=0)
        self.mock_mariadb.update_node_metrics('node2', {
            'cpu_load_1': 0.75 * target_load * 22})
        self.mock_mariadb.set_node_capacity(
            self._node_uuid('node3'), limit_cpus=66, limit_memory_mb=64000,
            used_memory_mb=48000)

        cfg = fake_config.model_copy(
            update={'SCHEDULER_TARGET_LOAD': target_load})
        fake_inst = self.mock_mariadb.create_instance('fake-inst')
        with mock.patch('shakenfist.scheduler.config', cfg):
            with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
                scheduler.Scheduler().find_candidates(fake_inst)
        detail = self._figure_events(
            aem, 'schedule have lowest cpu load')[0].kwargs['extra']
        return {n: d['bucket'] for n, d in detail['load_detail'].items()}

    def test_equal_pressure_fractions_band_together(self):
        # At the shipped target load, and at a retuned one, a node at
        # three quarters of its CPU full point and a node at three
        # quarters of its memory limit are equally pressured and band
        # together. On the old single scale the memory node banded 3 and
        # the CPU node 1 at a target load of 0.5, so lowering the knob
        # silently made CPU pressure cheaper than memory pressure.
        for target_load in (0.75, 0.5, 1.0):
            bands = self._band_at_target(target_load)
            self.assertEqual(
                bands[self._node_uuid('node3')],
                bands[self._node_uuid('node2')],
                'target load %s' % target_load)
            self.assertLess(
                bands[self._node_uuid('node4')],
                bands[self._node_uuid('node2')],
                'target load %s' % target_load)

    def test_a_band_is_a_third_of_a_full_point(self):
        # The band width at the shipped 0.75 target load is the 0.25
        # load per thread the ordering was measured against, which is
        # what thirds of a full point are chosen to preserve.
        self.assertEqual(0, scheduler._pressure_band(0.0))
        self.assertEqual(0, scheduler._pressure_band(0.33))
        self.assertEqual(1, scheduler._pressure_band(0.34))
        self.assertEqual(2, scheduler._pressure_band(0.75))
        self.assertEqual(3, scheduler._pressure_band(1.0))

    def test_a_pressure_over_full_bands_above_full(self):
        # A node over its own limit -- measured allocation above the
        # ledger, or a ledger the reconciler has yet to catch up with --
        # ranks behind one exactly at it rather than clamping level with
        # it.
        self.assertEqual(4, scheduler._pressure_band(1.4))
        self.assertEqual(0, scheduler._pressure_band(-1.0))


class DiskReservationAdmissionTestCase(SchedulerTestCase):
    """Test disk admission against the candidate node's published reservation."""

    def _baseline(self, **overrides):
        # A metrics baseline that passes every non-disk admission stage.
        metrics = {
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'memory_available': 22000,
            'memory_max': 24000,
            'disk_free_instances': 45*GiB,
            'cpu_total_instance_vcpus': 4,
            'cpu_available': 12,
        }
        metrics.update(overrides)
        return metrics

    def test_admission_honours_published_disk_reservation(self):
        # Every node starts with 45 GiB free on the instances filesystem, so
        # under the default 20 GB reservation each has 25 GB of headroom. node2
        # advertises MORE raw free disk (60 GiB) but a much larger published
        # reservation (45 GB), leaving it only 15 GB of headroom -- so a 20 GB
        # instance must skip node2 and land on the default-reservation nodes.
        # This proves the per-node published reservation, not raw free disk,
        # drives admission in _has_sufficient_disk.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self.mock_mariadb.update_node_metrics('node2', {
            'disk_free_instances': 60*GiB,
            'disk_reservation_gb': 45,
        })

        fake_inst = self.mock_mariadb.create_instance(
            'fake-inst', disk_spec=[{'base': 'cirros', 'size': 20}])
        nodes = scheduler.Scheduler().find_candidates(fake_inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node3', 'node4'), set(nodes))

    def test_admission_falls_back_to_config_reservation(self):
        # Without a published disk_reservation_gb the check falls back to
        # NODE_DISK_RESERVATION_GB (20 GB default): 20 GiB free - 20 = 0 GB of
        # headroom, so even a 1 GB instance is rejected on every node.
        self.mock_mariadb.set_node_metrics_same(self._baseline(
            disk_free_instances=20*GiB))
        fake_inst = self.mock_mariadb.create_instance(
            'fake-inst', disk_spec=[{'base': 'cirros', 'size': 1}])
        exc = self.assertRaises(exceptions.LowResourceException,
                                scheduler.Scheduler().find_candidates,
                                fake_inst)
        self.assertEqual(
            'No nodes remaining at scheduling stage sufficient_free_disk',
            str(exc))
        self.assertEqual('sufficient_free_disk', exc.stage)


class NodesByFreeDiskDescendingTestCase(SchedulerTestCase):
    """Test reservation-aware blob-placement ranking (nodes_by_free_disk_descending)."""

    def _set_blob_disk(self, fqdn, free_gib, reservation_gb):
        self.mock_mariadb.update_node_metrics(fqdn, {
            'disk_free_blobs': free_gib * GiB,
            'disk_reservation_gb': reservation_gb,
        })

    def test_ranking_and_filtering_respects_per_node_reservation(self):
        # Every node has an identical 100 GiB free on the blobs filesystem, so
        # ranking is driven purely by each node's own published reservation:
        # headroom = 100 - reservation.
        self.mock_mariadb.set_node_metrics_same()
        self._set_blob_disk('node2', 100, 20)      # headroom 80
        self._set_blob_disk('node3', 100, 50)      # headroom 50
        self._set_blob_disk('node4', 100, 70)      # headroom 30
        self._set_blob_disk('node1_net', 100, 95)  # headroom 5

        self.assertEqual(
            ['node2', 'node3', 'node4', 'node1_net'],
            nodes_by_free_disk_descending(intention='blobs'))

        # A minimum-headroom filter drops the high-reservation nodes even though
        # their raw free disk is identical to the survivors'.
        self.assertEqual(
            ['node2', 'node3'],
            nodes_by_free_disk_descending(minimum=45, intention='blobs'))

        # A maximum-headroom band keeps only the tightest nodes.
        self.assertEqual(
            ['node4', 'node1_net'],
            nodes_by_free_disk_descending(maximum=40, intention='blobs'))

    def test_missing_reservation_falls_back_to_config_default(self):
        # A metrics row without disk_reservation_gb falls back to the config
        # default (NODE_DISK_RESERVATION_GB=20): node3 with 40 GiB free has 20 GB
        # headroom and outranks node2 with 25 GiB free (5 GB headroom); node4
        # with 21 GiB free just clears the minimum, and node1_net with 5 GiB free
        # has negative headroom and is filtered out.
        self.mock_mariadb.set_node_metrics_same()
        self.mock_mariadb.update_node_metrics('node2', {
            'disk_free_blobs': 25 * GiB})
        self.mock_mariadb.update_node_metrics('node3', {
            'disk_free_blobs': 40 * GiB})
        self.mock_mariadb.update_node_metrics('node4', {
            'disk_free_blobs': 21 * GiB})
        self.mock_mariadb.update_node_metrics('node1_net', {
            'disk_free_blobs': 5 * GiB})

        self.assertEqual(
            ['node3', 'node2', 'node4'],
            nodes_by_free_disk_descending(minimum=1, intention='blobs'))

    def test_low_disk_band_includes_negative_headroom(self):
        # The blob rebalancer calls this helper with only a maximum headroom
        # band and no lower bound, so a node that has fallen BELOW its own
        # reservation (negative headroom) -- the most urgent to relieve -- must
        # still be returned. A default minimum of 0 would wrongly drop it.
        self.mock_mariadb.set_node_metrics_same()
        self._set_blob_disk('node2', 5, 20)       # headroom -15, critically low
        self._set_blob_disk('node3', 50, 20)      # headroom 30, low
        self._set_blob_disk('node4', 100, 20)     # headroom 80, plenty
        self._set_blob_disk('node1_net', 25, 20)  # headroom 5, low

        # Mirrors the rebalance call: a maximum headroom band, no minimum. node4
        # is excluded as not low; the three low nodes rank by headroom
        # descending, with the negative-headroom node last but present.
        self.assertEqual(
            ['node3', 'node1_net', 'node2'],
            nodes_by_free_disk_descending(maximum=40, intention='blobs'))


class AffinityTestCase(SchedulerTestCase):
    """Test CPU load affinity."""

    def setUp(self):
        super().setUp()
        self.mock_mariadb.set_node_metrics_same()

    def test_affinity_to_same_node(self):
        self.mock_mariadb.create_instance('instance-1',
                                          place_on_node='node3',
                                          metadata={'tags': ['socialite']})

        # Start test
        inst = self.mock_mariadb.create_instance(
            'instance-3',
            metadata={
                "affinity": {
                    "socialite": 2,
                    "nerd": -100
                },
            })

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node3'), set(nodes))

    def test_anti_affinity_single_inst(self):
        self.mock_mariadb.create_instance('instance-1',
                                          place_on_node='node3',
                                          metadata={'tags': ['nerd']})

        # Start test
        inst = self.mock_mariadb.create_instance(
            'instance-3',
            metadata={
                "affinity": {
                    "socialite": 2,
                    "nerd": -100
                },
            })
        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node4'), set(nodes))

    def test_anti_affinity_multiple_inst(self):
        self.mock_mariadb.create_instance('instance-1',
                                          place_on_node='node3',
                                          metadata={'tags': ['nerd']})

        self.mock_mariadb.create_instance('instance-2',
                                          place_on_node='node4',
                                          metadata={'tags': ['nerd']})

        # Start test
        inst = self.mock_mariadb.create_instance(
            'instance-3',
            metadata={
                "affinity": {
                    "socialite": 2,
                    "nerd": -100
                },
            })
        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node2'), set(nodes))

    def test_anti_affinity_multiple_inst_different_tags(self):
        self.mock_mariadb.create_instance('instance-1',
                                          place_on_node='node3',
                                          metadata={'tags': ['socialite']})

        self.mock_mariadb.create_instance('instance-2',
                                          place_on_node='node4',
                                          metadata={'tags': ['nerd']})

        # Start test
        inst = self.mock_mariadb.create_instance(
            'instance-3',
            metadata={
                "affinity": {
                    "socialite": 2,
                    "nerd": -100
                },
            })
        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node3'), set(nodes))


class AffinityVersusLoadSheddingTestCase(SchedulerTestCase):
    """Affinity outranks the transient load shedding filters.

    Queue depth and disk bandwidth say a node is momentarily busy, not
    that it cannot host the instance. If they were allowed to eliminate
    the winning affinity group the user's placement request would be
    silently discarded -- which is exactly how the test_affinity
    functional test flaked under suite concurrency (issue 3565).
    """

    def setUp(self):
        super().setUp()
        self.mock_mariadb.set_node_metrics_same()

    def _saturate_disk(self, *fqdns):
        for fqdn in fqdns:
            self.mock_mariadb.update_node_metrics(
                fqdn, {DISK_BUSY_PER_SECOND_METRIC: '2000.5'})

    def _saturate_queue(self, *fqdns):
        for fqdn in fqdns:
            self.mock_mariadb.update_node_metrics(
                fqdn, {'node_queue_waiting': 100})

    def test_affinity_survives_saturated_disk(self):
        # The node we want to be near is the node which just built the
        # instance we want to be near, so it is precisely the node most
        # likely to be transiently thrashing its disk.
        self.mock_mariadb.create_instance('instance-1',
                                          place_on_node='node3',
                                          metadata={'tags': ['socialite']})
        self._saturate_disk('node3')

        inst = self.mock_mariadb.create_instance(
            'instance-2', metadata={'affinity': {'socialite': 100}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(self._node_uuids_set('node3'), set(nodes))

    def test_affinity_survives_long_queue(self):
        self.mock_mariadb.create_instance('instance-1',
                                          place_on_node='node3',
                                          metadata={'tags': ['socialite']})
        self._saturate_queue('node3')

        inst = self.mock_mariadb.create_instance(
            'instance-2', metadata={'affinity': {'socialite': 100}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(self._node_uuids_set('node3'), set(nodes))

    def test_anti_affinity_survives_saturated_disk(self):
        # The mirror case: every node the instance is allowed to be on is
        # busy, so the node it was asked to avoid used to be the only
        # survivor and won by default.
        self.mock_mariadb.create_instance('instance-1',
                                          place_on_node='node3',
                                          metadata={'tags': ['nerd']})
        self._saturate_disk('node2', 'node4')

        inst = self.mock_mariadb.create_instance(
            'instance-2', metadata={'affinity': {'nerd': -100}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node4'), set(nodes))

    def test_load_shedding_still_narrows_within_a_tier(self):
        # Two nodes score the same affinity, only one of them is busy. The
        # tier is big enough to absorb the exclusion, so the busy node is
        # dropped exactly as it always was.
        self.mock_mariadb.create_instance('instance-1',
                                          place_on_node='node3',
                                          metadata={'tags': ['nerd']})
        self._saturate_disk('node2')

        inst = self.mock_mariadb.create_instance(
            'instance-2', metadata={'affinity': {'nerd': -100}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(self._node_uuids_set('node4'), set(nodes))

    def test_load_shedding_still_applies_without_affinity(self):
        self._saturate_disk('node2')

        inst = self.mock_mariadb.create_instance('instance-1')

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node3', 'node4'), set(nodes))

    def test_all_nodes_saturated_still_fails_with_affinity(self):
        # Affinity narrows the candidate list, it does not resurrect a
        # cluster where nothing is willing to take work.
        self.mock_mariadb.create_instance('instance-1',
                                          place_on_node='node3',
                                          metadata={'tags': ['socialite']})
        self._saturate_disk('node2', 'node3', 'node4')

        inst = self.mock_mariadb.create_instance(
            'instance-2', metadata={'affinity': {'socialite': 100}})

        exc = self.assertRaises(exceptions.LowResourceException,
                                scheduler.Scheduler().find_candidates,
                                inst)
        self.assertEqual(
            'No nodes remaining at scheduling stage sufficient_idle_disk',
            str(exc))
        self.assertEqual('sufficient_idle_disk', exc.stage)

    def test_admission_still_outranks_affinity(self):
        # A node which cannot fit the instance is not a candidate at all,
        # however much affinity would like it to be.
        self.mock_mariadb.create_instance('instance-1',
                                          place_on_node='node3',
                                          metadata={'tags': ['socialite']})
        self.mock_mariadb.update_node_metrics(
            'node3', {'memory_available': 0})

        inst = self.mock_mariadb.create_instance(
            'instance-2', metadata={'affinity': {'socialite': 100}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node4'), set(nodes))


class BinaryAffinityTestCase(SchedulerTestCase):
    """The four binary affinity constraints.

    require_* are admission: a node which does not satisfy them cannot
    host the instance, so they filter. prefer_* are ranking: they
    contribute +/-1 per matching co-located instance into the score the
    weighted form already produced.

    Every tag here is an *instance* tag carried by an instance already
    placed on a candidate node. Shaken Fist has no node capability tags,
    so a constraint naming a property of the hardware would be naming
    something that does not exist.
    """

    def setUp(self):
        super().setUp()
        self.mock_mariadb.set_node_metrics_same()

    def test_require_with_tag_narrows_to_matching_nodes(self):
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['database']})

        inst = self.mock_mariadb.create_instance(
            'instance-2',
            metadata={'affinity': {'require_with_tag': ['database']}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(self._node_uuids_set('node3'), set(nodes))

    def test_require_without_tag_excludes_matching_nodes(self):
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['batch']})

        inst = self.mock_mariadb.create_instance(
            'instance-2',
            metadata={'affinity': {'require_without_tag': ['batch']}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node4'), set(nodes))

    def test_unsatisfiable_require_raises_the_affinity_subclass(self):
        # No instance anywhere carries this tag, so every candidate is
        # ejected. The exception must be the affinity subclass and not a
        # bare LowResourceException, because the create path answers the
        # two with different status codes -- 409 for a constraint nothing
        # satisfies, 507 for a cluster that is genuinely full.
        inst = self.mock_mariadb.create_instance(
            'instance-2',
            metadata={'affinity': {'require_with_tag': ['nonexistent']}})

        self.assertRaises(
            exceptions.AffinityConstraintUnsatisfiable,
            scheduler.Scheduler().find_candidates, inst)

    def test_the_affinity_subclass_is_still_a_low_resource_exception(self):
        # Preflight catches LowResourceException to redirect the instance
        # to another node, which is the right behaviour for a constraint
        # some other node may satisfy. A sibling exception would escape
        # that handler as a traceback, so the subclassing is load bearing
        # rather than tidiness.
        self.assertTrue(issubclass(
            exceptions.AffinityConstraintUnsatisfiable,
            exceptions.LowResourceException))

    def test_unsatisfiable_require_names_the_constraint(self):
        inst = self.mock_mariadb.create_instance(
            'instance-2',
            metadata={'affinity': {'require_with_tag': ['nonexistent']}})

        try:
            scheduler.Scheduler().find_candidates(inst)
            self.fail('expected AffinityConstraintUnsatisfiable')
        except exceptions.AffinityConstraintUnsatisfiable as e:
            # The caller has to be able to tell which constraint refused
            # them, and at which stage, or a 409 is no more actionable
            # than the 507 it replaces.
            self.assertIn('affinity_constraints', str(e))
            self.assertIn('nonexistent', str(e))
            self.assertEqual('affinity_constraints', e.stage)

    def test_require_ignores_instances_in_another_namespace(self):
        # The hard filter inherits the scorer's namespace scope. Crossing
        # it would let a caller learn what another tenant is running by
        # watching where their own instances refuse to land.
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['database']}, namespace='other')

        inst = self.mock_mariadb.create_instance(
            'instance-2',
            metadata={'affinity': {'require_with_tag': ['database']}})

        self.assertRaises(
            exceptions.AffinityConstraintUnsatisfiable,
            scheduler.Scheduler().find_candidates, inst)

    def test_require_without_ignores_the_rescheduling_instance_itself(self):
        # find_candidates() is not create-only: preflight calls it on
        # every restart, by which time the instance is placed and is one
        # of its own node's neighbours. Counting itself would make an
        # instance carrying an excluded tag refuse the node it is
        # already running on, and every other node too once it moved.
        inst = self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['batch'],
                      'affinity': {'require_without_tag': ['batch']}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertIn(self._node_uuid('node3'), nodes)

    def test_require_without_ignores_instances_in_another_namespace(self):
        # The other direction of the same trust boundary, and the one
        # which leaks if it is ever crossed: a caller who could trip
        # require_without_tag on another tenant's instances would learn
        # their tags by watching which nodes refuse to take theirs.
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['batch']}, namespace='other')

        inst = self.mock_mariadb.create_instance(
            'instance-2',
            metadata={'affinity': {'require_without_tag': ['batch']}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertIn(self._node_uuid('node3'), nodes)

    def test_prefer_with_tag_ranks_matching_nodes_first(self):
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['socialite']})

        inst = self.mock_mariadb.create_instance(
            'instance-2',
            metadata={'affinity': {'prefer_with_tag': ['socialite']}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(self._node_uuids_set('node3'), set(nodes))

    def test_prefer_without_tag_ranks_matching_nodes_last(self):
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['nerd']})

        inst = self.mock_mariadb.create_instance(
            'instance-2',
            metadata={'affinity': {'prefer_without_tag': ['nerd']}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node4'), set(nodes))

    def test_prefer_scoring_is_count_proportional(self):
        # Two instances carrying the tag on node3, one on node2. A node
        # carrying more of the group really is more "with the group", so
        # node3 wins outright rather than tying at set membership.
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['socialite']})
        self.mock_mariadb.create_instance(
            'instance-2', place_on_node='node3',
            metadata={'tags': ['socialite']})
        self.mock_mariadb.create_instance(
            'instance-3', place_on_node='node2',
            metadata={'tags': ['socialite']})

        inst = self.mock_mariadb.create_instance(
            'instance-4',
            metadata={'affinity': {'prefer_with_tag': ['socialite']}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(self._node_uuids_set('node3'), set(nodes))

    def test_prefer_terms_sum_across_tags(self):
        # node3 hosts two 'web' and one 'batch', scoring +2 -1 = +1.
        # node2 hosts one 'web' and no 'batch', scoring +1. They tie, so
        # a prefer_without_tag match really can be outvoted by neighbour
        # count on the other axis. This is the intended consequence of
        # count proportional scoring, and it is asserted rather than left
        # for an operator to discover from a placement.
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3', metadata={'tags': ['web']})
        self.mock_mariadb.create_instance(
            'instance-2', place_on_node='node3', metadata={'tags': ['web']})
        self.mock_mariadb.create_instance(
            'instance-3', place_on_node='node3', metadata={'tags': ['batch']})
        self.mock_mariadb.create_instance(
            'instance-4', place_on_node='node2', metadata={'tags': ['web']})

        inst = self.mock_mariadb.create_instance(
            'instance-5',
            metadata={'affinity': {'prefer_with_tag': ['web'],
                                   'prefer_without_tag': ['batch']}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node3'), set(nodes))

    def test_require_and_prefer_compose(self):
        # node2 and node3 both satisfy the requirement; only node3 also
        # attracts the preference.
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node2',
            metadata={'tags': ['database']})
        self.mock_mariadb.create_instance(
            'instance-2', place_on_node='node3',
            metadata={'tags': ['database', 'socialite']})

        inst = self.mock_mariadb.create_instance(
            'instance-3',
            metadata={'affinity': {'require_with_tag': ['database'],
                                   'prefer_with_tag': ['socialite']}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(self._node_uuids_set('node3'), set(nodes))

    def test_weighted_form_is_untouched_by_the_binary_model(self):
        # The two shapes share one metadata key, so the weighted path has
        # to keep behaving exactly as it did.
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['socialite']})

        inst = self.mock_mariadb.create_instance(
            'instance-2', metadata={'affinity': {'socialite': 100}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(self._node_uuids_set('node3'), set(nodes))

    def test_empty_binary_spec_places_anywhere(self):
        inst = self.mock_mariadb.create_instance(
            'instance-1',
            metadata={'affinity': {'require_with_tag': [],
                                   'prefer_with_tag': []}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(self._all_hypervisor_uuids(), set(nodes))


class WeightedAffinityMappingTestCase(SchedulerTestCase):
    """The weighted form, mapped onto the binary one.

    The weighted form stays working for one more release by being
    mapped mechanically at the point the scheduler reads it, so there is
    one scoring path rather than two which can drift apart.
    """

    def setUp(self):
        super().setUp()
        self.mock_mariadb.set_node_metrics_same()

    def test_positive_maps_to_prefer_with(self):
        self.assertEqual(
            {'require_with_tag': [], 'require_without_tag': [],
             'prefer_with_tag': ['a'], 'prefer_without_tag': []},
            instance.map_weighted_affinity({'a': 100}))

    def test_negative_maps_to_prefer_without(self):
        self.assertEqual(
            {'require_with_tag': [], 'require_without_tag': [],
             'prefer_with_tag': [], 'prefer_without_tag': ['a']},
            instance.map_weighted_affinity({'a': -100}))

    def test_zero_maps_to_nothing(self):
        # Zero already meant nothing: a zero contribution never changed
        # a score, so mapping it to a preference would invent a request
        # the caller did not make.
        self.assertEqual(
            {'require_with_tag': [], 'require_without_tag': [],
             'prefer_with_tag': [], 'prefer_without_tag': []},
            instance.map_weighted_affinity({'a': 0}))

    def test_mixed_signs_map_to_both_lists(self):
        mapped = instance.map_weighted_affinity({'a': 5, 'b': -5, 'c': 0})
        self.assertEqual(['a'], mapped['prefer_with_tag'])
        self.assertEqual(['b'], mapped['prefer_without_tag'])

    def test_uniform_magnitude_preserves_ordering(self):
        # With uniform magnitude M the weighted score is exactly M times
        # the binary score for every candidate, so the ordering cannot
        # differ. This is the real condition, and it is about magnitude
        # rather than tag count -- every single-tag spec satisfies it,
        # but so does any spec whose weights all share a magnitude.
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3', metadata={'tags': ['a']})
        self.mock_mariadb.create_instance(
            'instance-2', place_on_node='node2', metadata={'tags': ['b']})

        weighted = self.mock_mariadb.create_instance(
            'instance-3', metadata={'affinity': {'a': 50, 'b': -50}})
        binary = self.mock_mariadb.create_instance(
            'instance-4',
            metadata={'affinity': {'prefer_with_tag': ['a'],
                                   'prefer_without_tag': ['b']}})

        self.assertEqual(
            scheduler.Scheduler().find_candidates(weighted),
            scheduler.Scheduler().find_candidates(binary))

    def test_mixed_magnitudes_diverge_and_that_is_intended(self):
        # {'a': 100, 'b': 1} maps to prefer_with_tag ['a', 'b'], so a
        # node carrying only b ties with a node carrying only a, where
        # the weighted form ranked them 1 against 100. The binary
        # mapping discards the magnitude deliberately, so this divergence is asserted rather
        # than left as an unstated exception -- a test demanding
        # identical ordering in every case would be a gate the mapping
        # could only pass by not existing.
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3', metadata={'tags': ['a']})
        self.mock_mariadb.create_instance(
            'instance-2', place_on_node='node2', metadata={'tags': ['b']})

        inst = self.mock_mariadb.create_instance(
            'instance-3', metadata={'affinity': {'a': 100, 'b': 1}})

        # Both nodes now score +1, so both are in the winning tier --
        # where the unmapped weighted form would have preferred node3
        # outright.
        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(
            self._node_uuids_set('node2', 'node3'), set(nodes))

    def test_the_affinity_event_is_still_published_when_skipped(self):
        # The skip must not take the event with it. It is what step 1's
        # cluster test reads and what the operator guide's diagnostic
        # recipe reads, and a create requesting no affinity is the one
        # an operator diagnosing an unexpected placement looks at
        # first. So: published, with candidates and a zero tier, and an
        # empty affinity_detail because there was nothing to score. The
        # breakdown is on the deciding node's half of the event now, so
        # that is the half read here.
        inst = self.mock_mariadb.create_instance('instance-1')

        with mock.patch('shakenfist.scheduler.add_event_multi') as events:
            scheduler.Scheduler().find_candidates(inst)

        published = self._figure_events(
            events, 'schedule have highest affinity')
        self.assertEqual(1, len(published), events.call_args_list)
        extra = published[0][1]['extra']
        self.assertEqual({}, extra['affinity_detail'])
        self.assertEqual(0, extra['highest_affinity'])
        self.assertSetEqual(
            self._all_hypervisor_uuids(), set(extra['candidates']))

    def test_a_binary_spec_does_not_reach_the_weighted_coercion(self):
        # The scorer coerces weighted values with int(). This phase
        # teaches the same metadata key to hold lists, so a binary
        # specification reaching that coercion is a TypeError raised
        # inside find_candidates() -- which the create path does not
        # catch, making it a 500 on instance create: the failure class
        # the validator fix exists to remove, one layer down.
        inst = self.mock_mariadb.create_instance(
            'instance-1',
            metadata={'affinity': {'prefer_with_tag': ['a'],
                                   'require_without_tag': ['b']}})

        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(self._all_hypervisor_uuids(), set(nodes))

    def test_a_stored_spec_the_validator_would_refuse_still_places(self):
        # Every instance whose affinity metadata was written before the
        # validator fix landed was never validated at all, so the
        # scheduler has to survive shapes the API now refuses. Skipping
        # the value rather than raising is what keeps such an instance
        # schedulable instead of permanently stuck -- a 500 here would
        # be on both create and every later reschedule.
        inst = self.mock_mariadb.create_instance(
            'instance-1',
            metadata={'affinity': {'a': ['not-an-int'], 'b': None,
                                   'c': float('inf'), 'd': 5}})

        with mock.patch('shakenfist.scheduler.add_event_multi') as events:
            nodes = scheduler.Scheduler().find_candidates(inst).candidates

        self.assertSetEqual(self._all_hypervisor_uuids(), set(nodes))
        # 'd' is the only coercible entry, so it is the only one which
        # survives the mapping -- the rest are dropped, not guessed at.
        published = self._figure_events(
            events, 'schedule have highest affinity')
        self.assertEqual(1, len(published), events.call_args_list)

    def test_a_weighted_spec_still_populates_affinity_detail(self):
        # The other edge of the short-circuit, and the one that fails
        # silently. The skip is keyed on the prefer_* lists, which are
        # empty for a weighted specification until the mapping fills
        # them -- so a short circuit shipped without the mapping stops
        # scoring affinity for every existing caller, with no create
        # failing and test_affinity merely skipping green. This is why
        # the two belong in one commit.
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['first-node']})
        inst = self.mock_mariadb.create_instance(
            'instance-2', metadata={'affinity': {'first-node': 100}})

        with mock.patch('shakenfist.scheduler.add_event_multi') as events:
            scheduler.Scheduler().find_candidates(inst)

        published = self._figure_events(
            events, 'schedule have highest affinity')
        self.assertEqual(1, len(published), events.call_args_list)
        extra = published[0][1]['extra']
        self.assertNotEqual({}, extra['affinity_detail'])
        self.assertEqual(1, extra['highest_affinity'])

    def test_no_affinity_still_places_anywhere(self):
        # The scorer is skipped entirely when there is nothing to score,
        # so this asserts the skip left the outcome unchanged: one tier,
        # every candidate, rather than an empty tier and an IndexError.
        inst = self.mock_mariadb.create_instance('instance-1')
        nodes = scheduler.Scheduler().find_candidates(inst).candidates
        self.assertSetEqual(self._all_hypervisor_uuids(), set(nodes))


class HasSufficientCPUPredicateTestCase(SchedulerTestCase):
    """Unit coverage of _has_sufficient_cpu(), the sufficient_idle_cpu stage
    predicate. Before this the predicate was not named by any test in
    this file.

    Pins both sides of the capacity-row boundary (the strictly
    greater-than comparison against ``limit_cpus``, charged on the
    measured and ledger branches separately) and the exact shape of the
    reason dict returned on refusal, since that dict is what the
    sufficient_idle_cpu audit event publishes and what a later refactor
    could silently change.
    """

    def _baseline(self, **overrides):
        metrics = {
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'cpu_schedulable': 4,
            'cpu_total_instance_vcpus': 0,
        }
        metrics.update(overrides)
        return metrics

    def _call(self, inst, node, capacity, **metrics_overrides):
        self.mock_mariadb.set_node_metrics_same(self._baseline(**metrics_overrides))
        s = scheduler.Scheduler()
        log_ctx = s.log.with_fields({'instance': inst})
        return s._has_sufficient_cpu(
            log_ctx, scheduler.PlacementShape.from_instance(inst), node,
            self._snapshot(s, capacity))

    def _call_shape(self, shape, node, capacity, booking=None,
                    **metrics_overrides):
        """The same call for a request with no instance row behind it.

        The reschedule exemption is a property of the shape's
        ``placed_on``, which a shape built from scratch can set without
        having to stage a placement on a fake instance.
        """
        self.mock_mariadb.set_node_metrics_same(
            self._baseline(**metrics_overrides))
        s = scheduler.Scheduler()
        log_ctx = s.log.with_fields({'instance': None})
        return s._has_sufficient_cpu(
            log_ctx, shape, node, self._snapshot(s, capacity),
            booking=booking)

    def _shape(self, cpus, placed_on=None):
        return scheduler.PlacementShape(
            cpus=cpus, memory_mb=1024, disk_gb=0, affinity={},
            namespace='unittest', placed_on=placed_on)

    def _booking(self, node, cpus=4, memory_mb=1024, disk_gb=0):
        """A hold row as best_fit_holds() hands one to the filter."""
        return {'uuid': 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
                'node_uuid': str(node), 'cpus': cpus,
                'memory_mb': memory_mb, 'disk_gb': disk_gb,
                'instance_uuid': ''}

    def test_a_booking_defends_the_node_it_was_booked_on(self):
        # Issue 5389. The node a booking sits on is booked to its limit
        # by construction -- that is what a booking is -- so charging
        # the request on top refuses the holder's own create on the one
        # node reserved for it. The guard's consuming clause drops the
        # request term, and this must agree with the guard or the
        # pre-filter drops the node before the guard is ever asked.
        node = self._node_uuid('node2')
        capacity = {node: {'limit_cpus': 8, 'used_cpus': 4,
                           'held_cpus': 4}}

        # Without the booking: 4 committed + 4 booked + 4 requested is
        # over a limit of 8, so the node leaves the candidate list.
        ok, reason = self._call_shape(self._shape(4), node, capacity)
        self.assertFalse(ok)
        self.assertEqual(8, reason['current_cpus'])

        # With it, the room asked for is the room already booked on this
        # very row, so only the node's existing commitments are tested.
        ok, reason = self._call_shape(
            self._shape(4), node, capacity,
            booking=self._booking(node))
        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_a_booking_does_not_excuse_the_measured_branch(self):
        # The exemption answers a double count in the ledger -- the room
        # is already in held_cpus -- and cpu_total_instance_vcpus holds
        # no booked room at all, so there is nothing to correct there. A
        # node measuring 8 vCPUs of running instances against a limit of
        # 8, whose ledger has caught up with only the 4 booked, must
        # still refuse a consuming create: exempting the measured branch
        # as well would charge it nothing whatever.
        node = self._node_uuid('node2')
        capacity = {node: {'limit_cpus': 8, 'used_cpus': 0,
                           'held_cpus': 4}}

        ok, reason = self._call_shape(
            self._shape(4), node, capacity,
            booking=self._booking(node), cpu_total_instance_vcpus=8)

        self.assertFalse(ok)
        self.assertEqual(8, reason['measured_cpus'])
        self.assertEqual(0, reason['charged_cpus'])
        # The ledger branch alone would have admitted it: 0 committed
        # plus 4 booked plus nothing charged is inside the limit.
        ok, _ = self._call_shape(
            self._shape(4), node, capacity,
            booking=self._booking(node))
        self.assertTrue(ok)

    def test_a_booking_does_not_excuse_an_overbooked_row(self):
        # What the consuming clause still asserts is that the node's
        # existing commitments fit inside its limits, so a row the
        # reconciler has recomputed into an overbooked state cannot be
        # drawn on further. Dropping the request term is not the same as
        # waiving the check.
        node = self._node_uuid('node2')
        capacity = {node: {'limit_cpus': 8, 'used_cpus': 5,
                           'held_cpus': 4}}

        ok, reason = self._call_shape(
            self._shape(4), node, capacity,
            booking=self._booking(node))

        self.assertFalse(ok)
        self.assertEqual(9, reason['current_cpus'])
        self.assertEqual(0, reason['charged_cpus'])
        self.assertEqual(
            'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb', reason['hold'])

    def test_a_booking_on_a_node_with_no_capacity_row_exempts_nothing(self):
        # With no row there is no held account for the booked room to be
        # sitting in and the guard falls open rather than charging
        # anything, so there is nothing to exempt. The hard max still
        # binds: 65 vCPUs against a 64 vCPU ceiling is refused whether a
        # booking is named or not.
        node = self._node_uuid('node2')

        ok, reason = self._call_shape(
            self._shape(65), node, {}, booking=self._booking(node, cpus=65))

        self.assertFalse(ok)
        self.assertEqual(65, reason['charged_cpus'])

    def test_an_unheld_refusal_reports_no_booking_keys(self):
        # Absent rather than zero, like _capacity_dimension()'s own
        # breakdowns: reporting an empty hold would assert that this
        # comparison considered a booking and found none.
        node = self._node_uuid('node2')
        capacity = {node: {'limit_cpus': 8, 'used_cpus': 5,
                           'held_cpus': 0}}

        ok, reason = self._call_shape(self._shape(4), node, capacity)

        self.assertFalse(ok)
        self.assertNotIn('hold', reason)
        self.assertNotIn('charged_cpus', reason)

    def test_booked_room_is_charged_beside_committed_room(self):
        # The ledger side of the comparison is committed + held, so a
        # node with two of its eight cpus placed and four booked has two
        # left: a four cpu request is refused although the committed
        # term alone (2 + 4) would have fitted it.
        node = self._node_uuid('node2')
        capacity = {node: {'limit_cpus': 8, 'used_cpus': 2,
                           'held_cpus': 4}}

        ok, reason = self._call_shape(self._shape(4), node, capacity)

        self.assertFalse(ok)
        self.assertEqual(6, reason['current_cpus'])
        self.assertEqual(2, reason['committed_cpus'])
        self.assertEqual(4, reason['held_cpus'])
        # The same row with nothing booked admits the same request, so
        # it is the held term that refused and not the limit.
        ok, _ = self._call_shape(
            self._shape(4), node,
            {node: {'limit_cpus': 8, 'used_cpus': 2, 'held_cpus': 0}})
        self.assertTrue(ok)

    def test_a_reschedule_excuses_its_own_charge_and_not_the_holds(self):
        # A reschedule landing back on the node it is already on is not
        # charged its own used_cpus a second time. A hold is not the
        # instance being replaced, so the same exemption must not reach
        # it: excusing four booked cpus here would admit a request the
        # guard then refuses, which is the disagreement this filter
        # exists to avoid.
        node = self._node_uuid('node2')
        capacity = {node: {'limit_cpus': 8, 'used_cpus': 4,
                           'held_cpus': 8}}

        ok, reason = self._call_shape(
            self._shape(4, placed_on=node), node, capacity)

        self.assertFalse(ok)
        self.assertEqual(0, reason['committed_cpus'])
        self.assertEqual(8, reason['held_cpus'])
        self.assertEqual(8, reason['current_cpus'])

    def test_a_node_with_no_capacity_row_is_charged_no_holds(self):
        # The fail-open case, for the new term: a node the reconciler
        # has not sized has no held counter to read, and inventing a
        # zeroed row would be a ledger that does not exist.
        node = self._node_uuid('node2')

        ok, reason = self._call_shape(self._shape(1), node, {})

        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_exactly_at_the_capacity_row_limit_is_sufficient(self):
        # committed (4) + requested (4) == limit (8). Landing exactly on
        # the limit still admits, because the check is strictly
        # greater-than.
        node = self._node_uuid('node2')
        capacity = {node: {'limit_cpus': 8, 'used_cpus': 4,
                           'held_cpus': 0}}
        fake_inst = self.mock_mariadb.create_instance('fake-inst', cpus=4)

        ok, reason = self._call(fake_inst, node, capacity)

        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_one_vcpu_over_the_capacity_row_limit_is_refused(self):
        node = self._node_uuid('node2')
        capacity = {node: {'limit_cpus': 8, 'used_cpus': 5,
                           'held_cpus': 0}}
        fake_inst = self.mock_mariadb.create_instance('fake-inst', cpus=4)

        ok, reason = self._call(fake_inst, node, capacity)

        self.assertFalse(ok)
        self.assertEqual({
            'reason': 'would exceed hard max CPUs',
            'current_cpus': 5,
            'measured_cpus': 0,
            'committed_cpus': 5,
            'held_cpus': 0,
            'capacity_row_present': True,
            'requested_cpus': 4,
            'limit_cpus': 8,
            'hard_max_cpus': 4 * fake_config.CPU_OVERCOMMIT_RATIO,
            'cpu_schedulable': 4,
            'cpu_schedulable_from_fallback': False,
        }, reason)

    def test_a_node_with_no_capacity_row_is_bounded_by_its_live_hard_max(self):
        """An unguarded node is limited, just not by a ledger.

        ``find_candidates()`` level coverage that such a node stays a
        candidate already exists (``test_prefilter_keeps_a_node_with_no_
        capacity_row``). What is pinned here is the arithmetic it keeps
        the node on: ``limit_cpus`` falls back to the node's own live
        ``hard_max_cpus``, ``committed_cpus`` is zero because there is no
        row to read one from, and the boundary is still the strict one.
        This is the branch ``shakenfist_ci/sizing.py``'s
        ``effective_cpu_ceiling()`` and ``ci_headroom_report.py``'s
        ``NodeSample`` each mirror when they read a null ``cpu_limit`` as
        the node's ``cpu_hard_max``. That the three agree is asserted by
        ``CpuCeilingAgreementTestCase`` rather than here, because this
        test drives only the server and would stay green while a reader
        drifted away from it.
        """
        node = self._node_uuid('node2')
        hard_max = 4 * fake_config.CPU_OVERCOMMIT_RATIO
        fake_inst = self.mock_mariadb.create_instance(
            'fake-inst', cpus=int(hard_max))

        ok, reason = self._call(fake_inst, node, {})

        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_refusal_on_the_hard_max_says_there_was_no_capacity_row(self):
        # The reason dict is what the sufficient_idle_cpu audit event
        # publishes, and capacity_row_present is the field an operator
        # reads to tell "this node is full" from "this node was never
        # sized". Nothing asserted its False case before.
        node = self._node_uuid('node2')
        hard_max = 4 * fake_config.CPU_OVERCOMMIT_RATIO
        fake_inst = self.mock_mariadb.create_instance(
            'fake-inst', cpus=int(hard_max) + 1)

        ok, reason = self._call(fake_inst, node, {})

        self.assertFalse(ok)
        self.assertEqual({
            'reason': 'would exceed hard max CPUs',
            'current_cpus': 0,
            'measured_cpus': 0,
            'committed_cpus': 0,
            'held_cpus': 0,
            'capacity_row_present': False,
            'requested_cpus': int(hard_max) + 1,
            'limit_cpus': hard_max,
            'hard_max_cpus': hard_max,
            'cpu_schedulable': 4,
            'cpu_schedulable_from_fallback': False,
        }, reason)


class ConsumingHoldPrefilterTestCase(SchedulerTestCase):
    """A booking defends its own node through the whole pipeline.

    The predicate tests above pin the arithmetic. This pins the thing
    issue 5389 was actually about: the pre-filter is what decides
    whether the booked node is ever a candidate at all, and
    ``place_on_candidates()`` resolves bookings only over the list the
    pre-filter hands it -- so a node dropped here is a booking the walk
    never sees.
    """

    def _baseline(self, **overrides):
        # cpu_schedulable=1 against the fake config's ratio of 16 caps
        # each node at 16 vCPUs, and the measurement claims none are in
        # use -- which is the state a booked node is in, because nothing
        # has consumed the booking yet.
        metrics = {
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'cpu_schedulable': 1,
            'memory_available': 22000,
            'memory_max': 24000,
            'disk_free_instances': 2000*GiB,
            'cpu_total_instance_vcpus': 0,
            'cpu_available': 12,
        }
        metrics.update(overrides)
        return metrics

    def _booked_node(self, cpus=8, memory_mb=2048, used_cpus=4):
        """node2, sized and booked, with the claim that booked it.

        ``used_cpus`` plus the booking plus the request has to exceed
        the node's limit while the booking plus the commitments alone
        does not: that is the band a booking exists for, and the band
        the defect fired in.
        """
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        node = self._node_uuid('node2')
        self.mock_mariadb.set_node_capacity(
            node, limit_cpus=16, limit_memory_mb=100000,
            limit_disk_gb=10000, used_cpus=used_cpus)
        claim = self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=64, limit_memory_mb=100000,
            limit_disk_gb=10000)
        result = mariadb.book_claim_holds(claim['uuid'], [{
            'node_uuid': str(node), 'cpus': cpus,
            'memory_mb': memory_mb, 'disk_gb': 21}])
        self.assertTrue(result['booked'], result)
        return node

    def test_the_booked_node_survives_the_capacity_stages(self):
        # 4 committed and 8 booked of 16, with an 8 vCPU create: the
        # unheld arithmetic (4 + 8 + 8) exceeds the limit, and the
        # consuming arithmetic (4 + 8) does not. The create is in the
        # namespace that booked the room, so it keeps its node.
        node = self._booked_node()
        inst = self.mock_mariadb.create_instance(
            'held-create', cpus=8, memory=2048)

        candidates = scheduler.Scheduler().find_candidates(
            inst, consuming_holds=True).candidates

        self.assertIn(node, candidates)

    def test_a_caller_which_consumes_nothing_gets_no_exemption(self):
        # The start self-preflight asks whether an instance can stay
        # where it is and consumes no booking, so the booking must not
        # shrink what it is charged: 4 + 8 + 8 exceeds the limit.
        node = self._booked_node()
        inst = self.mock_mariadb.create_instance(
            'held-create', cpus=8, memory=2048)

        candidates = scheduler.Scheduler().find_candidates(inst).candidates

        self.assertNotIn(node, candidates)

    def test_another_namespaces_create_is_still_dropped(self):
        # The same node and the same request from a namespace holding
        # nothing. A booking binds every other namespace's creates --
        # that is what makes it a reservation rather than a hint -- so
        # this one leaves at the vCPU stage.
        node = self._booked_node()
        inst = self.mock_mariadb.create_instance(
            'unheld-create', cpus=8, memory=2048, namespace='other')

        result = scheduler.Scheduler().find_candidates(
            inst, consuming_holds=True)

        self.assertNotIn(node, result.candidates)
        self.assertEqual('sufficient_idle_cpu', result.dropped_at[node])

    def test_a_create_too_large_for_the_booking_is_dropped(self):
        # A booking promises a shape, and a request which does not fit
        # inside it on every dimension is an ordinary unheld create on
        # that node: get_consumable_claim_holds() does not return the
        # row, so there is nothing to exempt.
        node = self._booked_node(cpus=8)
        inst = self.mock_mariadb.create_instance(
            'too-big', cpus=12, memory=2048)

        result = scheduler.Scheduler().find_candidates(
            inst, consuming_holds=True)

        self.assertNotIn(node, result.candidates)

    def test_a_consumed_booking_defends_nothing(self):
        # Only an unconsumed booking is exempted. Once an instance has
        # taken one its room is in used_* and the residue is what is
        # left booked, so a second create gets no exemption from it.
        node = self._booked_node()
        hold = list(
            self.mock_mariadb.namespace_claim_holds.values())[0]
        hold['instance_uuid'] = str(self.mock_mariadb.next_uuid())
        inst = self.mock_mariadb.create_instance(
            'second-create', cpus=8, memory=2048)

        result = scheduler.Scheduler().find_candidates(
            inst, consuming_holds=True)

        self.assertNotIn(node, result.candidates)

    def test_a_set_of_shapes_is_refused_the_exemption(self):
        # One booking cannot be exempted once per shape of a set: one
        # create is going to take it, so the pre-filter would report
        # room twice over that admission hands out once. The two
        # set-shaped callers consume nothing, so neither asks for this.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        shape = scheduler.PlacementShape(
            cpus=1, memory_mb=1024, disk_gb=1, affinity={},
            namespace='unittest')

        self.assertRaises(
            ValueError,
            scheduler.Scheduler().find_candidates_for_shapes,
            [shape, shape], consuming_holds=True)

    def test_an_unreadable_hold_read_leaves_the_pre_filter(self):
        # best_fit_holds() deliberately does not catch this, and the
        # pre-filter must not either: resolving no bookings would
        # schedule a held create as though it held nothing, which
        # quietly discards the guarantee its holder paid for. The create
        # handler answers the raise as a retryable 503
        # (external_api.instance._hold_read_failure); what is pinned
        # here is that find_candidates() lets it out at all, since
        # swallowing it would turn that 503 into a silent mis-schedule.
        node = self._booked_node()
        inst = self.mock_mariadb.create_instance(
            'held-create', cpus=8, memory=2048)

        with mock.patch('shakenfist.mariadb.get_consumable_claim_holds',
                        side_effect=exceptions.DatabaseUnavailable('nope')):
            self.assertRaises(
                exceptions.DatabaseUnavailable,
                scheduler.Scheduler().find_candidates, inst,
                consuming_holds=True)

        # And the booked node is a candidate when the read succeeds, so
        # it is the read that failed and not the fixture.
        self.assertIn(
            node, scheduler.Scheduler().find_candidates(
                inst, consuming_holds=True).candidates)

    def test_a_degraded_capacity_read_resolves_no_bookings(self):
        # With the counters unreadable there is no held account to
        # exempt anything from, and the stages fall back to measurement
        # alone. Resolving bookings would be a read whose answer nothing
        # could act on.
        node = self._booked_node()
        inst = self.mock_mariadb.create_instance(
            'held-create', cpus=8, memory=2048)

        with mock.patch(
                'shakenfist.mariadb.get_consumable_claim_holds') as holds:
            with mock.patch(
                    'shakenfist.mariadb.get_scheduler_node_capacity',
                    return_value=mariadb.SchedulerNodeCapacityRead(
                        rows=[], degraded=True)):
                candidates = scheduler.Scheduler().find_candidates(
                    inst, consuming_holds=True).candidates

        holds.assert_not_called()
        # Nothing was pruned on a ledger, so the node is still a
        # candidate -- on the measurement, not on its booking.
        self.assertIn(node, candidates)


class CpuCeilingAgreementTestCase(SchedulerTestCase):
    """The published CPU ceiling reads the same to the server and to both
    of its out-of-tree readers.

    ``_has_sufficient_cpu()`` is the authority: the ceiling it enforces
    is the capacity row's ``limit_cpus`` where there is a row and the
    node's own live ``cpu_hard_max`` where there is not. That same
    arithmetic is written out twice more, in
    ``shakenfist_ci/sizing.py``'s ``effective_cpu_ceiling()`` and in
    ``tools/ci_headroom_report.py``'s ``NodeSample``, and the duplication
    is not an accident to be removed -- the report must be
    standard-library-only to run on a bare runner and the sizing module
    must import nothing from the functional suite so it can be loaded by
    path, so neither can import the server and share its copy.

    What that leaves is three copies which can drift apart silently, and
    the direction of the drift matters: a reader which treated an
    unguarded node's null ``cpu_limit`` as a zero ceiling, or dropped the
    node from its ``max()``, would understate the cluster's real ceiling
    and conclude that a request the scheduler will happily admit is
    impossible. Asserting the server's side alone cannot catch that,
    because the readers are where the understatement would live; asserting
    the readers alone cannot catch the server changing under them.

    So each test here publishes one node through the real
    ``summarize_resources()``, hands that payload to both readers, and
    then checks the scheduler admits an instance of exactly the ceiling
    they computed and refuses one vCPU more. The fixture is shared, the
    payload is the server's own, and a change to the fallback on either
    side of the boundary breaks this.
    """

    def setUp(self):
        super().setUp()
        self.sizing = _load_by_path('ci_sizing_agreement', SIZING_PATH)
        self.headroom = _load_by_path(
            'ci_headroom_report_agreement', HEADROOM_REPORT_PATH)
        self.mock_mariadb.set_node_metrics_same({
            'cpu_max_per_instance': 1024,
            'cpu_max': 4,
            'cpu_schedulable': 4,
            'cpu_total_instance_vcpus': 0,
            'memory_available': 1000000,
            'memory_max': 1000000,
            'memory_reserved_mb': 0,
            'disk_free_instances': 2000 * GiB,
        })
        self.node = self._node_uuid('node2')

    def _published(self):
        """One node's slice of /admin/resources, from the server itself.

        Read through ``summarize_resources()`` rather than hand-built, so
        this test cannot agree with a payload shape the API does not
        actually publish.
        """
        return scheduler.Scheduler().summarize_resources()[
            'per_node'][self.node]

    def _admits(self, cpus):
        """Whether the pre-filter admits an instance of this many vCPUs.

        The capacity mapping comes from the same helper
        ``summarize_resources()`` read it with, so the ledger the
        published payload describes and the ledger the predicate is
        measured against cannot be two different readings.
        """
        s = scheduler.Scheduler()
        capacity, _ = s._capacity_by_node()
        inst = self.mock_mariadb.create_instance(
            'ceiling-%d' % cpus, cpus=cpus)
        ok, _ = s._has_sufficient_cpu(
            s.log.with_fields({'instance': inst}),
            scheduler.PlacementShape.from_instance(inst), self.node,
            self._snapshot(s, capacity))
        return ok

    def _assert_all_three_agree(self, expected):
        payload = self._published()
        self.assertEqual(
            expected, self.sizing.effective_cpu_ceiling(payload),
            'shakenfist_ci/sizing.py computes a different ceiling from the '
            'one the server enforces, so a saturation request sized from it '
            'is either servable (and the refusal under test never arrives) '
            'or needlessly large.')
        self.assertEqual(
            expected,
            self.headroom.NodeSample(self.node, payload).cpu_ledger,
            'tools/ci_headroom_report.py computes a different ledger from '
            'the one the server enforces, so every headroom percentile it '
            'publishes is measured against the wrong denominator.')
        self.assertTrue(
            self._admits(int(expected)),
            'The server refused an instance of exactly the ceiling all '
            'three readers agree on, so the readers are overstating it.')
        self.assertFalse(
            self._admits(int(expected) + 1),
            'The server admitted one vCPU beyond the ceiling all three '
            'readers agree on, so the readers are understating it and '
            'anything sized from them reads a tight cluster as roomy.')

    def test_an_unguarded_node_is_bounded_by_its_live_hard_max(self):
        """The fallback, which is the branch all three copies spell out.

        A node the capacity reconciler has not written a row for
        publishes a null ``cpu_limit`` and is not thereby limitless: the
        scheduler charges it against its own live ``cpu_hard_max``. Every
        node reads this way for the first few minutes of a cluster's
        life, while the capacity table is still unpopulated, so a reader
        which got this branch wrong would be wrong about the start of
        every CI job.
        """
        payload = self._published()
        self.assertIsNone(
            payload['cpu_limit'],
            'The fixture was meant to leave this node unguarded.')
        self._assert_all_three_agree(payload['cpu_hard_max'])

    def test_a_guarded_node_is_bounded_by_its_capacity_row(self):
        """The other branch, which must not quietly become the fallback too.

        A reader which read ``cpu_hard_max`` unconditionally would agree
        with the server about every unguarded node and be wrong about
        every guarded one, by exactly the margin the reconciler was
        trying to impose.
        """
        self.mock_mariadb.set_node_capacity(
            self.node, limit_cpus=20, limit_memory_mb=1000000, used_cpus=0)

        payload = self._published()
        self.assertEqual(20, payload['cpu_limit'])
        self.assertGreater(
            payload['cpu_hard_max'], payload['cpu_limit'],
            'The fixture is only meaningful while the row binds below the '
            'live derivation; otherwise both branches return the same '
            'number and nothing is distinguished.')
        self._assert_all_three_agree(payload['cpu_limit'])


class HasSufficientRAMPredicateTestCase(SchedulerTestCase):
    """Unit coverage of _has_sufficient_ram(), the sufficient_idle_memory
    stage predicate.

    Covers all four of its distinct refusal shapes -- insufficient
    measured memory, a missing memory_max metric, the KSM overcommit
    ratio, and the capacity-row committed-memory ledger -- pinning both
    sides of the boundary for the two strict-inequality checks and
    asserting the whole reason dict for every refusal, since that dict is
    what the sufficient_idle_memory audit event publishes.
    """

    def _baseline(self, **overrides):
        metrics = {
            'memory_available': 1000000,
            'memory_reserved_mb': 0,
            'memory_max': 1000000,
            'memory_total_instance_actual': 0,
        }
        metrics.update(overrides)
        return metrics

    def _call(self, inst, node, capacity, **metrics_overrides):
        self.mock_mariadb.set_node_metrics_same(self._baseline(**metrics_overrides))
        s = scheduler.Scheduler()
        log_ctx = s.log.with_fields({'instance': inst})
        return s._has_sufficient_ram(
            log_ctx, scheduler.PlacementShape.from_instance(inst), node,
            self._snapshot(s, capacity))

    def _call_shape(self, shape, node, capacity, booking=None,
                    **metrics_overrides):
        """The same call for a request with no instance row behind it."""
        self.mock_mariadb.set_node_metrics_same(
            self._baseline(**metrics_overrides))
        s = scheduler.Scheduler()
        log_ctx = s.log.with_fields({'instance': None})
        return s._has_sufficient_ram(
            log_ctx, shape, node, self._snapshot(s, capacity),
            booking=booking)

    def _booking(self, node, memory_mb=1024):
        """A hold row as best_fit_holds() hands one to the filter."""
        return {'uuid': 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
                'node_uuid': str(node), 'cpus': 1,
                'memory_mb': memory_mb, 'disk_gb': 0,
                'instance_uuid': ''}

    def _shape(self, memory_mb, placed_on=None):
        return scheduler.PlacementShape(
            cpus=1, memory_mb=memory_mb, disk_gb=0, affinity={},
            namespace='unittest', placed_on=placed_on)

    def _row(self, limit_memory_mb=1000000, used_memory_mb=0,
             held_memory_mb=0):
        return {'limit_memory_mb': limit_memory_mb,
                'used_memory_mb': used_memory_mb,
                'held_memory_mb': held_memory_mb}

    def test_unconsumed_booked_memory_counts_as_resident(self):
        # The one place in this filter where a ledger quantity enters a
        # measured figure. A booked instance's memory will be resident
        # the moment it boots and this check is what predicts the OOM
        # kills that put the overcommit ratio at 1.0, so the booking is
        # taken off the measured headroom: 2048 MB available with 1024
        # booked leaves 1024, which a 1536 MB request does not fit.
        node = self._node_uuid('node2')

        ok, reason = self._call_shape(
            self._shape(1536), node, {node: self._row(held_memory_mb=1024)},
            memory_available=2048)

        self.assertFalse(ok)
        self.assertEqual('insufficient memory', reason['reason'])
        self.assertEqual(1024, reason['available_mb'])
        self.assertEqual(1024, reason['held_memory_mb'])

        # The same measurement with nothing booked admits it, so the
        # booking is what refused.
        ok, _ = self._call_shape(
            self._shape(1536), node, {node: self._row()},
            memory_available=2048)
        self.assertTrue(ok)

    def test_a_consumed_holds_residue_is_not_counted_twice(self):
        # Consumption moves a hold's room from the held counter to the
        # used one and leaves only the residue booked, and this check
        # reads the counter rather than the hold's size. So a hold of
        # 1024 MB consumed by a 1024 MB instance charges the live check
        # nothing at all: the instance's memory is becoming resident
        # and the measurement is what accounts for it. Charging the
        # hold's full size here as well would refuse the request below.
        node = self._node_uuid('node2')
        consumed = {node: self._row(used_memory_mb=1024, held_memory_mb=0)}

        ok, reason = self._call_shape(
            self._shape(2048), node, consumed, memory_available=2048)

        self.assertTrue(ok)
        self.assertIsNone(reason)

        # And a hold only half consumed charges the live check its
        # residue and not its size: 1024 booked, 256 of it taken by an
        # instance, so 768 is still waiting to become resident.
        partly = {node: self._row(used_memory_mb=256, held_memory_mb=768)}
        ok, reason = self._call_shape(
            self._shape(2048), node, partly, memory_available=2048)
        self.assertFalse(ok)
        self.assertEqual(768, reason['held_memory_mb'])
        self.assertEqual(2048 - 768, reason['available_mb'])

    def test_booked_room_is_charged_against_the_committed_limit(self):
        # The ledger sub-check, which is the one the guard mirrors:
        # committed + held + request <= limit. 500 placed and 400 booked
        # of 1000 leaves 100, so a 200 MB request is refused where the
        # committed term alone would have fitted it.
        node = self._node_uuid('node2')
        capacity = {node: self._row(limit_memory_mb=1000,
                                    used_memory_mb=500, held_memory_mb=400)}

        ok, reason = self._call_shape(self._shape(200), node, capacity)

        self.assertFalse(ok)
        self.assertEqual('would exceed committed memory', reason['reason'])
        self.assertEqual(500, reason['committed_memory_mb'])
        self.assertEqual(400, reason['held_memory_mb'])

        ok, _ = self._call_shape(
            self._shape(200), node,
            {node: self._row(limit_memory_mb=1000, used_memory_mb=500)})
        self.assertTrue(ok)

    def test_a_reschedule_excuses_its_own_charge_and_not_the_holds(self):
        # As for cpus: the instance being replaced is already in
        # used_memory_mb and is not charged twice, while a booking
        # belongs to somebody else and stays charged.
        node = self._node_uuid('node2')
        capacity = {node: self._row(limit_memory_mb=1000,
                                    used_memory_mb=200, held_memory_mb=900)}

        ok, reason = self._call_shape(
            self._shape(200, placed_on=node), node, capacity)

        self.assertFalse(ok)
        self.assertEqual('would exceed committed memory', reason['reason'])
        self.assertEqual(0, reason['committed_memory_mb'])
        self.assertEqual(900, reason['held_memory_mb'])

    def test_a_node_with_no_capacity_row_is_charged_no_holds(self):
        # Both of this filter's new terms fall away with the row: the
        # live check subtracts nothing and the ledger check does not
        # run, because a node the reconciler has not sized is guarded by
        # nothing at admission either.
        node = self._node_uuid('node2')

        ok, reason = self._call_shape(
            self._shape(2048), node, {}, memory_available=2048)

        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_a_booking_defends_its_node_against_the_committed_limit(self):
        # Issue 5389, the ledger half. The guard's consuming clause
        # tests used + held <= limit and drops the request term, because
        # the room asked for is already sitting in held_memory_mb on the
        # very row being tested. A node booked exactly to its limit is
        # the normal state for such a create.
        node = self._node_uuid('node2')
        capacity = {node: self._row(limit_memory_mb=1000,
                                    used_memory_mb=500, held_memory_mb=500)}

        ok, reason = self._call_shape(self._shape(500), node, capacity)
        self.assertFalse(ok)
        self.assertEqual('would exceed committed memory', reason['reason'])

        ok, reason = self._call_shape(
            self._shape(500), node, capacity,
            booking=self._booking(node, memory_mb=500))
        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_a_booking_does_not_excuse_an_overbooked_row(self):
        # The clause still asserts that the node's existing commitments
        # fit inside its limits, so an overbooked row refuses a
        # consuming create too.
        node = self._node_uuid('node2')
        capacity = {node: self._row(limit_memory_mb=1000,
                                    used_memory_mb=600, held_memory_mb=500)}

        ok, reason = self._call_shape(
            self._shape(500), node, capacity,
            booking=self._booking(node, memory_mb=500))

        self.assertFalse(ok)
        self.assertEqual(0, reason['charged_memory_mb'])
        self.assertEqual(
            'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb', reason['hold'])

    def test_the_live_check_subtracts_other_bookings_and_not_its_own(self):
        # The live check is not the guard's arithmetic and a hold does
        # not promise live memory, so the request stays charged against
        # really available memory. What stops is subtracting this
        # holder's own booking *as well* -- the same room counted twice,
        # which refused the create on the node it had reserved whenever
        # live room sat between one and two times the request.
        #
        # 2048 MB available and 1536 of it booked for this create. An
        # unheld 1536 MB request sees 512 and is refused; exempt the
        # room this create is about to occupy and the whole 2048 is
        # available to it.
        node = self._node_uuid('node2')
        capacity = {node: self._row(held_memory_mb=1536)}

        ok, reason = self._call_shape(
            self._shape(1536), node, capacity, memory_available=2048)
        self.assertFalse(ok)
        self.assertEqual(512, reason['available_mb'])

        ok, reason = self._call_shape(
            self._shape(1536), node, capacity, memory_available=2048,
            booking=self._booking(node, memory_mb=1536))
        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_the_live_check_exempts_the_room_taken_and_not_the_residue(self):
        # The realizable relationship between a booking and the request
        # consuming it: get_consumable_claim_holds() answers only holds
        # the request fits *inside*, so a booking strictly larger than
        # the request is the ordinary case and an equal one the edge.
        # Admission moves exactly the request out of held_memory_mb, so
        # the rest of the booking stays booked and stays this check's
        # subject -- crediting the whole 8192 to a 2048 MB create would
        # hand it 6144 MB of room that is still spoken for.
        node = self._node_uuid('node2')
        capacity = {node: self._row(held_memory_mb=8192)}
        booking = self._booking(node, memory_mb=8192)

        ok, reason = self._call_shape(
            self._shape(2048), node, capacity, memory_available=8000,
            booking=booking)

        self.assertFalse(ok)
        self.assertEqual('insufficient memory', reason['reason'])
        # held minus the request, not held minus the booking.
        self.assertEqual(8192 - 2048, reason['other_held_memory_mb'])
        self.assertEqual(8000 - 6144, reason['available_mb'])

        # And the exemption is real rather than absent: the same request
        # with nothing booked for it sees the whole 8192 charged.
        ok, unheld = self._call_shape(
            self._shape(2048), node, capacity, memory_available=8000)
        self.assertFalse(ok)
        self.assertEqual(8000 - 8192, unheld['available_mb'])

    def test_the_live_check_still_charges_the_request(self):
        # A hold promises the ledger charges, not a node's live memory,
        # so a node which really has no room left still refuses a
        # consuming create -- and that refusal is the transient one the
        # holder's own bounded wait is for.
        node = self._node_uuid('node2')
        capacity = {node: self._row(held_memory_mb=1536)}

        ok, reason = self._call_shape(
            self._shape(1536), node, capacity, memory_available=1024,
            booking=self._booking(node, memory_mb=1536))

        self.assertFalse(ok)
        self.assertEqual('insufficient memory', reason['reason'])
        # The booking was fully exempted -- nothing else is booked here
        # -- and the node is refused anyway, on the measurement alone.
        self.assertEqual(0, reason['other_held_memory_mb'])
        self.assertEqual(1024, reason['available_mb'])

    def test_another_namespaces_booking_is_still_charged(self):
        # held_memory_mb is every booking on the node. Only this
        # create's own is exempted; the rest is future residency it has
        # to make way for exactly as an unheld create does.
        node = self._node_uuid('node2')
        capacity = {node: self._row(held_memory_mb=2048)}

        ok, reason = self._call_shape(
            self._shape(1024), node, capacity, memory_available=1536,
            booking=self._booking(node, memory_mb=1024))

        self.assertFalse(ok)
        self.assertEqual(2048, reason['held_memory_mb'])
        self.assertEqual(1024, reason['other_held_memory_mb'])
        self.assertEqual(512, reason['available_mb'])

    def test_the_other_held_floor_survives_a_drifted_counter(self):
        # held_memory_mb is a residue the reconciler recomputes, so it
        # can read below this booking's own size between passes. The
        # subtraction is floored rather than handing out negative room.
        node = self._node_uuid('node2')
        capacity = {node: self._row(held_memory_mb=256)}

        ok, reason = self._call_shape(
            self._shape(4096), node, capacity, memory_available=2048,
            booking=self._booking(node, memory_mb=4096))

        self.assertFalse(ok)
        self.assertEqual(0, reason['other_held_memory_mb'])
        self.assertEqual(2048, reason['available_mb'])

    def test_exactly_the_available_memory_is_sufficient(self):
        # available - memory == 0.0, not < 0.0, so landing exactly on the
        # available figure still admits.
        node = self._node_uuid('node2')
        fake_inst = self.mock_mariadb.create_instance('fake-inst', memory=1024)

        ok, reason = self._call(fake_inst, node, {}, memory_available=1024)

        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_one_mb_short_of_available_memory_is_refused(self):
        node = self._node_uuid('node2')
        fake_inst = self.mock_mariadb.create_instance('fake-inst', memory=1024)

        ok, reason = self._call(fake_inst, node, {}, memory_available=1023)

        self.assertFalse(ok)
        self.assertEqual({
            'reason': 'insufficient memory',
            'available_mb': 1023,
            'requested_memory_mb': 1024,
            'memory_reserved_mb': 0,
            'held_memory_mb': 0,
        }, reason)

    def test_missing_memory_max_is_refused(self):
        node = self._node_uuid('node2')
        fake_inst = self.mock_mariadb.create_instance('fake-inst', memory=512)

        ok, reason = self._call(fake_inst, node, {}, memory_max=0)

        self.assertFalse(ok)
        self.assertEqual({'reason': 'no memory_max in node metrics'}, reason)

    def test_exactly_at_the_ksm_overcommit_ratio_is_sufficient(self):
        # instance_memory / memory_max == RAM_OVERCOMMIT_RATIO (1.5)
        # exactly. Landing exactly on the configured ratio still admits,
        # because the check is strictly greater-than.
        node = self._node_uuid('node2')
        fake_inst = self.mock_mariadb.create_instance('fake-inst', memory=100)

        ok, reason = self._call(
            fake_inst, node, {}, memory_max=1000, memory_total_instance_actual=1400)

        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_one_mb_over_the_ksm_overcommit_ratio_is_refused(self):
        node = self._node_uuid('node2')
        fake_inst = self.mock_mariadb.create_instance('fake-inst', memory=100)

        ok, reason = self._call(
            fake_inst, node, {}, memory_max=1000, memory_total_instance_actual=1401)

        self.assertFalse(ok)
        self.assertEqual({
            'reason': 'KSM overcommit ratio exceeded',
            'instance_memory_mb': 1501,
            'memory_max_mb': 1000,
            'overcommit_ratio': fake_config.RAM_OVERCOMMIT_RATIO,
        }, reason)

    def test_exactly_at_the_committed_memory_limit_is_sufficient(self):
        # The capacity-row ledger check: committed (900) + requested
        # (100) == limit_memory_mb (1000) exactly still admits.
        node = self._node_uuid('node2')
        capacity = {node: {'limit_memory_mb': 1000, 'used_memory_mb': 900,
                           'held_memory_mb': 0}}
        fake_inst = self.mock_mariadb.create_instance('fake-inst', memory=100)

        ok, reason = self._call(fake_inst, node, capacity)

        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_one_mb_over_the_committed_memory_limit_is_refused(self):
        node = self._node_uuid('node2')
        capacity = {node: {'limit_memory_mb': 1000, 'used_memory_mb': 901,
                           'held_memory_mb': 0}}
        fake_inst = self.mock_mariadb.create_instance('fake-inst', memory=100)

        ok, reason = self._call(fake_inst, node, capacity)

        self.assertFalse(ok)
        self.assertEqual({
            'reason': 'would exceed committed memory',
            'committed_memory_mb': 901,
            'held_memory_mb': 0,
            'requested_memory_mb': 100,
            'limit_memory_mb': 1000,
        }, reason)

    def test_a_node_with_no_capacity_row_is_not_refused_on_a_missing_ledger(
            self):
        """A missing capacity row, for memory. The CPU predicate has this
        covered; RAM did not.

        Same figures as the refusal above -- a 100 MB request where a row
        recording 901 of 1000 MB committed would refuse -- but with no row
        at all. A node the reconciler has not sized is guarded by nothing
        and admission will let it through unguarded, so refusing it here
        would prune a candidate the cluster is willing to place on, for a
        ledger which does not exist. Only the measured checks above apply
        there, and the baseline satisfies them.

        This is the state the cluster CI capacity tests (test_nodes.py and
        test_saturation.py) deliberately skip on
        (``cpu_committed_row_present`` false), so without this case
        nothing covers it at any level.
        """
        node = self._node_uuid('node2')
        fake_inst = self.mock_mariadb.create_instance('fake-inst', memory=100)

        ok, reason = self._call(fake_inst, node, {})

        self.assertTrue(ok)
        self.assertIsNone(reason)


class HasSufficientDiskPredicateTestCase(SchedulerTestCase):
    """Unit coverage of _has_sufficient_disk(), the sufficient_free_disk
    stage predicate. Pins both sides of the disk_free_gb boundary and
    the reason dict shape published on refusal.
    """

    def _baseline(self, **overrides):
        metrics = {
            'disk_free_instances': 100 * GiB,
            'disk_reservation_gb': 0,
        }
        metrics.update(overrides)
        return metrics

    def _call(self, inst, node, **metrics_overrides):
        self.mock_mariadb.set_node_metrics_same(self._baseline(**metrics_overrides))
        s = scheduler.Scheduler()
        log_ctx = s.log.with_fields({'instance': inst})
        return s._has_sufficient_disk(
            log_ctx, scheduler.PlacementShape.from_instance(inst), node,
            self._snapshot(s))

    def test_exactly_the_free_disk_is_sufficient(self):
        # requested (100) > disk_free (100.0) is False at the boundary, so
        # a request exactly matching the published free disk still admits.
        node = self._node_uuid('node2')
        fake_inst = self.mock_mariadb.create_instance(
            'fake-inst', disk_spec=[{'base': 'cirros', 'size': 100}])

        ok, reason = self._call(fake_inst, node)

        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_one_gb_over_the_free_disk_is_refused(self):
        node = self._node_uuid('node2')
        fake_inst = self.mock_mariadb.create_instance(
            'fake-inst', disk_spec=[{'base': 'cirros', 'size': 101}])

        ok, reason = self._call(fake_inst, node)

        self.assertFalse(ok)
        self.assertEqual({
            'reason': 'insufficient disk',
            'requested_disk_gb': 101,
            'disk_free_gb': 100.0,
            'minimum_free_disk_gb': 0,
        }, reason)

    def test_this_stage_reads_no_disk_ledger_at_all(self):
        """The one dimension where the pre-filter and the guard differ.

        Neither placed nor booked disk reaches this stage: it is a
        filesystem measurement less the node's own reservation, and a
        node whose disk ledger is exhausted several times over still
        passes it. Pinned deliberately rather than left to be noticed,
        because adding a ledger term here would change the verdict of
        every create in the cluster on the stage that refuses most of
        them, and that is a decision for a measurement rather than for
        a change made while passing. The guard still refuses, and a
        guard denial walks to the next candidate.
        """
        node = self._node_uuid('node2')
        self.mock_mariadb.set_node_capacity(
            node, limit_disk_gb=10, used_disk_gb=10, held_disk_gb=100)
        fake_inst = self.mock_mariadb.create_instance(
            'fake-inst', disk_spec=[{'base': 'cirros', 'size': 50}])

        self.mock_mariadb.set_node_metrics_same(self._baseline())
        s = scheduler.Scheduler()
        capacity, _ = s._capacity_by_node()
        ok, reason = s._has_sufficient_disk(
            s.log, scheduler.PlacementShape.from_instance(fake_inst), node,
            scheduler.PlacementSnapshot(s.metrics, lambda: (capacity, False)))

        self.assertTrue(ok)
        self.assertIsNone(reason)


class HasIdleDiskBandwidthPredicateTestCase(SchedulerTestCase):
    """Unit coverage of _has_idle_disk_bandwidth(), the sufficient_idle_disk
    stage predicate.

    D25: this is the *only* coverage the predicate gets. DISK_BUSY_PER_SECOND_METRIC
    is a measured value the resources daemon republishes on a 60 second
    cadence, it is not carried in /admin/resources at all, so no functional
    test can force it or observe why it did or did not fire. Pins
    both sides of the 1200 ms/s threshold from both directions and the
    reason dict shape the sufficient_idle_disk audit event publishes.
    """

    def _call(self, inst, node, busy_time):
        self.mock_mariadb.set_node_metrics_same(
            {DISK_BUSY_PER_SECOND_METRIC: busy_time})
        s = scheduler.Scheduler()
        log_ctx = s.log.with_fields({'instance': inst})
        return s._has_idle_disk_bandwidth(
            log_ctx, scheduler.PlacementShape.from_instance(inst), node,
            self._snapshot(s))

    def test_exactly_1200ms_per_second_is_idle(self):
        # The comparison is strictly greater-than, so 1200 exactly is NOT
        # saturated.
        node = self._node_uuid('node2')
        fake_inst = self.mock_mariadb.create_instance('fake-inst')

        ok, reason = self._call(fake_inst, node, 1200)

        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_1201ms_per_second_is_saturated(self):
        # One unit over 1200 IS saturated.
        node = self._node_uuid('node2')
        fake_inst = self.mock_mariadb.create_instance('fake-inst')

        ok, reason = self._call(fake_inst, node, 1201)

        self.assertFalse(ok)
        self.assertEqual({
            'reason': 'disk bandwidth saturated',
            'busy_time_delta_per_second': 1201.0,
            'busy_time_threshold': 1200,
        }, reason)


class SchedulerStageAttributeTestCase(SchedulerTestCase):
    """The stage rides on the exception, not only in the message.

    The create path publishes the stage as a machine-readable field on
    its 507, so a client can decide whether to retry, and it must not
    have to parse the stage back out of the prose. The message assertions
    which surround these tests are equally load bearing in the other
    direction: the cluster CI suite's assertRefusedAtStage() matches on
    the wording, so the attribute is an addition and never a
    replacement.
    """

    def test_the_stage_defaults_to_empty(self):
        # An exception raised without a stage still has the attribute,
        # so a handler reads a field rather than probing for one. The
        # create path turns an empty stage into 'unknown' on its 507;
        # the placement query publishes it as it arrives, and
        # test_every_low_resource_raise_site_names_a_stage below is
        # what makes that safe.
        self.assertEqual('', exceptions.SchedulerException('boom').stage)
        self.assertEqual('', exceptions.LowResourceException('boom').stage)
        self.assertEqual(
            '', exceptions.AffinityConstraintUnsatisfiable('boom').stage)
        self.assertEqual(
            '', exceptions.CandidateNodeNotFoundException('boom').stage)

    def test_the_capacity_denial_subclass_still_constructs(self):
        # CapacityAdmissionDenied has its own __init__ which calls
        # super().__init__(failing_stage) positionally. Adding a keyword
        # argument to SchedulerException must leave that alone.
        denial = exceptions.CapacityAdmissionDenied(
            'node', [{'dimension': 'cpus', 'limit': 16.0, 'used': 16.0,
                      'requested': 1.0, 'exceeded': True}])
        self.assertEqual('node', denial.failing_stage)
        self.assertEqual('', denial.stage)
        self.assertEqual(
            'node capacity guard refused placement: cpus', str(denial))

    def test_every_filter_stage_carries_its_own_name(self):
        # _log_and_raise_on_error() is the single raise site for every
        # filter stage, so exercising it directly covers the stages the
        # tests above do not provoke as well as the ones they do.
        s = scheduler.Scheduler()
        for stage in ('pre_schedule', 'is_hypervisor', 'cpu_max_per_instance',
                      'sufficient_idle_cpu', 'sufficient_idle_memory',
                      'sufficient_free_disk', 'sufficient_idle_disk',
                      'queue_state'):
            with mock.patch('shakenfist.scheduler.add_event_multi'):
                exc = self.assertRaises(
                    exceptions.LowResourceException,
                    s._log_and_raise_on_error, [], stage, [])
            self.assertEqual(stage, exc.stage)
            self.assertEqual(
                f'No nodes remaining at scheduling stage {stage}', str(exc))

    def test_every_low_resource_raise_site_names_a_stage(self):
        """No LowResourceException may be raised without a stage.

        The placement query publishes the stage exactly as the refusal
        carried it, with nothing substituted for an empty one, because
        a label the API invented is a label that cannot appear on
        either side of the comparison a consumer makes between a
        prediction and a real refusal. That makes "every raiser passes
        one" a property of the code rather than a habit, so it is
        derived from the source here: a new raise site which forgets
        the stage fails this test instead of reaching a caller as an
        empty string.

        Two sites exist today. The filter stages all raise through
        _log_and_raise_on_error(), whose stage is its caller's and
        which test_every_scheduler_stage_is_classified() reads off the
        call sites; the redirect's capacity guard raises its own with
        CAPACITY_GUARD_STAGE. Neither passes a literal here, so what is
        asserted is that a stage is passed at all and that it is not
        the empty one.
        """
        root = os.path.dirname(os.path.abspath(scheduler.__file__))
        wanted = {'LowResourceException', 'AffinityConstraintUnsatisfiable'}

        found = collections.Counter()
        for path, _, names in os.walk(root):
            if os.path.sep + 'tests' in path:
                continue
            for name in sorted(names):
                if not name.endswith('.py'):
                    continue
                full = os.path.join(path, name)
                tree = ast.parse(open(full).read(), filename=full)
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Raise):
                        continue
                    call = node.exc
                    if not isinstance(call, ast.Call):
                        continue
                    func = call.func
                    # Raised bare, qualified with the module, or -- as
                    # the single stage helper does -- through a class
                    # handed in by the caller.
                    if isinstance(func, ast.Attribute):
                        raised = func.attr
                    elif isinstance(func, ast.Name):
                        raised = func.id
                    else:
                        continue
                    if raised not in wanted and raised != 'exception_class':
                        continue

                    where = '%s:%d' % (
                        os.path.relpath(full, root), node.lineno)
                    found[os.path.relpath(full, root)] += 1

                    stage = [kw for kw in call.keywords if kw.arg == 'stage']
                    self.assertEqual(
                        1, len(stage),
                        '%s raises a low resource refusal without a stage. '
                        'The placement query publishes the stage as it '
                        'arrives, so an absent one reaches a caller as an '
                        'empty label rather than as a filter name' % where)
                    value = stage[0].value
                    if isinstance(value, ast.Constant):
                        self.assertTrue(
                            value.value,
                            '%s passes an empty stage' % where)

        # The vacuity floor: a walk which silently stopped matching
        # would otherwise pass by examining nothing.
        #
        # Which files raise, and how many times each -- not which
        # lines. A line number moves whenever somebody edits a comment
        # above it, and a check which cries wolf for that teaches the
        # next reader to update the expected value without reading the
        # raise site, which is the one thing this test is asking them
        # to do. Adding or removing a raiser still fails here.
        self.assertEqual(
            {'operations/node_inst_netdesc_op.py': 1, 'scheduler.py': 1},
            dict(found),
            'the set of low resource raise sites changed; read each one '
            'and check it still names a stage before updating this')

    def test_the_affinity_subclass_is_given_its_stage_too(self):
        # The affinity stage raises a different class, passed in by the
        # caller, and it must be constructed with the stage as well.
        s = scheduler.Scheduler()
        with mock.patch('shakenfist.scheduler.add_event_multi'):
            exc = self.assertRaises(
                exceptions.AffinityConstraintUnsatisfiable,
                s._log_and_raise_on_error, [], 'affinity_constraints', [],
                exception_class=exceptions.AffinityConstraintUnsatisfiable,
                detail='requires tag nonexistent')
        self.assertEqual('affinity_constraints', exc.stage)
        self.assertEqual(
            'No nodes remaining at scheduling stage affinity_constraints: '
            'requires tag nonexistent', str(exc))


class DroppedStageMapTestCase(SchedulerTestCase):
    """Where each node left the candidate set, as the walk reports it.

    The stage reached the event log alone, so a caller holding a
    shortened candidate list could only guess why a particular node was
    missing from it -- and a refusal which guesses names a reason the
    caller then acts on. The walk returns the stage beside the
    survivors instead.
    """

    # Four nodes leave at four different stages here, and the three
    # which survive are what makes the ordering claim worth asserting.
    NODE_COUNT = 7

    def _fixture(self):
        """A cluster which drops one node at each of four stages."""
        self.mock_mariadb.set_node_metrics_same()

        # node1_net carries no hypervisor role, so it leaves at the
        # first stage which reads a metric at all.

        # A per-instance vCPU ceiling below the request.
        self.mock_mariadb.update_node_metrics(
            'node2', {'cpu_max_per_instance': 0})

        # Less memory free than the node's own reservation, so nothing
        # fits however small it is.
        self.mock_mariadb.update_node_metrics(
            'node3', {'memory_available': 1000})

        # A queue nobody is keeping up with.
        self.mock_mariadb.update_node_metrics(
            'node4',
            {'node_queue_waiting': scheduler.UNREASONABLE_QUEUE_LENGTH + 1})

        # The survivors, each in a ranking band of its own, so the order
        # asserted below is the bucketing's and not a draw's.
        for node, load in (('node5', 0.5), ('node6', 3.0), ('node7', 5.0)):
            self.mock_mariadb.update_node_metrics(
                node,
                {'cpu_max': 12, 'cpu_schedulable': 8, 'cpu_load_1': load})

    def test_the_candidates_and_their_order_are_what_they_were(self):
        # The whole point of returning the map is that nothing else
        # changes: which nodes survive and the order they are offered in
        # are a decision every create takes, and a mistake there
        # mis-places instances rather than mis-reporting one refusal.
        # Asserted over twenty seeds, so a list which had become a draw
        # would be caught rather than passing on the one seed that
        # happened to agree.
        self._fixture()
        fake_inst = self.mock_mariadb.create_instance('fake-inst')

        for seed in range(20):
            random.seed(seed)
            result = scheduler.Scheduler().find_candidates(fake_inst)
            self.assertEqual(
                [self._node_uuid(n) for n in ('node5', 'node6', 'node7')],
                result.candidates, 'seed %d' % seed)

    def test_each_dropped_node_records_the_stage_it_left_at(self):
        self._fixture()
        fake_inst = self.mock_mariadb.create_instance('fake-inst')

        random.seed(42)
        result = scheduler.Scheduler().find_candidates(fake_inst)

        self.assertEqual(
            {self._node_uuid('node1_net'): 'is_hypervisor',
             self._node_uuid('node2'): 'cpu_max_per_instance',
             self._node_uuid('node3'): 'sufficient_idle_memory',
             self._node_uuid('node4'): 'queue_state'},
            result.dropped_at)

    def test_a_node_the_affinity_tier_kept_is_not_reported_dropped(self):
        # Load shedding runs before the winning affinity tier is chosen,
        # and that choice falls back to the whole tier when shedding
        # emptied it -- so a node a stage dropped can be offered to the
        # caller after all. The map must not then call it dropped, or it
        # contradicts the list it travels with.
        #
        # The other five hypervisors are gone from the list too, set
        # aside by that tier choice rather than by a stage, and they
        # carry no entry: a node absent from both is a node no stage
        # refused.
        self.mock_mariadb.set_node_metrics_same()
        self.mock_mariadb.create_instance(
            'neighbour', place_on_node='node2', metadata={'tags': ['web']})
        self.mock_mariadb.update_node_metrics(
            'node2',
            {'node_queue_waiting': scheduler.UNREASONABLE_QUEUE_LENGTH + 1})
        inst = self.mock_mariadb.create_instance(
            'fake-inst', metadata={'affinity': {'prefer_with_tag': ['web']}})

        random.seed(42)
        result = scheduler.Scheduler().find_candidates(inst)

        self.assertEqual([self._node_uuid('node2')], result.candidates)
        self.assertEqual(
            {self._node_uuid('node1_net'): 'is_hypervisor'},
            result.dropped_at)

    def test_each_shape_carries_its_own_map(self):
        # The map rides inside each shape's own result because the
        # stages are walked once per shape: a node the small shape fits
        # is a node the large one does not, so one map for the whole
        # call would have to be wrong for one of them.
        self.mock_mariadb.set_node_metrics_same()
        self.mock_mariadb.update_node_metrics(
            'node2', {'cpu_max_per_instance': 2})

        small = scheduler.PlacementShape(
            cpus=1, memory_mb=1024, disk_gb=10, affinity={},
            namespace='unittest')
        large = small._replace(cpus=4)

        random.seed(42)
        assignment = scheduler.Scheduler().find_candidates_for_shapes(
            [small, large])

        node2 = self._node_uuid('node2')
        self.assertIn(node2, assignment[0].candidates)
        self.assertNotIn(node2, assignment[0].dropped_at)
        self.assertNotIn(node2, assignment[1].candidates)
        self.assertEqual(
            'cpu_max_per_instance', assignment[1].dropped_at[node2])

    def test_the_first_stage_to_drop_a_node_is_the_one_recorded(self):
        # Asserted against the accumulator rather than through a walk,
        # because no walk can reach it: a stage removes a node from the
        # candidate set as it drops it and builds its own dropped dict
        # from what is left, so no stage is ever offered a node an
        # earlier one already took. That is what makes first-drop-wins a
        # rule written at the accumulator rather than one relied upon by
        # the stages -- and a rule nothing asserts is a rule a change to
        # the stage ordering can quietly invert, publishing the last
        # reason a node was refused for as the reason a caller acts on.
        s = scheduler.Scheduler()
        dropped_at = {}
        with mock.patch('shakenfist.scheduler.add_event_multi'):
            s._log_and_raise_on_error(
                [], 'sufficient_idle_memory', ['survivor'],
                dropped={'a': {'reason': 'first'}}, dropped_at=dropped_at)
            s._log_and_raise_on_error(
                [], 'queue_state', ['survivor'],
                dropped={'a': {'reason': 'second'}}, dropped_at=dropped_at)

        self.assertEqual({'a': 'sufficient_idle_memory'}, dropped_at)


class PlacementShapeDiskSumTestCase(SchedulerTestCase):
    """The shape's disk sum is the ledger's disk sum.

    PlacementShape.from_instance() feeds the capacity filters and
    Instance._capacity_claim feeds the counters those filters are meant
    to predict, so the two must answer "how many gigabytes does this
    disk claim" identically for every disk_spec, not merely for the
    integral sizes the API currently lets through. The factory used to
    sum with int(), which truncates, so a fractional size was filtered
    low and charged high.
    """

    def _claimed_gb(self, inst):
        """What the capacity ledger will charge for this instance."""
        return inst._capacity_claim[2]

    def test_a_fractional_disk_size_rounds_as_the_ledger_does(self):
        # 10.5 is the interesting case: half away from zero gives 11,
        # truncation gives 10 and banker's rounding gives 10, so this
        # one value separates all three implementations.
        inst = self.mock_mariadb.create_instance(
            'fractional-inst', disk_spec=[{'base': 'cirros', 'size': 10.5}])

        shape = scheduler.PlacementShape.from_instance(inst)

        self.assertEqual(11, shape.disk_gb)
        self.assertEqual(self._claimed_gb(inst), shape.disk_gb)

    def test_a_fractional_disk_size_below_the_half_rounds_down(self):
        inst = self.mock_mariadb.create_instance(
            'fractional-inst', disk_spec=[{'base': 'cirros', 'size': 10.4}])

        shape = scheduler.PlacementShape.from_instance(inst)

        self.assertEqual(10, shape.disk_gb)
        self.assertEqual(self._claimed_gb(inst), shape.disk_gb)

    def test_a_fractional_numeric_string_rounds_too(self):
        # The create API accepts a numeric string for an integer body
        # field, so a size can arrive as text and still be fractional.
        inst = self.mock_mariadb.create_instance(
            'stringy-disk-inst', disk_spec=[{'base': 'cirros', 'size': '8.7'}])

        shape = scheduler.PlacementShape.from_instance(inst)

        self.assertEqual(9, shape.disk_gb)
        self.assertEqual(self._claimed_gb(inst), shape.disk_gb)

    def test_a_sizeless_disk_contributes_nothing(self):
        # A disk which is exactly the size of its base image -- a CD ROM,
        # say -- carries no size at all, and a null size is the same
        # claim. Neither is an error, and neither adds to the sum.
        inst = self.mock_mariadb.create_instance(
            'cdrom-inst', disk_spec=[
                {'base': 'cirros', 'size': 10},
                {'base': 'cirros-cdrom', 'type': 'cdrom'},
                {'base': 'other', 'size': None}])

        shape = scheduler.PlacementShape.from_instance(inst)

        self.assertEqual(10, shape.disk_gb)
        self.assertEqual(self._claimed_gb(inst), shape.disk_gb)

    def test_an_integral_size_is_unchanged(self):
        # The sizes every current write path produces are integers, so
        # the common case has to be exactly what it was before.
        inst = self.mock_mariadb.create_instance('fake-inst')

        shape = scheduler.PlacementShape.from_instance(inst)

        self.assertEqual(21, shape.disk_gb)
        self.assertEqual(self._claimed_gb(inst), shape.disk_gb)

    def test_an_unreadable_disk_size_still_fails_the_decision(self):
        # The ledger counts a size it cannot read as zero, because it
        # recomputes from rows which already exist and must not stop.
        # A request is different: this factory read the size with int()
        # and raised, which is the only thing stopping a create with a
        # garbage size from being admitted free and then erroring on a
        # hypervisor minutes later. The delegation keeps that by asking
        # the helper strictly, so API_VALIDATION_MODE=warn answers
        # exactly what it answered before.
        inst = self.mock_mariadb.create_instance(
            'garbage-inst', disk_spec=[{'base': 'cirros', 'size': 'banana'}])

        self.assertRaises(
            ValueError, scheduler.PlacementShape.from_instance, inst)

    def test_the_free_disk_filter_sees_the_rounded_request(self):
        # The point of the agreement: a request the ledger will charge 11
        # GB for is refused by a node with 10 GB free, where the
        # truncated sum admitted it as a 10 GB request and then charged
        # 11 against the node it was placed on.
        self.mock_mariadb.set_node_metrics_same({
            'disk_free_instances': 10 * GiB,
            'disk_reservation_gb': 0,
        })
        inst = self.mock_mariadb.create_instance(
            'fractional-inst', disk_spec=[{'base': 'cirros', 'size': 10.5}])

        s = scheduler.Scheduler()
        ok, reason = s._has_sufficient_disk(
            s.log, scheduler.PlacementShape.from_instance(inst),
            self._node_uuid('node2'), self._snapshot(s))

        self.assertFalse(ok)
        self.assertEqual(11, reason['requested_disk_gb'])


class MultisetPlacementTestCase(SchedulerTestCase):
    """Placing a set of requested shapes, all or nothing.

    Every assertion here is about a candidate *set*, a load bucket, an
    exception class and stage, or a sequence of audit events. The
    candidate list ends in a weighted random shuffle, so two calls with
    identical inputs legitimately return the same nodes in a different
    order and a test which pinned that order would pass today and flake
    later.
    """

    def _baseline(self, **overrides):
        # Four schedulable threads and the fake config's overcommit ratio
        # of 16 cap each node at 64 vCPUs, and 32 GB of measured memory
        # with nothing reserved leaves room for several shapes. Disk is
        # deliberately roomy: the tests which care about disk say so.
        metrics = {
            'cpu_max_per_instance': 16,
            'cpu_max': 4,
            'cpu_schedulable': 4,
            'cpu_total_instance_vcpus': 0,
            'cpu_load_1': 0,
            'memory_available': 32768,
            'memory_reserved_mb': 0,
            'memory_max': 65536,
            'memory_total_instance_actual': 0,
            'disk_free_instances': 1000 * GiB,
            'disk_reservation_gb': 0,
        }
        metrics.update(overrides)
        return metrics

    def _shape(self, cpus=1, memory_mb=1024, disk_gb=0, affinity=None,
               placed_on=None):
        """A requested shape with no instance behind it.

        Which is the point of the type: nothing here has a row, a uuid
        or a placement, and the pipeline still evaluates it.
        """
        return scheduler.PlacementShape(
            cpus=cpus, memory_mb=memory_mb, disk_gb=disk_gb,
            affinity=affinity or {}, namespace='unittest',
            placed_on=placed_on)

    def _targets(self):
        """Somewhere for the decision's audit events to be addressed."""
        return [('node', self._node_uuid('node2'))]

    def _seed_memory_ledger(self, limit_memory_mb):
        for node in ('node2', 'node3', 'node4'):
            self.mock_mariadb.set_node_capacity(
                self._node_uuid(node), limit_cpus=64,
                limit_memory_mb=limit_memory_mb)

    def test_a_set_which_fits_places_every_shape(self):
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        assignment = scheduler.Scheduler().find_candidates_for_shapes(
            [self._shape(), self._shape()])

        self.assertEqual([0, 1], list(assignment.keys()))
        for index in (0, 1):
            self.assertSetEqual(
                self._all_hypervisor_uuids(), set(assignment[index].candidates),
                'shape %d' % index)

    def test_the_committed_ledger_charge_excludes_a_set_mates_node(self):
        # Each node's ledger has room for exactly one of these shapes,
        # and every node measures as having room for both. Only the
        # committed charge can take the first shape's node away from the
        # second, so this fails if the charge misses the counters.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self._seed_memory_ledger(8192)

        assignment = scheduler.Scheduler().find_candidates_for_shapes(
            [self._shape(memory_mb=8192), self._shape(memory_mb=8192)])

        taken = assignment[0].candidates[0]
        self.assertSetEqual(
            self._all_hypervisor_uuids() - {taken}, set(assignment[1].candidates))

    def test_the_measured_charge_excludes_a_set_mates_node(self):
        # No node has a capacity row here, so the committed counters say
        # nothing at all and the measurement is the whole story: each
        # node measures room for exactly one of these shapes. This is
        # the mirror of the test above, and it fails if the charge
        # reaches the counters but not the measurements -- which is the
        # mistake that would let a whole set pass the live checks against
        # one unchanged snapshot.
        self.mock_mariadb.set_node_metrics_same(
            self._baseline(memory_available=8192))

        assignment = scheduler.Scheduler().find_candidates_for_shapes(
            [self._shape(memory_mb=8192), self._shape(memory_mb=8192)])

        taken = assignment[0].candidates[0]
        self.assertSetEqual(
            self._all_hypervisor_uuids() - {taken}, set(assignment[1].candidates))

    def test_the_committed_cpu_charge_excludes_a_set_mates_node(self):
        # The CPU mirror of the committed memory test above, because
        # used_cpus is the other half of the committed charge and was
        # otherwise only ever asserted directly on the snapshot. Each
        # node's ledger already carries four vCPUs which nothing has
        # measured, so the committed figure stays ahead of the
        # measurement for the whole call: the first shape takes its
        # node's ledger to eight of the eleven it is allowed, and only
        # the committed charge can take that node away from the second
        # shape. Removing the measured charge instead leaves this
        # outcome unchanged, which is what makes this the CPU half.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        for node in ('node2', 'node3', 'node4'):
            self.mock_mariadb.set_node_capacity(
                self._node_uuid(node), limit_cpus=11,
                limit_memory_mb=65536, used_cpus=4)

        assignment = scheduler.Scheduler().find_candidates_for_shapes(
            [self._shape(cpus=4), self._shape(cpus=4)])

        taken = assignment[0].candidates[0]
        self.assertSetEqual(
            self._all_hypervisor_uuids() - {taken}, set(assignment[1].candidates))

    def test_a_set_bigger_than_any_one_node_still_fits_the_cluster(self):
        # Three shapes, three nodes, and room for exactly one shape on
        # each: the set fits only if it is spread, which is what
        # charging each shape before ranking the next one produces.
        self.mock_mariadb.set_node_metrics_same(
            self._baseline(memory_available=8192))

        assignment = scheduler.Scheduler().find_candidates_for_shapes(
            [self._shape(memory_mb=8192)] * 3)

        self.assertSetEqual(
            self._all_hypervisor_uuids(),
            {assignment[index].candidates[0] for index in (0, 1, 2)})

    def test_a_set_bigger_than_the_cluster_raises_rather_than_part_placing(self):
        # One shape more than the cluster can hold. The whole call fails
        # with the stage and the exception class a single request of the
        # fourth shape would have failed with, and the caller is given no
        # assignment at all rather than three quarters of one.
        self.mock_mariadb.set_node_metrics_same(
            self._baseline(memory_available=8192))
        s = scheduler.Scheduler()

        exc = self.assertRaises(
            exceptions.LowResourceException,
            s.find_candidates_for_shapes, [self._shape(memory_mb=8192)] * 4)

        self.assertEqual('sufficient_idle_memory', exc.stage)
        self.assertEqual(
            'No nodes remaining at scheduling stage sufficient_idle_memory',
            str(exc))
        # The fourth shape of four is the one that ran out, and the
        # refusal says so: a caller told only the stage knows that
        # something did not fit and not what.
        self.assertEqual(3, exc.shape)

    def _metadata_reads(self, affinity, neighbours=3, shapes=2, foreign=0):
        """Count the metadata reads one multiset decision performs.

        Instance.tags is a metadata read and nothing caches it, so each
        access is a database round trip. Counting them is the only way
        to assert this: a timing assertion on a read this small would
        flake and would not say what regressed.

        ``foreign`` places that many tagged instances belonging to
        another namespace on the same node. They are nobody's
        neighbours, so anything a decision reads about them is
        something it cannot use.
        """
        for j in range(neighbours):
            self.mock_mariadb.create_instance(
                'neighbour-%d' % j, place_on_node='node2',
                metadata={'tags': ['web']})
        for j in range(foreign):
            self.mock_mariadb.create_instance(
                'stranger-%d' % j, place_on_node='node2',
                namespace='somebody-else', metadata={'tags': ['web']})

        requested = [self._shape(affinity=affinity) for _ in range(shapes)]

        real = baseobject.mariadb.get_object_metadata
        reads = []

        def counting(*args, **kwargs):
            reads.append(args)
            return real(*args, **kwargs)

        with mock.patch.object(
                baseobject.mariadb, 'get_object_metadata', counting):
            scheduler.Scheduler().find_candidates_for_shapes(requested)

        return reads

    def test_a_neighbours_tags_are_read_once_per_scoring_visit(self):
        """The scorer reads each neighbour's tags once, not once per tag.

        Only node2 carries neighbours, so it is the only node whose
        instances are ever read: the empty nodes score zero and are
        dropped from the preferred bucket. Each of the two shapes is
        scored against it once, and each of its three neighbours is
        read twice per visit -- once by the neighbour-skip predicate,
        which owns that read and is deliberately left alone, and once
        by the scorer, which hands the same value to both preferred-tag
        loops and to the audit payload. 2 shapes x 3 neighbours x 2
        reads = 12.

        The exact number is asserted rather than a ceiling, because a
        ceiling loose enough to be comfortable is loose enough to
        absorb a repeat read somebody reintroduces.
        """
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        reads = self._metadata_reads({
            'prefer_with_tag': ['web', 'db'],
            'prefer_without_tag': ['batch']})

        self.assertEqual(12, len(reads))
        # Three rows, read four times each across the decision. The
        # rows are what makes the count above a statement about repeat
        # reads rather than about how much there was to read.
        self.assertEqual(3, len(set(reads)))

    def test_scoring_a_neighbour_costs_the_same_whatever_tags_are_asked(self):
        """The read count does not grow with the specification.

        Each preferred-tag loop used to read the neighbour's tags once
        per tag it was given, so asking about more tags cost more round
        trips for no more information. This is the assertion that
        catches that specifically: the same cluster, scored against a
        specification naming seven tags instead of three, must perform
        exactly the same reads.
        """
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        reads = self._metadata_reads({
            'prefer_with_tag': ['web', 'db', 'cache', 'batch', 'spare'],
            'prefer_without_tag': ['batch', 'other']})

        self.assertEqual(12, len(reads))

    def test_another_namespaces_instances_are_never_read(self):
        """A foreign instance costs nothing to skip.

        The neighbour-skip predicate tests the namespace before it
        reads the tags, because the namespace is a field of the row it
        already holds and the tags are a database round trip. A
        foreign instance is skipped whatever its tags say, so reading
        them is work whose result cannot change the answer -- and on a
        shared cluster most of the instances on any node belong to
        somebody else, which makes it most of the work.

        Four strangers on the same node as the three real neighbours,
        and the count is the three neighbours' alone: 2 shapes x 3
        neighbours x 2 reads = 12, the same number the test above
        measures without them. The strangers are *tagged*, so a
        predicate which read tags first would read all four of them
        once per visit and come to 20.
        """
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        reads = self._metadata_reads(
            {'prefer_with_tag': ['web']}, foreign=4)

        self.assertEqual(12, len(reads))
        # And the rows read are the neighbours', not the strangers'.
        self.assertEqual(3, len(set(reads)))

    def test_the_hard_filter_never_reads_another_namespaces_instances(self):
        """The hard affinity filter skips strangers without reading them.

        The filter calls the same neighbour-skip predicate as the scorer
        and then reads the tags of every instance it did not skip, so it
        saves the same reads. It is reached by a different branch, and a
        predicate restated or reordered inside only one caller would not
        be caught by the scorer's test above. The strangers are tagged
        with the required tag, so a filter that read them would also
        find what it was looking for in them; only the three
        neighbours' rows may be read.
        """
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        reads = self._metadata_reads(
            {'require_with_tag': ['web']}, foreign=4)

        self.assertNotEqual([], reads)
        self.assertEqual(3, len(set(reads)))

    def test_a_refusal_names_the_shape_in_the_callers_own_order(self):
        # The set is walked largest first, so the shape which runs out
        # here is the second one the caller listed -- the only one too
        # large for any node -- and it is neither the first shape nor
        # the last. An index counting the shapes already placed, or
        # counting in the walk's own order, would be wrong in both
        # directions, and a caller cannot map either back onto the list
        # it sent.
        self.mock_mariadb.set_node_metrics_same(
            self._baseline(memory_available=8192))
        s = scheduler.Scheduler()

        exc = self.assertRaises(
            exceptions.LowResourceException, s.find_candidates_for_shapes,
            [self._shape(memory_mb=1024), self._shape(memory_mb=65536),
             self._shape(memory_mb=1024)])

        self.assertEqual('sufficient_idle_memory', exc.stage)
        self.assertEqual(1, exc.shape)

    def test_a_hard_affinity_refusal_names_its_shape_too(self):
        # The other exception class the walk raises carries the index
        # on the same field, so a caller reads one place whatever
        # refused. The second shape is the one with the constraint.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        s = scheduler.Scheduler()

        exc = self.assertRaises(
            exceptions.AffinityConstraintUnsatisfiable,
            s.find_candidates_for_shapes,
            [self._shape(),
             self._shape(affinity={'require_with_tag': ['database']})])

        self.assertEqual('affinity_constraints', exc.stage)
        self.assertEqual(1, exc.shape)

    def test_a_single_shape_refusal_names_shape_zero(self):
        # The one-shape caller is a set of one, so the field is present
        # and is 0 rather than absent. A caller which reads it does not
        # have to special case the single request path.
        self.mock_mariadb.set_node_metrics_same(
            self._baseline(memory_available=1024))
        s = scheduler.Scheduler()

        exc = self.assertRaises(
            exceptions.LowResourceException, s.find_candidates_for_shapes,
            [self._shape(memory_mb=65536)])

        self.assertEqual(0, exc.shape)

    def test_a_refusal_outside_the_walk_names_no_shape(self):
        # The field defaults to None, so a refusal raised by something
        # which was not walking a set member -- the capacity guard, for
        # one -- does not claim to name a shape. A default of 0 would
        # have every such refusal pointing at the first one.
        self.assertIsNone(exceptions.LowResourceException('nope').shape)
        self.assertIsNone(
            exceptions.LowResourceException('nope', stage='whatever').shape)

    def test_a_refusal_which_already_names_a_shape_is_left_alone(self):
        # The set loop attaches the index only when the refusal does not
        # already carry one, so a refusal raised one day closer to the
        # shape it was walking stays authoritative. Nothing raises an
        # already-attributed refusal today, which is exactly why the
        # guard needs a test: a documented property with nothing
        # exercising it is one that quietly stops being true.
        #
        # The index handed over is deliberately not a valid index into
        # this set, so the loop agreeing with it cannot be mistaken for
        # the loop leaving it alone.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        s = scheduler.Scheduler()

        def already_attributed(*args, **kwargs):
            raise exceptions.LowResourceException(
                'No nodes remaining at scheduling stage sufficient_idle_cpu',
                stage='sufficient_idle_cpu', shape=7)

        with mock.patch.object(s, '_find_candidates_for_shape',
                               side_effect=already_attributed):
            exc = self.assertRaises(
                exceptions.LowResourceException,
                s.find_candidates_for_shapes,
                [self._shape(), self._shape()])

        self.assertEqual(
            7, exc.shape,
            'the set loop overwrote a shape index the refusal already '
            'carried')
        self.assertEqual('sufficient_idle_cpu', exc.stage)

    def test_a_disk_charge_is_debited_in_bytes(self):
        # disk_free_instances is published in bytes and a shape's disk is
        # denominated in GB, so the debit is scaled. Charging the raw GB
        # figure against the bytes one would debit a seventieth of a
        # millionth of what was asked for.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        node = self._node_uuid('node2')
        s = scheduler.Scheduler()
        snapshot = scheduler.PlacementSnapshot(s.metrics, lambda: ({}, False))

        snapshot.charge(self._shape(disk_gb=7), node)

        self.assertEqual(
            1000 * GiB - 7 * GiB,
            snapshot.node_metrics(node)['disk_free_instances'])

    def test_a_disk_charge_excludes_a_set_mates_node(self):
        # The end of the same arithmetic. Each node publishes 100 GB of
        # free disk, which hosts one of these shapes but not two, so the
        # second shape can only be placed elsewhere. The margin is
        # deliberately wide rather than exact: a debit of 60 *bytes*
        # against a bytes figure also moves a node off an exact
        # boundary, so a boundary fixture would refuse the node whether
        # the units were right or wrong and would distinguish nothing.
        self.mock_mariadb.set_node_metrics_same(
            self._baseline(disk_free_instances=100 * GiB))

        assignment = scheduler.Scheduler().find_candidates_for_shapes(
            [self._shape(disk_gb=60), self._shape(disk_gb=60)])

        taken = assignment[0].candidates[0]
        self.assertSetEqual(
            self._all_hypervisor_uuids() - {taken}, set(assignment[1].candidates))

    def test_a_node_with_no_capacity_row_is_charged_on_measurement_only(self):
        # A node the reconciler has not sized is unguarded at admission,
        # so a charge must not invent a ledger for it -- a zeroed row
        # would read as a node with no headroom at all. It is still
        # charged on the measurement, which is all a filter has to go on
        # there.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        unsized = self._node_uuid('node2')
        sized = self._node_uuid('node3')
        self.mock_mariadb.set_node_capacity(
            sized, limit_cpus=64, limit_memory_mb=65536)
        s = scheduler.Scheduler()
        capacity, _ = s._capacity_by_node()
        snapshot = scheduler.PlacementSnapshot(
            s.metrics, lambda: (capacity, False))

        snapshot.charge(self._shape(cpus=2, memory_mb=4096), unsized)
        snapshot.charge(self._shape(cpus=2, memory_mb=4096), sized)

        self.assertIsNone(snapshot.capacity_row(unsized))
        self.assertEqual(
            32768 - 4096, snapshot.node_metrics(unsized)['memory_available'])
        self.assertEqual(
            2, snapshot.node_metrics(unsized)['cpu_total_instance_vcpus'])
        self.assertEqual(2, snapshot.capacity_row(sized)['used_cpus'])
        self.assertEqual(
            4096, snapshot.capacity_row(sized)['used_memory_mb'])

    def test_an_unguarded_node_still_refuses_a_second_shape_it_cannot_measure(
            self):
        # The same node end to end, and the only candidate offered: it
        # has no capacity row, it measures room for one shape, and the
        # second shape is refused on the measured ledger the charge
        # moved.
        self.mock_mariadb.set_node_metrics_same(
            self._baseline(memory_available=8192))
        node = self._node_uuid('node2')
        s = scheduler.Scheduler()

        exc = self.assertRaises(
            exceptions.LowResourceException, s.find_candidates_for_shapes,
            [self._shape(memory_mb=8192)] * 2, candidates=[node])

        self.assertEqual('sufficient_idle_memory', exc.stage)

    def test_charging_leaves_the_scheduler_and_the_counters_untouched(self):
        # The charges are a per-call overlay. The Scheduler outlives the
        # decision and other decisions read the same metrics dicts, so
        # charging either account in place would make one request's
        # tentative arithmetic permanent for every request after it.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self._seed_memory_ledger(65536)
        s = scheduler.Scheduler()
        metrics_before = {node: dict(figures)
                          for node, figures in s.metrics.items()}
        ledger_before = {node: dict(row) for node, row
                         in self.mock_mariadb.node_capacity.items()}

        s.find_candidates_for_shapes(
            [self._shape(cpus=2, memory_mb=4096, disk_gb=11)] * 2)

        self.assertEqual(metrics_before, s.metrics)
        self.assertEqual(ledger_before, self.mock_mariadb.node_capacity)

    def test_a_forced_candidate_list_is_not_consumed_by_the_first_shape(self):
        # Every shape in a set starts from the whole of the caller's
        # forced list, and the caller's own list is still intact
        # afterwards.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        forced = [self._node_uuid('node2'), self._node_uuid('node3')]

        assignment = scheduler.Scheduler().find_candidates_for_shapes(
            [self._shape(), self._shape()], candidates=list(forced))

        self.assertSetEqual(set(forced), set(assignment[0].candidates))
        self.assertSetEqual(set(forced), set(assignment[1].candidates))

    def test_a_charge_reranks_the_node_it_was_charged_to(self):
        # Each shape is ranked against the charges applied so far, not
        # packed onto whichever node ranked best at the start. Half of
        # this node's ledger goes to the first shape, which puts it a
        # band behind its siblings for the second -- still a candidate,
        # because it can host the shape, but no longer in the winning
        # tier. A band is a third of a pressure's full point, so half a
        # memory limit is band 1 (issue 5116).
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        self._seed_memory_ledger(16384)

        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            assignment = scheduler.Scheduler().find_candidates_for_shapes(
                [self._shape(memory_mb=8192)] * 2,
                related_objects=self._targets())

        taken = assignment[0].candidates[0]
        self.assertSetEqual(
            self._all_hypervisor_uuids(), set(assignment[1].candidates))
        published = self._figure_events(aem, 'schedule have lowest cpu load')
        self.assertEqual(2, len(published))
        extra = published[1].kwargs['extra']
        self.assertEqual(0, extra['lowest_load'])
        self.assertEqual(1, extra['load_detail'][taken]['bucket'])
        self.assertSetEqual(
            self._all_hypervisor_uuids() - {taken}, set(extra['candidates']))

    def test_a_charge_cannot_rerank_a_node_with_no_committed_row(self):
        # The limit of what a charge does to the ranking, and the
        # mirror of the test above. No node has a capacity row here, so
        # ram_fraction is zero whatever is charged, and cpu_load_1 --
        # the other half of the bucket -- is never charged at all. The
        # node the first shape was charged to is therefore still in the
        # winning load bucket for the second. The capacity filters do
        # see the charge, so this is about how evenly a set spreads on
        # an unsized cluster rather than whether it is over-placed.
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            assignment = scheduler.Scheduler().find_candidates_for_shapes(
                [self._shape(memory_mb=8192)] * 2,
                related_objects=self._targets())

        taken = assignment[0].candidates[0]
        published = self._figure_events(aem, 'schedule have lowest cpu load')
        self.assertEqual(2, len(published))
        extra = published[1].kwargs['extra']
        self.assertEqual(0, extra['lowest_load'])
        self.assertEqual(0, extra['load_detail'][taken]['bucket'])
        self.assertIn(taken, extra['candidates'])

    def test_an_empty_set_is_refused(self):
        # Rather than answered with an empty assignment, which a caller
        # asking whether a set fits would read as "all of it does".
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        self.assertRaises(
            ValueError,
            scheduler.Scheduler().find_candidates_for_shapes, [])

    def test_a_set_is_not_its_own_affinity_neighbour(self):
        # D6, which the entry point's docstring promises and nothing
        # asserted: a set's members are charged for capacity but are
        # invisible to each other's affinity stages, because both
        # stages read placed instance rows and a shape has none. One
        # tagged instance sits on node3, so node3 wins the tier for
        # both shapes -- and the second shape sees node3 carrying one
        # instance, not two, so the first shape being assigned there
        # scored nothing.
        #
        # This is also the first coverage of a shape with no
        # instance_uuid reaching _affinity_neighbour_skip(): the
        # tagged neighbour is scored rather than skipped as self,
        # which is the right answer for a shape and the normal case
        # for every caller after this phase.
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['socialite']})
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        affinity = {'prefer_with_tag': ['socialite']}
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            assignment = scheduler.Scheduler().find_candidates_for_shapes(
                [self._shape(affinity=affinity)] * 2,
                related_objects=self._targets())

        node3 = self._node_uuid('node3')
        self.assertEqual(node3, assignment[0].candidates[0])
        self.assertEqual(node3, assignment[1].candidates[0])

        published = self._figure_events(aem, 'schedule have highest affinity')
        self.assertEqual(2, len(published))
        for index, call in enumerate(published):
            extra = call.kwargs['extra']
            self.assertEqual(1, extra['highest_affinity'], 'shape %d' % index)
            self.assertEqual([node3], extra['candidates'],
                             'shape %d' % index)
            self.assertEqual(
                1, extra['affinity_detail'][node3]['instance_count'],
                'shape %d' % index)

    def test_a_nodes_placements_are_read_once_for_a_whole_set(self):
        # The memo lives beside the snapshot, so it spans the decision
        # rather than each shape: a node every shape considers is read
        # once however many shapes there are. Asserted against a
        # one-shape call rather than a fixed number, so the bound is
        # "no more than one shape costs", which is the property, and
        # not a count that a change to the stage order would move.
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['socialite']})
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        affinity = {'prefer_with_tag': ['socialite']}

        real_from_db = scheduler.Node.from_db
        counts = {}
        for shape_count in (1, 4):
            with mock.patch('shakenfist.scheduler.Node.from_db',
                            side_effect=real_from_db) as from_db:
                scheduler.Scheduler().find_candidates_for_shapes(
                    [self._shape(affinity=affinity)] * shape_count,
                    related_objects=self._targets())
            counts[shape_count] = from_db.call_count

        self.assertEqual(counts[1], counts[4])

    def test_a_shapes_own_node_is_charged_nothing_at_all(self):
        # The mirror of the exemption the capacity filters apply: an
        # instance rescheduled back onto the node it is already on
        # changes nothing there, so neither account moves. Charging it
        # would make the node look fuller to every later shape in the
        # set by the size of a request that was never added.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        home = self._node_uuid('node3')
        elsewhere = self._node_uuid('node2')
        for node in ('node2', 'node3', 'node4'):
            self.mock_mariadb.set_node_capacity(
                self._node_uuid(node), limit_cpus=64, limit_memory_mb=65536,
                used_cpus=2, used_memory_mb=4096)
        s = scheduler.Scheduler()
        capacity, _ = s._capacity_by_node()
        snapshot = scheduler.PlacementSnapshot(
            s.metrics, lambda: (capacity, False))
        shape = self._shape(cpus=2, memory_mb=4096, placed_on=home)

        snapshot.charge(shape, home)

        self.assertEqual(2, snapshot.capacity_row(home)['used_cpus'])
        self.assertEqual(
            4096, snapshot.capacity_row(home)['used_memory_mb'])
        self.assertEqual(
            32768, snapshot.node_metrics(home)['memory_available'])
        self.assertEqual(
            0, snapshot.node_metrics(home)['cpu_total_instance_vcpus'])

        # The exemption is about that one node, not about the shape: the
        # same shape charged anywhere else is charged in full.
        snapshot.charge(shape, elsewhere)

        self.assertEqual(4, snapshot.capacity_row(elsewhere)['used_cpus'])
        self.assertEqual(
            8192, snapshot.capacity_row(elsewhere)['used_memory_mb'])
        self.assertEqual(
            32768 - 4096,
            snapshot.node_metrics(elsewhere)['memory_available'])

    def test_a_set_mate_can_still_use_a_rescheduled_shapes_own_node(self):
        # End to end, and the ledger is the only thing deciding it.
        # node3 has room for exactly one more shape; node2 and node4
        # have none. The first shape is already on node3, so the filter
        # exempts its own charge and node3 is its only candidate. The
        # second shape then needs node3's ledger to read what it really
        # is -- charging the first shape to the node it was already on
        # would fill it and refuse the whole set.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        home = self._node_uuid('node3')
        self.mock_mariadb.set_node_capacity(
            home, limit_cpus=64, limit_memory_mb=16384, used_memory_mb=8192)
        for node in ('node2', 'node4'):
            self.mock_mariadb.set_node_capacity(
                self._node_uuid(node), limit_cpus=64,
                limit_memory_mb=16384, used_memory_mb=16384)

        assignment = scheduler.Scheduler().find_candidates_for_shapes(
            [self._shape(memory_mb=8192, placed_on=home),
             self._shape(memory_mb=8192)])

        self.assertEqual([home], assignment[0].candidates)
        self.assertEqual([home], assignment[1].candidates)

    def test_shapes_are_walked_largest_first(self):
        # Memory, then vCPUs, then disk, each descending, with the order
        # the caller gave as the final tie break. Read off the sequence
        # of inputs events, which is the only place the walk order is
        # observable -- the returned assignment is keyed by the caller's
        # own indexes.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        shapes = [
            self._shape(cpus=1, memory_mb=1024, disk_gb=10),
            self._shape(cpus=1, memory_mb=8192, disk_gb=10),
            self._shape(cpus=4, memory_mb=1024, disk_gb=10),
            self._shape(cpus=1, memory_mb=1024, disk_gb=50),
        ]

        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            assignment = scheduler.Scheduler().find_candidates_for_shapes(
                shapes, related_objects=self._targets())

        walked = [(c.kwargs['extra']['requested_memory_mb'],
                   c.kwargs['extra']['requested_cpus'],
                   c.kwargs['extra']['requested_disk_gb'])
                  for c in self._events(aem, 'schedule inputs')]
        self.assertEqual(
            [(8192, 1, 10), (1024, 4, 10), (1024, 1, 50), (1024, 1, 10)],
            walked)
        # The assignment is keyed by the caller's indexes regardless.
        self.assertEqual([0, 1, 2, 3], list(assignment.keys()))

    def test_a_numeric_string_request_becomes_an_integer_shape(self):
        # The create API accepts a numeric string for an integer body
        # field on purpose, and Instance.__init__ stores what it was
        # handed, so an instance really can carry its vCPU count as '2'
        # for as long as the in-memory object lives -- which is exactly
        # the window a create's scheduling decision runs in. The typed
        # column means a later read from the database gives an integer
        # back, which is why this was only ever reachable on the create
        # path. The shape says those figures are integers, and
        # everything downstream of it does arithmetic on them --
        # ordering a set largest first, and charging a node -- so the
        # factory is where the string stops.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        inst = self.mock_mariadb.create_instance(
            'stringy-inst', cpus='2', memory='4096')

        shape = scheduler.PlacementShape.from_instance(inst)

        self.assertEqual(2, shape.cpus)
        self.assertEqual(4096, shape.memory_mb)
        # And a set of them orders and charges without complaint.
        assignment = scheduler.Scheduler().find_candidates_for_shapes(
            [shape, shape])
        self.assertSetEqual(
            self._all_hypervisor_uuids(), set(assignment[0].candidates))

    def test_a_call_with_no_event_targets_addresses_nothing(self):
        # A speculative evaluation stays out of the event log, and off
        # the database load budget, because the core publishes only to
        # the targets it was handed.
        self.mock_mariadb.set_node_metrics_same(self._baseline())

        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            scheduler.Scheduler().find_candidates_for_shapes([self._shape()])

        self.assertEqual(
            [], [c.args[2] for c in aem.call_args_list if c.args[1]])
        self.assertNotEqual([], aem.call_args_list)

    def test_a_one_shape_call_publishes_the_create_path_events(self):
        # find_candidates() is the one-shape caller of the core, and the
        # create path's event trail is a documented diagnostic
        # interface: an operator picks the create-path pass out by the
        # schedule inputs event whose forced_candidates is false, then
        # reads that pass's schedule have highest affinity. Both must
        # still be there, in this order, with the rest of the sequence
        # unchanged around them.
        self.mock_mariadb.set_node_metrics_same(self._baseline())
        inst = self.mock_mariadb.create_instance('fake-inst')

        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            scheduler.Scheduler().find_candidates(inst)

        self.assertEqual([
            'started scheduling',
            'schedule inputs',
            'schedule initial candidates',
            'schedule at stage pre_schedule',
            'schedule at stage is_hypervisor',
            'schedule at stage cpu_max_per_instance',
            'schedule at stage sufficient_idle_cpu',
            'schedule at stage sufficient_idle_memory',
            'schedule at stage sufficient_free_disk',
            'schedule have highest affinity',
            'schedule at stage queue_state',
            'schedule at stage sufficient_idle_disk',
            'schedule have lowest cpu load',
            'schedule final candidates',
        ], [c.args[2] for c in aem.call_args_list
            if c.args[1] != self.DECIDING_NODE])

        # The same decision, as the node which made it records it. Only
        # the stages with per-node working to publish have an admin
        # half, and each one is also in the namespace-facing sequence
        # above, reduced to what that namespace may read (issue 5128).
        self.assertEqual([
            'schedule at stage is_hypervisor',
            'schedule have highest affinity',
            'schedule have lowest cpu load',
            'schedule final candidates',
        ], [c.args[2] for c in aem.call_args_list
            if c.args[1] == self.DECIDING_NODE])

        inputs = self._events(aem, 'schedule inputs')[0].kwargs['extra']
        self.assertFalse(inputs['forced_candidates'])
        self.assertEqual(
            [{'base': 'cirros', 'size': 21}], inputs['disk_spec'])
        self.assertEqual(21, inputs['requested_disk_gb'])


class DecisionEventAudienceTestCase(SchedulerTestCase):
    """A decision's per-node working is not published to the tenant.

    ``GET /instance/<ref>/events`` is gated on ownership alone, so
    everything on an event addressed to an instance is readable by the
    namespace which asked for the instance. The filter stages' dropped
    reasons, the affinity scorer's breakdown, the ranking's load detail
    and the selection weights are per-node capacity and load figures of
    the kind ``POST /placement`` gates on administrator rights, so they
    are addressed to the node the decision was made on instead -- whose
    events endpoint is admin-only (issue 5128).
    """

    def setUp(self):
        super().setUp()
        self.mock_mariadb.set_node_metrics_same()

    def _schedule(self, inst, candidates=None):
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            scheduler.Scheduler().find_candidates(inst, candidates=candidates)
        return aem

    def test_a_dropped_candidates_reason_goes_to_the_deciding_node(self):
        # node1_net is not a hypervisor, so the is_hypervisor stage
        # drops it and has a reason dict to publish.
        inst = self.mock_mariadb.create_instance('instance-1')
        aem = self._schedule(inst)

        stage = 'schedule at stage is_hypervisor'
        admin = self._figure_events(aem, stage)
        tenant = self._tenant_events(aem, stage)
        self.assertEqual(1, len(admin))
        self.assertEqual(1, len(tenant))

        # The reasons are on the node's half, which names the instance
        # the decision was about because the object it is addressed to
        # does not.
        self.assertIn(
            self._node_uuid('node1_net'), admin[0].kwargs['extra']['dropped'])
        self.assertEqual(
            str(inst.uuid), admin[0].kwargs['extra']['instance'])

        # And on the namespace's half there are none at all, only which
        # candidates the stage left standing.
        self.assertNotIn('dropped', tenant[0].kwargs['extra'])
        self.assertSetEqual(
            self._all_hypervisor_uuids(),
            set(tenant[0].kwargs['extra']['candidates']))

    def test_a_stage_with_nothing_dropped_publishes_one_event(self):
        # The split costs an event only where there is working to
        # publish. Nothing is dropped for exceeding the per-instance
        # vCPU maximum here, so that stage stays a single publication.
        inst = self.mock_mariadb.create_instance('instance-1')
        aem = self._schedule(inst)

        stage = 'schedule at stage cpu_max_per_instance'
        self.assertEqual([], self._figure_events(aem, stage))
        self.assertEqual(1, len(self._tenant_events(aem, stage)))

    def test_the_namespaces_half_keeps_no_ranking_arithmetic(self):
        inst = self.mock_mariadb.create_instance('instance-1')
        aem = self._schedule(inst)

        for message, keys in (
                ('schedule have highest affinity',
                 ('by_affinity', 'affinity_detail')),
                ('schedule have lowest cpu load',
                 ('lowest_load', 'load_detail')),
                ('schedule final candidates', ('weights',))):
            admin = self._figure_events(aem, message)
            tenant = self._tenant_events(aem, message)
            self.assertEqual(1, len(admin), message)
            self.assertEqual(1, len(tenant), message)
            for key in keys:
                self.assertIn(key, admin[0].kwargs['extra'], message)
                self.assertNotIn(key, tenant[0].kwargs['extra'], message)

    def test_one_decision_is_still_one_line_per_stage_on_the_log_stream(self):
        # The admin half keeps the echo and the namespace's half
        # suppresses it, because tools/ci_headroom_report.py censuses
        # these messages out of the log stream by message alone and
        # tallies each occurrence's 'dropped'. Two echoes under one
        # message would double every stage's count and report half the
        # drops as having had no reason recorded.
        inst = self.mock_mariadb.create_instance('instance-1')
        aem = self._schedule(inst)

        stage = 'schedule at stage is_hypervisor'
        self.assertFalse(
            self._figure_events(aem, stage)[0].kwargs.get(
                'suppress_event_logging', False))
        self.assertTrue(
            self._tenant_events(aem, stage)[0].kwargs[
                'suppress_event_logging'])

    def test_an_abort_publishes_its_reasons_to_the_node_as_well(self):
        # The event behind every scheduling 507 -- and the one whose
        # reasons an operator reads first -- splits the same way.
        inst = self.mock_mariadb.create_instance(
            'instance-1', cpus=10000)
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            self.assertRaises(
                exceptions.LowResourceException,
                scheduler.Scheduler().find_candidates, inst)

        message = ('schedule has no candidates at stage '
                   'cpu_max_per_instance, aborting')
        admin = self._figure_events(aem, message)
        tenant = self._tenant_events(aem, message)
        self.assertEqual(1, len(admin))
        self.assertEqual(1, len(tenant))
        self.assertNotEqual({}, admin[0].kwargs['extra']['dropped'])
        self.assertNotIn('dropped', tenant[0].kwargs['extra'])
        self.assertEqual([], tenant[0].kwargs['extra']['candidates'])

    def test_a_speculative_decision_publishes_nothing_at_all(self):
        # find_candidates_for_shapes() with no event targets is how
        # POST /placement asks whether a set would fit, and it must
        # stay out of the event log entirely -- the admin half
        # included, since a question nobody asked of an instance is
        # still not a decision anybody made.
        shape = scheduler.PlacementShape.from_instance(
            self.mock_mariadb.create_instance('instance-1'))

        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            scheduler.Scheduler().find_candidates_for_shapes([shape])

        # Every publication the pipeline attempts is addressed to the
        # empty target list add_event_multi() discards, and none of them
        # is addressed to the deciding node.
        self.assertEqual(
            [], [c for c in aem.call_args_list if c.args[1]],
            aem.call_args_list)

    def test_without_a_resolved_node_uuid_the_working_is_dropped(self):
        # Fail closed on a field: a process which has not resolved its
        # own node uuid has no admin-only event log to write to, so the
        # working goes nowhere rather than to the tenant.
        inst = self.mock_mariadb.create_instance('instance-1')

        with mock.patch.object(scheduler.config, 'NODE_UUID', None):
            aem = self._schedule(inst)

        stage = 'schedule at stage is_hypervisor'
        published = self._events(aem, stage)
        self.assertEqual(1, len(published))
        self.assertEqual([], self._figure_events(aem, stage))
        self.assertNotIn('dropped', published[0].kwargs['extra'])

    def test_a_decision_about_no_instance_names_its_own_subject(self):
        # Booking holds on a namespace claim asks the same pipeline
        # about a set of shapes, and addresses its events to the claim.
        # A null 'instance' there would read as a decision about an
        # instance nobody can find, so the subject is named instead.
        #
        # ObjectType.NAMESPACE_CLAIM rather than a hand-written label:
        # the type string is 'namespace_claim', and spelling it by hand
        # exercises the tuple branch with a value production can never
        # produce.
        inst = self.mock_mariadb.create_instance('instance-1')
        shape = scheduler.PlacementShape.from_instance(inst)
        claim = (ObjectType.NAMESPACE_CLAIM,
                 'a2b1c0d9-0000-4000-8000-000000000001')

        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            scheduler.Scheduler().find_candidates_for_shapes(
                [shape], related_objects=[claim])

        extra = self._figure_events(
            aem, 'schedule final candidates')[0].kwargs['extra']
        self.assertNotIn('instance', extra)
        self.assertEqual(
            ['namespace_claim:a2b1c0d9-0000-4000-8000-000000000001'],
            extra['subject'])

    def test_a_subject_given_as_an_object_names_itself_the_same_way(self):
        # The branch the claims path actually takes. NamespaceClaim
        # passes itself to find_candidates_for_shapes() rather than a
        # tuple (namespace_claim.py's book_holds()), so the subject has
        # to come off .object_type and .uuid -- and has to read the same
        # as the tuple spelling, or a dashboard keyed on 'subject' sees
        # two vocabularies for one kind of decision.
        inst = self.mock_mariadb.create_instance('instance-1')
        shape = scheduler.PlacementShape.from_instance(inst)

        class _Claim:
            object_type = ObjectType.NAMESPACE_CLAIM
            uuid = 'a2b1c0d9-0000-4000-8000-000000000001'

        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            scheduler.Scheduler().find_candidates_for_shapes(
                [shape], related_objects=[_Claim()])

        extra = self._figure_events(
            aem, 'schedule final candidates')[0].kwargs['extra']
        self.assertNotIn('instance', extra)
        self.assertEqual(
            ['namespace_claim:a2b1c0d9-0000-4000-8000-000000000001'],
            extra['subject'])

    def test_the_discarded_working_says_so_on_the_log(self):
        # An absent admin half reads as "this stage excluded nothing",
        # both in the operator guide's recipe and in
        # tools/ci_headroom_report.py's census. A cluster whose
        # scheduler cannot resolve its own node uuid would otherwise
        # present as one which never excludes anything, so the drop is
        # logged rather than silent.
        inst = self.mock_mariadb.create_instance('instance-1')

        with mock.patch.object(scheduler.config, 'NODE_UUID', None), \
                mock.patch.object(scheduler.LOG, 'debug') as debug:
            self._schedule(inst)

        discarded = [c for c in debug.call_args_list
                     if 'discarded' in str(c.args[0])]
        self.assertNotEqual([], discarded, debug.call_args_list)

    def test_a_decision_with_nothing_to_discard_stays_quiet(self):
        # The other half of the pair above: a stage which dropped
        # nothing has no working to discard, so an unresolved NODE_UUID
        # is not worth a line about it. Without this the log would carry
        # one per stage per schedule on every ordinary cluster.
        inst = self.mock_mariadb.create_instance('instance-1')

        with mock.patch.object(scheduler.config, 'NODE_UUID', None), \
                mock.patch.object(scheduler.LOG, 'debug') as debug:
            scheduler._publish_decision(
                [(ObjectType.INSTANCE, str(inst.uuid))],
                'schedule at stage is_hypervisor',
                extra={'candidates': ['node1']}, figures=None)

        self.assertEqual([], [c for c in debug.call_args_list
                              if 'discarded' in str(c.args[0])])

    # Every field the namespace's half of a scheduling event may carry.
    #
    # An allow-list rather than a list of banned figure names, because
    # the leak this boundary has to stop is a *new* writer or a new key
    # on an existing one, and a named-figures test cannot see a figure
    # whose name nobody has thought of yet -- which is how the four
    # exemptions issue 5128 closes came to exist. Failing on an
    # unrecognised key is the same decision _publish_decision() makes
    # by taking two dicts rather than filtering one: an unknown field
    # is not assumed to be harmless.
    #
    # So a test failure here is not necessarily a defect. It means a
    # field reached the namespace's half without anyone deciding it
    # should, and the fix is either to pass it as a figure instead or to
    # add it here, deliberately.
    TENANT_EXTRA_FIELDS = frozenset({
        # Which candidates a stage left standing, and the deliberate
        # residue documented in coding_rules.md: node identity, at
        # per-stage granularity.
        'candidates',
        'load_shed_candidates',
        # About this request rather than about any node.
        'requested_affinity',
        'requested_cpus',
        'requested_memory_mb',
        'requested_disk_gb',
        'disk_spec',
        'namespace',
        'forced_candidates',
        'highest_affinity',
        # About the decision's own inputs and the cluster's state as a
        # whole, not any node's figures.
        'metrics_age_seconds',
        'metrics_refreshed',
        'oldest_node_metrics_age_seconds',
        'degraded_stages',
        'effect',
    })

    def _tenant_extras(self, aem):
        """Every namespace-addressed publication's extra, by message."""
        return [(c.args[2], c.kwargs.get('extra') or {})
                for c in aem.call_args_list
                if c.args[1] and c.args[1] != self.DECIDING_NODE]

    def test_no_tenant_half_carries_a_field_outside_the_vocabulary(self):
        # Drive the shapes which between them run every writer in the
        # pipeline, rather than one create: the writers which only fire
        # on an unusual decision are exactly the ones a per-message test
        # does not cover, and `schedule keeping affinity despite
        # transient load` had no audience test at all before this.
        inst = self.mock_mariadb.create_instance('instance-1')
        seen = []

        # An ordinary create, and a forced one.
        seen.extend(self._tenant_extras(self._schedule(inst)))
        seen.extend(self._tenant_extras(self._schedule(
            inst, candidates=[self._node_uuid('node3')])))

        # A forced node which is not in the active list, and a shape no
        # node can host: the two aborting paths.
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            self.assertRaises(
                exceptions.CandidateNodeNotFoundException,
                scheduler.Scheduler().find_candidates, inst,
                candidates=['6d1f1e2a-0000-4000-8000-000000000001'])
        seen.extend(self._tenant_extras(aem))
        with mock.patch('shakenfist.scheduler.add_event_multi') as aem:
            self.assertRaises(
                exceptions.LowResourceException,
                scheduler.Scheduler().find_candidates,
                self.mock_mariadb.create_instance('instance-2', cpus=10000))
        seen.extend(self._tenant_extras(aem))

        # A decision which could not read the capacity counters.
        self.mock_mariadb.node_capacity_read_degraded = True
        seen.extend(self._tenant_extras(self._schedule(inst)))
        self.mock_mariadb.node_capacity_read_degraded = False

        # A hard affinity constraint, which is the only thing that runs
        # the affinity_constraints stage.
        self.mock_mariadb.create_instance(
            'instance-5', place_on_node='node3',
            metadata={'tags': ['database']})
        seen.extend(self._tenant_extras(self._schedule(
            self.mock_mariadb.create_instance(
                'instance-6',
                metadata={'affinity': {
                    'require_with_tag': ['database']}}))))

        # And one where load shedding ejected the whole winning
        # affinity tier, which is the only path publishing 'schedule
        # keeping affinity despite transient load'.
        self.mock_mariadb.create_instance(
            'instance-3', place_on_node='node3',
            metadata={'tags': ['socialite']})
        self.mock_mariadb.update_node_metrics(
            'node3', {DISK_BUSY_PER_SECOND_METRIC: '2000.5'})
        seen.extend(self._tenant_extras(self._schedule(
            self.mock_mariadb.create_instance(
                'instance-4', metadata={'affinity': {'socialite': 100}}))))

        # The guard is only as good as the writers the scenarios above
        # reach, and that coverage rots silently: a scenario which stops
        # reaching one leaves the test green with nothing to check. So
        # assert the coverage too. This is every message
        # find_candidates_for_shapes() publishes to a tenant, with the
        # stage and node names each family interpolates stripped off --
        # if the pipeline gains a writer, it needs a scenario here as
        # well as an entry.
        reached = set()
        for message, _ in seen:
            for prefix in ('schedule at stage ',
                           'schedule has no candidates at stage ',
                           'schedule candidate '):
                if message.startswith(prefix):
                    reached.add(prefix.strip())
                    break
            else:
                reached.add(message)
        self.assertSetEqual(
            {'started scheduling',
             'schedule inputs',
             'schedule initial candidates',
             'schedule forced candidates',
             'schedule candidate',
             'schedule at stage',
             'schedule has no candidates at stage',
             'schedule could not read the capacity counters',
             'schedule have highest affinity',
             'schedule keeping affinity despite transient load',
             'schedule have lowest cpu load',
             'schedule final candidates'},
            reached)

        # The stage family is one message with a name interpolated into
        # it, so the set above collapses nine writers into one entry and
        # a scenario which stopped reaching a stage would not show
        # there. Count the stages separately, and derive the expected
        # set from the scheduler's own literals rather than listing them
        # -- a stage added to the pipeline then needs a scenario here,
        # which is the coverage that keeps the vocabulary check honest.
        # Same reading as StageVocabularyTestCase in
        # test_ci_affinity_reading.py, and the same drift it guards.
        with open(scheduler.__file__) as f:
            published = set(re.findall(
                r"_log_and_raise_on_error\(\s*\n?\s*[a-z_]+,\s*'([a-z_]+)'",
                f.read()))
        self.assertTrue(
            published,
            'no stage literals were found in scheduler.py, so this test '
            'is not reading what it believes it is')
        stages = set()
        for message, _ in seen:
            for prefix in ('schedule at stage ',
                           'schedule has no candidates at stage '):
                if message.startswith(prefix):
                    stages.add(message[len(prefix):].split(',')[0])
        self.assertSetEqual(published, stages)

        self.assertNotEqual([], seen)
        for message, extra in seen:
            unexpected = set(extra) - self.TENANT_EXTRA_FIELDS
            self.assertEqual(
                set(), unexpected,
                '%r publishes %s to the namespace which owns the '
                'instance. Either pass it to _publish_decision() as a '
                'figure, or add it to TENANT_EXTRA_FIELDS deliberately.'
                % (message, sorted(unexpected)))

    def test_the_load_shedding_fallback_discloses_no_new_node_state(self):
        # 'schedule keeping affinity despite transient load' is a plain
        # add_event_multi() to the instance and carries
        # load_shed_candidates, which looks like per-node load state on
        # the tenant's half. It is not new disclosure: it is the set the
        # two load-shedding stages left standing, and each of those
        # stages already published that same set to the instance as its
        # own 'schedule at stage' candidates. So it restates the
        # identity residue coding_rules.md records rather than being an
        # exemption from the rule, and this pins that -- if the field
        # ever stops being that set, it needs the split.
        self.mock_mariadb.create_instance(
            'instance-1', place_on_node='node3',
            metadata={'tags': ['socialite']})
        self.mock_mariadb.update_node_metrics(
            'node3', {DISK_BUSY_PER_SECOND_METRIC: '2000.5'})
        inst = self.mock_mariadb.create_instance(
            'instance-2', metadata={'affinity': {'socialite': 100}})

        aem = self._schedule(inst)

        kept = self._tenant_events(
            aem, 'schedule keeping affinity despite transient load')
        self.assertEqual(1, len(kept), aem.call_args_list)
        self.assertEqual([], self._figure_events(
            aem, 'schedule keeping affinity despite transient load'))
        shed = self._tenant_events(
            aem, 'schedule at stage sufficient_idle_disk')
        self.assertEqual(1, len(shed))
        self.assertEqual(
            shed[0].kwargs['extra']['candidates'],
            kept[0].kwargs['extra']['load_shed_candidates'])
