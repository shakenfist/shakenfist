from collections import defaultdict
import time
import itertools

from shakenfist_utilities import logs  # noreorder

from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.config import config
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import FLOATING_NETWORK_UUID
from shakenfist.constants import get_object_class
from shakenfist.daemons import daemon
from shakenfist import exceptions
from shakenfist.exceptions import ProcessExecutionError
from shakenfist import mariadb
from shakenfist.network import network
from shakenfist.network import interface
from shakenfist.schema.ipam_reservation import ReservationType
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.schema.operations.net_op \
    import create_and_enqueue as net_create_and_enqueue
from shakenfist.schema.operations.net_op import model_tasks as net_tasks
from shakenfist.util import concurrency as util_concurrency
from shakenfist.util import network as util_network


LOG, _ = logs.setup(__name__)


# How long an address must look leaked, continuously and across more than
# one sweep, before we act on it. The lifecycle operations which own
# floating IPs are not atomic, so a single sweep can easily observe an
# object mid-teardown and mistake it for a leak. Requiring the same
# address to look leaked for this long means an in flight delete (seconds)
# never gets reaped, while a genuine leak (forever) still does.
LEAK_CONFIRMATION_SECONDS = 300

# Addresses which looked leaked on previous sweeps, mapped to the time we
# first saw them look that way. Rebuilt on every sweep, so an address
# which stops looking leaked forgets its history.
_leak_candidates: dict[str, float] = {}

# How long a floating address which has just had a repair enqueued is
# left alone. An address which cannot be installed would otherwise have
# an operation enqueued for it on every thirty second sweep forever; at
# this interval a persistent failure costs one operation per address per
# five minutes, which is enough to keep trying and little enough to
# leave the queue and the operator's event stream readable. The repair
# itself is idempotent, so the cost of waiting is only latency.
FLOAT_REPAIR_COOLDOWN_SECONDS = 300

# When each floating address last had a repair enqueued. Pruned to the
# addresses the current sweep knows about, so a released address does
# not hold an entry forever.
_repair_attempted: dict[str, float] = {}

# Whether the bulk floating gateway read has been failing, so the
# fallback is logged on the transition into failure rather than on
# every 30 second sweep for the length of a mixed version window.
_bulk_gateway_read_failing = False


def _network_floating_gateways():
    """Every assigned floating gateway, keyed by network uuid -- or None.

    One read for the whole sweep, instead of one GetNetworkAttributes
    per active network below. The attributes row is deliberately
    uncacheable and this sweep runs on every sf-net node every 30
    seconds, so the per-network read made this pair's database rate
    scale with node count times network count (issue 3976) -- the same
    per-object access shape issue 3655 removed for reservations.

    Returns None when the tier answered and the call failed. Every
    non-retryable status arrives as DatabaseCallFailed, UNIMPLEMENTED --
    how an sf-database from before this RPC answers, for the length of
    a mixed version window -- included. The one which matters is
    RESOURCE_EXHAUSTED: this reply grows with the
    cluster, and outgrowing the message limit is the realistic way this
    read fails (the #3638 shape). Each falls back to per-network
    attribute reads -- the old shape at the old cost, not a wrong
    answer, since each of those reads raises rather than answering
    absent if it fails in turn.

    An unreachable database tier is different and propagates as
    DatabaseUnavailable, aborting the sweep, because every read after
    this one would fail the same way. DatabaseCallFailed subclasses it,
    so it is caught by name first.
    """
    global _bulk_gateway_read_failing
    try:
        gateways = mariadb.get_network_floating_gateways()
    except exceptions.DatabaseCallFailed as e:
        if not _bulk_gateway_read_failing:
            _bulk_gateway_read_failing = True
            LOG.warning(
                'Bulk floating gateway read failed, falling back to '
                'per-network attribute reads: %s' % e)
        return None
    _bulk_gateway_read_failing = False
    return gateways


def _rescue_reservation(ipam, address, owner, reservation_type, log, message):
    """Repair a missing reservation, logging expected-versus-actual state.

    Called when an active object holds ``address`` but the sweep's
    ``in_use`` snapshot has no reservation for it. The snapshot is taken
    at the start of the sweep, so an address whose owner reserved it
    mid-sweep presents exactly the same way -- ``reserve()`` refusing to
    write is how the two cases are told apart. Only a reserve which
    actually wrote a row, or a refusal where the address turns out to be
    held by someone other than its expected owner, is an error; both are
    logged with the expected and actual reservation state so an
    occurrence is diagnosable after the fact (issue 3984).
    """
    if ipam.reserve(address, owner, reservation_type,
                    'Rescued from incorrect registration'):
        log.with_fields({
            'expected_user': owner,
            'expected_type': reservation_type.value,
            'actual_reservation': None
        }).error(message)
        return

    # reserve() refused, so the address is reserved now despite not being
    # in the snapshot. A reservation held by the expected owner was
    # written after the snapshot -- benign sweep skew, not a fault. Any
    # other holder means the address is double booked, which a rescue
    # cannot repair.
    actual = ipam.get_reservation(address)
    fields = {
        'expected_user': owner,
        'expected_type': reservation_type.value,
        'actual_reservation': actual.to_legacy_dict() if actual else None
    }
    if actual and (actual.user_type, str(actual.user_uuid)) == owner:
        log.with_fields(fields).info(
            'Floating reservation appeared mid-sweep, no rescue required')
    else:
        log.with_fields(fields).error(message)


def repair_unplumbed_floating_addresses(floats_by_network):
    """Re-install floating addresses which are absent from their namespace.

    A floating address is a veth pair whose inner end carries the
    address inside the network's namespace, and nothing until now
    compared that against the database. ``Network.is_okay()`` audits the
    bridge, dnsmasq and the namespace NAT rules and has never looked at
    floating addresses, so a float which fails to land -- the window
    after a network node reboot, where every add for a network is
    enqueued at once, being the costly case -- stays absent with the
    cluster reporting itself healthy, and the only way to see it is to
    diff ``ip netns exec`` against the database by hand (issue 5346).
    This is the floating-address half of the audit the routed-address
    repair in the network maintainer already does for routes (#3662).

    One exec per network which has a floating address at all, on the
    network node only, on a sweep which already walks every active
    interface -- so no new database reads, and nothing paid by a cluster
    with no floats.

    Two guards keep a repair from fighting something which is already
    fixing the network. An operation already targeting the network
    installs the floats on its way past, so this stays out of its way
    rather than enqueueing a second op behind it; and an address which
    has just been repaired is left alone for
    FLOAT_REPAIR_COOLDOWN_SECONDS, so a float which cannot be installed
    costs one operation per cooldown rather than one per sweep.
    """
    now = time.time()
    known = {fa for floats in floats_by_network.values() for fa, _ in floats}
    for address in set(_repair_attempted) - known:
        del _repair_attempted[address]

    for network_uuid, floats in floats_by_network.items():
        if network_uuid == str(FLOATING_NETWORK_UUID):
            continue

        try:
            present = util_network.get_namespace_addresses(network_uuid)
        except ProcessExecutionError as e:
            # No namespace, or an exec layer which could not answer.
            # A missing namespace is a larger drift than a missing
            # address and rebuilding the network is what fixes it,
            # which re-installs these addresses on the way past.
            LOG.with_fields({
                'network': network_uuid,
                'exit_code': e.exit_code,
                'stderr': e.stderr
            }).info('Could not read namespace for floating address audit')
            continue

        missing = [
            (fa, inner) for fa, inner in floats
            if fa not in present
            and now - _repair_attempted.get(fa, 0)
            > FLOAT_REPAIR_COOLDOWN_SECONDS
        ]
        if not missing:
            continue

        if mariadb.has_pending_cluster_operation_target(
                target_object_type=ObjectType.NETWORK,
                target_uuid=network_uuid):
            continue

        n = network.Network.from_db(network_uuid)
        if not n or n.state.value not in n.ACTIVE_STATES:
            continue

        for fa, inner in missing:
            _repair_attempted[fa] = now
            LOG.with_fields({
                'network': network_uuid,
                'address': fa,
                'inner': inner
            }).warning('Floating address is not plumbed, repairing')
            n.add_event(
                EVENT_TYPE_AUDIT,
                'floating address missing from namespace, reinstalling',
                extra={'floating': fa, 'inner': inner})
            net_create_and_enqueue(
                network_uuid=network_uuid,
                tasks=[net_tasks.network_add_floating_ip],
                priority=PRIORITY.background,
                floating_address=fa,
                inner_address=inner)


def reap_floating_ips():
    """Run one reconciliation sweep of the floating network's IPAM.

    Rescues active gateways and floating addresses whose reservation
    has gone missing, then releases reservations with no matching
    user. Split out of ``Job.execute`` so the sweep is unit
    testable. Returns True if a sweep ran, False if there was no
    floating network to sweep.
    """
    floating_network = network.floating_network()
    if not floating_network:
        return False

    # One read of the reservation table for the whole pass. Every loop below
    # walks the in-use addresses, and IPAM.in_use is a property that issues a
    # fresh GetAddressesInUse round trip on each access -- so reading it per
    # address, or even once per loop, is the per-address access shape issue
    # 3655 exists to remove.
    #
    # in_use is snapshotted rather than derived from the reservations dict.
    # The two are the same SELECT differing only in projected columns, so
    # their keys agree -- but the loops below deliberately handle an address
    # which is in use with no reservation row, that being the leak this sweep
    # exists to find, and deriving one from the other would quietly delete
    # that path along with its tests.
    #
    # Snapshot skew is safe. On the rescue paths a stale entry means at worst
    # a reserve() which returns False -- which _rescue_reservation inspects
    # rather than mistaking for a repaired fault (issue 3984), and
    # read-then-reserve was never atomic anyway. On the leak path an address
    # must look leaked across
    # LEAK_CONFIRMATION_SECONDS -- ten consecutive sweeps -- before anything
    # is released, so an address reserved after this snapshot drops out on
    # the next pass long before it could be reaped.
    reservations = floating_network.ipam.get_all_reservations()
    in_use = floating_network.ipam.in_use

    LOG.debug('Floating network registrations: %s' % in_use)

    # Collect floating gateways and floating IPs, while ensuring that
    # they are correctly reserved on the floating network as well. The
    # gateways come from one bulk read (see _network_floating_gateways
    # for why); reading n.floating_gateway per network is the fallback
    # for the mixed version window only.
    gateways = _network_floating_gateways()

    floating_gateways = []
    for n in network.Networks([], prefilter='active'):
        if gateways is None:
            fg = n.floating_gateway
        else:
            fg = gateways.get(str(n.uuid))
        if fg:
            floating_gateways.append(fg)
            if fg not in in_use:
                _rescue_reservation(
                    floating_network.ipam, fg, n.unique_label(),
                    ReservationType.GATEWAY,
                    LOG.with_fields({'network': n.uuid, 'address': fg}),
                    'Floating gateway not reserved correctly')
    LOG.info('Found floating gateways: %s' % floating_gateways)

    floating_addresses = []
    floats_by_network = defaultdict(list)
    for ni in interface.NetworkInterfaces([], prefilter='active'):
        fa = ni.floating.get('floating_address')
        if fa:
            floating_addresses.append(fa)
            # The inner address comes from the interface's own record
            # rather than being looked up again when a repair is
            # enqueued below, so the pair this sweep decided about is
            # the pair the repair carries.
            floats_by_network[str(ni.network_uuid)].append((fa, ni.ipv4))
            if fa not in in_use:
                _rescue_reservation(
                    floating_network.ipam, fa, ni.unique_label(),
                    ReservationType.FLOATING,
                    LOG.with_fields({'interface': ni.uuid, 'address': fa}),
                    'Floating address not reserved correctly')
    LOG.info('Found floating addresses: %s' % floating_addresses)

    # Everything above this point compares the database with itself. The
    # host is the other half, and nothing else audits it.
    if config.NODE_IS_NETWORK_NODE:
        repair_unplumbed_floating_addresses(floats_by_network)

    floating_routed = []
    for addr in in_use:
        reservation = reservations.get(addr)
        if not reservation:
            continue
        if reservation.reservation_type != ReservationType.ROUTED:
            continue
        if reservation.user_type != ObjectType.NETWORK:
            LOG.with_fields({
                'address': addr,
                'user_type': reservation.user_type,
                'user_uuid': reservation.user_uuid
            }).error(
                'Objects of type %s should not be routing floating IPs!'
                % reservation.user_type)
            continue

        n = network.Network.from_db(str(reservation.user_uuid))
        if not n:
            LOG.with_fields({
                'address': addr,
                'user_uuid': reservation.user_uuid
            }).error('Routed IP reserved by missing network')
            continue

        floating_routed.append(addr)
    LOG.info('Found routed addresses: %s' % floating_routed)

    floating_reserved = [
        floating_network.ipam.get_address_at_index(0),
        floating_network.ipam.get_address_at_index(1),
        floating_network.ipam.broadcast_address,
        floating_network.ipam.network_address
    ]
    LOG.info('Found floating reservations: %s' % floating_reserved)

    floating_halo = list(floating_network.ipam.get_haloed_addresses())
    LOG.info('Found floating deletion halos: %s' % floating_halo)

    # A manual reservation is held for something outside the cluster, so
    # there is no object for the leak check below to find and it would
    # otherwise look leaked forever. Holding a floating IP for an
    # external device -- a hardware load balancer, a router's VIP -- is
    # the same need the feature exists for on a virtual network, so the
    # address is protected here rather than being refused at the API.
    # Nothing releases it implicitly; only an explicit DELETE does.
    floating_manual = [
        addr for addr, res in reservations.items()
        if res.reservation_type == ReservationType.MANUAL
    ]
    LOG.info('Found floating manual reservations: %s' % floating_manual)

    # Now the reverse check. Test if there are any reserved IPs which
    # are not actually in use. Free any we find.
    now = time.time()
    leaks = []
    candidates = {}
    for ip in in_use:
        if ip not in itertools.chain(floating_gateways,
                                     floating_addresses,
                                     floating_routed,
                                     floating_reserved,
                                     floating_halo,
                                     floating_manual):
            # This IP needs to have been allocated more than 300 seconds
            # ago to ensure that the network setup isn't still queued.
            # An address which is in use but has no reservation row at
            # all is precisely the leak this sweep exists to find, so it
            # must fall through rather than be skipped. It also has no
            # age to test -- which is why this used to subtract None from
            # a float and raise.
            res = reservations.get(ip)
            if res and now - res.reserved_at < 300:
                continue

            # However, the inverse is also true -- the deletion of whatever
            # was using this address might still be in process.
            if res and res.user_type and res.user_uuid:
                o = get_object_class(res.user_type).from_db(str(res.user_uuid))
                if o:
                    obj_state = o.state
                    if (
                        obj_state.value == dbo.STATE_DELETED and
                        now - obj_state.update_time < 300
                    ):
                        continue

            # This address _looks_ leaked, but the observations which got
            # us here are not a consistent snapshot -- the object holding
            # the address might have been torn down between the scan above
            # and the reservation lookup here. Only act once the address
            # has looked leaked for LEAK_CONFIRMATION_SECONDS of
            # continuous observation, which no in flight teardown lasts
            # for (issue 3645).
            first_seen = _leak_candidates.get(ip, now)
            candidates[ip] = first_seen
            if now - first_seen < LEAK_CONFIRMATION_SECONDS:
                LOG.with_fields({
                    'address': ip,
                    'first_seen': first_seen
                }).info('Floating IP might have leaked, awaiting confirmation')
                continue

            # A leak!
            LOG.warning(f'Floating IP {ip} has leaked.')
            leaks.append(ip)

    _leak_candidates.clear()
    _leak_candidates.update(candidates)

    for ip in leaks:
        LOG.warning('Leaked floating IP %s has been released.' % ip)
        floating_network.ipam.release(ip)

    return True


class Job(util_concurrency.Job):
    def __init__(self, name):
        super().__init__()
        self.name = name

        self.abort_path = f'/run/sf/net-{name}.abort'
        daemon.clear_abort_path(self.abort_path)

    def execute(self):
        LOG.info('Starting floating IP reaper')
        last_loop = 0

        while daemon.check_abort_path(self.abort_path):
            if time.time() - last_loop < 30:
                time.sleep(1)
                continue

            last_loop = time.time()

            # Ensure we haven't leaked any floating IPs (because we used to).
            if not reap_floating_ips():
                return
