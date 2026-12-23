import importlib
import re
from types import ModuleType
from typing import Any, Iterator, Self
from xml.etree import ElementTree

from shakenfist_utilities import logs  # noreorder

from shakenfist import exceptions


LOG, _ = logs.setup(__name__)
LIBVIRT: ModuleType | None = None

# https://libvirt.org/html/libvirt-libvirt-domain.html#virDomainPausedReason
# Looked up by constant name with a getattr() fallback because older python
# bindings do not define all of these.
PAUSED_REASON_STRINGS = {
    'VIR_DOMAIN_PAUSED_UNKNOWN': 'unknown',
    'VIR_DOMAIN_PAUSED_USER': 'user request',
    'VIR_DOMAIN_PAUSED_MIGRATION': 'migration',
    'VIR_DOMAIN_PAUSED_SAVE': 'save',
    'VIR_DOMAIN_PAUSED_DUMP': 'dump',
    'VIR_DOMAIN_PAUSED_IOERROR': 'i/o error',
    'VIR_DOMAIN_PAUSED_WATCHDOG': 'watchdog',
    'VIR_DOMAIN_PAUSED_FROM_SNAPSHOT': 'from snapshot',
    'VIR_DOMAIN_PAUSED_SHUTTING_DOWN': 'shutting down',
    'VIR_DOMAIN_PAUSED_SNAPSHOT': 'snapshot',
    'VIR_DOMAIN_PAUSED_CRASHED': 'crashed',
    'VIR_DOMAIN_PAUSED_STARTING_UP': 'starting up',
    'VIR_DOMAIN_PAUSED_POSTCOPY': 'post-copy migration',
    'VIR_DOMAIN_PAUSED_POSTCOPY_FAILED': 'post-copy migration failed',
    'VIR_DOMAIN_PAUSED_API_ERROR': 'api error',
}

# https://libvirt.org/html/libvirt-libvirt-domain.html#virDomainShutoffReason
# Looked up by constant name with a getattr() fallback because older python
# bindings do not define all of these.
SHUTOFF_REASON_STRINGS = {
    'VIR_DOMAIN_SHUTOFF_UNKNOWN': 'unknown',
    'VIR_DOMAIN_SHUTOFF_SHUTDOWN': 'shutdown',
    'VIR_DOMAIN_SHUTOFF_DESTROYED': 'destroyed',
    'VIR_DOMAIN_SHUTOFF_CRASHED': 'crashed',
    'VIR_DOMAIN_SHUTOFF_MIGRATED': 'migrated',
    'VIR_DOMAIN_SHUTOFF_SAVED': 'saved',
    'VIR_DOMAIN_SHUTOFF_FAILED': 'failed',
    'VIR_DOMAIN_SHUTOFF_FROM_SNAPSHOT': 'from snapshot',
    'VIR_DOMAIN_SHUTOFF_DAEMON': 'daemon',
}


# The backing chain a disk was created with is stored as the libvirt XML
# fragment which declares it, so whatever writes the fragment and whatever
# reads paths back out of it must agree on its exact spelling. They live
# together here for that reason: a reader with its own regular expression
# answers "nothing is missing" for a fragment it cannot parse, which is
# indistinguishable from the truth and wrong in the dangerous direction.
_BACKING_SOURCE_RE = re.compile(r'<source file="([^"]+)"/>')


def backing_store_xml(backing_chain: list[str], indent: str = '      ') -> str:
    """Render a disk's backing chain as nested libvirt backingStore elements.

    ``backing_chain`` is ordered root first, so its last entry -- the
    disk's own backing file -- becomes the outermost element, with each
    earlier entry nested inside the one after it. That is the nesting
    libvirt expects, and the reason Instance._configure_block_devices()
    reverses the dependency walk before calling this.
    """
    fragment = ''
    for backing_path in backing_chain:
        fragment = (
            f'{indent}<backingStore type="file">\n'
            f'{indent}  <format type="qcow2"/>\n'
            f'{indent}  <source file="{backing_path}"/>\n'
            f'{indent}  {fragment}\n'
            f'{indent}</backingStore>\n'
        )
        indent += '  '
    return fragment.lstrip()


def backing_store_paths(fragment: str | None) -> list[str]:
    """The file paths a backingStore fragment declares.

    In element order, so the disk's own backing file comes first and the
    chain's root comes last -- the reverse of the list
    backing_store_xml() was given, which is the nesting doing its job.
    """
    return _BACKING_SOURCE_RE.findall(fragment or '')


def _log_libvirt_error(_ctx: Any, error: Any) -> None:
    """Send libvirt's own error reports to the debug log, not stderr.

    libvirt's default error handler writes every error to stderr ("libvirt:
    Domain Config error : ...") as well as raising it, so an error the caller
    expects and handles, such as asking a powered off domain for runtime
    statistics, still reaches the daemon's journal as an unexplained line.
    The exception carries the same error to the caller, which decides how
    loudly to report it.
    """
    LOG.debug(f'libvirt reported: {error[2] if error else error}')


def is_domain_not_running(e: BaseException) -> bool:
    """True if libvirt refused an operation because the domain is stopped.

    libvirt refuses an operation on a domain in the wrong state with
    VIR_ERR_OPERATION_INVALID, a code shared with every other "not valid in
    this state" refusal, so the message is the only thing which tells this
    refusal apart from the rest. That is why it is a string match, and why
    the match lives here instead of being written out at each of the power
    operations which handle it. For the looser test which only needs the
    code, see LibvirtConnection.is_state_invalid().
    """
    return 'domain is not running' in str(e)


def is_domain_already_running(e: BaseException) -> bool:
    """True if libvirt refused an operation because the domain is running.

    The counterpart of is_domain_not_running(), and a string match for the
    same reason.
    """
    return 'domain is already running' in str(e)


def get_libvirt() -> ModuleType:
    global LIBVIRT

    if not LIBVIRT:
        LIBVIRT = importlib.import_module('libvirt')
        LIBVIRT.registerErrorHandler(_log_libvirt_error, None)

    return LIBVIRT


class LibvirtConnection():
    def __init__(self) -> None:
        self.libvirt: ModuleType | None = None
        self.conn: Any = None

    def __enter__(self) -> Self:
        self.libvirt = get_libvirt()
        self.conn = self.libvirt.open('qemu:///system')
        return self

    def __exit__(self, *args: Any) -> None:
        if self.conn:
            self.conn.close()
            self.conn = None

    def get_domain_from_sf_uuid(self, u: str) -> Any:
        try:
            return self.conn.lookupByName(f'sf:{u}')
        except self.libvirt.libvirtError as e:
            LOG.with_fields({'instance_uuid': u}).debug(
                f'SF libvirt domain not found: {e}')
            return None

    def is_domain_gone(self, e: BaseException) -> bool:
        """True if e is libvirt saying the domain no longer exists.

        Listing domains and then asking each one about itself races with a
        delete: the domain can be undefined between the two calls, and
        libvirt then raises VIR_ERR_NO_DOMAIN. That is an ordinary outcome
        for a caller walking the domains on a node, not a failure.
        """
        return (isinstance(e, self.libvirt.libvirtError) and
                e.get_error_code() == self.libvirt.VIR_ERR_NO_DOMAIN)

    def is_state_invalid(self, e: BaseException) -> bool:
        """True if e is libvirt refusing a call because of the domain's state.

        Runtime queries (CPU, block and interface statistics) on an inactive
        domain raise VIR_ERR_OPERATION_INVALID. That code means "not valid in
        this state" in general, so only use this around calls whose only
        state requirement is a running domain. Where the specific refusal
        matters, match the message with is_domain_not_running() or
        is_domain_already_running() instead.
        """
        return (isinstance(e, self.libvirt.libvirtError) and
                e.get_error_code() == self.libvirt.VIR_ERR_OPERATION_INVALID)

    def extract_power_state(self, domain: Any) -> str:
        state, _ = domain.state()
        if state == self.libvirt.VIR_DOMAIN_SHUTOFF:
            return 'off'

        if state == self.libvirt.VIR_DOMAIN_CRASHED:
            return 'crashed'

        if state in [self.libvirt.VIR_DOMAIN_PAUSED,
                     self.libvirt.VIR_DOMAIN_PMSUSPENDED]:
            return 'paused'

        # Covers all "running states": BLOCKED, NOSTATE,
        # RUNNING, SHUTDOWN
        return 'on'

    def is_paused_ioerror(self, domain: Any) -> bool:
        """True if qemu paused this domain because a disk operation failed.

        The pause reason is what distinguishes an operator pause
        (VIR_DOMAIN_PAUSED_USER) from qemu stopping the guest because a
        disk operation failed (VIR_DOMAIN_PAUSED_IOERROR, produced by
        error_policy='stop' in the domain XML and by qemu's default
        ENOSPC write error handling). The sf-6 blob NVMe failure of
        July 2026 ran for six hours with guests taking EIO while we
        polled the bare state enum and saw only "running" -- the reason
        code is how a storage failure becomes visible to the poller.

        Compared as raw libvirt enums so that this safety critical
        decision never depends on the display strings rendered by
        extract_pause_reason().
        """
        state, reason = domain.state()
        return (state == self.libvirt.VIR_DOMAIN_PAUSED and
                reason == getattr(
                    self.libvirt, 'VIR_DOMAIN_PAUSED_IOERROR', None))

    def extract_pause_reason(self, domain: Any) -> str | None:
        """Return a human readable pause reason, or None if not paused.

        Display only: control flow decisions (is this an I/O error
        pause?) must use is_paused_ioerror(), which compares the raw
        libvirt enums rather than these rendered strings.
        """
        state, reason = domain.state()
        if state != self.libvirt.VIR_DOMAIN_PAUSED:
            return None

        for const, pretty in PAUSED_REASON_STRINGS.items():
            if reason == getattr(self.libvirt, const, None):
                return pretty
        return f'unrecognised reason {reason}'

    def is_shutoff_failed(self, domain: Any) -> bool:
        """True if libvirt shut this domain off because it failed to start.

        VIR_DOMAIN_SHUTOFF_FAILED means the domain was asked to start and
        could not, so the guest never ran. That is not a power off, and
        recording one is what left every instance on a rebooted
        hypervisor powered off (issue 4625): libvirtd starts its
        autostart domains while it starts itself, which is before
        sf-queues has recreated the node's br-vxlan-* bridges, so a
        domain on a Shaken Fist network fails there every time.

        Compared as raw libvirt enums so that this decision never depends
        on the display strings rendered by extract_shutoff_reason().
        """
        state, reason = domain.state()
        return (state == self.libvirt.VIR_DOMAIN_SHUTOFF and
                reason == getattr(
                    self.libvirt, 'VIR_DOMAIN_SHUTOFF_FAILED', None))

    def extract_shutoff_reason(self, domain: Any) -> str | None:
        """Return a human readable shutoff reason, or None if not shutoff.

        Display only: the one control flow decision taken on a shutoff
        reason (did this domain fail to start?) uses is_shutoff_failed(),
        which compares the raw libvirt enums rather than these rendered
        strings. Every other inactive domain is recorded as off whatever
        this says: a killed qemu is recoverable by a power on, and
        libvirt may not keep the reason across a libvirtd restart. See
        docs/operator_guide/power_states.md.
        """
        state, reason = domain.state()
        if state != self.libvirt.VIR_DOMAIN_SHUTOFF:
            return None

        for const, pretty in SHUTOFF_REASON_STRINGS.items():
            if reason == getattr(self.libvirt, const, None):
                return pretty
        return f'unrecognised reason {reason}'

    def extract_disk_errors(self, domain: Any) -> dict[str, str]:
        """Per-disk error state via virDomainGetDiskErrors.

        Returns a dict of disk alias (vda etc) to error description for
        disks the hypervisor considers errored; healthy disks are
        omitted. Best effort: a libvirt error collecting the detail
        returns an empty dict rather than raising, because callers use
        this to enrich an error report, not to decide whether there is
        an error at all.
        """
        error_strings = {
            getattr(self.libvirt, 'VIR_DOMAIN_DISK_ERROR_NONE', 0): None,
            getattr(self.libvirt, 'VIR_DOMAIN_DISK_ERROR_UNSPEC', 1):
                'unspecified error',
            getattr(self.libvirt, 'VIR_DOMAIN_DISK_ERROR_NO_SPACE', 2):
                'no space',
        }

        out: dict[str, str] = {}
        try:
            for disk, code in (domain.diskErrors() or {}).items():
                translated = error_strings.get(
                    code, f'unrecognised error {code}')
                if translated:
                    out[disk] = translated
        except self.libvirt.libvirtError as e:
            LOG.debug(f'Failed to collect disk errors: {e}')
        return out

    def extract_power_state_pretty(self, domain: Any) -> str:
        # For most states we skip the reason code because they don't look
        # super useful. They're in a series of enums with names like
        # VirtDomainCrashedReason as documented at
        # https://libvirt.org/html/libvirt-libvirt-domain.html
        # Paused is the exception: there the reason is the difference
        # between an operator pause and qemu halting the guest on a disk
        # error, so we include it.
        state, _ = domain.state()
        if state == self.libvirt.VIR_DOMAIN_PAUSED:
            return f'paused ({self.extract_pause_reason(domain)})'

        # https://libvirt.org/html/libvirt-libvirt-domain.html#virDomainState
        libvirt_states_to_strings = {
            self.libvirt.VIR_DOMAIN_NOSTATE: 'no state',
            self.libvirt.VIR_DOMAIN_RUNNING: 'running',
            self.libvirt.VIR_DOMAIN_BLOCKED: 'blocked',
            self.libvirt.VIR_DOMAIN_PAUSED: 'paused',
            self.libvirt.VIR_DOMAIN_SHUTDOWN: 'shutdown',
            self.libvirt.VIR_DOMAIN_SHUTOFF: 'shutoff',
            self.libvirt.VIR_DOMAIN_CRASHED: 'crashed',
            self.libvirt.VIR_DOMAIN_PMSUSPENDED: 'power management suspended'
        }
        return libvirt_states_to_strings[state]

    def define_xml(self, xml: str) -> Any:
        return self.conn.defineXML(xml)

    def get_active_domain_ids(self) -> set[int]:
        """Cheap active domain id set, for change detection only.

        A single listDomainsID() call. get_active_sf_domains() is also
        one libvirt call (listAllDomains()), but it returns domain
        objects and filters them by name; this method needs neither the
        objects nor the filter, because it exists for a 5 second poll
        loop that only needs to know whether the set of running domains
        changed, so it deliberately does not resolve ids to domains.

        Two consequences of skipping that resolution, both accepted:

        - It does not filter to the "sf:" prefix, because filtering
          requires the lookupByID()/name() pair this method exists to
          avoid. A non-SF domain appearing on a hypervisor would
          trigger a spurious publish, which is harmless -- a publish
          is never wrong, only occasionally unnecessary -- and SF
          hypervisors do not run foreign domains.
        - Domain ids are unique within a libvirtd run but reassigned
          across restarts, so a libvirtd restart produces one spurious
          publish. Also harmless, and arguably correct: a metrics
          publish after a libvirtd restart is reasonable behaviour.
        """
        return set(self.conn.listDomainsID())

    def _list_sf_domains(self, flags: int) -> Iterator[Any]:
        """One listAllDomains() call, filtered to Shaken Fist domains."""
        for domain in self.conn.listAllDomains(flags):
            if domain.name().startswith('sf:'):
                yield domain

    def get_active_sf_domains(self) -> Iterator[Any]:
        """Shaken Fist domains libvirt considers active: running, paused or
        PM suspended. A powered off domain is not in this list."""
        return self._list_sf_domains(
            self.libvirt.VIR_CONNECT_LIST_DOMAINS_ACTIVE)

    def get_inactive_sf_domains(self) -> Iterator[Any]:
        """Shaken Fist domains which are defined but not running. Our
        domains are persistent, so a powered off instance is here."""
        return self._list_sf_domains(
            self.libvirt.VIR_CONNECT_LIST_DOMAINS_INACTIVE)

    def get_all_domain_uuids(self) -> set[str]:
        """Every defined domain's uuid, active or inactive.

        Deliberately not filtered to "sf:" domains, unlike
        get_active_sf_domains() and get_inactive_sf_domains() above: the
        apparmor sweep uses this to decide which profiles are safe to
        remove, and must not remove the profile of a foreign (non-sf:)
        domain just because it is not one of ours.
        """
        return {d.UUIDString() for d in self.conn.listAllDomains(0)}

    def get_cpu_map(self) -> tuple[int, int, list[bool]]:
        return self.conn.getCPUMap()

    def get_max_vcpus(self) -> int:
        return self.conn.getMaxVcpus(None)

    def get_memory_stats(self) -> dict[str, int]:
        return self.conn.getMemoryStats(
            self.libvirt.VIR_NODE_MEMORY_STATS_ALL_CELLS)

    def get_screenshot(self, instance_uuid: str, dest_path: str) -> None:
        domain = self.get_domain_from_sf_uuid(instance_uuid)
        stream = self.conn.newStream()

        # The numeric argument here is the display number. We just assume there
        # is only one for now.
        domain.screenshot(stream, 0)

        with open(dest_path, 'wb') as f:
            while d := stream.recv(262120):
                f.write(d)

        stream.finish()

    def send_keys(self, instance_uuid: str, chords: list[list[int]],
                  hold_ms: int) -> None:
        """Press chords of Linux keycodes on a domain's emulated keyboard.

        Each chord is pressed together and released before the next one,
        which is what virDomainSendKey() does with a keycode list. hold_ms
        is libvirt's holdtime: qemu delays the following key events by it,
        so a console too slow to keep up is a caller choosing a larger
        value rather than this method sleeping in an API worker.

        NoDomainException means there is no *running* domain to type at,
        whether because none is defined or because the one which is
        defined is not running.
        """
        domain = self.get_domain_from_sf_uuid(instance_uuid)
        if not domain:
            raise exceptions.NoDomainException(instance_uuid)

        for chord in chords:
            try:
                domain.sendKey(self.libvirt.VIR_KEYCODE_SET_LINUX, hold_ms,
                               chord, len(chord), 0)
            except self.libvirt.libvirtError as e:
                # A defined but powered off domain refuses with
                # VIR_ERR_OPERATION_INVALID, and so does one destroyed
                # between the lookup above and this call. The guard sits
                # where the refusal is raised rather than on a prior
                # isActive(), which would leave that race open.
                if self.is_state_invalid(e):
                    raise exceptions.NoDomainException(instance_uuid)
                raise


def extract_hypervisor_devices(domain: Any) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = {
        'disk': [],
        'network': [],
    }

    tree = ElementTree.fromstring(domain.XMLDesc())
    devices = tree.find('devices')
    for child in devices:
        if child.tag == 'disk':
            disk_xml = child.find('target')
            if disk_xml is not None:
                disk_device = disk_xml.attrib.get('dev')
                out['disk'].append(disk_device)

        if child.tag == 'interface':
            mac_xml = child.find('mac')
            mac_address = None
            if mac_xml is not None:
                mac_address = mac_xml.attrib.get('address')

            iface_xml = child.find('target')
            hypervisor_interface = None
            if iface_xml is not None:
                hypervisor_interface = iface_xml.attrib.get('dev')

            if mac_address and hypervisor_interface:
                out['network'].append((mac_address, hypervisor_interface))

    return out


def extract_statistics(domain: Any) -> dict[str, Any]:
    libvirt = get_libvirt()
    devices = extract_hypervisor_devices(domain)
    raw_stats = domain.getCPUStats(True)

    out: dict[str, Any] = {
        'cpu usage': {
            'cpu time ns': raw_stats[0]['cpu_time'],
            'system time ns': raw_stats[0]['system_time'],
            'user time ns': raw_stats[0]['user_time']
        },
        'memory usage': {},
        'disk usage': {},
        'network usage': {}
    }

    # Memory statistics come from the balloon driver. The host side
    # values (actual, rss) are always available, but the guest internal
    # values (unused, available, swap in/out, faults) require a virtio
    # memballoon with a stats collection period in the domain XML and a
    # guest driver which reports them, so default anything missing.
    try:
        mem_stats = domain.memoryStats()
        out['memory usage'] = {
            'actual kb': mem_stats.get('actual', 0),
            'rss kb': mem_stats.get('rss', 0),
            'unused kb': mem_stats.get('unused', 0),
            'available kb': mem_stats.get('available', 0),
            'swap in kb': mem_stats.get('swap_in', 0),
            'swap out kb': mem_stats.get('swap_out', 0),
            'major fault': mem_stats.get('major_fault', 0),
            'minor fault': mem_stats.get('minor_fault', 0),
        }
    except libvirt.libvirtError as e:
        LOG.debug(f'Failed to collect memory statistics: {e}')

    for disk_device in devices['disk']:
        raw_stats = domain.blockStats(disk_device)
        out['disk usage'][disk_device] = {
            'read requests': raw_stats[0],
            'read bytes': raw_stats[1],
            'write requests': raw_stats[2],
            'write bytes': raw_stats[3],
            'errors': raw_stats[4],
        }

        # Capacity is the logical disk size the guest sees, allocation
        # is the space used within the image, and physical is the host
        # disk space consumed (sparse files and qcow2 images can make
        # these differ). Media-less devices (an empty cdrom) have no
        # block info.
        try:
            block_info = domain.blockInfo(disk_device)
            out['disk usage'][disk_device].update({
                'capacity bytes': block_info[0],
                'allocation bytes': block_info[1],
                'physical bytes': block_info[2],
            })
        except libvirt.libvirtError as e:
            LOG.with_fields({'disk_device': disk_device}).debug(
                f'Failed to collect block info: {e}')

    for mac_address, hypervisor_interface in devices['network']:
        raw_stats = domain.interfaceStats(hypervisor_interface)
        out['network usage'][mac_address] = {
            'read bytes': raw_stats[0],
            'read packets': raw_stats[1],
            'read errors': raw_stats[2],
            'read drops': raw_stats[3],
            'write bytes': raw_stats[4],
            'write packets': raw_stats[5],
            'write errors': raw_stats[6],
            'write drops':  raw_stats[7]
        }

    return out
