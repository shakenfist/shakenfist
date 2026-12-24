import collections
import os
import shutil
import tempfile
import time
from unittest import mock

import psutil

from shakenfist.daemons.resources import main as resources_main
from shakenfist.node_health import NodeHealthResult
from shakenfist.tests import base
from shakenfist.tests.fakeclock import FakeClock


# psutil's own named tuples live in a private module whose name has moved
# between releases, so the shapes the network readings are faked with are
# declared here. The field names are psutil's, which is the point: a test
# which misspells one fails rather than quietly asserting about a Mock.
FakeNetIoCounters = collections.namedtuple(
    'FakeNetIoCounters',
    ['bytes_sent', 'bytes_recv', 'packets_sent', 'packets_recv', 'errin',
     'errout', 'dropin', 'dropout'])
FakeNicStats = collections.namedtuple(
    'FakeNicStats', ['isup', 'duplex', 'speed', 'mtu'])


class ParseCpuListTestCase(base.ShakenFistTestCase):
    def test_simple_range(self):
        self.assertEqual(list(range(0, 16)),
                         resources_main._parse_cpu_list('0-15'))

    def test_range_with_trailing_newline(self):
        self.assertEqual([16, 17, 18, 19, 20, 21, 22, 23],
                         resources_main._parse_cpu_list('16-23\n'))

    def test_comma_separated_ranges(self):
        self.assertEqual([0, 1, 2, 3, 8, 9, 10, 11],
                         resources_main._parse_cpu_list('0-3,8-11'))

    def test_single_cpu(self):
        self.assertEqual([5], resources_main._parse_cpu_list('5'))


class HybridCoreCountsTestCase(base.ShakenFistTestCase):
    def _make_sysfs(self, core_cpus=None, atom_cpus=None, core_ids=None):
        # Build a fake sysfs tree. core_ids maps thread number to the
        # topology core_id reported for that thread.
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)

        if core_cpus is not None:
            os.makedirs(os.path.join(root, 'devices/cpu_core'))
            with open(os.path.join(root, 'devices/cpu_core/cpus'), 'w') as f:
                f.write(core_cpus)
        if atom_cpus is not None:
            os.makedirs(os.path.join(root, 'devices/cpu_atom'))
            with open(os.path.join(root, 'devices/cpu_atom/cpus'), 'w') as f:
                f.write(atom_cpus)

        for thread, core_id in (core_ids or {}).items():
            d = os.path.join(root, f'devices/system/cpu/cpu{thread}/topology')
            os.makedirs(d)
            with open(os.path.join(d, 'core_id'), 'w') as f:
                f.write(f'{core_id}\n')

        return root

    def test_i9_12900_shape(self):
        # 8 hyperthreaded performance cores (threads 0-15) plus 8
        # single-thread efficiency cores (threads 16-23), as observed on
        # real hardware.
        core_ids = {}
        for t in range(16):
            core_ids[t] = t // 2
        for t in range(16, 24):
            core_ids[t] = t - 8

        root = self._make_sysfs(core_cpus='0-15\n', atom_cpus='16-23\n',
                                core_ids=core_ids)
        self.assertEqual(
            {'cpu_cores_performance': 8, 'cpu_cores_efficiency': 8},
            resources_main._get_hybrid_core_counts(sysfs_root=root))

    def test_absent_on_non_hybrid_hardware(self):
        root = self._make_sysfs()
        self.assertEqual(
            {}, resources_main._get_hybrid_core_counts(sysfs_root=root))

    def test_only_one_path_present(self):
        root = self._make_sysfs(core_cpus='0-15\n')
        self.assertEqual(
            {}, resources_main._get_hybrid_core_counts(sysfs_root=root))

    def test_parse_failure_is_omitted(self):
        root = self._make_sysfs(core_cpus='banana\n', atom_cpus='16-23\n')
        self.assertEqual(
            {}, resources_main._get_hybrid_core_counts(sysfs_root=root))


class ComputeReservationsTestCase(base.ShakenFistTestCase):
    def test_hyperthreaded_plain_hypervisor(self):
        # Ryzen 5 3600 shape: 6 cores, 12 threads. The default 2-thread
        # reservation is subtracted straight off the thread count; the
        # informational cpu_cores_reserved derives back to ceil(2 / 2) = 1
        # physical core.
        self.assertEqual(
            {
                'cpu_cores_reserved': 1,
                'cpu_schedulable': 10,
                'cpu_cores_schedulable': 5,
                'cpu_reservation_clamped': False,
                'memory_reserved_mb': 2048,
                'memory_reservation_clamped': False,
            },
            resources_main._compute_reservations(6, 12, 2, 2.0, 65536))

    def test_hyperthreaded_larger_reservation(self):
        # The same hardware with a larger per-node reservation (for
        # example the value Ansible templates onto an infra-role host):
        # 4 threads reserved, 6 GB RAM.
        self.assertEqual(
            {
                'cpu_cores_reserved': 2,
                'cpu_schedulable': 8,
                'cpu_cores_schedulable': 4,
                'cpu_reservation_clamped': False,
                'memory_reserved_mb': 6144,
                'memory_reservation_clamped': False,
            },
            resources_main._compute_reservations(6, 12, 4, 6.0, 65536))

    def test_non_hyperthreaded(self):
        # 8 cores, 8 threads: threads_per_core is 1, so reserving 2 threads
        # derives to 2 reserved physical cores.
        self.assertEqual(
            {
                'cpu_cores_reserved': 2,
                'cpu_schedulable': 6,
                'cpu_cores_schedulable': 6,
                'cpu_reservation_clamped': False,
                'memory_reserved_mb': 6144,
                'memory_reservation_clamped': False,
            },
            resources_main._compute_reservations(8, 8, 2, 6.0, 65536))

    def test_hybrid_topology(self):
        # i9-12900 shape: 16 cores, 24 threads. ceil(24 / 16) = 2 threads
        # per core, so reserving 4 threads derives to 2 physical cores,
        # which errs conservative on hybrid parts.
        self.assertEqual(
            {
                'cpu_cores_reserved': 2,
                'cpu_schedulable': 20,
                'cpu_cores_schedulable': 14,
                'cpu_reservation_clamped': False,
                'memory_reserved_mb': 6144,
                'memory_reservation_clamped': False,
            },
            resources_main._compute_reservations(16, 24, 4, 6.0, 65536))

    def test_schedulable_floors_at_one(self):
        # A tiny 2-core non-hyperthreaded node reserving more threads than
        # it has cannot reserve itself to zero.
        self.assertEqual(
            {
                'cpu_cores_reserved': 4,
                'cpu_schedulable': 1,
                'cpu_cores_schedulable': 1,
                'cpu_reservation_clamped': True,
                'memory_reserved_mb': 6144,
                'memory_reservation_clamped': False,
            },
            resources_main._compute_reservations(2, 2, 4, 6.0, 65536))

    def test_memory_reservation_capped_on_small_nodes(self):
        # A small node carrying every role (the single-node deployment
        # case), or one given an oversized override, must not reserve
        # itself out of scheduling: the memory reservation is capped at
        # half the machine. Here the uncapped reservation would be 6144 MB
        # of a 6144 MB node.
        self.assertEqual(
            {
                'cpu_cores_reserved': 2,
                'cpu_schedulable': 1,
                'cpu_cores_schedulable': 1,
                'cpu_reservation_clamped': True,
                'memory_reserved_mb': 3072,
                'memory_reservation_clamped': True,
            },
            resources_main._compute_reservations(2, 4, 4, 6.0, 6144))

    def test_configurable_reservations(self):
        # The knobs are honoured, not hardcoded.
        self.assertEqual(
            {
                'cpu_cores_reserved': 4,
                'cpu_schedulable': 16,
                'cpu_cores_schedulable': 12,
                'cpu_reservation_clamped': False,
                'memory_reserved_mb': 9216,
                'memory_reservation_clamped': False,
            },
            resources_main._compute_reservations(16, 24, 8, 9.0, 65536))


class AuditReservationClampsTestCase(base.ShakenFistTestCase):
    """The reservation clamps must not engage silently (issue 4201): a
    transition in either clamp's state writes an audit event against the
    node, while steady state writes nothing at all."""

    clamped_metrics = {
        'cpu_threads': 4,
        'cpu_schedulable': 1,
        'cpu_reservation_clamped': True,
        'memory_reserved_mb': 3072,
        'memory_reservation_clamped': True,
    }

    unclamped_metrics = {
        'cpu_threads': 12,
        'cpu_schedulable': 10,
        'cpu_reservation_clamped': False,
        'memory_reserved_mb': 2048,
        'memory_reservation_clamped': False,
    }

    def test_engagement_emits_one_event_per_clamp(self):
        # No previous metrics row (a fresh node, or one whose row was
        # cleared at daemon startup): a clamped node records both events.
        n = mock.MagicMock()
        resources_main._audit_reservation_clamps(
            n, self.clamped_metrics, {}, 6144)
        self.assertEqual(
            ['cpu reservation clamp engaged',
             'memory reservation clamp engaged'],
            [c[0][1] for c in n.add_event.call_args_list])
        for c in n.add_event.call_args_list:
            self.assertEqual(resources_main.EVENT_TYPE_AUDIT, c[0][0])
        cpu_extra = n.add_event.call_args_list[0][1]['extra']
        self.assertEqual(4, cpu_extra['cpu_threads'])
        self.assertEqual(1, cpu_extra['cpu_schedulable'])
        memory_extra = n.add_event.call_args_list[1][1]['extra']
        self.assertEqual(6144, memory_extra['memory_total_mb'])
        self.assertEqual(3072, memory_extra['memory_reserved_mb'])

    def test_steady_state_is_silent(self):
        # A clamp which was already engaged last cycle is republished as a
        # metric but does not write an event a minute.
        n = mock.MagicMock()
        resources_main._audit_reservation_clamps(
            n, self.clamped_metrics,
            {'cpu_reservation_clamped': True,
             'memory_reservation_clamped': True}, 6144)
        n.add_event.assert_not_called()

    def test_release_emits_release_events(self):
        # The operator shrank the reservation (or grew the node): the
        # transition back is auditable too.
        n = mock.MagicMock()
        resources_main._audit_reservation_clamps(
            n, self.unclamped_metrics,
            {'cpu_reservation_clamped': True,
             'memory_reservation_clamped': True}, 65536)
        self.assertEqual(
            ['cpu reservation clamp released',
             'memory reservation clamp released'],
            [c[0][1] for c in n.add_event.call_args_list])

    def test_unclamped_first_publish_is_silent(self):
        # The common case: a healthy reservation on a fresh node.
        n = mock.MagicMock()
        resources_main._audit_reservation_clamps(
            n, self.unclamped_metrics, {}, 65536)
        n.add_event.assert_not_called()

    def test_single_clamp_transition(self):
        # Only the clamp which changed state is evented.
        metrics = dict(self.unclamped_metrics)
        metrics['memory_reservation_clamped'] = True
        n = mock.MagicMock()
        resources_main._audit_reservation_clamps(n, metrics, {}, 6144)
        self.assertEqual(
            ['memory reservation clamp engaged'],
            [c[0][1] for c in n.add_event.call_args_list])


class GetStatsRacesNodeDeletionTestCase(base.ShakenFistTestCase):
    """The periodic stats sweep can race deletion of this node from the
    cluster (issue 3591). That is expected: the lookup must not emit the
    "non-existent object" audit event, and the sweep must be skipped rather
    than recreating rows for the deleted node."""

    def test_sweep_skipped_and_audit_suppressed(self):
        m = resources_main.Monitor.__new__(resources_main.Monitor)
        m.last_logged_resources = 0
        with mock.patch.object(
                resources_main.Node, 'from_db',
                return_value=None) as mock_from_db, \
                mock.patch.object(
                    resources_main.mariadb,
                    'get_node_metrics') as mock_get_metrics:
            self.assertIsNone(m._get_stats())
        mock_from_db.assert_called_once_with(
            resources_main.config.NODE_NAME, suppress_failure_audit=True)
        mock_get_metrics.assert_not_called()


class HealthGaugeTestCase(base.ShakenFistTestCase):
    """The node-health thread exposes node_resource_health, tracking the
    evaluate() result each cycle."""

    def _run_one_cycle(self, result):
        m = resources_main.Monitor.__new__(resources_main.Monitor)
        m.abort_path = '/nonexistent-abort-path'
        gauge = mock.MagicMock()
        with mock.patch.object(
                resources_main, 'Gauge', return_value=gauge), \
                mock.patch.object(
                    resources_main.node_health, 'evaluate',
                    return_value=result), \
                mock.patch.object(
                    resources_main.Node, 'from_db', return_value=None), \
                mock.patch.object(
                    resources_main.daemon, 'check_abort_path',
                    side_effect=[True, False, False]):
            # One loop iteration, then the inner and outer abort checks return
            # False so the thread body exits.
            m._run_health_checks(checks=[], types_by_identity={})
        return gauge

    def test_gauge_one_when_healthy(self):
        gauge = self._run_one_cycle(
            NodeHealthResult(healthy=True, failed=[], affected_types=set(),
                             reason='all resource health checks passed'))
        gauge.set.assert_called_with(1.0)

    def test_gauge_zero_when_unhealthy(self):
        gauge = self._run_one_cycle(
            NodeHealthResult(healthy=False, failed=[], affected_types=set(),
                             reason='resource health check failed'))
        gauge.set.assert_called_with(0.0)

    def test_apply_result_called_when_node_present(self):
        # The wiring that actually errors a node in production: Node.from_db
        # returns this node, so apply_result must be invoked with it.
        m = resources_main.Monitor.__new__(resources_main.Monitor)
        m.abort_path = '/nonexistent-abort-path'
        result = NodeHealthResult(
            healthy=False, failed=[], affected_types=set(),
            reason='resource health check failed')
        fake_node = mock.MagicMock()
        with mock.patch.object(resources_main, 'Gauge'), \
                mock.patch.object(resources_main.node_health, 'evaluate',
                                  return_value=result), \
                mock.patch.object(resources_main.Node, 'from_db',
                                  return_value=fake_node), \
                mock.patch.object(resources_main.node_health,
                                  'apply_result') as mock_apply, \
                mock.patch.object(resources_main.daemon, 'check_abort_path',
                                  side_effect=[True, False, False]):
            m._run_health_checks(checks=[], types_by_identity={})
        mock_apply.assert_called_once_with(fake_node, result)

    def test_node_lookup_suppresses_failure_audit(self):
        # The health thread's node lookup races node deletion just like
        # _get_stats does (issue 3591), so it must not emit the
        # "non-existent object" audit event either.
        m = resources_main.Monitor.__new__(resources_main.Monitor)
        m.abort_path = '/nonexistent-abort-path'
        result = NodeHealthResult(
            healthy=True, failed=[], affected_types=set(),
            reason='all resource health checks passed')
        with mock.patch.object(resources_main, 'Gauge'), \
                mock.patch.object(resources_main.node_health, 'evaluate',
                                  return_value=result), \
                mock.patch.object(resources_main.Node, 'from_db',
                                  return_value=None) as mock_from_db, \
                mock.patch.object(resources_main.daemon, 'check_abort_path',
                                  side_effect=[True, False, False]):
            m._run_health_checks(checks=[], types_by_identity={})
        mock_from_db.assert_called_once_with(
            resources_main.config.NODE_NAME, suppress_failure_audit=True)

    def test_evaluate_exception_is_swallowed(self):
        # A raise inside the cycle (for example a probe failure) must be
        # swallowed via ignore_exception, not propagated out of the thread.
        m = resources_main.Monitor.__new__(resources_main.Monitor)
        m.abort_path = '/nonexistent-abort-path'
        with mock.patch.object(resources_main, 'Gauge'), \
                mock.patch.object(resources_main.node_health, 'evaluate',
                                  side_effect=RuntimeError('boom')), \
                mock.patch.object(resources_main.Node, 'from_db',
                                  return_value=None), \
                mock.patch.object(resources_main.util_exceptions,
                                  'ignore_exception') as mock_ignore, \
                mock.patch.object(resources_main.daemon, 'check_abort_path',
                                  side_effect=[True, False, False]):
            m._run_health_checks(checks=[], types_by_identity={})
        self.assertEqual(1, mock_ignore.call_count)


class SfDaemonPidsTestCase(base.ShakenFistTestCase):
    """Process metrics must be scoped to Shaken Fist's own systemd units.

    Since each daemon became its own systemd unit, walking our parent's
    children walked every service on the node -- including the guest VMs
    under libvirtd (issue 3860). The pid enumeration instead reads the
    sf-*.service cgroups."""

    def setUp(self):
        super().setUp()
        self.tempdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tempdir)

    def _write_cgroup_procs(self, hierarchy, unit, pids):
        unit_dir = os.path.join(self.tempdir, hierarchy, unit)
        os.makedirs(unit_dir)
        with open(os.path.join(unit_dir, 'cgroup.procs'), 'w') as f:
            for pid in pids:
                f.write('%s\n' % pid)

    def _patched_globs(self):
        return [
            os.path.join(self.tempdir, 'v2/sf-*.service/cgroup.procs'),
            os.path.join(self.tempdir, 'v1/sf-*.service/cgroup.procs'),
        ]

    def test_pids_collected_from_sf_units_only(self):
        self._write_cgroup_procs('v2', 'sf-database.service', [101, 102])
        self._write_cgroup_procs('v2', 'sf-resources.service', [204])
        self._write_cgroup_procs('v2', 'libvirtd.service', [666])
        with mock.patch.object(resources_main, 'SF_UNIT_CGROUP_GLOBS',
                               self._patched_globs()):
            self.assertEqual([101, 102, 204], resources_main._sf_daemon_pids())

    def test_pids_deduplicated_across_hierarchies(self):
        self._write_cgroup_procs('v2', 'sf-database.service', [101])
        self._write_cgroup_procs('v1', 'sf-database.service', [101])
        with mock.patch.object(resources_main, 'SF_UNIT_CGROUP_GLOBS',
                               self._patched_globs()):
            self.assertEqual([101], resources_main._sf_daemon_pids())

    def test_blank_lines_and_missing_hierarchy_ignored(self):
        unit_dir = os.path.join(self.tempdir, 'v2/sf-api.service')
        os.makedirs(unit_dir)
        with open(os.path.join(unit_dir, 'cgroup.procs'), 'w') as f:
            f.write('42\n\n')
        with mock.patch.object(resources_main, 'SF_UNIT_CGROUP_GLOBS',
                               self._patched_globs()):
            self.assertEqual([42], resources_main._sf_daemon_pids())

    def test_no_units_present(self):
        with mock.patch.object(resources_main, 'SF_UNIT_CGROUP_GLOBS',
                               self._patched_globs()):
            self.assertEqual([], resources_main._sf_daemon_pids())


class CollectProcessMetricsTestCase(base.ShakenFistTestCase):
    def _fake_process(self, name, age, cpu_seconds):
        p = mock.MagicMock()
        p.name.return_value = name
        p.create_time.return_value = time.time() - age
        p.cpu_times.return_value = mock.Mock(user=cpu_seconds, system=0.0)
        return p

    def test_metrics_scoped_to_enumerated_pids(self):
        procs = {
            100: self._fake_process('sf-database', 1000, 10.0),
            200: self._fake_process('sf-cleaner', 30, 1.0),
            300: self._fake_process('sf-queues', 1000, 10.0),
        }

        def _process(pid):
            if pid == 400:
                raise psutil.NoSuchProcess(pid)
            return procs[pid]

        n = mock.MagicMock()
        with mock.patch.object(resources_main, '_sf_daemon_pids',
                               return_value=[100, 200, 300, 400]), \
                mock.patch.object(resources_main.psutil, 'Process',
                                  side_effect=_process):
            metrics = resources_main._collect_process_metrics(n)

        # The long-running daemon is measured, the young process and the
        # queue workers are not, and a pid which exited between enumeration
        # and measurement is skipped.
        self.assertIn('process_cpu_time_sf_database', metrics)
        self.assertIn('process_age_sf_database', metrics)
        self.assertIn('process_cpu_fraction_sf_database', metrics)
        self.assertEqual(3, len(metrics))
        self.assertAlmostEqual(
            0.01, metrics['process_cpu_fraction_sf_database'], places=3)
        n.add_event.assert_not_called()

    def test_cpu_hog_emits_event(self):
        hog = self._fake_process('sf-net', 100, 50.0)
        n = mock.MagicMock()
        with mock.patch.object(resources_main, '_sf_daemon_pids',
                               return_value=[100]), \
                mock.patch.object(resources_main.psutil, 'Process',
                                  return_value=hog):
            metrics = resources_main._collect_process_metrics(n)

        self.assertGreater(metrics['process_cpu_fraction_sf_net'], 0.25)
        self.assertEqual(1, n.add_event.call_count)
        self.assertIn('sf_net is a CPU hog', n.add_event.call_args[0][1])


class ShouldPollDomainsTestCase(base.ShakenFistTestCase):
    """The poll gate, with an injected clock and no libvirt connection."""

    def test_polls_when_the_interval_has_elapsed(self):
        self.assertTrue(resources_main._should_poll_domains(1000.0, 1005.0))

    def test_does_not_poll_inside_the_interval(self):
        self.assertFalse(resources_main._should_poll_domains(1000.0, 1004.9))

    def test_polls_on_the_first_iteration(self):
        # The daemon starts with no poll history at all, which must not be
        # mistaken for "polled at the epoch, so never poll again".
        self.assertTrue(resources_main._should_poll_domains(0, 1000.0))


class ShouldPublishMetricsTestCase(base.ShakenFistTestCase):
    """The publish gate, with an injected clock, no libvirt connection and no
    database. Everything the cadence decides is decided here."""

    def test_first_call_with_no_history_publishes(self):
        # Daemon startup: no publish has happened and no poll has run yet.
        self.assertTrue(resources_main._should_publish_metrics(
            0, None, None, 1000.0))

    def test_first_poll_publishes(self):
        # The first observation has nothing to compare against, so it is
        # treated as a change. That costs one extra publish per daemon start
        # and closes the window where the row published at startup is stale
        # but we have no earlier set to notice it against.
        self.assertTrue(resources_main._should_publish_metrics(
            1000.0, None, {17, 18}, 1005.0))

    def test_unchanged_set_inside_the_interval_does_not_publish(self):
        self.assertFalse(resources_main._should_publish_metrics(
            1000.0, {17, 18}, {17, 18}, 1005.0))

    def test_changed_set_inside_the_interval_publishes(self):
        # The case the phase exists for: an instance was deleted two seconds
        # after the last publish, and the measurement must not wait for the
        # interval to expire.
        self.assertTrue(resources_main._should_publish_metrics(
            1000.0, {17, 18}, {17}, 1002.0))

    def test_same_size_different_membership_publishes(self):
        # A poll interval can easily contain one delete and one create during
        # a CI teardown-and-recreate, leaving the count identical and the
        # capacity picture completely different. Comparing lengths rather than
        # membership would miss this, and the create half is exactly where a
        # stale low measurement lets the scheduler over-admit.
        self.assertTrue(resources_main._should_publish_metrics(
            1000.0, {17, 18}, {18, 19}, 1002.0))

    def test_interval_elapsed_with_unchanged_set_publishes(self):
        self.assertTrue(resources_main._should_publish_metrics(
            1000.0, {17, 18}, {17, 18}, 1060.0))

    def test_a_publish_resets_the_interval(self):
        # A change-triggered publish is a publish, so the caller records it as
        # last_metrics and the next interval runs from the change rather than
        # from the previous tick. Publishing at 1000, then again on a change at
        # 1010, means the next unchanged-set publish is due at 1070 and not at
        # 1060.
        self.assertTrue(resources_main._should_publish_metrics(
            1000.0, {17, 18}, {17}, 1010.0))
        self.assertFalse(resources_main._should_publish_metrics(
            1010.0, {17}, {17}, 1060.0))
        self.assertTrue(resources_main._should_publish_metrics(
            1010.0, {17}, {17}, 1070.0))

    def test_no_poll_this_tick_falls_through_to_the_interval(self):
        # Most ticks do not poll, because the loop ticks at 1 s and the poll
        # interval is 5 s.
        self.assertFalse(resources_main._should_publish_metrics(
            1000.0, {17, 18}, None, 1003.0))
        self.assertTrue(resources_main._should_publish_metrics(
            1000.0, {17, 18}, None, 1060.0))

    def test_a_failed_poll_does_not_publish_a_fabricated_zero(self):
        # A poll which raised is reported as None, not as an empty set. An
        # empty set would look like every domain on the node vanishing at once
        # -- a publish on the strength of a fabrication, and then a second
        # publish when the next successful poll appeared to repopulate the
        # node.
        self.assertFalse(resources_main._should_publish_metrics(
            1000.0, {17, 18}, None, 1005.0))
        self.assertTrue(resources_main._should_publish_metrics(
            1000.0, {17, 18}, set(), 1005.0))

    def test_settle_pending_publishes_on_the_next_poll(self):
        # The last publish followed a change, and may have caught a domain
        # part way through starting. The next poll republishes even though
        # the set has not moved again.
        self.assertTrue(resources_main._should_publish_metrics(
            1000.0, {17}, {17}, 1005.0, settle_pending=True))

    def test_settle_pending_waits_for_a_poll(self):
        # A tick with no poll has not looked at libvirt again, so it cannot
        # settle anything.
        self.assertFalse(resources_main._should_publish_metrics(
            1000.0, {17}, None, 1003.0, settle_pending=True))


class RunInnerCadenceTestCase(base.ShakenFistTestCase):
    """The wiring: _run_inner() must actually act on the cadence decision.

    The pure gates above say what should happen; these drive the loop with
    _get_stats and the libvirt connection mocked to prove that it does."""

    def _drive(self, poll_results, iterations=3, clock_step=5,
               stats_side_effect=None):
        m = resources_main.Monitor.__new__(resources_main.Monitor)
        m.abort_path = '/nonexistent-abort-path'
        m.last_logged_resources = 0
        m.wait_for_nodelock = mock.MagicMock()
        m._get_stats = mock.MagicMock(
            return_value={'cpu_total_instance_vcpus': 2},
            side_effect=stats_side_effect)

        clock = FakeClock(1000.0)
        # The loop's own pacing call is where time passes in this test.
        m.idle = mock.MagicMock(side_effect=lambda _: clock.advance(clock_step))

        lc = mock.MagicMock()
        lc.get_active_domain_ids.side_effect = poll_results
        self.connection = mock.MagicMock()
        self.connection.return_value.__enter__.return_value = lc

        init = mock.MagicMock()
        init.children.return_value = []

        with mock.patch.object(resources_main.time, 'time', clock), \
                mock.patch.object(resources_main, 'Gauge'), \
                mock.patch.object(resources_main.util_libvirt,
                                  'LibvirtConnection', self.connection), \
                mock.patch.object(resources_main.mariadb,
                                  'get_all_node_metrics', return_value=[]), \
                mock.patch.object(resources_main.mariadb,
                                  'upsert_node_metrics') as mock_upsert, \
                mock.patch.object(resources_main.Node, 'from_db',
                                  return_value=mock.MagicMock()), \
                mock.patch.object(resources_main.node_health,
                                  'build_for_this_node',
                                  return_value=([], {})), \
                mock.patch.object(resources_main.threading, 'Thread'), \
                mock.patch.object(resources_main.network, 'Networks',
                                  return_value=[]), \
                mock.patch.object(resources_main.psutil, 'Process',
                                  return_value=init), \
                mock.patch.object(resources_main.util_exceptions,
                                  'ignore_exception') as mock_ignore, \
                mock.patch.object(
                    resources_main.daemon, 'check_abort_path',
                    side_effect=[True] * iterations + [False]):
            m._run_inner()

        return mock_upsert, mock_ignore

    def test_vanished_domain_publishes_before_the_interval(self):
        # Two domains at startup, one of them gone five seconds later. The
        # measurement must follow the delete rather than waiting out the
        # sixty second interval, and the poll after it publishes once more
        # to measure the change once it has settled.
        mock_upsert, _ = self._drive([{17, 18}, {17}, {17}])

        self.assertEqual(3, mock_upsert.call_count)
        # upsert_node_metrics(node_uuid, node_name, timestamp, stats)
        published_at = [c[0][2] for c in mock_upsert.call_args_list]
        self.assertEqual([1000.0, 1005.0, 1010.0], published_at)
        self.assertLess(published_at[1] - published_at[0],
                        resources_main.METRICS_PUBLISH_INTERVAL_SECONDS)

    def test_a_change_is_followed_by_exactly_one_settled_publish(self):
        # A stable set, then one domain starting. The start publishes on the
        # poll which sees it and once more on the poll after, then the node
        # goes quiet again. The startup publish is a change from no history,
        # so it is followed by a settled publish too.
        mock_upsert, _ = self._drive(
            [{17}, {17}, {17}, {17, 18}, {17, 18}, {17, 18}], iterations=6)

        published_at = [c[0][2] for c in mock_upsert.call_args_list]
        self.assertEqual([1000.0, 1005.0, 1015.0, 1020.0], published_at)

    def test_unchanged_domains_do_not_publish(self):
        # A stable domain set publishes at startup and once more as the
        # startup publish settles, and then says nothing.
        mock_upsert, _ = self._drive([{17, 18}] * 4, iterations=4)
        self.assertEqual(2, mock_upsert.call_count)

    def test_a_tick_which_does_not_poll_keeps_the_last_domain_set(self):
        # In production idle() advances one second against a five second
        # poll interval, so four ticks in five poll nothing. Those ticks
        # must leave last_domains alone: if a tick without a poll reset
        # it, the next poll would compare a real set against nothing,
        # read that as a change, and publish -- fifteen database round
        # trips every five seconds on every node for the life of the
        # cluster, which is the load the publish-on-change design exists
        # to avoid. The other tests here drive the loop at clock_step=5,
        # so every iteration polls and that branch is never taken; this
        # one paces at one second so that it is (issue 4475).
        mock_upsert, _ = self._drive([{17}, {17}, {17}], iterations=11,
                                     clock_step=1)

        # Eleven one-second ticks hold three polls, at 1000, 1005 and
        # 1010, and only two publishes: the startup publish and the one
        # which measures it settled.
        self.assertEqual(3, self.connection.call_count)
        published_at = [c[0][2] for c in mock_upsert.call_args_list]
        self.assertEqual([1000.0, 1005.0], published_at)

    def test_failed_poll_keeps_the_previous_domain_set(self):
        # The third poll raises, after the startup publish has settled. It
        # must not publish, and it must not be recorded as an observation --
        # if it were treated as an empty set the fourth poll would look like
        # two domains appearing and would publish.
        mock_upsert, mock_ignore = self._drive(
            [{17, 18}, {17, 18}, ConnectionError('libvirtd is unwell'),
             {17, 18}], iterations=4)

        self.assertEqual(2, mock_upsert.call_count)
        self.assertEqual(1, mock_ignore.call_count)
        self.assertEqual('resource statistics', mock_ignore.call_args[0][0])

    def test_poll_never_holds_a_connection_across_iterations(self):
        # Each poll opens and closes its own connection rather than caching a
        # handle across the life of the daemon, which a libvirtd restart would
        # silently invalidate.
        self._drive([{17}, {17}, {17}])
        self.assertEqual(3, self.connection.call_count)
        self.assertEqual(3, self.connection.return_value.__exit__.call_count)

    def test_a_failing_publish_retries_on_the_interval_not_every_tick(self):
        # Issue 5285. _get_stats() raised on every pass for the hour before
        # the host was powered off, and because the interval advanced only
        # after a publish which returned, the gate stayed permanently open:
        # the loop retried once a second and logged a full traceback each
        # time, 3,418 of the 3,419 error events the cluster recorded that
        # night. An attempted publish advances the interval whether or not
        # it succeeded, so seventy one-second ticks hold three attempts --
        # the startup publish, its settle follow-up on the next poll, and the
        # one the sixty second interval is due -- and not seventy.
        mock_upsert, mock_ignore = self._drive(
            [{17}] * 70, iterations=70, clock_step=1,
            stats_side_effect=OSError('the blob store is gone'))

        self.assertEqual(3, mock_ignore.call_count)
        self.assertEqual('resource statistics', mock_ignore.call_args[0][0])
        mock_upsert.assert_not_called()

    def test_a_failing_publish_still_republishes_when_the_set_moves(self):
        # Advancing the interval on the attempt must not mean a node which
        # failed one publish then sits on a stale measurement: a domain
        # starting or stopping still publishes immediately.
        mock_upsert, mock_ignore = self._drive(
            [{17}, {17}, {17, 18}], stats_side_effect=[
                OSError('transient'), mock.DEFAULT, mock.DEFAULT])

        self.assertEqual(1, mock_ignore.call_count)
        # The settle follow-up at 1005 and the change at 1010.
        self.assertEqual(
            [1005.0, 1010.0], [c[0][2] for c in mock_upsert.call_args_list])


class DiskMetricsTestCase(base.ShakenFistTestCase):
    """The disk half of the statistics sweep, and what it does with a path it
    cannot measure (issue 5285)."""

    def setUp(self):
        super().setUp()
        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        self.storage_path = tempdir.name

    def _metrics(self):
        return resources_main._disk_metrics(
            resources_main.util_storage.StorageDirectories(),
            self.storage_path)

    def test_every_subdirectory_is_created_and_reported(self):
        metrics = self._metrics()
        for path in resources_main.STORAGE_SUBDIRECTORIES:
            self.assertTrue(
                os.path.isdir(os.path.join(self.storage_path, path)))
        for key in ['disk_free_sfroot', 'disk_free_blobs', 'disk_free_events',
                    'disk_free_image_cache', 'disk_free_instances',
                    'disk_free_uploads', 'disk_total', 'disk_free',
                    'disk_used']:
            self.assertIn(key, metrics)
        self.assertGreater(metrics['disk_free'], 0)

    def test_an_unmeasurable_path_is_skipped_and_the_rest_published(self):
        # A file where the blob store belongs, which is one of the three
        # states the old makedirs(exist_ok=True) collapsed into a traceback.
        # The node must still publish everything else it can see.
        with open(os.path.join(self.storage_path, 'blobs'), 'w') as f:
            f.write('')
        metrics = self._metrics()

        self.assertNotIn('disk_free_blobs', metrics)
        self.assertIn('disk_free_instances', metrics)
        self.assertIn('disk_free_sfroot', metrics)
        self.assertGreater(metrics['disk_free'], 0)

    def test_a_dead_filesystem_publishes_no_free_space_rather_than_minus_one(
            self):
        # Nothing on this node can be measured at all, which is the sf-1
        # case once the device had left the bus. disk_free is read as a
        # number of bytes, so it has to be zero and not the -1 sentinel the
        # loop starts from -- a consumer reading minus one byte free has no
        # way to tell it from a reading.
        with base.unstatable_path(
                self.storage_path, 5, 'Input/output error'):
            metrics = self._metrics()

        self.assertEqual(0, metrics['disk_free'])
        self.assertEqual(0, metrics['disk_total'])
        self.assertEqual(0, metrics['disk_used'])
        self.assertNotIn('disk_free_blobs', metrics)


class NetworkCounterMetricsTestCase(base.ShakenFistTestCase):
    """The node-wide network counters, including the error and drop figures
    net_io_counters() has always returned and the daemon used to throw away
    (issue 5383)."""

    counters = FakeNetIoCounters(
        bytes_sent=200, bytes_recv=100, packets_sent=20, packets_recv=10,
        errin=1, errout=2, dropin=3, dropout=4)

    def test_every_counter_is_published(self):
        self.assertEqual(
            {'network_read_bytes': 100,
             'network_write_bytes': 200,
             'network_read_errors': 1,
             'network_write_errors': 2,
             'network_read_drops': 3,
             'network_write_drops': 4},
            resources_main._network_counter_metrics(self.counters))

    def test_every_counter_gets_a_rate(self):
        # A counter published without a place in DELTA_COUNTER_METRICS gets
        # no _delta and no per-second rate, and a bare counter is nearly
        # unreadable -- so the two lists must not drift apart.
        for key in resources_main._network_counter_metrics(self.counters):
            self.assertIn(key, resources_main.DELTA_COUNTER_METRICS)


class NetworkInterfaceMetricsTestCase(base.ShakenFistTestCase):
    """The link state of the interfaces this node's traffic depends on,
    published per role rather than per device."""

    def _stats(self, isup=True, duplex=psutil.NIC_DUPLEX_FULL, speed=10000,
               mtu=9000):
        return FakeNicStats(isup=isup, duplex=duplex, speed=speed, mtu=mtu)

    def _metrics(self, if_stats, mesh='eth1', egress='eth0'):
        with mock.patch.object(resources_main.config, 'NODE_MESH_NIC', mesh), \
                mock.patch.object(resources_main.config, 'NODE_EGRESS_NIC',
                                  egress):
            return resources_main._network_interface_metrics(if_stats)

    def test_both_roles_are_published(self):
        self.assertEqual(
            {'network_mesh_up': 1,
             'network_mesh_speed_mbits': 10000,
             'network_mesh_duplex': 2,
             'network_mesh_mtu': 9000,
             'network_egress_up': 1,
             'network_egress_speed_mbits': 1000,
             'network_egress_duplex': 2,
             'network_egress_mtu': 1500},
            self._metrics({'eth1': self._stats(),
                           'eth0': self._stats(speed=1000, mtu=1500)}))

    def test_one_nic_in_both_roles_publishes_both(self):
        # The default configuration, where mesh and egress traffic share a
        # device. A consumer reads its role's key either way.
        metrics = self._metrics({'eth0': self._stats()},
                                mesh='eth0', egress='eth0')
        self.assertEqual(1, metrics['network_mesh_up'])
        self.assertEqual(1, metrics['network_egress_up'])

    def test_a_down_interface_reads_zero(self):
        metrics = self._metrics({'eth1': self._stats(isup=False),
                                 'eth0': self._stats()})
        self.assertEqual(0, metrics['network_mesh_up'])
        self.assertEqual(1, metrics['network_egress_up'])

    def test_renegotiated_speed_is_visible(self):
        metrics = self._metrics({'eth1': self._stats(speed=100),
                                 'eth0': self._stats()})
        self.assertEqual(100, metrics['network_mesh_speed_mbits'])

    def test_half_duplex_is_visible(self):
        metrics = self._metrics(
            {'eth1': self._stats(duplex=psutil.NIC_DUPLEX_HALF),
             'eth0': self._stats()})
        self.assertEqual(1, metrics['network_mesh_duplex'])

    def test_a_virtual_nic_is_not_a_degraded_one(self):
        # A virtual NIC reports unknown duplex and no speed because there is
        # no link to negotiate. Published as read, so nothing downstream is
        # tempted to call zero mbits a fault.
        metrics = self._metrics(
            {'eth1': self._stats(duplex=psutil.NIC_DUPLEX_UNKNOWN, speed=0),
             'eth0': self._stats()})
        self.assertEqual(0, metrics['network_mesh_duplex'])
        self.assertEqual(0, metrics['network_mesh_speed_mbits'])
        self.assertEqual(1, metrics['network_mesh_up'])

    def test_an_absent_interface_publishes_nothing(self):
        # NODE_MESH_NIC names a device this node does not have. Omitted
        # entirely, like a disk path we cannot measure: an isup of zero here
        # would read as a NIC which has fallen over.
        metrics = self._metrics({'eth0': self._stats()}, mesh='bond0')
        self.assertEqual(
            [], [k for k in metrics if k.startswith('network_mesh_')])
        self.assertEqual(1, metrics['network_egress_up'])


class AuditNetworkInterfaceChangesTestCase(base.ShakenFistTestCase):
    """A link which changes state writes one audit event, not one a minute,
    and a first reading announces nothing."""

    def _audit(self, metrics, previous_metrics, mesh='eth1', egress='eth0'):
        n = mock.MagicMock()
        with mock.patch.object(resources_main.config, 'NODE_MESH_NIC', mesh), \
                mock.patch.object(resources_main.config, 'NODE_EGRESS_NIC',
                                  egress):
            resources_main._audit_network_interface_changes(
                n, metrics, previous_metrics)
        return n

    def test_link_going_down_is_evented(self):
        n = self._audit({'network_mesh_up': 0}, {'network_mesh_up': 1})
        self.assertEqual(
            ['network mesh link state changed'],
            [c[0][1] for c in n.add_event.call_args_list])
        self.assertEqual(resources_main.EVENT_TYPE_AUDIT,
                         n.add_event.call_args[0][0])
        extra = n.add_event.call_args[1]['extra']
        self.assertEqual('eth1', extra['interface'])
        self.assertEqual(1, extra['previous'])
        self.assertEqual(0, extra['current'])

    def test_renegotiated_speed_is_evented(self):
        n = self._audit({'network_egress_speed_mbits': 100},
                        {'network_egress_speed_mbits': 1000})
        self.assertEqual(
            ['network egress link speed changed'],
            [c[0][1] for c in n.add_event.call_args_list])

    def test_steady_state_is_silent(self):
        n = self._audit(
            {'network_mesh_up': 1, 'network_mesh_speed_mbits': 10000,
             'network_mesh_duplex': 2, 'network_mesh_mtu': 9000},
            {'network_mesh_up': 1, 'network_mesh_speed_mbits': 10000,
             'network_mesh_duplex': 2, 'network_mesh_mtu': 9000})
        n.add_event.assert_not_called()

    def test_first_reading_is_silent(self):
        # The metrics row is deleted when the daemon starts, so the first
        # publish has nothing to compare against. A down NIC then is still
        # published as a metric -- it is not announced as a change, because
        # nothing changed.
        n = self._audit({'network_mesh_up': 0}, {})
        n.add_event.assert_not_called()

    def test_an_absent_interface_is_silent(self):
        # Neither reading has the key, because the device is not here.
        n = self._audit({'network_egress_up': 1}, {'network_egress_up': 1},
                        mesh='bond0')
        n.add_event.assert_not_called()

    def test_a_stringly_typed_previous_reading_still_compares(self):
        # Metrics come back from the database as JSON, so a previous value
        # can arrive as a string.
        n = self._audit({'network_mesh_mtu': 1500},
                        {'network_mesh_mtu': '9000'})
        self.assertEqual(
            ['network mesh link mtu changed'],
            [c[0][1] for c in n.add_event.call_args_list])

    def test_an_unreadable_previous_reading_is_skipped(self):
        # A value which cannot be read as a number is not a transition. The
        # guard sits here because an exception would abandon the whole
        # metrics publish, not just this comparison.
        n = self._audit({'network_mesh_up': 1}, {'network_mesh_up': 'banana'})
        n.add_event.assert_not_called()

    def test_each_role_is_evented_separately(self):
        n = self._audit(
            {'network_mesh_up': 0, 'network_egress_up': 0},
            {'network_mesh_up': 1, 'network_egress_up': 1})
        self.assertEqual(
            ['network mesh link state changed',
             'network egress link state changed'],
            [c[0][1] for c in n.add_event.call_args_list])
