# A deliberately very small python daemon which knows how to execute commands
# as root. It only communicates via a unix domain socket with other SF daemons
# on a single node. The protocol on the unix domain socket is binary serialized
# protobufs.

import ipaddress
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import threading
import time

from google.protobuf.message import DecodeError
import psutil
import setproctitle
from shakenfist_utilities import random      # noreorder
from shakenfist_utilities import logs        # noreorder

from shakenfist.config import config
from shakenfist.daemons.daemon import apply_log_level
from shakenfist.daemons.daemon import force_clean_exit
from shakenfist.daemons.daemon import send_systemd_ready
from shakenfist.daemons.daemon import send_systemd_stopping
from shakenfist.daemons.privexec import util as privexec_util
from shakenfist.protos import common_pb2
from shakenfist.protos import privexec_pb2
from shakenfist.util import exceptions as util_exceptions
from shakenfist.util import iptables as util_iptables


LOG, _ = logs.setup(__name__)
SOCKET_PATH = '/srv/shakenfist/.privexec'
EXIT = threading.Event()


def exit_gracefully(sig, _frame):
    # No logging: see tools/check-signal-handlers.py. The main loop logs as it
    # stops.
    if sig == signal.SIGTERM:
        EXIT.set()  # signal-safe: the main loop only calls EXIT.is_set(), which takes no lock


signal.signal(signal.SIGTERM, exit_gracefully)


# Mid-range best effort, equivalent to not specifying a value
IO_PRIORITIES = {
    common_pb2.ExecuteRequest.NORMAL: (2, 4),
    common_pb2.ExecuteRequest.LOW: (2, 7),
    common_pb2.ExecuteRequest.HIGH: (2, 0)
}


# vxlan mesh discovery
MESH_RE = re.compile(r'00:00:00:00:00:00 dst (.*) self permanent')


class VXLANMeshDiscoveryFailure(Exception):
    ...


def ensure_netns_iptables_rule(netns, table, rule):
    """Append an iptables rule inside a network namespace, at most once.

    ``rule`` is the chain name followed by the match and target arguments,
    exactly as they are written after ``-A``. The rule is checked for with
    ``-C`` first, because iptables has no "append if absent" and appending
    unconditionally is not harmless: the first matching rule wins, so a
    duplicate left behind by an earlier attempt masks any later change to
    the rule beside it. ``_add_floating_ip`` installs its DNAT rule
    through here for the same reason.

    A namespace which predates that check can hold several identical
    copies of one of these rules, and this deliberately leaves them
    alone: extra copies of a rule which is byte for byte the one we
    want are inert (the first match wins and they all say the same
    thing), while converging on one copy would mean deleting the rule
    and appending it again, which opens a window with no rule at all.
    That window is unacceptable for ``_add_floating_ip``, which installs
    a live floating address's DNAT through here. A rule we no longer
    believe in is a different matter and
    ``remove_netns_iptables_rule`` drains every copy of it.

    Returns ``(present, error_text)``. ``error_text`` is empty unless
    the append failed, in which case it carries iptables' own complaint
    so the caller can report something more useful than "iptables
    failed".
    """
    base = _netns_iptables_base(netns, table)

    _, _, returncode = privexec_util.command_helper(
        *base, '-C', *rule, failure_is_error=False)
    if returncode == 0:
        return True, ''

    _, stderr, returncode = privexec_util.command_helper(*base, '-A', *rule)
    if returncode != 0:
        return False, (
            f'failed to append {" ".join(rule)} to the {table} table in '
            f'namespace {netns}: {stderr}')
    return True, ''


def _netns_iptables_base(netns, table):
    return [
        privexec_util.locate_command('ip'), 'netns', 'exec', netns,
        privexec_util.locate_command('iptables'), '-w', '10', '-t', table]


# The most copies of one rule we will delete before giving up. A
# namespace should never hold more than a handful, and the bound is here
# so that a command_helper which somehow always reports success cannot
# spin forever.
MAX_DUPLICATE_IPTABLES_RULES = 32


def remove_netns_iptables_rule(netns, table, rule):
    """Delete every copy of an iptables rule inside a network namespace.

    Absence is the desired end state, so a delete which finds nothing to
    delete has succeeded. iptables exits non-zero and says "does a rule
    with that specification exist in that chain?" in that case, which is
    indistinguishable here from any other failure -- and does not need
    to be distinguished, because nothing downstream depends on the rule
    having been present.

    ``-D`` removes one matching rule, not all of them, and one match is
    not enough here. The ``_enable_nat`` this replaced appended its
    rules unconditionally on every network create and every maintain
    driven recreate, so a long lived namespace on an upgraded cluster
    can hold several copies of the rule we no longer believe in.
    Deleting one of them would leave the rest, and no later pass would
    ever look again -- so the loop runs until iptables says there is
    nothing left to remove.

    Returns the number of copies removed, which is zero when the rule
    was not there at all.
    """
    base = _netns_iptables_base(netns, table)
    removed = 0
    while removed < MAX_DUPLICATE_IPTABLES_RULES:
        _, _, returncode = privexec_util.command_helper(
            *base, '-D', *rule, failure_is_error=False)
        if returncode != 0:
            return removed
        removed += 1

    LOG.with_fields({
        'netns': netns,
        'table': table,
        'rule': ' '.join(rule)
    }).warning('Stopped deleting duplicate iptables rules at the bound')
    return removed


# How many gratuitous ARPs announce a new floating address.
GRATUITOUS_ARP_COUNT = 2
ARPING_TRANSMITTED_RE = re.compile(r'^(\d+) packets transmitted', re.MULTILINE)


def _gratuitous_arp_sent(stdout, stderr, returncode):
    """Whether arping sent every announcement, whatever its exit code says.

    Debian's arping (Habets) exits 1 when nothing replies, even after sending
    every packet, and an unsolicited ARP is an announcement which nothing
    replies to. So exit 1 is success when stderr is empty and the summary
    says all the packets went out. A real failure, such as a missing
    interface or network namespace, writes to stderr.
    """
    if returncode == 0:
        return True
    if returncode != 1 or stderr.strip():
        return False
    m = ARPING_TRANSMITTED_RE.search(stdout)
    return m is not None and int(m.group(1)) == GRATUITOUS_ARP_COUNT


# How sf-privexec ends requests still running when it is asked to stop. It
# waits STOP_GRACE seconds for them, then sends the commands they are running
# SIGTERM, then SIGKILL TERM_GRACE seconds later, and gives up KILL_GRACE
# seconds after that. A killed command still produces a reply, so its caller
# hears an exit code rather than a truncated response (#4563). All of it has
# to fit inside the unit's 30 second TimeoutStopSec, or systemd SIGKILLs the
# daemon first and every in-flight caller is cut off.
STOP_GRACE = 20
TERM_GRACE = 5
KILL_GRACE = 2
STOP_POLL = 0.5


class PrivExecJob:
    def __init__(self, conn):
        super().__init__()
        self.conn = conn
        # What this job is doing, for the shutdown log, and the command it is
        # running, so shutdown can end it. Both are None between requests.
        self.task_details = None
        self.process = None

    def _execute(self, request):
        # Wrappers such as ionice and ip netns exec run an executable, not a
        # shell command line. If we have any, the command is quoted and run by
        # an inner shell so that full shell syntax (environment variable
        # prefixes, builtins, pipes and so on) still works, and the wrapper
        # applies to the whole command line rather than its first word. This
        # mirrors the in-guest agent's executor (shakenfist/agent-python#144).
        wrappers = []
        if request.network_namespace != '':
            wrappers.extend([
                privexec_util.locate_command('ip'), 'netns', 'exec',
                request.network_namespace])

        env_variables = {}
        for env_var in request.environment_variables:
            env_variables[env_var.name] = env_var.value
        if not env_variables:
            env_variables = None

        ioclass, iovalue = list(psutil.Process().ionice())
        current_iopriority = (int(ioclass), int(iovalue))
        requested_iopriority = IO_PRIORITIES.get(
            request.io_priority, IO_PRIORITIES[common_pb2.ExecuteRequest.NORMAL])

        if current_iopriority != requested_iopriority:
            wrappers.extend([
                privexec_util.locate_command('ionice'),
                '-c', str(requested_iopriority[0]),
                '-n', str(requested_iopriority[1])])

        working_directory = None
        if request.working_directory != '':
            working_directory = request.working_directory

        command = request.command
        if wrappers:
            command = shlex.join(wrappers + ['/bin/sh', '-c', command])

        start_time = time.time()
        self.task_details = {'request': 'execute_request', 'command': command}
        # Its own session, and so its own process group, so that shutdown can
        # signal everything the command started: the shell does not always
        # exec the command, and a child left running would hold the output
        # pipes open, and communicate() with them, after the shell had died.
        obj = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, close_fds=True, start_new_session=True,
            shell=True, cwd=working_directory, env=env_variables)

        self.process = obj
        try:
            stdout, stderr = obj.communicate(None, timeout=None)
        finally:
            self.process = None
        obj.stdin.close()
        exit_code = obj.returncode

        duration = round(time.time() - start_time, 2)
        LOG.with_fields({
            'request_id': request.request_id,
            'execution_id': request.execution_id,
            'command': command,
            'working_directory': working_directory,
            'environment_variables': env_variables,
            'current_io_priority': current_iopriority,
            'requested_io_priority': requested_iopriority,
            'exit_code': exit_code,
            'duration': duration
        }).debug('Executed command')

        return privexec_pb2.PrivExecReply(
            execute_reply=common_pb2.ExecuteReply(
                stdout=stdout,
                stderr=stderr,
                exit_code=exit_code,
                request_id=request.request_id,
                execution_id=request.execution_id,
                execution_seconds=duration
            )
        )

    def _hash_file(self, req):
        log = LOG.with_fields({
            'path': req.path,
            'algorithm': req.algorithm
        })

        hash_commands = {
            privexec_pb2.HashAlgorithm.SHA1: 'sha1sum',
            privexec_pb2.HashAlgorithm.SHA256: 'sha256sum',
            privexec_pb2.HashAlgorithm.SHA512: 'sha512sum',
            privexec_pb2.HashAlgorithm.XXH128: 'xxh128sum'
        }

        if not os.path.exists(req.path):
            log.error('Failed to hash file, file not found')
            return privexec_pb2.PrivExecReply(
                hash_file_reply=privexec_pb2.HashFileReply(
                    path=req.path,
                    algorithm=req.algorithm,
                    error=privexec_pb2.HashFileReply.FILE_NOT_FOUND
                )
            )

        if req.algorithm not in hash_commands:
            log.error('Failed to hash file, no hasher found')
            return privexec_pb2.PrivExecReply(
                hash_file_reply=privexec_pb2.HashFileReply(
                    path=req.path,
                    algorithm=req.algorithm,
                    error=privexec_pb2.HashFileReply.UNKNOWN_ALGORITHM
                )
            )

        hasher = privexec_util.locate_command(hash_commands[req.algorithm])
        if not hasher:
            log.error('Failed to hash file, could not resolve hasher')
            return privexec_pb2.PrivExecReply(
                hash_file_reply=privexec_pb2.HashFileReply(
                    path=req.path,
                    algorithm=req.algorithm,
                    error=privexec_pb2.HashFileReply.ALGORITHM_NOT_FOUND
                )
            )

        stdout, stderr, returncode = privexec_util.command_helper(
            privexec_util.locate_command('ionice'), '-c', '2', '-n', '7',
            hasher, req.path
        )
        if returncode != 0:
            log.with_fields({
                'returncode': returncode,
                'stderr': stderr
            }).error('Failed to hash file, hasher exited non-zero')
            return privexec_pb2.PrivExecReply(
                hash_file_reply=privexec_pb2.HashFileReply(
                    path=req.path,
                    algorithm=req.algorithm,
                    hash=stdout,
                    error=privexec_pb2.HashFileReply.ALGORITHM_FAILED,
                    error_text=f'hasher {hasher} exited {returncode}: {stderr}'
                )
            )

        if len(stdout) == 0:
            log.with_fields({
                'returncode': returncode,
                'stderr': stderr
            }).error('Failed to hash file, hasher exited zero but produced no output')
            return privexec_pb2.PrivExecReply(
                hash_file_reply=privexec_pb2.HashFileReply(
                    path=req.path,
                    algorithm=req.algorithm,
                    error=privexec_pb2.HashFileReply.HASHER_NO_OUTPUT,
                    error_text=f'hasher {hasher} exited 0 but produced no output; stderr: {stderr}'
                )
            )

        return privexec_pb2.PrivExecReply(
            hash_file_reply=privexec_pb2.HashFileReply(
                path=req.path,
                algorithm=req.algorithm,
                hash=stdout.split(' ')[0],
                error=privexec_pb2.HashFileReply.OK
            )
        )

    def _enable_nat(self, req):
        # Ensure IP forwarding is enabled
        with open('/proc/sys/net/ipv4/ip_forward') as f:
            forwarding_enabled = f.read().rstrip() == '1'

        if not forwarding_enabled:
            with open('/proc/sys/net/ipv4/ip_forward', 'w') as f:
                f.write('1\n')

        # Create iptables rules. There used to be a "do we have NAT
        # already?" probe here, which returned RULES_ALREADY_PRESENT and
        # skipped the lot. It listed POSTROUTING in the *root* namespace
        # while every rule it guarded is installed inside the network's own
        # namespace, so it could not see the rules it was guarding. That
        # went wrong in both directions: normally it matched nothing, and
        # a network recreated by the maintain loop had these rules
        # appended again on every pass; and when it did match -- the
        # comparison was a substring search over the whole listing, so a
        # 172.16.0.0/16 line elsewhere on the node matches a 172.16.0.0/24
        # network -- the caller turned the reply into an EnableNATFailed
        # and the network never came up. Each rule now carries its own -C
        # check instead, which needs no cross-namespace guesswork.
        # Rules an older Shaken Fist wrote which this one no longer
        # believes in. Every copy of each is removed, and before the
        # install, so the namespace ends up holding no rule which is not
        # in util_iptables. It may still hold more than one copy of a
        # rule which is -- see ensure_netns_iptables_rule for why those
        # are left where they are.
        for table, rule in util_iptables.stale_nat_rules(req.vxid):
            remove_netns_iptables_rule(req.network_uuid, table, rule)

        for table, rule in util_iptables.network_nat_rules(
                req.network_address, req.network_mask, req.vxid):
            present, error_text = ensure_netns_iptables_rule(
                req.network_uuid, table, rule)
            if not present:
                return privexec_pb2.PrivExecReply(
                    enable_nat_reply=privexec_pb2.EnableNATReply(
                        network_uuid=req.network_uuid,
                        network_address=req.network_address,
                        network_mask=req.network_mask,
                        vxid=req.vxid,
                        error=privexec_pb2.EnableNATReply.IPTABLES_FAILED,
                        error_text=error_text
                    )
                )

        return privexec_pb2.PrivExecReply(
            enable_nat_reply=privexec_pb2.EnableNATReply(
                network_uuid=req.network_uuid,
                network_address=req.network_address,
                network_mask=req.network_mask,
                vxid=req.vxid,
                error=privexec_pb2.EnableNATReply.OK
            )
        )

    def _discover_mesh(self, vx_interface):
        # The vxlan device may have been torn down since the caller
        # built its EnsureVXLANMesh request — networks are deleted
        # asynchronously and the next mesh refresh can race the
        # teardown. ``bridge fdb show`` writes ``Cannot find device``
        # to stderr and exits non-zero in that case, which the caller
        # already turns into a benign FAILURE reply. Pass
        # ``failure_is_error=False`` so command_helper logs the miss
        # at debug level instead of producing an ``ERROR sf-privexec``
        # line that fails the post-test stable-log check.
        stdout, _, returncode = privexec_util.command_helper(
            privexec_util.locate_command('bridge'), 'fdb', 'show', 'brport',
            vx_interface, failure_is_error=False
        )
        if returncode != 0:
            raise VXLANMeshDiscoveryFailure()

        for line in stdout.split('\n'):
            m = MESH_RE.match(line)
            if m:
                yield m.group(1)

    def _ensure_mesh(self, req):
        removed = []
        added = []
        node_ips = list(req.node_ips)

        vx_interface = f'vxlan-{req.vxid:06x}'

        vxlan_failed_error = privexec_pb2.PrivExecReply(
            ensure_vxlan_mesh_reply=privexec_pb2.EnsureVXLANMeshReply(
                network_uuid=req.network_uuid,
                vxid=req.vxid,
                error=privexec_pb2.EnsureVXLANMeshReply.FAILURE
            )
        )

        try:
            discovered = list(self._discover_mesh(vx_interface))
        except VXLANMeshDiscoveryFailure:
            return vxlan_failed_error

        for n in discovered:
            if n in node_ips:
                node_ips.remove(n)
            else:
                _, _, returncode = privexec_util.command_helper(
                    privexec_util.locate_command('bridge'), 'fdb', 'del', 'to',
                    '00:00:00:00:00:00', 'dst', n, 'dev', vx_interface
                )
                if returncode != 0:
                    return vxlan_failed_error
                removed.append(n)

        for n in node_ips:
            _, _, returncode = privexec_util.command_helper(
                privexec_util.locate_command('bridge'), 'fdb', 'append', 'to',
                '00:00:00:00:00:00', 'dst', n, 'dev', vx_interface
            )
            if returncode != 0:
                return vxlan_failed_error
            added.append(n)

        return privexec_pb2.PrivExecReply(
            ensure_vxlan_mesh_reply=privexec_pb2.EnsureVXLANMeshReply(
                network_uuid=req.network_uuid,
                vxid=req.vxid,
                error=privexec_pb2.EnsureVXLANMeshReply.OK,
                added_addresses=added,
                removed_addresses=removed
            )
        )

    def _add_floating_ip(self, req):
        floating_interface = \
            f'flt-{int(ipaddress.IPv4Address(req.floating_address)):08x}'
        inner_floating_interface = f'{floating_interface}-i'

        # The peer's MTU must be given explicitly or it defaults to 1500
        # (issue 4115). This pair is an address anchor which carries no
        # traffic, but matching the MTU create_interface gives the outer
        # end keeps every veth pair we create consistent.
        veth_extra = [
            'peer', 'name', inner_floating_interface,
            'mtu', str(config.MAX_HYPERVISOR_MTU - 50)
        ]

        success, create_error = privexec_util.create_interface(
            floating_interface, 'veth', veth_extra,
            inner_namespace=req.network_uuid
        )

        # create_interface returns success without doing anything if the
        # outer end already exists, but that doesn't mean the inner end is
        # in the network namespace we need it in -- a previous user of this
        # floating IP on another network may have left the pair stranded.
        # Deleting the outer end destroys the pair wherever the inner end
        # is, letting us recreate it cleanly.
        error_text = ''
        if success and not privexec_util.check_for_interface(
                inner_floating_interface, namespace=req.network_uuid):
            _, stderr, returncode = privexec_util.command_helper(
                privexec_util.locate_command('ip'), 'link', 'del',
                floating_interface)
            success = returncode == 0
            if success:
                success, create_error = privexec_util.create_interface(
                    floating_interface, 'veth', veth_extra,
                    inner_namespace=req.network_uuid
                )
            else:
                error_text = (
                    f'failed to delete stranded interface '
                    f'{floating_interface}: {stderr}')

        if not success:
            if not error_text:
                error_text = (
                    f'failed to create veth pair {floating_interface} / '
                    f'{inner_floating_interface} with inner end in '
                    f'namespace {req.network_uuid}: {create_error}')
            return privexec_pb2.PrivExecReply(
                add_floating_ip_reply=privexec_pb2.AddFloatingIPReply(
                    network_uuid=req.network_uuid,
                    floating_address=req.floating_address,
                    inner_address=req.inner_address,
                    error=privexec_pb2.AddFloatingIPReply.CREATE_INTERFACE_FAILED,
                    error_text=error_text
                )
            )

        # The floating address lives on the inner end of the veth pair,
        # inside the network namespace, so that is where we must look when
        # deciding if it is already configured.
        if req.floating_address not in privexec_util.get_interface_addresses(
            inner_floating_interface, namespace=req.network_uuid
        ):
            success = privexec_util.add_address_to_interface(
                inner_floating_interface, req.network_uuid,
                req.floating_address, '32')
            if not success:
                return privexec_pb2.PrivExecReply(
                    add_floating_ip_reply=privexec_pb2.AddFloatingIPReply(
                        network_uuid=req.network_uuid,
                        floating_address=req.floating_address,
                        inner_address=req.inner_address,
                        error=privexec_pb2.AddFloatingIPReply.ADD_ADDRESS_FAILED,
                        error_text=(
                            f'failed to add {req.floating_address}/32 to '
                            f'{inner_floating_interface} in namespace '
                            f'{req.network_uuid}')
                    )
                )

        # The floating address is an address anchor only -- neither end
        # of the veth pair carries traffic (ARP for the address is
        # answered via the egress veth thanks to arp_ignore=0). It
        # historically worked with both ends left admin-DOWN because
        # the kernel keeps the /32's local route in that state, but
        # that is subtle enough to be fragile. Bring both ends up so
        # the interface state matches intent. Best effort: an already
        # working datapath should not fail because of this.
        _, _, returncode = privexec_util.command_helper(
            privexec_util.locate_command('ip'), 'link', 'set',
            floating_interface, 'up', failure_is_error=False)
        if returncode != 0:
            LOG.with_fields({
                'interface': floating_interface}).warning(
                'Failed to bring floating veth outer end up')
        _, _, returncode = privexec_util.command_helper(
            privexec_util.locate_command('ip'), 'netns', 'exec',
            req.network_uuid, privexec_util.locate_command('ip'),
            'link', 'set', inner_floating_interface, 'up',
            failure_is_error=False)
        if returncode != 0:
            LOG.with_fields({
                'interface': inner_floating_interface,
                'netns': req.network_uuid}).warning(
                'Failed to bring floating veth inner end up')

        # Only append the DNAT rule if an identical rule is not already
        # present. Duplicated rules aren't just clutter -- the first match
        # wins, so a duplicate from an earlier partial attempt would mask
        # later changes. That is exactly what ensure_netns_iptables_rule
        # is for, so the check lives in one place rather than two.
        dnat_rule = [
            'PREROUTING', '-d', req.floating_address, '-j', 'DNAT',
            '--to-destination', req.inner_address]
        present, error_text = ensure_netns_iptables_rule(
            req.network_uuid, 'nat', dnat_rule)
        if not present:
            return privexec_pb2.PrivExecReply(
                add_floating_ip_reply=privexec_pb2.AddFloatingIPReply(
                    network_uuid=req.network_uuid,
                    floating_address=req.floating_address,
                    inner_address=req.inner_address,
                    error=privexec_pb2.AddFloatingIPReply.IPTABLES_FAILED,
                    error_text=error_text
                )
            )

        # The reply has to attest the end state, not the commands which
        # were issued. Every check above tests one step of the plumbing,
        # and create_interface() returns success without doing anything
        # when the outer end of the pair already exists, so this handler
        # can reach here having changed nothing while each individual
        # step reported success. An OK reply then records the operation
        # as complete, and because nothing else ever audits a floating
        # address against its namespace, the float stays absent with the
        # cluster's own state saying it is configured (issue 5346). Read
        # the namespace back instead: either the address is on the inner
        # end inside it, or this add failed and must say so.
        if req.floating_address not in privexec_util.get_interface_addresses(
            inner_floating_interface, namespace=req.network_uuid
        ):
            return privexec_pb2.PrivExecReply(
                add_floating_ip_reply=privexec_pb2.AddFloatingIPReply(
                    network_uuid=req.network_uuid,
                    floating_address=req.floating_address,
                    inner_address=req.inner_address,
                    error=privexec_pb2.AddFloatingIPReply.VERIFICATION_FAILED,
                    error_text=(
                        f'{req.floating_address} is not configured on '
                        f'{inner_floating_interface} in namespace '
                        f'{req.network_uuid} once the add had finished')
                )
            )

        # Announce the address with a gratuitous ARP out the egress
        # veth once the datapath is complete. Floating addresses are
        # recycled between networks (each with a distinct egress veth
        # MAC), so upstream ARP caches can hold the previous holder's
        # MAC; the announcement converges them immediately. This is
        # the same L2 advertisement the network carrier model plans to
        # use on lease acquire (see PLAN-network-carrier-model.md), and
        # one of the remaining arping exec sites that
        # PLAN-replace-exec-with-netlink.md will replace. Best effort:
        # reachability usually works without it, so a missing arping
        # binary or a transient failure should not fail the float add.
        self._announce_floating_ip(req)

        return privexec_pb2.PrivExecReply(
            add_floating_ip_reply=privexec_pb2.AddFloatingIPReply(
                network_uuid=req.network_uuid,
                floating_address=req.floating_address,
                inner_address=req.inner_address,
                error=privexec_pb2.AddFloatingIPReply.OK
            )
        )

    def _announce_floating_ip(self, req):
        """Send a gratuitous ARP for a just-added floating address.

        Emitted from inside the network namespace out the egress veth
        (derived from the vxid), announcing the namespace's MAC for
        the floating address to the upstream L2 segment. A zero vxid
        means the caller predates the field; skip silently.
        """
        if not req.vxid:
            return

        arping = shutil.which('arping')
        if not arping:
            LOG.warning(
                'arping not found, skipping gratuitous ARP for '
                'floating address')
            return

        egress_veth_inner = f'egr-{req.vxid:06x}-i'
        stdout, stderr, returncode = privexec_util.command_helper(
            privexec_util.locate_command('ip'), 'netns', 'exec',
            req.network_uuid, arping, '-c', str(GRATUITOUS_ARP_COUNT), '-U',
            '-i', egress_veth_inner, '-S', req.floating_address,
            req.floating_address, failure_is_error=False)
        if not _gratuitous_arp_sent(stdout, stderr, returncode):
            LOG.with_fields({
                'floating_address': req.floating_address,
                'netns': req.network_uuid,
                'interface': egress_veth_inner,
                'returncode': returncode,
                'stderr': stderr}).warning(
                'Gratuitous ARP for floating address failed')

    def _remove_floating_ip(self, req):
        floating_interface = \
            f'flt-{int(ipaddress.IPv4Address(req.floating_address)):08x}'

        # Removal is best effort cleanup: a failure removing any one piece
        # of state must not abort the removal of the rest. Aborting midway
        # strands more than it cleans -- the veth pair this PR exists to
        # stop leaking would be left behind whenever a single DNAT delete
        # failed. Accumulate failures and keep going, then report FAILED
        # at the end if anything did not clean up. The operations are
        # idempotent, so a caller retry converges on a clean state.
        errors = []

        # Remove DNAT rules for this floating IP from the network namespace
        # before removing the interface. A stale rule matches in preference
        # to the rule added by any later user of this floating IP on the
        # same network, silently misdirecting traffic to the old inner
        # address.
        if os.path.exists(f'/var/run/netns/{req.network_uuid}'):
            stdout, _, returncode = privexec_util.command_helper(
                privexec_util.locate_command('ip'), 'netns', 'exec',
                req.network_uuid, privexec_util.locate_command('iptables'),
                '-w', '10', '-t', 'nat', '-S', 'PREROUTING',
                failure_is_error=False)
            if returncode == 0:
                for rule in stdout.split('\n'):
                    if f'-d {req.floating_address}/32 ' not in rule:
                        continue
                    _, stderr, returncode = privexec_util.command_helper(
                        privexec_util.locate_command('ip'), 'netns', 'exec',
                        req.network_uuid,
                        privexec_util.locate_command('iptables'),
                        '-w', '10', '-t', 'nat', '-D', *rule.split()[1:],
                        failure_is_error=False)
                    if returncode != 0:
                        errors.append(
                            f'failed to remove DNAT rule "{rule}" in '
                            f'namespace {req.network_uuid}: {stderr}')

        # This name must match the outer interface created by
        # _add_floating_ip. Deleting the outer end also destroys the inner
        # end in the network namespace, along with the address on it.
        if privexec_util.check_for_interface(floating_interface):
            _, stderr, returncode = privexec_util.command_helper(
                privexec_util.locate_command('ip'), 'link', 'del',
                floating_interface, failure_is_error=False)
            if returncode != 0:
                errors.append(
                    f'failed to delete interface {floating_interface}: '
                    f'{stderr}')

        if errors:
            return privexec_pb2.PrivExecReply(
                remove_floating_ip_reply=privexec_pb2.RemoveFloatingIPReply(
                    network_uuid=req.network_uuid,
                    floating_address=req.floating_address,
                    error=privexec_pb2.RemoveFloatingIPReply.FAILED,
                    error_text='; '.join(errors)
                )
            )

        return privexec_pb2.PrivExecReply(
            remove_floating_ip_reply=privexec_pb2.RemoveFloatingIPReply(
                network_uuid=req.network_uuid,
                floating_address=req.floating_address,
                error=privexec_pb2.RemoveFloatingIPReply.OK
            )
        )

    def _create_vx_interface(self, req):
        vx_interface = f'vxlan-{req.vx_id:06x}'
        vx_bridge = f'br-vxlan-{req.vx_id:06x}'

        if not privexec_util.create_vx_interface(
            vx_interface, req.vx_id, vx_bridge, req.mesh_interface
        ):
            return privexec_pb2.PrivExecReply(
                create_vxlan_interface_reply=privexec_pb2.CreateVXLANInterfaceReply(
                    vx_id=req.vx_id,
                    mesh_interface=req.mesh_interface,
                    error=privexec_pb2.CreateVXLANInterfaceReply.FAILED
                )
            )

        return privexec_pb2.PrivExecReply(
            create_vxlan_interface_reply=privexec_pb2.CreateVXLANInterfaceReply(
                vx_id=req.vx_id,
                mesh_interface=req.mesh_interface,
                error=privexec_pb2.CreateVXLANInterfaceReply.OK
            )
        )

    def _create_network_namespace(self, req):
        if not privexec_util.create_network_namespace(req.namespace):
            return privexec_pb2.PrivExecReply(
                create_network_namespace_reply=privexec_pb2.CreateNetworkNamespaceReply(
                    namespace=req.namespace,
                    error=privexec_pb2.CreateVXLANInterfaceReply.FAILED
                )
            )

        return privexec_pb2.PrivExecReply(
            create_network_namespace_reply=privexec_pb2.CreateNetworkNamespaceReply(
                namespace=req.namespace,
                error=privexec_pb2.CreateVXLANInterfaceReply.OK
            )
        )

    def run(self):
        buffered = bytearray()
        command_found = False
        error = False

        while not error:
            input = self.conn.recv(102400)
            if not input:
                break
            buffered += input

            try:
                request = privexec_pb2.PrivExecRequest()
                consumed = request.ParseFromString(buffered)
                if consumed == 0:
                    continue
                buffered = buffered[consumed:]

                request_map = {
                    'execute_request': self._execute,
                    'hash_file_request': self._hash_file,
                    'enable_nat_request': self._enable_nat,
                    'ensure_vxlan_mesh_request': self._ensure_mesh,
                    'add_floating_ip_request': self._add_floating_ip,
                    'remove_floating_ip_request': self._remove_floating_ip,
                    'create_vxlan_interface_request': (
                        self._create_vx_interface
                    ),
                    'create_network_namespace_request': (
                        self._create_network_namespace
                    )
                }

                for request_field in request_map:
                    if request.HasField(request_field):
                        req = getattr(request, request_field)
                        self.task_details = {'request': request_field}
                        try:
                            reply = request_map[request_field](req)
                        finally:
                            self.task_details = None
                        self.conn.sendall(reply.SerializeToString())
                        command_found = True
                        break

                if not command_found:
                    error = True

            except DecodeError:
                ...

        self.conn.close()


def _still_running(workers):
    """The workers whose threads are alive, joining the rest."""
    remaining = {}
    for thread_name, worker in workers.items():
        if worker['thread'].is_alive():
            remaining[thread_name] = worker
        else:
            LOG.with_fields({
                'thread_name': thread_name,
                'thread_ident': worker['thread'].ident
            }).info('Reaping thread')
            worker['thread'].join(0.2)
    return remaining


def drain_workers(workers):
    """Let in-flight requests finish, then end the commands still running.

    See STOP_GRACE. Returns the workers abandoned at the end, which is empty
    unless a request is stuck somewhere that killing its command cannot end
    -- one of the handlers which runs its commands without recording them.
    Worker threads are daemon threads, so they do not hold the process open.
    """
    start = time.monotonic()
    signalled = {}
    workers = _still_running(workers)
    for thread_name, worker in workers.items():
        LOG.with_fields({
            'thread_name': thread_name,
            'task': worker['object'].task_details
        }).info('Waiting for thread to finish its request')

    while workers:
        elapsed = time.monotonic() - start
        if elapsed >= STOP_GRACE + TERM_GRACE + KILL_GRACE:
            LOG.with_fields({
                'workers': {name: w['object'].task_details for name, w in workers.items()}
            }).warning(f'Abandoning {len(workers)} requests which did not finish')
            return workers

        if elapsed >= STOP_GRACE + TERM_GRACE:
            sig = signal.SIGKILL
        elif elapsed >= STOP_GRACE:
            sig = signal.SIGTERM
        else:
            sig = None

        if sig:
            for thread_name, worker in workers.items():
                process = worker['object'].process
                if not process or signalled.get(thread_name) == sig:
                    continue
                # The whole group, not just the shell. The job holds process
                # until communicate() returns, which is only once nothing in
                # the group holds the output pipes, and a group id cannot be
                # reused while any member is alive. Not poll(): the shell can
                # be dead and reaped while the command it started runs on.
                try:
                    os.killpg(process.pid, sig)
                except ProcessLookupError:
                    pass
                signalled[thread_name] = sig
                LOG.with_fields({
                    'thread_name': thread_name,
                    'task': worker['object'].task_details,
                    'signal': sig.name
                }).info('Sent signal to the command a request is running')

        time.sleep(STOP_POLL)
        workers = _still_running(workers)
    return workers


def write_pid_file():
    with open('/run/sf/privexec.pid', 'w') as f:
        f.write(f'{os.getpid()}')


def main():
    util_exceptions.install_exception_tracking()
    write_pid_file()
    # This daemon has its own minimal write_pid_file rather than the
    # universal hook in daemons.daemon, so the configured log level
    # must be applied explicitly.
    apply_log_level('privexec')
    setproctitle.setproctitle('sf-privexec')
    from shakenfist.util.caller_identity import set_caller_identity
    set_caller_identity('privexec')

    if os.path.exists(SOCKET_PATH):
        os.unlink(SOCKET_PATH)

    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(SOCKET_PATH)
    s.listen(1)
    s.settimeout(0.2)
    LOG.info('Listening for incoming requests')
    send_systemd_ready()

    workers = {}
    while not EXIT.is_set():
        try:
            conn, _ = s.accept()
        except socket.timeout:
            conn = None

        if conn:
            thread_name = random.random_id()
            worker_object = PrivExecJob(conn)
            worker_thread = threading.Thread(
                target=worker_object.run, daemon=True, name=thread_name)
            workers[thread_name] = {
                'object': worker_object,
                'thread': worker_thread
            }
            worker_thread.start()

        remaining_workers = {}
        for thread_name in workers:
            if workers[thread_name]['thread'].is_alive():
                remaining_workers[thread_name] = workers[thread_name]
            else:
                workers[thread_name]['thread'].join(0.2)
        workers = remaining_workers

    LOG.info('Stopping')
    send_systemd_stopping()

    workers = drain_workers(workers)
    LOG.info(f'There are {len(workers)} remaining workers')
    LOG.info('Stopped')

    force_clean_exit()
