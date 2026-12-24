import base64
import json
import os
import shutil
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from functools import partial
from unittest import mock

import pycdlib
import testtools
from pydantic import ValidationError
from shakenfist import artifact
from shakenfist import baseobject
from shakenfist import constants
from shakenfist import exceptions
from shakenfist import instance
from shakenfist import mariadb
from shakenfist.config import SFConfig
from shakenfist.constants import EVENT_TYPE_AUDIT
from shakenfist.daemons import daemon
from shakenfist.daemons.sidechannel import main as sidechannel
from shakenfist.operations.agentoperation import AgentOperation
from shakenfist.schema.agentoperation_dependency import agent_dependency
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.operations.baseclusteroperation import PRIORITY
from shakenfist.schema.relationship_types import RelationshipType
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class VirtMetaTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

    @mock.patch('shakenfist.baseobject.DatabaseBackedObject._db_get_attribute',
                return_value={'value': None, 'update_time': 0})
    @mock.patch('shakenfist.locks.ClusterLock')
    @mock.patch('time.time', return_value=1234)
    def test_instance_new(self, mock_time, mock_get_lock, mock_get_attribute):
        instance.Instance.new(
            'barry', 1, 2048, 'namespace', 'sshkey',
            [{}], 'userdata', {'memory': 16384, 'model': 'cirrus', 'vdi': 'spice'},
            instance_uuid='42424242-4242-4242-8242-424242424242',)

        # State is now stored in MariaDB, so check via the mock
        self.assertEqual(
            {
                'value': instance.Instance.STATE_INITIAL,
                'update_time': 1234
            },
            self.mock_mariadb.get_mariadb_state(
                'instance', '42424242-4242-4242-8242-424242424242'))
        # power_state is now written to MariaDB only (no etcd dual-write)
        inst_attrs = self.mock_mariadb.get_mariadb_instance_attributes(
            '42424242-4242-4242-8242-424242424242')
        self.assertIsNotNone(inst_attrs)
        self.assertEqual(
            {'power_state': instance.Instance.STATE_INITIAL},
            inst_attrs.power_state)

        # etcd.create is no longer called (base class no longer writes
        # to etcd). Instance static values are written to MariaDB via
        # mariadb.create_instance() which is mocked by mock_mariadb.
        inst_data = self.mock_mariadb.instance_objects.get(
            '42424242-4242-4242-8242-424242424242')
        self.assertIsNotNone(inst_data)
        self.assertEqual(1, inst_data.cpus)
        self.assertEqual(2048, inst_data.memory)
        self.assertEqual('barry', inst_data.name)
        self.assertEqual('namespace', inst_data.namespace)


class InstanceTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config',
                                 fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

    def test_set_state_valid1(self):
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', instance_uuid,
                                          set_state=instance.Instance.STATE_PREFLIGHT)
        i = instance.Instance.from_db(instance_uuid)

        with testtools.ExpectedException(exceptions.InvalidStateException):
            i.state = instance.Instance.STATE_INITIAL
        with testtools.ExpectedException(exceptions.InvalidStateException):
            i.state = instance.Instance.STATE_CREATED
        i.state = instance.Instance.STATE_CREATING
        i.state = instance.Instance.STATE_CREATED
        i.state = 'created-error'
        i.state = instance.Instance.STATE_ERROR
        i.state = instance.Instance.STATE_DELETED

    def test_set_state_valid2(self):
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', instance_uuid,
                                          set_state=instance.Instance.STATE_PREFLIGHT)
        i = instance.Instance.from_db(instance_uuid)

        i.state = 'preflight-error'
        with testtools.ExpectedException(exceptions.InvalidStateException):
            i.state = instance.Instance.STATE_CREATED

    def test_set_state_delete_wait_error(self):
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'cirros', instance_uuid,
            set_state=instance.Instance.STATE_DELETE_WAIT_ERROR)
        i = instance.Instance.from_db(instance_uuid)

        # Instance.state_targets[STATE_DELETE_WAIT_ERROR] must be a 1-element tuple,
        # not a string (which would allow substring transitions like 'err', 'r', 'o', etc.
        # or reject exact match if compared against string characters).
        self.assertEqual((baseobject.DatabaseBackedObject.STATE_ERROR,),
                         instance.Instance.state_targets[instance.Instance.STATE_DELETE_WAIT_ERROR])

        # Invalid transitions from delete-wait-error must fail
        invalid_states = [
            instance.Instance.STATE_DELETED,
            instance.Instance.STATE_DELETE_WAIT,
            instance.Instance.STATE_CREATED,
            'err',
            'error-extra',
            'e',
            'r',
            'o',
        ]
        for inv_state in invalid_states:
            with testtools.ExpectedException(exceptions.InvalidStateException):
                i.state = inv_state

        # Intended valid transition from delete-wait-error to error must succeed
        i.state = instance.Instance.STATE_ERROR
        self.assertEqual(instance.Instance.STATE_ERROR, i.state.value)

    def test_update_power_state(self):
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', instance_uuid)
        i = instance.Instance.from_db(instance_uuid)
        i.update_power_state('off')

        etcd_value = i._db_get_attribute('power_state')
        self.assertTrue(time.time() - etcd_value['power_state_updated'] < 3)
        self.assertEqual('off', etcd_value['power_state'])
        self.assertEqual('initial', etcd_value['power_state_previous'])

    def test_update_power_state_duplicate(self):
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', instance_uuid)
        i = instance.Instance.from_db(instance_uuid)
        i.update_power_state('off')
        etcd_value_one = i._db_get_attribute('power_state')

        i.update_power_state('off')
        etcd_value_two = i._db_get_attribute('power_state')

        # That is, the second update was ignored
        self.assertEqual(etcd_value_one['power_state_updated'],
                         etcd_value_two['power_state_updated'])

    def test_str(self):
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', instance_uuid)
        i = instance.Instance.from_db(instance_uuid)
        s = str(i)
        self.assertEqual('instance(%s)' % instance_uuid, s)

    def test_requested_placement_survives_the_database(self):
        # The requested placement is the node uuid string the API
        # resolved from the caller's placed_on. _db_create used to
        # discard it (a dict-only normalization), so preflight never saw
        # a targeted create as targeted and silently redirected it to
        # another node (issue 3496).
        instance_uuid = str(uuid.uuid4())
        node_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'cirros', instance_uuid, requested_placement=node_uuid)
        i = instance.Instance.from_db(instance_uuid)
        self.assertEqual(node_uuid, i.requested_placement)

    def test_no_requested_placement_stored_as_none(self):
        # An untargeted create (the mock helper's default is the empty
        # string, matching etcd-era callers) must normalize to None so
        # preflight's truthiness guard does not fire.
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', instance_uuid)
        i = instance.Instance.from_db(instance_uuid)
        self.assertIsNone(i.requested_placement)

    def test_delete_runs_both_phases(self):
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', instance_uuid)
        i = instance.Instance.from_db(instance_uuid)

        with mock.patch.object(i, '_delete_on_hypervisor') as mock_hyp, \
                mock.patch.object(i, '_delete_globally') as mock_glob:
            i.delete()

        mock_hyp.assert_called_once_with()
        mock_glob.assert_called_once_with()

    def test_delete_global_only_skips_hypervisor_teardown(self):
        # The cluster maintainer deletes instances hosted on a deleted
        # node with global_only=True: the hypervisor is gone, and the
        # maintainer must not run local teardown (power off, libvirt
        # undefine, disk removal) against its own paths on behalf of an
        # instance that was never there (issue 3803).
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', instance_uuid)
        i = instance.Instance.from_db(instance_uuid)

        with mock.patch.object(i, '_delete_on_hypervisor') as mock_hyp, \
                mock.patch.object(i, '_delete_globally') as mock_glob:
            i.delete(global_only=True)

        mock_hyp.assert_not_called()
        mock_glob.assert_called_once_with()

    def _delete_with_power_off_raising(self, error):
        """Delete an instance whose power_off() raises error, and return
        the mocks for disk removal, libvirt and the global half."""
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', instance_uuid)
        i = instance.Instance.from_db(instance_uuid)

        with mock.patch.object(i, 'power_off', side_effect=error), \
                mock.patch.object(i, 'archive_console_log'), \
                mock.patch('shakenfist.instance.os.path.exists',
                           return_value=True), \
                mock.patch('shakenfist.instance.os.unlink'), \
                mock.patch('shakenfist.instance.shutil.rmtree') as rmtree, \
                mock.patch('shakenfist.instance.util_libvirt.'
                           'LibvirtConnection') as lc, \
                mock.patch.object(i, '_delete_globally') as glob:
            try:
                i.delete()
            except exceptions.InstancePowerOffFailed as e:
                return rmtree, lc, glob, e
        return rmtree, lc, glob, None

    def test_delete_keeps_the_disks_of_a_domain_which_would_not_stop(self):
        # Removing the disks under a running domain, and releasing the
        # placement of a guest which still holds its memory and CPU, is
        # issue #4486. A domain which power_off() could not stop keeps
        # both, and its definition, and the failure reaches the caller.
        rmtree, lc, glob, raised = self._delete_with_power_off_raising(
            exceptions.InstancePowerOffFailed('domain is still running'))

        self.assertIsNotNone(raised)
        rmtree.assert_not_called()
        lc.assert_not_called()
        glob.assert_not_called()

    def test_delete_carries_on_past_other_power_off_errors(self):
        # Anything other than a domain known not to have stopped is
        # ignored, as before.
        rmtree, lc, glob, raised = self._delete_with_power_off_raising(
            RuntimeError('something else entirely'))

        self.assertIsNone(raised)
        rmtree.assert_called_once()
        lc.assert_called_once_with()
        glob.assert_called_once_with()

    def test_nvme_bus_disk_stops_on_io_error(self):
        # NVME-bus disks are attached via raw qemu -drive args rather than a
        # libvirt <disk>, so they must carry werror/rerror=stop themselves to
        # get the same pause-on-I/O-error behaviour libvirt.tmpl gives the
        # other buses. Without it a backing-store failure would be invisible
        # (guest keeps running, taking EIO).
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'nvmebox', instance_uuid,
            disk_spec=[{'base': 'cirros', 'size': 21},
                       {'size': 10, 'bus': 'nvme'}])
        i = instance.Instance.from_db(instance_uuid)

        block_devices = i._initialize_block_devices()
        extra = block_devices['extracommands']
        drive_args = [extra[idx + 1] for idx, tok in enumerate(extra)
                      if tok == '-drive']
        self.assertEqual(1, len(drive_args))
        self.assertIn('werror=stop', drive_args[0])
        self.assertIn('rerror=stop', drive_args[0])

    def _nvme_drive_args(self, disk_spec):
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'nvmebox', instance_uuid, disk_spec=disk_spec)
        i = instance.Instance.from_db(instance_uuid)
        extra = i._initialize_block_devices()['extracommands']
        return [extra[idx + 1] for idx, tok in enumerate(extra)
                if tok == '-drive']

    def test_nvme_bus_disk_passes_discards_through(self):
        # Issue 5008. NVME-bus disks get their qemu options from here rather
        # than from libvirt.tmpl, so they need discard=unmap of their own.
        # Without it qemu's default of discard=ignore accepts the guest's
        # deallocate request and drops it, and the image only grows.
        drive_args = self._nvme_drive_args(
            [{'base': 'cirros', 'size': 21}, {'size': 10, 'bus': 'nvme'}])
        self.assertEqual(1, len(drive_args))
        self.assertIn('discard=unmap', drive_args[0])

    def test_nvme_bus_cdrom_does_not_discard(self):
        # The same exclusion libvirt.tmpl makes: a cdrom's image file is a
        # hard link into the shared image cache, so a discard honoured
        # through it would punch holes in data other instances are reading.
        drive_args = self._nvme_drive_args(
            [{'base': 'cirros', 'size': 21},
             {'size': 10, 'bus': 'nvme', 'type': 'cdrom'}])
        self.assertEqual(1, len(drive_args))
        self.assertNotIn('discard', drive_args[0])

    def test_make_config_drive(self):
        instance_uuid = str(uuid.uuid4())
        network_uuid = str(uuid.uuid4())
        iface_uuid_one = str(uuid.uuid4())
        iface_uuid_two = str(uuid.uuid4())

        self.mock_mariadb.create_network('testing', network_uuid, netblock='127.0.0.0/8')
        self.mock_mariadb.create_network_interface(
            iface_uuid_one,
            {
                'network_uuid': network_uuid,
                'address': '127.0.0.5',
                'model': None,
                'macaddress': '1a:91:64:d2:15:39',
            },
            instance_uuid=instance_uuid, order=0)
        self.mock_mariadb.create_network_interface(
            iface_uuid_two,
            {
                'network_uuid': network_uuid,
                'address': '127.0.0.6',
                'model': None,
                'macaddress': '1a:91:64:d2:15:40',
            },
            instance_uuid=instance_uuid, order=1)
        self.mock_mariadb.create_instance(
            'cirros', instance_uuid, 1, ssh_key='thisisasshkey',
            user_data=str(base64.b64encode(b'thisisuserdata'), 'utf-8'))

        i = instance.Instance.from_db(instance_uuid)
        # The NetworkInterface rows above carry instance_uuid; the
        # query-backed ``interfaces`` property finds them automatically.

        (fd, cd_file) = tempfile.mkstemp()
        os.close(fd)

        try:
            i._make_config_drive_openstack_disk(cd_file)
            cd = pycdlib.PyCdlib()
            cd.open(cd_file)

            entries = {}
            for dirname, _, filelist in cd.walk(rr_path='/'):
                for filename in filelist:
                    cd_file_path = os.path.join(dirname, filename)
                    with cd.open_file_from_iso(rr_path=cd_file_path) as f:
                        entries[cd_file_path] = f.read()
            rock_ridge = dict(entries)

            for entry in list(entries.keys()):
                if entry.endswith('vendor_data.json'):
                    self.assertEqual(b'{}', entries[entry],
                                     '%s does not match' % entry)
                    del entries[entry]

                if entry.endswith('vendor_data2.json'):
                    self.assertEqual(b'{}', entries[entry],
                                     '%s does not match' % entry)
                    del entries[entry]

                if entry.endswith('user_data'):
                    self.assertEqual(b'thisisuserdata', entries[entry],
                                     '%s does not match' % entry)
                    del entries[entry]

                if entry.endswith('network_data.json'):
                    nd = json.loads(entries[entry])
                    self.assertEqual(
                        {
                            'links': [
                                {
                                    'ethernet_mac_address': '1a:91:64:d2:15:39',
                                    'id': 'eth0',
                                    'mtu': 7950,
                                    'name': 'eth0',
                                    'type': 'vif',
                                    'vif_id': iface_uuid_one
                                },
                                {
                                    'ethernet_mac_address': '1a:91:64:d2:15:40',
                                    'id': 'eth1',
                                    'mtu': 7950,
                                    'name': 'eth1',
                                    'type': 'vif',
                                    'vif_id': iface_uuid_two
                                }
                            ],
                            'networks': [
                                {
                                    'id': '%s-0' % network_uuid,
                                    'ip_address': '127.0.0.5',
                                          'link': 'eth0',
                                          'netmask': '255.0.0.0',
                                          'network_id': network_uuid,
                                          'routes': [{'gateway': '127.0.0.1',
                                                      'netmask': '0.0.0.0',
                                                      'network': '0.0.0.0'}],
                                          'type': 'ipv4'
                                },
                                {
                                    'id': '%s-1' % network_uuid,
                                    'ip_address': '127.0.0.6',
                                    'link': 'eth1',
                                    'netmask': '255.0.0.0',
                                    'network_id': network_uuid,
                                    'type': 'ipv4'
                                }
                            ],
                            'services': [
                                {
                                    'address': '8.8.8.8',
                                    'type': 'dns'
                                }
                            ]
                        },
                        nd, '%s does not match' % entry
                    )
                    del entries[entry]

                if entry.endswith('meta_data.json'):
                    md = json.loads(entries[entry])
                    if 'random_seed' in md:
                        md['random_seed'] = '...lol...'
                    self.assertEqual(
                        {
                            'availability_zone': 'sfzone',
                            'devices': [],
                            'hostname': 'cirros.local',
                            'launch_index': 0,
                            'name': 'cirros',
                            'project_id': None,
                            'public_keys': {
                                'mykey': 'thisisasshkey'
                            },
                            'random_seed': '...lol...',
                            'uuid': instance_uuid
                        },
                        md, '%s does not match' % entry
                    )
                    del entries[entry]

            self.assertEqual({}, entries)

            # The Joliet tree is separate from Rock Ridge and must agree with it.
            joliet = {}
            for dirname, _, filelist in cd.walk(joliet_path='/'):
                for filename in filelist:
                    cd_file_path = os.path.join(dirname, filename)
                    with cd.open_file_from_iso(joliet_path=cd_file_path) as f:
                        joliet[cd_file_path] = f.read()
            self.assertEqual(sorted(rock_ridge), sorted(joliet))
            self.assertEqual(rock_ridge, joliet)
            cd.close()

        finally:
            if os.path.exists(cd_file):
                os.unlink(cd_file)

    def test_make_config_drive_provide_dns(self):
        instance_uuid = str(uuid.uuid4())
        network_uuid = str(uuid.uuid4())
        iface_uuid_one = str(uuid.uuid4())
        iface_uuid_two = str(uuid.uuid4())

        self.mock_mariadb.create_network(
            'testing', network_uuid, netblock='10.0.0.0/8', provide_dns=True)
        self.mock_mariadb.create_network_interface(
            iface_uuid_one,
            {
                'network_uuid': network_uuid,
                'address': '10.0.0.5',
                'model': None,
                'macaddress': '1a:91:64:d2:15:39',
            },
            instance_uuid=instance_uuid, order=0)
        self.mock_mariadb.create_network_interface(
            iface_uuid_two,
            {
                'network_uuid': network_uuid,
                'address': '10.0.0.6',
                'model': None,
                'macaddress': '1a:91:64:d2:15:40',
            },
            instance_uuid=instance_uuid, order=1)
        self.mock_mariadb.create_instance(
            'cirros', instance_uuid, 1, ssh_key='thisisasshkey',
            user_data=str(base64.b64encode(b'thisisuserdata'), 'utf-8'))

        i = instance.Instance.from_db(instance_uuid)
        # The NetworkInterface rows above carry instance_uuid; the
        # query-backed ``interfaces`` property finds them automatically.

        (fd, cd_file) = tempfile.mkstemp()
        os.close(fd)

        try:
            i._make_config_drive_openstack_disk(cd_file)
            cd = pycdlib.PyCdlib()
            cd.open(cd_file)

            entries = {}
            for dirname, _, filelist in cd.walk(rr_path='/'):
                for filename in filelist:
                    cd_file_path = os.path.join(dirname, filename)
                    with cd.open_file_from_iso(rr_path=cd_file_path) as f:
                        entries[cd_file_path] = f.read()

            for entry in list(entries.keys()):
                if entry.endswith('vendor_data.json'):
                    self.assertEqual(b'{}', entries[entry],
                                     '%s does not match' % entry)
                    del entries[entry]

                if entry.endswith('vendor_data2.json'):
                    self.assertEqual(b'{}', entries[entry],
                                     '%s does not match' % entry)
                    del entries[entry]

                if entry.endswith('user_data'):
                    self.assertEqual(b'thisisuserdata', entries[entry],
                                     '%s does not match' % entry)
                    del entries[entry]

                if entry.endswith('network_data.json'):
                    nd = json.loads(entries[entry])
                    self.assertEqual(
                        {
                            'links': [
                                {
                                    'ethernet_mac_address': '1a:91:64:d2:15:39',
                                    'id': 'eth0',
                                    'mtu': 7950,
                                    'name': 'eth0',
                                    'type': 'vif',
                                    'vif_id': iface_uuid_one
                                },
                                {
                                    'ethernet_mac_address': '1a:91:64:d2:15:40',
                                    'id': 'eth1',
                                    'mtu': 7950,
                                    'name': 'eth1',
                                    'type': 'vif',
                                    'vif_id': iface_uuid_two
                                }
                            ],
                            'networks': [
                                {
                                    'id': '%s-0' % network_uuid,
                                    'ip_address': '10.0.0.5',
                                          'link': 'eth0',
                                          'netmask': '255.0.0.0',
                                          'network_id': network_uuid,
                                          'routes': [{'gateway': '10.0.0.1',
                                                      'netmask': '0.0.0.0',
                                                      'network': '0.0.0.0'}],
                                          'type': 'ipv4'
                                },
                                {
                                    'id': '%s-1' % network_uuid,
                                    'ip_address': '10.0.0.6',
                                    'link': 'eth1',
                                    'netmask': '255.0.0.0',
                                    'network_id': network_uuid,
                                    'type': 'ipv4'
                                }
                            ],
                            'services': [
                                {
                                    'address': '10.0.0.1',
                                    'type': 'dns',
                                    'search': ['unittest.sfzone'],
                                }
                            ]
                        },
                        nd, '%s does not match' % entry
                    )
                    del entries[entry]

                if entry.endswith('meta_data.json'):
                    md = json.loads(entries[entry])
                    if 'random_seed' in md:
                        md['random_seed'] = '...lol...'
                    self.assertEqual(
                        {
                            'availability_zone': 'sfzone',
                            'devices': [],
                            'hostname': 'cirros.local',
                            'launch_index': 0,
                            'name': 'cirros',
                            'project_id': None,
                            'public_keys': {
                                'mykey': 'thisisasshkey'
                            },
                            'random_seed': '...lol...',
                            'uuid': instance_uuid
                        },
                        md, '%s does not match' % entry
                    )
                    del entries[entry]

            self.assertEqual({}, entries)
            cd.close()

        finally:
            if os.path.exists(cd_file):
                os.unlink(cd_file)


class FakeLibvirtError(Exception):
    ...


class FakeLibvirtModule:
    libvirtError = FakeLibvirtError
    VIR_DOMAIN_REBOOT_ACPI_POWER_BTN = 4
    VIR_DOMAIN_AFFECT_LIVE = 1
    VIR_DOMAIN_AFFECT_CONFIG = 2


class FakeDomain:
    def __init__(self, active=True, error=None):
        self._active = active
        self._error = error
        self.reboot_flags = None
        self.reset_calls = 0
        self.suspend_calls = 0
        self.resume_calls = 0
        self.attached_xml = None

    def isActive(self):
        return 1 if self._active else 0

    def attachDeviceFlags(self, device_xml, flags=0):
        if self._error:
            raise self._error
        self.attached_xml = device_xml

    def reboot(self, flags=0):
        if self._error:
            raise self._error
        self.reboot_flags = flags

    def reset(self):
        if self._error:
            raise self._error
        self.reset_calls += 1

    def suspend(self):
        if self._error:
            raise self._error
        self.suspend_calls += 1

    def resume(self):
        if self._error:
            raise self._error
        self.resume_calls += 1


class FakeLibvirtConnection:
    def __init__(self, domain):
        self.libvirt = FakeLibvirtModule()
        self._domain = domain

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get_domain_from_sf_uuid(self, u):
        return self._domain


class InstanceRebootTestCase(base.ShakenFistTestCase):
    """Reboot of a domain which is not running must raise
    InvalidLifecycleState (which the API maps to the documented 409), not
    leak a libvirtError to the generic 500 handler (issue 3630).

    Shaken Fist domains are persistent, so a powered off instance is
    normally a defined-but-inactive domain rather than an undefined one:
    the original 'if not inst' guard never fired for it.
    """

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', self.instance_uuid)
        self.inst = instance.Instance.from_db(self.instance_uuid)

    def _mock_libvirt(self, domain):
        lc = mock.patch(
            'shakenfist.instance.util_libvirt.LibvirtConnection',
            return_value=FakeLibvirtConnection(domain))
        lc.start()
        self.addCleanup(lc.stop)

    def test_reboot_hard_no_domain(self):
        self._mock_libvirt(None)
        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.reboot(hard=True)

    def test_reboot_hard_inactive_domain(self):
        self._mock_libvirt(FakeDomain(active=False))
        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.reboot(hard=True)

    def test_reboot_soft_inactive_domain(self):
        self._mock_libvirt(FakeDomain(active=False))
        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.reboot(hard=False)

    def test_reboot_hard_active_domain(self):
        domain = FakeDomain()
        self._mock_libvirt(domain)
        self.inst.reboot(hard=True)
        self.assertEqual(1, domain.reset_calls)

    def test_reboot_soft_active_domain(self):
        domain = FakeDomain()
        self._mock_libvirt(domain)
        self.inst.reboot(hard=False)
        self.assertEqual(
            FakeLibvirtModule.VIR_DOMAIN_REBOOT_ACPI_POWER_BTN,
            domain.reboot_flags)

    def test_reboot_hard_domain_stops_after_check(self):
        # The domain can shut off between the isActive() check and the
        # reboot call. That libvirtError must also be translated.
        self._mock_libvirt(FakeDomain(error=FakeLibvirtError(
            'Requested operation is not valid: domain is not running')))
        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.reboot(hard=True)

    def test_reboot_soft_domain_stops_after_check(self):
        self._mock_libvirt(FakeDomain(error=FakeLibvirtError(
            'Requested operation is not valid: domain is not running')))
        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.reboot(hard=False)

    def test_reboot_hard_other_libvirt_error_passes_through(self):
        self._mock_libvirt(FakeDomain(error=FakeLibvirtError(
            'internal error: something else entirely')))
        with testtools.ExpectedException(FakeLibvirtError):
            self.inst.reboot(hard=True)


class InstanceLibvirtTestCase(base.ShakenFistTestCase):
    """An instance in the database with a faked libvirt connection."""

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'cirros', self.instance_uuid,
            set_state=instance.Instance.STATE_PREFLIGHT)
        self.inst = instance.Instance.from_db(self.instance_uuid)

        # unpause(), and a power on which starts the domain, set the
        # sidechannel monitor's abort file, so they must never see the real
        # /run/sf, which a developer's machine may have.
        self.abort_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.abort_dir)
        p = mock.patch.object(daemon, 'ABORT_PATH_DIR', self.abort_dir)
        p.start()
        self.addCleanup(p.stop)

    def _mock_libvirt(self, domain, power_state='on'):
        conn = FakeLibvirtConnection(domain)
        conn.extract_power_state = lambda d: power_state
        lc = mock.patch(
            'shakenfist.instance.util_libvirt.LibvirtConnection',
            return_value=conn)
        lc.start()
        self.addCleanup(lc.stop)


class InstancePowerStateTestCase(InstanceLibvirtTestCase):
    """A missing domain is not powered on, and create() must not mark an
    instance created when every power on attempt failed (issue 4280).
    """

    def test_is_powered_on_no_domain(self):
        self._mock_libvirt(None)
        self.assertIs(False, self.inst.is_powered_on())

    def test_is_powered_on_running_domain(self):
        self._mock_libvirt(FakeDomain(), power_state='on')
        self.assertIs(True, self.inst.is_powered_on())

    def test_is_powered_on_shutoff_domain(self):
        self._mock_libvirt(FakeDomain(active=False), power_state='off')
        self.assertIs(False, self.inst.is_powered_on())

    @mock.patch('shakenfist.instance.os.makedirs')
    @mock.patch('shakenfist.instance.Instance._configure_block_devices')
    @mock.patch('shakenfist.instance.Instance.power_on')
    @mock.patch('shakenfist.instance.Instance._record_domain_xml')
    @mock.patch('shakenfist.instance.Instance.enqueue_delete_due_error')
    def test_create_power_on_failure_is_not_created(
            self, mock_enqueue_delete, mock_record_xml, mock_power_on,
            mock_configure, mock_makedirs):
        # Every power on attempt failed and the domain was undefined, which
        # is what happens when libvirt refuses the domain definition.
        self._mock_libvirt(None)
        self.inst.create()

        self.assertNotEqual(
            instance.Instance.STATE_CREATED, self.inst.state.value)
        mock_enqueue_delete.assert_called_once_with(
            'instance failed to power on')

    @mock.patch('shakenfist.instance.os.makedirs')
    @mock.patch('shakenfist.instance.Instance._configure_block_devices')
    @mock.patch('shakenfist.instance.Instance.power_on')
    @mock.patch('shakenfist.instance.Instance._record_domain_xml')
    @mock.patch('shakenfist.instance.Instance.enqueue_delete_due_error')
    def test_create_power_on_success_is_created(
            self, mock_enqueue_delete, mock_record_xml, mock_power_on,
            mock_configure, mock_makedirs):
        self._mock_libvirt(FakeDomain(), power_state='on')
        self.inst.create()

        self.assertEqual(
            instance.Instance.STATE_CREATED, self.inst.state.value)
        mock_enqueue_delete.assert_not_called()


class PowerOnDomain(FakeDomain):
    """A domain whose create() raises each of create_errors in turn and then
    succeeds. undefine() takes it away until define_xml() brings it back,
    as libvirt would, unless undefine_removes is False. Every libvirt call
    is recorded in order in calls.
    """

    def __init__(self, create_errors=None, state='on', undefine_removes=True,
                 **kwargs):
        super().__init__(**kwargs)
        self._create_errors = list(create_errors or [])
        self._undefine_removes = undefine_removes
        self.state_value = state
        self.defined = True
        self.calls = []
        self.autostart_calls = []

    def create(self):
        self.calls.append('create')
        if self._create_errors:
            raise self._create_errors.pop(0)

    def setAutostart(self, flag):
        self.calls.append('setAutostart')
        self.autostart_calls.append(flag)

    def undefine(self):
        self.calls.append('undefine')
        if self._undefine_removes:
            self.defined = False


class PowerOnConnection(FakeLibvirtConnection):
    def get_domain_from_sf_uuid(self, u):
        return self._domain if self._domain.defined else None

    def define_xml(self, xml):
        self._domain.calls.append('define')
        self._domain.defined = True
        return self._domain

    def extract_power_state(self, domain):
        return domain.state_value


def _start_error(message):
    return FakeLibvirtError(f'internal error: {message}')


ALREADY_RUNNING = FakeLibvirtError(
    'Requested operation is not valid: domain is already running')


class InstancePowerOnTestCase(InstanceLibvirtTestCase):
    """power_on() reports a failure rather than returning as if it worked,
    and the retry loop's bookkeeping follows what really happened.
    """

    def setUp(self):
        super().setUp()
        for name, kwargs in [
                ('add_event', {}),
                ('_create_domain_xml', {'return_value': '<domain/>'}),
                ('allocate_instance_ports', {}),
                ('deallocate_instance_ports', {})]:
            p = mock.patch.object(instance.Instance, name, **kwargs)
            setattr(self, f'mock_{name.lstrip("_")}', p.start())
            self.addCleanup(p.stop)

        # No config drive: these tests are about starting the domain.
        p = mock.patch.object(
            instance.Instance, 'configdrive', new_callable=mock.PropertyMock,
            return_value='none')
        p.start()
        self.addCleanup(p.stop)

        p = mock.patch('shakenfist.instance.time.sleep')
        self.mock_sleep = p.start()
        self.addCleanup(p.stop)

    def _mock_power_on(self, domain):
        lc = mock.patch(
            'shakenfist.instance.util_libvirt.LibvirtConnection',
            return_value=PowerOnConnection(domain))
        lc.start()
        self.addCleanup(lc.stop)

    def _event_extras(self, message):
        return [c.kwargs.get('extra')
                for c in self.mock_add_event.call_args_list
                if c.args[1] == message]

    def test_every_attempt_failing_raises_and_records_off(self):
        domain = PowerOnDomain(create_errors=[
            _start_error(f'failure {i}')
            for i in range(instance.POWER_ON_ATTEMPTS)])
        self._mock_power_on(domain)
        self.inst.update_power_state('on')
        self.inst.agent_state = constants.AGENT_INSTANCE_OFF

        with testtools.ExpectedException(
                exceptions.InstancePowerOnFailed,
                f'.*failure {instance.POWER_ON_ATTEMPTS - 1}.*'):
            self.inst.power_on()

        self.assertEqual(
            instance.POWER_ON_ATTEMPTS, domain.calls.count('create'))
        # The generic error undefined the domain, so there is none to read.
        self.assertEqual('off', self.inst.power_state['power_state'])
        self.assertEqual(
            constants.AGENT_INSTANCE_OFF, self.inst.agent_state.value)
        self.assertEqual([], domain.autostart_calls)

    def test_every_attempt_failing_invalidates_a_ready_agent_state(self):
        # The guest never ran, so nothing the agent said before can still
        # be true -- and nothing else corrects it: there is no guest for
        # the monitor to talk to, and the cleaner's inactive domain pass
        # finds 'off' already recorded and does no more. So an instance
        # whose restore could not start it served agent state 'ready' with
        # power state 'off', for good (issue 5351).
        domain = PowerOnDomain(create_errors=[
            _start_error('failure')] * instance.POWER_ON_ATTEMPTS)
        self._mock_power_on(domain)
        self.inst.update_power_state('on')
        self.inst.agent_state = constants.AGENT_READY

        with testtools.ExpectedException(exceptions.InstancePowerOnFailed):
            self.inst.power_on()

        self.assertEqual('off', self.inst.power_state['power_state'])
        self.assertEqual(
            constants.AGENT_INSTANCE_OFF, self.inst.agent_state.value)

    def test_every_attempt_failing_records_the_remaining_domain_state(self):
        domain = PowerOnDomain(
            create_errors=[_start_error('failure')] * instance.POWER_ON_ATTEMPTS,
            state='crashed', undefine_removes=False)
        self._mock_power_on(domain)
        self.inst.update_power_state('on')
        self.inst.agent_state = constants.AGENT_READY

        with testtools.ExpectedException(exceptions.InstancePowerOnFailed):
            self.inst.power_on()

        self.assertEqual('crashed', self.inst.power_state['power_state'])
        # 'crashed' has no entry in AGENT_STATE_WHEN_NOT_RUNNING, so the
        # agent state is left exactly as it was rather than invented here.
        self.assertEqual(constants.AGENT_READY, self.inst.agent_state.value)

    def test_later_attempt_succeeding_returns_and_sets_agent_state(self):
        domain = PowerOnDomain(create_errors=[
            _start_error('failure 0'), _start_error('failure 1')])
        self._mock_power_on(domain)
        self.inst.agent_state = constants.AGENT_INSTANCE_OFF

        self.assertIsNone(self.inst.power_on())

        self.assertEqual(3, domain.calls.count('create'))
        self.assertEqual([1], domain.autostart_calls)
        self.assertEqual('on', self.inst.power_state['power_state'])
        self.assertEqual(
            constants.AGENT_NEVER_TALKED, self.inst.agent_state.value)

    def test_first_attempt_succeeding_sets_agent_state(self):
        # This was only reset when the first attempt had failed, so a
        # power on after a power off left agent_state reading 'instance
        # powered off' until sidechannel next connected.
        domain = PowerOnDomain()
        self._mock_power_on(domain)
        self.inst.agent_state = constants.AGENT_INSTANCE_OFF

        self.inst.power_on()

        self.assertEqual(1, domain.calls.count('create'))
        self.assertEqual(
            constants.AGENT_NEVER_TALKED, self.inst.agent_state.value)

    def test_already_running_records_on_and_sets_autostart(self):
        domain = PowerOnDomain(create_errors=[ALREADY_RUNNING], state='on')
        self._mock_power_on(domain)
        self.inst.update_power_state('off')
        self.inst.agent_state = constants.AGENT_READY

        self.inst.power_on()

        self.assertEqual(1, domain.calls.count('create'))
        self.assertNotIn('undefine', domain.calls)
        self.assertEqual([1], domain.autostart_calls)
        self.assertEqual('on', self.inst.power_state['power_state'])
        # This call did not start the domain, so the event has no libvirt
        # timing, and the connected agent's state is left alone.
        self.assertEqual([None], self._event_extras('poweron'))
        self.assertEqual(constants.AGENT_READY, self.inst.agent_state.value)

    def test_starting_the_domain_restarts_the_sidechannel_monitor(self):
        # A monitor which handshook with the new guest before agent_state
        # was reset caches "ready" and only writes on a change, so without
        # a restart the database would read "no contact" for good.
        domain = PowerOnDomain()
        self._mock_power_on(domain)

        self.inst.power_on()

        self.assertEqual(
            [f'sidechannel-{self.inst.uuid}.abort'],
            os.listdir(self.abort_dir))

    def test_already_running_leaves_the_sidechannel_monitor_alone(self):
        # Nothing restarted and agent_state was not reset, so the
        # monitor's view is current and a restart would only drop a
        # working connection.
        domain = PowerOnDomain(create_errors=[ALREADY_RUNNING], state='on')
        self._mock_power_on(domain)

        self.inst.power_on()

        self.assertEqual([], os.listdir(self.abort_dir))

    def test_already_paused_is_refused(self):
        domain = PowerOnDomain(create_errors=[ALREADY_RUNNING], state='paused')
        self._mock_power_on(domain)
        self.inst.update_power_state('on')

        with testtools.ExpectedException(
                exceptions.InvalidLifecycleState, '.*unpause.*'):
            self.inst.power_on()

        # Refused outright: no retry, no autostart, no power state write.
        self.assertEqual(['create'], domain.calls)
        self.assertEqual('on', self.inst.power_state['power_state'])
        self.assertEqual([], self._event_extras('poweron'))

    def test_generic_start_error_undefines_before_retry(self):
        # The retry must define fresh XML naming the reallocated ports
        # rather than start the old domain again.
        domain = PowerOnDomain(create_errors=[_start_error('surprise')])
        self._mock_power_on(domain)

        self.inst.power_on()

        self.assertEqual(
            ['create', 'undefine', 'define', 'create', 'setAutostart'],
            domain.calls)
        self.mock_allocate_instance_ports.assert_called_once()

    @mock.patch('shakenfist.instance.os.makedirs')
    @mock.patch('shakenfist.instance.Instance._configure_block_devices')
    @mock.patch('shakenfist.instance.Instance.power_on',
                side_effect=exceptions.InstancePowerOnFailed('failure'))
    @mock.patch('shakenfist.instance.Instance._record_domain_xml')
    @mock.patch('shakenfist.instance.Instance.enqueue_delete_due_error')
    def test_create_whose_power_on_raises_still_error_deletes(
            self, mock_enqueue_delete, mock_record_xml, mock_power_on,
            mock_configure, mock_makedirs):
        self._mock_libvirt(None)

        self.inst.create()

        self.assertNotEqual(
            instance.Instance.STATE_CREATED, self.inst.state.value)
        mock_enqueue_delete.assert_called_once_with(
            'instance failed to power on')
        self.mock_add_event.assert_any_call(
            EVENT_TYPE_AUDIT, 'instance failed to power on')


class ClockedDomain(FakeDomain):
    """A domain which records the fake clock when libvirt is asked."""

    def __init__(self, clock, destroy_error=None, create_error=None,
                 **kwargs):
        super().__init__(**kwargs)
        self._clock = clock
        self._destroy_error = destroy_error
        self._create_error = create_error
        self.called_at = None

    def create(self):
        self.called_at = self._clock.time()
        if self._create_error:
            raise self._create_error

    def destroy(self):
        self.called_at = self._clock.time()
        if self._destroy_error:
            raise self._destroy_error

    def setAutostart(self, flag):
        pass


class InstancePowerEventTimestampsTestCase(InstanceLibvirtTestCase):
    """Power events bracket the libvirt call with node-clock timestamps.

    Issue 4214's CI test compares them with sf-resources'
    domains_enumerated_at, and an enumeration at or after
    libvirt_returned_at is only guaranteed to have seen the change if that
    timestamp really is taken after libvirt returned. These pin the order
    rather than the values.
    """

    def setUp(self):
        super().setUp()
        self.clock = mock.MagicMock()
        self.clock.time.side_effect = [float(t) for t in range(100, 200)]
        p = mock.patch('shakenfist.instance.time', self.clock)
        p.start()
        self.addCleanup(p.stop)

        p = mock.patch.object(instance.Instance, 'add_event')
        self.mock_add_event = p.start()
        self.addCleanup(p.stop)

    def _event_extra(self, message):
        extras = [c.kwargs.get('extra')
                  for c in self.mock_add_event.call_args_list
                  if c.args[1] == message]
        self.assertEqual(1, len(extras))
        return extras[0]

    def test_poweron_brackets_create(self):
        domain = ClockedDomain(self.clock)
        self._mock_libvirt(domain)
        self.assertTrue(self.inst._power_on_inner())

        extra = self._event_extra('poweron')
        self.assertLess(extra['libvirt_requested_at'], domain.called_at)
        self.assertGreater(extra['libvirt_returned_at'], domain.called_at)

    def test_poweron_of_running_domain_records_no_timestamps(self):
        # This call did not start the domain, so there is nothing for the
        # timestamps to bracket.
        domain = ClockedDomain(self.clock, create_error=ALREADY_RUNNING)
        self._mock_libvirt(domain)
        self.assertTrue(self.inst._power_on_inner())

        self.assertIsNone(self._event_extra('poweron'))

    def test_poweroff_brackets_destroy(self):
        domain = ClockedDomain(self.clock)
        self._mock_libvirt(domain)
        self.inst.power_off()

        extra = self._event_extra('poweroff')
        self.assertLess(extra['libvirt_requested_at'], domain.called_at)
        self.assertGreater(extra['libvirt_returned_at'], domain.called_at)

    def test_poweroff_of_stopped_domain_records_no_timestamps(self):
        # Delete powers an instance off more than once; only the call which
        # stopped the domain says when it went away.
        domain = ClockedDomain(self.clock, destroy_error=FakeLibvirtError(
            'Requested operation is not valid: domain is not running'))
        self._mock_libvirt(domain)
        self.inst.power_off()

        self.assertIsNone(self._event_extra('poweroff'))

    def test_poweroff_failure_records_no_timestamps(self):
        # destroy() raised but the domain stopped anyway, so a 'poweroff'
        # event is still written. A still running domain writes none,
        # and raises instead.
        domain = ClockedDomain(
            self.clock, active=False, destroy_error=FakeLibvirtError(
                'internal error: something else entirely'))
        self._mock_libvirt(domain)
        self.inst.power_off()

        self.assertIsNone(self._event_extra('poweroff'))


class AutostartDomain(FakeDomain):
    """A domain which records each setAutostart() flag, and can be told to
    raise on destroy(), on isActive() or on setAutostart() itself. Whether it
    is active is FakeDomain's active argument.
    """

    def __init__(self, destroy_error=None, autostart_error=None,
                 is_active_error=None, **kwargs):
        super().__init__(**kwargs)
        self._destroy_error = destroy_error
        self._autostart_error = autostart_error
        self._is_active_error = is_active_error
        self.autostart_calls = []

    def destroy(self):
        if self._destroy_error:
            raise self._destroy_error

    def isActive(self):
        if self._is_active_error:
            raise self._is_active_error
        return super().isActive()

    def setAutostart(self, flag):
        if self._autostart_error:
            raise self._autostart_error
        self.autostart_calls.append(flag)


class InstancePowerOffAutostartTestCase(InstanceLibvirtTestCase):
    """power_off() clears libvirt's autostart flag, so a powered off
    instance stays off across a hypervisor reboot. A failure to clear it is
    recorded as an event rather than raised, and the power state and
    'poweroff' event are still written either way.
    """

    def setUp(self):
        super().setUp()
        p = mock.patch.object(instance.Instance, 'add_event')
        self.mock_add_event = p.start()
        self.addCleanup(p.stop)

    def _event_messages(self):
        return [c.args[1] for c in self.mock_add_event.call_args_list]

    def test_power_off_clears_autostart(self):
        domain = AutostartDomain()
        self._mock_libvirt(domain)
        self.inst.power_off()
        self.assertEqual([0], domain.autostart_calls)

    def test_power_off_of_already_stopped_domain_clears_autostart(self):
        # destroy() can find the domain already stopped if power_off() is
        # called more than once, as delete does. The clear still happens.
        domain = AutostartDomain(destroy_error=FakeLibvirtError(
            'Requested operation is not valid: domain is not running'))
        self._mock_libvirt(domain)
        self.inst.power_off()
        self.assertEqual([0], domain.autostart_calls)

    def test_power_off_leaves_autostart_when_destroy_failed(self):
        # Any other destroy() error may leave the domain running, and a
        # running domain must keep its autostart flag: nothing sets it again.
        # The domain is still active here, so power_off() now raises.
        domain = AutostartDomain(destroy_error=FakeLibvirtError(
            'internal error: something else entirely'))
        self._mock_libvirt(domain)
        self.assertRaises(
            exceptions.InstancePowerOffFailed, self.inst.power_off)
        self.assertEqual([], domain.autostart_calls)

    def test_power_off_failed_on_running_domain_raises_and_records_state(self):
        # destroy() failed and the domain is still running. The
        # instance must not be recorded as off: its real state is recorded,
        # autostart and agent_state are left alone, a 'poweroff failed'
        # event carries the error, and the caller is told.
        domain = AutostartDomain(destroy_error=FakeLibvirtError(
            'internal error: something else entirely'))
        self._mock_libvirt(domain, power_state='on')
        self.inst.update_power_state('on')
        self.inst.agent_state = constants.AGENT_READY

        with self.assertRaises(exceptions.InstancePowerOffFailed) as ctx:
            self.inst.power_off()

        self.assertEqual(
            'internal error: something else entirely', str(ctx.exception))
        self.assertEqual('on', self.inst.power_state['power_state'])
        self.assertEqual([], domain.autostart_calls)
        self.assertEqual(constants.AGENT_READY, self.inst.agent_state.value)
        self.mock_add_event.assert_any_call(
            EVENT_TYPE_AUDIT, 'poweroff failed',
            extra={'message': 'internal error: something else entirely'})
        self.assertNotIn('poweroff', self._event_messages())

    def test_power_off_failed_records_the_domains_real_state(self):
        # The state recorded is what libvirt reports, not a guess of 'on'.
        domain = AutostartDomain(destroy_error=FakeLibvirtError(
            'internal error: something else entirely'))
        self._mock_libvirt(domain, power_state='paused')
        self.inst.update_power_state('on')

        self.assertRaises(
            exceptions.InstancePowerOffFailed, self.inst.power_off)
        self.assertEqual('paused', self.inst.power_state['power_state'])

    def test_power_off_failed_but_domain_stopped_records_off(self):
        # destroy() raised, but the domain is inactive anyway: the power off
        # took effect, so it is treated as stopped. Its event carries no
        # libvirt timing, since destroy() did not return.
        domain = AutostartDomain(
            active=False, destroy_error=FakeLibvirtError(
                'internal error: something else entirely'))
        self._mock_libvirt(domain)
        self.inst.update_power_state('on')

        self.inst.power_off()

        self.assertEqual('off', self.inst.power_state['power_state'])
        self.assertEqual([0], domain.autostart_calls)
        self.assertEqual(
            constants.AGENT_INSTANCE_OFF, self.inst.agent_state.value)
        self.mock_add_event.assert_any_call(
            EVENT_TYPE_AUDIT, 'poweroff', extra=None)
        self.assertNotIn('poweroff failed', self._event_messages())

    def test_power_off_failed_and_state_unreadable_writes_nothing(self):
        # destroy() failed and the domain's state cannot be read either, so
        # the outcome is unknowable: raise without writing a power state,
        # and leave the cleaner to settle it.
        domain = AutostartDomain(
            destroy_error=FakeLibvirtError(
                'internal error: something else entirely'),
            is_active_error=FakeLibvirtError('internal error: no connection'))
        self._mock_libvirt(domain)
        self.inst.update_power_state('on')
        self.inst.agent_state = constants.AGENT_READY

        with self.assertRaises(exceptions.InstancePowerOffFailed) as ctx:
            self.inst.power_off()

        self.assertEqual(
            'internal error: something else entirely', str(ctx.exception))
        self.assertEqual('on', self.inst.power_state['power_state'])
        self.assertEqual([], domain.autostart_calls)
        self.assertEqual(constants.AGENT_READY, self.inst.agent_state.value)
        messages = self._event_messages()
        self.assertNotIn('poweroff', messages)
        self.assertNotIn('poweroff failed', messages)

    def test_power_off_autostart_failure_is_recorded_not_raised(self):
        domain = AutostartDomain(autostart_error=FakeLibvirtError(
            'internal error: something else entirely'))
        self._mock_libvirt(domain)

        self.inst.power_off()

        self.assertEqual('off', self.inst.power_state['power_state'])
        messages = self._event_messages()
        self.assertIn('instance autostart configuration error', messages)
        self.assertIn('poweroff', messages)

    def test_power_off_failed_and_power_state_unreadable_writes_nothing(self):
        # As above, but the domain is active and it is reading its power
        # state which fails.
        domain = AutostartDomain(destroy_error=FakeLibvirtError(
            'internal error: something else entirely'))
        conn = FakeLibvirtConnection(domain)

        def extract_power_state(d):
            raise FakeLibvirtError('internal error: no connection')

        conn.extract_power_state = extract_power_state
        p = mock.patch(
            'shakenfist.instance.util_libvirt.LibvirtConnection',
            return_value=conn)
        p.start()
        self.addCleanup(p.stop)
        self.inst.update_power_state('on')

        self.assertRaises(
            exceptions.InstancePowerOffFailed, self.inst.power_off)
        self.assertEqual('on', self.inst.power_state['power_state'])
        self.assertEqual([], domain.autostart_calls)
        self.assertNotIn('poweroff failed', self._event_messages())

    def test_power_off_no_domain_calls_nothing(self):
        self._mock_libvirt(None)
        self.inst.power_off()
        self.mock_add_event.assert_not_called()

    def test_power_off_writes_the_power_state_before_the_agent_state(self):
        # That order is what lets the sidechannel monitor reconcile its
        # own writes against power_state without a lock. With agent_state
        # written first, a monitor which read power_state in between saw a
        # running instance and was free to write 'ready' after the power
        # off had finished (issue 4485).
        self._mock_libvirt(AutostartDomain())

        calls = mock.Mock()
        with mock.patch.object(instance.Instance, 'update_power_state',
                               calls.update_power_state), \
                mock.patch.object(instance.Instance, 'agent_state',
                                  new_callable=mock.PropertyMock) as agent:
            calls.attach_mock(agent, 'agent_state')
            self.inst.power_off()

        self.assertEqual(
            [mock.call.update_power_state('off'),
             mock.call.agent_state(constants.AGENT_INSTANCE_OFF)],
            calls.mock_calls)


class InstanceObservedAgentStateTestCase(InstanceLibvirtTestCase):
    """record_observed_agent_state() reconciles what the sidechannel
    monitor saw against the recorded power state.

    agent_state has writers in the power methods, the cleaner and the
    monitor with no lock between them, so a reply in flight as the vCPUs
    froze could land after pause() or power_off() and leave agent_state
    reading ready on a paused or powered off instance, which passes the
    readiness gates in external_api/instance.py (issue 4485).
    """

    def setUp(self):
        super().setUp()
        p = mock.patch.object(instance.Instance, 'add_event')
        self.mock_add_event = p.start()
        self.addCleanup(p.stop)

    def _recorded_agent_states(self):
        return [c.kwargs['extra']['value']
                for c in self.mock_add_event.call_args_list
                if c.kwargs.get('extra', {}).get('attribute') == 'agent_state']

    def test_a_running_instance_records_what_the_agent_said(self):
        self.inst.update_power_state('on')

        self.assertIs(
            True,
            self.inst.record_observed_agent_state(constants.AGENT_READY))
        self.assertEqual(constants.AGENT_READY, self.inst.agent_state.value)

    def test_an_instance_with_no_power_state_records_what_it_said(self):
        # A monitor can hand over a reading before anything has written a
        # power state. There is nothing to reconcile against, so the
        # agent's own view stands.
        self.assertIs(
            True,
            self.inst.record_observed_agent_state(constants.AGENT_READY))
        self.assertEqual(constants.AGENT_READY, self.inst.agent_state.value)

    def test_a_paused_instance_refuses_ready(self):
        self.inst.update_power_state('paused')
        self.inst.agent_state = constants.AGENT_INSTANCE_PAUSED
        self.mock_add_event.reset_mock()

        self.assertIs(
            False,
            self.inst.record_observed_agent_state(constants.AGENT_READY))
        self.assertEqual(
            constants.AGENT_INSTANCE_PAUSED, self.inst.agent_state.value)

        # Not even briefly: the power state is read before the write as
        # well as after it, so an already paused instance never has a
        # reading of ready written and then replaced.
        self.assertEqual([], self._recorded_agent_states())

    def test_a_powered_off_instance_refuses_ready(self):
        self.inst.update_power_state('off')
        self.inst.agent_state = constants.AGENT_READY

        self.assertIs(
            False,
            self.inst.record_observed_agent_state(constants.AGENT_READY))
        self.assertEqual(
            constants.AGENT_INSTANCE_OFF, self.inst.agent_state.value)

    def test_a_paused_instance_still_records_the_paused_value(self):
        # The monitor's constructor hands over "no contact" on a paused
        # instance, which must not replace "instance paused" -- but
        # agreeing with the power state is always recordable.
        self.inst.update_power_state('paused')

        self.assertIs(
            False,
            self.inst.record_observed_agent_state(
                constants.AGENT_NEVER_TALKED))
        self.assertEqual(
            constants.AGENT_INSTANCE_PAUSED, self.inst.agent_state.value)

        self.assertIs(
            True,
            self.inst.record_observed_agent_state(
                constants.AGENT_INSTANCE_PAUSED))

    def test_a_pause_landing_during_the_write_is_corrected(self):
        # The interleaving the issue describes: the power state still read
        # as running when this started, and pause() wrote both its values
        # while the agent's reading was being written. The power state read
        # after the write is what catches it.
        with mock.patch.object(
                instance.Instance, 'power_state',
                new_callable=mock.PropertyMock,
                side_effect=[{'power_state': 'on'},
                             {'power_state': 'paused'}]):
            self.assertIs(
                False,
                self.inst.record_observed_agent_state(constants.AGENT_READY))

        self.assertEqual(
            constants.AGENT_INSTANCE_PAUSED, self.inst.agent_state.value)


class InstancePauseUnpauseTestCase(InstanceLibvirtTestCase):
    """pause() and unpause() judge success by the domain's own state,
    following the inactive-domain pattern reboot() uses (issue 3630):

    * No domain, or an inactive one, raises InvalidLifecycleState (409),
      including the race where the domain stops between the isActive()
      check and the suspend()/resume() call.
    * Already being in the target state succeeds without calling libvirt
      again, so pausing or unpausing twice both answer 200.
    * A domain that never reaches the target state still raises
      InvalidLifecycleState after three attempts.
    """

    def setUp(self):
        super().setUp()
        p = mock.patch('shakenfist.instance.time.sleep')
        self.mock_sleep = p.start()
        self.addCleanup(p.stop)

    def _monitor_abort_path(self):
        return os.path.join(
            self.abort_dir, f'sidechannel-{self.inst.uuid}.abort')

    def test_pause_no_domain_raises(self):
        self._mock_libvirt(None)
        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.pause()

    def test_unpause_no_domain_raises(self):
        self._mock_libvirt(None)
        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.unpause()

    def test_pause_inactive_domain_raises(self):
        domain = FakeDomain(active=False)
        self._mock_libvirt(domain, power_state='off')
        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.pause()
        # Refused outright: the inactive domain must never be asked to
        # suspend.
        self.assertEqual(0, domain.suspend_calls)

    def test_unpause_inactive_domain_raises(self):
        domain = FakeDomain(active=False)
        self._mock_libvirt(domain, power_state='off')
        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.unpause()
        self.assertEqual(0, domain.resume_calls)

    def test_pause_domain_stops_after_check_raises(self):
        # The domain can shut off between the isActive() check and the
        # suspend() attempt.
        domain = FakeDomain(error=FakeLibvirtError(
            'Requested operation is not valid: domain is not running'))
        self._mock_libvirt(domain, power_state='on')
        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.pause()

    def test_unpause_domain_stops_after_check_raises(self):
        domain = FakeDomain(error=FakeLibvirtError(
            'Requested operation is not valid: domain is not running'))
        self._mock_libvirt(domain, power_state='paused')
        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.unpause()

    def test_pause_twice_succeeds_without_a_second_suspend(self):
        domain = FakeDomain()
        self._mock_libvirt(domain, power_state='paused')
        self.inst.agent_state = constants.AGENT_READY

        self.inst.pause()

        self.assertEqual(0, domain.suspend_calls)
        self.assertEqual('paused', self.inst.power_state['power_state'])
        self.assertEqual(
            constants.AGENT_INSTANCE_PAUSED, self.inst.agent_state.value)

    def test_unpause_of_running_domain_succeeds_without_resume(self):
        domain = FakeDomain()
        self._mock_libvirt(domain, power_state='on')
        self.inst.agent_state = constants.AGENT_READY

        self.inst.unpause()

        self.assertEqual(0, domain.resume_calls)
        self.assertEqual('on', self.inst.power_state['power_state'])
        # Resetting agent_state here would strand a connected agent, since
        # sidechannel only rewrites it when its own cached view changes.
        self.assertEqual(constants.AGENT_READY, self.inst.agent_state.value)

    def test_pause_when_stored_value_already_paused_still_succeeds(self):
        # The cleaner may have already written 'paused'. Judging success by
        # whether update_power_state() changed anything would treat this
        # as "the operation did not take effect" and raise.
        domain = FakeDomain()
        self._mock_libvirt(domain, power_state='paused')
        self.inst.update_power_state('paused')

        self.inst.pause()

        self.assertEqual(0, domain.suspend_calls)
        self.assertEqual('paused', self.inst.power_state['power_state'])

    def _mock_libvirt_transition(self, domain, counter, before, after):
        # The domain reports `before` until the libvirt call has happened at
        # least once (tracked by `counter`, a FakeDomain attribute name),
        # then `after`. This is what a real suspend()/resume() does: the
        # state read before the call is the old one.
        conn = FakeLibvirtConnection(domain)
        conn.extract_power_state = (
            lambda d: after if getattr(domain, counter) else before)
        p = mock.patch(
            'shakenfist.instance.util_libvirt.LibvirtConnection',
            return_value=conn)
        p.start()
        self.addCleanup(p.stop)

    def test_pause_success(self):
        domain = FakeDomain()
        self._mock_libvirt_transition(
            domain, 'suspend_calls', before='on', after='paused')
        self.inst.update_power_state('on')

        self.inst.pause()

        self.assertEqual(1, domain.suspend_calls)
        self.assertEqual('paused', self.inst.power_state['power_state'])
        self.assertEqual(
            constants.AGENT_INSTANCE_PAUSED, self.inst.agent_state.value)

    def test_unpause_success(self):
        domain = FakeDomain()
        self._mock_libvirt_transition(
            domain, 'resume_calls', before='paused', after='on')
        self.inst.update_power_state('paused')
        self.inst.agent_state = constants.AGENT_INSTANCE_PAUSED

        self.inst.unpause()

        self.assertEqual(1, domain.resume_calls)
        self.assertEqual('on', self.inst.power_state['power_state'])
        self.assertEqual(
            constants.AGENT_NEVER_TALKED, self.inst.agent_state.value)

    def _unpause_a_paused_domain(self):
        domain = FakeDomain()
        self._mock_libvirt_transition(
            domain, 'resume_calls', before='paused', after='on')
        self.inst.update_power_state('paused')
        self.inst.agent_state = constants.AGENT_INSTANCE_PAUSED
        self.inst.unpause()
        return domain

    def test_unpause_restarts_the_sidechannel_monitor(self):
        # The monitor caches the agent's state and only writes it when
        # that cache changes, so after a short pause it would never
        # correct the "no contact" written above. Its abort file has the
        # sidechannel daemon replace it with one which re-handshakes.
        self._unpause_a_paused_domain()
        self.assertTrue(os.path.exists(self._monitor_abort_path()))

        # The monitor's file only: the executor's is its own, and an
        # in-flight agent operation is left to its budgets.
        self.assertEqual(
            [f'sidechannel-{self.inst.uuid}.abort'],
            os.listdir(self.abort_dir))

    def test_unpause_of_running_domain_leaves_the_monitor_alone(self):
        # Nothing was frozen, so the monitor's view is current and a
        # restart would only drop a working connection.
        domain = FakeDomain()
        self._mock_libvirt(domain, power_state='on')

        self.inst.unpause()

        self.assertEqual([], os.listdir(self.abort_dir))

    def test_unpause_survives_a_failed_monitor_restart_request(self):
        # The guest is running whether or not the sidechannel daemon
        # could be told, and the monitor's reply gap check is the
        # backstop, so a failure to write is logged rather than raised.
        with mock.patch.object(daemon, 'set_abort_path',
                               side_effect=PermissionError('denied')) as sap:
            domain = self._unpause_a_paused_domain()

        sap.assert_called_once()
        self.assertEqual(1, domain.resume_calls)
        self.assertEqual('on', self.inst.power_state['power_state'])
        self.assertEqual(
            constants.AGENT_NEVER_TALKED, self.inst.agent_state.value)

    def test_unpause_without_a_run_directory_does_not_try(self):
        # A node with no /run/sf has no sidechannel daemon to tell.
        missing = os.path.join(self.abort_dir, 'missing')
        with mock.patch.object(daemon, 'ABORT_PATH_DIR', missing), \
                mock.patch.object(daemon, 'set_abort_path') as sap:
            self._unpause_a_paused_domain()

        sap.assert_not_called()
        self.assertEqual('on', self.inst.power_state['power_state'])

    def test_pause_succeeds_despite_db_race_with_cleaner(self):
        # The cleaner can write 'paused' to the database while the domain
        # itself is still 'on', just before this pause() call starts. The
        # domain is really paused by this call's own suspend(), but
        # update_power_state() sees no change from the database's point of
        # view and would report "nothing happened".
        domain = FakeDomain()
        self._mock_libvirt_transition(
            domain, 'suspend_calls', before='on', after='paused')
        self.inst.update_power_state('paused')

        self.inst.pause()

        self.assertEqual(1, domain.suspend_calls)
        self.assertEqual('paused', self.inst.power_state['power_state'])

    def test_unpause_succeeds_despite_db_race_with_cleaner(self):
        domain = FakeDomain()
        self._mock_libvirt_transition(
            domain, 'resume_calls', before='paused', after='on')
        self.inst.update_power_state('on')

        self.inst.unpause()

        self.assertEqual(1, domain.resume_calls)
        self.assertEqual('on', self.inst.power_state['power_state'])

    def test_pause_never_reaching_target_raises_after_three_attempts(self):
        # The domain stays active and reports 'on' forever, so the loop
        # never sees 'paused'.
        domain = FakeDomain()
        self._mock_libvirt(domain, power_state='on')

        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.pause()

        self.assertEqual(3, domain.suspend_calls)

    def test_unpause_never_reaching_target_raises_after_three_attempts(self):
        domain = FakeDomain()
        self._mock_libvirt(domain, power_state='paused')

        with testtools.ExpectedException(exceptions.InvalidLifecycleState):
            self.inst.unpause()

        self.assertEqual(3, domain.resume_calls)

    def _mock_libvirt_states(self, domain, states):
        # The domain reports each of states in turn, then the last one for
        # good.
        remaining = list(states)
        conn = FakeLibvirtConnection(domain)
        conn.extract_power_state = (
            lambda d: remaining.pop(0) if len(remaining) > 1 else remaining[0])
        p = mock.patch(
            'shakenfist.instance.util_libvirt.LibvirtConnection',
            return_value=conn)
        p.start()
        self.addCleanup(p.stop)

    def test_unpause_retry_finding_the_domain_running_succeeds(self):
        # The first resume() landed after the loop read the domain as
        # still paused, so the retry's resume() is refused because the
        # domain is already running. That is the target, not a failure.
        domain = ResumeDomain(resume_errors=[None, ALREADY_RUNNING])
        self._mock_libvirt_states(domain, ['paused', 'paused', 'on'])
        self.inst.update_power_state('paused')
        self.inst.agent_state = constants.AGENT_INSTANCE_PAUSED

        self.inst.unpause()

        self.assertEqual(2, domain.resume_attempts)
        self.assertEqual('on', self.inst.power_state['power_state'])
        self.assertEqual(
            constants.AGENT_NEVER_TALKED, self.inst.agent_state.value)
        self.assertTrue(os.path.exists(self._monitor_abort_path()))

    def test_unpause_first_resume_finding_the_domain_running_succeeds(self):
        # Something else resumed the domain between the state read and
        # this resume().
        domain = ResumeDomain(resume_errors=[ALREADY_RUNNING])
        self._mock_libvirt_states(domain, ['paused', 'on'])
        self.inst.update_power_state('paused')
        self.inst.agent_state = constants.AGENT_INSTANCE_PAUSED

        self.inst.unpause()

        self.assertEqual(1, domain.resume_attempts)
        self.assertEqual('on', self.inst.power_state['power_state'])
        self.assertEqual(
            constants.AGENT_NEVER_TALKED, self.inst.agent_state.value)
        self.assertTrue(os.path.exists(self._monitor_abort_path()))

    def test_unpause_other_resume_error_still_raises(self):
        # Only "already running" is the target reached.
        domain = ResumeDomain(resume_errors=[
            None, FakeLibvirtError('internal error: something else')])
        self._mock_libvirt_states(domain, ['paused', 'paused', 'on'])
        self.inst.update_power_state('paused')

        with testtools.ExpectedException(
                FakeLibvirtError, '.*something else.*'):
            self.inst.unpause()

        self.assertEqual('paused', self.inst.power_state['power_state'])

    def test_the_guard_names_the_operation_it_refused(self):
        # reboot(), pause() and unpause() share one active domain guard, so
        # the operation in its refusal comes from the caller. A guard which
        # named one of them would answer a misleading 409 for the others.
        self._mock_libvirt(FakeDomain(active=False), power_state='off')

        for operation, call in [('reboot', self.inst.reboot),
                                ('pause', self.inst.pause),
                                ('unpause', self.inst.unpause)]:
            with testtools.ExpectedException(
                    exceptions.InvalidLifecycleState,
                    f'you cannot {operation} a powered off instance'):
                call()

    def test_a_domain_which_stops_mid_call_names_the_operation(self):
        # The same message where the domain stops between the guard and the
        # libvirt call, which the retry helper raises rather than the guard.
        for operation, call, state in [
                ('pause', self.inst.pause, 'on'),
                ('unpause', self.inst.unpause, 'paused')]:
            domain = FakeDomain(error=FakeLibvirtError(
                'Requested operation is not valid: domain is not running'))
            self._mock_libvirt(domain, power_state=state)
            with testtools.ExpectedException(
                    exceptions.InvalidLifecycleState,
                    f'you cannot {operation} a powered off instance'):
                call()

    def test_pause_events_name_each_attempt_and_the_failure(self):
        # The events are built from the operation's name, so a shared retry
        # helper must not leave a pause recorded as an unpause.
        self._mock_libvirt(FakeDomain(), power_state='on')

        with mock.patch.object(self.inst, 'add_event') as add_event:
            with testtools.ExpectedException(exceptions.InvalidLifecycleState):
                self.inst.pause()

        self.assertEqual(
            ['pause', 'pause', 'pause', 'pause failed'],
            [c.args[1] for c in add_event.call_args_list])
        self.assertEqual(
            [1, 2, 3],
            [c.kwargs['extra']['attempt'] for c in add_event.call_args_list
             if c.args[1] == 'pause'])

    def test_unpause_events_name_each_attempt_and_the_failure(self):
        self._mock_libvirt(FakeDomain(), power_state='paused')

        with mock.patch.object(self.inst, 'add_event') as add_event:
            with testtools.ExpectedException(exceptions.InvalidLifecycleState):
                self.inst.unpause()

        self.assertEqual(
            ['unpause', 'unpause', 'unpause', 'unpause failed'],
            [c.args[1] for c in add_event.call_args_list])

    def test_pause_does_not_treat_already_running_as_success(self):
        # "Already running" is the state unpause() wanted, and only unpause()
        # recognises it. Tolerating it for every operation on the shared
        # retry would answer success for a pause which did not happen.
        domain = FakeDomain(error=ALREADY_RUNNING)
        self._mock_libvirt(domain, power_state='on')

        with testtools.ExpectedException(
                FakeLibvirtError, '.*domain is already running'):
            self.inst.pause()

    def test_pause_writes_the_power_state_before_the_agent_state(self):
        # Same ordering requirement as power_off(): with agent_state first,
        # a sidechannel monitor which read power_state in between saw a
        # running instance and was free to write 'ready' over the pause.
        self._mock_libvirt_transition(
            FakeDomain(), 'suspend_calls', before='on', after='paused')

        calls = mock.Mock()
        with mock.patch.object(instance.Instance, 'update_power_state',
                               calls.update_power_state), \
                mock.patch.object(instance.Instance, 'agent_state',
                                  new_callable=mock.PropertyMock) as agent:
            calls.attach_mock(agent, 'agent_state')
            self.inst.pause()

        self.assertEqual(
            [mock.call.update_power_state('paused'),
             mock.call.agent_state(constants.AGENT_INSTANCE_PAUSED)],
            calls.mock_calls)


class ResumeDomain(FakeDomain):
    """A domain whose resume() raises each of resume_errors in turn, a None
    entry meaning that attempt succeeds."""

    def __init__(self, resume_errors, **kwargs):
        super().__init__(**kwargs)
        self._resume_errors = list(resume_errors)
        self.resume_attempts = 0

    def resume(self):
        self.resume_attempts += 1
        error = self._resume_errors.pop(0) if self._resume_errors else None
        if error:
            raise error
        self.resume_calls += 1


class InstanceDomainXMLEscapingTestCase(base.ShakenFistTestCase):
    """A caller-supplied model value must stay data in the domain XML.

    Issue 4242: network[].model and video.model reach the domain XML
    from the request body, and the schema pattern which refuses an XML
    metacharacter in them is rolled back by API_VALIDATION_MODE=warn
    and off. So the render sites escape, and that escaping is what
    these tests pin -- with payloads which are *well-formed* if the
    escaping is lost, because a payload the XML validator would catch
    tests the validator, not the escape. Each payload closes the quoted
    attribute and writes a <serial> device, an element the template
    never emits, so 'the injection ran' and 'the injection stayed data'
    are one findall apart.
    """

    # For the template's single-quoted attributes: closes type='...',
    # adds a device, and reopens a model so the render is well-formed
    # without the escape.
    HOSTILE_NET_MODEL = "virtio'/><serial type='pty'/><model type='e1000"
    HOSTILE_VIDEO_MODEL = "qxl'/><serial type='pty'/><model type='vga"

    # For hot_plug_interface()'s double-quoted f-string.
    HOSTILE_HOTPLUG_MODEL = 'virtio"/><serial type="pty"/><model type="e1000'

    def setUp(self):
        super().setUp()
        storage_path = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, storage_path, ignore_errors=True)
        shutil.copyfile(
            os.path.abspath(os.path.join(
                os.path.dirname(__file__), '..', 'deploy', 'collection',
                'roles', 'hypervisor', 'files', 'libvirt.tmpl')),
            os.path.join(storage_path, 'libvirt.tmpl'))

        fake_config = SFConfig(
            STORAGE_PATH=storage_path,
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )
        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', self.instance_uuid)
        self.inst = instance.Instance.from_db(self.instance_uuid)

        self.ni = mock.MagicMock()
        self.ni.macaddr = '02:00:00:aa:bb:cc'
        self.fake_net = mock.MagicMock()
        self.fake_net.subst_dict.return_value = {'vx_bridge': 'br-vxlan-1'}

    def test_xml_attribute_escape(self):
        self.assertEqual(
            '&lt;a&gt;&amp;&apos;&quot;',
            instance._xml_attribute_escape('<a>&\'"'))
        # Stringified first, so the values jinja used to stringify keep
        # rendering identically: a legacy null model as 'None', a video
        # memory as its digits.
        self.assertEqual('None', instance._xml_attribute_escape(None))
        self.assertEqual('16384', instance._xml_attribute_escape(16384))

    def test_create_domain_xml_uses_the_installed_ovmf(self):
        # Issue 4329: the loader and NVRAM template were hard-coded to the
        # 2 MB images, which Debian 13 and Ubuntu 24.04 do not ship. Render
        # a UEFI domain against a 4 MB only firmware directory and check
        # the XML names what is actually there.
        ovmf_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, ovmf_dir, ignore_errors=True)
        for name, size in (('OVMF_CODE_4M.fd', 3653632),
                           ('OVMF_VARS_4M.fd', 540672)):
            with open(os.path.join(ovmf_dir, name), 'wb') as f:
                f.truncate(size)

        self.ni.model = 'virtio'
        pm = mock.PropertyMock
        patches = [
            mock.patch('shakenfist.instance.OVMF_DIR', ovmf_dir),
            mock.patch.object(instance.Instance, 'uefi', new_callable=pm,
                              return_value=True),
            mock.patch.object(instance.Instance, 'secure_boot',
                              new_callable=pm, return_value=False),
            mock.patch.object(instance.Instance, 'nvram_template',
                              new_callable=pm, return_value=None),
            mock.patch.object(instance.Instance, 'interfaces',
                              new_callable=pm, return_value=[self.ni]),
            mock.patch.object(instance.Instance, 'block_devices',
                              new_callable=pm,
                              return_value={'devices': [],
                                            'extracommands': []}),
            mock.patch.object(instance.Instance, 'ports', new_callable=pm,
                              return_value={'console_port': 30000,
                                            'vdi_port': 30001}),
            mock.patch.object(instance.Instance, 'video', new_callable=pm,
                              return_value={'model': 'qxl',
                                            'memory': 16384, 'vdi': 'vnc'}),
            mock.patch('shakenfist.instance.network.Network.from_db',
                       return_value=self.fake_net),
            mock.patch.object(instance.Instance, 'add_event'),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        root = ET.fromstring(self.inst._create_domain_xml())
        self.assertEqual(os.path.join(ovmf_dir, 'OVMF_CODE_4M.fd'),
                         root.find('./os/loader').text)
        self.assertEqual(os.path.join(ovmf_dir, 'OVMF_VARS_4M.fd'),
                         root.find('./os/nvram').get('template'))

    def test_create_domain_xml_keeps_hostile_models_inert(self):
        self.ni.model = self.HOSTILE_NET_MODEL
        pm = mock.PropertyMock
        patches = [
            mock.patch.object(instance.Instance, 'interfaces',
                              new_callable=pm, return_value=[self.ni]),
            mock.patch.object(instance.Instance, 'block_devices',
                              new_callable=pm,
                              return_value={'devices': [],
                                            'extracommands': []}),
            mock.patch.object(instance.Instance, 'ports', new_callable=pm,
                              return_value={'console_port': 30000,
                                            'vdi_port': 30001}),
            mock.patch.object(instance.Instance, 'video', new_callable=pm,
                              return_value={'model': self.HOSTILE_VIDEO_MODEL,
                                            'memory': 16384, 'vdi': 'vnc'}),
            mock.patch('shakenfist.instance.network.Network.from_db',
                       return_value=self.fake_net),
            mock.patch.object(instance.Instance, 'add_event'),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        xml = self.inst._create_domain_xml()

        root = ET.fromstring(xml)
        self.assertEqual(
            [], root.findall('.//serial'),
            'a hostile model value added a device to the domain')

        interfaces = root.findall('./devices/interface')
        self.assertEqual(1, len(interfaces))
        self.assertEqual(
            [self.HOSTILE_NET_MODEL],
            [m.get('type') for m in interfaces[0].findall('model')],
            'the interface model did not round-trip as data')

        videos = root.findall('./devices/video')
        self.assertEqual(1, len(videos))
        self.assertEqual(
            [self.HOSTILE_VIDEO_MODEL],
            [m.get('type') for m in videos[0].findall('model')],
            'the video model did not round-trip as data')

    def test_hot_plug_interface_keeps_a_hostile_model_inert(self):
        self.ni.model = self.HOSTILE_HOTPLUG_MODEL
        domain = FakeDomain()
        lc = mock.patch(
            'shakenfist.instance.util_libvirt.LibvirtConnection',
            return_value=FakeLibvirtConnection(domain))
        lc.start()
        self.addCleanup(lc.stop)

        with mock.patch('shakenfist.instance.add_event_multi'), \
                mock.patch.object(instance.Instance, '_record_domain_xml'):
            self.inst.hot_plug_interface(self.fake_net, self.ni)

        root = ET.fromstring(domain.attached_xml)
        self.assertEqual('interface', root.tag)
        self.assertEqual(
            [], root.findall('.//serial'),
            'a hostile model value added a device to the hotplug fragment')
        self.assertEqual(
            [self.HOSTILE_HOTPLUG_MODEL],
            [m.get('type') for m in root.findall('model')],
            'the hotplugged model did not round-trip as data')


class InstanceScsiControllerTestCase(base.ShakenFistTestCase):
    """A UEFI domain with a SCSI disk declares a controller OVMF can boot from.

    Issue 4579: the domain template named no SCSI controller, so libvirt
    added its default, which on x86 is LSI Logic. OVMF has no driver for
    that, so a UEFI guest found no block device, tried the network, and
    dropped to the EFI shell. These tests render through
    _create_domain_xml() rather than the template alone, because the
    defect is as easy to reintroduce by not passing the model as it is by
    losing the element.
    """

    def setUp(self):
        super().setUp()
        storage_path = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, storage_path, ignore_errors=True)
        shutil.copyfile(
            os.path.abspath(os.path.join(
                os.path.dirname(__file__), '..', 'deploy', 'collection',
                'roles', 'hypervisor', 'files', 'libvirt.tmpl')),
            os.path.join(storage_path, 'libvirt.tmpl'))

        fake_config = SFConfig(
            STORAGE_PATH=storage_path,
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )
        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', self.instance_uuid)
        self.inst = instance.Instance.from_db(self.instance_uuid)

        # A firmware directory with only the 4 MB pair installed, as Debian 13
        # ships, so the UEFI renders find something.
        ovmf_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, ovmf_dir, ignore_errors=True)
        for name, size in (('OVMF_CODE_4M.fd', 3653632),
                           ('OVMF_VARS_4M.fd', 540672)):
            with open(os.path.join(ovmf_dir, name), 'wb') as f:
                f.truncate(size)
        self.ovmf = mock.patch('shakenfist.instance.OVMF_DIR', ovmf_dir)
        self.ovmf.start()
        self.addCleanup(self.ovmf.stop)

    def _scsi_controllers(self, uefi, bus):
        device = 'sda' if bus == 'scsi' else 'vda'
        pm = mock.PropertyMock
        patches = [
            mock.patch.object(instance.Instance, 'uefi', new_callable=pm,
                              return_value=uefi),
            mock.patch.object(instance.Instance, 'secure_boot',
                              new_callable=pm, return_value=False),
            mock.patch.object(instance.Instance, 'nvram_template',
                              new_callable=pm, return_value=None),
            mock.patch.object(instance.Instance, 'interfaces',
                              new_callable=pm, return_value=[]),
            mock.patch.object(instance.Instance, 'block_devices',
                              new_callable=pm,
                              return_value={
                                  'devices': [{
                                      'type': 'qcow2',
                                      'present_as': 'disk',
                                      'source_type': 'file',
                                      'source': '',
                                      'backing': '',
                                      'cache_mode': 'none',
                                      'device': device,
                                      'bus': bus,
                                  }],
                                  'extracommands': []}),
            mock.patch.object(instance.Instance, 'ports', new_callable=pm,
                              return_value={'console_port': 30000,
                                            'vdi_port': 30001}),
            mock.patch.object(instance.Instance, 'video', new_callable=pm,
                              return_value={'model': 'qxl',
                                            'memory': 16384, 'vdi': 'vnc'}),
            mock.patch.object(instance.Instance, 'add_event'),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        root = ET.fromstring(self.inst._create_domain_xml())
        return [c for c in root.findall('./devices/controller')
                if c.get('type') == 'scsi']

    def test_uefi_scsi_disk_gets_a_virtio_scsi_controller(self):
        controllers = self._scsi_controllers(True, 'scsi')
        self.assertEqual(
            1, len(controllers),
            'a UEFI domain with a SCSI disk declared no SCSI controller, so '
            'libvirt will add an LSI Logic one which OVMF cannot boot from')
        self.assertEqual('virtio-scsi', controllers[0].get('model'))

    def test_bios_scsi_disk_keeps_the_libvirt_default(self):
        self.assertEqual(
            [], self._scsi_controllers(False, 'scsi'),
            'a BIOS domain with a SCSI disk no longer gets libvirt default '
            'controller, which moves existing guests off the LSI Logic bus '
            'they boot from today')

    def test_uefi_without_a_scsi_disk_gets_no_scsi_controller(self):
        self.assertEqual([], self._scsi_controllers(True, 'virtio'))

    def test_get_scsi_controller_model(self):
        scsi = {'bus': 'scsi'}
        virtio = {'bus': 'virtio'}

        self.assertEqual(
            'virtio-scsi',
            instance._get_scsi_controller_model([virtio, scsi], True))
        self.assertIsNone(
            instance._get_scsi_controller_model([virtio, scsi], False))
        self.assertIsNone(
            instance._get_scsi_controller_model([virtio], True))

        # An instance whose block devices have not been initialized yet, and
        # a disk with no bus at all, must not raise here. The template is
        # rendered on every power on, not only at create time.
        self.assertIsNone(instance._get_scsi_controller_model(None, True))
        self.assertIsNone(instance._get_scsi_controller_model([{}], True))


class InstancesTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.mock_mariadb.create_instance(
            name='cirros', uuid='373a165e-9720-4e14-bd0e-9612de79ff15',
            namespace='gerkin', set_state=instance.Instance.STATE_DELETED,
            place_on_node='node1')
        self.mock_mariadb.create_instance(
            name='cirros', uuid='b078cb4e-857c-4f04-b011-751742ef5817',
            namespace='namespace', set_state=instance.Instance.STATE_CREATED,
            place_on_node='node1')
        self.mock_mariadb.create_instance(
            name='cirros', uuid='a7c5ecec-c3a9-4774-ad1b-249d9e90e806',
            namespace='namespace', set_state=instance.Instance.STATE_DELETED,
            place_on_node='node1')

    def test_base_iteration(self):
        uuids = []
        for i in instance.all_instances():
            uuids.append(str(i.uuid))

        self.assertEqual(3, len(uuids))
        self.assertTrue('373a165e-9720-4e14-bd0e-9612de79ff15' in uuids)
        self.assertTrue('b078cb4e-857c-4f04-b011-751742ef5817' in uuids)
        self.assertTrue('a7c5ecec-c3a9-4774-ad1b-249d9e90e806' in uuids)

    def test_placement_filter_all(self):
        uuids = []
        for i in instance.Instances([partial(instance.placement_filter, 'node1')]):
            uuids.append(str(i.uuid))

        self.assertEqual(3, len(uuids))
        self.assertTrue('373a165e-9720-4e14-bd0e-9612de79ff15' in uuids)
        self.assertTrue('b078cb4e-857c-4f04-b011-751742ef5817' in uuids)
        self.assertTrue('a7c5ecec-c3a9-4774-ad1b-249d9e90e806' in uuids)

    def test_placement_filter_none(self):
        uuids = []
        for i in instance.Instances([partial(instance.placement_filter, 'node2')]):
            uuids.append(str(i.uuid))

        self.assertEqual([], uuids)

    def test_namespace_filter(self):
        uuids = []
        for i in instance.Instances([partial(baseobject.namespace_filter, 'gerkin')]):
            uuids.append(str(i.uuid))

        self.assertEqual(['373a165e-9720-4e14-bd0e-9612de79ff15'], uuids)


class AgentOperationQueueTestCase(base.ShakenFistTestCase):
    """Regression tests for the crash-safe agent operation dispatch queue.

    agent_operation_next() must never lose an operation: a queued head is
    returned but left on the queue, an executing head is left on the
    queue for the sidechannel daemon's reaper to resolve (the entry is
    only retired once the operation reaches a terminal state), and
    terminal or invalid heads must not wedge the queue.
    """

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', self.instance_uuid)
        self.inst = instance.Instance.from_db(self.instance_uuid)

    def _make_agentop(self, state=None, deadline=None):
        op = AgentOperation.new(
            str(uuid.uuid4()), 'unittest', self.instance_uuid,
            [{'command': 'execute', 'commandline': 'true'}],
            deadline=deadline)
        if state:
            op.state = state
        self.inst.agent_operation_enqueue(op.uuid)
        return op

    def _queue(self):
        return self.inst.agent_operations.get('queue', [])

    def test_next_empty_queue(self):
        self.assertIsNone(self.inst.agent_operation_next())

    def test_next_returns_queued_head_without_popping(self):
        op1 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op2 = self._make_agentop(state=AgentOperation.STATE_QUEUED)

        # The head is returned, but stays at the head of the queue: if the
        # dispatcher dies before delivering it, a later call must be able to
        # return it again.
        self.assertEqual(
            str(op1.uuid), str(self.inst.agent_operation_next().uuid))
        self.assertEqual([str(op1.uuid), str(op2.uuid)], self._queue())
        self.assertEqual(
            str(op1.uuid), str(self.inst.agent_operation_next().uuid))

    def test_next_retires_finished_head(self):
        op1 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op2 = self._make_agentop(state=AgentOperation.STATE_QUEUED)

        # Once the head has reached a terminal state it is lazily popped
        # and the next operation dispatched.
        op1.state = AgentOperation.STATE_EXECUTING
        op1.state = AgentOperation.STATE_COMPLETE

        self.assertEqual(
            str(op2.uuid), str(self.inst.agent_operation_next().uuid))
        self.assertEqual([str(op2.uuid)], self._queue())

    def test_next_retires_errored_head(self):
        op1 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op2 = self._make_agentop(state=AgentOperation.STATE_QUEUED)

        # An errored head must not block the queue forever.
        op1.state = baseobject.DatabaseBackedObject.STATE_ERROR

        self.assertEqual(
            str(op2.uuid), str(self.inst.agent_operation_next().uuid))
        self.assertEqual([str(op2.uuid)], self._queue())

    def test_next_waits_for_initial_head(self):
        op1 = self._make_agentop()
        op2 = self._make_agentop(state=AgentOperation.STATE_QUEUED)

        # The head is still being enqueued by the API (state initial), so
        # nothing is dispatchable yet -- order is preserved.
        self.assertIsNone(self.inst.agent_operation_next())
        self.assertEqual([str(op1.uuid), str(op2.uuid)], self._queue())

        # Once the API finishes, the head dispatches.
        op1.state = AgentOperation.STATE_QUEUED
        self.assertEqual(
            str(op1.uuid), str(self.inst.agent_operation_next().uuid))

    def test_next_retires_invalid_head(self):
        self.inst.agent_operation_enqueue(str(uuid.uuid4()))
        op2 = self._make_agentop(state=AgentOperation.STATE_QUEUED)

        # A queue entry with no backing operation is retired, not returned.
        self.assertEqual(
            str(op2.uuid), str(self.inst.agent_operation_next().uuid))
        self.assertEqual([str(op2.uuid)], self._queue())

    def test_next_expires_a_queued_head_past_its_deadline(self):
        # A caller who has already given up must not be allowed to
        # occupy the instance's single executor slot. The expired head
        # is retired and the next entry considered in the same pass.
        op1 = self._make_agentop(
            state=AgentOperation.STATE_QUEUED, deadline=1.0)
        op2 = self._make_agentop(state=AgentOperation.STATE_QUEUED)

        self.assertEqual(
            str(op2.uuid), str(self.inst.agent_operation_next().uuid))
        self.assertEqual([str(op2.uuid)], self._queue())
        self.assertEqual(AgentOperation.STATE_EXPIRED, op1.state.value)
        self.assertEqual(
            'the operation deadline passed while queued', op1.state.message)
        self.assertEqual(
            AgentOperation.EXPIRY_REASON_DEADLINE, op1.expiry_reason)

    def test_next_expires_consecutive_expired_heads(self):
        op1 = self._make_agentop(
            state=AgentOperation.STATE_QUEUED, deadline=1.0)
        op2 = self._make_agentop(
            state=AgentOperation.STATE_QUEUED, deadline=2.0)
        op3 = self._make_agentop(state=AgentOperation.STATE_QUEUED)

        self.assertEqual(
            str(op3.uuid), str(self.inst.agent_operation_next().uuid))
        self.assertEqual([str(op3.uuid)], self._queue())
        self.assertEqual(AgentOperation.STATE_EXPIRED, op1.state.value)
        self.assertEqual(AgentOperation.STATE_EXPIRED, op2.state.value)

    def test_next_returns_a_head_within_its_deadline(self):
        op1 = self._make_agentop(
            state=AgentOperation.STATE_QUEUED,
            deadline=time.time() + 3600)

        self.assertEqual(
            str(op1.uuid), str(self.inst.agent_operation_next().uuid))
        self.assertEqual([str(op1.uuid)], self._queue())
        self.assertEqual(AgentOperation.STATE_QUEUED, op1.state.value)

    def test_next_never_expires_an_explicit_zero_deadline(self):
        # 0.0 is the caller's "no wall-clock deadline at all"
        # sentinel, not an ancient timestamp.
        op1 = self._make_agentop(
            state=AgentOperation.STATE_QUEUED, deadline=0.0)

        with mock.patch('time.time', return_value=time.time() + 1000000):
            self.assertEqual(
                str(op1.uuid), str(self.inst.agent_operation_next().uuid))
        self.assertEqual(AgentOperation.STATE_QUEUED, op1.state.value)

    def test_next_expires_a_null_deadline_head_on_the_default(self):
        # A row written by an API server which predates deadlines. This
        # is the shape a rolling upgrade produces, and the only tests
        # of the fallback anchor otherwise go through the helper rather
        # than through the enforcement site.
        op1 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op2 = self._make_agentop(
            state=AgentOperation.STATE_QUEUED, deadline=time.time() + 3600)
        self.assertIsNone(op1.deadline)

        anchor = op1.state.update_time
        with mock.patch('time.time', return_value=anchor + 601):
            self.assertEqual(
                str(op2.uuid), str(self.inst.agent_operation_next().uuid))

        self.assertEqual(AgentOperation.STATE_EXPIRED, op1.state.value)
        self.assertEqual([str(op2.uuid)], self._queue())

    def test_next_keeps_a_null_deadline_head_inside_the_default(self):
        op1 = self._make_agentop(state=AgentOperation.STATE_QUEUED)

        anchor = op1.state.update_time
        with mock.patch('time.time', return_value=anchor + 599):
            self.assertEqual(
                str(op1.uuid), str(self.inst.agent_operation_next().uuid))
        self.assertEqual(AgentOperation.STATE_QUEUED, op1.state.value)

    def test_next_leaves_a_preflight_head_alone(self):
        # A preflight head is mid-creation and is enforced by
        # NodeAgentopOp._preflight(), not here. Expiring it in the
        # queue would race a preflight task which is still working.
        op1 = self._make_agentop(
            state=AgentOperation.STATE_PREFLIGHT, deadline=1.0)
        self._make_agentop(state=AgentOperation.STATE_QUEUED)

        self.assertIsNone(self.inst.agent_operation_next())
        self.assertEqual(AgentOperation.STATE_PREFLIGHT, op1.state.value)

    def test_a_reaped_never_queued_head_unwedges_the_queue(self):
        # Issue #4539, against real operations so that the initial ->
        # expired and preflight -> expired edges are proven rather than
        # assumed. Left alone above, a head whose preflight never runs
        # blocked every operation behind it forever; once the
        # sidechannel reaper has expired it, the ordinary terminal rule
        # here retires it and the queue moves again.
        for state in (AgentOperation.STATE_INITIAL,
                      AgentOperation.STATE_PREFLIGHT):
            stuck = self._make_agentop(state=state, deadline=1.0)
            behind = self._make_agentop(
                state=AgentOperation.STATE_QUEUED,
                deadline=time.time() + 3600)
            self.assertEqual(state, stuck.state.value)
            self.assertIsNone(self.inst.agent_operation_next())

            self.assertTrue(
                sidechannel.expire_unpromoted_head(stuck, stuck.state))

            self.assertEqual(AgentOperation.STATE_EXPIRED, stuck.state.value)
            self.assertEqual(
                str(behind.uuid), str(self.inst.agent_operation_next().uuid))
            self.assertEqual([str(behind.uuid)], self._queue())

            behind.state = AgentOperation.STATE_EXECUTING
            behind.state = AgentOperation.STATE_COMPLETE
            self.assertIsNone(self.inst.agent_operation_next())

    def test_next_retires_an_already_expired_head(self):
        # Expired elsewhere -- by preflight or the executor -- the head
        # is popped by the ordinary terminal state rule.
        op1 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op2 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op1.expire('expired somewhere else',
                   AgentOperation.EXPIRY_REASON_DEADLINE)

        self.assertEqual(
            str(op2.uuid), str(self.inst.agent_operation_next().uuid))
        self.assertEqual([str(op2.uuid)], self._queue())

    def test_next_leaves_an_executing_head_alone(self):
        # An executing head is being worked on, and its queue entry is
        # what remains if the executor dies mid-flight. Popping it is
        # what used to leak an operation orphaned in executing; the
        # sidechannel daemon's reaper, not this method, is what resolves
        # one.
        op1 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op2 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op1.state = AgentOperation.STATE_EXECUTING

        self.assertIsNone(self.inst.agent_operation_next())
        self.assertEqual([str(op1.uuid), str(op2.uuid)], self._queue())

        # Still there on the next pass: op2 must not be dispatched from
        # behind it either, because order is preserved.
        self.assertIsNone(self.inst.agent_operation_next())
        self.assertEqual([str(op1.uuid), str(op2.uuid)], self._queue())
        self.assertEqual(AgentOperation.STATE_EXECUTING, op1.state.value)

    def test_next_retires_every_terminal_head(self):
        # The other half of the terminal-only pop rule, and the half a
        # regression would be silent about: an executing head surviving
        # is worth nothing if a terminal head stops popping, because a
        # queue whose head errored would block forever again.
        for terminal in AgentOperation.TERMINAL_STATES:
            op1 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
            op2 = self._make_agentop(state=AgentOperation.STATE_QUEUED)

            if terminal == AgentOperation.STATE_COMPLETE:
                op1.state = AgentOperation.STATE_EXECUTING
            op1.state = terminal

            self.assertEqual(
                str(op2.uuid), str(self.inst.agent_operation_next().uuid),
                f'a {terminal} head was not retired')
            self.assertEqual([str(op2.uuid)], self._queue())

            # Drain op2 so the next iteration starts from an empty queue.
            op2.state = AgentOperation.STATE_EXECUTING
            op2.state = AgentOperation.STATE_COMPLETE
            self.assertIsNone(self.inst.agent_operation_next())
            self.assertEqual([], self._queue())


class InstanceAgentOperationViewTestCase(base.ShakenFistTestCase):
    """What an instance's external view says is queued on it.

    external_view() read the 'queued' key of the agent_operations
    attribute, which no writer has ever created -- agent_operation_enqueue()
    writes 'queue' and 'all' -- so agent_operations_queue was reported
    empty however much work an instance had outstanding, and the
    include-queued-agent-operations capability advertised a field which
    never carried anything (issue #4826). Nothing noticed because
    nothing tested the field, so these tests assert against what
    enqueue actually wrote rather than against a key name.
    """

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        # Object reference grouping asks who is making the request, which
        # outside of a Flask request context has no answer. Both the
        # instance's view and the agent operation views nested inside it
        # need it.
        self.request_namespace = mock.patch(
            'shakenfist.schema.object_reference.request_namespace',
            return_value='system')
        self.mock_request_namespace = self.request_namespace.start()
        self.addCleanup(self.request_namespace.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'cirros', self.instance_uuid,
            set_state=instance.Instance.STATE_CREATED)
        self.inst = instance.Instance.from_db(self.instance_uuid)

    def _make_agentop(self, state=None):
        op = AgentOperation.new(
            str(uuid.uuid4()), 'unittest', self.instance_uuid,
            [{'command': 'execute', 'commandline': 'true'}])
        if state:
            op.state = state
        self.inst.agent_operation_enqueue(op.uuid)
        return op

    def _queued_uuids(self):
        return [aop['uuid'] for aop
                in self.inst.external_view()['agent_operations_queue']]

    def test_view_is_empty_with_nothing_queued(self):
        self.assertEqual([], self._queued_uuids())

    def test_view_lists_queued_operations_in_order(self):
        op1 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op2 = self._make_agentop(state=AgentOperation.STATE_QUEUED)

        self.assertEqual(
            [str(op1.uuid), str(op2.uuid)], self._queued_uuids())

    def test_view_matches_what_enqueue_wrote(self):
        # The assertion the missing test would have made: whatever key
        # agent_operation_enqueue() writes the dispatch queue under,
        # this view reports that queue and not a different one.
        self._make_agentop(state=AgentOperation.STATE_QUEUED)
        self._make_agentop(state=AgentOperation.STATE_QUEUED)

        self.assertEqual(
            self.inst.agent_operations['queue'], self._queued_uuids())
        self.assertEqual(
            self.inst.agent_operations_queued(), self._queued_uuids())

    def test_view_carries_the_operation_detail(self):
        # The field exists so a client can see what is queued behind
        # what without a request per operation, so an entry has to be a
        # whole agent operation view rather than a uuid.
        op = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        view = self.inst.external_view()['agent_operations_queue']

        self.assertEqual(1, len(view))
        self.assertEqual(str(op.uuid), view[0]['uuid'])
        self.assertEqual(AgentOperation.STATE_QUEUED, view[0]['state'])
        self.assertEqual(
            [{'command': 'execute', 'commandline': 'true'}],
            view[0]['commands'])

    def test_view_includes_the_executing_head(self):
        # The queue entry lives at the head until its operation is
        # terminal, so the operation being worked on right now is part
        # of what the instance has outstanding. A client reading this
        # field to see why its own operation has not started yet needs
        # to be shown the one in front of it.
        op1 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op2 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op1.state = AgentOperation.STATE_EXECUTING

        self.assertEqual(
            [str(op1.uuid), str(op2.uuid)], self._queued_uuids())

    def test_view_skips_a_queue_entry_with_no_operation(self):
        self.inst.agent_operation_enqueue(str(uuid.uuid4()))
        op = self._make_agentop(state=AgentOperation.STATE_QUEUED)

        self.assertEqual([str(op.uuid)], self._queued_uuids())

    def test_view_does_not_list_a_retired_operation(self):
        # Completed operations leave the queue, and the view is the
        # in-flight surface -- the agentoperations endpoint with
        # all=true is where the permanent log is read.
        op1 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op2 = self._make_agentop(state=AgentOperation.STATE_QUEUED)
        op1.state = AgentOperation.STATE_EXECUTING
        op1.state = AgentOperation.STATE_COMPLETE

        # agent_operation_next() is what lazily retires the entry.
        self.assertEqual(
            str(op2.uuid), str(self.inst.agent_operation_next().uuid))
        self.assertEqual([str(op2.uuid)], self._queued_uuids())
        self.assertIn(str(op1.uuid), self.inst.agent_operations['all'])

    def test_view_skips_a_finished_head_not_yet_retired(self):
        # Retirement is lazy: a finished operation stays on the dispatch
        # queue until agent_operation_next() next runs, which on an idle
        # instance may not be for a while. The view promises only work
        # which has not finished, so it must not wait for that. The smoke
        # test found this as the "cloud-init status --wait" operation
        # which _await_instance_ready() ran, still on the queue after it
        # had completed.
        finished = []
        for terminal_state in (AgentOperation.STATE_COMPLETE,
                               AgentOperation.STATE_ERROR,
                               AgentOperation.STATE_EXPIRED):
            op = self._make_agentop(state=AgentOperation.STATE_QUEUED)
            if terminal_state == AgentOperation.STATE_COMPLETE:
                op.state = AgentOperation.STATE_EXECUTING
            op.state = terminal_state
            finished.append(str(op.uuid))
        pending = self._make_agentop(state=AgentOperation.STATE_QUEUED)

        # Nothing has retired them: they are all still on the queue.
        self.assertEqual(
            finished + [str(pending.uuid)], self.inst.agent_operations_queued())
        self.assertEqual([str(pending.uuid)], self._queued_uuids())


class AgentOperationDeadlineTestCase(base.ShakenFistTestCase):
    """The deadline and progress bookkeeping an operation carries.

    Enforcement is tested where it happens (AgentOperationQueueTestCase
    here, test_agent_operation_expiry.py for the helpers), so these
    tests are about storage and retrieval, and about what each of the
    three possible values means. None means no client intent was recorded, so the server
    default applies; an explicit 0.0 means the caller asked for none.
    Collapsing those two is the failure this schema exists to avoid.
    """

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', self.instance_uuid)

    def _make_agentop(self, **kwargs):
        return AgentOperation.new(
            str(uuid.uuid4()), 'unittest', self.instance_uuid,
            [{'command': 'execute', 'commandline': 'true'}], **kwargs)

    def test_defaults_are_unset(self):
        # An operation created the way today's three API endpoints
        # create one records no timing intent at all.
        op = self._make_agentop()
        self.assertIsNone(op.deadline)
        self.assertIsNone(op.progress_timeout)

    def test_values_round_trip_through_the_database(self):
        op = self._make_agentop(deadline=1787427490.5, progress_timeout=30.0)
        reread = AgentOperation.from_db(op.uuid)
        self.assertEqual(1787427490.5, reread.deadline)
        self.assertEqual(30.0, reread.progress_timeout)

    def test_zero_is_not_none(self):
        # 0.0 is the sentinel for "the caller asked for no deadline",
        # and must survive as something other than "unset". A real
        # deadline is an absolute timestamp, so zero is unambiguous.
        op = self._make_agentop(deadline=0.0, progress_timeout=0.0)
        reread = AgentOperation.from_db(op.uuid)
        self.assertIsNotNone(reread.deadline)
        self.assertEqual(0.0, reread.deadline)
        self.assertEqual(0.0, reread.progress_timeout)

    def test_attribute_defaults(self):
        op = self._make_agentop()
        self.assertIsNone(op.last_progress)
        self.assertEqual(0, op.attempts)

    def test_add_result_does_not_clobber_progress_attributes(self):
        # add_result() builds a fresh attributes object whose
        # last_progress and attempts carry model defaults, so without
        # its field mask it would push those defaults over whatever a
        # concurrent progress writer had committed. This is the
        # cross-attribute lost update the mask exists to prevent, and
        # it only became a real hazard once these columns existed.
        op = self._make_agentop()
        attrs = mariadb.get_agent_operation_attributes(uuid.UUID(str(op.uuid)))
        attrs.last_progress = 1787427490.5
        attrs.attempts = 2
        mariadb.update_agent_operation_attributes(
            attrs, fields=['last_progress', 'attempts'])

        op.add_result(0, {'status': 0})

        self.assertEqual({'0': {'status': 0}}, op.results)
        self.assertEqual(1787427490.5, op.last_progress)
        self.assertEqual(2, op.attempts)

    def _view(self, op):
        # The reference grouping in external_view() reads the caller's
        # namespace out of a JWT, so it needs a request context this
        # test has no interest in standing up. It predates this work.
        with mock.patch(
                'shakenfist.operations.agentoperation.'
                'references_to_grouped_dict', return_value={}):
            return op.external_view()

    def test_external_view_carries_every_value(self):
        op = self._make_agentop(deadline=1787427490.5, progress_timeout=30.0)
        view = self._view(op)
        self.assertEqual(1787427490.5, view['deadline'])
        self.assertEqual(30.0, view['progress_timeout'])
        self.assertIsNone(view['last_progress'])
        self.assertEqual(0, view['attempts'])
        self.assertIsNone(view['expiry_reason'])
        self.assertEqual({}, view['results'])

    def test_attributes_survive_a_lost_get_or_create_race(self):
        # _attributes() is a get-or-create, so it has to cope with
        # losing the create to another thread. It re-reads, but the row
        # can be gone again by then -- the operation was deleted
        # between the two calls. Returning None there would raise
        # AttributeError in every caller, including external_view() on
        # a user-facing path, so the fallback is the defaults.
        op = self._make_agentop()
        with mock.patch('shakenfist.mariadb.get_agent_operation_attributes',
                        return_value=None), \
            mock.patch(
                'shakenfist.mariadb.create_agent_operation_attributes',
                return_value=False):
            self.assertEqual({}, op.results)
            self.assertIsNone(op.last_progress)
            self.assertEqual(0, op.attempts)

    def test_external_view_reads_attributes_once(self):
        # The three attribute values are taken from a single read
        # rather than through their properties, which would each cost
        # a round trip. If this ever regresses the view silently
        # triples its database load.
        op = self._make_agentop()
        with mock.patch(
                'shakenfist.mariadb.get_agent_operation_attributes',
                side_effect=mariadb.get_agent_operation_attributes) as m:
            self._view(op)
        self.assertEqual(1, m.call_count)


class AgentOperationDependencyTestCase(base.ShakenFistTestCase):
    """The dependency edges an operation carries.

    These tests are about storage, retrieval and the external view, and
    about where the type checking lives, not about evaluation. The
    edge lists are validated on the schema model rather than at the
    API layer, so a bad edge is refused when a row is read back as well
    as when it is written, and that is what the two refusal tests here
    demonstrate through an object layer which adds no checking of its
    own.
    """

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', self.instance_uuid)

    def _make_agentop(self, **kwargs):
        return AgentOperation.new(
            str(uuid.uuid4()), 'unittest', self.instance_uuid,
            [{'command': 'execute', 'commandline': 'true'}], **kwargs)

    def _edge(self, **kwargs):
        # The stored shape of an edge is the serialised model, which is
        # what the API layer will write once it normalises a caller's
        # object. json mode because the value ends up in a JSON column.
        return agent_dependency(**kwargs).model_dump(mode='json')

    def _view(self, op):
        # The reference grouping in external_view() reads the caller's
        # namespace out of a JWT, so it needs a request context this
        # test has no interest in standing up.
        with mock.patch(
                'shakenfist.operations.agentoperation.'
                'references_to_grouped_dict', return_value={}):
            return op.external_view()

    def test_an_operation_with_no_edges_has_empty_lists(self):
        # An operation created the way today's three API endpoints
        # create one declares nothing, and that is an empty list rather
        # than None at every layer. A client which saw null would have
        # to decide whether it meant "none" or "this server does not
        # know about edges".
        op = self._make_agentop()
        self.assertEqual([], op.depends_on)
        self.assertEqual([], op.runs_after)

        view = self._view(op)
        self.assertEqual([], view['depends_on'])
        self.assertEqual([], view['runs_after'])

    def test_an_edge_round_trips_through_the_database(self):
        dep_uuid = str(uuid.uuid4())
        op = self._make_agentop(depends_on=[self._edge(op_uuid=dep_uuid)])

        reread = AgentOperation.from_db(op.uuid)
        self.assertEqual(
            [{'op_type': 'agentoperation',
              'op_uuid': dep_uuid,
              'settle_seconds': None,
              'require_success': None}],
            reread.depends_on)
        self.assertEqual([], reread.runs_after)
        self.assertEqual(
            reread.depends_on, self._view(reread)['depends_on'])

    def test_a_runs_after_edge_round_trips_too(self):
        # The two lists are stored and read independently, so a
        # transposition between them would not show up in a test which
        # only ever populated one.
        dep_uuid = str(uuid.uuid4())
        op = self._make_agentop(runs_after=[self._edge(op_uuid=dep_uuid)])

        reread = AgentOperation.from_db(op.uuid)
        self.assertEqual([], reread.depends_on)
        self.assertEqual(
            [{'op_type': 'agentoperation',
              'op_uuid': dep_uuid,
              'settle_seconds': None,
              'require_success': None}],
            reread.runs_after)
        self.assertEqual([], self._view(reread)['depends_on'])
        self.assertEqual(
            reread.runs_after, self._view(reread)['runs_after'])

    def test_a_settle_delay_survives_the_round_trip(self):
        # settle_seconds is the only part of an edge which is neither a
        # constant nor a UUID, so it is the part a lossy encode would
        # drop without anything else noticing.
        op = self._make_agentop(depends_on=[
            self._edge(op_uuid=str(uuid.uuid4()), settle_seconds=30.0)])
        reread = AgentOperation.from_db(op.uuid)
        self.assertEqual(30.0, reread.depends_on[0]['settle_seconds'])

    def test_require_success_survives_the_round_trip(self):
        # The other part of an edge which is neither a constant nor a
        # UUID, and the one a lossy encode would turn from "only if the
        # command succeeded" into "whenever it finished" -- a weaker
        # edge than the caller declared, which nothing else would
        # notice.
        op = self._make_agentop(depends_on=[
            self._edge(op_uuid=str(uuid.uuid4()), require_success=True)])
        reread = AgentOperation.from_db(op.uuid)
        self.assertIs(True, reread.depends_on[0]['require_success'])

    def test_a_non_boolean_require_success_is_refused(self):
        # pydantic coerces the strings and integers which mean a boolean
        # in JSON, and refuses anything which does not mean one at all,
        # rather than storing a truthy string as a request for the
        # stronger edge.
        with testtools.ExpectedException(ValidationError):
            self._make_agentop(depends_on=[
                {'op_uuid': str(uuid.uuid4()), 'require_success': 'maybe'}])

    def test_an_edge_naming_another_object_type_is_refused(self):
        # An agent operation's edge may only name an agent operation.
        # The refusal comes from the schema model, which is why it
        # happens here, on a path with no API layer anywhere in it.
        with testtools.ExpectedException(ValidationError):
            self._make_agentop(depends_on=[
                {'op_type': ObjectType.INSTANCE.value,
                 'op_uuid': str(uuid.uuid4())}])

    def test_a_negative_settle_delay_is_refused(self):
        # A negative settle would make an edge satisfied before the
        # operation it names had finished.
        with testtools.ExpectedException(ValidationError):
            self._make_agentop(runs_after=[
                {'op_uuid': str(uuid.uuid4()), 'settle_seconds': -1.0}])

    def test_a_non_finite_settle_delay_is_refused(self):
        # NaN and infinity both arrive easily, because json.loads accepts
        # the bare literals, and NaN in particular fails every comparison
        # including the negative test above -- so a model which only
        # refused negatives would store it, for something later to do
        # arithmetic with. Constructed on the model rather than through an
        # endpoint, because this has to hold whatever mode request
        # validation is in.
        for value in (float('nan'), float('inf'), float('-inf')):
            with testtools.ExpectedException(ValidationError):
                self._make_agentop(depends_on=[
                    {'op_uuid': str(uuid.uuid4()), 'settle_seconds': value}])

    def test_a_boolean_settle_delay_is_refused(self):
        # isinstance(True, int) is true in Python, so a bool coerces to
        # 1.0 and would be stored as a one second settle nobody asked
        # for. Refused before coercion, which is the only point it is
        # still distinguishable from the number 1.
        for value in (True, False):
            with testtools.ExpectedException(ValidationError):
                self._make_agentop(depends_on=[
                    {'op_uuid': str(uuid.uuid4()), 'settle_seconds': value}])

    def test_an_unknown_edge_key_is_refused(self):
        # The model refuses an unknown key rather than letting pydantic
        # drop it, so junk cannot ride along in a stored edge and read
        # back out again. The published parameter refuses one too, but
        # only while request validation is enforcing.
        with testtools.ExpectedException(ValidationError):
            self._make_agentop(depends_on=[
                {'op_uuid': str(uuid.uuid4()), 'nonsense': 1}])

    def test_the_operator_ceiling_is_not_enforced_on_the_model(self):
        # Deliberate: the ceiling is a deployment policy value and nothing
        # in shakenfist/schema/ imports config, so it is enforced in the
        # API helper which every stored edge passes through. This test
        # exists so that moving it here is a decision rather than an
        # accident -- if a later change does enforce it on the model, this
        # is the test which says to delete it and say why.
        op = self._make_agentop(depends_on=[
            {'op_uuid': str(uuid.uuid4()), 'settle_seconds': 1e9}])
        self.assertEqual(1e9, op.depends_on[0]['settle_seconds'])


class InstanceAttributeFieldMaskTestCase(base.ShakenFistTestCase):
    """Regression tests for the cross-attribute lost update.

    Instance._db_set_attribute is get-row, set-one-field, write-row.
    Before field masking, the write-row step wrote every column, so a
    writer of one attribute could revert a concurrent writer's
    committed change to a different attribute of the same row to the
    stale value it had read (observed as an agent operation enqueued by
    the API vanishing when the sidechannel monitor wrote agent facts at
    the same moment). Every single-attribute write must therefore name
    the one column it is changing.
    """

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance('cirros', self.instance_uuid)
        self.inst = instance.Instance.from_db(self.instance_uuid)

    def _last_update_fields(self, mock_update):
        self.assertTrue(mock_update.called)
        return mock_update.call_args.kwargs.get('fields')

    def test_set_attribute_masks_named_field(self):
        with mock.patch(
                'shakenfist.mariadb.update_instance_attributes',
                return_value=True) as mock_update:
            self.inst._db_set_attribute(
                'agent_attributes', {'facts': {'os': 'debian'}})
        self.assertEqual(
            ['agent_attributes'], self._last_update_fields(mock_update))

    def test_set_attribute_masks_error_as_error_message(self):
        with mock.patch(
                'shakenfist.mariadb.update_instance_attributes',
                return_value=True) as mock_update:
            self.inst._db_set_attribute('error', {'message': 'boom'})
        self.assertEqual(
            ['error_message'], self._last_update_fields(mock_update))

    def test_set_attribute_masks_kvm_pid(self):
        with mock.patch(
                'shakenfist.mariadb.update_instance_attributes',
                return_value=True) as mock_update:
            self.inst._db_set_attribute('kvm_pid', {'pid': 123})
        self.assertEqual(
            ['kvm_pid'], self._last_update_fields(mock_update))

    def test_concurrent_writers_do_not_lose_updates(self):
        # Writer one (the API on another node) enqueues an agent
        # operation. Writer two (the sidechannel monitor) writes agent
        # facts from a row snapshot read before the enqueue. With
        # field-masked writes the enqueue must survive.
        self.inst.agent_operation_enqueue('op-from-the-api')

        stale = self.mock_mariadb._mariadb_get_instance_attributes(
            self.instance_uuid).model_copy(deep=True)
        stale.agent_operations = None
        stale.agent_attributes = {'facts': {'os': 'debian'}}
        self.mock_mariadb._mariadb_update_instance_attributes(
            stale, fields=['agent_attributes'])

        self.assertEqual(
            ['op-from-the-api'],
            self.inst.agent_operations.get('queue', []))
        self.assertEqual({'os': 'debian'}, self.inst.agent_facts)


class InstanceAttributeMemoTestCase(base.ShakenFistTestCase):
    """Regression tests for the per-external-view attributes memo.

    Every MariaDB backed instance attribute lives in one
    instance_attributes row, but _db_get_attribute fetched that row per
    read. Building an external view reads nine of them, so a single API
    GET of an instance cost nine identical GetInstanceAttributes RPCs.
    Inside an attribute_memo() block the row must be fetched once, while
    remaining a per-call memo -- no read outside the block, and no read
    after a write inside it, may be served from stale data.
    """

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        # Object reference grouping asks who is making the request, which
        # outside of a Flask request context has no answer.
        self.request_namespace = mock.patch(
            'shakenfist.schema.object_reference.request_namespace',
            return_value='system')
        self.mock_request_namespace = self.request_namespace.start()
        self.addCleanup(self.request_namespace.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'cirros', self.instance_uuid,
            set_state=instance.Instance.STATE_CREATED)
        self.inst = instance.Instance.from_db(self.instance_uuid)

    def _counting_fetch(self):
        """Count fetches of the instance_attributes row."""
        return mock.patch(
            'shakenfist.mariadb.get_instance_attributes',
            side_effect=self.mock_mariadb._mariadb_get_instance_attributes)

    def test_external_view_fetches_attributes_row_once(self):
        with self._counting_fetch() as fetch:
            self.inst.external_view()
        self.assertEqual(1, fetch.call_count)

    def test_external_view_still_reports_attributes(self):
        self.inst.ports = {'console_port': 12345, 'vdi_port': 12346}
        self.inst._db_set_attribute(
            'power_state', {'power_state': 'on'})

        view = self.inst.external_view()
        self.assertEqual(12345, view['console_port'])
        self.assertEqual(12346, view['vdi_port'])
        self.assertEqual('on', view['power_state'])

    def test_memo_does_not_persist_between_calls(self):
        # A memo which outlived the call would be a cache with staleness
        # semantics of its own, which is explicitly not what this is.
        with self._counting_fetch() as fetch:
            self.inst.external_view()
            self.inst.external_view()
        self.assertEqual(2, fetch.call_count)

    def test_no_memo_outside_a_block(self):
        with self._counting_fetch() as fetch:
            self.inst.power_state
            self.inst.ports
        self.assertEqual(2, fetch.call_count)

    def test_memo_serves_repeated_reads_from_one_fetch(self):
        with self._counting_fetch() as fetch:
            with self.inst.attribute_memo():
                self.inst.power_state
                self.inst.ports
                self.inst.block_devices
        self.assertEqual(1, fetch.call_count)

    def test_nested_memo_blocks_share_one_fetch(self):
        with self._counting_fetch() as fetch:
            with self.inst.attribute_memo():
                self.inst.power_state
                with self.inst.attribute_memo():
                    self.inst.ports
                # The inner block exiting must not discard the outer
                # block's memo.
                self.inst.block_devices
            self.inst.power_state
        self.assertEqual(2, fetch.call_count)

    def test_write_inside_a_memo_is_visible_to_later_reads(self):
        with self.inst.attribute_memo():
            self.assertEqual({}, self.inst.ports)
            self.inst.ports = {'console_port': 4242}
            self.assertEqual({'console_port': 4242}, self.inst.ports)

    def test_write_by_another_writer_is_seen_after_the_block(self):
        with self.inst.attribute_memo():
            self.inst.power_state

        other = instance.Instance.from_db(self.instance_uuid)
        other._db_set_attribute('power_state', {'power_state': 'off'})
        self.assertEqual({'power_state': 'off'}, self.inst.power_state)

    def test_memo_is_released_when_the_block_raises(self):
        try:
            with self.inst.attribute_memo():
                raise exceptions.InstanceException('boom')
        except exceptions.InstanceException:
            pass

        with self._counting_fetch() as fetch:
            self.inst.power_state
            self.inst.ports
        self.assertEqual(2, fetch.call_count)


class InstanceSnapshotTargetTestCase(base.ShakenFistTestCase):
    """Which artifact a snapshot is indexed into.

    The fourth write path, and the one the original #3640 sweep missed
    because that only looked at `external_api/` and `operations/`. It
    resolved by visibility and fed the result straight to `add_index`,
    which ends in `delete_old_versions`.

    It is not reachable across namespaces today -- the URL carries the
    instance UUID and the type filter pins it to TYPE_SNAPSHOT, so
    nothing else resolves there. That makes the guard cheap rather than
    unnecessary, and this test is what stops the next artifact type
    minted against an instance URL having to rediscover the rule.
    """

    URL = '%san-instance/vda' % artifact.INSTANCE_URL

    def setUp(self):
        super().setUp()

        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()
        for ns in ['system', 'owner', 'stranger']:
            self.mock_mariadb.create_namespace(ns, 'key1', '%skey' % ns)

        for target in ['os.path.exists',
                       'shakenfist.instance.niso_snapshot',
                       'shakenfist.instance.niso_create_and_enqueue']:
            patcher = mock.patch(target)
            started = patcher.start()
            self.addCleanup(patcher.stop)
            if target == 'os.path.exists':
                started.return_value = True

    def _snapshot_as(self, namespace):
        """Run the resolution half of Instance.snapshot.

        A MagicMock stands in for the instance: building a real one
        needs a scheduler, a node and a disk on the filesystem, none of
        which have anything to say about which artifact the snapshot is
        written into.
        """
        inst = mock.MagicMock()
        inst.uuid = 'an-instance'
        inst.namespace = namespace
        inst.uefi = False
        inst.block_devices = {'devices': [{
            'type': 'qcow2', 'device': 'vda',
            'path': '/somewhere/vda', 'snapshot_ignores': False}]}

        out = instance.Instance.snapshot(inst)
        return out['vda']['artifact_uuid']

    def test_a_foreign_artifact_is_not_snapshotted_into(self):
        # Shared, so visibility resolution would have found it. Snapshot
        # URLs are not caller supplied, so this is the invariant rather
        # than an exploit -- but it is the invariant the docs assert.
        theirs = artifact.Artifact.new(
            artifact.Artifact.TYPE_SNAPSHOT, self.URL,
            name='an-instance/vda', namespace='owner')
        theirs.state = artifact.Artifact.STATE_CREATED
        theirs.shared = True

        self.assertNotEqual(str(theirs.uuid), self._snapshot_as('stranger'))

    def test_our_own_snapshot_artifact_is_reused(self):
        # The control. Resolving rather than creating is what makes a
        # second snapshot of the same disk a new version of one artifact
        # instead of a second artifact, which is what max_versions
        # counts.
        first = self._snapshot_as('owner')
        self.assertEqual(first, self._snapshot_as('owner'))


class InstanceDiskFetchTestCase(base.ShakenFistTestCase):
    """Coverage for Instance.enqueue_disk_fetches (issue 3720).

    Every placement decision must be paired with artifact fetches
    targeting the chosen node, because instance create assumes the
    image for each disk is already in the node-local cache.
    """

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

    @mock.patch('shakenfist.instance.afo_create_and_enqueue')
    @mock.patch('shakenfist.artifact.Artifact.owned_from_url_or_new')
    def test_enqueue_disk_fetches(self, mock_owned, mock_afo):
        blob_uuid = str(uuid.uuid4())
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'cirros', instance_uuid,
            disk_spec=[
                {'base': 'http://example.com/image', 'size': 8},
                {'blob_uuid': blob_uuid, 'size': 8},
                {'size': 8},
            ])
        i = instance.Instance.from_db(instance_uuid)

        fake_artifact = mock.MagicMock()
        fake_artifact.uuid = str(uuid.uuid4())
        mock_owned.return_value = fake_artifact
        op_uuids = [str(uuid.uuid4()), str(uuid.uuid4())]
        mock_afo.side_effect = [
            (ObjectType.ARTIFACT_FETCH_OP, op_uuids[0]),
            (ObjectType.ARTIFACT_FETCH_OP, op_uuids[1]),
        ]

        target_node = str(uuid.uuid4())
        deps = i.enqueue_disk_fetches(
            target_node, PRIORITY.user_waiting, request_id='req-1',
            artifact_event='fetch requested by instance start redirect')

        # The empty disk enqueues nothing; the base URL and blob disks
        # each get a fetch targeting the placed node.
        self.assertEqual([
            mock.call(
                'unittest', 'http://example.com/image', i.uuid,
                [instance.afo_tasks.image_fetch], PRIORITY.user_waiting,
                artifact_uuid=fake_artifact.uuid, request_id='req-1',
                target_node=target_node),
            mock.call(
                'unittest', f'{artifact.BLOB_URL}{blob_uuid}', i.uuid,
                [instance.afo_tasks.image_fetch], PRIORITY.user_waiting,
                artifact_uuid=fake_artifact.uuid, request_id='req-1',
                target_node=target_node),
        ], mock_afo.call_args_list)
        self.assertEqual(op_uuids, [str(d.op_uuid) for d in deps])
        self.assertEqual(
            [ObjectType.ARTIFACT_FETCH_OP, ObjectType.ARTIFACT_FETCH_OP],
            [d.op_type for d in deps])
        self.assertEqual(2, fake_artifact.add_event.call_count)

    @mock.patch('shakenfist.instance.afo_create_and_enqueue')
    @mock.patch('shakenfist.artifact.Artifact.owned_from_url_or_new')
    def test_enqueue_disk_fetches_no_images(self, mock_owned, mock_afo):
        instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'cirros', instance_uuid, disk_spec=[{'size': 8}])
        i = instance.Instance.from_db(instance_uuid)

        deps = i.enqueue_disk_fetches(str(uuid.uuid4()), PRIORITY.user_waiting)

        self.assertEqual([], deps)
        mock_afo.assert_not_called()
        mock_owned.assert_not_called()


class InstancePlacementAdmissionTestCase(base.ShakenFistTestCase):
    """Placement goes through the atomic admission and release RPCs.

    Placement used to be a non-atomic triple: write the placement
    attribute, remove the old node's reference, insert the new one. It
    is now a single database transaction which also draws down the
    capacity counters, so a placement can never be recorded without the
    capacity it consumes.
    """

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'cirros', self.instance_uuid, cpus=2, memory=2048,
            disk_spec=[{'base': 'cirros', 'size': 8}],
            set_state=instance.Instance.STATE_CREATED)
        self.inst = instance.Instance.from_db(self.instance_uuid)

        self.node2 = self.mock_mariadb.node_uuids['node2']
        self.node3 = self.mock_mariadb.node_uuids['node3']

    def _placed_on(self):
        """Which nodes hold an INSTANCE_LOCATION row for this instance."""
        return sorted(
            r.source_uuid
            for r in self.mock_mariadb.object_references.values()
            if r.relationship == RelationshipType.INSTANCE_LOCATION
            and r.target_uuid == self.instance_uuid)

    def test_placement_writes_attribute_and_reference(self):
        self.inst.place_instance(self.node2)

        self.assertEqual(self.node2, self.inst.placement['node'])
        self.assertEqual(1, self.inst.placement['placement_attempts'])
        self.assertEqual([self.node2], self._placed_on())

    def test_placement_clears_an_earlier_refusal_stage(self):
        # Issue 4568: the refusal stage is an annotation on the last
        # placement attempt, so an attempt which is admitted must not
        # leave the previous refusal describing it.
        self.inst._record_refusal_stage('sufficient_idle_cpu')
        self.assertEqual('sufficient_idle_cpu', self.inst.refusal_stage)

        self.inst.place_instance(self.node2)

        self.assertIsNone(self.inst.refusal_stage)
        self.assertEqual(self.node2, self.inst.placement['node'])

    def test_recording_a_refusal_stage_is_idempotent(self):
        self.inst._record_refusal_stage('queue_state')
        self.inst._record_refusal_stage('queue_state')

        self.assertEqual('queue_state', self.inst.refusal_stage)

        # Clearing a stage which was never recorded writes nothing and
        # does not raise on the missing key.
        self.inst._record_refusal_stage(None)
        self.inst._record_refusal_stage(None)

        self.assertIsNone(self.inst.refusal_stage)

    def test_placement_claims_capacity(self):
        row = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.inst.place_instance(self.node2)

        self.assertEqual(2, row['used_cpus'])
        self.assertEqual(2048, row['used_memory_mb'])
        self.assertEqual(8, row['used_disk_gb'])

    def test_place_on_candidates_skips_demand_rewalk_for_a_real_denial(self):
        """The demand-waived second pass runs only on a demand-only denial.

        A candidate refused on a real capacity dimension (not the demand
        feedforward) leaves no slack a waiver could free, so the walk
        must not re-run with the demand clause waived: it would only ask
        the same full node the same question.
        """
        calls = []

        def refuse_on_cpus(node, enforce_demand=True):
            calls.append(enforce_demand)
            raise exceptions.CapacityAdmissionDenied(
                'node',
                [{'dimension': 'cpus', 'limit': 16.0, 'used': 16.0,
                  'requested': 2.0, 'exceeded': True}])

        with mock.patch.object(self.inst, 'place_instance',
                               side_effect=refuse_on_cpus):
            with mock.patch('shakenfist.instance.add_event_multi'):
                chosen, denials = self.inst.place_on_candidates(
                    [self.node2],
                    'schedule candidate refused by capacity guard',
                    namespace=self.inst.namespace,
                    shape=self.inst._capacity_claim)

        self.assertIsNone(chosen)
        # One walk only -- the enforced pass. The real-dimension denial
        # is not demand-only, so there is no waived re-walk.
        self.assertEqual([True], calls)
        self.assertFalse(denials[self.node2]['demand_only'])

    def test_place_on_candidates_rewalks_for_a_demand_only_denial(self):
        """A demand-only denial does trigger the waived second pass.

        The contrast case: when the only refusal was the demand
        feedforward, the walk re-runs with it waived and admits the node
        its real capacity could always take.
        """
        calls = []

        def refuse_on_demand_then_admit(node, enforce_demand=True):
            calls.append(enforce_demand)
            if enforce_demand:
                raise exceptions.CapacityAdmissionDenied(
                    'node',
                    [{'dimension': 'cpus', 'limit': 16.0, 'used': 0.0,
                      'requested': 2.0, 'exceeded': False},
                     {'dimension': 'demand', 'limit': 6.0, 'used': 9.2,
                      'requested': 2.5, 'exceeded': True}])
            # The waived pass admits.

        with mock.patch.object(self.inst, 'place_instance',
                               side_effect=refuse_on_demand_then_admit):
            with mock.patch('shakenfist.instance.add_event_multi'):
                chosen, denials = self.inst.place_on_candidates(
                    [self.node2],
                    'schedule candidate refused by capacity guard',
                    namespace=self.inst.namespace,
                    shape=self.inst._capacity_claim)

        self.assertEqual(self.node2, chosen)
        # Two walks -- the enforced pass refused, the waived pass admitted.
        self.assertEqual([True, False], calls)
        self.assertTrue(denials[self.node2]['demand_only'])

    def test_place_on_candidates_stops_at_the_first_admitting_node(self):
        """The walk returns the first candidate that admits and stops.

        A later candidate is never tried once one takes the instance, so
        the preference order find_candidates() produced is honoured and
        no needless second claim is attempted.
        """
        tried = []

        def admit_first(node, enforce_demand=True):
            tried.append(node)
            # The first candidate admits; place_instance returns None.

        with mock.patch.object(self.inst, 'place_instance',
                               side_effect=admit_first):
            with mock.patch('shakenfist.instance.add_event_multi'):
                chosen, denials = self.inst.place_on_candidates(
                    [self.node2, self.node3],
                    'schedule candidate refused by capacity guard',
                    namespace=self.inst.namespace,
                    shape=self.inst._capacity_claim)

        self.assertEqual(self.node2, chosen)
        self.assertEqual([self.node2], tried)
        self.assertEqual({}, denials)

    def test_place_on_candidates_propagates_a_write_exception(self):
        """A WriteException escapes rather than moving to the next node.

        An unreachable database is not a full cluster, so the walk must
        not swallow a WriteException and try the next candidate; it
        propagates to the caller, which tells a 503 from a 507.
        """
        def fail_to_write(node, enforce_demand=True):
            raise exceptions.WriteException('database unreachable')

        with mock.patch.object(self.inst, 'place_instance',
                               side_effect=fail_to_write):
            with mock.patch('shakenfist.instance.add_event_multi'):
                self.assertRaises(
                    exceptions.WriteException,
                    self.inst.place_on_candidates,
                    [self.node2, self.node3],
                    'schedule candidate refused by capacity guard',
                    namespace=self.inst.namespace,
                    shape=self.inst._capacity_claim)

    def test_unchanged_placement_is_not_rewritten(self):
        self.inst.place_instance(self.node2)
        with mock.patch('shakenfist.mariadb.admit_instance_placement') as a:
            self.inst.place_instance(self.node2)
        self.assertFalse(a.called)
        self.assertEqual(1, self.inst.placement['placement_attempts'])

    def test_move_leaves_exactly_one_placement_row(self):
        old = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        new = self.mock_mariadb.set_node_capacity(
            self.node3, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        self.inst.place_instance(self.node2)
        self.inst.place_instance(self.node3)

        self.assertEqual([self.node3], self._placed_on())
        self.assertEqual(0, old['used_cpus'])
        self.assertEqual(2, new['used_cpus'])
        self.assertEqual(2, self.inst.placement['placement_attempts'])

    def test_denial_raises_the_typed_exception(self):
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)

        exc = self.assertRaises(
            exceptions.CapacityAdmissionDenied,
            self.inst.place_instance, self.node2)
        self.assertEqual('node', exc.failing_stage)
        self.assertEqual(
            ['cpus'], [d['dimension'] for d in exc.dimensions
                       if d['exceeded']])

        # Nothing was recorded: a denial is not a placement.
        self.assertEqual({}, self.inst.placement)
        self.assertEqual([], self._placed_on())

    def test_a_denied_node_does_not_stop_a_later_candidate(self):
        # The shape step 5's pick-then-claim walk depends on.
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node3, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        self.assertRaises(
            exceptions.CapacityAdmissionDenied,
            self.inst.place_instance, self.node2)
        self.inst.place_instance(self.node3)
        self.assertEqual([self.node3], self._placed_on())

    def test_enforce_false_records_over_limit_placements(self):
        # The cleaner and the startup reconciliation record where a
        # libvirt domain already is, and a guard cannot refuse reality.
        row = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)

        self.inst.place_instance(self.node2, enforce=False)

        self.assertEqual(self.node2, self.inst.placement['node'])
        self.assertEqual([self.node2], self._placed_on())
        self.assertEqual(2, row['used_cpus'])

    def test_enforce_false_events_the_over_limit_write(self):
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst.place_instance(self.node2, enforce=False)

        messages = [c.args[1] for c in add_event.call_args_list]
        self.assertIn(
            'placement recorded despite exceeding capacity guard', messages)

    def test_a_demand_only_refusal_is_not_evented_as_over_limit(self):
        # Demand is a spreader, never a capacity bound, so a
        # ground-truth write refused on demand alone is not an
        # over-limit condition. The probe waives the demand clause, so
        # the write admits first time (one RPC, no loud event).
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100, demand_limit=1.0)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst.place_instance(self.node2, enforce=False)

        messages = [c.args[1] for c in add_event.call_args_list]
        self.assertNotIn(
            'placement recorded despite exceeding capacity guard', messages)
        self.assertIn('instance placed', messages)
        self.assertEqual(self.node2, self.inst.placement['node'])
        self.assertEqual([self.node2], self._placed_on())

    def test_a_within_limits_write_is_not_evented_as_over_limit(self):
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst.place_instance(self.node2, enforce=False)

        messages = [c.args[1] for c in add_event.call_args_list]
        self.assertNotIn(
            'placement recorded despite exceeding capacity guard', messages)
        self.assertIn('instance placed', messages)

    #
    # Claim accounting. A guarded placement which would draw its
    # namespace past the claim it declared is refused; an unguarded one
    # -- a ground-truth writer recording where a domain already is,
    # which no guard may refuse -- lands, charges the claim and is
    # evented. Both halves are covered below, because the pair is what
    # says the refusal is a ceiling on scheduling rather than a ceiling
    # on the ledger.
    #
    CLAIM_EVENT = 'placement admitted over namespace capacity claim'
    NODE_EVENT = 'placement recorded despite exceeding capacity guard'

    def _claim_events(self, add_event):
        """The claim over-limit events emitted, as their extra dicts."""
        return [c.kwargs['extra'] for c in add_event.call_args_list
                if c.args[1] == self.CLAIM_EVENT]

    def test_an_over_claim_create_is_refused_and_charges_nothing(self):
        # The node has ample room, so nothing about the cluster refused
        # this: the namespace asked for a ceiling of one vCPU and the
        # create wants two. The claim defends itself rather than being
        # drawn past its limit, and the refusal rolls back, so the
        # namespace is not charged for capacity it never got.
        claim = self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            exc = self.assertRaises(
                exceptions.CapacityAdmissionDenied,
                self.inst.place_instance, self.node2)

        self.assertEqual('claim', exc.failing_stage)
        self.assertEqual([], self._placed_on())
        self.assertEqual(0, claim['used_cpus'])

        # Only the dimension actually over is reported, its usage is
        # what the claim held before this placement was attempted, and
        # the shortfall is the one the shared builder computes -- the
        # mock goes through mariadb._capacity_dimension() precisely so
        # this asserts a shape production can actually emit.
        self.assertEqual(
            [{'dimension': 'cpus', 'limit': 1.0, 'used': 0.0,
              'requested': 2.0, 'exceeded': True, 'shortfall': 1.0}],
            [d for d in exc.dimensions if d['exceeded']])

        # And nothing was admitted over the claim, so the over-limit
        # event must not fire. The two outcomes are mutually exclusive:
        # an event here would say a placement had been charged, which is
        # the opposite of what the refusal just established.
        self.assertEqual([], self._claim_events(add_event))

    def _capture_admissions(self):
        """Patch the admission RPC so its replies can be read back.

        The reply is not otherwise observable from outside
        place_instance(), and claim_uuid's whole contract is about what
        the reply carries when nothing was charged.
        """
        replies = []

        def _admit(*args, **kwargs):
            reply = self.mock_mariadb._mariadb_admit_instance_placement(
                *args, **kwargs)
            replies.append(reply)
            return reply

        return replies, mock.patch(
            'shakenfist.mariadb.admit_instance_placement', side_effect=_admit)

    def test_an_over_claim_write_also_events_the_namespace(self):
        # The instance's own trail says its placement went over; the
        # namespace's trail durably records the same facts, because
        # "what happened to my namespace's capacity" outlives any one
        # instance's placement. One placement, two events -- one on the
        # instance and one on the namespace -- carrying the same
        # claim_dimensions, and correlatable both by the instance uuid
        # and by the uuid of the claim actually drawn down. The claim
        # uuid is the one that survives an operator growing a claim by
        # delete-and-create, which is the case the namespace-side event
        # exists for.
        #
        # An unguarded write, because that is the only placement which
        # can still be admitted over a claim: a scheduled create in this
        # namespace is refused instead. A guard cannot refuse a libvirt
        # domain that already exists, so the ledger takes the charge and
        # the exceedance is reported rather than lost.
        claim = self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            with mock.patch(
                    'shakenfist.instance.eventlog.add_event') as ns_event:
                self.inst.place_instance(self.node2, enforce=False)

        instance_extras = self._claim_events(add_event)
        self.assertEqual(1, len(instance_extras))

        # Selected by the object the event is addressed to, not by
        # being the only one: the forced write above also events the
        # node it was recorded against, carrying the guard's figures
        # (issue 5111).
        ns_calls = [c for c in ns_event.call_args_list
                    if c.args[1] == 'namespace']
        self.assertEqual(1, len(ns_calls))
        args, kwargs = ns_calls[0].args, ns_calls[0].kwargs
        self.assertEqual(
            (EVENT_TYPE_AUDIT, 'namespace', 'unittest',
             self.CLAIM_EVENT),
            args)
        self.assertTrue(kwargs['suppress_event_logging'])

        ns_extra = kwargs['extra']
        self.assertEqual(str(self.inst.uuid), ns_extra['instance'])
        self.assertEqual(self.node2, ns_extra['node'])
        self.assertEqual('unittest', ns_extra['namespace'])
        # Same dimensions on both events -- this is one fact, recorded
        # twice.
        self.assertEqual(
            instance_extras[0]['claim_dimensions'],
            ns_extra['claim_dimensions'])

        # And it names the claim that was actually drawn down, on both
        # copies, so the namespace's trail says *which* claim was
        # exceeded rather than only that some claim was.
        self.assertEqual(claim['uuid'], ns_extra['claim'])
        self.assertEqual(claim['uuid'], instance_extras[0]['claim'])
        # The claim really is the one that moved, not a uuid that merely
        # happens to be seeded.
        self.assertEqual(2, claim['used_cpus'])

    def test_an_unclaimed_placement_reports_no_claim_uuid(self):
        # A namespace with no claim charges the cluster singleton, not a
        # claim, so there is no claim uuid to report and the reply must
        # say so with an empty name rather than inventing one. Readers
        # test for the name, never for a zero.
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        replies, patcher = self._capture_admissions()
        with patcher:
            with mock.patch.object(self.inst, 'add_event') as add_event:
                self.inst.place_instance(self.node2)

        self.assertEqual(1, len(replies))
        self.assertEqual('', replies[0]['claim_uuid'])
        # Nothing was over a claim there is not, either.
        self.assertFalse(replies[0]['claim_over_limit'])
        self.assertEqual([], self._claim_events(add_event))

    def test_a_claimed_placement_names_the_claim_it_charged(self):
        # The complement: a claim which is *not* exceeded still reports
        # which claim the placement was charged against, because the
        # field names the drawdown rather than the exceedance.
        claim = self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        replies, patcher = self._capture_admissions()
        with patcher:
            self.inst.place_instance(self.node2)

        self.assertEqual(1, len(replies))
        self.assertEqual(claim['uuid'], replies[0]['claim_uuid'])
        self.assertFalse(replies[0]['claim_over_limit'])

    def test_a_create_within_the_claim_is_not_evented(self):
        self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst.place_instance(self.node2)

        messages = [c.args[1] for c in add_event.call_args_list]
        self.assertNotIn(self.CLAIM_EVENT, messages)
        self.assertIn('instance placed', messages)

    def test_a_node_denial_does_not_event_the_claim(self):
        # The two events must not cross-fire: a refused placement charged
        # no claim, so there is no exceedance to report.
        claim = self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.assertRaises(
                exceptions.CapacityAdmissionDenied,
                self.inst.place_instance, self.node2)

        self.assertEqual([], self._claim_events(add_event))
        self.assertEqual(0, claim['used_cpus'])

    def test_both_over_limit_events_can_fire_for_one_placement(self):
        # A ground-truth write into an over-claim namespace, onto a node
        # which is itself over its guard: the two conditions are
        # independent and neither event suppresses the other.
        self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst.place_instance(self.node2, enforce=False)

        messages = [c.args[1] for c in add_event.call_args_list]
        self.assertIn(self.NODE_EVENT, messages)
        self.assertIn(self.CLAIM_EVENT, messages)

    def test_the_claim_event_fires_once_from_the_recording_reply(self):
        # The enforce=False probe-then-force path makes two RPCs. The
        # first is a probe whose denial rolled back, charging no claim;
        # the second is the write which actually recorded the placement
        # and charged it. The event must come from the second, exactly
        # once -- an event per RPC would double count an exceedance, and
        # an event from the probe would report a drawdown that was undone.
        claim = self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)

        with mock.patch(
                'shakenfist.mariadb.admit_instance_placement',
                side_effect=(
                    self.mock_mariadb._mariadb_admit_instance_placement)) as a:
            with mock.patch.object(self.inst, 'add_event') as add_event:
                self.inst.place_instance(self.node2, enforce=False)

        self.assertEqual(
            2, a.call_count,
            'this test is only meaningful on the probe-then-force path')
        extras = self._claim_events(add_event)
        self.assertEqual(
            1, len(extras),
            'the claim over-limit event must fire exactly once, from the '
            f'reply which recorded the placement, got {extras}')
        # The claim was charged exactly once too, so the reported
        # exceedance is the one the surviving write produced.
        self.assertEqual(2, claim['used_cpus'])
        self.assertEqual(
            [{'dimension': 'cpus', 'limit': 1.0, 'used': 0.0,
              'requested': 2.0, 'exceeded': True, 'shortfall': 1.0}],
            extras[0]['claim_dimensions'])

    def test_the_mock_produces_the_claim_stage_denial_shape(self):
        # A test of the fixture rather than of the guard: callers are
        # written against mock_mariadb, so a reply shape the primitive
        # produces and the double does not is a shape no caller-side
        # test can exercise -- which is how the claim stage went
        # unreachable from here in the first place. The claim is
        # evaluated before the node stage, exactly as the real
        # transaction orders its statements, so a node with ample room
        # cannot mask it.
        self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        exc = self.assertRaises(
            exceptions.CapacityAdmissionDenied,
            self.inst.place_instance, self.node2)

        self.assertEqual('claim', exc.failing_stage)
        self.assertEqual(
            ['cpus'], [d['dimension'] for d in exc.dimensions
                       if d['exceeded']])
        self.assertEqual([], self._placed_on())

    def test_a_claim_denial_names_the_claim_which_refused(self):
        # Which claim refused is what an operator has to grow, and it
        # is not answerable from the namespace name alone: a namespace
        # grown by delete-and-create rather than by update leaves a
        # trail spanning several claims. The two over-limit events have
        # carried the uuid since they were written; the denial is the
        # third place the same question is asked, and it now answers it
        # too -- on the exception, so the create path can publish it,
        # and on the audit event, so the instance's own record says it.
        claim = self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            exc = self.assertRaises(
                exceptions.CapacityAdmissionDenied,
                self.inst.place_instance, self.node2)

        self.assertEqual('claim', exc.failing_stage)
        self.assertEqual(claim['uuid'], exc.claim_uuid)

        denied = [c.kwargs['extra'] for c in add_event.call_args_list
                  if c.args[1] == 'instance placement denied']
        self.assertEqual(1, len(denied))
        self.assertEqual(claim['uuid'], denied[0]['claim'])
        self.assertEqual('claim', denied[0]['failing_stage'])

    def test_a_node_denial_names_no_claim(self):
        # The other half of the convention: the key is always present
        # and empty means "no claim refused this", so a reader tests
        # for the name rather than for the key. A node refusal which
        # arrived carrying some claim's uuid would send an operator to
        # grow a claim that had nothing to do with it.
        self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(self.node2)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            exc = self.assertRaises(
                exceptions.CapacityAdmissionDenied,
                self.inst.place_instance, self.node2)

        self.assertEqual('node', exc.failing_stage)
        self.assertEqual('', exc.claim_uuid)

        denied = [c.kwargs['extra'] for c in add_event.call_args_list
                  if c.args[1] == 'instance placement denied']
        self.assertEqual(1, len(denied))
        self.assertEqual('', denied[0]['claim'])

    def test_a_denials_figures_go_to_the_node_not_the_instance(self):
        # GET /instance/<ref>/events is gated on ownership and filters
        # nothing further, so a denial's dimensions -- this node's own
        # limit, usage and held room -- are published to the namespace
        # which owns the instance if they are evented against it. The
        # node's own events endpoint is admin-only, so that is where
        # they go (issue 5111). place_on_candidates() splits its
        # walk-level refusal event the same way, but this is the
        # admission that actually refuses, so every denial of every
        # caller passes through here.
        self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(self.node2)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            with mock.patch(
                    'shakenfist.instance.eventlog.add_event') as node_event:
                exc = self.assertRaises(
                    exceptions.CapacityAdmissionDenied,
                    self.inst.place_instance, self.node2)

        denied = [c for c in add_event.call_args_list
                  if c.args[1] == 'instance placement denied']
        self.assertEqual(1, len(denied))
        self.assertEqual(
            {'node': self.node2, 'failing_stage': 'node', 'claim': '',
             'claim_dimensions': [], 'enforce': True},
            denied[0].kwargs['extra'])
        # The tenant's copy keeps itself off the log stream, because the
        # node's copy below is the echo and it is the one carrying the
        # figures: tools/ci_headroom_report.py censuses this message out
        # of that stream and tallies each occurrence's dimensions, so a
        # second echo without them would double every count and report
        # the denial as having had no dimensions recorded.
        self.assertTrue(denied[0].kwargs['suppress_event_logging'])

        figures = [c for c in node_event.call_args_list
                   if c.args[3] == 'instance placement denied']
        self.assertEqual(1, len(figures))
        self.assertEqual(
            (EVENT_TYPE_AUDIT, ObjectType.NODE, self.node2,
             'instance placement denied'),
            figures[0].args)
        self.assertFalse(
            figures[0].kwargs.get('suppress_event_logging', False))

        extra = figures[0].kwargs['extra']
        self.assertEqual(str(self.inst.uuid), extra['instance'])
        self.assertEqual('node', extra['failing_stage'])
        self.assertEqual('', extra['claim'])
        self.assertTrue(extra['enforce'])
        # The same figures the exception carries, so the record an
        # operator reads back and the refusal the walk acts on are one
        # fact rather than two reads of the ledger.
        self.assertEqual(exc.dimensions, extra['dimensions'])
        self.assertTrue(
            [d for d in extra['dimensions'] if d['exceeded']],
            'the node refused, so its copy has to name a dimension '
            'which was over: %s' % extra['dimensions'])

    def test_a_claim_denials_figures_stay_with_the_namespace(self):
        # The third stage, and the one the split does not apply to. A
        # claim denial's dimensions are built from the namespace's own
        # active claim -- its limit, its usage, the request and the
        # shortfall -- and claim_capacity_error() already returns
        # exactly those figures to the caller in the 403 body. So
        # withholding them from the instance's own record would leave
        # the record and the refusal disagreeing about one fact (issue
        # 4568) while hiding nothing from anybody, and would cost a
        # tenant the only figures it can act on. They travel under
        # claim_dimensions, the key _event_claim_over_limit() already
        # uses for namespace-denominated figures on a tenant-readable
        # event.
        claim = self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            with mock.patch(
                    'shakenfist.instance.eventlog.add_event') as node_event:
                exc = self.assertRaises(
                    exceptions.CapacityAdmissionDenied,
                    self.inst.place_instance, self.node2)

        self.assertEqual('claim', exc.failing_stage)

        denied = [c for c in add_event.call_args_list
                  if c.args[1] == 'instance placement denied']
        self.assertEqual(1, len(denied))
        extra = denied[0].kwargs['extra']
        self.assertEqual(claim['uuid'], extra['claim'])
        # The same figures the 403 is built from, so the two cannot
        # come to disagree about what was over.
        self.assertEqual(exc.dimensions, extra['claim_dimensions'])
        self.assertTrue(
            [d for d in extra['claim_dimensions'] if d['exceeded']],
            'the claim refused, so the tenant\'s copy has to name a '
            'dimension which was over: %s' % extra['claim_dimensions'])
        # And still not under the key the node/cluster figures use, so
        # a reader -- or a leak scan -- can tell the two apart by name.
        self.assertNotIn('dimensions', extra)

        # The admin copy carries them too, unfiltered and under
        # ``dimensions`` like every other stage. Not a leak -- node
        # events are admin-only -- and deliberate:
        # tools/ci_headroom_report.py reads ``dimensions`` out of this
        # event for every stage and counts an event missing the key as
        # malformed rather than as a denial with nothing exceeded, so a
        # stage-dependent key here would report every claim refusal in
        # a CI run as an event shape the tool cannot read.
        figures = [c for c in node_event.call_args_list
                   if c.args[3] == 'instance placement denied']
        self.assertEqual(1, len(figures))
        self.assertEqual(
            exc.dimensions, figures[0].kwargs['extra']['dimensions'])
        self.assertEqual(
            'claim', figures[0].kwargs['extra']['failing_stage'])

    def test_the_figures_cannot_be_overwritten_by_a_callers_extra(self):
        # _event_denial_figures() exists to be the only half carrying
        # the guard's working, so a caller which happens to pass one of
        # its three field names must not silently replace the value.
        # No current caller does; the contract is worth being
        # structural rather than conventional.
        self.mock_mariadb.set_node_capacity(self.node2)
        result = {'failing_stage': 'node',
                  'dimensions': [{'dimension': 'cpus', 'exceeded': True}]}

        with mock.patch(
                'shakenfist.instance.eventlog.add_event') as node_event:
            self.inst._event_denial_figures(
                'instance placement denied', self.node2, result,
                extra={'instance': 'not-this-one',
                       'failing_stage': 'not-this-stage',
                       'dimensions': [],
                       'enforce': True})

        extra = node_event.call_args.kwargs['extra']
        self.assertEqual(str(self.inst.uuid), extra['instance'])
        self.assertEqual('node', extra['failing_stage'])
        self.assertEqual(result['dimensions'], extra['dimensions'])
        # And a key which is not one of the three still arrives.
        self.assertTrue(extra['enforce'])

    def test_a_forced_writes_figures_go_to_the_node_not_the_instance(self):
        # The other event on this path which carries the guard's
        # working, and the same split for the same reason. Nothing
        # refused this placement -- a guard cannot refuse a libvirt
        # domain which already exists -- but the limits it was recorded
        # past are still the node's own, and the instance's event log is
        # still read by the namespace which owns it.
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            with mock.patch(
                    'shakenfist.instance.eventlog.add_event') as node_event:
                self.inst.place_instance(self.node2, enforce=False)

        forced = [c for c in add_event.call_args_list
                  if c.args[1] == self.NODE_EVENT]
        self.assertEqual(1, len(forced))
        self.assertEqual(
            {'node': self.node2, 'failing_stage': 'node',
             'claim_dimensions': []},
            forced[0].kwargs['extra'])
        self.assertTrue(forced[0].kwargs['suppress_event_logging'])

        figures = [c for c in node_event.call_args_list
                   if c.args[3] == self.NODE_EVENT]
        self.assertEqual(1, len(figures))
        self.assertEqual(
            (EVENT_TYPE_AUDIT, ObjectType.NODE, self.node2,
             self.NODE_EVENT),
            figures[0].args)
        self.assertFalse(
            figures[0].kwargs.get('suppress_event_logging', False))

        extra = figures[0].kwargs['extra']
        self.assertEqual(str(self.inst.uuid), extra['instance'])
        self.assertEqual('node', extra['failing_stage'])
        self.assertTrue(
            [d for d in extra['dimensions'] if d['exceeded']],
            'the write was recorded past a limit, so the node\'s copy '
            'has to name which dimension: %s' % extra['dimensions'])

    def test_an_unguarded_placement_is_loud(self):
        # No capacity row for this node yet, mid-upgrade.
        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst.place_instance(self.node2)

        messages = [c.args[1] for c in add_event.call_args_list]
        self.assertIn('instance placed without capacity guard', messages)

    def test_an_unguarded_placement_names_which_fail_open_it_was(self):
        # An operator reading one instance's events has to be able to
        # tell "one node the reconciler declined to size" from "this
        # whole cluster has never been reconciled, so nothing is
        # guarded" (issue 4087). The double models the second: its
        # capacity table is empty.
        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst.place_instance(self.node2)

        unguarded = [c for c in add_event.call_args_list
                     if c.args[1] == 'instance placed without capacity guard']
        self.assertEqual(1, len(unguarded))
        self.assertEqual(
            mariadb.UNGUARDED_NEVER_RECONCILED,
            unguarded[0].kwargs['extra']['reason'])

    def test_a_failed_write_raises_rather_than_reading_as_full(self):
        # A database blip must not be indistinguishable from "the
        # cluster has no room", or a caller walking candidates would 507
        # a create which had plenty of capacity.
        failure = {
            'success': False, 'error': 'database unavailable',
            'admitted': False, 'unguarded': False, 'clamped': False,
            'failing_stage': '', 'dimensions': [], 'node_used_cpus': 0,
            'node_used_memory_mb': 0, 'node_used_disk_gb': 0,
            'node_expected_demand': 0.0}
        with mock.patch('shakenfist.mariadb.admit_instance_placement',
                        return_value=failure):
            self.assertRaises(
                exceptions.WriteException,
                self.inst.place_instance, self.node2)

    def test_a_failed_write_does_not_raise_when_not_enforcing(self):
        # The cleaner runs this for every domain on the node; a database
        # blip must not abort its pass. The next pass retries, because
        # the placement attribute was not changed.
        failure = {
            'success': False, 'error': 'database unavailable',
            'admitted': False, 'unguarded': False, 'clamped': False,
            'failing_stage': '', 'dimensions': [], 'node_used_cpus': 0,
            'node_used_memory_mb': 0, 'node_used_disk_gb': 0,
            'node_expected_demand': 0.0}
        with mock.patch('shakenfist.mariadb.admit_instance_placement',
                        return_value=failure):
            self.inst.place_instance(self.node2, enforce=False)
        self.assertEqual({}, self.inst.placement)

    def test_a_denied_unguarded_retry_does_not_raise_when_not_enforcing(self):
        # The unguarded retry's key-only UPDATE can match nothing when
        # the capacity row vanished between the probe and the write (the
        # reconciler dropped a node which stopped being a schedulable
        # hypervisor mid-pass). That is a benign abort, not a capacity
        # denial: a ground-truth writer has no candidate to walk to, and
        # raising would abort the rest of the cleaner's pass.
        denied = {
            'success': True, 'error': '',
            'admitted': False, 'unguarded': False, 'clamped': False,
            'failing_stage': 'node', 'dimensions': [], 'node_used_cpus': 0,
            'node_used_memory_mb': 0, 'node_used_disk_gb': 0,
            'node_expected_demand': 0.0,
            # Empty, which is what a node-stage denial carries: no
            # claim refused it. The denial event reads the field
            # unconditionally, because every real reply has it.
            'claim_uuid': ''}
        with mock.patch('shakenfist.mariadb.admit_instance_placement',
                        return_value=denied):
            self.inst.place_instance(self.node2, enforce=False)
        self.assertEqual({}, self.inst.placement)

    def _counting_fetch(self):
        """Count fetches of the instance_attributes row."""
        return mock.patch(
            'shakenfist.mariadb.get_instance_attributes',
            side_effect=self.mock_mariadb._mariadb_get_instance_attributes)

    def test_placement_is_visible_inside_an_enclosing_memo(self):
        # The RPC writes the placement column behind the object's back,
        # so the memo of the attributes row has to be dropped just as
        # _db_set_attribute() would have dropped it. Reading it back
        # through a second Instance object rather than the placing one
        # is what makes this test bite: the placing object's own dict
        # would look right whether or not the memo was invalidated.
        other = instance.Instance.from_db(self.instance_uuid)

        with self._counting_fetch() as fetch:
            with self.inst.attribute_memo():
                self.assertEqual({}, self.inst.placement)
                self.inst.place_instance(self.node2)
                self.assertEqual(self.node2, self.inst.placement['node'])
                self.assertEqual(self.node2, other.placement['node'])
                # Three fetches: the pre-placement read, a second for the
                # memoised object because the write dropped its memo, and
                # one for the unmemoised second object. Without the
                # invalidation the middle one would be served from the
                # memo and this would be two.
                self.assertEqual(3, fetch.call_count)

    def test_a_denial_leaves_no_trace_in_an_enclosing_memo(self):
        # A denial writes nothing, so nothing about the instance may
        # change -- including the placement dict a memoised read handed
        # out, which must not end up holding the refused node or a
        # bumped placement_attempts.
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)

        with self.inst.attribute_memo():
            memoised = self.inst.placement
            self.assertRaises(
                exceptions.CapacityAdmissionDenied,
                self.inst.place_instance, self.node2)
            self.assertEqual({}, memoised)
            self.assertEqual({}, self.inst.placement)

    def test_delete_globally_releases_capacity(self):
        row = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.inst.place_instance(self.node2)

        self.inst._delete_globally()

        self.assertEqual(0, row['used_cpus'])
        self.assertEqual(0, row['used_memory_mb'])
        self.assertEqual(0, row['used_disk_gb'])
        self.assertEqual([], self._placed_on())

        # Where the instance was is still readable after delete.
        self.assertEqual(self.node2, self.inst.placement['node'])

    #
    # G4: the placement ledger is only auditable from events if both
    # halves are legible. 'instance placed' carries the node, the
    # request and the post-drawdown counters; 'instance placement
    # released' used to carry the node and nothing else.
    #
    COUNTER_KEYS = {'node_used_cpus', 'node_used_memory_mb',
                    'node_used_disk_gb', 'node_expected_demand'}

    def _event_extra(self, add_event, message):
        """The extra dict of the one event carrying this message."""
        extras = [c.kwargs['extra'] for c in add_event.call_args_list
                  if c.args[1] == message]
        self.assertEqual(
            1, len(extras), f'expected exactly one {message!r} event, '
            f'got {len(extras)}')
        return extras[0]

    def _node_event_extra(self, node_event, message):
        """The extra dict of the one node-addressed event with this message.

        The counters a placement event reports are the node's own
        figures, so they ride the half addressed to the node rather
        than the half addressed to the instance -- see
        Instance._event_node_figures() (issue 5128).
        """
        extras = [c.kwargs['extra'] for c in node_event.call_args_list
                  if c.args[3] == message]
        self.assertEqual(
            1, len(extras), 'expected exactly one node-addressed '
            f'{message!r} event, got {len(extras)}')
        return extras[0]

    def test_the_release_event_carries_the_placement_vocabulary(self):
        row = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        # Another instance's usage, so the counters this release reports
        # are not zero and a dropped field cannot pass as a real value.
        row['used_cpus'] = 8
        row['used_memory_mb'] = 8192
        row['used_disk_gb'] = 32

        with mock.patch.object(self.inst, 'add_event') as add_event, \
                mock.patch(
                    'shakenfist.instance.eventlog.add_event') as node_event:
            self.inst.place_instance(self.node2)
            placed = self._event_extra(add_event, 'instance placed')
            placed_figures = self._node_event_extra(
                node_event, 'instance placed')
            self.inst._delete_globally()
            released = self._event_extra(
                add_event, 'instance placement released')
            released_figures = self._node_event_extra(
                node_event, 'instance placement released')

        # Strictly more than the node it used to carry on its own.
        self.assertTrue(
            set(released) > {'node'},
            f'the release event still carries only the node: {released}')

        # And the counters are named the way the drawdown half names
        # them, so a consumer reading both halves of the ledger needs
        # one vocabulary rather than two. They are on the node's copy of
        # each event, because they are the node's own figures and an
        # instance's event log is read by its namespace (issue 5128).
        self.assertTrue(
            self.COUNTER_KEYS <= set(placed_figures),
            f'the placement event lost a counter: {sorted(placed_figures)}')
        self.assertTrue(
            self.COUNTER_KEYS <= set(released_figures),
            "the release event does not use the placement event's counter "
            f'names: {sorted(released_figures)}')

        # And not one of them reaches the namespace's copy.
        self.assertEqual(set(), self.COUNTER_KEYS & set(placed))
        self.assertEqual(set(), self.COUNTER_KEYS & set(released))

        # Both node-addressed copies name the instance they are about,
        # because the object they are addressed to does not.
        self.assertEqual(str(self.inst.uuid), placed_figures['instance'])
        self.assertEqual(str(self.inst.uuid), released_figures['instance'])

        # What was given back: the same triple handed to the RPC.
        self.assertEqual(
            {'node': self.node2, 'cpus': 2, 'memory_mb': 2048, 'disk_gb': 8},
            {k: released[k]
             for k in ('node', 'cpus', 'memory_mb', 'disk_gb')})

        # And where the node's counters stand afterwards -- the other
        # instance's usage, with this one's contribution credited back.
        self.assertEqual(8, released_figures['node_used_cpus'])
        self.assertEqual(8192, released_figures['node_used_memory_mb'])
        self.assertEqual(32, released_figures['node_used_disk_gb'])

    # Every field the namespace's half of a placement-ledger event may
    # carry, and the same reasoning scheduler.py's side of this
    # boundary is tested with -- see
    # test_scheduler.DecisionEventAudienceTestCase.TENANT_EXTRA_FIELDS.
    #
    # COUNTER_KEYS above is a list of the figure names that exist
    # today, which cannot see a figure whose name nobody has thought of
    # yet. The split itself fails closed on an unrecognised field, by
    # taking two dicts rather than filtering one; this is the test which
    # fails closed the same way, so a new key on any of these four
    # writers has to be put on one side of the boundary deliberately.
    TENANT_LEDGER_FIELDS = frozenset({
        # Node identity, which is the residue the coding rule records as
        # deliberate -- the instance's own namespace asked for the
        # placement and reads the node it landed on.
        'node',
        'previous_node',
        # This request, and what it asked for.
        'placement_attempts',
        'enforce',
        'enforce_demand',
        'cpus',
        'memory_mb',
        'disk_gb',
        'released',
    })

    LEDGER_MESSAGES = ('instance placed', 'instance placement released',
                       'capacity counter clamped at zero')

    def test_no_ledger_event_publishes_a_figure_to_the_namespace(self):
        # Drive each writer: a placement, a move (which clamps the old
        # node, and is the only path publishing previous_node), and a
        # release which clamps.
        row = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node3, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        seen = []
        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst.place_instance(self.node2)
            row['used_cpus'] = 0
            self.inst.place_instance(self.node3)
            self.inst._release_placement()
            for call in add_event.call_args_list:
                if call.args[1] in self.LEDGER_MESSAGES:
                    seen.append((call.args[1], call.kwargs.get('extra') or {}))

        self.assertSetEqual(
            set(self.LEDGER_MESSAGES), {m for m, _ in seen},
            'a writer was not reached, so this guard checked less than '
            'it claims: %s' % sorted({m for m, _ in seen}))
        for message, extra in seen:
            unexpected = set(extra) - self.TENANT_LEDGER_FIELDS
            self.assertEqual(
                set(), unexpected,
                '%r publishes %s to the namespace which owns the '
                'instance. Either pass it to _event_node_figures() as a '
                'figure, or add it to TENANT_LEDGER_FIELDS deliberately.'
                % (message, sorted(unexpected)))

    def test_the_placement_event_names_every_counter_the_release_does(self):
        # G4's done-criterion, as a set relation rather than as a list
        # nobody remembers to update: every name the release half
        # reports must also be a name the drawdown half reports, so one
        # vocabulary reads the ledger in both directions. disk_gb is the
        # key that made this unsatisfiable -- 'instance placed' reported
        # cpus and memory_mb and left a third of the allocation out
        # entirely -- so the placement event gains it rather than the
        # release event dropping it.
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        # Read over both halves of each event, because the counters are
        # on the node's and the request is on the namespace's: the
        # vocabulary relation is about the ledger record as a whole, and
        # reading one half would leave the counters out of it (issue
        # 5128).
        with mock.patch.object(self.inst, 'add_event') as add_event, \
                mock.patch(
                    'shakenfist.instance.eventlog.add_event') as node_event:
            self.inst.place_instance(self.node2)
            placed = dict(self._event_extra(add_event, 'instance placed'))
            placed.update(self._node_event_extra(node_event,
                                                 'instance placed'))
            self.inst._delete_globally()
            released = dict(self._event_extra(
                add_event, 'instance placement released'))
            released.update(self._node_event_extra(
                node_event, 'instance placement released'))

        self.assertIn(
            'disk_gb', placed,
            f'the placement event does not report disk: {sorted(placed)}')
        self.assertTrue(
            self.COUNTER_KEYS <= set(released),
            'the release event lost a counter: '
            f'{sorted(self.COUNTER_KEYS - set(released))}')
        self.assertTrue(
            set(released) <= set(placed),
            'the release event uses names the placement event does not: '
            f'{sorted(set(released) - set(placed))}')

        # And the two halves agree on what those names mean, because
        # both read _capacity_claim: the request drawn down and the
        # request given back are the same triple.
        self.assertEqual(
            {'cpus': 2, 'memory_mb': 2048, 'disk_gb': 8},
            {k: placed[k] for k in ('cpus', 'memory_mb', 'disk_gb')})
        self.assertEqual(
            {k: released[k] for k in ('cpus', 'memory_mb', 'disk_gb')},
            {k: placed[k] for k in ('cpus', 'memory_mb', 'disk_gb')})

    def test_a_release_with_no_capacity_row_reports_no_counters(self):
        # The fail-open case: this node has no capacity row, so there
        # are no counters to report and a zero would read as "the node
        # now holds nothing" rather than "nobody looked".
        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst.place_instance(self.node2)
            self.inst._delete_globally()
            released = self._event_extra(
                add_event, 'instance placement released')

        self.assertEqual(
            {'node': self.node2, 'cpus': 2, 'memory_mb': 2048, 'disk_gb': 8},
            released)

    def test_node_figures_with_no_node_to_address_are_dropped(self):
        # hard_delete()'s release sweep passes an empty node uuid on
        # purpose, because it knows the instance rather than its node.
        # There is then no admin-only object to address the figures to,
        # so they are dropped rather than published to the namespace:
        # fail closed on a field (issue 5128). The event itself still
        # arrives, and keeps its own log echo because nothing else is
        # carrying it.
        with mock.patch.object(self.inst, 'add_event') as add_event, \
                mock.patch(
                    'shakenfist.instance.eventlog.add_event') as node_event:
            self.inst._event_node_figures(
                'instance placement released', '',
                {'node': self.node2}, {'node_used_cpus': 7})

        self.assertEqual([], node_event.call_args_list)
        self.assertEqual(1, len(add_event.call_args_list))
        call = add_event.call_args_list[0]
        self.assertEqual({'node': self.node2}, call.kwargs['extra'])
        self.assertNotIn('suppress_event_logging', call.kwargs)

    def test_figures_cannot_relabel_which_instance_a_record_is_about(self):
        # 'instance' is the one field the Loki census and the
        # cluster-CI reader match these node-addressed records on, so a
        # caller which happens to use the name must not be able to
        # replace it. _event_denial_figures() takes the same position
        # for the same reason, and this half has to agree with it or the
        # two siblings disagree about which one of them is structural.
        with mock.patch.object(self.inst, 'add_event'), \
                mock.patch(
                    'shakenfist.instance.eventlog.add_event') as node_event:
            self.inst._event_node_figures(
                'instance placed', self.node2,
                {'instance': 'from-the-tenant-half'},
                {'instance': 'from-the-figures', 'node_used_cpus': 7})

        self.assertEqual(
            str(self.inst.uuid),
            node_event.call_args_list[0].kwargs['extra']['instance'])

    def test_the_nodes_copy_says_what_the_figures_are_about(self):
        # The node's copy carries the tenant's half too, as
        # scheduler._publish_decision()'s admin copy does. An
        # administrator reading a node's event log otherwise finds
        # counters which moved with nothing saying what moved them, and
        # has to cross-reference the instance to use the record. Nothing
        # is disclosed by it: the object is admin-only either way.
        with mock.patch.object(self.inst, 'add_event'), \
                mock.patch(
                    'shakenfist.instance.eventlog.add_event') as node_event:
            self.inst._event_node_figures(
                'instance placed', self.node2,
                {'node': self.node2, 'cpus': 2, 'memory_mb': 2048,
                 'disk_gb': 8},
                {'node_used_cpus': 7})

        extra = node_event.call_args_list[0].kwargs['extra']
        self.assertEqual(
            {'instance', 'node', 'cpus', 'memory_mb', 'disk_gb',
             'node_used_cpus'}, set(extra))
        self.assertEqual(7, extra['node_used_cpus'])

    def test_a_release_spanning_two_nodes_reports_no_counters(self):
        # A historical duplicate -- the shape the admission RPC exists
        # to stop producing. Two nodes were credited back, so no single
        # capacity row describes the release, and naming one of them
        # would be a number nobody could interpret. Reporting the
        # counters anyway would read as "the node now holds this",
        # which would be true of neither node.
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node3, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.inst.place_instance(self.node2)
        # The duplicate, written behind the RPC's back precisely because
        # the RPC cannot produce one.
        self.mock_mariadb._mariadb_record_relationship(
            ObjectType.NODE, self.node3,
            RelationshipType.INSTANCE_LOCATION, None,
            ObjectType.INSTANCE, self.instance_uuid)
        self.assertEqual(sorted([self.node2, self.node3]), self._placed_on())

        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst._release_placement()
            released = self._event_extra(
                add_event, 'instance placement released')

        self.assertEqual(
            set(), self.COUNTER_KEYS & set(released),
            'a release spanning two nodes reported one node\'s counters: '
            f'{sorted(released)}')
        # What was given back is still reported: that half of the
        # vocabulary does not depend on which node held it.
        self.assertEqual(
            {'cpus': 2, 'memory_mb': 2048, 'disk_gb': 8},
            {k: released[k] for k in ('cpus', 'memory_mb', 'disk_gb')})

    def test_an_unnamed_release_events_the_node_it_released_from(self):
        # hard_delete()'s sweep passes an empty node_uuid on purpose --
        # it knows the instance rather than its node -- and an event
        # naming no node is unreadable, so the reply's node fills in.
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.inst.place_instance(self.node2)

        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst._release_placement()
            released = self._event_extra(
                add_event, 'instance placement released')

        self.assertEqual(self.node2, released['node'])

    def test_repeated_delete_of_an_errored_instance_releases_once(self):
        # _delete_globally() names the release node from the placement
        # attribute, which is never cleared, and an instance which
        # ends in state error rather than deleted passes the delete
        # path's re-entrancy guard on every subsequent attempt. Release
        # is reference-gated for exactly this reason: the second pass
        # finds no INSTANCE_LOCATION row and must not decrement again.
        row = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        # Another instance's usage, so the server-side floors cannot
        # mask a second decrement of ours.
        row['used_cpus'] = 8
        row['used_memory_mb'] = 8192
        row['used_disk_gb'] = 32

        self.inst.place_instance(self.node2)
        self.assertEqual(10, row['used_cpus'])

        self.inst.state = f'{self.inst.state.value}-error'
        self.inst._delete_globally()
        self.assertEqual(instance.Instance.STATE_ERROR,
                         self.inst.state.value)
        self.assertEqual(8, row['used_cpus'])
        self.assertEqual(8192, row['used_memory_mb'])
        self.assertEqual(32, row['used_disk_gb'])

        # The placement attribute still names node2, so the second
        # delete asks to release from it again.
        self.assertEqual(self.node2, self.inst.placement['node'])
        self.inst._delete_globally()

        self.assertEqual(8, row['used_cpus'])
        self.assertEqual(8192, row['used_memory_mb'])
        self.assertEqual(32, row['used_disk_gb'])

    def test_delete_returns_the_capacity_to_the_claim(self):
        # Admission charges the namespace's claim, so release has to
        # credit it back or every create-and-delete cycle leaks a claim.
        claim = self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)

        self.inst.place_instance(self.node2)
        self.assertEqual(2, claim['used_cpus'])
        self.assertEqual(2048, claim['used_memory_mb'])
        self.assertEqual(8, claim['used_disk_gb'])

        self.inst._delete_globally()

        self.assertEqual(0, claim['used_cpus'])
        self.assertEqual(0, claim['used_memory_mb'])
        self.assertEqual(0, claim['used_disk_gb'])

    def test_release_is_skipped_when_never_placed(self):
        with mock.patch('shakenfist.mariadb.release_instance_placement') as r:
            self.inst._delete_globally()
        self.assertFalse(r.called)

    #
    # Issue 4051: the tolerated capacity conditions (a non-enforcing
    # ground-truth write, a missing capacity row and the two clamp
    # sites) log WARNING in the daemon log, so their event echoes
    # must not land in the log stream at ERROR beside them. Only the
    # genuine failures echo as errors, matching their .error()
    # daemon-log lines. Issue 4132 moved a failed placement release on
    # the deleted path into the tolerated set: the reconciler stops
    # counting a deleted instance within one pass and hard_delete()
    # releases again, so only the error-path release failure -- whose
    # placement row nothing repairs before hard delete -- still
    # qualifies as genuine.
    #

    def _event_echoes_as_error(self, add_event, message):
        """Whether the one event carrying this message echoes at ERROR."""
        calls = [c for c in add_event.call_args_list if c.args[1] == message]
        self.assertEqual(
            1, len(calls), f'expected exactly one {message!r} event, '
            f'got {len(calls)}')
        return calls[0].kwargs.get('log_as_error', False)

    def test_an_over_limit_recording_does_not_echo_as_an_error(self):
        # Designed behaviour: a guard cannot refuse reality.
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=1, limit_memory_mb=16384,
            limit_disk_gb=100)
        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst.place_instance(self.node2, enforce=False)
        self.assertFalse(self._event_echoes_as_error(
            add_event, 'placement recorded despite exceeding capacity guard'))

    def test_an_unguarded_placement_does_not_echo_as_an_error(self):
        # Designed behaviour: a node with no capacity row yet
        # admits unguarded mid-upgrade rather than refusing every
        # create.
        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst.place_instance(self.node2)
        self.assertFalse(self._event_echoes_as_error(
            add_event, 'instance placed without capacity guard'))

    def test_a_placement_clamp_does_not_echo_as_an_error(self):
        old = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node3, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.inst.place_instance(self.node2)

        # The drift the reconciler repairs: the ledger no longer holds
        # this instance's share, so the move's release clamps at zero.
        old['used_cpus'] = 0
        old['used_memory_mb'] = 0
        old['used_disk_gb'] = 0

        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst.place_instance(self.node3)
        self.assertFalse(self._event_echoes_as_error(
            add_event, 'capacity counter clamped at zero'))

    def test_a_release_clamp_does_not_echo_as_an_error(self):
        row = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.inst.place_instance(self.node2)
        row['used_cpus'] = 0
        row['used_memory_mb'] = 0
        row['used_disk_gb'] = 0

        with mock.patch.object(self.inst, 'add_event') as add_event:
            self.inst._delete_globally()
        self.assertFalse(self._event_echoes_as_error(
            add_event, 'capacity counter clamped at zero'))

    #
    # Issue 4050: the clamp events must say which counter drifted and by
    # how much, per dimension, or three occurrences on one node over two
    # days read as three unrelated booleans nobody can act on.
    #

    def _clamp_event_extra(self, add_event):
        calls = [c for c in add_event.call_args_list
                 if c.args[1] == 'capacity counter clamped at zero']
        self.assertEqual(1, len(calls))
        return calls[0].kwargs['extra']

    def _clamp_figures(self, node_event):
        """The clamps the node-addressed half of the event reports.

        Per-dimension counter drift for a named node is that node's
        figure, so it rides the node's half -- see
        Instance._event_node_figures() (issue 5128).
        """
        return self._node_event_extra(
            node_event, 'capacity counter clamped at zero')

    def test_a_release_clamp_event_names_the_drifted_counter(self):
        row = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.inst.place_instance(self.node2)

        # Only the cpu counter drifted: the event must name this node
        # and that dimension, with the observed shortfall, and report
        # the two clean dimensions as zero.
        row['used_cpus'] = 0

        with mock.patch.object(self.inst, 'add_event') as add_event, \
                mock.patch(
                    'shakenfist.instance.eventlog.add_event') as node_event:
            self.inst._delete_globally()
        extra = self._clamp_event_extra(add_event)
        self.assertNotIn('clamps', extra)
        self.assertEqual([{
            'counter': self.node2,
            'shortfall_cpus': 2,
            'shortfall_memory_mb': 0,
            'shortfall_disk_gb': 0}], self._clamp_figures(node_event)['clamps'])

    def test_a_sweep_clamp_still_records_the_drift_it_found(self):
        # hard_delete()'s backstop releases with no node_uuid, because
        # it knows the instance rather than its node. The reply names
        # the node whose counters it actually moved, so the drift record
        # is addressed to that -- exactly as the release event two
        # blocks later in _release_placement() is, and for the same
        # reason. Addressing it to the argument alone would drop the
        # clamps on the one path where a ledger residue is most likely,
        # leaving a log line as the only evidence.
        row = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.inst.place_instance(self.node2)
        row['used_cpus'] = 0

        with mock.patch.object(self.inst, 'add_event') as add_event, \
                mock.patch(
                    'shakenfist.instance.eventlog.add_event') as node_event:
            self.inst._release_placement()

        extra = self._clamp_event_extra(add_event)
        self.assertNotIn('clamps', extra)
        # Not merely present: addressed to the node whose counter
        # drifted, which the empty argument could not have named.
        clamp = [c for c in node_event.call_args_list
                 if c.args[3] == 'capacity counter clamped at zero']
        self.assertEqual(1, len(clamp))
        self.assertEqual(self.node2, clamp[0].args[2])
        self.assertEqual([{
            'counter': self.node2,
            'shortfall_cpus': 2,
            'shortfall_memory_mb': 0,
            'shortfall_disk_gb': 0}], clamp[0].kwargs['extra']['clamps'])
        # And the tenant's half names the node too, rather than the
        # empty string the caller passed.
        self.assertEqual(self.node2, extra['node'])

    def test_a_move_clamp_event_names_the_old_node(self):
        old = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node3, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.inst.place_instance(self.node2)

        old['used_cpus'] = 0
        old['used_memory_mb'] = 0
        old['used_disk_gb'] = 0

        with mock.patch.object(self.inst, 'add_event') as add_event, \
                mock.patch(
                    'shakenfist.instance.eventlog.add_event') as node_event:
            self.inst.place_instance(self.node3)
        extra = self._clamp_event_extra(add_event)
        self.assertNotIn('clamps', extra)
        # The counter that drifted is the *old* node's, not the target
        # the event's node field names.
        self.assertEqual([{
            'counter': self.node2,
            'shortfall_cpus': 2,
            'shortfall_memory_mb': 2048,
            'shortfall_disk_gb': 8}], self._clamp_figures(node_event)['clamps'])

    def test_a_clamp_with_no_nameable_node_drops_its_figures(self):
        # The one shape with nowhere admin-only to put the drift: a
        # release spanning two nodes names no counters node, and the
        # hard_delete() sweep passes no node_uuid either, so
        # _event_node_figures() has no address and fails closed --
        # publishing the clamps to the namespace instead is the leak it
        # exists to close.
        #
        # Pinned rather than fixed. The obvious fallback is to address
        # the record to a node named in clamps[].counter, but that is
        # the choice _event_node_figures() documents as not open to it:
        # one clamp event can carry several counters, and two of the
        # three kinds a counter can be -- a namespace claim and the
        # cluster unclaimed sums -- are not nodes at all, so there is no
        # rule that picks a node without sometimes picking the wrong
        # object to address an audit record to. The log.warning() is the
        # durable record on this path, and it carries the clamps.
        row = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.mock_mariadb.set_node_capacity(
            self.node3, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.inst.place_instance(self.node2)
        self.mock_mariadb._mariadb_record_relationship(
            ObjectType.NODE, self.node3,
            RelationshipType.INSTANCE_LOCATION, None,
            ObjectType.INSTANCE, self.instance_uuid)
        row['used_cpus'] = 0

        with mock.patch.object(self.inst, 'add_event') as add_event, \
                mock.patch(
                    'shakenfist.instance.eventlog.add_event') as node_event, \
                mock.patch.object(self.inst, 'log') as log:
            self.inst._release_placement()

        # The namespace's half is published, and without the figures.
        extra = self._clamp_event_extra(add_event)
        self.assertNotIn('clamps', extra)
        # And there is no node-addressed half at all, rather than one
        # addressed to a guess.
        self.assertEqual(
            [], [c for c in node_event.call_args_list
                 if c.args[3] == 'capacity counter clamped at zero'],
            node_event.call_args_list)
        # The warning is what is left, so it has to carry them.
        fields = [c for c in log.with_fields.call_args_list
                  if 'clamps' in (c.args[0] if c.args else {})]
        self.assertEqual(1, len(fields), log.with_fields.call_args_list)
        self.assertNotEqual([], fields[0].args[0]['clamps'])

    def test_a_failed_placement_write_echoes_as_an_error(self):
        failure = {
            'success': False, 'error': 'database unavailable',
            'admitted': False, 'unguarded': False, 'clamped': False,
            'failing_stage': '', 'dimensions': [], 'node_used_cpus': 0,
            'node_used_memory_mb': 0, 'node_used_disk_gb': 0,
            'node_expected_demand': 0.0}
        with mock.patch('shakenfist.mariadb.admit_instance_placement',
                        return_value=failure):
            with mock.patch.object(self.inst, 'add_event') as add_event:
                self.inst.place_instance(self.node2, enforce=False)
        self.assertTrue(self._event_echoes_as_error(
            add_event, 'instance placement write failed'))

    _RELEASE_FAILURE = {
        'success': False, 'error': 'database unavailable',
        'released': False, 'clamped': False}

    def _release_failure_severities(self, method):
        """Run ``method`` with the release RPC failing.

        Returns the event echo's log_as_error flag and the lists of
        daemon-log messages logged at warning and at error.
        """
        with mock.patch('shakenfist.mariadb.release_instance_placement',
                        return_value=self._RELEASE_FAILURE):
            with mock.patch.object(self.inst, 'add_event') as add_event:
                with mock.patch.object(self.inst, 'log') as log:
                    method()
        echoed = self._event_echoes_as_error(
            add_event, 'instance placement release failed')
        fielded = log.with_fields.return_value
        warnings = [c.args[0] for c in fielded.warning.call_args_list]
        errors = [c.args[0] for c in fielded.error.call_args_list]
        return echoed, warnings, errors

    def test_a_failed_release_on_the_deleted_path_is_a_warning(self):
        # Tolerated: the instance goes to state deleted, so the
        # reconciler stops counting it within one pass and hard_delete()
        # releases again.
        self.inst.place_instance(self.node2)
        echoed, warnings, errors = self._release_failure_severities(
            self.inst._delete_globally)
        self.assertFalse(echoed)
        self.assertIn(
            'Instance placement release failed; capacity will be '
            'recomputed by the next reconciler pass', warnings)
        self.assertNotIn('Instance placement release failed', errors)

    def test_a_failed_release_on_the_error_path_echoes_as_an_error(self):
        # Not tolerated: an errored instance stays in the reconciler's
        # ground truth (which only excludes state deleted), so nothing
        # repairs the ledger or the placement row until hard delete.
        self.inst.place_instance(self.node2)
        self.inst.state = instance.Instance.STATE_CREATED_ERROR
        echoed, warnings, errors = self._release_failure_severities(
            self.inst._delete_globally)
        self.assertTrue(echoed)
        self.assertIn('Instance placement release failed', errors)
        self.assertEqual([], warnings)

    def test_a_failed_release_at_hard_delete_is_a_warning(self):
        # hard_delete() removes the instance's static row immediately
        # after the release, and the reconciler's ground truth joins
        # placement rows to that row, so even an errored instance stops
        # being counted. The startup reference reconciliation clears the
        # stale placement row.
        self.inst.place_instance(self.node2)
        self.inst.state = instance.Instance.STATE_CREATED_ERROR
        self.inst.state = instance.Instance.STATE_ERROR
        echoed, warnings, errors = self._release_failure_severities(
            self.inst.hard_delete)
        self.assertFalse(echoed)
        self.assertEqual(1, len(warnings))
        self.assertEqual([], errors)

    def test_hard_delete_releases_before_deleting_the_rows(self):
        # The release needs the instance's cpus, memory and disk spec,
        # which only exist while the static and attribute rows do.
        self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.inst.place_instance(self.node2)

        seen = {}
        real = self.mock_mariadb._mariadb_release_instance_placement

        def _watch(*args, **kwargs):
            seen['rows_present'] = (
                self.instance_uuid in self.mock_mariadb.instance_objects
                and self.instance_uuid in self.mock_mariadb.instance_attributes)
            seen['args'] = args
            return real(*args, **kwargs)

        with mock.patch('shakenfist.mariadb.release_instance_placement',
                        side_effect=_watch):
            self.inst.hard_delete()

        self.assertTrue(seen['rows_present'])
        self.assertEqual(
            (self.instance_uuid, 'unittest', 2, 2048, 8), seen['args'])
        self.assertEqual([], self._placed_on())

    def test_hard_delete_release_behind_delete_globally_is_a_noop(self):
        row = self.mock_mariadb.set_node_capacity(
            self.node2, limit_cpus=16, limit_memory_mb=16384,
            limit_disk_gb=100)
        self.inst.place_instance(self.node2)
        self.inst._delete_globally()

        released = []
        real = self.mock_mariadb._mariadb_release_instance_placement

        def _watch(*args, **kwargs):
            result = real(*args, **kwargs)
            released.append(result['released'])
            return result

        with mock.patch('shakenfist.mariadb.release_instance_placement',
                        side_effect=_watch):
            self.inst.hard_delete()

        self.assertEqual([False], released)
        self.assertEqual(0, row['used_cpus'])


class CapacityDenialDisclosureTestCase(base.ShakenFistTestCase):
    """A denial's figures do not reach the namespace that owns the instance.

    GET /instance/<ref>/events is gated on ownership alone, so anything
    evented against an instance is readable by a non-admin namespace.
    A denial's dimensions are the candidate node's own limit, used,
    held, cpu_load_1 and expected_demand, or the cluster's totals net
    of every namespace's claims -- which is the per-node detail
    external_api/placement.py gates on admin rights. So the instance
    gets the set level verdict and the node gets the figures (issue
    5111).
    """

    def test_a_tenant_summary_names_stages_and_counts_not_figures(self):
        denials = {
            'node-a': {
                'failing_stage': 'node',
                'dimensions': [{'dimension': 'cpus', 'limit': 16.0,
                                'used': 16.0, 'held': 2.0,
                                'cpu_load_1': 14.2, 'exceeded': True}],
                'claim': '',
                'demand_only': False,
            },
            'node-b': {
                'failing_stage': 'cluster',
                'dimensions': [{'dimension': 'memory_mb', 'limit': 65536.0,
                                'used': 65000.0, 'exceeded': True}],
                'claim': '',
                'demand_only': False,
            },
        }

        extra = instance.tenant_denial_extra(denials)

        self.assertEqual(
            {'candidates_refused': 2,
             'failing_stages': ['cluster', 'node'],
             'claims': [],
             'claim_dimensions': []},
            extra)
        # Nothing which could carry a figure, and no node names. The
        # two limits above are the node's own and the cluster's own, so
        # neither value may appear anywhere in the summary.
        self.assertNotIn('dimensions', extra)
        self.assertNotIn('denials', extra)
        self.assertNotIn('candidates', extra)
        self.assertNotIn('node-a', json.dumps(extra))
        self.assertNotIn('16.0', json.dumps(extra))
        self.assertNotIn('65536.0', json.dumps(extra))

    def test_a_tenant_summary_names_the_namespaces_own_claim(self):
        # The claim is the namespace's own ceiling, and the 403 body
        # already names it, so the record the instance carries and the
        # refusal the client reads stay the same fact (issue 4568).
        claim = '9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21'
        denials = {
            'node-a': {
                'failing_stage': 'claim',
                'dimensions': [{'dimension': 'cpus', 'limit': 4.0,
                                'used': 4.0, 'exceeded': True}],
                'claim': claim,
                'demand_only': False,
            },
            'node-b': {
                'failing_stage': 'claim',
                'dimensions': [],
                'claim': claim,
                'demand_only': False,
            },
        }

        extra = instance.tenant_denial_extra(denials)

        # And the claim's own figures, because every candidate was
        # refused by that claim: claim_capacity_error() publishes the
        # same limit and shortfall to the client in the 403 body, so
        # withholding them from the instance's own record would leave
        # the record and the refusal disagreeing about one fact while
        # hiding nothing from anybody (issue 4568). The selection is
        # claim_only_denial()'s, which is the 403's own.
        self.assertEqual(
            {'candidates_refused': 2,
             'failing_stages': ['claim'],
             'claims': [claim],
             'claim_dimensions': [{'dimension': 'cpus', 'limit': 4.0,
                                   'used': 4.0, 'exceeded': True}]},
            extra)

    def test_a_mixed_walk_publishes_no_claim_figures(self):
        # A walk in which only some candidates were refused by the
        # claim is answered 507 with no figures at all, so the event
        # must not carry claim figures the response withheld -- the
        # same discriminator claim_only_denial() applies to the status
        # code. The claim uuid still rides along: "which claim was in
        # play" is not a figure.
        claim = '9c9d6c96-1dc7-4f53-9f50-7b9e3a1c6a21'
        extra = instance.tenant_denial_extra({
            'node-a': {
                'failing_stage': 'claim',
                'dimensions': [{'dimension': 'cpus', 'limit': 4.0,
                                'used': 4.0, 'exceeded': True}],
                'claim': claim,
                'demand_only': False,
            },
            'node-b': {
                'failing_stage': 'node',
                'dimensions': [{'dimension': 'cpus', 'limit': 16.0,
                                'used': 16.0, 'exceeded': True}],
                'claim': '',
                'demand_only': False,
            },
        })

        self.assertEqual(
            {'candidates_refused': 2,
             'failing_stages': ['claim', 'node'],
             'claims': [claim],
             'claim_dimensions': []},
            extra)

    def test_an_empty_denials_dict_summarises_to_nothing_refused(self):
        # Every key present even with nothing to say, so a reader has
        # one convention to handle rather than two.
        self.assertEqual(
            {'candidates_refused': 0, 'failing_stages': [],
             'claims': [], 'claim_dimensions': []},
            instance.tenant_denial_extra({}))

    def test_a_denial_carrying_no_stage_does_not_publish_a_null_stage(self):
        # A stage is always set today, but a None would otherwise reach
        # sorted() and raise mid-refusal, turning a 507 into a 500.
        extra = instance.tenant_denial_extra({
            'node-a': {'failing_stage': None, 'dimensions': [],
                       'claim': None, 'demand_only': False}})

        self.assertEqual(
            {'candidates_refused': 1, 'failing_stages': [],
             'claims': [], 'claim_dimensions': []}, extra)


class CapacityDenialEventTargetsTestCase(base.ShakenFistTestCase):
    """The walk's own refusal events are split by audience."""

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )
        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'cirros', self.instance_uuid, cpus=2, memory=2048,
            disk_spec=[{'base': 'cirros', 'size': 8}],
            set_state=instance.Instance.STATE_CREATED)
        self.inst = instance.Instance.from_db(self.instance_uuid)
        self.node2 = self.mock_mariadb.node_uuids['node2']

    def _refuse_everywhere(self):
        def refuse(node, enforce_demand=True):
            raise exceptions.CapacityAdmissionDenied(
                'node',
                [{'dimension': 'cpus', 'limit': 16.0, 'used': 16.0,
                  'requested': 2.0, 'exceeded': True,
                  'cpu_load_1': 14.2}])
        return refuse

    def test_the_instances_refusal_event_carries_no_dimensions(self):
        with mock.patch.object(self.inst, 'place_instance',
                               side_effect=self._refuse_everywhere()):
            with mock.patch('shakenfist.instance.add_event_multi') as events:
                chosen, denials = self.inst.place_on_candidates(
                    [self.node2],
                    'schedule candidate refused by capacity guard',
                    namespace=self.inst.namespace,
                    shape=self.inst._capacity_claim)

        self.assertIsNone(chosen)

        tenant = [c for c in events.call_args_list
                  if c.args[1] == [self.inst]]
        self.assertEqual(1, len(tenant))
        self.assertEqual(
            {'node': self.node2, 'failing_stage': 'node',
             'claim_dimensions': [], 'enforce_demand': True},
            tenant[0].kwargs['extra'])
        # And it is the half which stays off the log stream. Not a
        # tidiness point: tools/ci_headroom_report.py censuses this
        # message out of Loki by message alone and tallies each
        # occurrence's dimensions, so a second echo here would double
        # every count and report half the denials as having had no
        # dimensions recorded. The echo belongs on the copy with the
        # figures on it, which is the node's below.
        self.assertTrue(tenant[0].kwargs['suppress_event_logging'])

        # But the figures are still recorded -- against the node, whose
        # event log is admin-only.
        admin = [c for c in events.call_args_list
                 if c.args[1] == [(ObjectType.NODE, self.node2)]]
        self.assertEqual(1, len(admin))
        self.assertFalse(
            admin[0].kwargs.get('suppress_event_logging', False),
            'the node\'s copy is the one which keeps the Loki echo, '
            'because it is the one carrying the dimensions')
        self.assertEqual(
            str(self.inst.uuid), admin[0].kwargs['extra']['instance'])
        self.assertEqual(
            denials[self.node2]['dimensions'],
            admin[0].kwargs['extra']['dimensions'])

    def test_the_demand_waiver_event_is_set_level(self):
        # The waiver event used to publish the whole denials dict and
        # the candidate list against the instance.
        def refuse_on_demand(node, enforce_demand=True):
            if enforce_demand:
                raise exceptions.CapacityAdmissionDenied(
                    'node',
                    [{'dimension': 'cpus', 'limit': 16.0, 'used': 0.0,
                      'requested': 2.0, 'exceeded': False},
                     {'dimension': 'demand', 'limit': 6.0, 'used': 9.2,
                      'requested': 2.5, 'exceeded': True}])

        with mock.patch.object(self.inst, 'place_instance',
                               side_effect=refuse_on_demand):
            with mock.patch('shakenfist.instance.add_event_multi') as events:
                chosen, _ = self.inst.place_on_candidates(
                    [self.node2],
                    'schedule candidate refused by capacity guard',
                    namespace=self.inst.namespace,
                    shape=self.inst._capacity_claim)

        self.assertEqual(self.node2, chosen)
        waivers = [
            c for c in events.call_args_list
            if c.args[2].startswith('no candidate admitted and some refused')]
        self.assertEqual(1, len(waivers))
        self.assertEqual(
            {'candidates_refused': 1, 'failing_stages': ['node'],
             'claims': [], 'claim_dimensions': []},
            waivers[0].kwargs['extra'])


class InstanceHoldConsumingWalkTestCase(base.ShakenFistTestCase):
    """The candidate walk consumes a shape its namespace has booked.

    The walk resolves the namespace's unconsumed bookings against the
    candidate list it was given, brings the candidates carrying one to
    the front, and threads the chosen booking into the admission. The
    reorder is a preference like the list itself: the guarded UPDATE is
    still the decision, and a booking taken by another create between
    the two is not a capacity refusal.

    These tests run the real walk against the mocked database, so the
    counters and the hold rows they assert over are the ones the
    admission actually moved.

    The tests from ``_pinned()`` down are the other way into the same
    walk: a booking the caller has already resolved and asked for by
    name. That is not the implicit walk with a head start. It consumes
    the booking it names on the node that booking sits on or it does not
    place at all -- nothing else on the node is a fallback, there is no
    second candidate, and a booking which has gone by the time the
    transaction runs is reported rather than quietly replaced with an
    unheld placement.
    """

    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'cirros', self.instance_uuid, cpus=2, memory=2048,
            disk_spec=[{'base': 'cirros', 'size': 8}],
            set_state=instance.Instance.STATE_CREATED)
        self.inst = instance.Instance.from_db(self.instance_uuid)

        self.node2 = self.mock_mariadb.node_uuids['node2']
        self.node3 = self.mock_mariadb.node_uuids['node3']
        self.node4 = self.mock_mariadb.node_uuids['node4']
        self.candidates = [self.node2, self.node3, self.node4]

        # A claim with room to spare, so nothing here is refused by the
        # namespace's own ceiling -- a booking binds a node, and this
        # suite is about that and not about the claim guard.
        self.claim = self.mock_mariadb.set_namespace_claim(
            'unittest', limit_cpus=16, limit_memory_mb=65536,
            limit_disk_gb=500)

    def _walk(self, candidates=None, refusal='refused'):
        return self.inst.place_on_candidates(
            candidates if candidates is not None else self.candidates,
            refusal, namespace=self.inst.namespace,
            shape=self.inst._capacity_claim)

    def _sized(self, node, cpus=2, memory_mb=2048, disk_gb=8):
        """A node whose limits are exactly one instance of this shape."""
        return self.mock_mariadb.set_node_capacity(
            node, limit_cpus=cpus, limit_memory_mb=memory_mb,
            limit_disk_gb=disk_gb)

    def _full(self, node):
        return self.mock_mariadb.set_node_capacity(node)

    def _book(self, node, cpus=2, memory_mb=2048, disk_gb=8):
        """Book one shape onto a node and return its hold uuid."""
        result = mariadb.book_claim_holds(
            self.claim['uuid'], [{'node_uuid': node, 'cpus': cpus,
                                  'memory_mb': memory_mb,
                                  'disk_gb': disk_gb}])
        self.assertTrue(result['booked'], result)
        return result['holds'][0]['uuid']

    def _hold(self, hold_uuid):
        return self.mock_mariadb.namespace_claim_holds[hold_uuid]

    def test_a_matching_hold_promotes_its_candidate_and_is_consumed(self):
        """A booking on the third candidate places the create there.

        Every node is sized to exactly this instance and the third is
        wholly booked, so an unheld create fits nowhere and the only way
        this create is placed at all is by consuming the booking on the
        node its holder reserved. That is also the case the guard's
        dropped request term exists for: the node's used + held already
        equals its limit.
        """
        for node in self.candidates:
            self._sized(node)
        hold = self._book(self.node4)
        row = self.mock_mariadb.node_capacity[self.node4]
        self.assertEqual(
            (row['limit_cpus'], row['limit_memory_mb'],
             row['limit_disk_gb']),
            (row['used_cpus'] + row['held_cpus'],
             row['used_memory_mb'] + row['held_memory_mb'],
             row['used_disk_gb'] + row['held_disk_gb']))

        attempts = []
        real = self.inst.place_instance

        def _watch(node, enforce_demand=True, **kwargs):
            attempts.append((node, kwargs.get('hold_uuid', '')))
            return real(node, enforce_demand=enforce_demand, **kwargs)

        with mock.patch.object(self.inst, 'place_instance',
                               side_effect=_watch):
            with mock.patch('shakenfist.instance.add_event_multi'):
                chosen, denials = self._walk()

        self.assertEqual(self.node4, chosen)
        # The booking-bearing candidate was tried first and nothing
        # else was tried at all, with the booking threaded into it.
        self.assertEqual([(self.node4, hold)], attempts)
        self.assertEqual({}, denials)
        # The booking is consumed by this instance...
        self.assertEqual(self.instance_uuid, self._hold(hold)['instance_uuid'])
        # ... the room moved rather than being charged twice ...
        self.assertEqual(2, row['used_cpus'])
        self.assertEqual(0, row['held_cpus'])
        self.assertEqual(2, row['used_cpus'] + row['held_cpus'])
        # ... and a reader of the instance can see which booking it took.
        self.assertEqual(hold, self.inst.placement['hold'])
        self.assertEqual(self.node4, self.inst.placement['node'])

    def _strand(self):
        """Drop the instance's placement references, keeping its booking.

        Written straight into the mock's reference store because no API
        produces this: it is the state hard_delete()'s backstop exists
        for -- the node's capacity row gone, the placement record lost,
        or an earlier delete that got half way -- reached here without
        having to stage one of those failures.
        """
        for key in [key for key, ref
                    in self.mock_mariadb.object_references.items()
                    if ref.relationship == RelationshipType.INSTANCE_LOCATION
                    and ref.target_uuid == self.instance_uuid]:
            del self.mock_mariadb.object_references[key]

    def _consume(self, node):
        """Place this instance on a node by consuming a booking there."""
        self._sized(node)
        hold = self._book(node)
        with mock.patch('shakenfist.instance.add_event_multi'):
            chosen, _ = self._walk([node])
        self.assertEqual(node, chosen)
        self.assertEqual(self.instance_uuid, self._hold(hold)['instance_uuid'])
        return hold

    def test_hard_delete_clears_a_booking_with_no_placement_left(self):
        # The backstop. A booking naming an instance is filtered out of
        # every read of a spendable booking, so one left behind by a
        # delete that lost its placement rows is room owed to the claim
        # which the claim can never spend. The hold row names the
        # instance in a column of its own and is authority enough for
        # itself, so the clear does not need a reference row.
        hold = self._consume(self.node4)
        row = self.mock_mariadb.node_capacity[self.node4]
        self._strand()

        with mock.patch.object(self.inst, 'add_event'):
            result = self.inst._release_placement()

        self.assertEqual('', self._hold(hold)['instance_uuid'])
        self.assertEqual([hold],
                         [h['uuid'] for h in result['unconsumed_holds']])
        # No counter moved: the reference rows are the only record of
        # what was charged and there are none left to read, so released
        # stays False and the reconciler restates held_* from the row
        # this corrected.
        self.assertFalse(result['released'])
        self.assertEqual(2, row['used_cpus'])
        self.assertEqual(0, row['held_cpus'])

    def test_hard_delete_clears_a_stranded_booking_under_a_lapsed_claim(self):
        # The claim gate belongs to the paths which move a counter, not
        # to this one: mariadb._probe_release_rows() does not read the
        # claim at all when no node is located. A delete which happens
        # to fall after the claim lapsed must therefore still take the
        # instance's name off the booking -- the expiry sweep collects a
        # lapsed claim's holds, and one still naming a hard-deleted
        # instance is exactly what this clear stops it tripping over.
        #
        # Here because a mock which gated this on an active claim would
        # answer the backstop's own case wrongly while every test above
        # stayed green: they all run under a live claim.
        hold = self._consume(self.node4)
        self._strand()
        self.mock_mariadb.namespace_claims[
            self.claim['uuid']]['expires_at'] = time.time() - 1
        self.assertIsNone(
            self.mock_mariadb._claim_for_namespace('unittest'))

        with mock.patch.object(self.inst, 'add_event'):
            result = self.inst._release_placement()

        self.assertEqual('', self._hold(hold)['instance_uuid'])
        self.assertEqual([hold],
                         [h['uuid'] for h in result['unconsumed_holds']])

    def test_a_named_release_leaves_another_nodes_stranded_booking(self):
        # A named node filters the booking read as it filters the
        # located rows, so a release naming one node does not reach past
        # it. Only the unnamed sweep hard_delete() runs asks about every
        # node this instance booked on.
        hold = self._consume(self.node4)
        self._strand()

        with mock.patch.object(self.inst, 'add_event'):
            result = self.inst._release_placement(node_uuid=self.node3)

        self.assertEqual(self.instance_uuid, self._hold(hold)['instance_uuid'])
        self.assertEqual([], result['unconsumed_holds'])

    def test_a_consuming_move_leaves_exactly_one_booking_consumed(self):
        """The redirect of a held create onto a node which carries one.

        Both halves of the admission have something to act on -- a
        booking to take on the node being arrived at and one this
        instance already consumed on the node being left -- and only one
        of them may act. Two hold rows naming one instance leave the
        pair of nodes charged one request short for the life of the
        instance, in a state the reconciler's own fold agrees with, so
        the sum over the pair is the only thing that can say so.

        Driven through the double because the double mirrors both
        statements: this is the caller-level reach of the same fact the
        live suite asserts against real columns.
        """
        self._sized(self.node2)
        self._sized(self.node3)
        leaving = self._book(self.node2)
        arriving = self._book(self.node3)

        with mock.patch('shakenfist.instance.add_event_multi'):
            chosen, denials = self._walk([self.node2])
        self.assertEqual(self.node2, chosen)
        self.assertEqual({}, denials)
        self.assertEqual(self.instance_uuid,
                         self._hold(leaving)['instance_uuid'])

        def charge(node):
            row = self.mock_mariadb.node_capacity[node]
            return (row['used_cpus'] + row['held_cpus'],
                    row['used_memory_mb'] + row['held_memory_mb'],
                    row['used_disk_gb'] + row['held_disk_gb'])

        before = (charge(self.node2), charge(self.node3))

        with mock.patch('shakenfist.instance.add_event_multi'):
            chosen, denials = self._walk([self.node3])
        self.assertEqual(self.node3, chosen)
        self.assertEqual({}, denials)

        # Exactly one booking is consumed, and it is the one on the node
        # the instance is now on.
        self.assertEqual(self.instance_uuid,
                         self._hold(arriving)['instance_uuid'])
        self.assertEqual('', self._hold(leaving)['instance_uuid'])
        # The booking it gave up stayed on the node its holder booked
        # it on, where the next create in this namespace can take it.
        self.assertEqual(self.node2, self._hold(leaving)['node_uuid'])
        self.assertEqual(arriving, self.inst.placement['hold'])
        # Nothing moved off the pair, and each node's counters moved
        # the way they were meant to rather than netting out.
        self.assertEqual(before, (charge(self.node2), charge(self.node3)))
        self.assertEqual(
            (0, 2), (self.mock_mariadb.node_capacity[self.node2]['used_cpus'],
                     self.mock_mariadb.node_capacity[self.node2]['held_cpus']))
        self.assertEqual(
            (2, 0), (self.mock_mariadb.node_capacity[self.node3]['used_cpus'],
                     self.mock_mariadb.node_capacity[self.node3]['held_cpus']))

    def test_the_same_create_with_no_holds_takes_the_first_candidate(self):
        """The contrast case: nothing booked, so the ranking decides."""
        for node in self.candidates:
            self._sized(node)

        with mock.patch('shakenfist.instance.add_event_multi'):
            chosen, denials = self._walk()

        self.assertEqual(self.node2, chosen)
        self.assertEqual({}, denials)
        self.assertNotIn('hold', self.inst.placement)

    def test_a_namespace_with_no_holds_walks_an_identical_list(self):
        """The regression guard for every create in the cluster.

        A namespace which has booked nothing must see the candidate
        list it was given, element for element and in order. Asserted
        on the walk itself rather than on where the create landed: a
        reorder which happened to leave the winner unchanged would
        still have defeated the scheduler's deliberate spread
        (shakenfist#3937) for every create in the cluster, and nothing
        would fail.
        """
        attempts = []

        def refuse_on_cpus(node, enforce_demand=True, **kwargs):
            attempts.append((node, kwargs.get('hold_uuid', '')))
            raise exceptions.CapacityAdmissionDenied(
                'node',
                [{'dimension': 'cpus', 'limit': 16.0, 'used': 16.0,
                  'requested': 2.0, 'exceeded': True}])

        with mock.patch.object(self.inst, 'place_instance',
                               side_effect=refuse_on_cpus):
            with mock.patch('shakenfist.instance.add_event_multi'):
                chosen, denials = self._walk()

        self.assertIsNone(chosen)
        self.assertEqual(
            [(node, '') for node in self.candidates], attempts)
        self.assertEqual(3, len(denials))

    def test_an_unclaimed_namespace_walks_an_identical_list(self):
        """And so does a namespace with no claim at all.

        The same assertion with the claim removed, because the two are
        different reads: a namespace with an active claim and nothing
        booked is answered by the hold select, and one with no claim is
        answered before the holds table is consulted at all.
        """
        self.mock_mariadb.namespace_claims.clear()
        attempts = []

        def refuse_on_cpus(node, enforce_demand=True, **kwargs):
            attempts.append((node, kwargs.get('hold_uuid', '')))
            raise exceptions.CapacityAdmissionDenied(
                'node',
                [{'dimension': 'cpus', 'limit': 16.0, 'used': 16.0,
                  'requested': 2.0, 'exceeded': True}])

        with mock.patch.object(self.inst, 'place_instance',
                               side_effect=refuse_on_cpus):
            with mock.patch('shakenfist.instance.add_event_multi'):
                chosen, denials = self._walk()

        self.assertIsNone(chosen)
        self.assertEqual(
            [(node, '') for node in self.candidates], attempts)

    def test_the_reorder_preserves_the_list_when_nothing_is_booked(self):
        """The reorder itself, asserted directly on the two groups.

        The walk above proves the list it took; this proves the
        function cannot reorder what it has no reason to, and that the
        reordered list is a permutation with every candidate on it
        exactly once when it does.
        """
        self.assertEqual(
            self.candidates,
            instance.hold_ordered_candidates(self.candidates, {}))

        reordered = instance.hold_ordered_candidates(
            self.candidates, {self.node4: 'a-hold'})
        self.assertEqual([self.node4, self.node2, self.node3], reordered)
        self.assertEqual(sorted(self.candidates), sorted(reordered))

    def test_a_create_larger_than_every_hold_is_an_unheld_create(self):
        """A booking smaller than the request is not a match.

        It stays unconsumed, its node keeps its booked room, and the
        create is placed as any unheld create is -- on the first
        candidate with room.
        """
        for node in self.candidates:
            self.mock_mariadb.set_node_capacity(
                node, limit_cpus=16, limit_memory_mb=65536,
                limit_disk_gb=500)
        # One vCPU short on the node this create would otherwise have
        # been promoted to.
        hold = self._book(self.node4, cpus=1, memory_mb=4096, disk_gb=50)

        attempts = []
        real = self.inst.place_instance

        def _watch(node, enforce_demand=True, **kwargs):
            attempts.append((node, kwargs.get('hold_uuid', '')))
            return real(node, enforce_demand=enforce_demand, **kwargs)

        with mock.patch.object(self.inst, 'place_instance',
                               side_effect=_watch):
            with mock.patch('shakenfist.instance.add_event_multi'):
                chosen, denials = self._walk()

        self.assertEqual(self.node2, chosen)
        self.assertEqual([(self.node2, '')], attempts)
        self.assertNotIn('hold', self.inst.placement)
        # The booking is untouched: still unconsumed, still booked.
        self.assertEqual('', self._hold(hold)['instance_uuid'])
        self.assertEqual(
            1, self.mock_mariadb.node_capacity[self.node4]['held_cpus'])

    def test_the_smallest_fitting_hold_on_a_node_is_the_one_taken(self):
        """Best fit: the first row the read returns for a node.

        The read is ordered smallest first, so the walk takes the first
        booking it sees for a node and never sorts again. Booked
        largest first here, so an implementation which took the last
        row -- or the first *booked* row -- would take the wrong one and
        leave the large booking spent on a small create.
        """
        self._sized(self.node2, cpus=10, memory_mb=20480, disk_gb=100)
        big = self._book(self.node2, cpus=8, memory_mb=16384, disk_gb=80)
        small = self._book(self.node2, cpus=2, memory_mb=2048, disk_gb=8)

        with mock.patch('shakenfist.instance.add_event_multi'):
            chosen, _ = self._walk(candidates=[self.node2])

        self.assertEqual(self.node2, chosen)
        self.assertEqual(small, self.inst.placement['hold'])
        self.assertEqual(
            self.instance_uuid, self._hold(small)['instance_uuid'])
        self.assertEqual('', self._hold(big)['instance_uuid'])

    def _lose_the_race(self, node):
        """Resolve a booking on ``node`` which is gone by admission time.

        The resolution answers with a hold uuid the holds table does
        not have, which is what the guarded take sees when another
        create got there first: it matches no row, the transaction
        aborts, and the reply carries the hold stage rather than a
        capacity one.
        """
        lost = str(uuid.uuid4())
        rows = [{'uuid': lost, 'claim_uuid': self.claim['uuid'],
                 'namespace': 'unittest', 'cpus': 2, 'memory_mb': 2048,
                 'disk_gb': 8, 'node_uuid': node, 'instance_uuid': '',
                 'created_at': 1.0, 'updated_at': 1.0}]
        return lost, mock.patch(
            'shakenfist.mariadb.get_consumable_claim_holds',
            return_value=rows)

    def test_a_lost_race_falls_through_to_a_preferred_candidate(self):
        """A lost booking does not strand the create on its node.

        The create still gets its node's ordinary room, but only after
        every candidate the ranker preferred -- so when one of those
        admits, that is where the instance lands.
        """
        for node in self.candidates:
            self.mock_mariadb.set_node_capacity(
                node, limit_cpus=16, limit_memory_mb=65536,
                limit_disk_gb=500)
        lost, patcher = self._lose_the_race(self.node4)

        attempts = []
        real = self.inst.place_instance

        def _watch(node, enforce_demand=True, **kwargs):
            attempts.append((node, kwargs.get('hold_uuid', '')))
            return real(node, enforce_demand=enforce_demand, **kwargs)

        with patcher:
            with mock.patch.object(self.inst, 'place_instance',
                                   side_effect=_watch):
                with mock.patch('shakenfist.instance.add_event_multi'):
                    chosen, denials = self._walk()

        self.assertEqual(self.node2, chosen)
        # The promoted node was tried with its booking, and the walk
        # then carried on in the ranker's own order rather than
        # retrying it immediately.
        self.assertEqual(
            [(self.node4, lost), (self.node2, '')], attempts)
        # And the lost booking is not a refusal: nothing was said about
        # node4's room, so there is nothing to report about it.
        self.assertEqual({}, denials)

    def test_a_lost_race_retries_its_candidate_last_without_the_hold(self):
        """The retry is appended, not inserted.

        With every node the ranker preferred full, the promoted node is
        reached again at the end of the walk -- once, and with no
        booking -- and its ordinary room admits the create there.
        """
        self._full(self.node2)
        self._full(self.node3)
        self.mock_mariadb.set_node_capacity(
            self.node4, limit_cpus=16, limit_memory_mb=65536,
            limit_disk_gb=500)
        lost, patcher = self._lose_the_race(self.node4)

        attempts = []
        real = self.inst.place_instance

        def _watch(node, enforce_demand=True, **kwargs):
            attempts.append((node, kwargs.get('hold_uuid', '')))
            return real(node, enforce_demand=enforce_demand, **kwargs)

        with patcher:
            with mock.patch.object(self.inst, 'place_instance',
                                   side_effect=_watch):
                with mock.patch('shakenfist.instance.add_event_multi'):
                    chosen, denials = self._walk()

        self.assertEqual(self.node4, chosen)
        self.assertEqual(
            [(self.node4, lost), (self.node2, ''), (self.node3, ''),
             (self.node4, '')], attempts)
        # The two full nodes refused it; the lost booking still did not.
        self.assertEqual({self.node2, self.node3}, set(denials))
        self.assertNotIn('hold', self.inst.placement)

    def test_a_refused_unheld_retry_is_the_only_denial_recorded(self):
        """One entry per candidate, and only for a real refusal.

        The lost booking contributes nothing to ``denials`` -- its
        length is the refused count a 507 publishes -- but the unheld
        retry which follows it is an ordinary attempt, so when that is
        refused the candidate is recorded exactly once, at the stage
        which actually refused it.
        """
        for node in self.candidates:
            self._full(node)
        lost, patcher = self._lose_the_race(self.node4)

        attempts = []
        real = self.inst.place_instance

        def _watch(node, enforce_demand=True, **kwargs):
            attempts.append((node, kwargs.get('hold_uuid', '')))
            return real(node, enforce_demand=enforce_demand, **kwargs)

        with patcher:
            with mock.patch.object(self.inst, 'place_instance',
                                   side_effect=_watch):
                with mock.patch('shakenfist.instance.add_event_multi'):
                    chosen, denials = self._walk()

        self.assertIsNone(chosen)
        self.assertEqual(
            [(self.node4, lost), (self.node2, ''), (self.node3, ''),
             (self.node4, '')], attempts)
        self.assertEqual(3, len(denials))
        self.assertEqual('node', denials[self.node4]['failing_stage'])

    def test_an_unreadable_hold_select_propagates(self):
        """The read raises rather than making this an unheld create.

        Proceeding without the bookings would silently discard the
        guarantee a holder paid for, and an unreachable database is not
        a full cluster -- so it propagates, and the walk places nothing
        in the meantime.
        """
        for node in self.candidates:
            self._sized(node)

        with mock.patch(
                'shakenfist.mariadb.get_consumable_claim_holds',
                side_effect=exceptions.DatabaseUnavailable('no answer')):
            with mock.patch.object(self.inst, 'place_instance') as placed:
                with mock.patch('shakenfist.instance.add_event_multi'):
                    self.assertRaises(
                        exceptions.DatabaseUnavailable, self._walk)

        self.assertFalse(placed.called)

    def test_an_empty_candidate_list_asks_nothing(self):
        """No candidates, no question worth asking the database for."""
        with mock.patch(
                'shakenfist.mariadb.get_consumable_claim_holds') as read:
            with mock.patch('shakenfist.instance.add_event_multi'):
                chosen, denials = self._walk(candidates=[])

        self.assertIsNone(chosen)
        self.assertEqual({}, denials)
        self.assertFalse(read.called)

    def test_the_holds_are_resolved_once_for_both_passes(self):
        """One read, whichever pass places the instance.

        The demand waiver changes nothing about which bookings exist or
        which nodes carry them, so resolving again for the second pass
        would be a second read for no new information -- and both
        passes walk the same reordered list, or a held create could be
        placed on a booking-free node while its own booking sat unused.
        """
        # The booking-bearing node is refused on the demand clause
        # alone, and the node the ranker preferred is genuinely full --
        # which is the mixture the waiver exists for.
        self._full(self.node2)
        self.mock_mariadb.set_node_capacity(
            self.node4, limit_cpus=16, limit_memory_mb=65536,
            limit_disk_gb=500, expected_demand=9.2, demand_limit=6.0)
        hold = self._book(self.node4)

        attempts = []
        real = self.inst.place_instance

        def _watch(node, enforce_demand=True, **kwargs):
            attempts.append(
                (node, kwargs.get('hold_uuid', ''), enforce_demand))
            return real(node, enforce_demand=enforce_demand, **kwargs)

        reads = []
        real_read = mariadb.get_consumable_claim_holds

        def _watch_read(*args, **kwargs):
            rows = real_read(*args, **kwargs)
            reads.append(rows)
            return rows

        with mock.patch('shakenfist.mariadb.get_consumable_claim_holds',
                        side_effect=_watch_read):
            with mock.patch.object(self.inst, 'place_instance',
                                   side_effect=_watch):
                with mock.patch('shakenfist.instance.add_event_multi'):
                    chosen, _ = self._walk(
                        candidates=[self.node2, self.node4])

        self.assertEqual(self.node4, chosen)
        self.assertEqual(1, len(reads))
        # The second pass walked the same reordered list -- the booking
        # first -- and consumed the booking the single read resolved.
        self.assertEqual(
            [(self.node4, hold, True), (self.node2, '', True),
             (self.node4, hold, False)], attempts)

    def test_a_wholly_booked_node_refused_on_demand_keeps_the_waiver(self):
        """The waiver survives on the node a hold matters most on.

        A node whose spare room is entirely booked has ``used + held``
        equal to its limits -- which is the normal state for a held
        create, not an edge case. The allocation clauses pass there
        because a consuming create charges no request, so if the
        published detail charged one anyway all three dimensions would
        report exceeded, ``demand_only`` would read False, and a create
        the waiver would have placed on its own holder's node would be
        refused instead. That is the single-node lockout the waiver
        exists to prevent, arriving by the back door.
        """
        self.mock_mariadb.set_node_capacity(
            self.node4, limit_cpus=2, limit_memory_mb=2048,
            limit_disk_gb=8, expected_demand=9.2, demand_limit=6.0)
        hold = self._book(self.node4)
        # used + held is now exactly the node's limits on all three.
        row = self.mock_mariadb.node_capacity[self.node4]
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertEqual(row['limit_' + dimension],
                             row['used_' + dimension]
                             + row['held_' + dimension], dimension)
        self._full(self.node2)
        self._full(self.node3)

        with mock.patch('shakenfist.instance.add_event_multi'):
            chosen, denials = self._walk()

        self.assertEqual(self.node4, chosen)
        self.assertEqual(self.instance_uuid,
                         self._hold(hold)['instance_uuid'])
        # The first pass's refusal of that node named demand and
        # nothing else, which is what let the waiver fire.
        self.assertEqual('node', denials[self.node4]['failing_stage'])
        self.assertEqual(
            {'demand'},
            {d['dimension'] for d in denials[self.node4]['dimensions']
             if d['exceeded']})
        self.assertTrue(denials[self.node4]['demand_only'])
        # And the consumption moved room rather than adding it.
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertEqual(row['limit_' + dimension],
                             row['used_' + dimension]
                             + row['held_' + dimension], dimension)

    def test_an_unheld_create_on_a_booked_out_node_gets_no_waiver(self):
        """The other direction, through the same double.

        The same node and the same demand state, with no booking for
        this create to draw on. Its allocation clauses do charge the
        request, so they are exceeded, the refusal is not demand-only,
        and waiving demand would not have helped -- the room genuinely
        belongs to somebody else.
        """
        self.mock_mariadb.set_node_capacity(
            self.node4, limit_cpus=2, limit_memory_mb=2048,
            limit_disk_gb=8, expected_demand=9.2, demand_limit=6.0)
        # Booked by somebody else's claim, so this namespace resolves no
        # hold on it.
        other = self.mock_mariadb.set_namespace_claim(
            'someone-else', limit_cpus=16, limit_memory_mb=65536,
            limit_disk_gb=500)
        self.assertTrue(mariadb.book_claim_holds(
            other['uuid'], [{'node_uuid': self.node4, 'cpus': 2,
                             'memory_mb': 2048, 'disk_gb': 8}])['booked'])
        self._full(self.node2)
        self._full(self.node3)

        with mock.patch('shakenfist.instance.add_event_multi'):
            chosen, denials = self._walk()

        self.assertIsNone(chosen)
        self.assertEqual(
            {'cpus', 'memory_mb', 'disk_gb', 'demand'},
            {d['dimension'] for d in denials[self.node4]['dimensions']
             if d['exceeded']})
        self.assertFalse(denials[self.node4]['demand_only'])

    def _pinned(self, node, hold, refusal='refused'):
        return self.inst.place_on_candidates(
            [node], refusal, namespace=self.inst.namespace,
            shape=self.inst._capacity_claim, hold=hold)

    def test_the_named_booking_is_the_one_consumed(self):
        """Not the node's best fit, which is a different booking.

        The node carries two bookings this create fits inside, and the
        implicit walk would take the smaller of them. A caller which
        named the larger one gets the larger one: the resolution the
        implicit walk does is not run at all.
        """
        self._sized(self.node4, cpus=8, memory_mb=16384, disk_gb=100)
        small = self._book(self.node4)
        big = self._book(self.node4, cpus=4, memory_mb=8192, disk_gb=50)

        with mock.patch('shakenfist.instance.add_event_multi'):
            chosen, denials = self._pinned(self.node4, big)

        self.assertEqual(self.node4, chosen)
        self.assertEqual({}, denials)
        self.assertEqual(big, self.inst.placement['hold'])
        self.assertEqual(self.instance_uuid, self._hold(big)['instance_uuid'])
        # The booking the implicit walk would have preferred is untouched.
        self.assertEqual('', self._hold(small)['instance_uuid'])

    def test_no_bookings_are_resolved_for_a_pinned_walk(self):
        """The read the implicit walk opens with does not happen.

        The caller has resolved the reference already, and a second
        resolution here could only disagree with it.
        """
        self._sized(self.node4)
        hold = self._book(self.node4)

        with mock.patch('shakenfist.mariadb.get_consumable_claim_holds') as r:
            with mock.patch('shakenfist.instance.add_event_multi'):
                chosen, _ = self._pinned(self.node4, hold)

        self.assertEqual(self.node4, chosen)
        self.assertFalse(r.called)

    def test_a_capacity_refusal_on_the_pinned_node_is_an_ordinary_denial(self):
        """A booking is not a waiver of the node's other arithmetic.

        The node's own ledger is over its limit here -- a ground-truth
        write recorded a guest the guard never admitted -- so the
        allocation clauses refuse without ever charging this request,
        booking or no booking. What comes back is the refusal that node
        would give, at the stage which gave it, and that is the whole
        answer: a pinned walk has nowhere else to go.
        """
        self._sized(self.node4)
        hold = self._book(self.node4)
        self.mock_mariadb.node_capacity[self.node4]['used_cpus'] = 2

        with mock.patch('shakenfist.instance.add_event_multi'):
            chosen, denials = self._pinned(self.node4, hold)

        self.assertIsNone(chosen)
        self.assertEqual([self.node4], list(denials))
        self.assertEqual('node', denials[self.node4]['failing_stage'])
        # The booking is still there to be used when the ledger is
        # repaired: a refusal moves nothing.
        self.assertEqual('', self._hold(hold)['instance_uuid'])

    def test_a_lost_pinned_booking_is_recorded_and_not_retried_unheld(self):
        """The whole point of naming a booking.

        The node has room to spare, so an unheld attempt would be
        admitted -- and that is exactly what must not happen: a caller
        which named a booking did not ask to be placed without it. The
        walk makes one attempt, reports the lost take at its own stage
        so the caller can tell it from a node that was short of room,
        and places nothing.
        """
        self.mock_mariadb.set_node_capacity(
            self.node4, limit_cpus=16, limit_memory_mb=65536,
            limit_disk_gb=500)
        gone = str(uuid.uuid4())

        attempts = []
        real = self.inst.place_instance

        def _watch(node, enforce_demand=True, **kwargs):
            attempts.append((node, kwargs.get('hold_uuid', '')))
            return real(node, enforce_demand=enforce_demand, **kwargs)

        with mock.patch.object(self.inst, 'place_instance',
                               side_effect=_watch):
            with mock.patch('shakenfist.instance.add_event_multi'):
                chosen, denials = self._pinned(self.node4, gone)

        self.assertIsNone(chosen)
        self.assertEqual([(self.node4, gone)], attempts)
        self.assertEqual(
            instance.HOLD_DENIAL_STAGE,
            denials[self.node4]['failing_stage'])
        # Nothing was placed and nothing was charged.
        self.assertNotIn('node', self.inst.placement)
        self.assertEqual(
            0, self.mock_mariadb.node_capacity[self.node4]['used_cpus'])

    def test_more_than_one_candidate_with_a_named_booking_raises(self):
        """A booking promises a shape on a node, so there is one node.

        Raised rather than resolved to the first or to the booking's own
        node: both are guesses, and one of them would ask a node to
        consume a booking that was never made on it.
        """
        self._sized(self.node4)
        hold = self._book(self.node4)

        self.assertRaises(
            ValueError, self.inst.place_on_candidates,
            self.candidates, 'refused', namespace=self.inst.namespace,
            shape=self.inst._capacity_claim, hold=hold)


class InstancePortAllocationTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c',
            DISK_BUS='virtio',
            ZONE='sfzone',
            NODE_NAME='node01',
        )

        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        self.gmov = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version', return_value=6)
        self.mock_gmov = self.gmov.start()
        self.addCleanup(self.gmov.stop)

        # Object reference grouping asks who is making the request, which
        # outside of a Flask request context has no answer.
        self.request_namespace = mock.patch(
            'shakenfist.schema.object_reference.request_namespace',
            return_value='system')
        self.mock_request_namespace = self.request_namespace.start()
        self.addCleanup(self.request_namespace.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'ports-test', self.instance_uuid,
            video={'memory': 16384, 'model': 'cirrus', 'vdi': 'spice'},
            set_state=instance.Instance.STATE_CREATED)
        self.inst = instance.Instance.from_db(self.instance_uuid)

        self.consumed = mock.patch(
            'shakenfist.mariadb.get_consumed_ports_for_node', return_value=[])
        self.mock_consumed = self.consumed.start()
        self.addCleanup(self.consumed.stop)

    def _fake_sockets(self):
        """Replace probe sockets with mocks and record them in order."""
        created = []

        def _make(*args, **kwargs):
            s = mock.MagicMock()
            created.append(s)
            return s

        return mock.patch(
            'shakenfist.instance.socket.socket', side_effect=_make), created

    @mock.patch('shakenfist.instance.random.randint',
                side_effect=[40000, 40000, 40001, 40000, 40001, 40002])
    def test_sibling_draws_are_mutually_exclusive(self, mock_randint):
        # Issue 3897: the three draws for one instance must exclude each
        # other, not just the ports already persisted for the node. The
        # forced randint sequence repeats each port before offering a
        # fresh one, so an allocator without sibling exclusion would
        # return a duplicate.
        patcher, _ = self._fake_sockets()
        with patcher:
            self.inst.allocate_instance_ports()

        self.assertEqual(
            {'console_port': 40000, 'vdi_port': 40001, 'vdi_tls_port': 40002},
            self.inst.ports)

    def test_node_consumed_ports_are_excluded(self):
        self.mock_consumed.return_value = [40000, 40001]
        patcher, _ = self._fake_sockets()
        with patcher, mock.patch(
                'shakenfist.instance.random.randint',
                side_effect=[40000, 40001, 40002, 40003, 40004]):
            self.inst.allocate_instance_ports()

        self.assertEqual(
            {'console_port': 40002, 'vdi_port': 40003, 'vdi_tls_port': 40004},
            self.inst.ports)

    def test_bind_collision_selects_another_port(self):
        sockets = []

        def _make(*args, **kwargs):
            s = mock.MagicMock()
            if not sockets:
                s.bind.side_effect = OSError('port in use')
            sockets.append(s)
            return s

        with mock.patch('shakenfist.instance.socket.socket',
                        side_effect=_make), \
                mock.patch('shakenfist.instance.random.randint',
                           side_effect=[40000, 40001, 40002, 40003]):
            self.inst.allocate_instance_ports()

        self.assertEqual(
            {'console_port': 40001, 'vdi_port': 40002, 'vdi_tls_port': 40003},
            self.inst.ports)
        for s in sockets:
            s.close.assert_called_once_with()

    def test_probe_sockets_held_until_ports_persisted(self):
        # The probe sockets must stay bound until the allocation is
        # persisted, so concurrent allocations on the node cannot
        # interleave into the same gap.
        patcher, sockets = self._fake_sockets()
        closed_before_write = []
        real_set = self.inst._db_set_attribute

        def _watch(attribute, value, **kwargs):
            if attribute == 'ports':
                closed_before_write.extend(
                    s for s in sockets if s.close.called)
            return real_set(attribute, value, **kwargs)

        with patcher, mock.patch.object(
                self.inst, '_db_set_attribute', side_effect=_watch):
            self.inst.allocate_instance_ports()

        self.assertEqual(3, len(sockets))
        self.assertEqual([], closed_before_write)
        for s in sockets:
            s.close.assert_called_once_with()

    def test_existing_ports_are_preserved(self):
        self.inst.ports = {
            'console_port': 31000, 'vdi_port': 31001, 'vdi_tls_port': 31002}
        with mock.patch('shakenfist.instance.socket.socket') as mock_socket:
            self.inst.allocate_instance_ports()

        mock_socket.assert_not_called()
        self.assertEqual(
            {'console_port': 31000, 'vdi_port': 31001, 'vdi_tls_port': 31002},
            self.inst.ports)

    def test_no_tls_port_for_non_spice_vdi(self):
        other_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'vnc-test', other_uuid,
            video={'memory': 16384, 'model': 'cirrus', 'vdi': 'vnc'},
            set_state=instance.Instance.STATE_CREATED)
        other = instance.Instance.from_db(other_uuid)

        patcher, sockets = self._fake_sockets()
        with patcher:
            other.allocate_instance_ports()

        self.assertEqual(
            {'console_port', 'vdi_port'}, set(other.ports.keys()))
        self.assertEqual(2, len(sockets))
