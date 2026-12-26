import ipaddress
import json
import threading
from concurrent import futures

from testtools import content

from shakenfist_ci import base
from shakenfist_ci import ping
from shakenfist_client import apiclient


# The floating network's well known UUID, from
# shakenfist.constants.FLOATING_NETWORK_UUID. Repeated here rather than
# imported because this suite runs from an installed shakenfist_ci
# package against a remote cluster and cannot import the server's
# constants module (see test_network_lifecycle.py, which does the same).
FLOATING_NETWORK_UUID = 'f10a7f10-a7f1-4a7f-a10a-7f10a7f10a7f'


class TestNetworking(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'net'
        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()
        self.net_one = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, '%s-net-one' % self.namespace,
            provide_dns=True)
        self.addDetail(
            'net_one',
            content.text_content(json.dumps(self.net_one, indent=4,
                                            sort_keys=True)))
        self.net_two = self.test_client.allocate_network(
            '192.168.243.0/24', True, True, '%s-net-two' % self.namespace)
        self.addDetail(
            'net_two',
            content.text_content(json.dumps(self.net_two, indent=4,
                                            sort_keys=True)))
        self.net_three = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, '%s-net-three' % self.namespace)
        self.addDetail(
            'net_three',
            content.text_content(json.dumps(self.net_three, indent=4,
                                            sort_keys=True)))
        self.net_four = self.test_client.allocate_network(
            '192.168.10.0/24', True, True, '%s-net-four' % self.namespace)
        self.addDetail(
            'net_four',
            content.text_content(json.dumps(self.net_four, indent=4,
                                            sort_keys=True)))
        self._await_networks_ready([self.net_one['uuid'],
                                    self.net_two['uuid'],
                                    self.net_three['uuid'],
                                    self.net_four['uuid']])

    def test_network_validity(self):
        self.assertRaises(apiclient.APIException, self.test_client.allocate_network,
                          '192.168.242.2', True, True, '%s-validity1' % self.namespace)
        self.assertRaises(apiclient.APIException, self.test_client.allocate_network,
                          '192.168.242.2/32', True, True, '%s-validity2' % self.namespace)
        self.assertRaises(apiclient.APIException, self.test_client.allocate_network,
                          '192.168.242.0/30', True, True, '%s-validity3' % self.namespace)
        n = self.test_client.allocate_network(
            '192.168.10.0/29', True, True, '%s-validity2' % self.namespace)
        self.addDetail(
            'n',
            content.text_content(json.dumps(n, indent=4, sort_keys=True)))
        self.test_client.delete_network(n['uuid'])

    def test_overlapping_floating_network_refused(self):
        """Issue 323: a netblock overlapping the deployed floating network
        must be refused, whichever side contains the other.

        The floating network's own netblock is read from the server
        rather than hard-coded, so this test does not rot if the
        deployment's floating_network_ipblock default ever changes.
        """
        floating = self.system_client.get_network(FLOATING_NETWORK_UUID)
        self.addDetail(
            'floating',
            content.text_content(json.dumps(floating, indent=4, sort_keys=True)))
        floating_block = ipaddress.ip_network(floating['netblock'])

        # Identical to the floating network.
        try:
            self.test_client.allocate_network(
                str(floating_block), True, True,
                '%s-overlap-identical' % self.namespace)
            self.fail('Netblock identical to the floating network was not refused')
        except apiclient.APIException as e:
            self.addDetail('response', content.text_content(e.text))
            self.assertEqual(400, e.status_code)
            self.assertIn('overlaps the floating network', e.text)

        # A supernet of the floating network -- the requested netblock
        # contains the floating network rather than the other way around.
        supernet = floating_block.supernet(
            new_prefix=max(floating_block.prefixlen - 4, 0))
        try:
            self.test_client.allocate_network(
                str(supernet), True, True,
                '%s-overlap-supernet' % self.namespace)
            self.fail('Netblock containing the floating network was not refused')
        except apiclient.APIException as e:
            self.addDetail('response', content.text_content(e.text))
            self.assertEqual(400, e.status_code)
            self.assertIn('overlaps the floating network', e.text)

    def test_virtual_networks_are_separate(self):
        inst1 = self.create_instance(
            'test-networks-separate-1', 1, 1024,
            [
                {
                    'network_uuid': self.net_one['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)
        self.addDetail(
            'inst1',
            content.text_content(json.dumps(inst1, indent=4, sort_keys=True)))

        inst2 = self.create_instance(
            'test-networks-separate-1', 1, 1024,
            [
                {
                    'network_uuid': self.net_two['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)
        self.addDetail(
            'inst2',
            content.text_content(json.dumps(inst2, indent=4, sort_keys=True)))

        self.assertIsNotNone(inst1['uuid'])
        self.assertIsNotNone(inst2['uuid'])

        self._await_instance_ready(inst1['uuid'])
        self._await_instance_ready(inst2['uuid'])

        nics = self.test_client.get_instance_interfaces(inst2['uuid'])
        self.addDetail(
            'nics',
            content.text_content(json.dumps(nics, indent=4, sort_keys=True)))
        self.assertEqual(1, len(nics))
        for iface in nics:
            self.assertEqual('created', iface['state'],
                             'Interface %s is not in correct state' % iface['uuid'])

        results = self._await_command(inst1['uuid'], 'ping -c 3 %s' % nics[0]['ipv4'])
        self.addDetail(
            'results',
            content.text_content(json.dumps(results, indent=4, sort_keys=True)))
        self.assertEqual(1, results['return-code'])
        self.assertEqual('', results['stderr'])
        self.assertTrue(' 100% packet' in results['stdout'])

    def test_overlapping_virtual_networks_are_separate(self):
        # net_one and net_three deliberately share 192.168.242.0/24 with
        # independent IPAMs, so randomly allocated addresses collide about
        # once in 250 runs -- and then the ping below is inst1 pinging its
        # own address, which succeeds without exercising isolation at all
        # (issue 3497). Pin two distinct addresses so the assertion is
        # always about traffic between the two meshes.
        inst1_address = '192.168.242.10'
        inst2_address = '192.168.242.20'

        inst1 = self.create_instance(
            'test-overlap-cidr-1', 1, 1024,
            [
                {
                    'network_uuid': self.net_one['uuid'],
                    'address': inst1_address
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)
        self.addDetail(
            'inst1',
            content.text_content(json.dumps(inst1, indent=4, sort_keys=True)))
        self._emit_tracing_event({
            'msg': (f'inst1 is uuid {inst1["uuid"]} on network '
                    f'{self.net_one["uuid"]}')
        }
        )

        inst2 = self.create_instance(
            'test-overlap-cidr-2', 1, 1024,
            [
                {
                    'network_uuid': self.net_three['uuid'],
                    'address': inst2_address
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)
        self.addDetail(
            'inst2',
            content.text_content(json.dumps(inst2, indent=4, sort_keys=True)))
        self._emit_tracing_event({
            'msg': (f'inst2 is uuid {inst2["uuid"]} on network '
                    f'{self.net_three["uuid"]}')
        }
        )

        self.assertIsNotNone(inst1['uuid'])
        self.assertIsNotNone(inst2['uuid'])

        self._await_instance_ready(inst1['uuid'])
        self._await_instance_ready(inst2['uuid'])

        inst1_nics = self.test_client.get_instance_interfaces(inst1['uuid'])
        self.addDetail(
            'inst1_nics',
            content.text_content(json.dumps(inst1_nics, indent=4,
                                            sort_keys=True)))
        self.assertEqual(1, len(inst1_nics))
        self.assertEqual(inst1_address, inst1_nics[0]['ipv4'])

        nics = self.test_client.get_instance_interfaces(inst2['uuid'])
        self.addDetail(
            'nics',
            content.text_content(json.dumps(nics, indent=4, sort_keys=True)))
        self.assertEqual(1, len(nics))
        self.assertEqual(inst2_address, nics[0]['ipv4'])
        for iface in nics:
            self.assertEqual(
                'created',
                iface['state'],
                'Interface %s is not in correct state' % iface['uuid'])

        results = self._await_command(
            inst1['uuid'], 'ping -c 3 %s' % nics[0]['ipv4'])
        self.addDetail(
            'results',
            content.text_content(json.dumps(results, indent=4, sort_keys=True)))
        self.assertEqual(
            1, results['return-code'], 'Incorrect return code: %s' % results)
        self.assertEqual('', results['stderr'])
        self.assertTrue(' 100% packet' in results['stdout'])

    def test_single_virtual_networks_work(self):
        inst1 = self.create_instance(
            'test-networks-1', 1, 1024,
            [
                {
                    'network_uuid': self.net_one['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None, side_channels=['sf-agent2'])
        self.addDetail(
            'inst1',
            content.text_content(json.dumps(inst1, indent=4, sort_keys=True)))

        inst2 = self.create_instance(
            'test-networks-2', 1, 1024,
            [
                {
                    'network_uuid': self.net_one['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None, side_channels=['sf-agent2'])
        self.addDetail(
            'inst2',
            content.text_content(json.dumps(inst2, indent=4, sort_keys=True)))

        self.assertIsNotNone(inst1['uuid'])
        self.assertIsNotNone(inst2['uuid'])

        self._await_instance_ready(inst1['uuid'])
        self._await_instance_ready(inst2['uuid'])

        nics = self.test_client.get_instance_interfaces(inst2['uuid'])
        self.addDetail(
            'nics',
            content.text_content(json.dumps(nics, indent=4, sort_keys=True)))
        self.assertEqual(1, len(nics))
        for iface in nics:
            self.assertEqual('created', iface['state'],
                             'Interface %s is not in correct state' % iface['uuid'])

        # Ping the other instance on this network
        results = self._await_command(inst1['uuid'], 'ping -c 3 %s' % nics[0]['ipv4'])
        self.addDetail(
            'ping results',
            content.text_content(json.dumps(results, indent=4, sort_keys=True)))
        self.assertEqual(0, results['return-code'])
        self.assertEqual('', results['stderr'])
        self.assertTrue(' 0% packet' in results['stdout'], results['stdout'])

        # Ping google (prove NAT works). This is the only ping in the
        # suite whose target is not ours: the packet crosses the nested
        # cluster, the under-cloud and the real internet, and a merge
        # group runs several nested clusters on the one under-cloud. A
        # single mid-stream drop out there is not a NAT defect, but
        # ' 0% packet' called it one and failed the job on it (#4148).
        #
        # What "NAT works" means is that a reply came back, so that is
        # what is asserted. The count is read out of ping's statistics
        # line rather than left to its exit status, which encodes the
        # same fact ("zero replies" is its only non-error failure) far
        # less legibly, and the loss figure is recorded whether the test
        # passes or fails so that a path which is degrading rather than
        # broken is still visible on a green run.
        results = self._await_command(inst1['uuid'], 'ping -c 3 8.8.8.8')
        self.addDetail(
            'nat ping results',
            content.text_content(json.dumps(results, indent=4, sort_keys=True)))

        # Both streams are read, and the did-not-run check comes before
        # the empty-stderr assertion: the cases that check is worded for
        # (an unreachable network, an unresolvable name) are what ping
        # writes to stderr, so asserting stderr first would answer every
        # one of them with "'' != 'ping: connect: ...'" and never reach
        # the message written to explain them.
        delivery = ping.delivery(
            (results['stdout'] or '') + (results['stderr'] or ''))
        self.assertIsNotNone(
            delivery,
            'ping printed no statistics line, so it did not run at all '
            'rather than losing packets: %s' % results)
        self.assertEqual('', results['stderr'])
        transmitted, received = delivery
        self.addDetail('nat ping delivery', content.text_content(
            '%d of %d packets received' % (received, transmitted)))
        self.assertNotEqual(
            0, received,
            'Not one ICMP reply reached the instance from 8.8.8.8, so the '
            'NAT path is not working: %s' % results['stdout'])

    def test_extraneous_network_duplicates(self):
        """A ping across the mesh gets one reply per request.

        Two instances on one hypervisor and a third on another, all on
        the same virtual network, so that the ping between the first two
        crosses nothing while the third's presence puts a second
        hypervisor in the network's VXLAN mesh. A mesh which forwards a
        frame back to the segment it came from makes ping report DUP!
        replies, which is what this asserts against.

        This test lived in the smoke and guest suites, pinned to nodes
        named sf-2 and sf-3. The smoke suite runs only on single-node
        clusters, so the first create answered 404 and the test skipped
        at every call site in the fleet, under a message which named the
        wrong cause for a cluster where the artifact rather than the node
        was missing (issue 4458). It needs two hypervisors, which is this
        suite's shape, and it reads them from the cluster rather than
        assuming their names.
        """
        hypervisors = self._hypervisor_nodes()
        if len(hypervisors) < 2:
            self.skipTest(
                'This test needs two hypervisors to put a second node in '
                'the mesh, and this cluster has %d' % len(hypervisors))
        # dup1 and dup2 share a hypervisor and dup3 sits on another:
        # that shape is the test. *Which* hypervisors they are is not,
        # so they are chosen for the instances they will hold rather
        # than by position in the roster -- hypervisors[0] on
        # `slim-primary` is the network node, whose whole ledger is
        # three vCPU, and two instances pinned there cannot be waited
        # into room by anything, since one of them is already on it
        # (issue 5385). Roster order is the fallback, which fails no
        # differently than it did before.
        disk = [
            {
                'size': 8,
                'base': base.CLUSTER_CI_IMAGE,
                'type': 'disk'
            }
        ]
        pair = self._hypervisor_with_room(2, 1, 1024, disk)
        lone = self._hypervisor_with_room(
            1, 1, 1024, disk, exclude=[pair] if pair else None)
        if pair is None or lone is None:
            pair, lone = hypervisors[0], hypervisors[1]
        first, second = pair['name'], lone['name']
        self.addDetail('hypervisors', content.text_content(json.dumps(
            [first, second], indent=4, sort_keys=True)))

        dupnet = self.test_client.allocate_network(
            '10.0.0.0/24', True, True, '%s-dups' % self.namespace)
        self.addDetail(
            'dupnet',
            content.text_content(json.dumps(dupnet, indent=4, sort_keys=True)))
        self._await_networks_ready([dupnet['uuid']])

        instances = []
        for name, node in (('dup1', first), ('dup2', first),
                           ('dup3', second)):
            inst = self.create_instance(
                name, 1, 1024,
                [
                    {
                        'network_uuid': dupnet['uuid']
                    }
                ], disk, None, None, force_placement=node)
            self.addDetail(
                name, content.text_content(json.dumps(inst, indent=4,
                                                      sort_keys=True)))
            instances.append(inst)

        for inst in instances:
            self._await_instance_ready(inst['uuid'])

        # The scheduler honoured the pins, or the ping below crosses a
        # different path from the one described above.
        for inst, node in zip(instances, (first, first, second)):
            placed = self._node_by_identifier(
                hypervisors, self.test_client.get_instance(inst['uuid'])['node'])
            self.assertIsNotNone(placed, 'Instance %s has no placement' % inst['uuid'])
            self.assertEqual(node, placed['name'])

        nics = self.test_client.get_instance_interfaces(instances[1]['uuid'])
        results = self._await_command(
            instances[0]['uuid'], 'ping -c 3 %s' % nics[0]['ipv4'])
        self.addDetail(
            'ping results',
            content.text_content(json.dumps(results, indent=4, sort_keys=True)))
        self.assertEqual(0, results['return-code'])
        self.assertEqual('', results['stderr'])
        self.assertTrue(' 0% packet' in results['stdout'], results['stdout'])
        self.assertNotIn('DUP', results['stdout'])

    def test_concurrent_hotplug_device_indexes_are_unique(self):
        """Overlapping hot plugs must not share a device index.

        Issue 4946: the hot plug endpoint read the highest index in use
        and then created the interface, two steps with nothing
        serialising them, so two overlapping requests both took the same
        next index. ``interfaces_for_instance()`` keys a dict on the
        index and so dropped one of the pair outright, and the libvirt
        device naming which reads it addressed the wrong NIC.

        Each request gets its own client because they are issued at the
        same moment, and a client which pauses for the async result
        would serialise them here rather than at the server. One pass
        cannot prove the race is gone -- the requests may simply not
        have overlapped -- but the invariant asserted was only ever
        reachable through that window.
        """
        plugs = 3
        inst = self.create_instance(
            'hotplug-order', 1, 1024,
            [
                {
                    'network_uuid': self.net_two['uuid']
                }
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ], None, None)
        self.addDetail(
            'instance',
            content.text_content(json.dumps(inst, indent=4, sort_keys=True)))
        self._await_instance_create(inst['uuid'])

        ready = threading.Barrier(plugs)

        def _plug():
            client = apiclient.Client(
                base_url=self.system_client.base_url,
                namespace=self.namespace, key=self.namespace_key,
                async_strategy=apiclient.ASYNC_CONTINUE)
            ready.wait(timeout=60)
            return client.add_instance_interface(
                inst['uuid'], {'network_uuid': self.net_two['uuid']})

        with futures.ThreadPoolExecutor(max_workers=plugs) as pool:
            plugged = [f.result() for f in
                       [pool.submit(_plug) for _ in range(plugs)]]

        self._await_instance_operations_complete(inst['uuid'])

        interfaces = self.test_client.get_instance_interfaces(inst['uuid'])
        self.addDetail(
            'interfaces',
            content.text_content(json.dumps(interfaces, indent=4,
                                            sort_keys=True)))

        # The create's interface plus one per hot plug, each on its own
        # index. Only the size of the index set is asserted, not its
        # contents: which plug ends up on which index depends on the
        # order the server admitted them in, and no caller may rely on
        # that.
        self.assertEqual(plugs + 1, len(interfaces))
        self.assertEqual(plugs + 1, len({ni['order'] for ni in interfaces}))

        # Every plug produced a row of its own. This listing is the API
        # view, a plain query of the instance's interfaces which is never
        # keyed on the index, so it is a floor rather than the regression
        # check: a duplicate index would still list both rows here. The
        # distinct-index assertion above is what catches issue 4946. It
        # was interfaces_for_instance(), the hypervisor-side view, which
        # keyed a dict on the index and dropped one of a colliding pair.
        listed = {ni['uuid'] for ni in interfaces}
        for plug in plugged:
            self.assertIn(
                plug['uuid'], listed,
                'Hot plugged interface %s is missing from the instance'
                % plug['uuid'])
