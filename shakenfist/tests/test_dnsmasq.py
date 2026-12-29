import builtins
import errno
import os
import signal
import subprocess
import tempfile
import time
import uuid
from unittest import mock

import psutil
import testtools
from shakenfist import constants
from pydantic import AnyHttpUrl
from pydantic import IPvAnyAddress
from shakenfist.network import network
from shakenfist.config import BaseSettings
from shakenfist.exceptions import NatOnlyNetworksShouldNotHaveDnsMasq
from shakenfist.exceptions import ProcessExecutionError
from shakenfist.managed_executables import dnsmasq
from shakenfist.managed_executables import managedexecutable
from shakenfist.tests.mock_mariadb import MockMariaDB
from shakenfist.util import network as util_network

TEST_DIR = os.path.dirname(os.path.abspath(__file__))


class DnsMasqFixture(testtools.TestCase):
    """The configuration every dnsmasq case needs, and no tests.

    A case which needs this fixture subclasses it rather than
    DnsMasqTestCase, because subclassing a case runs every test it
    declares a second time and the unit suite has a cpu budget.
    """

    def setUp(self):
        super().setUp()

        class FakeConfig(BaseSettings):
            DNS_SERVER: str = '8.8.8.8'
            MAX_HYPERVISOR_MTU: int = 8000
            NODE_NAME: str = 'foo'
            STORAGE_PATH: str = f'{TEST_DIR}/files/'
            ZONE: str = 'shakenfist'
            NODE_EGRESS_IP: IPvAnyAddress = '127.0.0.1'
            DOWNLOAD_URL_CIRROS: AnyHttpUrl = (
                'https://download.cirros-cloud.net/%(vernum)s/'
                'cirros-%(vernum)s-x86_64-disk.img')
            DOWNLOAD_URL_UBUNTU: AnyHttpUrl = (
                'https://cloud-images.ubuntu.com/%(vername)s/current/'
                '%(vername)s-server-cloudimg-amd64.img')

        fake_config = FakeConfig()
        self.config = mock.patch(
            'shakenfist.managed_executables.managedexecutable.config',
            fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)


class DnsMasqTestCase(DnsMasqFixture):
    def test_init(self):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network('bobnet', network_uuid)
        n = network.Network.from_db(network_uuid)

        d = dnsmasq.DnsMasq.new(n)
        self.assertEqual(
            f'{TEST_DIR}/files/dhcp/{network_uuid}', d.config_directory)

    def test_str(self):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network('bobnet', network_uuid)
        n = network.Network.from_db(network_uuid)

        d = dnsmasq.DnsMasq.new(n)
        s = str(d)
        self.assertEqual(
            f'dhcp({network_uuid}, as owned by network({network_uuid}))', s)

    def test_override_config_dir(self):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)

        with tempfile.TemporaryDirectory() as dir:
            d = dnsmasq.DnsMasq.new(n)
            d.config_directory = dir
            self.assertEqual(dir, d.config_directory)

    def test_subst_just_dhcp(self):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n, provide_dhcp=True, provide_nat=False,
                                provide_dns=False)
        s = d.subst_dict()

        del s['egress_bridge']
        del s['egress_veth_inner']
        del s['egress_veth_outer']
        del s['interface']
        del s['vx_bridge']
        del s['vx_id']
        del s['vx_interface']
        del s['vx_veth_inner']
        del s['vx_veth_outer']

        self.assertEqual(
            {
                'broadcast': '10.255.255.255',
                'config_dir': f'{TEST_DIR}/files/dhcp/{network_uuid}',
                'dhcp_start': '10.0.0.2',
                'dns_server': '8.8.8.8',
                'hosted_dns': {},
                'instances': [],
                'ipblock': '10.0.0.0',
                'mtu': 7950,
                'namespace': 'unittest',
                'netmask': '255.0.0.0',
                'netns': network_uuid,
                'provide_dhcp': True,
                'provide_dns': False,
                'provide_nat': False,
                'router': '10.0.0.1',
                'zone': 'shakenfist'
            }, s)

    def test_subst_just_dhcp_and_nat(self):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8', provide_nat=True)
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n, provide_dhcp=True, provide_nat=True,
                                provide_dns=False)
        s = d.subst_dict()

        del s['egress_bridge']
        del s['egress_veth_inner']
        del s['egress_veth_outer']
        del s['interface']
        del s['vx_bridge']
        del s['vx_id']
        del s['vx_interface']
        del s['vx_veth_inner']
        del s['vx_veth_outer']

        self.assertEqual(
            {
                'broadcast': '10.255.255.255',
                'config_dir': f'{TEST_DIR}/files/dhcp/{network_uuid}',
                'dhcp_start': '10.0.0.2',
                'dns_server': '8.8.8.8',
                'hosted_dns': {},
                'instances': [],
                'ipblock': '10.0.0.0',
                'mtu': 7950,
                'namespace': 'unittest',
                'netmask': '255.0.0.0',
                'netns': network_uuid,
                'provide_dhcp': True,
                'provide_dns': False,
                'provide_nat': True,
                'router': '10.0.0.1',
                'zone': 'shakenfist'
            }, s)

    def test_subst_just_dns(self):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n, provide_dhcp=False, provide_nat=False,
                                provide_dns=True)
        s = d.subst_dict()

        del s['egress_bridge']
        del s['egress_veth_inner']
        del s['egress_veth_outer']
        del s['interface']
        del s['vx_bridge']
        del s['vx_id']
        del s['vx_interface']
        del s['vx_veth_inner']
        del s['vx_veth_outer']

        self.assertEqual(
            {
                'broadcast': '10.255.255.255',
                'config_dir': f'{TEST_DIR}/files/dhcp/{network_uuid}',
                'dhcp_start': '10.0.0.2',
                'dns_server': '8.8.8.8',
                'hosted_dns': {},
                'instances': [],
                'ipblock': '10.0.0.0',
                'mtu': 7950,
                'namespace': 'unittest',
                'netmask': '255.0.0.0',
                'netns': network_uuid,
                'provide_dhcp': False,
                'provide_dns': True,
                'provide_nat': False,
                'router': '10.0.0.1',
                'zone': 'shakenfist'
            }, s)

    @mock.patch('os.makedirs')
    def test_make_config_just_dhcp(self, mock_makedir):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n, provide_dhcp=True, provide_nat=False,
                                provide_dns=False)
        d._read_templates()

        mock_open = mock.mock_open()
        with mock.patch.object(builtins, 'open', new=mock_open):
            d._make_config(just_this_path='config')

        handle = mock_open()
        handle.write.assert_called_with(
            '\n'.join([
                '# dnsmasq configuration is documented at',
                '# https://thekelleys.org.uk/dnsmasq/docs/setup.html',
                '#',
                '# Enabled features:',
                '#    provide_dhcp: True',
                '#    provide_nat:  False',
                '#    provide_dns:  False',
                '',
                'domain-needed    # Do not forward DNS lookups for unqualified names',
                'bogus-priv       # Do not forward DNS lookups for RFC1918 blocks',
                'no-hosts         # Do not use /etc/hosts',
                'no-resolv        # Do not use /etc/resolv.conf',
                'filterwin2k      # Filter weird windows 2000 queries',
                'port=0           # Disable DNS',
                '',
                f'pid-file={TEST_DIR}/files/dhcp/{network_uuid}/pid',
                '',
                f'interface={d.interface}',
                'listen-address=10.0.0.1',
                '',
                'domain=unittest.shakenfist',
                'local=/unittest.shakenfist/',
                f'dhcp-leasefile={TEST_DIR}/files/dhcp/{network_uuid}/leases',
                'dhcp-range=10.0.0.2,static,255.0.0.0,10.255.255.255,1h',
                '',
                '# DHCP options are documented at',
                '# https://blog.abysm.org/2020/06/human-readable-dhcp-options-for-dnsmasq/',
                'dhcp-option=1,255.0.0.0',
                'dhcp-option=15,unittest.shakenfist',
                'dhcp-option=26,7950',
                f'dhcp-hostsfile={TEST_DIR}/files/dhcp/{network_uuid}/hosts'
            ])
        )

    @mock.patch('os.makedirs')
    def test_make_config_just_dhcp_and_nat(self, mock_makedir):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8', provide_nat=True)
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n, provide_dhcp=True, provide_nat=True,
                                provide_dns=False)
        d._read_templates()

        mock_open = mock.mock_open()
        with mock.patch.object(builtins, 'open', new=mock_open):
            d._make_config(just_this_path='config')

        handle = mock_open()
        handle.write.assert_called_with(
            '\n'.join([
                '# dnsmasq configuration is documented at',
                '# https://thekelleys.org.uk/dnsmasq/docs/setup.html',
                '#',
                '# Enabled features:',
                '#    provide_dhcp: True',
                '#    provide_nat:  True',
                '#    provide_dns:  False',
                '',
                'domain-needed    # Do not forward DNS lookups for unqualified names',
                'bogus-priv       # Do not forward DNS lookups for RFC1918 blocks',
                'no-hosts         # Do not use /etc/hosts',
                'no-resolv        # Do not use /etc/resolv.conf',
                'filterwin2k      # Filter weird windows 2000 queries',
                'port=0           # Disable DNS',
                '',
                f'pid-file={TEST_DIR}/files/dhcp/{network_uuid}/pid',
                '',
                f'interface={d.interface}',
                'listen-address=10.0.0.1',
                '',
                'domain=unittest.shakenfist',
                'local=/unittest.shakenfist/',
                f'dhcp-leasefile={TEST_DIR}/files/dhcp/{network_uuid}/leases',
                'dhcp-range=10.0.0.2,static,255.0.0.0,10.255.255.255,1h',
                '',
                '# DHCP options are documented at',
                '# https://blog.abysm.org/2020/06/human-readable-dhcp-options-for-dnsmasq/',
                'dhcp-option=6,8.8.8.8',
                'dhcp-option=1,255.0.0.0',
                'dhcp-option=15,unittest.shakenfist',
                'dhcp-option=26,7950',
                f'dhcp-hostsfile={TEST_DIR}/files/dhcp/{network_uuid}/hosts'
            ])
        )

    @mock.patch('os.makedirs')
    def test_make_config_just_dns(self, mock_makedir):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n, provide_dhcp=False, provide_nat=False,
                                provide_dns=True)
        d._read_templates()

        mock_open = mock.mock_open()
        with mock.patch.object(builtins, 'open', new=mock_open):
            d._make_config(just_this_path='config')

        handle = mock_open()
        handle.write.assert_called_with(
            '\n'.join([
                '# dnsmasq configuration is documented at',
                '# https://thekelleys.org.uk/dnsmasq/docs/setup.html',
                '#',
                '# Enabled features:',
                '#    provide_dhcp: False',
                '#    provide_nat:  False',
                '#    provide_dns:  True',
                '',
                'domain-needed    # Do not forward DNS lookups for unqualified names',
                'bogus-priv       # Do not forward DNS lookups for RFC1918 blocks',
                'no-hosts         # Do not use /etc/hosts',
                'no-resolv        # Do not use /etc/resolv.conf',
                'filterwin2k      # Filter weird windows 2000 queries',
                'port=53          # Enable DNS',
                'server=8.8.8.8',
                f'addn-hosts={TEST_DIR}/files/dhcp/{network_uuid}/dnshosts',
                'expand-hosts',
                '',
                f'pid-file={TEST_DIR}/files/dhcp/{network_uuid}/pid',
                '',
                f'interface={d.interface}',
                'listen-address=10.0.0.1',
                '',
                'domain=unittest.shakenfist',
                'local=/unittest.shakenfist/'
            ])
        )

    @mock.patch('os.makedirs')
    def test_make_config_just_nat(self, mock_makedir):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        self.assertRaises(
            NatOnlyNetworksShouldNotHaveDnsMasq, dnsmasq.DnsMasq.new, n,
            provide_dhcp=False, provide_nat=True, provide_dns=False)

    @mock.patch('os.makedirs')
    def test_make_config_nothing(self, mock_makedir):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        self.assertRaises(
            NatOnlyNetworksShouldNotHaveDnsMasq, dnsmasq.DnsMasq.new, n,
            provide_dhcp=False, provide_nat=False, provide_dns=False)

    @mock.patch('os.makedirs')
    def test_make_config_everything(self, mock_makedir):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8', provide_nat=True)
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n, provide_dhcp=True, provide_nat=True,
                                provide_dns=True)
        d._read_templates()

        mock_open = mock.mock_open()
        with mock.patch.object(builtins, 'open', new=mock_open):
            d._make_config(just_this_path='config')

        handle = mock_open()
        handle.write.assert_called_with(
            '\n'.join([
                '# dnsmasq configuration is documented at',
                '# https://thekelleys.org.uk/dnsmasq/docs/setup.html',
                '#',
                '# Enabled features:',
                '#    provide_dhcp: True',
                '#    provide_nat:  True',
                '#    provide_dns:  True',
                '',
                'domain-needed    # Do not forward DNS lookups for unqualified names',
                'bogus-priv       # Do not forward DNS lookups for RFC1918 blocks',
                'no-hosts         # Do not use /etc/hosts',
                'no-resolv        # Do not use /etc/resolv.conf',
                'filterwin2k      # Filter weird windows 2000 queries',
                'port=53          # Enable DNS',
                'server=8.8.8.8',
                f'addn-hosts={TEST_DIR}/files/dhcp/{network_uuid}/dnshosts',
                'expand-hosts',
                '',
                f'pid-file={TEST_DIR}/files/dhcp/{network_uuid}/pid',
                '',
                f'interface={d.interface}',
                'listen-address=10.0.0.1',
                '',
                'domain=unittest.shakenfist',
                'local=/unittest.shakenfist/',
                f'dhcp-leasefile={TEST_DIR}/files/dhcp/{network_uuid}/leases',
                'dhcp-range=10.0.0.2,static,255.0.0.0,10.255.255.255,1h',
                '',
                '# DHCP options are documented at',
                '# https://blog.abysm.org/2020/06/human-readable-dhcp-options-for-dnsmasq/',
                'dhcp-option=6,10.0.0.1',
                'dhcp-option=1,255.0.0.0',
                'dhcp-option=15,unittest.shakenfist',
                'dhcp-option=26,7950',
                f'dhcp-hostsfile={TEST_DIR}/files/dhcp/{network_uuid}/hosts'
            ])
        )

    @mock.patch('os.makedirs')
    def test_make_dhcp_hosts(self, mock_makedir):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        instance_uuid_one = str(uuid.uuid4())
        instance_uuid_two = str(uuid.uuid4())
        network_uuid = str(uuid.uuid4())
        iface_uuid_one = str(uuid.uuid4())
        iface_uuid_two = str(uuid.uuid4())

        self.mock_mariadb.create_network(
            'testing', network_uuid, netblock='127.0.0.0/8')
        self.mock_mariadb.create_network_interface(
            iface_uuid_one,
            {
                'network_uuid': network_uuid,
                'address': '127.0.0.5',
                'model': None,
                'macaddress': '1a:91:64:d2:15:39',
            },
            instance_uuid=instance_uuid_one, order=0)
        self.mock_mariadb.create_network_interface(
            iface_uuid_two,
            {
                'network_uuid': network_uuid,
                'address': '127.0.0.6',
                'model': None,
                'macaddress': '1a:91:64:d2:15:40',
            },
            instance_uuid=instance_uuid_two, order=0)
        self.mock_mariadb.create_instance('inst1', instance_uuid_one)
        self.mock_mariadb.create_instance('inst2', instance_uuid_two)

        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)
        d._read_templates()

        mock_open = mock.mock_open()
        with mock.patch.object(builtins, 'open', new=mock_open):
            d._make_config(just_this_path='hosts')

        handle = mock_open()
        handle.write.assert_called_with(
            '\n'.join([
                '',
                '1a:91:64:d2:15:39,inst1,127.0.0.5',
                '1a:91:64:d2:15:40,inst2,127.0.0.6',
            ])
        )

    @mock.patch('os.makedirs')
    def test_make_dns_hosts(self, mock_makedir):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        instance_uuid_one = str(uuid.uuid4())
        instance_uuid_two = str(uuid.uuid4())
        network_uuid = str(uuid.uuid4())
        iface_uuid_one = str(uuid.uuid4())
        iface_uuid_two = str(uuid.uuid4())

        self.mock_mariadb.create_network(
            'testing', network_uuid, netblock='127.0.0.0/8')
        self.mock_mariadb.create_network_interface(
            iface_uuid_one,
            {
                'network_uuid': network_uuid,
                'address': '127.0.0.5',
                'model': None,
                'macaddress': '1a:91:64:d2:15:39',
            },
            instance_uuid=instance_uuid_one, order=0)
        self.mock_mariadb.create_network_interface(
            iface_uuid_two,
            {
                'network_uuid': network_uuid,
                'address': '127.0.0.6',
                'model': None,
                'macaddress': '1a:91:64:d2:15:40',
            },
            instance_uuid=instance_uuid_two, order=0)
        self.mock_mariadb.create_instance('inst1', instance_uuid_one)
        self.mock_mariadb.create_instance('inst2', instance_uuid_two)

        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n, provide_dns=True)
        d._read_templates()

        mock_open = mock.mock_open()
        with mock.patch.object(builtins, 'open', new=mock_open):
            d._make_config(just_this_path='dnshosts')

        handle = mock_open()
        handle.write.assert_called_with(
            '\n'.join([
                '',
                '127.0.0.5 inst1',
                '127.0.0.6 inst2',
            ])
        )

    @mock.patch('os.makedirs')
    def test_make_dns_hosts_with_extras(self, mock_makedir):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        instance_uuid_one = str(uuid.uuid4())
        instance_uuid_two = str(uuid.uuid4())
        network_uuid = str(uuid.uuid4())
        iface_uuid_one = str(uuid.uuid4())
        iface_uuid_two = str(uuid.uuid4())

        self.mock_mariadb.create_network(
            'testing', network_uuid, netblock='127.0.0.0/8', provide_dns=True)
        self.mock_mariadb.create_network_interface(
            iface_uuid_one,
            {
                'network_uuid': network_uuid,
                'address': '127.0.0.5',
                'model': None,
                'macaddress': '1a:91:64:d2:15:39',
            },
            instance_uuid=instance_uuid_one, order=0)
        self.mock_mariadb.create_network_interface(
            iface_uuid_two,
            {
                'network_uuid': network_uuid,
                'address': '127.0.0.6',
                'model': None,
                'macaddress': '1a:91:64:d2:15:40',
            },
            instance_uuid=instance_uuid_two, order=0)
        self.mock_mariadb.create_instance('inst1', instance_uuid_one)
        self.mock_mariadb.create_instance('inst2', instance_uuid_two)

        n = network.Network.from_db(network_uuid)
        n.update_dns_entry('www.shakenfist.com', '1.2.3.4')
        n.update_dns_entry('www.google.com', '6.6.6.6')
        n.remove_dns_entry('www.google.com')
        d = dnsmasq.DnsMasq.new(n, provide_dns=True)
        d._read_templates()

        mock_open = mock.mock_open()
        with mock.patch.object(builtins, 'open', new=mock_open):
            d._make_config(just_this_path='dnshosts')

        handle = mock_open()
        handle.write.assert_called_with(
            '\n'.join([
                '',
                '127.0.0.5 inst1',
                '127.0.0.6 inst2',
                '1.2.3.4 www.shakenfist.com'
            ])
        )

    @mock.patch('os.path.exists', return_value=True)
    @mock.patch('shutil.rmtree')
    def test_remove_config(self, mock_rmtree, mock_exists):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)

        d._remove_config()
        mock_exists.assert_called_with(f'{TEST_DIR}/files/dhcp/{network_uuid}')
        mock_rmtree.assert_called_with(f'{TEST_DIR}/files/dhcp/{network_uuid}')

    @mock.patch('os.path.exists', return_value=True)
    @mock.patch('psutil.pid_exists', return_value=True)
    @mock.patch('os.kill')
    @mock.patch('psutil.Process')
    def test_send_signal(self, mock_process, mock_kill, mock_pid_exists,
                         mock_path_exists):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)

        mock_open = mock.mock_open(read_data='424242')
        with mock.patch.object(builtins, 'open', new=mock_open):
            self.assertEqual(True, d._send_signal(signal.SIGKILL))

        mock_pid_exists.assert_called()
        mock_path_exists.assert_called_with(
            f'{TEST_DIR}/files/dhcp/{network_uuid}/pid')
        mock_kill.assert_called_with(424242, signal.SIGKILL)
        # dnsmasq is not our child, so it is waited for by pid, not waitpid()
        # (#4472).
        mock_process.assert_called_with(424242)
        mock_process.return_value.wait.assert_called_with(
            timeout=managedexecutable.KILL_WAIT_TIMEOUT)

    @mock.patch('os.path.exists', return_value=True)
    @mock.patch('psutil.pid_exists', return_value=True)
    @mock.patch('os.kill')
    @mock.patch('psutil.Process')
    def test_send_signal_waits_only_after_sigkill(
            self, mock_process, mock_kill, mock_pid_exists, mock_path_exists):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)

        mock_open = mock.mock_open(read_data='424242')
        with mock.patch.object(builtins, 'open', new=mock_open):
            self.assertEqual(True, d._send_signal(signal.SIGHUP))

        mock_kill.assert_called_with(424242, signal.SIGHUP)
        mock_process.assert_not_called()

    @mock.patch('os.path.exists', return_value=True)
    @mock.patch('psutil.pid_exists', return_value=True)
    @mock.patch('os.kill')
    @mock.patch('psutil.Process')
    def test_send_signal_survives_a_process_which_will_not_die(
            self, mock_process, mock_kill, mock_pid_exists, mock_path_exists):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)

        mock_process.return_value.wait.side_effect = psutil.TimeoutExpired(
            managedexecutable.KILL_WAIT_TIMEOUT, 424242)
        mock_open = mock.mock_open(read_data='424242')
        with mock.patch.object(builtins, 'open', new=mock_open), \
                mock.patch.object(managedexecutable, 'LOG') as mock_log:
            self.assertEqual(True, d._send_signal(signal.SIGKILL))

        mock_log.with_fields.return_value.warning.assert_called_once()
        self.assertIn(
            'still running',
            mock_log.with_fields.return_value.warning.call_args.args[0])

    @mock.patch('os.path.exists', return_value=True)
    @mock.patch('psutil.pid_exists', return_value=True)
    @mock.patch('os.kill')
    @mock.patch('psutil.Process', side_effect=psutil.NoSuchProcess(424242))
    def test_send_signal_to_a_process_already_gone(
            self, mock_process, mock_kill, mock_pid_exists, mock_path_exists):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)

        mock_open = mock.mock_open(read_data='424242')
        with mock.patch.object(builtins, 'open', new=mock_open):
            self.assertEqual(True, d._send_signal(signal.SIGKILL))

    @mock.patch('os.path.exists', return_value=True)
    # True for the _send_signal() guard, then False for the first poll.
    @mock.patch('psutil.pid_exists', side_effect=[True, False])
    @mock.patch('os.kill')
    @mock.patch('psutil.Process')
    def test_send_signal_polls_when_the_wait_cannot_watch_the_pid(
            self, mock_process, mock_kill, mock_pid_exists, mock_path_exists):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)

        # psutil's pidfd_open() fast path answers EINVAL, not ESRCH, for a
        # process which has been SIGKILLed but not yet reaped, and re-raises
        # it as a bare OSError. That used to escape terminate() and abandon
        # the rest of a network delete (#4753).
        mock_process.return_value.wait.side_effect = OSError(
            errno.EINVAL, 'Invalid argument')
        mock_open = mock.mock_open(read_data='424242')
        with mock.patch.object(builtins, 'open', new=mock_open), \
                mock.patch.object(managedexecutable, 'LOG') as mock_log:
            self.assertEqual(True, d._send_signal(signal.SIGKILL))

        # The pid was polled instead, saw the process gone, and did not
        # complain that it was still running.
        self.assertEqual(2, mock_pid_exists.call_count)
        mock_log.with_fields.return_value.warning.assert_not_called()

    @mock.patch('os.path.exists', return_value=True)
    @mock.patch('psutil.pid_exists', return_value=True)
    @mock.patch('os.kill')
    @mock.patch('psutil.Process')
    def test_send_signal_warns_when_the_polled_pid_will_not_die(
            self, mock_process, mock_kill, mock_pid_exists, mock_path_exists):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)

        mock_process.return_value.wait.side_effect = OSError(
            errno.EINVAL, 'Invalid argument')
        mock_open = mock.mock_open(read_data='424242')
        with mock.patch.object(builtins, 'open', new=mock_open), \
                mock.patch.object(managedexecutable, 'KILL_WAIT_TIMEOUT', 0.2), \
                mock.patch.object(managedexecutable, 'KILL_POLL_INTERVAL',
                                  0.01), \
                mock.patch.object(managedexecutable, 'LOG') as mock_log:
            self.assertEqual(True, d._send_signal(signal.SIGKILL))

        mock_log.with_fields.return_value.warning.assert_called_once()
        self.assertIn(
            'still running',
            mock_log.with_fields.return_value.warning.call_args.args[0])

    @mock.patch('os.path.exists', return_value=True)
    @mock.patch('psutil.pid_exists', side_effect=[True, False])
    @mock.patch('os.kill')
    @mock.patch('psutil.Process')
    @mock.patch('shakenfist.managed_executables.dnsmasq.DnsMasq._remove_config')
    def test_terminate_cleans_up_when_the_wait_cannot_watch_the_pid(
            self, mock_remove_config, mock_process, mock_kill, mock_pid_exists,
            mock_path_exists):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)

        mock_process.return_value.wait.side_effect = OSError(
            errno.EINVAL, 'Invalid argument')
        mock_open = mock.mock_open(read_data='424242')
        with mock.patch.object(builtins, 'open', new=mock_open):
            d.terminate()

        # The configuration directory must still be removed. When the wait
        # raised, terminate() stopped here and the caller's remaining network
        # teardown was skipped as well (#4753).
        mock_remove_config.assert_called_once()

    def test_a_killed_process_which_is_not_our_child_is_gone_on_return(self):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)

        # Like a daemonised dnsmasq: the shell starts it and exits, so it is
        # reparented away from us and waitpid() cannot wait for it.
        pid = int(subprocess.check_output(
            ['sh', '-c', 'sleep 60 >/dev/null 2>&1 & echo $!']))
        self.addCleanup(self._kill_quietly, pid)
        with mock.patch.object(d, 'get_pid', return_value=pid):
            self.assertEqual(True, d._send_signal(signal.SIGKILL))
        self.assertFalse(psutil.pid_exists(pid))

    @staticmethod
    def _kill_quietly(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    @mock.patch('os.path.exists', return_value=True)
    @mock.patch('psutil.pid_exists', return_value=False)
    @mock.patch('os.kill')
    def test_send_signal_no_process(self, mock_kill, mock_pid_exists,
                                    mock_path_exists):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)

        mock_open = mock.mock_open(read_data='424242')
        with mock.patch.object(builtins, 'open', new=mock_open):
            self.assertEqual(False, d._send_signal(signal.SIGKILL))

        mock_pid_exists.assert_called()
        mock_path_exists.assert_called_with(
            f'{TEST_DIR}/files/dhcp/{network_uuid}/pid')
        mock_kill.assert_not_called()

    @mock.patch('shakenfist.managed_executables.dnsmasq.DnsMasq._send_signal')
    @mock.patch('shakenfist.managed_executables.dnsmasq.DnsMasq._remove_config')
    def test_remove_dhcpd(self, mock_remove_config, mock_signal):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)

        d.terminate()
        mock_remove_config.assert_called()
        mock_signal.assert_called_with(signal.SIGKILL)

    @mock.patch('os.path.exists', return_value=True)
    @mock.patch('os.makedirs')
    @mock.patch('shakenfist.managed_executables.dnsmasq.DnsMasq._send_signal',
                return_value=False)
    @mock.patch('shakenfist.managed_executables.dnsmasq.DnsMasq._make_config')
    @mock.patch('shakenfist.util.concurrency.execute')
    def test_restart(self, mock_execute, mock_config, mock_signal,
                     mock_makedirs, mock_exists):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)

        with tempfile.TemporaryDirectory() as dir:
            with open(os.path.join(dir, 'leases'), 'w') as f:
                f.write('')

            d = dnsmasq.DnsMasq.new(n)
            d.config_directory = dir
            d.restart()
            mock_signal.assert_called_with(signal.SIGHUP)
            mock_execute.assert_called_with(
                'dnsmasq --conf-file=%s/config' % dir,
                netns=n.uuid)

    @mock.patch('os.path.exists', return_value=True)
    @mock.patch('shakenfist.managed_executables.dnsmasq.DnsMasq._send_signal',
                return_value=False)
    @mock.patch('shakenfist.managed_executables.dnsmasq.DnsMasq._make_config')
    @mock.patch('shakenfist.managed_executables.dnsmasq.DnsMasq._enumerate_leases',
                return_value=(
                    None, {
                        '02:00:00:55:04:a2': '172.10.0.8',
                        '1a:91:64:d2:15:39': '127.0.0.5'
                    })
                )
    @mock.patch('shakenfist.util.concurrency.execute')
    def test_remove_leases(self, mock_execute, mock_hosts, mock_config,
                           mock_signal, mock_exists):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)

        with tempfile.TemporaryDirectory() as dir:
            with open(os.path.join(dir, 'leases'), 'w') as f:
                f.write('%d 02:00:00:55:04:a2 172.10.0.8 client *\n'
                        % (time.time() - 3600))
                f.write('%d 02:00:00:55:04:a3 172.10.0.9 client2 *\n'
                        % (time.time() + 3600))
                f.write('%d 1a:91:64:d2:15:39 127.0.0.5 client3 *'
                        % (time.time() + 3600))

            d = dnsmasq.DnsMasq.new(n)
            d.config_directory = dir
            d.restart()

            mock_signal.assert_called_with(signal.SIGKILL)
            mock_execute.assert_called_with(
                'dnsmasq --conf-file=%s/config' % dir,
                netns=n.uuid)

            with open(os.path.join(dir, 'leases')) as f:
                leases = f.read()

            # Expired lease stays
            self.assertTrue('02:00:00:55:04:a2' in leases)

            # Invalid lease removed
            self.assertFalse('02:00:00:55:04:a3' in leases)

            # Valid lease stays
            self.assertTrue('1a:91:64:d2:15:39' in leases)

    @mock.patch('os.path.exists', return_value=True)
    @mock.patch('shakenfist.managed_executables.dnsmasq.DnsMasq._send_signal',
                return_value=True)
    @mock.patch('shakenfist.managed_executables.dnsmasq.DnsMasq._make_config')
    @mock.patch('shakenfist.managed_executables.dnsmasq.DnsMasq._enumerate_leases',
                return_value=(
                    None, {
                        '02:00:00:55:04:a2': '172.10.0.8',
                        '1a:91:64:d2:15:39': '127.0.0.5'
                    })
                )
    @mock.patch('shakenfist.util.concurrency.execute')
    def test_remove_no_leases(self, mock_execute, mock_hosts, mock_config,
                              mock_signal, mock_exists):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)

        with tempfile.TemporaryDirectory() as dir:
            with open(os.path.join(dir, 'leases'), 'w') as f:
                f.write('%d 1a:91:64:d2:15:39 127.0.0.5 client3 *'
                        % (time.time() + 3600))

            d = dnsmasq.DnsMasq.new(n)
            d.config_directory = dir

            d.restart()

            mock_signal.assert_called_with(signal.SIGHUP)

            with open(os.path.join(dir, 'leases')) as f:
                leases = f.read()
            self.assertTrue('1a:91:64:d2:15:39' in leases)

    @mock.patch('shakenfist.eventlog.add_event')
    @mock.patch('shakenfist.util.concurrency.execute')
    def test_remove_lease(self, mock_execute, mock_event):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)

        d = dnsmasq.DnsMasq.new(n)
        d.remove_lease('10.0.0.10', '02:00:00:07:18:fa')

        mock_execute.assert_called_with(
            'dhcp_release %s 10.0.0.10 02:00:00:07:18:fa' % d.interface,
            netns=n.uuid)
        self.assertIn(
            'released a DHCP lease',
            [call[0][3] for call in mock_event.call_args_list])

    @mock.patch('shakenfist.eventlog.add_event')
    @mock.patch('shakenfist.util.concurrency.execute')
    def test_remove_lease_without_a_namespace(self, mock_execute, mock_event):
        # A lease removal enqueued before a host reboot can be dequeued after
        # it, before sf-net has rebuilt the network namespace. ip netns exec
        # cannot enter a namespace which is not there, and there is no dnsmasq
        # in it holding the lease either, so that exit code is tolerated
        # instead of becoming a cluster operation error (#4921).
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)

        mock_execute.side_effect = ProcessExecutionError(
            stdout='', stderr='Cannot open network namespace "%s": No such '
                              'file or directory\n' % network_uuid,
            exit_code=util_network.NETNS_MISSING_EXIT_CODE,
            cmd='dhcp_release veth-5b8fc5-i 10.0.0.10 02:00:00:07:18:fa')

        d = dnsmasq.DnsMasq.new(n)
        d.remove_lease('10.0.0.10', '02:00:00:07:18:fa')

        messages = [call[0][3] for call in mock_event.call_args_list]
        self.assertIn(
            'namespace absent while releasing a DHCP lease, nothing to remove',
            messages)
        self.assertNotIn('released a DHCP lease', messages)

    @mock.patch('shakenfist.eventlog.add_event')
    @mock.patch('shakenfist.util.concurrency.execute')
    def test_remove_lease_failing_for_another_reason_raises(
            self, mock_execute, mock_event):
        # Only a missing namespace is tolerated. A dhcp_release which failed
        # for any other reason is a real failure and must still reach the
        # operation dispatcher.
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8')
        n = network.Network.from_db(network_uuid)

        mock_execute.side_effect = ProcessExecutionError(
            stdout='', stderr='dhcp_release: unknown interface\n', exit_code=1,
            cmd='dhcp_release veth-5b8fc5-i 10.0.0.10 02:00:00:07:18:fa')

        d = dnsmasq.DnsMasq.new(n)
        self.assertRaises(
            ProcessExecutionError, d.remove_lease,
            '10.0.0.10', '02:00:00:07:18:fa')
        self.assertNotIn(
            'released a DHCP lease',
            [call[0][3] for call in mock_event.call_args_list])


class DnsMasqConfigInjectionTestCase(DnsMasqFixture):
    """A namespace or instance name cannot write dnsmasq directives.

    Issue 5481. The create handler has refused an unsafe namespace name
    since issue #4250, but a name which predates that guard was never
    migrated nor re-checked, so these drive the render directly with the
    names such a cluster still holds.
    """

    def test_a_conformant_namespace_name_is_rendered_unchanged(self):
        # The floor the substitution must not move: every legal name,
        # including the underscore CI itself uses, renders as itself.
        for name in ('unittest', 'ci_namespace', 'a-b_C-9',
                     'n' * constants.NAMESPACE_NAME_MAX_LENGTH):
            self.assertEqual(
                name, managedexecutable.namespace_safe_for_config(name))

    def test_an_unsafe_namespace_name_is_substituted(self):
        self.assertEqual(
            'inject-log-queries',
            managedexecutable.namespace_safe_for_config(
                'inject\nlog-queries'))
        self.assertEqual(
            '-'.join(['a', 'b', 'c', 'd', 'e']),
            managedexecutable.namespace_safe_for_config('a b,c/d#e'))

    def test_substitution_cannot_collapse_two_names_into_one(self):
        # Disallowed characters become a hyphen rather than being
        # dropped, so two namespaces cannot end up sharing a rendered
        # domain by deletion alone.
        self.assertNotEqual(
            managedexecutable.namespace_safe_for_config('a.b'),
            managedexecutable.namespace_safe_for_config('ab'))

    def test_a_long_namespace_name_is_truncated(self):
        self.assertEqual(
            constants.NAMESPACE_NAME_MAX_LENGTH,
            len(managedexecutable.namespace_safe_for_config('n' * 500)))

    def test_subst_dict_reports_the_substituted_namespace(self):
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8',
            namespace='bad\nlog-queries')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n, provide_dhcp=True, provide_nat=False,
                                provide_dns=False)

        self.assertEqual('bad-log-queries', d.subst_dict()['namespace'])
        # The object still knows which namespace it belongs to: the
        # substitution is for the template, not for the lookup key.
        self.assertEqual('bad\nlog-queries', d.namespace)

    @mock.patch('os.makedirs')
    def test_make_config_with_an_unsafe_namespace_name(self, mock_makedir):
        # The defect: a newline in the name made domain= the end of one
        # directive and the start of another, so the rendered conf-file
        # carried a directive nobody configured.
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network(
            'bobnet', network_uuid, netblock='10.0.0.0/8',
            namespace='bad\nlog-queries\nlog-dhcp')
        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n, provide_dhcp=True, provide_nat=False,
                                provide_dns=False)
        d._read_templates()

        mock_open = mock.mock_open()
        with mock.patch.object(builtins, 'open', new=mock_open):
            d._make_config(just_this_path='config')

        rendered = mock_open().write.call_args[0][0]
        self.assertIn('domain=bad-log-queries-log-dhcp.shakenfist', rendered)
        self.assertIn('local=/bad-log-queries-log-dhcp.shakenfist/', rendered)
        self.assertIn(
            'dhcp-option=15,bad-log-queries-log-dhcp.shakenfist', rendered)
        for line in rendered.split('\n'):
            self.assertNotIn(
                line.strip(), ('log-queries', 'log-dhcp'),
                'the rendered configuration carries an injected directive: '
                '%s' % rendered)

    @mock.patch('os.makedirs')
    def test_make_dhcp_hosts_with_an_unsafe_instance_name(self, mock_makedir):
        # An instance name has no published pattern at all, and reaches
        # both hosts files. A record break in one is the same defect as
        # a directive break in the conf-file, and the comma is the DHCP
        # hosts file's own field separator.
        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        instance_uuid = str(uuid.uuid4())
        network_uuid = str(uuid.uuid4())
        iface_uuid = str(uuid.uuid4())

        self.mock_mariadb.create_network(
            'testing', network_uuid, netblock='127.0.0.0/8')
        self.mock_mariadb.create_network_interface(
            iface_uuid,
            {
                'network_uuid': network_uuid,
                'address': '127.0.0.5',
                'model': None,
                'macaddress': '1a:91:64:d2:15:39',
            },
            instance_uuid=instance_uuid, order=0)
        self.mock_mariadb.create_instance(
            'inst1\n1a:91:64:d2:15:99,evil,127.0.0.99', instance_uuid)

        n = network.Network.from_db(network_uuid)
        d = dnsmasq.DnsMasq.new(n)
        d._read_templates()

        mock_open = mock.mock_open()
        with mock.patch.object(builtins, 'open', new=mock_open):
            d._make_config(just_this_path='hosts')

        # One record for the one interface, whatever the name says.
        mock_open().write.assert_called_with(
            '\n'.join([
                '',
                '1a:91:64:d2:15:39,'
                'inst11a:91:64:d2:15:99evil127.0.0.99,127.0.0.5',
            ])
        )
