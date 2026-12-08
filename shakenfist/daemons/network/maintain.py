from collections import defaultdict
import time

from shakenfist_utilities import logs  # noreorder

from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import EVENT_TYPE_STATUS
from shakenfist.daemons import daemon
from shakenfist.exceptions import DatabaseUnavailable
from shakenfist.exceptions import ProcessExecutionError
from shakenfist import instance
from shakenfist import mariadb
from shakenfist.network import interface
from shakenfist.network import network
from shakenfist.node import Node
from shakenfist.operations.baseoperation import get_all_network_queues
from shakenfist.operations.baseoperation import get_node_network_queues
from shakenfist.schema.ipam_reservation import ReservationType
from shakenfist.schema.object_filter import ObjectFilterCriteria
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.operations.baseclusteroperation \
    import PRIORITY
from shakenfist.schema.operations.net_ip_op \
    import create_and_enqueue as net_ip_create_and_enqueue
from shakenfist.schema.operations.net_ip_op \
    import model_tasks as net_ip_tasks
from shakenfist.schema.operations.net_op \
    import create_and_enqueue as net_create_and_enqueue
from shakenfist.schema.operations.net_op \
    import model_tasks as net_tasks
from shakenfist.schema.operations.node_net_op \
    import create_and_enqueue as nn_create_and_enqueue
from shakenfist.schema.operations.node_net_op \
    import model_tasks as nn_tasks
from shakenfist.util import concurrency as util_concurrency
from shakenfist.util import exceptions as util_exceptions
from shakenfist.util import network as util_network


LOG, _ = logs.setup(__name__)


# When each stray vxid was first seen, and which things we have already
# reported about it. EXTRA_VLANS_WARNED maps a vxid to the set of report
# keys already emitted for it during this stray episode, so a stray whose
# disposition changes (or whose devices fail to delete for a new reason)
# is still reported, while nothing is reported twice. Both are dropped
# for a vxid when the stray leaves the host or is reaped.
EXTRA_VLANS_HISTORY: dict[int, float] = {}
EXTRA_VLANS_WARNED: dict[int, set[str]] = {}

# Networks whose instances have already been told that reconciliation
# is quiesced, so they are told once per episode rather than once per
# pass. Dropped for a network when it next reconciles cleanly, so a
# network which breaks again is reported again (issue 520), and when a
# pass no longer visits it, so a deleted network does not linger.
QUIESCE_REPORTED: set[str] = set()
STRAY_VXLAN_HANDLING_FAILING: bool = False

# Whether the quiesce guard's queue depth read is currently failing.
# Latched like the stray vxlan handling below: it fails for every queue
# in the family at once -- an sf-database which is not answering, or a
# MariaDB which could not run the count -- and for every pass until that
# ends, so it is logged on the way in and on the way out rather than
# once per queue per pass.
QUEUE_DEPTH_READ_FAILING: bool = False

# Whether the reconciliation guards' history read is currently failing.
# It fails for every drifted network at once -- an sf-database older
# than the read, or one which is not answering -- and for every pass
# until that ends, so it is logged on the way in and on the way out
# rather than once per network per pass.
RECONCILE_HISTORY_READ_FAILING: bool = False

# Whether the current run of passes which spent their health check
# budget has been reported. The budget is only reached while the node is
# degraded, which usually lasts many passes, so the deferral is reported
# once on the way in and once on the way out rather than as a node event
# every thirty seconds for the length of the incident. The per-pass
# detail stays in the log line.
BUDGET_DEFERRAL_REPORTED: bool = False

# The same latch for passes which outgrew their own interval. An
# overrun is as persistent as the degradation which caused it -- the
# per-network work outside the health check budget grows with network
# count, so a node unwell enough to overrun does it pass after pass --
# and an event row every thirty seconds for the length of an incident
# is the storm the once-per-episode caches above all exist to prevent,
# arriving when the database is least able to take it. The per-pass
# durations stay in the log line, which is where a report reconstructs
# them from anyway.
PASS_OVERRUN_REPORTED: bool = False

# How often a maintenance pass is meant to run. The loop below sleeps
# towards this interval, and it is also what a pass is judged to have
# outgrown: a pass which takes longer than its own cadence delays every
# repair the next one would have made, and the loop's sleep cannot claw
# that time back (issue 4971).
PASS_INTERVAL_SECONDS = 30

# When each network was last health checked, by uuid. A pass works
# through the networks it is on longest-waiting first and stops once it
# has spent its health check budget, so this is what makes the
# remainder the next pass's first business rather than starving them
# (issue 4971). Pruned against what a pass visited, like the report
# caches above, so a deleted network does not linger.
HEALTH_CHECK_LAST: dict[str, float] = {}


def forget_unvisited_quiesces(visited_networks):
    """Drop once-per-episode report entries for networks a pass did not visit.

    A network deleted while quiesced never reconciles cleanly, so the
    discard on a clean pass never removes it, and it would sit in the
    set for the life of the process. The same holds for a network
    deleted while its DHCP probe could not be run, and for one deleted
    while its probe was being answered. The stray vxid caches are
    pruned against what a pass saw in the same way.
    """
    visited = {str(u) for u in visited_networks}
    QUIESCE_REPORTED.intersection_update(visited)
    network.DHCP_PROBE_FAILURE_REPORTED.intersection_update(visited)
    network.DHCP_PROBE_SERVING_REPORTED.intersection_update(visited)
    for uuid in set(HEALTH_CHECK_LAST) - visited:
        del HEALTH_CHECK_LAST[uuid]


def networks_with_interfaces():
    """The uuids of networks which currently have an interface attached.

    One read of the whole table rather than one per network: this runs
    every maintenance pass, and the per-network form would be a
    networks-per-thirty-seconds sweep. It is a whole-table read at one
    per pass on the network node only: about 0.033 qps, charged to the
    (FindNetworkInterfaces, net) pair. The pair's note in
    database_load_budget.yaml records this caller so a re-derivation
    keeps it. The pass skips the read on a hypervisor, whose networks
    all come from its own instances' interfaces and so are all busy,
    and when the health check budget is disabled, because in neither
    case can the order it feeds change anything.

    The answer is half of the first tier of the health check order, the
    other half being the networks with routed addresses, which the
    caller already has. It only orders the health checks, so a database
    error degrades it to an empty set -- and the pass to the routed
    networks and then longest-waiting order -- rather than failing the
    pass. The direct path already returns nothing on a database error;
    the service path raises DatabaseUnavailable (or its
    DatabaseCallFailed subclass, which is what a whole-table reply too
    large for the channel becomes), and that is caught here.
    """
    criteria = ObjectFilterCriteria(
        states=list(interface.NetworkInterface.ACTIVE_STATES))
    try:
        interfaces = mariadb.find_network_interfaces(criteria)
    except DatabaseUnavailable as e:
        LOG.with_fields({'error': str(e)}).warning(
            'Cannot read which networks have guests, health checking '
            'the networks with routed addresses and then in '
            'longest-waiting order this pass')
        return set()
    return {str(ni.network_uuid) for ni in interfaces}


def health_check_order(network_uuids, busy_networks=frozenset()):
    """The networks a pass should health check, in the order to do it.

    Networks with a guest or a routed address on them come first, then
    the network which has waited longest for a check, then the uuid to
    break ties so the order is stable and the rotation deterministic
    rather than dependent on dictionary order. ``busy_networks`` is
    that first tier, as str uuids.

    The order only decides anything when a pass runs out of health
    check budget. A healthy check costs tens of milliseconds on the
    network node, so that happens on a well cluster only once the node
    is on more networks than the budget reaches -- the low hundreds at
    the default. It matters most during degradation, when every
    unreachable dnsmasq spends a full probe timeout, and there the
    networks with something on them are the ones worth spending it on:
    a network with no guest has nothing which can fail to get a DHCP
    lease, and with no routed address nothing whose routes can go
    missing either. That is also what makes many unused networks close
    to free for the network node, which is what issue 925 asked for
    (#925).
    """
    return sorted(
        network_uuids,
        key=lambda u: (str(u) not in busy_networks,
                       HEALTH_CHECK_LAST.get(str(u), 0.0),
                       str(u)))


# Instance states in which a domain on this node may still be attached
# to a bridge, and whose network's devices must therefore never be
# reaped. This is deliberately not ``Instance.ACTIVE_STATES`` (which the
# ``active`` prefilter resolves to): that set omits delete-wait-error,
# which by definition means teardown did not complete, so a domain may
# well still be running.
VXLAN_PROTECTING_INSTANCE_STATES = (
    instance.Instance.ACTIVE_STATES
    | {instance.Instance.STATE_DELETE_WAIT_ERROR})


# Terminal cluster-operation states. Mirrors the set used by the
# net-worker dispatcher in shakenfist.daemons.network.workitem.
_TERMINAL_OP_STATES = {
    'complete',
    'abort',
    dbo.STATE_DELETED,
    dbo.STATE_ERROR,
}


def missing_routed_address_routes(n, addresses):
    """Which of a network's routed addresses are missing either route.

    A routed address is two routes, not one: the network node's root
    namespace routes it onto the network's bridge so the world can reach
    it, and the network's own namespace routes it back out the veth so
    the network's instances can (issue 3662). Only the first of those
    existed until recently, and nothing re-applies either route while the
    network is otherwise healthy -- the reconciliation below fires only
    for a network which has drifted far enough to need rebuilding. A
    cluster which upgraded while all its networks were well would
    therefore never acquire the second route for the addresses it already
    had.

    Both tables are read, and an address missing from either is
    reported: re-routing installs both and is idempotent, so the repair
    does not care which one drifted. The root namespace route is the
    less likely of the two to go missing -- losing the bridge takes it
    with it, and that takes ``is_created()`` false and drives a full
    recreate -- but it can be lost while the bridge survives, and in
    that state the address is unreachable from outside the cluster with
    nothing looking for it. That is the same silent drift this reads
    the namespace for, in the other direction.

    This costs two execs per pass for each network which has routed
    addresses at all, which is a small number of networks even on a
    large cluster.
    """
    subst = n.subst_dict()
    try:
        present = util_network.get_host_routes(
            str(n.uuid), subst['vx_veth_inner'])
        present &= util_network.get_host_routes(None, subst['vx_bridge'])
    except ProcessExecutionError as e:
        # No namespace, no veth inside it, or no bridge. Each is a
        # larger drift than a missing route, and rebuilding the network
        # is what fixes it -- which re-applies these routes on the way
        # past.
        #
        # A transient privexec failure or a timed out exec lands here
        # too, and is indistinguishable from real drift: both say
        # "nothing missing" and this pass emits nothing. That
        # self-corrects on the next pass, but a persistent exec layer
        # fault would go on looking exactly like a healthy network, so
        # say so in the journal.
        LOG.with_fields({
            'network': n,
            'exit_code': e.exit_code,
            'stderr': e.stderr
        }).info('Could not read routing tables for routed address audit')
        return []

    return [address for address in addresses if address not in present]


def reconciliation_history(n, op_type, limit):
    """The network's recent terminal states, or None if unreadable.

    None rather than an empty list, because an empty history is an
    answer the guards act on: it is what lets a repair through.
    Nothing between here and execute() catches a database error, so
    letting one escape would end the pass -- every later network,
    the mesh and route repairs and the stray vxlan handling with it
    -- and the monitor would restart it every 30 seconds for as long
    as the read keeps failing. In a rolling upgrade that is the
    whole window, since an older sf-database answers this RPC
    UNIMPLEMENTED.
    """
    global RECONCILE_HISTORY_READ_FAILING
    try:
        history = mariadb.get_recent_terminal_op_states_for_target(
            target_object_type=ObjectType.NETWORK,
            target_uuid=str(n.uuid),
            limit=limit,
            op_type=op_type)
    except DatabaseUnavailable as e:
        if not RECONCILE_HISTORY_READ_FAILING:
            RECONCILE_HISTORY_READ_FAILING = True
            LOG.with_fields({
                'network_uuid': str(n.uuid),
                'error': str(e)
            }).warning(
                'Cannot read reconciliation history, leaving drifted '
                'networks for a later pass until it can be read')
        return None

    if RECONCILE_HISTORY_READ_FAILING:
        RECONCILE_HISTORY_READ_FAILING = False
        LOG.info('Reconciliation history can be read again')
    return history


class Job(util_concurrency.Job):
    def __init__(self, name):
        super().__init__()
        self.name = name

        self.abort_path = f'/run/sf/net-{name}.abort'
        daemon.clear_abort_path(self.abort_path)

    def _combined_network_queue_depth(self):
        """Return the summed processing+queued+deferred depth for the
        network queue family this node services, or None when a depth
        could not be read. The queue list mirrors the worker's execute()
        in shakenfist.daemons.network.workitem so the guard observes
        exactly the queues that are actually draining on this node.

        None rather than a partial sum, because the caller compares the
        answer against a threshold and a sum missing a queue is
        indistinguishable from a shallower queue family. And None rather
        than letting the error out: nothing between here and execute()
        catches a database error, so one escaping would end the pass --
        every network, the mesh and route repairs and the stray vxlan
        handling with it -- and the monitor would restart it every 30
        seconds for as long as the read keeps failing (issue 5215).
        """
        global QUEUE_DEPTH_READ_FAILING
        queue_names = list(get_node_network_queues(config.NODE_UUID))
        if config.NODE_IS_NETWORK_NODE:
            queue_names += get_all_network_queues()

        total = 0
        for queue_name in queue_names:
            try:
                processing, queued, deferred = (
                    mariadb.get_work_queue_length(queue_name))
            except DatabaseUnavailable as e:
                if not QUEUE_DEPTH_READ_FAILING:
                    QUEUE_DEPTH_READ_FAILING = True
                    LOG.with_fields({
                        'queue': queue_name,
                        'error': str(e)
                    }).warning(
                        'Cannot read the network queue depth, so '
                        'maintenance passes are skipped until it can be '
                        'read')
                return None
            total += processing + queued + deferred

        if QUEUE_DEPTH_READ_FAILING:
            QUEUE_DEPTH_READ_FAILING = False
            LOG.info('Network queue depth can be read again')
        return total

    def _local_instance_vxids(self, this_node: Node | None) -> set[int] | None:
        """The vxids of every network an instance on this node is attached to.

        ``host_networks`` in the main pass deliberately covers only
        instances which are built and healthy, because those are the
        ones whose networks we are obliged to maintain. Deciding whether
        a device may be *deleted* needs the wider set: an instance which
        is still building, or which has errored but whose domain may
        still be running, is entitled to its vxlan even though maintain
        does not reconcile its network.

        Returns None when the set cannot be determined, which callers
        must treat as "protect everything".

        The whole question is a single indexed query: this node's
        INSTANCE_LOCATION reference rows joined to network_interfaces
        joined to networks, filtered by instance state. A protected
        stray is by design never reaped, so this runs on every 30 second
        maintain pass for as long as the stray survives -- hydrating
        every instance placed here plus one network per distinct network
        uuid, which is what this used to do, made that permanent cost
        proportional to the node's instance count.

        The query reads the INSTANCE_LOCATION reference rows, which are
        the sole record of instance placement: the legacy
        ``node_attributes.instances`` column, its dual-write and the
        read-side union are gone. Placements are written by the admission
        RPC in the same transaction as the ``placement`` attribute, so
        there is no second source to consult.

        Note that a database failure is not caught here.
        ``mariadb.get_node_instance_vxids()`` deliberately propagates
        rather than returning an empty set, because an empty set is
        permission to tear down host network devices. Aborting the
        maintain pass is the safe outcome.
        """
        if not this_node:
            return None

        return mariadb.get_node_instance_vxids(
            str(this_node.uuid), sorted(VXLAN_PROTECTING_INSTANCE_STATES))

    def _first_report(self, vxid: int, key: str) -> bool:
        """Has ``key`` already been reported for this stray episode?

        Returns True the first time a given key is reported for a vxid
        and False thereafter. EXTRA_VLANS_WARNED is cleared for a vxid
        when the stray leaves the host or is reaped, so a vxid which is
        randomly reissued to a later network is reported on its own
        merits rather than being silently suppressed.

        Keys are per reason rather than per vxid so that a stray whose
        disposition changes -- say from "an instance is attached" to
        "the instances on this node could not be determined" -- is
        still reported, while the steady state stays silent.
        """
        reported = EXTRA_VLANS_WARNED.setdefault(vxid, set())
        if key in reported:
            return False
        reported.add(key)
        return True

    def _warn_once(self, vxid: int, reason: str, **fields) -> None:
        """Warn about a stray vxlan once per reason per stray episode.

        This is the operator signal that matters: the reaper wanted to
        act and could not tell whether it was safe, or the records and
        the host disagree. Dispositions where the code has positively
        established the device is in use go through _note_once()
        instead (issue 3837).
        """
        if not self._first_report(vxid, 'stray: %s' % reason):
            return
        LOG.with_fields(
            {'vxid': vxid, 'reason': reason, **fields}).warning(
                'Extra vxlan present!')

    def _note_once(self, vxid: int, reason: str, **fields) -> None:
        """Note a stray vxlan which is legitimately in use, once per
        reason per stray episode.

        These dispositions mean the reaper positively established the
        device is in use and correctly declined to act -- the expected
        steady state on a healthy cluster, not a problem. They are
        logged at INFO, and deliberately not with the 'Extra vxlan
        present' text: that substring is a CI forbidden string (issue
        1944) and a log mining key, both of which match on the text
        regardless of level.
        """
        if not self._first_report(vxid, 'stray: %s' % reason):
            return
        LOG.with_fields(
            {'vxid': vxid, 'reason': reason, **fields}).info(
                'Stray vxlan is legitimately in use')

    def _foreign_bridge_members(self, vxid: int) -> list[str] | None:
        """Devices enslaved to br-vxlan-<vxid> which Shaken Fist did not put
        there.

        A guest tap enslaved to the bridge means a domain is attached to
        it right now, whatever the placement and interface records say.
        Returns None when the question could not be answered, which
        callers must treat as "protect".

        A bridge which does not exist is an answer, not a failure --
        ``util_network.foreign_bridge_members()`` returns an empty list
        for it. That case is the common one rather than the exotic one:
        hypervisor teardown deletes the bridge before the vxlan interface
        (see BridgedVXLanNetwork._apply_delete_on_hypervisor), so an
        interrupted teardown leaves exactly a surviving ``vxlan-<vxid>``
        with no bridge, and ``discover_interfaces()`` keys stray
        detection on that interface. Treating it as unanswerable would
        protect the residue this reaper exists to remove.

        Which devices are ours lives in ``util_network`` rather than
        here, because the instance delete path applies the same veto
        before it tears a network off this hypervisor (issue 4958) and
        the two must not be able to disagree about what counts as
        evidence.
        """
        try:
            return util_network.foreign_bridge_members(vxid)
        except Exception as e:
            # A failing bridge query protects the stray, so the stray --
            # and this failure -- persist across passes. Report it once
            # per stray episode like every other message on this path,
            # keyed on the bridge name so a varying exception text does
            # not defeat the suppression.
            bridge = 'br-vxlan-%06x' % vxid
            if self._first_report(vxid, 'bridge query failure: %s' % bridge):
                LOG.with_fields({'vxid': vxid, 'bridge': bridge}).warning(
                    'Failed to list stray vxlan bridge members: %s' % e)
            return None

    def _delete_stray_devices(self, vxid: int) -> tuple[list[str], list[str]]:
        """Delete the host devices Shaken Fist names from a stray vxid.

        Returns ``(deleted, failed)``. Each device is attempted
        independently so one failure does not abandon the rest, and
        ``vxlan-%06x`` is attempted last and only if everything else
        succeeded. That ordering matters: ``discover_interfaces()``
        only reports a vxid when an interface named ``vxlan-`` exists
        (see shakenfist/util/network.py), so removing it while a
        sibling device survives would hide the leftovers from every
        future pass -- no rediscovery, therefore no retry and no event.
        """
        deleted: list[str] = []
        failed: list[str] = []

        def _delete(device):
            try:
                if util_network.check_for_interface(device):
                    util_concurrency.execute('ip link delete %s' % device)
                    deleted.append(device)
            except Exception as e:
                # The net-worker on this node can be tearing down the
                # same devices, so a delete racing to "no such device"
                # is expected. Do not let one bad device abort the
                # maintenance pass -- this code runs outside the
                # dispatcher, so nothing else would catch it.
                #
                # A device which cannot be deleted is retried once per
                # grace period forever, so this is reported once per
                # device per stray episode. Otherwise an undeletable
                # device becomes a slower version of the log storm this
                # reaper exists to end.
                if self._first_report(vxid, 'device failure: %s' % device):
                    LOG.with_fields({'vxid': vxid, 'device': device}).warning(
                        'Failed to reap stray vxlan device: %s' % e)
                failed.append(device)

        # The netns and the NAT rules a network node also owns are keyed
        # by network uuid, not vxid, and are therefore unreachable once
        # the row is gone -- they are a known limitation of this reap,
        # documented for operators in docs/operator_guide/networking.
        for device in ['br-vxlan-%06x' % vxid, 'veth-%06x-o' % vxid,
                       'egr-%06x-o' % vxid]:
            _delete(device)
        if not failed:
            _delete('vxlan-%06x' % vxid)

        return deleted, failed

    def _reap_stray_vxlan(
            self, vxid: int, reason: str, this_node: Node | None) -> None:
        """Delete the devices for a vxid no network row claims."""
        deleted, failed = self._delete_stray_devices(vxid)

        if deleted:
            # Record the reap whenever anything was actually deleted,
            # including a partial one. Devices were removed from the
            # host, and this event is the only durable record of which
            # ones -- a warning naming the device which failed does not
            # name the ones which went.
            message = 'reaped stray vxlan: %s' % reason
            extra = {'vxid': vxid, 'devices': deleted}
            if failed:
                message = 'partially reaped stray vxlan: %s' % reason
                extra['failed'] = failed
            if this_node:
                this_node.add_event(EVENT_TYPE_AUDIT, message, extra=extra)
            else:
                # add_event() echoes into the log stream, so this only
                # fires when the event could not be recorded at all.
                LOG.with_fields(extra).info(message)

        if failed:
            # Re-arm the grace period rather than retrying on every 30
            # second pass. A device which cannot be deleted must not
            # become a new source of the log storm this reaper exists
            # to end.
            EXTRA_VLANS_HISTORY[vxid] = time.time()
            return

        if not deleted:
            # ``discover_interfaces()`` derives the vxid with
            # int(name.split('-')[1], 16) while we reconstruct names
            # with '%06x', so a vxlan interface which is not in
            # canonical six lowercase hex form -- an operator or third
            # party device such as 'vxlan-1' -- round trips to names
            # which do not exist. Claiming a reap here would be a lie
            # and re-reporting it forever is precisely the behaviour
            # this change removes, so say so once and re-arm.
            self._warn_once(
                vxid, 'no Shaken Fist named device exists for this vxid')
            EXTRA_VLANS_HISTORY[vxid] = time.time()
            return

        # Forget the stray so a reappearance gets a fresh grace
        # period, and a later network which is randomly allocated
        # this vxid can be warned about on its own merits.
        del EXTRA_VLANS_HISTORY[vxid]
        EXTRA_VLANS_WARNED.pop(vxid, None)

    def _enqueue_stray_teardown(
            self, vxid: int, network_uuid: str, this_node: Node | None) -> None:
        """Enqueue teardown of a stray whose network still exists.

        Unlike the objectless case this device does have an object, so
        there is no reason to mutate host state outside the dispatcher:
        ``node_net_op.network_destroy`` targets exactly (this node, this
        network). Routing through the queue also serialises the teardown
        against any create for the same network on this node.
        """
        if mariadb.has_pending_cluster_operation_target(
                target_object_type=ObjectType.NETWORK,
                target_uuid=str(network_uuid)):
            # Re-arm for the same reason the success path below does: an
            # operation targeting this network is running and will
            # probably remove the device. Returning without re-arming
            # would leave the vxid overdue, so every 30 second pass
            # would repeat the whole candidate evaluation for it -- the
            # vxid lookup, the instance hydration and an ip link call --
            # for as long as that operation takes.
            EXTRA_VLANS_HISTORY[vxid] = time.time()
            return

        nn_create_and_enqueue(
            str(config.NODE_UUID), network_uuid,
            [nn_tasks.network_destroy], PRIORITY.background)

        if this_node:
            this_node.add_event(
                EVENT_TYPE_AUDIT,
                'enqueued teardown of stray vxlan: no instance on this '
                'node uses this network',
                extra={'vxid': vxid, 'network_uuid': str(network_uuid)})

        # Re-arm the grace period so the operation has time to run
        # before this vxid is considered again. The history entry is
        # dropped by the housekeeping loop once the device is gone.
        EXTRA_VLANS_HISTORY[vxid] = time.time()

    def _handle_stray_vxlans(self, overdue: list[int]) -> None:
        """Reap or warn about vxlan devices which have been stray for
        longer than the grace period.

        A device may be cleaned up when nothing on this node can
        legitimately be using it:

        * No networks row claims the vxid. The row is written before the
          device is ever created, so a device whose vxid has no row can
          never be a network under construction -- it is the residue of
          a network which has since been hard deleted. This holds on
          every node role. There is no object left to target a cluster
          operation at, so these devices are deleted here directly.
        * Or, on a hypervisor only, a row exists but no instance on this
          node is attached to that network. Per-instance teardown
          deletes the device when the last instance on a host leaves a
          network (see node_inst_op), so a leftover device here means
          that cleanup was missed or failed. The network still exists,
          so this case is enqueued as a node_net_op rather than acted on
          here. The network node is excluded because it carries a device
          for every active network whether or not it hosts instances.

        Both of those dispositions are then cross-checked against the
        host itself before anything is mutated: a bridge with a device
        enslaved to it that Shaken Fist did not put there is carrying a
        live domain, whatever the database records say.

        Anything else is left alone and reported once per reason per
        stray episode rather than on every pass: at INFO when the code
        has positively established the device is legitimately in use,
        and at WARNING when it wanted to act but could not tell whether
        that was safe.
        """
        # Re-check the networks table immediately before deleting
        # anything. We deliberately test for the presence of the static
        # row rather than the object state, so a network which is merely
        # soft deleted still protects its device; only a hard deleted
        # (row gone) network is reapable on this test.
        claims = mariadb.find_network_vxids(overdue)

        # Only pay for the node and instance lookups when a claimed
        # stray might be cleanable on this node. On the network node,
        # and when nothing claimed is overdue, there is no disposition
        # the instance list could change, so skip it entirely. A claimed
        # stray which is protected forever does pay for this on every
        # pass, which is why it is one query -- see
        # _local_instance_vxids().
        this_node = None
        node_loaded = False
        protected_vxids = None
        if not config.NODE_IS_NETWORK_NODE and claims:
            # suppress_failure_audit because this runs on every pass for
            # as long as a claimed stray survives, and from_db() logs a
            # missing row as an error level audit event. The
            # _warn_once() reports below are the rate limited operator
            # signal for a node we cannot read.
            this_node = Node.from_db(
                config.NODE_NAME, suppress_failure_audit=True)
            node_loaded = True
            protected_vxids = self._local_instance_vxids(this_node)

        reapable = []
        teardown = []
        for vxid in overdue:
            if vxid not in claims:
                disposition = 'reap'
                reason = 'no network claims this vxid'
            elif config.NODE_IS_NETWORK_NODE:
                # The network node carries a device for every active
                # network by design, so a claimed vxid here is the
                # expected steady state, not an anomaly.
                self._note_once(
                    vxid, 'network node hosts every active network')
                continue
            elif protected_vxids is None:
                # Either this node has no row, or we could not read it.
                # Without the instance list we cannot tell a leaked
                # device from a live one, so protect it.
                self._warn_once(
                    vxid, 'the instances on this node could not be determined')
                continue
            elif vxid in protected_vxids:
                # _local_instance_vxids() proved a local instance is
                # attached to this network, so the device is exactly
                # where it should be.
                self._note_once(
                    vxid, 'an instance on this node is attached to it')
                continue
            else:
                disposition = 'teardown'
                reason = 'no instance on this node uses this network'

            # An independent, host local second opinion before we touch
            # anything. Everything above this point is the database's
            # view: that a network row is gone, or that no instance
            # record places a user of this network here. Both are the
            # correct sources, but both are records rather than
            # observations, and a lost update or a missed placement row
            # would look exactly like a leaked device after the grace
            # period. A guest tap enslaved to the bridge is proof that
            # a domain is attached to it right now, so one `ip link`
            # call on the paths which are about to mutate buys us
            # agreement between the records and the host.
            foreign = self._foreign_bridge_members(vxid)
            if foreign is None:
                self._warn_once(
                    vxid, 'the members of the bridge could not be determined')
                continue
            if foreign:
                self._warn_once(
                    vxid, 'devices which are not ours are enslaved to the '
                    'bridge', enslaved=foreign)
                continue

            if disposition == 'reap':
                reapable.append((vxid, reason))
            else:
                teardown.append((vxid, claims[vxid]))

        if not (teardown or reapable):
            return

        if not node_loaded:
            this_node = Node.from_db(
                config.NODE_NAME, suppress_failure_audit=True)

        for vxid, network_uuid in teardown:
            self._enqueue_stray_teardown(vxid, network_uuid, this_node)
        for vxid, reason in reapable:
            self._reap_stray_vxlan(vxid, reason, this_node)

    def _reconciliation_guard_fired(self, n, op_type):
        """Should this pass leave a drifted network alone?

        Two guards, both reading the network's own recent terminal
        operation history for one operation type. The type matters: a
        repair enqueued as a NetIPOp which can never succeed -- a
        permanently absent veth, a namespace in a state nothing here can
        fix -- would otherwise be re-enqueued on every pass forever,
        because a NetOp history knows nothing about it.

        The cooldown lets a single recent failure breathe before the
        same repair is tried again. The circuit breaker quiesces a
        network whose last K repairs all errored, until an operator (or
        a later successful reconciliation) clears it.

        The two histories clear differently, and the ``net_ip_op`` one
        is worth knowing about. It covers both halves of the routed
        address lifecycle, so a user's errored *unroute* counts against
        the automatic *route* repair; and because these repairs are the
        only thing which enqueues a NetIPOp for an otherwise-healthy
        network, K errored ops of either kind quiesce the repair with no
        self-clearing path. An operator clears it by routing or
        unrouting an address on the network by hand, which is the
        operator attention the circuit breaker is asking for anyway.

        A history which cannot be read fires the guard too: the repair
        it would have allowed is left for a later pass, which is what a
        guard that did fire would have done anyway, and the rest of this
        pass carries on.

        Returns True if the caller should skip this network.
        """
        recent = reconciliation_history(n, op_type, 1)
        if recent is None:
            return True
        if recent:
            _, state_value, update_time = recent[0]
            if (state_value == dbo.STATE_ERROR
                    and update_time > time.time()
                    - config.MAINTAIN_RECONCILE_COOLDOWN_SECONDS):
                n.add_event(
                    EVENT_TYPE_AUDIT,
                    'maintain pass skipped for network: recent '
                    'reconciliation error within cooldown window')
                return True

        circuit_k = config.MAINTAIN_RECONCILE_CIRCUIT_K
        history = reconciliation_history(n, op_type, circuit_k)
        if history is None:
            return True
        if (len(history) == circuit_k
                and all(h[1] == dbo.STATE_ERROR for h in history)):
            n.add_event(
                EVENT_TYPE_AUDIT,
                'network has failed reconciliation %d times in a '
                'row; quiesced pending operator attention' % (
                    circuit_k))

            # The instances on this network have no working network and
            # no way to find that out: the quiesce is recorded on the
            # network and nowhere else (issue 520). Once per episode,
            # not once per pass -- this branch is reached every 30
            # seconds for as long as the network stays quiesced, and
            # the point is to tell the owner, not to fill their event
            # log.
            #
            # Marked only once the instances have been told: a write
            # which fails -- a database blip is exactly the kind of
            # outage that quiesces a network -- is tried again next pass
            # rather than lost for the episode, and does not end the
            # pass for every network after this one.
            if str(n.uuid) not in QUIESCE_REPORTED:
                try:
                    signalled = n.signal_instances_of_failure(
                        'reconciliation quiesced after %d consecutive '
                        'failures, pending operator attention' % circuit_k)
                except Exception as e:
                    LOG.with_fields({'network_uuid': str(n.uuid)}).error(
                        f'Failed to tell instances their network is '
                        f'quiesced, will retry next pass: {e}')
                    return True
                QUIESCE_REPORTED.add(str(n.uuid))
                if signalled:
                    LOG.with_fields({
                        'network_uuid': str(n.uuid),
                        'instances': signalled
                    }).warning(
                        'Told instances their network is quiesced')
            return True

        QUIESCE_REPORTED.discard(str(n.uuid))
        return False

    def _report_pass_cost(self, pass_started, networks_considered,
                          health_seconds, networks_deferred,
                          networks_with_guests=None):
        """Report what one maintenance pass cost.

        The log line is emitted every pass. It is deliberately the
        cheap half of this: a report can reconstruct pass duration
        against network count from the log stream without the pass
        writing a database row every thirty seconds, which is how the
        queue waits are already reported (``tools/queue-wait-report.py``).

        Events are emitted only for conditions an operator can act on,
        and each is reported once per episode -- on the way in and on
        the way out -- rather than once per pass: a run of passes which
        outgrew ``PASS_INTERVAL_SECONDS``, and a run which spent its
        health check budget. One event per pass for the length of an
        incident would say nothing the first did not, while adding a
        database write every thirty seconds to the load which caused
        it. That is the same rule the per-network status events in
        ``network.py`` follow, and the reason they are once per episode
        too. Both conditions last as long as the degradation does, so
        neither is an exception to it; what an individual pass cost is
        on the log line.

        ``health_seconds`` is wall time inside ``is_okay()`` and
        ``is_mesh_okay()`` summed over the networks this pass
        considered. On the network node that is dominated by the DHCP
        readiness probe, so it is the term which grows with network
        count; the difference between it and ``pass_seconds`` is the
        fixed cost of the pass, the reconciliations it enqueued and the
        stray vxlan handling at its end.

        ``networks_with_guests`` is how many of this node's networks had
        an interface attached, which is one of the two inputs to the
        health check order; the other is having a routed address, which
        the pass already knows and counts nowhere. The read behind it
        degrades to an empty set on a database error, and the order with
        it to the routed networks and then longest-waiting; reporting
        the count is what makes that visible, as a zero against a node
        with guests. It is None, and left out, when the read is not
        made: on a hypervisor, or when the bound is disabled.

        A pass skipped by the queue-depth guard does no work and reports
        nothing here; its node event says why it was skipped.
        """
        pass_seconds = time.time() - pass_started
        fields = {
            'networks': networks_considered,
            'networks_deferred': networks_deferred,
            'pass_seconds': round(pass_seconds, 3),
            'health_check_seconds': round(health_seconds, 3),
        }
        if networks_with_guests is not None:
            fields['networks_with_guests'] = networks_with_guests
        LOG.with_fields(fields).info('Maintenance pass complete')

        # Spending the budget is worth saying out loud, because it means
        # some networks were not checked at all this pass. It is not an
        # overrun -- the bound is what stops the overrun -- so it is
        # reported whether or not the pass was slow, and against the node
        # for the same reason the overrun is: no single network is at
        # fault. It is reported once per run of deferring passes, on the
        # way in and on the way out, for the reason the latch above
        # gives.
        global BUDGET_DEFERRAL_REPORTED
        deferral_message = None
        if networks_deferred and not BUDGET_DEFERRAL_REPORTED:
            deferral_message = (
                'maintain pass spent its %.1f second health check budget '
                'and deferred %d networks to a later pass; further passes '
                'which defer are logged but not reported again until one '
                'reaches every network' % (
                    config.MAINTAIN_HEALTH_CHECK_BUDGET_SECONDS,
                    networks_deferred))
        elif not networks_deferred and BUDGET_DEFERRAL_REPORTED:
            deferral_message = (
                'maintain pass reached every network inside its health '
                'check budget again')

        # A pass this slow is reported against the node rather than any
        # one network, because no single network is at fault -- the cost
        # is the sum over all of them. It is latched exactly like the
        # deferral above, and for the same reason: the condition lasts
        # as long as the degradation does, so a row per pass would say
        # nothing the first one said while adding to the load which
        # caused it. What each pass cost is on the log line.
        global PASS_OVERRUN_REPORTED
        overrun = pass_seconds >= PASS_INTERVAL_SECONDS
        overrun_message = None
        if overrun and not PASS_OVERRUN_REPORTED:
            overrun_message = (
                'maintain pass took %.1f seconds, longer than its %d second '
                'interval; further passes which overrun are logged but not '
                'reported again until one fits' % (
                    pass_seconds, PASS_INTERVAL_SECONDS))
        elif not overrun and PASS_OVERRUN_REPORTED:
            overrun_message = (
                'maintain pass fits inside its %d second interval again'
                % PASS_INTERVAL_SECONDS)

        if not deferral_message and not overrun_message:
            return

        # One node read for both, since a degraded pass is exactly the
        # one which both defers and overruns.
        n = Node.from_db(config.NODE_NAME, suppress_failure_audit=True)
        if not n:
            return
        if deferral_message:
            n.add_event(EVENT_TYPE_AUDIT, deferral_message, extra=fields)
            BUDGET_DEFERRAL_REPORTED = bool(networks_deferred)
        if overrun_message:
            n.add_event(EVENT_TYPE_AUDIT, overrun_message, extra=fields)
            PASS_OVERRUN_REPORTED = overrun

    def execute(self):
        LOG.info('Starting network maintenance')
        last_loop = 0

        while daemon.check_abort_path(self.abort_path):
            if time.time() - last_loop < PASS_INTERVAL_SECONDS:
                time.sleep(1)
                continue

            last_loop = time.time()
            LOG.info('Maintaining existing networks')

            # What this pass cost, reported at the end of it. The pass
            # does work proportional to the number of networks this node
            # is on, and on the network node the most expensive part of
            # that is the DHCP readiness probe inside
            # ``Network.is_okay()`` -- an interpreter start through
            # privexec into the network's namespace, whose worst case is
            # ``DHCP_PROBE_TIMEOUT``, once per DHCP network per pass.
            # Nothing measured any of it, so there was no way to say
            # whether a pass on a node with many networks still fits
            # inside its own cadence (issue 4971).
            pass_started = time.time()
            health_seconds = 0.0
            networks_considered = 0
            networks_deferred = 0

            # Queue-depth safety guard. If the network queue family is
            # already backed up, piling more reconciliation requests on
            # top of it is counterproductive. Skip the entire pass --
            # including the extra-vxlan check at the end, which is not
            # actionable when the queue is overloaded anyway.
            total_depth = self._combined_network_queue_depth()
            if total_depth is None:
                # An unreadable depth is not an idle queue. Skipping is
                # the arm which fails safe: this pass only ever adds
                # reconciliation work to that queue family, and adding
                # to a queue family whose depth the database tier cannot
                # report is what this guard exists to prevent.
                # No node event is written for it -- that write goes to
                # the tier which just failed to answer -- so the latched
                # log line in the depth read is the operator signal.
                continue
            if total_depth > config.MAINTAIN_QUEUE_DEPTH_THRESHOLD:
                n = Node.from_db(config.NODE_NAME)
                if n:
                    n.add_event(
                        EVENT_TYPE_AUDIT,
                        'maintain pass skipped: combined network queue '
                        'depth %d exceeds threshold %d' % (
                            total_depth,
                            config.MAINTAIN_QUEUE_DEPTH_THRESHOLD))
                continue

            # Discover what networks are present
            _, _, vxid_to_mac = util_network.discover_interfaces()

            # Determine what networks we should be on
            host_networks = []
            seen_vxids = []

            if not config.NODE_IS_NETWORK_NODE:
                # For normal nodes, just the ones we have instances for.
                # ``inst.interfaces`` queries the network_interfaces table
                # live, so the instance-cache fallback that used to live
                # here is no longer needed.
                for inst in instance.Instances([instance.this_node_filter],
                                               prefilter='healthy'):
                    # Is the instance built yet?
                    if inst.state.value in [dbo.STATE_INITIAL,
                                            instance.Instance.STATE_PREFLIGHT,
                                            dbo.STATE_CREATING]:
                        continue

                    for ni in inst.interfaces:
                        if ni.network_uuid not in host_networks:
                            host_networks.append(ni.network_uuid)
            else:
                # For network nodes, its all networks
                for n in network.Networks([], prefilter='active'):
                    host_networks.append(n.uuid)

            # Determine what routed ips should exist for a given network. We do
            # this once to avoid doing it over and over below.
            routed_by_network = defaultdict(list)
            fn = network.floating_network()
            if fn:
                # fn should never be None, but we do in fact see it during
                # installation at the moment and I am not sure why. I suspect
                # a startup race.
                # One read for the whole table, not one per address --
                # this runs every maintenance cycle (issue 3655). Iterate
                # the reservation bodies from the snapshot but still walk
                # fn.ipam.in_use, so an in-use address with no reservation
                # row is not silently skipped.
                reservations = fn.ipam.get_all_reservations()
                for addr in fn.ipam.in_use:
                    resv = reservations.get(addr)
                    if resv and resv.reservation_type == ReservationType.ROUTED:
                        routed_by_network[resv.user_uuid].append(addr)

            # Ensure we are on every network we have a host for, taking
            # the ones which have waited longest for a health check
            # first. With a health check budget the tail of this list
            # may not be checked this pass, and the order is what makes
            # that tail the next pass's first business.
            #
            # Which networks have something on them only reorders the
            # list, and the order only matters when the budget can run
            # out, so with the bound disabled the read is not worth
            # making. Nor is it on a hypervisor, whose networks all come
            # from its own instances' interfaces and so all have guests.
            #
            # A network's routed addresses put it in the first tier
            # alongside the networks with guests. A routed address
            # belongs to the network rather than to an interface, so a
            # network carrying one and no guests would otherwise sort
            # into the empty tier -- and the deferral below skips the
            # whole loop body, so its routed address route repair
            # (issue 3662) would wait with its health check. The
            # justification for the tier ordering is that an empty
            # network has nothing which can fail to get a DHCP lease,
            # and that does not hold for a routed address.
            busy_networks = frozenset()
            networks_with_guests = None
            if (config.NODE_IS_NETWORK_NODE
                    and config.MAINTAIN_HEALTH_CHECK_BUDGET_SECONDS):
                with_interfaces = networks_with_interfaces()
                # Counted off the interface read alone, because what
                # the count is for is making a degraded read visible:
                # a zero against a node with guests says the order fell
                # back to longest-waiting. Routed networks are in the
                # tier but not in the count, which is why the field is
                # named for guests.
                networks_with_guests = sum(
                    1 for u in host_networks if str(u) in with_interfaces)
                busy_networks = (with_interfaces
                                 | {str(u) for u in routed_by_network})
            for network_uuid in health_check_order(
                    host_networks, busy_networks):
                n = network.Network.from_db(
                    network_uuid, suppress_failure_audit=True)
                if not n:
                    continue

                # If this network is in state delete_wait, then we should
                # remove it if it has no interfaces left. The REST DELETE
                # handler already enqueues a delete op when transitioning a
                # network into DELETE_WAIT (see external_api/network.py),
                # so the per-target gate below avoids racing a duplicate op
                # against the in-flight one. This path therefore only fires
                # for genuinely orphaned DELETE_WAIT networks -- e.g. ones
                # left over from a crashed API request, or upgrades from
                # before the API began self-enqueuing.
                if n.state.value == dbo.STATE_DELETE_WAIT:
                    if (not n.networkinterfaces
                            and not mariadb.has_pending_cluster_operation_target(
                                target_object_type=ObjectType.NETWORK,
                                target_uuid=str(n.uuid))):
                        LOG.with_fields({'network': n}).info(
                            'Removing stray delete_wait network')
                        net_create_and_enqueue(
                            network_uuid=str(n.uuid),
                            tasks=[net_tasks.network_apply_delete_network_node],
                            priority=PRIORITY.background)

                    # We skip maintenance on all delete_wait networks
                    continue

                # Track what vxlan ids we've seen
                seen_vxids.append(n.vxid)

                if time.time() - n.state.update_time < 60:
                    # Network state changed in the last minute, punt for now
                    continue

                # Health check budget. A healthy network costs tens of
                # milliseconds to check on the network node (four execs,
                # one an interpreter start, plus database reads), so a
                # well node reaches this only once it is on more networks
                # than the budget covers. What it is for is the degraded
                # case, where every unreachable dnsmasq costs a full
                # DHCP_PROBE_TIMEOUT and the pass can take longer to
                # check its networks than the interval it runs at (issue
                # 4971). The networks not reached this pass are the ones
                # this list starts with next pass.
                #
                # The continue skips the whole rest of this body for a
                # deferred network, not just its health check: no routed
                # address check, no repair and no mesh ensure is enqueued
                # for it this pass. That is the point -- without a health
                # check there is nothing to say a repair is needed -- but
                # it does mean all of its reconciliation waits for the
                # pass which reaches it.
                #
                # This sits below the seen_vxids append on purpose: a
                # network missing from seen_vxids looks stray to the
                # reaper at the end of the pass, so deferring a network
                # before that point would have its devices deleted for
                # no reason other than the pass running out of time.
                budget = config.MAINTAIN_HEALTH_CHECK_BUDGET_SECONDS
                if budget and health_seconds >= budget:
                    networks_deferred += 1
                    continue

                HEALTH_CHECK_LAST[str(n.uuid)] = time.time()
                networks_considered += 1
                health_started = time.time()
                network_okay = n.is_okay()
                mesh_okay = n.is_mesh_okay() if network_okay else False
                health_seconds += time.time() - health_started

                # Routed addresses are the third thing which can drift:
                # either of the two routes for one can be missing on a
                # network which is otherwise perfectly healthy (issue
                # 3662). Reading the routing tables costs execs, so only
                # networks which have routed addresses at all are
                # candidates, and only on the node whose namespaces they
                # are.
                #
                # ``mesh_okay`` is part of this for the same reason the
                # pending-operation gate sits above the probe below: a
                # network whose mesh has drifted takes the mesh repair
                # branch and discards whatever the probe would have
                # said, so paying for the execs is pure waste.
                routed_here = (config.NODE_IS_NETWORK_NODE and network_okay
                               and mesh_okay
                               and n.uuid in routed_by_network)

                if network_okay and mesh_okay and not routed_here:
                    # No drift detected for this network on this pass,
                    # so any quiesce episode is over and the next one
                    # should be reported afresh.
                    QUIESCE_REPORTED.discard(str(n.uuid))
                    continue

                # Per-network gating. If a cluster operation targeting
                # this network is already in flight, skip this pass --
                # the in-flight op will fix the drift when it runs. This
                # sits above the namespace route read so a network which
                # is already being reconciled does not pay for a probe
                # whose answer is discarded here anyway.
                if mariadb.has_pending_cluster_operation_target(
                        target_object_type=ObjectType.NETWORK,
                        target_uuid=str(n.uuid)):
                    continue

                missing_routes = []
                if routed_here:
                    missing_routes = missing_routed_address_routes(
                        n, routed_by_network[n.uuid])

                if network_okay and mesh_okay and not missing_routes:
                    # The only thing which might have drifted had not,
                    # so this network is as clean as the one above and
                    # its quiesce episode is over too.
                    QUIESCE_REPORTED.discard(str(n.uuid))
                    continue

                # Which repair this pass is heading for decides which
                # operation history the guards below should read. A
                # network whose only problem is a missing route is
                # repaired with a NetIPOp, and a NetOp history says
                # nothing about whether that has been failing.
                route_repair_only = network_okay and mesh_okay
                guard_op_type = 'net_ip_op' if route_repair_only else 'net_op'

                if self._reconciliation_guard_fired(n, guard_op_type):
                    continue

                # Drift remains and no guard fired.
                if route_repair_only:
                    # The network and its mesh are both fine; all that is
                    # missing is the in-namespace route for one or more
                    # routed addresses. Re-routing the address installs
                    # both of its routes and is idempotent, so this needs
                    # nothing rebuilt.
                    n.add_event(
                        EVENT_TYPE_STATUS,
                        'restoring in-namespace routes for routed addresses',
                        extra={'floating': missing_routes})
                    for address in missing_routes:
                        net_ip_create_and_enqueue(
                            network_uuid=str(n.uuid),
                            ip=address,
                            tasks=[net_ip_tasks.route_address],
                            priority=PRIORITY.background)
                    continue

                if network_okay:
                    # The network itself is fine; only the vxlan mesh
                    # has drifted. A full recreate is not needed --
                    # enqueue the targeted repair on this node's queue
                    # and move on. Any missing routed address route waits
                    # for the pass after the mesh comes back.
                    n.add_event(
                        EVENT_TYPE_STATUS,
                        'Repairing drifted vxlan mesh on this node')
                    net_create_and_enqueue(
                        network_uuid=str(n.uuid),
                        tasks=[net_tasks.network_ensure_mesh],
                        priority=PRIORITY.background,
                        target=str(config.NODE_UUID),
                        family='network')
                    continue

                # Enqueue the appropriate reconciliation at background
                # priority and move on -- maintain does not wait for
                # completion.
                if config.NODE_IS_NETWORK_NODE:
                    n.add_event(
                        EVENT_TYPE_STATUS,
                        'Recreating not okay network on network node')
                    net_create_and_enqueue(
                        network_uuid=str(n.uuid),
                        tasks=[net_tasks.network_apply_create_network_node],
                        priority=PRIORITY.background)

                    # If the network node was missing a network, then that
                    # implies that we also need to re-create all of the
                    # floating IPs for that network.
                    for ni in n.networkinterfaces:
                        floating_addr = ni.floating.get('floating_address')
                        if floating_addr:
                            net_create_and_enqueue(
                                network_uuid=str(n.uuid),
                                tasks=[net_tasks.network_add_floating_ip],
                                priority=PRIORITY.background,
                                floating_address=floating_addr,
                                inner_address=ni.ipv4)

                    # It also implies we should create all the routed IPs
                    # for that network too.
                    if n.uuid in routed_by_network:
                        for addr in routed_by_network[n.uuid]:
                            net_ip_create_and_enqueue(
                                network_uuid=str(n.uuid),
                                ip=addr,
                                tasks=[net_ip_tasks.route_address],
                                priority=PRIORITY.background)
                else:
                    n.add_event(
                        EVENT_TYPE_STATUS,
                        'recreating not okay network on hypervisor')
                    nn_create_and_enqueue(
                        str(config.NODE_UUID), n.uuid,
                        [nn_tasks.network_apply_create_hypervisor],
                        PRIORITY.background)

                # Ensure the VXLAN mesh is up to date on this hypervisor.
                # Mesh updates are per-hypervisor, so this routes to the
                # per-node ``network`` family rather than the cluster-wide
                # networknode family.
                net_create_and_enqueue(
                    network_uuid=str(n.uuid),
                    tasks=[net_tasks.network_ensure_mesh],
                    priority=PRIORITY.background,
                    target=str(config.NODE_UUID),
                    family='network')

            forget_unvisited_quiesces(host_networks)

            # Determine if there are any extra vxids
            extra_vxids = set(vxid_to_mac.keys()) - set(seen_vxids)

            # We keep a global cache of extra vxlans we've seen before, so that
            # we only act on them once they've been stray for the whole grace
            # period.
            for vxid in EXTRA_VLANS_HISTORY.copy():
                if vxid not in extra_vxids:
                    del EXTRA_VLANS_HISTORY[vxid]
                    EXTRA_VLANS_WARNED.pop(vxid, None)
            for vxid in extra_vxids:
                if vxid not in EXTRA_VLANS_HISTORY:
                    EXTRA_VLANS_HISTORY[vxid] = time.time()

            # Act on extra vxlans which have been stray for longer than the
            # grace period.
            overdue = [
                vxid for vxid in EXTRA_VLANS_HISTORY
                if (time.time() - EXTRA_VLANS_HISTORY[vxid]
                    > config.MAINTAIN_STRAY_VXLAN_GRACE_SECONDS)]
            if overdue:
                global STRAY_VXLAN_HANDLING_FAILING
                try:
                    self._handle_stray_vxlans(overdue)
                    STRAY_VXLAN_HANDLING_FAILING = False
                except Exception as e:
                    # This is the last work the pass does, and the
                    # only part of it which depends on an RPC added
                    # after the rest of the daemon shipped. An sf-net
                    # talking to an sf-database which does not
                    # implement FindNetworkVxids yet answers
                    # UNIMPLEMENTED, which is not retryable, so without
                    # this the maintain thread would die and be
                    # restarted by the monitor every 30 seconds for the
                    # length of the mixed version window -- taking the
                    # rest of the pass with it. Stray vxlans are the
                    # least urgent thing maintain does; nothing else
                    # here should be lost because of them.
                    #
                    # Both the mixed version window and a database
                    # outage make this fire on every 30 second pass for
                    # as long as they last, so only record the
                    # exception on the transition into failure --
                    # otherwise the guard becomes a louder version of
                    # the log storm this reaper exists to fix.
                    if not STRAY_VXLAN_HANDLING_FAILING:
                        STRAY_VXLAN_HANDLING_FAILING = True
                        util_exceptions.ignore_exception(
                            'network maintain stray vxlan handling', e)

            # Last, so pass_seconds is the whole pass: the stray vxlan
            # handling above is an RPC, instance reads, execs and
            # enqueues, and a pass which overran only there would
            # otherwise report a duration inside its cadence.
            self._report_pass_cost(
                pass_started, networks_considered, health_seconds,
                networks_deferred, networks_with_guests)
