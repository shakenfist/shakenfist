import base64
import ipaddress
import json
import time

import requests
from testtools import content

from shakenfist_ci import base


class TestFloatingIPs(base.BaseNamespacedTestCase):
    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'floating'
        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()
        self.net = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, '%s-net' % self.namespace)
        self.addDetail(
            'net',
            content.text_content(json.dumps(self.net, indent=4, sort_keys=True)))
        self._await_networks_ready([self.net['uuid']])

    def test_simple(self):
        self.skipTest('Disabled because unreliable')

        ud = """#!/bin/sh
sudo apt-get update
sudo apt-get dist-upgrade -y
sudo apt-get install apache2 -y
sudo chmod ugo+rw /var/www/html/index.html
echo 'Floating IPs work!' > /var/www/html/index.html
"""

        inst = self.create_instance(
            'floating', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                },
            ],
            [
                {
                    'size': 20,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ],
            None,
            str(base64.b64encode(ud.encode('utf-8')), 'utf-8'))
        self.addDetail(
            'inst',
            content.text_content(json.dumps(inst, indent=4, sort_keys=True)))

        self.assertIsNotNone(inst['uuid'])
        self._await_instance_ready(inst['uuid'])

        # Wait for boot and cloud-init
        time.sleep(120)

        out = self.test_client.await_agent_fetch(
            inst['uuid'], '/var/www/html/index.html')
        self.assertEqual('Floating IPs work!', out.rstrip())

        ifaces = self.test_client.get_instance_interfaces(inst['uuid'])
        self.addDetail(
            'ifaces',
            content.text_content(json.dumps(ifaces, indent=4, sort_keys=True)))
        self.test_client.float_interface(ifaces[0]['uuid'])

        ifaces = self.test_client.get_instance_interfaces(inst['uuid'])
        self.addDetail(
            'ifaces after float',
            content.text_content(json.dumps(ifaces, indent=4, sort_keys=True)))
        self.assertNotEqual(None, ifaces[0]['floating'])

        # Because the user data in this test does a dist-upgrade and installs
        # a package, it can take a long time to run. This happens after the
        # instance presents its first login prompt (checked above), so we
        # need to sleep for a disturbingly long time just in case.
        time.sleep(300)

        attempts = 0
        for _ in range(10):
            attempts += 1
            try:
                r = requests.request(
                    'GET', 'http://%s/' % ifaces[0]['floating'])

                if r.status_code == 200:
                    if r.text.find('Floating IPs work!') != -1:
                        return
                    print('Floating IPs test attempt failed, incorrect HTTP '
                          'result')
                else:
                    print('Floating IPs test attempt received HTTP status %s'
                          % r.status_code)

            except Exception as e:
                print('Floating IPs test attempt failed with exception: %s' % e)

            time.sleep(30)

        self.fail('Incorrect result after %d attempts, instance was %s'
                  % (attempts, inst['uuid']))


class TestFloatingIPLifecycle(base.BaseNamespacedTestCase):
    """Floating IPs must be plumbed on float and fully cleaned on defloat.

    The host state for a floating IP on the network node is a veth pair
    (the outer end named flt-<hex> in the root namespace and the inner
    end named flt-<hex>-i inside the virtual network's namespace, where
    <hex> is the floating IPv4 address as eight lower case hex digits),
    the floating address as a /32 on the inner end, and a DNAT PREROUTING
    rule in the network namespace directing the floating address to the
    instance's inner address. See the interface naming conventions
    section of the networking operator guide.

    Anything left behind on defloat slowly poisons the floating pool: a
    later user of the same floating address either fails to configure it
    (the stale inner end is stranded in another network's namespace), or
    has its traffic misdirected by the stale DNAT rule matching before
    the new one. That is the failure mode from github issues #3378
    through #3383, where removal used the wrong interface name and
    therefore leaked on every release.

    The host level assertions and the reachability ping run on the
    network node, which the suite discovers from the API and reaches over
    the mesh -- it is not necessarily the node running this suite. If that
    node cannot be reached the whole test skips loudly. See "Why
    assertions run on a named node, over the mesh" in
    docs/developer_guide/ci.md.
    """

    def __init__(self, *args, **kwargs):
        kwargs['namespace_prefix'] = 'floatlifecycle'
        super().__init__(*args, **kwargs)

    def setUp(self):
        super().setUp()

        # The floating host state and the egress-side reachability path
        # both live on the network node, so we must be able to run
        # commands there. Skip loudly rather than silently if we cannot.
        self.network_node = self._network_node()
        self._require_node_exec(self.network_node)

        self.net = self.test_client.allocate_network(
            '192.168.242.0/24', True, True, '%s-net' % self.namespace)
        self.addDetail(
            'net',
            content.text_content(json.dumps(self.net, indent=4, sort_keys=True)))
        self._await_networks_ready([self.net['uuid']])

    def _floating_interface_name(self, floating):
        return 'flt-%08x' % int(ipaddress.IPv4Address(floating))

    def _network_node_link_names(self):
        out, _ = self._node_exec(
            self.network_node, ['ip', '-json', 'link', 'show'])
        return [i['ifname'] for i in json.loads(out) if i]

    def _namespace_addresses(self):
        out, _ = self._node_exec(
            self.network_node,
            ['ip', 'netns', 'exec', self.net['uuid'], 'ip', '-json',
             'addr', 'show'],
            sudo=True)
        return {
            addr_info['local']
            for elem in json.loads(out) if elem
            for addr_info in elem.get('addr_info', [])
        }

    def _floating_dnat_rules(self, floating):
        out, _ = self._node_exec(
            self.network_node,
            ['ip', 'netns', 'exec', self.net['uuid'], 'iptables',
             '-w', '10', '-t', 'nat', '-S', 'PREROUTING'],
            sudo=True)
        return [r for r in out.split('\n') if '-d %s/32 ' % floating in r]

    def _await(self, callback, description, timeout=120):
        start_time = time.time()
        while time.time() - start_time < timeout:
            if callback():
                return
            time.sleep(5)
        self.fail('Timed out waiting for %s' % description)

    def _await_floating_address(self, interface_uuid, present=True):
        self._await(
            lambda: bool(self.test_client.get_interface(
                interface_uuid).get('floating')) == present,
            'floating address to be %s on interface %s'
            % (['removed', 'assigned'][present], interface_uuid))
        return self.test_client.get_interface(interface_uuid).get('floating')

    def _assert_floating_plumbed(self, floating, inner):
        outer = self._floating_interface_name(floating)
        self._await(
            lambda: outer in self._network_node_link_names(),
            'floating interface %s to appear' % outer)

        # The outer end existing in the root namespace is not the float
        # working: the address lives on the inner end inside the
        # namespace, and the add used to be able to report success with
        # the root-namespace half there and the namespace half absent
        # (issue 5346). Assert the half which carries the traffic.
        self._await(
            lambda: floating in self._namespace_addresses(),
            'floating address %s to appear in namespace %s'
            % (floating, self.net['uuid']))

        self._await(
            lambda: len(self._floating_dnat_rules(floating)) > 0,
            'DNAT rule for %s to appear' % floating)
        rules = self._floating_dnat_rules(floating)
        self.assertEqual(
            1, len(rules),
            'Expected exactly one DNAT rule for %s, found: %s'
            % (floating, rules))
        self.assertIn('--to-destination %s' % inner, rules[0])

    def _assert_floating_cleaned(self, floating):
        outer = self._floating_interface_name(floating)
        self._await(
            lambda: outer not in self._network_node_link_names(),
            'floating interface %s to be removed' % outer)
        self._await(
            lambda: not self._floating_dnat_rules(floating),
            'DNAT rules for %s to be removed' % floating)

    def _await_floating_ping(self, floating):
        # The floating network is an egress-side island on the network
        # node, so the ping must originate there (its root namespace),
        # not on whichever host happens to run the suite.
        start_time = time.time()
        while time.time() - start_time < 300:
            out, _ = self._node_exec(
                self.network_node,
                ['ping', '-c', '3', '-W', '2', floating],
                check_exit_code=[0, 1, 2])
            if out.find('bytes from') != -1:
                return
            time.sleep(15)
        self.fail('Could not ping floating address %s from network node %s'
                  % (floating, self.network_node['name']))

    def _create_floatable_instance(self, wait_ready=True):
        # wait_ready waits for the guest to finish booting (agent plus
        # cloud-init), which is only needed by callers that reach into the
        # guest -- the reachability ping. Floating and its host-side plumbing
        # live entirely on the network node, so callers that only assert
        # plumbing can wait for the cheaper 'created' state instead.
        inst = self.create_instance(
            'floatlifecycle', 1, 1024,
            [
                {
                    'network_uuid': self.net['uuid']
                },
            ],
            [
                {
                    'size': 8,
                    'base': base.CLUSTER_CI_IMAGE,
                    'type': 'disk'
                }
            ],
            None, None)
        self.addDetail(
            'inst',
            content.text_content(json.dumps(inst, indent=4, sort_keys=True)))
        self.assertIsNotNone(inst['uuid'])
        if wait_ready:
            self._await_instance_ready(inst['uuid'])
        else:
            self._await_instance_create(inst['uuid'])
        return inst

    def test_float_defloat_lifecycle(self):
        inst = self._create_floatable_instance()
        iface = self.test_client.get_instance_interfaces(inst['uuid'])[0]
        inner = iface['ipv4']

        # Two full float / defloat cycles. The second cycle is the
        # regression test for state leaked by the first: repeated use of
        # floating addresses must start from a clean slate every time.
        for cycle in range(2):
            self.test_client.float_interface(iface['uuid'])
            floating = self._await_floating_address(iface['uuid'])
            self.addDetail(
                'cycle %d floating address' % cycle,
                content.text_content(floating))

            self._assert_floating_plumbed(floating, inner)
            self._await_floating_ping(floating)

            self.test_client.defloat_interface(iface['uuid'])
            self._await_floating_address(iface['uuid'], present=False)
            self._assert_floating_cleaned(floating)

    def test_delete_instance_with_float_cleans_up(self):
        # Deleting an instance with a floating IP still attached must also
        # clean up the floating IP's host state. This is the common path
        # for ephemeral CI instances, and a distinct code path from an
        # explicit defloat.
        #
        # This path never reaches into the guest (no ping), so a booted OS is
        # not required -- the cheaper 'created' wait keeps the test well clear
        # of the suite's wall-clock budget.
        inst = self._create_floatable_instance(wait_ready=False)
        iface = self.test_client.get_instance_interfaces(inst['uuid'])[0]
        inner = iface['ipv4']

        self.test_client.float_interface(iface['uuid'])
        floating = self._await_floating_address(iface['uuid'])
        self._assert_floating_plumbed(floating, inner)

        self.test_client.delete_instance(inst['uuid'])
        self._await_instance_deleted(inst['uuid'])
        self._assert_floating_cleaned(floating)

    def test_several_floats_on_one_network_are_all_plumbed(self):
        # The reconciliation which runs after a network node restart
        # enqueues one add per floating address on a network, all at
        # once, and only the first of each network's batch landed: the
        # rest reported success and did nothing (issue 5346). Float
        # three interfaces on one network in one go and require every
        # one of them to be plumbed, not just the first.
        instances = [self._create_floatable_instance(wait_ready=False)
                     for _ in range(3)]
        interfaces = [
            self.test_client.get_instance_interfaces(inst['uuid'])[0]
            for inst in instances]

        for iface in interfaces:
            self.test_client.float_interface(iface['uuid'])

        floating = []
        for iface in interfaces:
            address = self._await_floating_address(iface['uuid'])
            floating.append(address)
            self._assert_floating_plumbed(address, iface['ipv4'])

        self.addDetail(
            'floating addresses', content.text_content(', '.join(floating)))
        self.assertEqual(
            len(floating), len(set(floating)),
            'the API handed out the same floating address twice: %s'
            % floating)

    def test_a_float_removed_behind_our_back_is_reinstalled(self):
        # Nothing used to compare a floating address against its
        # namespace, so a float which was never plumbed -- or which was
        # lost -- stayed absent with the cluster reporting itself
        # healthy, and the only way to see it was to diff the namespace
        # against the database by hand (issue 5346). Take the float away
        # the way the host would have lost it and require the floating
        # IP reaper's audit to put it back, with no API call to prompt
        # it.
        inst = self._create_floatable_instance(wait_ready=False)
        iface = self.test_client.get_instance_interfaces(inst['uuid'])[0]
        self.test_client.float_interface(iface['uuid'])
        floating = self._await_floating_address(iface['uuid'])
        self._assert_floating_plumbed(floating, iface['ipv4'])

        # Deleting the outer end destroys the pair wherever the inner
        # end is, which is exactly the state a failed add leaves.
        self._node_exec(
            self.network_node,
            ['ip', 'link', 'del', self._floating_interface_name(floating)],
            sudo=True)
        self._await(
            lambda: floating not in self._namespace_addresses(),
            'floating address %s to be gone from its namespace' % floating)

        # The sweep runs every thirty seconds and the repair is a
        # background operation behind whatever else the queue holds, so
        # this waits well past one sweep before it gives up.
        self._await(
            lambda: floating in self._namespace_addresses(),
            'floating address %s to be reinstalled by the reaper' % floating,
            timeout=300)
        self._assert_floating_plumbed(floating, iface['ipv4'])
