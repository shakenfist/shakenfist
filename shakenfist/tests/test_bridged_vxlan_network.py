# Copyright 2019 Michael Still and contributors
"""Tests for `shakenfist.network.bridged_vxlan_network.BridgedVXLanNetwork`.

These tests construct a `BridgedVXLanNetwork` around a `mock.MagicMock`
network, patch the heavy collaborators (`util_concurrency`,
`Instance.from_db`, `Node.from_db`), and confirm that the lifted
``_apply_ensure_mesh`` body invokes the privexec call with the right
arguments and that event emission is gated on non-empty diff sets.
"""

from unittest import mock

from shakenfist.config import SFConfig
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.constants import EVENT_TYPE_MUTATE
from shakenfist.constants import FLOATING_NETWORK_UUID
from shakenfist.exceptions import ClusterOperationEnqueueFailed
from shakenfist.exceptions import NotOnNetworkNode
from shakenfist.exceptions import ProcessExecutionError
from shakenfist.network import bridged_vxlan_network
from shakenfist.tests import base
from shakenfist.util import concurrency as util_concurrency


def _make_network_mock(uuid='11111111-1111-4111-8111-111111111111', vxid=42,
                       networkinterfaces=()):
    """Build a mock object with the attributes _apply_ensure_mesh reads."""
    network = mock.MagicMock()
    network.uuid = uuid
    network.vxid = vxid
    network.networkinterfaces = list(networkinterfaces)
    # get_lock is used as a context manager
    network.get_lock.return_value.__enter__ = mock.Mock(return_value=None)
    network.get_lock.return_value.__exit__ = mock.Mock(return_value=False)
    return network


def _patch_network_node_config(test_case, **overrides):
    """Patch ``bridged_vxlan_network.config`` with NODE_IS_NETWORK_NODE=True.

    Almost every ``_apply_*`` method now asserts ``NODE_IS_NETWORK_NODE``
    on entry (see ``BridgedVXLanNetwork._require_network_node``) so tests
    that exercise those methods need to run as if they were the network
    node. Callers can override individual fields via ``overrides`` when
    they need to.
    """
    defaults = {
        'NODE_EGRESS_IP': '10.0.0.1',
        'NODE_MESH_IP': '10.0.0.1',
        'NETWORK_NODE_IP': '10.0.0.1',
        'NODE_IS_NETWORK_NODE': True,
    }
    defaults.update(overrides)
    patcher = mock.patch(
        'shakenfist.network.bridged_vxlan_network.config',
        SFConfig(**defaults))
    patcher.start()
    test_case.addCleanup(patcher.stop)


class BridgedVXLanNetworkRequireNetworkNodeTestCase(base.ShakenFistTestCase):
    """The ``_apply_*`` guard refuses to run on a non-network-node.

    These are the cases that previously surfaced as silent network bugs
    (DNS misses, floating IP not appearing); the guard turns them into
    a loud :class:`NotOnNetworkNode` at the call site.
    """

    def test_guard_raises_on_non_network_node(self):
        _patch_network_node_config(self, NODE_IS_NETWORK_NODE=False)
        network = _make_network_mock()
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
        self.assertRaises(
            NotOnNetworkNode, bvn._apply_update_dnsmasq)

    def test_guard_message_names_the_method(self):
        _patch_network_node_config(self, NODE_IS_NETWORK_NODE=False)
        network = _make_network_mock()
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
        try:
            bvn._apply_remove_nat()
        except NotOnNetworkNode as e:
            self.assertIn('_apply_remove_nat', str(e))
            return
        self.fail('expected NotOnNetworkNode')

    def test_guard_message_does_not_claim_an_election(self):
        """The one place the wording reaches somebody outside this repo.

        The role is static configuration: nothing elects a replacement
        when the node holding it is gone (issue 5332). A message which
        claims otherwise sends an operator looking for the election that
        moved the role, and there is none to find. The whole-tree guard
        in ``test_network_node_not_elected.py`` covers the comments; this
        pins the message a caller actually sees.
        """
        _patch_network_node_config(self, NODE_IS_NETWORK_NODE=False)
        network = _make_network_mock()
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
        try:
            bvn._apply_remove_nat()
        except NotOnNetworkNode as e:
            self.assertNotIn('elect', str(e))
            self.assertIn('not configured as it', str(e))
            return
        self.fail('expected NotOnNetworkNode')

    def test_guard_lets_hypervisor_methods_through(self):
        """``_apply_*_on_hypervisor`` legitimately run on hypervisors and
        must not be guarded."""
        _patch_network_node_config(self, NODE_IS_NETWORK_NODE=False)
        with mock.patch(
                'shakenfist.network.bridged_vxlan_network.'
                'util_concurrency.create_vxlan_interface'):
            network = _make_network_mock()
            network.mesh_nic = 'eth1'
            network.is_dead.return_value = False
            network.subst_dict.return_value = {
                'vx_bridge': 'br', 'vx_interface': 'vx',
            }
            bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
            # No exception expected.
            bvn._apply_create_on_hypervisor()


class BridgedVXLanNetworkApplyEnsureMeshTestCase(base.ShakenFistTestCase):
    """The mesh enumeration now lives on the wrapped Network
    (``mesh_desired_node_ips``, tested in test_net.py); the apply layer
    just writes the result to the FDB via privexec and emits events on
    a non-empty diff."""

    def setUp(self):
        super().setUp()

        # ``_apply_ensure_mesh`` is per-hypervisor (not network-node-only),
        # so no ``NODE_IS_NETWORK_NODE`` guard fires.
        _patch_network_node_config(
            self, NODE_EGRESS_IP='10.0.0.2', NODE_MESH_IP='10.0.0.2',
            NETWORK_NODE_IP='10.0.0.1')

        self.mock_ensure_vxlan_mesh = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_concurrency.ensure_vxlan_mesh').start()
        # Default: the vxlan device already exists on this node, so the
        # materialise-before-render path is not taken.
        self.mock_check_for_interface = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_network.check_for_interface',
            return_value=True).start()
        self.addCleanup(mock.patch.stopall)
        # Default: nothing added or removed.
        self.mock_ensure_vxlan_mesh.return_value = ([], [])

    def test_floating_network_short_circuits(self):
        network = _make_network_mock(uuid=FLOATING_NETWORK_UUID)
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_ensure_mesh()

        # No host mutation, no event, no lock, no enumeration.
        self.mock_ensure_vxlan_mesh.assert_not_called()
        network.mesh_desired_node_ips.assert_not_called()
        network.get_lock.assert_not_called()
        network.add_event.assert_not_called()

    def test_apply_ensure_mesh_writes_desired_node_ips(self):
        network = _make_network_mock(
            uuid='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', vxid=99)
        network.mesh_desired_node_ips.return_value = {
            '10.0.0.1', '10.0.0.3', '10.0.0.4'}
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_ensure_mesh()

        # No lock taken; the single-threaded dispatcher provides serialisation.
        network.get_lock.assert_not_called()

        # The privexec call receives the enumeration verbatim -- the
        # writer and the auditor (``Network.is_mesh_okay``) share it.
        self.mock_ensure_vxlan_mesh.assert_called_once_with(
            'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
            99,
            {'10.0.0.1', '10.0.0.3', '10.0.0.4'})

        # No events emitted because added/removed are both empty.
        network.add_event.assert_not_called()

    def test_apply_ensure_mesh_emits_added_event(self):
        network = _make_network_mock()
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        self.mock_ensure_vxlan_mesh.return_value = (['10.0.0.7'], [])

        bvn._apply_ensure_mesh()

        network.add_event.assert_called_once_with(
            EVENT_TYPE_MUTATE, 'add mesh elements',
            extra={'added': ['10.0.0.7']})

    def test_apply_ensure_mesh_emits_removed_event(self):
        network = _make_network_mock()
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        self.mock_ensure_vxlan_mesh.return_value = ([], ['10.0.0.8'])

        bvn._apply_ensure_mesh()

        network.add_event.assert_called_once_with(
            EVENT_TYPE_MUTATE, 'remove mesh elements',
            extra={'removed': ['10.0.0.8']})

    def test_apply_ensure_mesh_materialises_missing_device_on_hypervisor(
            self):
        """A missing vxlan device is created before the mesh render.

        Previously the privexec mesh handler treated a missing device
        as a benign no-op, leaving the mesh unrendered until the
        maintain loop's full recreate path noticed.
        """
        _patch_network_node_config(self, NODE_IS_NETWORK_NODE=False)
        self.mock_check_for_interface.return_value = False

        network = _make_network_mock()
        network.subst_dict.return_value = {
            'vx_bridge': 'br-vxlan-00002a',
            'vx_interface': 'vxlan-00002a',
        }
        network.mesh_desired_node_ips.return_value = {'10.0.0.1'}
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        with mock.patch.object(
                bvn, '_apply_create_on_hypervisor') as mock_create_hyp, \
            mock.patch.object(
                bvn, '_apply_create_on_network_node') as mock_create_nn:
            bvn._apply_ensure_mesh()

        mock_create_hyp.assert_called_once_with()
        mock_create_nn.assert_not_called()
        self.mock_ensure_vxlan_mesh.assert_called_once()
        network.add_event.assert_any_call(
            EVENT_TYPE_AUDIT,
            'vxlan device missing, creating before mesh render',
            extra={'vx_interface': 'vxlan-00002a'})

    def test_apply_ensure_mesh_materialises_missing_device_on_network_node(
            self):
        self.mock_check_for_interface.return_value = False

        network = _make_network_mock()
        network.subst_dict.return_value = {
            'vx_bridge': 'br-vxlan-00002a',
            'vx_interface': 'vxlan-00002a',
        }
        network.mesh_desired_node_ips.return_value = {'10.0.0.2'}
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        with mock.patch.object(
                bvn, '_apply_create_on_hypervisor') as mock_create_hyp, \
            mock.patch.object(
                bvn, '_apply_create_on_network_node') as mock_create_nn:
            bvn._apply_ensure_mesh()

        mock_create_nn.assert_called_once_with()
        mock_create_hyp.assert_not_called()
        self.mock_ensure_vxlan_mesh.assert_called_once()

    def test_apply_ensure_mesh_emits_both_events(self):
        network = _make_network_mock()
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        self.mock_ensure_vxlan_mesh.return_value = (
            ['10.0.0.7'], ['10.0.0.8'])

        bvn._apply_ensure_mesh()

        # The implementation logs the removed event first, then the added
        # event. We assert that both calls happen but do not pin the order
        # beyond what the current implementation guarantees, to keep the
        # test resilient to a later reorder.
        network.add_event.assert_any_call(
            EVENT_TYPE_MUTATE, 'remove mesh elements',
            extra={'removed': ['10.0.0.8']})
        network.add_event.assert_any_call(
            EVENT_TYPE_MUTATE, 'add mesh elements',
            extra={'added': ['10.0.0.7']})
        self.assertEqual(2, network.add_event.call_count)


class BridgedVXLanNetworkApplyFloatingIPTestCase(base.ShakenFistTestCase):
    """Tests for ``_apply_add_floating_ip`` and ``_apply_remove_floating_ip``.

    Both methods are simple lift-and-shifts of the floating-IP host-mutation
    bodies. The dispatcher (not the apply layer) is responsible for event
    correlation under the migrated design, so these methods do **not** emit
    audit events themselves.
    """

    def setUp(self):
        super().setUp()
        _patch_network_node_config(self)
        self.mock_add_floating_ip = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_concurrency.add_floating_ip').start()
        self.mock_remove_floating_ip = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_concurrency.remove_floating_ip').start()
        self.addCleanup(mock.patch.stopall)

    def test_apply_add_floating_ip_invokes_privexec(self):
        network = _make_network_mock(
            uuid='bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', vxid=42)
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_add_floating_ip('203.0.113.5', '10.0.0.5')

        network.get_lock.assert_not_called()
        self.mock_add_floating_ip.assert_called_once_with(
            'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
            '203.0.113.5', '10.0.0.5', vxid=42)
        # The apply layer does NOT emit events; that is the dispatcher's job.
        network.add_event.assert_not_called()

    def test_apply_add_floating_ip_declines_deleted_network(self):
        """A deleted network declines quietly instead of asking privexec to
        move a veth into a netns that no longer exists (issue 3962)."""
        network = _make_network_mock(
            uuid='dddddddd-dddd-4ddd-8ddd-dddddddddddd', vxid=43)
        network.state = mock.Mock()
        network.state.value = 'deleted'
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_add_floating_ip('203.0.113.7', '10.0.0.7')

        self.mock_add_floating_ip.assert_not_called()
        network.add_event.assert_called_once_with(
            EVENT_TYPE_AUDIT,
            'refusing to add floating ip to deleted network',
            extra={'floating': '203.0.113.7'})

    def test_apply_remove_floating_ip_invokes_privexec(self):
        network = _make_network_mock(
            uuid='cccccccc-cccc-4ccc-8ccc-cccccccccccc')
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_remove_floating_ip('203.0.113.6', '10.0.0.6')

        network.get_lock.assert_not_called()
        # remove_floating_ip in util_concurrency only takes uuid + floating
        # address (the inner address is informational at the dispatcher
        # level only).
        self.mock_remove_floating_ip.assert_called_once_with(
            'cccccccc-cccc-4ccc-8ccc-cccccccccccc', '203.0.113.6')
        network.add_event.assert_not_called()


class BridgedVXLanNetworkApplyRouteAddressTestCase(base.ShakenFistTestCase):
    """Tests for ``_apply_route_address`` and ``_apply_unroute_address``."""

    def setUp(self):
        super().setUp()
        _patch_network_node_config(self)
        self.mock_execute = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_concurrency.execute').start()
        self.addCleanup(mock.patch.stopall)

    def _make_network_with_subst(self, vxid=0x123):
        network = _make_network_mock(vxid=vxid)
        network.subst_dict.return_value = {
            'vx_bridge': 'br-vxlan-%06x' % vxid,
            'vx_veth_inner': 'veth-%06x-i' % vxid,
        }
        return network

    def test_apply_route_address_routes_in_both_namespaces(self):
        """A routed address is two routes, one per namespace.

        The root namespace route puts traffic arriving from outside onto
        the network's bridge. The namespace route is what lets an
        instance on the network reach the address at all: the namespace
        has the whole floating block on link on its egress veth, so
        without a more specific route it ARPs for the address out on the
        egress bridge, where nothing answers (issue 3662).

        Both are installed with ``replace`` rather than ``add``, because
        both are re-applied: the maintain loop restores a network node's
        routed addresses whenever it rebuilds a network, and ``ip route
        add`` exits non-zero on a route which is already there. That
        would error the operation, and would abandon the namespace route
        entirely because the root namespace one raised first.
        """
        network = self._make_network_with_subst(vxid=0xabc)
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_route_address('203.0.113.10')

        network.get_lock.assert_not_called()
        self.assertEqual(
            [
                mock.call(
                    'ip route replace 203.0.113.10/32 dev br-vxlan-000abc'),
                mock.call(
                    'ip route replace 203.0.113.10/32 dev veth-000abc-i',
                    netns=network.uuid),
            ],
            self.mock_execute.call_args_list)
        # The single-target audit event is preserved at the apply layer.
        network.add_event.assert_called_once_with(
            EVENT_TYPE_AUDIT, 'routing floating ip to network',
            extra={'floating': '203.0.113.10'})

    def test_apply_route_address_declines_deleted_network(self):
        """A deleted network declines quietly instead of adding a route to a
        vx_bridge that no longer exists (issue 3962)."""
        network = self._make_network_with_subst(vxid=0xbcd)
        network.state = mock.Mock()
        network.state.value = 'deleted'
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_route_address('203.0.113.12')

        self.mock_execute.assert_not_called()
        network.add_event.assert_called_once_with(
            EVENT_TYPE_AUDIT,
            'refusing to route address on deleted network',
            extra={'floating': '203.0.113.12'})

    def test_apply_unroute_address_removes_both_routes(self):
        """Unroute undoes both routes, and tolerates either being absent.

        An address routed before the namespace route existed has only the
        root namespace's route. Exit code 2 is what ip reports for a
        route which is not there, and failing on it would leave such an
        address reserved forever.
        """
        network = self._make_network_with_subst(vxid=0xdef)
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_unroute_address('203.0.113.11')

        network.get_lock.assert_not_called()
        self.assertEqual(
            [
                mock.call(
                    'ip route del 203.0.113.11/32 dev br-vxlan-000def',
                    check_exit_code=[0, 2]),
                mock.call(
                    'ip route del 203.0.113.11/32 dev veth-000def-i',
                    netns=network.uuid, check_exit_code=[0, 2]),
            ],
            self.mock_execute.call_args_list)
        network.add_event.assert_called_once_with(
            EVENT_TYPE_AUDIT, 'unrouting floating ip to network',
            extra={'floating': '203.0.113.11'})

    def test_apply_unroute_address_tolerates_a_missing_namespace(self):
        """An absent namespace is the end state, not a failure.

        The deleted-network guard does not cover every namespace which
        is not there: a network in ``delete_wait``, or one on a network
        node which has rebooted before the namespace was rebuilt, is not
        ``deleted`` and still has nothing to exec into. ``ip netns exec``
        reports that with 255, which is outside the exit codes ``ip``
        itself uses, so it is tolerated separately. Failing here would
        leave the address reserved forever, which is the outcome the
        exit code 2 tolerance beside it was added to prevent.
        """
        network = self._make_network_with_subst(vxid=0xfed)
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        self.mock_execute.side_effect = [
            ('', ''),
            ProcessExecutionError(
                stdout='', stderr='Cannot open network namespace "%s": No '
                                  'such file or directory' % network.uuid,
                exit_code=255,
                cmd='ip route del 203.0.113.14/32 dev veth-000fed-i'),
        ]

        bvn._apply_unroute_address('203.0.113.14')

        self.assertEqual(2, self.mock_execute.call_count)
        network.add_event.assert_any_call(
            EVENT_TYPE_AUDIT,
            'namespace absent while unrouting address, nothing to remove',
            extra={'floating': '203.0.113.14'})

    def test_apply_unroute_address_still_raises_other_failures(self):
        """Only the missing namespace is tolerated, not everything.

        A route delete which fails inside a namespace which is there is
        a real failure, and must error the operation rather than being
        swallowed as "well, it is gone now".
        """
        network = self._make_network_with_subst(vxid=0xfee)
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        self.mock_execute.side_effect = [
            ('', ''),
            ProcessExecutionError(
                stdout='', stderr='RTNETLINK answers: Network is down',
                exit_code=1,
                cmd='ip route del 203.0.113.15/32 dev veth-000fee-i'),
        ]

        self.assertRaises(
            ProcessExecutionError, bvn._apply_unroute_address, '203.0.113.15')

    def test_apply_unroute_address_declines_deleted_network(self):
        """A deleted network declines quietly, as its sibling does.

        The namespace of a deleted network is gone too, and while the
        delete below now tolerates that, declining here means the
        network's teardown does not depend on an exec which is only
        going to say the namespace is not there (issue 3962).
        """
        network = self._make_network_with_subst(vxid=0xbcd)
        network.state = mock.Mock()
        network.state.value = 'deleted'
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_unroute_address('203.0.113.13')

        self.mock_execute.assert_not_called()
        network.add_event.assert_called_once_with(
            EVENT_TYPE_AUDIT,
            'refusing to unroute address on deleted network',
            extra={'floating': '203.0.113.13'})


class BridgedVXLanNetworkApplyRemoveNATTestCase(base.ShakenFistTestCase):
    """Tests for ``_apply_remove_nat``.

    The body unassigns the floating gateway if one is currently assigned,
    inside the existing ``Network remove NAT`` lock.
    """

    def setUp(self):
        super().setUp()
        _patch_network_node_config(self)

    def test_apply_remove_nat_unassigns_floating_gateway(self):
        network = _make_network_mock()
        network.floating_gateway = '203.0.113.100'
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_remove_nat()

        network.get_lock.assert_not_called()
        network.unassign_floating_gateway.assert_called_once_with()

    def test_apply_remove_nat_noop_when_no_floating_gateway(self):
        network = _make_network_mock()
        network.floating_gateway = None
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_remove_nat()

        # No lock taken; the dispatcher serialises all callers.
        network.get_lock.assert_not_called()
        network.unassign_floating_gateway.assert_not_called()


class BridgedVXLanNetworkApplyDnsMasqTestCase(base.ShakenFistTestCase):
    """Tests for the dnsmasq lifecycle apply methods.

    ``_apply_update_dnsmasq``, ``_apply_remove_dnsmasq`` and
    ``_apply_remove_dhcp_lease`` each wrap a single call on the dnsmasq
    object returned from ``Network._get_dnsmasq_object``. We mock that
    method on the wrapped network and assert the corresponding lifecycle
    call is dispatched under the appropriate ``get_lock`` op.
    """

    def setUp(self):
        super().setUp()
        _patch_network_node_config(self)

    def test_apply_update_dnsmasq_restarts(self):
        network = _make_network_mock()
        fake_dnsmasq = mock.Mock()
        network._get_dnsmasq_object.return_value = fake_dnsmasq
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_update_dnsmasq()

        network.get_lock.assert_not_called()
        network._get_dnsmasq_object.assert_called_once_with()
        fake_dnsmasq.restart.assert_called_once_with()

    def test_apply_remove_dnsmasq_terminates_and_marks_deleted(self):
        network = _make_network_mock()
        fake_dnsmasq = mock.Mock()
        network._get_dnsmasq_object.return_value = fake_dnsmasq
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_remove_dnsmasq()

        network.get_lock.assert_not_called()
        network._get_dnsmasq_object.assert_called_once_with()
        fake_dnsmasq.terminate.assert_called_once_with()
        # The state transition to STATE_DELETED is part of the lifted body.
        self.assertEqual(
            bridged_vxlan_network.dnsmasq.DnsMasq.STATE_DELETED,
            fake_dnsmasq.state)

    def test_apply_remove_dhcp_lease_invokes_remove_lease(self):
        network = _make_network_mock()
        fake_dnsmasq = mock.Mock()
        network._get_dnsmasq_object.return_value = fake_dnsmasq
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_remove_dhcp_lease('10.0.0.5', '02:00:00:11:22:33')

        # No lock taken; the dispatcher serialises all callers.
        network.get_lock.assert_not_called()
        network._get_dnsmasq_object.assert_called_once_with()
        fake_dnsmasq.remove_lease.assert_called_once_with(
            '10.0.0.5', '02:00:00:11:22:33')


class BridgedVXLanNetworkApplyCreateOnHypervisorTestCase(
        base.ShakenFistTestCase):
    """Tests for ``_apply_create_on_hypervisor``.

    Lifted from ``Network.create_on_hypervisor``. We confirm the
    floating-network short-circuit, the dead-network raise, and the
    ``create_vxlan_interface`` call under the expected lock.
    """

    def setUp(self):
        super().setUp()
        self.mock_create_vxlan_interface = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_concurrency.create_vxlan_interface').start()
        self.addCleanup(mock.patch.stopall)

    def _make_network(self, uuid='dddddddd-dddd-4ddd-8ddd-dddddddddddd',
                      vxid=42, mesh_nic='eth0', is_dead=False):
        network = _make_network_mock(uuid=uuid, vxid=vxid)
        network.mesh_nic = mesh_nic
        network.is_dead.return_value = is_dead
        network.subst_dict.return_value = {
            'vx_bridge': 'br-%06x' % vxid,
            'vx_interface': 'vxlan-%06x' % vxid,
        }
        return network

    def test_floating_network_short_circuits(self):
        network = self._make_network(uuid=FLOATING_NETWORK_UUID)
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_create_on_hypervisor()

        self.mock_create_vxlan_interface.assert_not_called()
        network.get_lock.assert_not_called()
        network.add_event.assert_not_called()

    def test_creates_vxlan_interface(self):
        network = self._make_network(vxid=99, mesh_nic='eth0')
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_create_on_hypervisor()

        network.get_lock.assert_not_called()
        self.mock_create_vxlan_interface.assert_called_once_with(99, 'eth0')
        # Two audit events: pre- and post-creation.
        self.assertEqual(2, network.add_event.call_count)

    def test_dead_network_raises(self):
        from shakenfist.exceptions import DeadNetwork
        network = self._make_network(is_dead=True)
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        self.assertRaises(DeadNetwork, bvn._apply_create_on_hypervisor)
        self.mock_create_vxlan_interface.assert_not_called()


class BridgedVXLanNetworkApplyCreateOnNetworkNodeTestCase(
        base.ShakenFistTestCase):
    """Tests for ``_apply_create_on_network_node``.

    The body is ~110 lines and reaches into many helpers. We mock the
    privexec / util_network layer wholesale and assert the high-level
    behaviour: short-circuits, the namespace setup call, the dnsmasq
    handoff, and the NAT enable handoff.
    """

    def setUp(self):
        super().setUp()
        _patch_network_node_config(self)
        self.mock_create_vxlan_interface = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_concurrency.create_vxlan_interface').start()
        self.mock_create_network_namespace = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_concurrency.create_network_namespace').start()
        self.mock_execute = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_concurrency.execute').start()
        self.mock_enable_nat = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_concurrency.enable_nat').start()
        # util_network helpers: default to "interface already exists"
        # so the body skips the create-interface branches.
        self.mock_check_for_interface = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_network.check_for_interface', return_value=True).start()
        self.mock_floating_network = mock.patch(
            'shakenfist.network.network.floating_network').start()
        self.addCleanup(mock.patch.stopall)

    def _make_network(self, uuid='eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee',
                      vxid=42, state_value='created',
                      provide_dhcp=False, provide_dns=False,
                      provide_nat=False, is_dead=False):
        network = _make_network_mock(uuid=uuid, vxid=vxid)
        network.mesh_nic = 'eth0'
        network.state = mock.Mock()
        network.state.value = state_value
        network.STATE_CREATED = 'created'
        network.STATE_ERROR = 'error'
        network.is_dead.return_value = is_dead
        network.provide_dhcp = provide_dhcp
        network.provide_dns = provide_dns
        network.provide_nat = provide_nat
        network.floating_gateway = None
        network.subst_dict.return_value = {
            'vx_bridge': 'br-vxlan-%06x' % vxid,
            'vx_interface': 'vxlan-%06x' % vxid,
            'vx_veth_outer': 'vx-%06x-o' % vxid,
            'vx_veth_inner': 'vx-%06x-i' % vxid,
            'egress_bridge': 'egr-%06x' % vxid,
            'egress_veth_outer': 'eg-%06x-o' % vxid,
            'egress_veth_inner': 'eg-%06x-i' % vxid,
            'netns': str(uuid),
            'router': '10.0.0.1',
            'netmask': '255.255.255.0',
        }
        return network

    def test_floating_network_short_circuits(self):
        network = self._make_network(uuid=FLOATING_NETWORK_UUID)
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_create_on_network_node()

        self.mock_create_vxlan_interface.assert_not_called()
        self.mock_create_network_namespace.assert_not_called()
        network.get_lock.assert_not_called()

    def test_deleted_state_short_circuits(self):
        network = self._make_network(state_value='deleted')
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_create_on_network_node()

        self.mock_create_vxlan_interface.assert_not_called()
        self.mock_create_network_namespace.assert_not_called()
        network.get_lock.assert_not_called()
        network.add_event.assert_called_once_with(
            EVENT_TYPE_AUDIT,
            'refusing to create deleted network on network node')

    def test_creates_vxlan_and_namespace(self):
        network = self._make_network(vxid=77)
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_create_on_network_node()

        self.mock_create_vxlan_interface.assert_called_once_with(77, 'eth0')
        self.mock_create_network_namespace.assert_called_once_with(
            network.uuid)
        # No NAT / no dnsmasq path taken.
        self.mock_enable_nat.assert_not_called()
        # State transitioned to CREATED at the end.
        self.assertEqual('created', network.state)

    def test_veth_pairs_created_with_peer_mtu(self):
        # 'ip link add ... mtu N type veth peer name P' applies the MTU
        # to the primary end only, so the peer must be given its own
        # trailing mtu or it stays at the kernel default of 1500 (issue
        # 4115). Each pair takes its own bridge's MTU: the egress bridge
        # legitimately differs from the vx bridge on a node whose egress
        # NIC is smaller.
        network = self._make_network(vxid=77)
        self.mock_check_for_interface.return_value = False

        with mock.patch(
                'shakenfist.network.bridged_vxlan_network.'
                'util_network.create_interface') as mock_create, \
            mock.patch(
                'shakenfist.network.bridged_vxlan_network.'
                'util_network.get_interface_mtu',
                side_effect=[8950, 1500]) as mock_get_mtu, \
            mock.patch(
                'shakenfist.network.bridged_vxlan_network.'
                'util_network.add_address_to_interface'):
            bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
            bvn._apply_create_on_network_node()

        mock_get_mtu.assert_has_calls([
            mock.call('br-vxlan-00004d'), mock.call('egr-00004d')])
        mock_create.assert_has_calls([
            mock.call('vx-00004d-o', 'veth',
                      'peer name vx-00004d-i mtu 8950', mtu=8950),
            mock.call('eg-00004d-o', 'veth',
                      'peer name eg-00004d-i mtu 1500', mtu=1500)])

    def test_provide_nat_invokes_enable_nat(self):
        network = self._make_network(provide_nat=True)
        network.floating_gateway = '203.0.113.10'
        network.network_address = '10.0.0.0'
        network.netmask = '255.255.255.0'

        # floating_network() returns a stub with the bits the body reads.
        fn = mock.Mock()
        fn.ipam.get_address_at_index.return_value = '203.0.113.1'
        fn.netmask = '255.255.255.0'
        self.mock_floating_network.return_value = fn

        # Hand back a non-matching default route so the body deletes it
        # and adds the new one.
        with mock.patch(
                'shakenfist.network.bridged_vxlan_network.'
                'util_network.get_interface_addresses', return_value=[]), \
            mock.patch(
                'shakenfist.network.bridged_vxlan_network.'
                'util_network.add_address_to_interface'), \
            mock.patch(
                'shakenfist.network.bridged_vxlan_network.'
                'util_network.get_default_routes', return_value=[]), \
            mock.patch(
                'shakenfist.network.bridged_vxlan_network.'
                'util_network.add_default_route'):
            bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
            bvn._apply_create_on_network_node()

        # _apply_enable_nat under the hood calls util_concurrency.enable_nat.
        self.mock_enable_nat.assert_called_once_with(
            network.uuid, '10.0.0.0', '255.255.255.0', network.vxid)

    def test_provide_dhcp_triggers_dnsmasq_update(self):
        network = self._make_network(provide_dhcp=True)
        fake_dnsmasq = mock.Mock()
        network._get_dnsmasq_object.return_value = fake_dnsmasq

        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
        bvn._apply_create_on_network_node()

        # _apply_update_dnsmasq fetches the dnsmasq object and restarts it.
        fake_dnsmasq.restart.assert_called_once_with()

    def test_provide_dns_triggers_dnsmasq_update(self):
        network = self._make_network(provide_dns=True)
        fake_dnsmasq = mock.Mock()
        network._get_dnsmasq_object.return_value = fake_dnsmasq

        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
        bvn._apply_create_on_network_node()

        fake_dnsmasq.restart.assert_called_once_with()


class BridgedVXLanNetworkApplyDeleteOnHypervisorTestCase(
        base.ShakenFistTestCase):
    """Tests for ``_apply_delete_on_hypervisor``."""

    def setUp(self):
        super().setUp()
        self.mock_execute = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_concurrency.execute').start()
        self.mock_check_for_interface = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_network.check_for_interface').start()
        self.addCleanup(mock.patch.stopall)

    def _make_network(self, vxid=42):
        network = _make_network_mock(vxid=vxid)
        network.subst_dict.return_value = {
            'vx_bridge': 'br-vxlan-%06x' % vxid,
            'vx_interface': 'vxlan-%06x' % vxid,
        }
        return network

    def test_deletes_bridge_and_interface_when_present(self):
        self.mock_check_for_interface.return_value = True
        network = self._make_network(vxid=0x123)
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_delete_on_hypervisor()

        # The teardown is guarded by a node-local lock on the network:
        # its callers run on sf-queues' concurrent worker pool, not the
        # single-threaded net-worker dispatcher (issue 4165).
        network.get_lock.assert_called_once_with(
            op='Network delete on hypervisor', global_scope=False)
        self.assertEqual(2, self.mock_execute.call_count)
        self.mock_execute.assert_any_call('ip link delete br-vxlan-000123')
        self.mock_execute.assert_any_call('ip link delete vxlan-000123')

    def test_skips_deletes_when_interfaces_absent(self):
        self.mock_check_for_interface.return_value = False
        network = self._make_network()
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_delete_on_hypervisor()

        # No `ip link delete` invocations.
        self.mock_execute.assert_not_called()

    def test_race_loser_noops_after_winner_deletes(self):
        # Two concurrent instance deletes race to tear down the same
        # network (issue 4165). The winner deletes the devices while the
        # loser waits on the lock; once the loser acquires it, the
        # existence checks must see the devices gone and skip the
        # `ip link delete` calls rather than raising
        # ProcessExecutionError. Model the winner by flipping
        # check_for_interface to False as the lock is acquired.
        self.mock_check_for_interface.return_value = True
        network = self._make_network(vxid=0x123)

        def winner_deletes_devices():
            self.mock_check_for_interface.return_value = False

        network.get_lock.return_value.__enter__ = mock.Mock(
            side_effect=lambda *args: winner_deletes_devices())

        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
        bvn._apply_delete_on_hypervisor()

        self.mock_execute.assert_not_called()

    @mock.patch('time.sleep')
    @mock.patch('shakenfist.util.concurrency._node_lock_request')
    def test_unlock_failure_does_not_fail_completed_teardown(
            self, mock_request, mock_sleep):
        # The exact shape of issue 4902: both devices were deleted, the
        # ``with`` block completed, and only then did the nodelock daemon
        # go away in a rolling restart, so releasing the lock reset the
        # connection. The teardown must still report itself done -- a
        # missing 'deleted network on hypervisor' event is how the
        # original failure was recognised, and the raised error failed an
        # instance delete whose work was finished.
        self.mock_check_for_interface.return_value = True
        network = self._make_network(vxid=0x123)
        network.get_lock.side_effect = lambda **kwargs: (
            util_concurrency.NodeLock(f'network-{network.uuid}'))
        mock_request.side_effect = (
            [True] +
            [ConnectionResetError(104, 'Connection reset by peer')] *
            util_concurrency.NODELOCK_UNLOCK_ATTEMPTS)

        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
        bvn._apply_delete_on_hypervisor()

        self.assertEqual(2, self.mock_execute.call_count)
        self.assertIn(
            'deleted network on hypervisor',
            [c.args[1] for c in network.add_event.call_args_list])


class BridgedVXLanNetworkApplyDeleteOnNetworkNodeTestCase(
        base.ShakenFistTestCase):
    """Tests for ``_apply_delete_on_network_node``."""

    def setUp(self):
        super().setUp()
        _patch_network_node_config(self)
        self.mock_execute = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_concurrency.execute').start()
        self.mock_check_for_interface = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'util_network.check_for_interface',
            return_value=False).start()
        self.mock_os_path_exists = mock.patch(
            'shakenfist.network.bridged_vxlan_network.os.path.exists',
            return_value=False).start()
        self.mock_nodes = mock.patch(
            'shakenfist.network.bridged_vxlan_network.Nodes',
            return_value=iter([])).start()
        self.mock_nn_enqueue = mock.patch(
            'shakenfist.network.bridged_vxlan_network.'
            'nn_create_and_enqueue').start()
        self.addCleanup(mock.patch.stopall)

    def _make_network(self, uuid='ffffffff-ffff-4fff-8fff-ffffffffffff',
                      provide_dhcp=False, provide_dns=False):
        network = _make_network_mock(uuid=uuid)
        network.subst_dict.return_value = {
            'vx_veth_outer': 'vx-outer',
            'egress_veth_outer': 'egr-outer',
        }
        network.provide_dhcp = provide_dhcp
        network.provide_dns = provide_dns
        network.floating_gateway = None
        network.STATE_DELETED = 'deleted'
        network.ipam = mock.Mock()
        network.ipam.STATE_DELETED = 'deleted'
        return network

    def test_calls_remove_nat_unconditionally(self):
        network = self._make_network()
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)

        bvn._apply_delete_on_network_node()

        # No lock taken; the dispatcher serialises all callers.
        network.get_lock.assert_not_called()
        # State transitioned to DELETED.
        self.assertEqual('deleted', network.state)
        self.assertEqual('deleted', network.ipam.state)

    def test_releases_floating_gateway_before_marking_deleted(self):
        # The floating IP reaper treats a gateway reservation owned by a
        # deleted network as a leak, so the reservation must be gone
        # before "deleted" is published, not afterwards (issue 3645).
        network = self._make_network()
        network.floating_gateway = '203.0.113.100'
        network.state = 'created'
        network.ipam.state = 'created'

        observed = {}

        def _record_states():
            observed['network'] = network.state
            observed['ipam'] = network.ipam.state
        network.unassign_floating_gateway.side_effect = _record_states

        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
        bvn._apply_delete_on_network_node()

        network.unassign_floating_gateway.assert_called_once_with()
        self.assertEqual('created', observed['network'])
        self.assertEqual('created', observed['ipam'])
        self.assertEqual('deleted', network.state)
        self.assertEqual('deleted', network.ipam.state)

    def test_calls_remove_dnsmasq_when_dhcp(self):
        network = self._make_network(provide_dhcp=True)
        fake_dnsmasq = mock.Mock()
        network._get_dnsmasq_object.return_value = fake_dnsmasq

        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
        bvn._apply_delete_on_network_node()

        fake_dnsmasq.terminate.assert_called_once_with()

    def test_fans_out_node_destroy_to_active_nodes(self):
        node_a = mock.Mock()
        node_a.uuid = 'node-a'
        node_b = mock.Mock()
        node_b.uuid = 'node-b'
        self.mock_nodes.return_value = iter([node_a, node_b])

        network = self._make_network()
        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
        bvn._apply_delete_on_network_node()

        self.assertEqual(2, self.mock_nn_enqueue.call_count)

    def test_enqueue_failure_does_not_abandon_fan_out(self):
        # A failed enqueue for one node must not abandon the rest of
        # the teardown: the network was already published as deleted,
        # so the remaining nodes still need their network_destroy and
        # dnsmasq still needs removing. The failure is re-raised at
        # the end so the operation still errors visibly (issue 4217).
        node_a = mock.Mock()
        node_a.uuid = 'node-a'
        node_b = mock.Mock()
        node_b.uuid = 'node-b'
        node_c = mock.Mock()
        node_c.uuid = 'node-c'
        self.mock_nodes.return_value = iter([node_a, node_b, node_c])
        self.mock_nn_enqueue.side_effect = [
            None,
            ClusterOperationEnqueueFailed('was not enqueued'),
            None,
        ]

        network = self._make_network(provide_dhcp=True)
        fake_dnsmasq = mock.Mock()
        network._get_dnsmasq_object.return_value = fake_dnsmasq

        bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
        exc = self.assertRaises(
            ClusterOperationEnqueueFailed,
            bvn._apply_delete_on_network_node)

        # All three nodes were attempted despite the middle failure,
        # dnsmasq was still torn down, the failure was audited against
        # the network, and the raised error names the failed node.
        self.assertEqual(3, self.mock_nn_enqueue.call_count)
        fake_dnsmasq.terminate.assert_called_once_with()
        network.add_event.assert_any_call(
            EVENT_TYPE_AUDIT,
            'failed to enqueue network_destroy on node',
            extra={'node': 'node-b', 'error': 'was not enqueued'})
        self.assertIn('node-b', str(exc))


class BridgedVXLanNetworkApplyEnableNATTestCase(base.ShakenFistTestCase):
    """Tests for ``_apply_enable_nat``."""

    def setUp(self):
        super().setUp()
        _patch_network_node_config(self)

    def test_invokes_privexec(self):
        with mock.patch(
                'shakenfist.network.bridged_vxlan_network.'
                'util_concurrency.enable_nat') as mock_enable_nat:
            network = _make_network_mock(
                uuid='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', vxid=77)
            network.network_address = '10.0.0.0'
            network.netmask = '255.255.255.0'

            bvn = bridged_vxlan_network.BridgedVXLanNetwork(network)
            bvn._apply_enable_nat()

            mock_enable_nat.assert_called_once_with(
                'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
                '10.0.0.0', '255.255.255.0', 77)
