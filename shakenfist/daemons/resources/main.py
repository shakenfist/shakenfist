import glob
import math
import os
import platform
import re
import threading
import time

import psutil
from prometheus_client import Gauge
from prometheus_client import start_http_server
from shakenfist_utilities import logs  # noreorder

from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist import instance
from shakenfist import node_health
from shakenfist.network import network
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import EVENT_TYPE_RESOURCES
from shakenfist.constants import EVENT_TYPE_STATUS
from shakenfist.constants import EVENT_TYPE_USAGE
from shakenfist.constants import get_object_class
from shakenfist.constants import METRICS_DELTA_PER_SECOND_SUFFIX
from shakenfist.constants import OBJECT_NAMES_TO_CLASSES
from shakenfist.daemons import daemon
from shakenfist.exceptions import ProcessExecutionError
from shakenfist.node import Node
from shakenfist.operations.baseoperation import get_all_background_node_queues
from shakenfist.operations.baseoperation import get_all_network_queues
from shakenfist.operations.baseoperation import get_node_network_queues
from shakenfist.operations.baseoperation import get_node_user_facing_node_queues
from shakenfist.util import concurrency as util_concurrency
from shakenfist.util import exceptions as util_exceptions
from shakenfist.util import libvirt as util_libvirt
from shakenfist.util import network as util_network
from shakenfist.util import storage as util_storage


LOG, _ = logs.setup(__name__)


# /usr/bin/kvm -name guest=sf:ec069949-eb19-4f7a-aaf2-a6020c877b95,...
LIBVIRT_KVM_CMDLINE_RE = re.compile('.* guest=sf:([a-z0-9\\-]+).*')


def _parse_cpu_list(cpu_list):
    # Parse the kernel's CPU list format ('0-15', '0-3,8-11', '5') into a
    # list of CPU (thread) numbers.
    cpus = []
    for chunk in cpu_list.strip().split(','):
        if not chunk:
            continue
        if '-' in chunk:
            start, end = chunk.split('-')
            cpus.extend(range(int(start), int(end) + 1))
        else:
            cpus.append(int(chunk))
    return cpus


def _count_physical_cores(thread_ids, sysfs_root='/sys'):
    # A physical core's threads share a topology core_id; dedup to count
    # cores without assuming how many threads each core has.
    core_ids = set()
    for t in thread_ids:
        with open(f'{sysfs_root}/devices/system/cpu/cpu{t}/topology/core_id') as f:
            core_ids.add(int(f.read().strip()))
    return len(core_ids)


def _get_hybrid_core_counts(sysfs_root='/sys'):
    """Return performance and efficiency core counts on hybrid CPUs.

    On Intel hybrid parts /sys/devices/cpu_core/cpus and
    /sys/devices/cpu_atom/cpus list the threads of the performance and
    efficiency cores respectively. Returns an empty dict on non-hybrid
    hardware (paths absent) or on any parse failure -- these fields are
    informational and nothing in scheduling consumes them yet.
    """
    core_path = os.path.join(sysfs_root, 'devices/cpu_core/cpus')
    atom_path = os.path.join(sysfs_root, 'devices/cpu_atom/cpus')
    if not (os.path.exists(core_path) and os.path.exists(atom_path)):
        return {}

    try:
        with open(core_path) as f:
            performance_threads = _parse_cpu_list(f.read())
        with open(atom_path) as f:
            efficiency_threads = _parse_cpu_list(f.read())
        return {
            'cpu_cores_performance': _count_physical_cores(
                performance_threads, sysfs_root=sysfs_root),
            'cpu_cores_efficiency': _count_physical_cores(
                efficiency_threads, sysfs_root=sysfs_root),
        }
    except Exception as e:
        util_exceptions.ignore_exception('hybrid cpu topology', e)
        return {}


def _compute_reservations(cpu_cores, cpu_threads, cpu_reservation_threads,
                          ram_reservation_gb, memory_total_mb):
    """Compute schedulable capacity after the node's reservations.

    The CPU reservation is a single absolute per-node value expressed in
    hardware threads, subtracted directly from the thread count scheduling
    accounts in. The informational cpu_cores_reserved metric is derived
    back into physical cores at ceil(threads / cores) threads per core,
    which errs conservative on hybrid parts where threads-per-core is an
    average.

    The memory reservation is capped at half the machine so that a small
    node carrying every role (the single-node deployment case) can still
    schedule instances -- the analogue of cpu_schedulable's floor of one.
    It also bounds an oversized operator override.

    Both clamps are deliberate failure modes, but they must not be silent
    ones: a node reserving all of its threads would otherwise publish
    cpu_schedulable 1 and be indistinguishable from a node with one
    genuinely spare thread (issue 4201). The *_reservation_clamped
    booleans say a published value is a clamp floor or cap rather than
    the configured reservation's arithmetic.
    """
    memory_reserved_mb = int(ram_reservation_gb * 1024)
    memory_reservation_clamped = bool(
        memory_total_mb and memory_reserved_mb > memory_total_mb // 2)
    if memory_reservation_clamped:
        memory_reserved_mb = memory_total_mb // 2

    threads_per_core = math.ceil(cpu_threads / cpu_cores)
    cpu_cores_reserved = math.ceil(cpu_reservation_threads / threads_per_core)
    return {
        'cpu_cores_reserved': cpu_cores_reserved,
        'cpu_schedulable': max(1, cpu_threads - cpu_reservation_threads),
        'cpu_cores_schedulable': max(1, cpu_cores - cpu_cores_reserved),
        'cpu_reservation_clamped': cpu_reservation_threads >= cpu_threads,
        'memory_reserved_mb': memory_reserved_mb,
        'memory_reservation_clamped': memory_reservation_clamped,
    }


# How often the resources daemon looks at the set of running domains, and the
# longest it will go without publishing a metrics row regardless of whether
# anything changed. Five seconds is the largest poll interval which still turns
# "a capacity measurement up to sixty seconds stale" into "up to five seconds
# plus a publish", and it divides the publish interval evenly.
DOMAIN_POLL_INTERVAL_SECONDS = 5
METRICS_PUBLISH_INTERVAL_SECONDS = 60


# The cadence decision lives here, outside the daemon loop, so it can be
# exercised with an injected clock and no libvirt connection -- the same reason
# _compute_reservations() above is a function rather than inline arithmetic.
# It is two functions rather than one because the two answers are wanted at two
# different moments: whether to poll must be decided before the poll happens,
# and whether to publish cannot be decided until its result is in hand.
def _should_poll_domains(last_poll: float, now: float) -> bool:
    """Is it time to look at the set of running domains again?"""
    return now - last_poll >= DOMAIN_POLL_INTERVAL_SECONDS


def _should_publish_metrics(last_publish: float, last_domains: set[int] | None,
                            polled_domains: set[int] | None, now: float,
                            settle_pending: bool = False) -> bool:
    """Is it time to publish a metrics row?

    Either because the set of running domains moved since we last looked, or
    because the poll after such a move is due its follow-up publish, or
    because the publish interval has elapsed and the row is due regardless.

    The trigger is set membership, not a count and not a vCPU total. A count
    misses a poll interval which contains one delete and one create -- a
    routine occurrence during a CI teardown-and-recreate, and precisely the
    case where a stale measurement lets the scheduler over-admit. A vCPU total
    buys nothing on top of membership, because Shaken Fist has no CPU hotplug
    path, so a running domain's vCPU count cannot change while it runs.

    polled_domains is None when no poll ran this tick, either because the poll
    interval had not elapsed or because the poll raised. Neither is an
    observation, so neither can trigger a change publish: reading a failed poll
    as "the set became empty" would publish on the strength of a fabrication,
    and would then publish a second time when the next successful poll appeared
    to repopulate the node. A poll which raises does not reach this function at
    all -- it sits inside the same try as this call, so the iteration is
    abandoned and the next tick starts over; it is a poll which did not run,
    because the interval had not elapsed, that arrives here as None.

    settle_pending is true when the last publish was triggered by a change, and
    asks for one more publish on the next poll which ran, even if the set has
    not moved again. libvirt lists a domain as active as soon as its start
    begins, before create() returns, so a poll can catch a domain part way
    through starting: the change publish then enumerates before the start has
    finished, and a domain.info() which fails mid-start is skipped and goes
    uncounted. Without the follow-up nothing republishes until the interval
    elapses, so a measurement taken mid-start would stand for a minute rather
    than five seconds (issue 4394). There is one follow-up, not one per poll
    until the start is seen to finish: a start which outlasts the poll after
    it is still measured mid-start until the interval elapses. A poll which
    did not run cannot settle anything, so None falls through to the interval
    as before.
    """
    if polled_domains is not None:
        if polled_domains != last_domains:
            return True
        if settle_pending:
            return True
    return now - last_publish >= METRICS_PUBLISH_INTERVAL_SECONDS


#: The subdirectories of STORAGE_PATH whose free space this node reports.
#: '' is STORAGE_PATH itself, published as disk_free_sfroot.
STORAGE_SUBDIRECTORIES = [
    '', 'blobs', 'events', 'image_cache', 'instances', 'uploads']


def _disk_metrics(storage_directories, storage_path):
    """The free, total and used space across the paths this node keeps data in.

    A module level function, rather than a stretch of _get_stats(), so that
    what it does with a path it cannot measure can be tested without standing
    up a whole statistics sweep.

    A path which is merely absent is created, because otherwise it would not
    be included in the metrics and things downstream get confused. A path
    which is something else -- a file left in the way, a filesystem which has
    stopped answering stat() -- is named in the log once per change by
    storage_directories and then skipped for as long as the fault lasts, so
    its disk_free_* key is absent from the publish. Every consumer of those
    keys reads a missing one as zero free space and places no new work needing
    that path, which is the right answer for storage we cannot see, and the
    rest of the node's metrics are still published. Before issue 5285 an
    os.makedirs() here raised FileExistsError on a dead mount, which abandoned
    the whole sweep: the node published nothing at all for the last hour of
    its life, and said why only as a traceback once a second.
    """
    metrics = {}
    fsids = []
    minimum = -1
    total = 0
    used = 0

    log_fields = {}
    for path in STORAGE_SUBDIRECTORIES:
        s = storage_directories.statvfs(os.path.join(storage_path, path))
        if s is None:
            continue
        free = s.f_frsize * s.f_bavail

        if s.f_fsid not in fsids:
            total += s.f_frsize * s.f_blocks
            used += s.f_frsize * (s.f_blocks - s.f_bfree)
            if minimum == -1 or free < minimum:
                minimum = free

        if path == '':
            path = 'sfroot'
        metrics['disk_free_%s' % path] = free
        log_fields[path] = free
    LOG.with_fields(log_fields).debug('Disk free')

    # Every probed path failed, so there is no measured free space on this
    # node at all. Zero, not the -1 sentinel: a consumer reads this as a
    # number of bytes, and the honest answer for storage we cannot see is
    # none rather than minus one.
    if minimum == -1:
        minimum = 0

    metrics.update({
        'disk_total': total,
        'disk_free': minimum,
        'disk_used': used,
        'disk_reservation_gb': config.NODE_DISK_RESERVATION_GB
    })
    return metrics


def _audit_reservation_clamps(n, metrics, previous_metrics, memory_total_mb):
    """Emit an audit event when a reservation clamp engages or releases.

    The clamp state is republished as a metric every cycle; the audit
    event is only written on a state transition, so an over-reserved node
    carries one findable event rather than one a minute. A node's metrics
    row is deleted when the daemon starts, so a still-clamped node
    re-records the event once per daemon lifetime.
    """
    for flag, name, extra in [
            ('cpu_reservation_clamped', 'cpu reservation clamp', {
                'cpu_threads': metrics['cpu_threads'],
                'cpu_reservation_threads': config.NODE_CPU_RESERVATION_THREADS,
                'cpu_schedulable': metrics['cpu_schedulable'],
            }),
            ('memory_reservation_clamped', 'memory reservation clamp', {
                'memory_total_mb': memory_total_mb,
                'ram_reservation_gb': config.NODE_RAM_RESERVATION_GB,
                'memory_reserved_mb': metrics['memory_reserved_mb'],
            })]:
        engaged = bool(metrics[flag])
        if engaged == bool(previous_metrics.get(flag, False)):
            continue
        if engaged:
            LOG.with_fields(extra).warning(
                '%s engaged: the configured reservation exceeds what this '
                'node can give up' % name)
        n.add_event(
            EVENT_TYPE_AUDIT,
            '%s %s' % (name, 'engaged' if engaged else 'released'),
            extra=extra)


def _network_counter_metrics(counters):
    """The node-wide network counters, from one net_io_counters() reading.

    The error and drop counters come from the same call as the byte counters
    and say whether the network is working, not merely how much it moved.
    They are node-wide sums, like the bytes: telling one interface's errors
    from another's wants net_io_counters(pernic=True), which would change the
    shape of the two byte counters consumers already read (issue 5383).

    Every key here is a counter and so must also appear in
    DELTA_COUNTER_METRICS, which is what gives it a per-second rate -- a bare
    counter is nearly unreadable, and a published counter with no rate beside
    it is the shape of metric nothing ends up consuming.
    """
    return {
        'network_read_bytes': counters.bytes_recv,
        'network_write_bytes': counters.bytes_sent,
        'network_read_errors': counters.errin,
        'network_write_errors': counters.errout,
        'network_read_drops': counters.dropin,
        'network_write_drops': counters.dropout,
    }


#: The published counters which also get a _delta and a per-second rate.
#: A name here is matched literally against a published metric key, so a
#: typo publishes nothing and raises nothing (issue 3568 was exactly that,
#: on the reading side).
DELTA_COUNTER_METRICS = [
    'disk_read_bytes', 'disk_write_bytes', 'disk_busy_time',
    'network_read_bytes', 'network_write_bytes',
    'network_read_errors', 'network_write_errors',
    'network_read_drops', 'network_write_drops',
]


#: The interfaces whose link health this node reports, named by the role
#: configuration gives them rather than by the device. Two roles, and not
#: every interface psutil can see, because a hypervisor's tap and bridge
#: devices come and go with its instances: a gauge per device would name a
#: Prometheus metric after a device which no longer exists and go on
#: reporting its last reading forever. A node which runs both roles down one
#: NIC publishes the same figures twice, which is cheaper than asking every
#: consumer to work out from configuration which key to read.
INTERFACE_ROLES = ['mesh', 'egress']

#: The link properties published per role, and what a change in each is
#: called in an audit event. isup and duplex are published as integers
#: because every metric becomes a Prometheus gauge; duplex carries psutil's
#: own encoding (0 unknown, 1 half, 2 full), and a virtual NIC reports
#: unknown duplex and a speed of zero because its driver has no link to
#: negotiate, not because it is degraded.
INTERFACE_PROPERTIES = [
    ('up', 'link state'),
    ('speed_mbits', 'link speed'),
    ('duplex', 'link duplex'),
    ('mtu', 'link mtu'),
]


def _role_interfaces():
    return list(zip(INTERFACE_ROLES,
                    [config.NODE_MESH_NIC, config.NODE_EGRESS_NIC]))


def _network_interface_metrics(if_stats=None):
    """The link state of the interfaces this node's traffic depends on.

    A module level function, for the same reason _disk_metrics() is one: an
    interface which configuration names but the kernel does not have is a
    case worth a test without standing up a whole statistics sweep. Such an
    interface publishes no keys at all, following the disk precedent -- a
    published isup of zero would read as a NIC which has fallen over, when
    what has actually happened is that NODE_MESH_NIC names a device which
    was never here.
    """
    if if_stats is None:
        if_stats = psutil.net_if_stats()

    metrics = {}
    for role, nic in _role_interfaces():
        stats = if_stats.get(nic)
        if stats is None:
            LOG.with_fields({'role': role, 'interface': nic}).debug(
                'Configured interface is absent from this node')
            continue
        metrics.update({
            'network_%s_up' % role: 1 if stats.isup else 0,
            'network_%s_speed_mbits' % role: stats.speed,
            'network_%s_duplex' % role: int(stats.duplex),
            'network_%s_mtu' % role: stats.mtu,
        })
    return metrics


def _audit_network_interface_changes(n, metrics, previous_metrics):
    """Emit an audit event when a depended-on interface's link changes.

    Like the reservation clamps above, the state is republished every cycle
    and the event is written only on a transition, so a node with a dead NIC
    carries one findable event rather than one a minute. A property absent
    from either reading is not a transition: the first publish after a
    daemon restart describes the link, it does not announce that it moved,
    and an interface which configuration names but the node does not have
    publishes nothing to compare.
    """
    for role, nic in _role_interfaces():
        for suffix, name in INTERFACE_PROPERTIES:
            key = 'network_%s_%s' % (role, suffix)
            try:
                old = int(previous_metrics[key])
                new = int(metrics[key])
            except (KeyError, TypeError, ValueError):
                continue
            if old == new:
                continue

            extra = {'role': role, 'interface': nic,
                     'previous': old, 'current': new}
            if suffix == 'up' and not new:
                LOG.with_fields(extra).warning(
                    'The %s interface is down' % role)
            n.add_event(
                EVENT_TYPE_AUDIT, 'network %s %s changed' % (role, name),
                extra=extra)


def _safe_metric_name(name):
    name = name.lower()
    return re.sub(r'[^a-z0-9_]', '_', name)


# Every Shaken Fist daemon runs as its own systemd unit named sf-*.service
# (grouped under sf.target), so the set of Shaken Fist processes is the set of
# processes in those units' cgroups. The first glob is the cgroup v2 unified
# hierarchy, the second the cgroup v1 systemd named hierarchy.
SF_UNIT_CGROUP_GLOBS = [
    '/sys/fs/cgroup/system.slice/sf-*.service/cgroup.procs',
    '/sys/fs/cgroup/systemd/system.slice/sf-*.service/cgroup.procs'
]


def _sf_daemon_pids():
    """Return the pids of every process in a sf-*.service systemd unit."""
    pids = set()
    for pattern in SF_UNIT_CGROUP_GLOBS:
        for path in glob.glob(pattern):
            try:
                with open(path) as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            pids.add(int(line))
            except OSError:
                # The unit stopped between the glob and the read.
                continue
    return sorted(pids)


def _emit_process_metrics(p, n):
    if time.time() - p.create_time() < 60:
        # Ignore new processes
        return {}

    if p.name().startswith('sf-queues'):
        # Ignore queue workers
        return {}

    smn = _safe_metric_name(p.name())
    out = {}
    times = p.cpu_times()
    usage = (times.user + times.system)
    age = round(time.time() - p.create_time(), 2)
    out['process_cpu_time_%s' % smn] = usage
    out['process_age_%s' % smn] = age

    fraction = usage / age
    out['process_cpu_fraction_%s' % smn] = fraction
    if fraction > 0.25:
        n.add_event(EVENT_TYPE_STATUS, 'process %s is a CPU hog' % smn,
                    extra={'fraction': fraction})
    return out


def _collect_process_metrics(n):
    """How much CPU time have the Shaken Fist components consumed?

    We enumerate the sf-*.service cgroups rather than walking process
    parentage: each daemon is its own systemd unit, so our parent is systemd
    itself and its children are every service on the node -- including the
    guest VMs under libvirtd (issue 3860).
    """
    process_metrics = {}
    for pid in _sf_daemon_pids():
        try:
            p = psutil.Process(pid)
            with p.oneshot():
                process_metrics.update(_emit_process_metrics(p, n))
        except (psutil.NoSuchProcess, FileNotFoundError):
            ...
    return process_metrics


class Monitor(daemon.Daemon):
    def __init__(self, id):
        super().__init__(id)
        start_http_server(config.RESOURCES_METRICS_PORT)

        self.last_logged_resources = 0

        # Held across passes, because reporting a broken storage path once
        # per change instead of once per pass is what the memo inside it is
        # for (issue 5285).
        self.storage_directories = util_storage.StorageDirectories()

    def _get_stats(self):
        # This periodic sweep can race deletion of this node from the cluster
        # (issue 3591). That is expected, not an error, so suppress the
        # "non-existent object" audit event and skip the sweep entirely --
        # publishing metrics or events for a deleted node would recreate rows
        # for it.
        n = Node.from_db(config.NODE_NAME, suppress_failure_audit=True)
        if not n:
            LOG.info('Skipping stats collection, node absent from database')
            return None

        old_metrics = mariadb.get_node_metrics(config.NODE_UUID) or {}
        timestamp = time.time()

        with util_libvirt.LibvirtConnection() as lc:
            # What's special about this node?
            retval = {
                # is_etcd_master and is_eventlog_node are vestigial
                # (pinned False, removed next release); node_attributes is
                # the authoritative store for role flags, this metrics copy
                # is informational only.
                'is_etcd_master': False,
                'is_hypervisor': config.NODE_IS_HYPERVISOR,
                'is_network_node': config.NODE_IS_NETWORK_NODE,
                'is_eventlog_node': False,
                'is_database_node': config.NODE_IS_DATABASE_NODE,
            }

            # CPU info
            present_cpus, _, available_cpus = lc.get_cpu_map()
            retval.update({
                'cpu_max': present_cpus,
                'cpu_available': available_cpus,
            })

            retval['cpu_max_per_instance'] = lc.get_max_vcpus()

            # CPU topology and system reservations. cpu_cores is physical
            # cores and cpu_threads is logical CPUs (cpu_max above is also
            # logical CPUs, from libvirt, and is retained for compatibility).
            # Scheduling accounts in threads, and the reservation is a single
            # absolute per-node value in threads. psutil can return None for
            # either count, in which case we publish nothing and the
            # scheduler falls back to its unreserved arithmetic for this node.
            cpu_cores = psutil.cpu_count(logical=False)
            cpu_threads = psutil.cpu_count(logical=True)
            if cpu_cores and cpu_threads:
                memory_total_mb = psutil.virtual_memory().total // 1024 // 1024
                retval.update({
                    'cpu_cores': cpu_cores,
                    'cpu_threads': cpu_threads,
                })
                retval.update(_compute_reservations(
                    cpu_cores, cpu_threads,
                    config.NODE_CPU_RESERVATION_THREADS,
                    config.NODE_RAM_RESERVATION_GB,
                    memory_total_mb))
                _audit_reservation_clamps(
                    n, retval, old_metrics.get('metrics', {}),
                    memory_total_mb)
            retval.update(_get_hybrid_core_counts())

            # This is disabled as data we don't currently use
            # for i in range(present_cpus):
            #    per_cpu_stats = conn.getCPUStats(i)
            #    for key in per_cpu_stats:
            #        retval['cpu_core%d_%s' % (i, key)] = per_cpu_stats[key]

            try:
                load_1, load_5, load_15 = psutil.getloadavg()
                retval.update({
                    'cpu_load_1': load_1,
                    'cpu_load_5': load_5,
                    'cpu_load_15': load_15,
                })
            except Exception as e:
                util_exceptions.ignore_exception('load average', e)

            # System memory info, converting bytes to mb
            stats = psutil.virtual_memory()
            retval.update({
                'memory_max': stats.total // 1024 // 1024,
                'memory_available': stats.available // 1024 // 1024
            })

            # libvirt memory info, converting kb to mb
            memory_stats = lc.get_memory_stats()
            retval.update({
                'memory_max_libvirt': memory_stats['total'] // 1024,
                'memory_available_libvirt': memory_stats['free'] // 1024,
            })

            # Kernel Shared Memory (KSM) information. The kernels before Debian 13 and
            # Ubuntu 24.04 (so about 6.8) just had files with numeric values in them.
            # So, we only include files with single line numeric values in them here.
            ksm_details = {}
            for ent in os.listdir('/sys/kernel/mm/ksm'):
                with open('/sys/kernel/mm/ksm/%s' % ent) as f:
                    d = f.read().rstrip()
                    if '\n' in d:
                        continue
                    try:
                        ksm_details[f'memory_ksm_{ent}'] = int(d)
                    except ValueError:
                        pass
            retval.update(ksm_details)

            # Disk info. There could be more than one filesystem here, so we
            # track all of the paths we're fond of.
            retval.update(_disk_metrics(
                self.storage_directories, config.STORAGE_PATH))

            # NOTE(mikal): these are _counters_ -- that is, like gauges in
            # prometheus the numbers continue to increase forever and aren't
            # all that meaningful unless you know the number from last time
            # you read the counter and how long has passed in between.
            disk_counters = psutil.disk_io_counters()
            retval.update({
                'disk_read_bytes': disk_counters.read_bytes,
                'disk_write_bytes': disk_counters.write_bytes,
                'disk_busy_time': disk_counters.busy_time
            })

            retval.update(_network_counter_metrics(psutil.net_io_counters()))

            # Link state as well as traffic, because a counter cannot show
            # it: a NIC which has renegotiated to 100 Mbps is losing nothing
            # and carrying everything slowly.
            retval.update(_network_interface_metrics())
            _audit_network_interface_changes(
                n, retval, old_metrics.get('metrics', {}))

            if old_metrics and 'timestamp' in old_metrics:
                spacing = timestamp - old_metrics['timestamp']
                old_metrics_values = old_metrics.get('metrics', {})
                retval['timestamp_spacing'] = spacing

                for counter in DELTA_COUNTER_METRICS:
                    if counter not in old_metrics_values:
                        continue

                    old_counter_value = int(old_metrics_values[counter])
                    new_counter_value = int(retval[counter])
                    if old_counter_value > new_counter_value:
                        continue

                    delta = new_counter_value - old_counter_value
                    retval[f'{counter}_delta'] = delta
                    retval[counter + METRICS_DELTA_PER_SECOND_SUFFIX] = \
                        delta / spacing
            else:
                LOG.info('Skipping delta metrics as we have no previous reading')

            # Virtual machine consumption info
            total_instances = 0
            total_active_instances = 0
            total_instance_max_memory = 0
            total_instance_actual_memory = 0
            total_instance_vcpus = 0
            total_instance_cpu_time = 0

            # When this measurement looked, on this node's clock. It is taken
            # before the enumeration starts, so a domain whose libvirt start
            # or stop had already returned by this moment is reflected in the
            # figures below. Instance power events record the matching
            # libvirt_returned_at; comparing the two is how a reader tells
            # "this publish has seen my domain change" apart from "this
            # figure moved", which other instances on a shared node can
            # cause on their own.
            retval['domains_enumerated_at'] = time.time()
            for domain in lc.get_active_sf_domains():
                try:
                    active = domain.isActive() == 1
                    if active:
                        _, maxmem, mem, cpus, cpu_time = domain.info()

                    if active:
                        total_instances += 1
                        total_active_instances += 1
                        total_instance_max_memory += maxmem
                        total_instance_actual_memory += mem
                        total_instance_vcpus += cpus
                        total_instance_cpu_time += cpu_time

                except lc.libvirt.libvirtError:
                    # The domain has likely been deleted.
                    pass

            # Queue health statistics
            node_queue_waiting = 0
            node_queue_processing = 0
            node_queue_deferred = 0
            node_background_queue_waiting = 0
            node_background_queue_processing = 0
            node_background_queue_deferred = 0

            def _log_and_update_metrics_for_queue(
                    queue, log_prefix):
                processing, queued, deferred = mariadb.get_work_queue_length(
                    queue)
                LOG.with_fields({
                    'processing': processing,
                    'queued': queued,
                    'deferred': deferred,
                    'queue': queue
                }).debug(f'{log_prefix} queue length')

                safe_metric_queue_name = _safe_metric_name(f'queue_{queue}')
                retval.update({
                    f'{safe_metric_queue_name}_processing': processing,
                    f'{safe_metric_queue_name}_queued': queued,
                    f'{safe_metric_queue_name}_deferred': deferred
                })

                return processing, queued, deferred

            for queue in get_node_user_facing_node_queues(config.NODE_UUID):
                processing, queued, deferred = _log_and_update_metrics_for_queue(
                    queue, 'User facing')

                node_queue_processing += processing
                node_queue_waiting += queued
                node_queue_deferred += deferred

            for queue in get_all_background_node_queues(config.NODE_UUID):
                processing, queued, deferred = _log_and_update_metrics_for_queue(
                    queue, 'Background')

                node_background_queue_processing += processing
                node_background_queue_waiting += queued
                node_background_queue_deferred += deferred

            retval.update({
                'cpu_total_instance_vcpus': total_instance_vcpus,
                'cpu_total_instance_cpu_time': total_instance_cpu_time,
                'memory_total_instance_max': total_instance_max_memory // 1024,
                'memory_total_instance_actual': total_instance_actual_memory // 1024,
                'instances_total': total_instances,
                'instances_active': total_active_instances,
                'node_queue_processing': node_queue_processing,
                'node_queue_waiting': node_queue_waiting,
                'node_queue_deferred': node_queue_deferred,
                'node_background_queue_processing': node_background_queue_processing,
                'node_background_queue_waiting': node_background_queue_waiting,
                'node_background_queue_deferred': node_background_queue_deferred
            })

            # Per-node network queues ({node_uuid}-network-*) are drained by
            # this node's net-worker regardless of whether this node is the
            # network node, so emit their metrics on every node.
            node_network_waiting = 0
            node_network_processing = 0
            node_network_deferred = 0

            for queue in get_node_network_queues(config.NODE_UUID):
                processing, queued, deferred = _log_and_update_metrics_for_queue(
                    queue, 'Per-node network')

                node_network_waiting += queued
                node_network_processing += processing
                node_network_deferred += deferred

            retval.update({
                'node_network_queue_processing': node_network_processing,
                'node_network_queue_waiting': node_network_waiting,
                'node_network_queue_deferred': node_network_deferred
            })

            if config.NODE_IS_NETWORK_NODE:
                # Cluster-wide networknode-* queues are only drained by the
                # network node's net-worker, so only emit those metrics
                # here.  Summing them with the per-node metrics would create a
                # misleading combined total on non-network nodes.
                networknode_waiting = 0
                networknode_processing = 0
                networknode_deferred = 0

                for queue in get_all_network_queues():
                    processing, queued, deferred = _log_and_update_metrics_for_queue(
                        queue, 'Network node')

                    networknode_waiting += queued
                    networknode_processing += processing
                    networknode_deferred += deferred

                retval.update({
                    'networknode_queue_processing': networknode_processing,
                    'networknode_queue_waiting': networknode_waiting,
                    'networknode_queue_deferred': networknode_deferred
                })

            # What object versions do we support?
            for obj in OBJECT_NAMES_TO_CLASSES:
                retval['object_version_%s' % obj] = \
                    get_object_class(obj).current_version

            if time.time() - self.last_logged_resources > 300:
                # Record SF process metrics
                n.process_metrics = _collect_process_metrics(n)

                # What package versions do we have? Debian package versions are
                # a mess and this will need tweaking if other host distributions
                # are added.
                try:
                    vers_out, _ = util_concurrency.execute(
                        ('dpkg-query --show --showformat=\'${Package}==${Version}\\n\' '
                         '--no-pager'),
                        suppress_command_logging=True)
                    versions = {}
                    for line in vers_out.split():
                        package, version = line.split('==')
                        versions[package] = version
                    n.dependency_versions = versions

                    # Some versions are especially important and we make them easier
                    # to lookup
                    for package, attr in [('qemu-utils', 'qemu_version'),
                                          ('libvirt-daemon', 'libvirt_version')]:
                        # Versions like:
                        #     libvirt-daemon==7.0.0-3+deb11u3
                        #     qemu-system-x86==1:5.2+dfsg-11+deb11u3
                        #     xxhash==0.8.0-2
                        ver = versions.get(package, 'none')
                        if ':' in ver:
                            ver = ver.split(':')[1]
                        ver = ver.split('-')[0]
                        ver = ver.split('+')[0]

                        elements = ver.split('.')
                        while len(elements) < 3:
                            elements.append('0')
                        int_elements = [int(x) for x in elements]
                        n.__setattr__(attr, int_elements)

                except ProcessExecutionError:
                    LOG.warning('Failed to lookup package versions')

                # Log resources
                n.add_event(
                    EVENT_TYPE_RESOURCES,
                    'updated node resources and package versions',
                    extra=retval,
                    suppress_event_logging=True)
                self.last_logged_resources = time.time()
            return retval

    def _run_health_checks(self, checks, types_by_identity):
        # Runs in its own daemon thread (see _run_inner). Evaluates the node's
        # storage-dependency health every NODE_HEALTH_CHECK_INTERVAL and, on
        # failure, marks the node errored. Sleeps in one-second slices so it
        # stops promptly when the daemon aborts.
        #
        # The gauge is created once here (re-registering a Gauge name raises)
        # and exposes on the resources metrics port that _run_inner already
        # started -- the scrapeable companion to the health event apply_result
        # records, so a dead-storage node is visible to Prometheus, not only
        # in a node's event history.
        health_gauge = Gauge(
            'node_resource_health',
            "1 if all of this node's storage-dependency health checks pass, "
            'else 0')
        while daemon.check_abort_path(self.abort_path):
            try:
                result = node_health.evaluate(checks, types_by_identity)
                health_gauge.set(1.0 if result.healthy else 0.0)
                # Like _get_stats, this lookup can race deletion of this node
                # from the cluster (issue 3591) -- that's expected, not an
                # audit-worthy error.
                n = Node.from_db(config.NODE_NAME, suppress_failure_audit=True)
                if n:
                    node_health.apply_result(n, result)
            except Exception as e:
                util_exceptions.ignore_exception('node health check', e)

            for _ in range(max(1, config.NODE_HEALTH_CHECK_INTERVAL)):
                if not daemon.check_abort_path(self.abort_path):
                    break
                time.sleep(1)

    def _run_inner(self):
        gauges = {
            'updated_at': Gauge('updated_at', 'The last time metrics were updated')
        }

        # Clear out any old metrics entries for this node.
        for d in mariadb.get_all_node_metrics():
            if (d.get('node_uuid') == config.NODE_UUID
                    or d.get('fqdn') == config.NODE_NAME):
                mariadb.delete_node_metrics(d['node_uuid'])

        # Some versions are static and only looked up at startup
        n = Node.from_db(config.NODE_NAME)
        if not n:
            raise exceptions.NodeShouldExist()

        n.python_version = platform.python_version_tuple()
        n.python_implementation = platform.python_implementation()

        # Node resource health runs in its own thread, not this loop: a probe
        # can block up to the timeout the first time a path hangs (a hard NFS
        # mount blocks rather than erroring), and this loop holds the nodelock
        # and drives metrics -- a stall here would time out other nodelock
        # waiters. The checks are built once from this node's capabilities.
        health_checks, health_types = node_health.build_for_this_node()
        # Provision each probed directory once, here, before the probe thread
        # starts -- so a not-yet-created subdir (e.g. uploads on a node that
        # has never received an upload) is never misread as a MISSING fault,
        # and an ENOENT during probing unambiguously means the store vanished.
        for check in health_checks:
            check.ensure_present()
        threading.Thread(
            target=self._run_health_checks, name='node-health',
            args=(health_checks, health_types), daemon=True).start()

        last_metrics = 0.0
        last_billing = 0
        last_domain_poll = 0.0
        last_domains = None
        settle_pending = False

        def update_metrics():
            stats = self._get_stats()
            if stats is None:
                # The sweep raced deletion of this node; nothing to publish.
                return
            for metric in stats:
                if metric not in gauges:
                    gauges[metric] = Gauge(metric, '')
                gauges[metric].set(stats[metric])

            mariadb.upsert_node_metrics(
                config.NODE_UUID, config.NODE_NAME,
                time.time(), stats)
            gauges['updated_at'].set_to_current_time()

        def emit_billing_statistics():
            if not config.NODE_IS_NETWORK_NODE:
                return

            for n in network.Networks([], prefilter='active'):
                if not n.provide_nat:
                    continue
                if n.state.value in [dbo.STATE_DELETED, dbo.STATE_ERROR]:
                    continue

                interface = 'egr-%06x-o' % n.vxid
                try:
                    n.add_event(
                        EVENT_TYPE_USAGE, 'usage',
                        extra=util_network.get_interface_statistics(interface),
                        suppress_event_logging=True)
                except exceptions.NoInterfaceStatistics as e:
                    LOG.with_fields({'network': n}).info(
                        'Failed to collect network usage: %s' % e)

        def identify_libvirt_processes():
            # KVM processes are owned by init
            init = psutil.Process(1)
            for child in init.children():
                try:
                    with child.oneshot():
                        m = LIBVIRT_KVM_CMDLINE_RE.match(
                            ' '.join(child.cmdline()))
                        if m:
                            instance_uuid = m.group(1)
                            i = instance.Instance.from_db(instance_uuid)
                            if i:
                                i.kvm_pid = child.pid

                except (psutil.NoSuchProcess, FileNotFoundError):
                    ...

        while daemon.check_abort_path(self.abort_path):
            self.wait_for_nodelock()

            try:
                now = time.time()

                # Ask libvirt what is running far more often than we publish.
                # The scheduler's CPU pre-filter charges the larger of the
                # measured and committed vCPU counts, and the committed side is
                # released inside the delete transaction while the measured
                # side is whatever this daemon last published -- so a node which
                # has just been emptied goes on refusing work until the next
                # publish. Asking the cheap question ("did anything start or
                # stop?") often is what lets us keep the expensive answer (a
                # publish, which is fifteen database round trips) rare.
                #
                # The connection is opened and dropped inside the poll rather
                # than held across iterations. A handle cached for the lifetime
                # of the daemon survives a libvirtd restart in name only, and
                # holding one to avoid a connect trades a hang we recover from
                # (the watchdog restarts us) for a stale handle we would not
                # notice.
                polled_domains = None
                if _should_poll_domains(last_domain_poll, now):
                    last_domain_poll = now
                    with util_libvirt.LibvirtConnection() as lc:
                        polled_domains = lc.get_active_domain_ids()

                publish = _should_publish_metrics(
                    last_metrics, last_domains, polled_domains, now,
                    settle_pending)
                # Whether this tick saw a change, decided here while
                # last_domains still holds the previous observation.
                domains_changed = (polled_domains is not None
                                   and polled_domains != last_domains)

                # Only a poll which returned a set updates what we believe is
                # running. A poll which raised does not reach this line at all
                # -- the exception is swallowed below exactly as a metrics
                # failure is -- so the previous observation stands and the next
                # successful poll is compared against real data rather than
                # against an empty set we invented.
                if polled_domains is not None:
                    last_domains = polled_domains

                if publish:
                    # The bookkeeping happens before the publish, not after,
                    # so that it also happens for a publish which fails. Every
                    # publish resets the interval, whichever gate caused it, so
                    # that a change-triggered publish moments before the tick
                    # suppresses the tick instead of being followed by a
                    # near-duplicate -- and a publish which raises is a publish
                    # which was attempted, so it resets the interval too. When
                    # it did not, a _get_stats() which failed every time left
                    # this gate permanently open and the loop retried once a
                    # second for as long as the fault lasted, which is where
                    # the 3,418 identical tracebacks of issue 5285 came from.
                    last_metrics = now
                    # A publish caused by a change asks for one more on the
                    # next poll, to measure the change once it has settled
                    # (see _should_publish_metrics). Any other publish, the
                    # follow-up itself included, asks for nothing more.
                    settle_pending = domains_changed
                    update_metrics()

                if time.time() - last_billing > config.USAGE_EVENT_FREQUENCY:
                    emit_billing_statistics()
                    identify_libvirt_processes()
                    last_billing = time.time()

            except Exception as e:
                util_exceptions.ignore_exception('resource statistics', e)

            self.idle(1)


def main():
    util_exceptions.install_exception_tracking()
    daemon.write_pid_file('resources')
    m = Monitor('resources')

    while not daemon.health_check_nodelock():
        LOG.info('Waiting for nodelock daemon to be healthy')
        time.sleep(1)
    LOG.info('nodelock daemon reports healthy')

    m.run()

    daemon.force_clean_exit()
