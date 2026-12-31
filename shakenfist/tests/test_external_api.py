import base64
import json
import logging
import re
from unittest import mock
from uuid import uuid4

import bcrypt
from shakenfist_utilities import api as sf_api

from shakenfist.artifact import Artifact
from shakenfist.artifact import BLOB_URL
from shakenfist.baseobject import DatabaseBackedObject as dbo
from shakenfist.baseobject import NoopLock
from shakenfist.baseobject import State
from shakenfist import constants
from shakenfist import exceptions
from shakenfist.config import BaseSettings
from shakenfist.config import SFConfig
from shakenfist.external_api import app as external_api
from shakenfist.external_api import auth as api_auth
from shakenfist.external_api import base as api_base
from shakenfist.external_api import instance as api_instance
from shakenfist import instance
from shakenfist import mariadb
from shakenfist.namespace_claim import ClaimRefused
from shakenfist import scheduler
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB


class FakeResponse:
    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text

    def json(self):
        return json.loads(self.text)


class FakeScheduler:
    def find_candidates(self, *args, **kwargs):
        return scheduler.PlacementCandidates(
            candidates=['a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d'],
            dropped_at={})


class BaseFakeObject:
    def __init__(self, state=None):
        self._state = state

    @property
    def state(self):
        if isinstance(self._state, list):
            s = self._state[0]
            self._state = self._state[1:]
            return State(value=s, update_time=1)
        else:
            return State(value=self._state, update_time=1)

    @state.setter
    def state(self, state):
        self._state = state

    def unique_label(self):
        return ('instance', self.uuid)

    def delete(self):
        pass


class FakeInstance(BaseFakeObject):
    object_type = ObjectType.INSTANCE

    def __init__(self, uuid=None, namespace=None,
                 state=dbo.STATE_CREATED, power_state='on',
                 placement='node1'):
        super().__init__(state)

        self.uuid = uuid
        self.namespace = namespace
        self.power_state = {'power_state': power_state}
        self.placement = {'node': placement}
        self.version = 2
        self.interfaces = []
        self.last_cluster_operation = None

    def add_event(self, eventtype, message, duration=None, extra=None,
                  suppress_event_logging=False, log_as_error=False,
                  log_as_debug=False):
        ...

    def get_lock_attr(self, name, op, global_scope=True, timeout=10):
        return NoopLock()

    def enqueue_delete(self):
        ...


class FakeNetwork(BaseFakeObject):
    object_type = ObjectType.NETWORK

    def __init__(self, uuid=None, vxid=None, namespace=None,
                 name=None, netblock=None, state=dbo.STATE_CREATED):
        super().__init__(state)
        self.uuid = uuid
        self.vxid = vxid
        self.namespace = namespace
        self.name = name
        self.netblock = netblock
        self.version = 2
        self.provide_nat = True

    def is_dead(self):
        return False

    def remove_dnsmasq(self):
        pass

    def networkinterfaces(self):
        return []


def _encode_key(key):
    return str(base64.b64encode(bcrypt.hashpw(
               key.encode('utf-8'), bcrypt.gensalt())), 'utf-8')


class ExternalApiTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()

        self.recorded_op = mock.patch('shakenfist.util.general.RecordedOperation')
        self.recorded_op.start()
        self.addCleanup(self.recorded_op.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.scheduler = mock.patch('shakenfist.scheduler.Scheduler', FakeScheduler)
        self.mock_scheduler = self.scheduler.start()
        self.addCleanup(self.scheduler.stop)

        external_api.TESTING = True
        external_api.app.testing = True
        external_api.app.debug = False

        external_api.app.logger.setLevel(logging.DEBUG)
        logging.root.setLevel(logging.DEBUG)

        fake_config = SFConfig(
            NODE_NAME='node1',
            NODE_UUID='a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d',
        )
        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        # The client must be created after all the mocks, or the mocks are not
        # correctly applied.
        self.client = external_api.app.test_client()

        self.mock_mariadb.create_namespace('system', 'key1', 'bar')
        resp = self.client.post(
            '/auth', data=json.dumps({'namespace': 'system', 'key': 'bar'}))
        self.assertEqual(200, resp.status_code)
        self.auth_token = 'Bearer %s' % resp.get_json()['access_token']

        self.mock_mariadb.create_namespace('two', 'key1', 'space')
        resp = self.client.post(
            '/auth', data=json.dumps({'namespace': 'two', 'key': 'space'}))
        self.assertEqual(200, resp.status_code)
        self.auth_token_two = 'Bearer %s' % resp.get_json()['access_token']


class ExternalApiGeneralTestCase(ExternalApiTestCase):
    def setUp(self):
        super(ExternalApiTestCase, self).setUp()

        self.recorded_op = mock.patch(
            'shakenfist.util.general.RecordedOperation')
        self.recorded_op.start()
        self.addCleanup(self.recorded_op.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.scheduler = mock.patch(
            'shakenfist.scheduler.Scheduler', FakeScheduler)
        self.mock_scheduler = self.scheduler.start()
        self.addCleanup(self.scheduler.stop)

        external_api.TESTING = True
        external_api.app.testing = True
        external_api.app.debug = False

        external_api.app.logger.setLevel(logging.DEBUG)
        logging.root.setLevel(logging.DEBUG)

        fake_config = SFConfig(
            NODE_NAME='node1',
            NODE_UUID='a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d',
        )
        self.config = mock.patch('shakenfist.instance.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

        # The client must be created after all the mocks, or the mocks are not
        # correctly applied.
        self.client = external_api.app.test_client()

        self.mock_mariadb.create_namespace('system', 'key1', 'bar')
        resp = self.client.post(
            '/auth', data=json.dumps({'namespace': 'system', 'key': 'bar'}))
        self.assertEqual(200, resp.status_code)
        self.auth_token = 'Bearer %s' % resp.get_json()['access_token']

        self.mock_mariadb.create_namespace('two', 'key1', 'space')
        resp = self.client.post(
            '/auth', data=json.dumps({'namespace': 'two', 'key': 'space'}))
        self.assertEqual(200, resp.status_code)
        self.auth_token_two = 'Bearer %s' % resp.get_json()['access_token']

        self.mock_mariadb.create_namespace('three', 'key1', 'pass')
        resp = self.client.post(
            '/auth', data=json.dumps({'namespace': 'three', 'key': 'pass'}))
        self.assertEqual(200, resp.status_code)
        self.auth_token_three = 'Bearer %s' % resp.get_json()['access_token']

        self.mock_mariadb.create_namespace('foo', 'key1', 'bar')

    def test_get_root(self):
        resp = self.client.get('/')
        self.assertTrue('Shaken Fist REST API service' in
                        resp.get_data().decode('utf-8'))
        self.assertEqual(200, resp.status_code)
        self.assertEqual('text/html; charset=utf-8', resp.content_type)

    def test_get_instance(self):
        self.mock_mariadb.create_instance('barry')
        self.mock_mariadb.create_instance('alice')
        self.mock_mariadb.create_instance('bob')

        # Instance by name
        resp = self.client.get('/instances/barry',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(200, resp.status_code)
        self.assertEqual('application/json', resp.content_type)
        self.assertEqual('12345678-1234-4321-8234-000000000001',
                         resp.get_json().get('uuid'))

        resp = self.client.get('/instances/bob',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(200, resp.status_code)
        self.assertEqual('application/json', resp.content_type)
        self.assertEqual('12345678-1234-4321-8234-000000000003',
                         resp.get_json().get('uuid'))

        # Instance by name - WRONG
        resp = self.client.get('/instances/bazza',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(404, resp.status_code)

        # Instance by UUID
        resp = self.client.get('/instances/12345678-1234-4321-8234-000000000003',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(200, resp.status_code)
        self.assertEqual('application/json', resp.content_type)
        self.assertEqual('12345678-1234-4321-8234-000000000003',
                         resp.get_json().get('uuid'))

        # Instance by UUID - WRONG
        resp = self.client.get('/instances/12345678-1234-4321-1234-111111111111',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(404, resp.status_code)

    def test_get_instance_by_namespace(self):
        self.mock_mariadb.create_instance('barry')
        self.mock_mariadb.create_instance('barry', namespace='two')
        self.mock_mariadb.create_instance('bob', namespace='two')

        # Instance by name
        resp = self.client.get('/instances/barry',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(400, resp.status_code)
        self.assertEqual('application/json', resp.content_type)
        self.assertEqual(
            {'error': 'multiple instances have the name "barry" in namespace "system"',
             'status': 400},
            resp.get_json())

        resp = self.client.get('/instances/barry',
                               headers={'Authorization': self.auth_token_two})
        self.assertEqual(200, resp.status_code)
        self.assertEqual('application/json', resp.content_type)
        self.assertEqual('12345678-1234-4321-8234-000000000002',
                         resp.get_json().get('uuid'))

        resp = self.client.get('/instances/bob',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(200, resp.status_code)
        self.assertEqual('application/json', resp.content_type)
        self.assertEqual('12345678-1234-4321-8234-000000000003',
                         resp.get_json().get('uuid'))

        # Instance by name - WRONG name
        resp = self.client.get('/instances/bazza',
                               headers={'Authorization': self.auth_token_two})
        self.assertEqual(404, resp.status_code)

        # Instance by name - WRONG namespace
        resp = self.client.get('/instances/barry',
                               headers={'Authorization': self.auth_token_three})
        self.assertEqual(404, resp.status_code)

    def test_get_instance_metadata(self):
        self.mock_mariadb.create_instance('banana', metadata={'a': 'a', 'b': 'b'})
        resp = self.client.get(
            '/instances/12345678-1234-4321-8234-000000000001/metadata',
            headers={'Authorization': self.auth_token})
        self.assertEqual({'a': 'a', 'b': 'b'}, resp.get_json())
        self.assertEqual('application/json', resp.content_type)
        self.assertEqual(200, resp.status_code)

    def test_put_instance_metadata(self):
        self.mock_mariadb.create_instance('banana')
        # The key rides in the URL. Sending it in the body as well is
        # a body-path collision, which request validation refuses;
        # shakenfist_client's _set_metadata sends {'value': ...} and
        # nothing else.
        resp = self.client.put(
            '/instances/12345678-1234-4321-8234-000000000001/metadata/foo',
            headers={'Authorization': self.auth_token},
            data=json.dumps({
                'value': 'bar'
            }))
        self.assertEqual(None, resp.get_json())
        self.assertEqual(200, resp.status_code)
        self.assertEqual(
            {'foo': 'bar'},
            self.mock_mariadb.object_metadata[
                'instance/12345678-1234-4321-8234-000000000001']['metadata'])

    def test_post_instance_metadata(self):
        self.mock_mariadb.create_instance('banana')
        resp = self.client.post(
            '/instances/12345678-1234-4321-8234-000000000001/metadata',
            headers={'Authorization': self.auth_token},
            data=json.dumps({
                'key': 'foo',
                'value': 'bar'
            }))
        self.assertEqual(None, resp.get_json())
        self.assertEqual(200, resp.status_code)
        self.assertEqual(
            {'foo': 'bar'},
            self.mock_mariadb.object_metadata[
                'instance/12345678-1234-4321-8234-000000000001']['metadata'])

    def test_get_network(self):
        self.mock_mariadb.create_network('barry')
        self.mock_mariadb.create_network('alice')
        self.mock_mariadb.create_network('bob')

        # Instance by name
        resp = self.client.get('/networks/barry',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(200, resp.status_code)
        self.assertEqual('application/json', resp.content_type)
        self.assertEqual('12345678-1234-4321-8234-000000000001',
                         resp.get_json().get('uuid'))

        resp = self.client.get('/networks/bob',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(200, resp.status_code)
        self.assertEqual('application/json', resp.content_type)
        self.assertEqual('12345678-1234-4321-8234-000000000003',
                         resp.get_json().get('uuid'))

        # Instance by name - WRONG
        resp = self.client.get('/networks/bazza',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(404, resp.status_code)

        # Instance by UUID
        resp = self.client.get('/networks/12345678-1234-4321-8234-000000000001',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(200, resp.status_code)
        self.assertEqual('application/json', resp.content_type)
        self.assertEqual('12345678-1234-4321-8234-000000000001',
                         resp.get_json().get('uuid'))

        # Instance by UUID - WRONG
        resp = self.client.get('/networks/12345678-1234-4321-8234-111111111111',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(404, resp.status_code)

    def test_get_network_metadata(self):
        self.mock_mariadb.create_network('banana', namespace='foo',
                                         metadata={'a': 'a', 'b': 'b'})
        resp = self.client.get(
            '/networks/12345678-1234-4321-8234-000000000001/metadata',
            headers={'Authorization': self.auth_token})
        self.assertEqual({'a': 'a', 'b': 'b'}, resp.get_json())
        self.assertEqual(200, resp.status_code)
        self.assertEqual('application/json', resp.content_type)

    def test_put_network_metadata(self):
        self.mock_mariadb.create_network('banana', namespace='foo')
        # As with the instance metadata test above: the key rides in
        # the URL, and repeating it in the body is a body-path
        # collision, which validation refuses by name.
        resp = self.client.put(
            '/networks/12345678-1234-4321-8234-000000000001/metadata/foo',
            headers={'Authorization': self.auth_token},
            data=json.dumps({
                'value': 'bar'
            }))
        self.assertEqual(None, resp.get_json())
        self.assertEqual(200, resp.status_code)
        self.assertEqual(
            {'foo': 'bar'},
            self.mock_mariadb.object_metadata[
                'network/12345678-1234-4321-8234-000000000001']['metadata'])

    def test_post_network_metadata(self):
        self.mock_mariadb.create_network('banana', namespace='foo')
        resp = self.client.post(
            '/networks/12345678-1234-4321-8234-000000000001/metadata',
            headers={'Authorization': self.auth_token},
            data=json.dumps({
                'key': 'foo',
                'value': 'bar'
            }))
        self.assertEqual(None, resp.get_json())
        self.assertEqual(200, resp.status_code)
        self.assertEqual(
            {'foo': 'bar'},
            self.mock_mariadb.object_metadata[
                'network/12345678-1234-4321-8234-000000000001']['metadata'])

    def test_delete_instance_metadata(self):
        self.mock_mariadb.create_instance('banana',
                                          metadata={'foo': 'bar', 'real': 'smart'})
        resp = self.client.delete(
            '/instances/12345678-1234-4321-8234-000000000001/metadata/foo',
            headers={'Authorization': self.auth_token})
        self.assertEqual(200, resp.status_code)
        self.assertEqual(None, resp.get_json())
        self.assertEqual(
            {'real': 'smart'},
            self.mock_mariadb.object_metadata[
                'instance/12345678-1234-4321-8234-000000000001']['metadata'])

    def test_delete_instance_metadata_bad_key(self):
        # We now just silently ignore deletes of things which don't exist
        self.mock_mariadb.create_instance(
            'banana', metadata={'foo': 'bar', 'real': 'smart'})
        resp = self.client.delete(
            '/instances/12345678-1234-4321-8234-000000000001/metadata/wrong',
            headers={'Authorization': self.auth_token})
        self.assertEqual(None, resp.get_json())
        self.assertEqual(200, resp.status_code)

    def test_delete_instance_unreadable_operations_is_503(self):
        # The delete refuses to enqueue when the operations targeting the
        # instance cannot be read (issue 4671), and the client retries.
        self.mock_mariadb.create_instance('banana')
        with mock.patch('shakenfist.instance.Instance.enqueue_delete',
                        side_effect=exceptions.DatabaseUnavailable('boom')) \
                as enqueue_delete:
            resp = self.client.delete(
                '/instances/12345678-1234-4321-8234-000000000001',
                headers={'Authorization': self.auth_token})

        self.assertEqual(503, resp.status_code)
        self.assertEqual('database unavailable, please retry',
                         resp.get_json()['error'])
        enqueue_delete.assert_called_once_with()

    def test_delete_network_metadata(self):
        self.mock_mariadb.create_network('banana', namespace='foo',
                                         metadata={'foo': 'bar', 'real': 'smart'})
        resp = self.client.delete(
            '/networks/12345678-1234-4321-8234-000000000001/metadata/foo',
            headers={'Authorization': self.auth_token})
        self.assertEqual(None, resp.get_json())
        self.assertEqual(200, resp.status_code)
        self.assertEqual(
            {'real': 'smart'},
            self.mock_mariadb.object_metadata[
                'network/12345678-1234-4321-8234-000000000001']['metadata'])

    def test_delete_network_metadata_bad_key(self):
        # We now just silently ignore deletes of things which don't exist
        self.mock_mariadb.create_network('banana', namespace='system',
                                         metadata={'foo': 'bar', 'real': 'smart'})
        resp = self.client.delete(
            '/networks/12345678-1234-4321-8234-000000000001/metadata/wrong',
            headers={'Authorization': self.auth_token})
        self.assertEqual(None, resp.get_json())
        self.assertEqual(200, resp.status_code)


class ExternalApiNetworkInterfaceTestCase(ExternalApiTestCase):
    def test_get_network_interface(self):
        id1 = str(uuid4())
        id2 = str(uuid4())

        net = self.mock_mariadb.create_network('barrynet')
        nd = self.mock_mariadb.generate_netdesc(net.uuid)
        self.mock_mariadb.create_network_interface(
            uuid=id1,
            netdesc=nd,
            instance_uuid=id2)

        # Get NetworkInterface
        resp = self.client.get('/networks/barrynet/interfaces',
                               headers={'Authorization': self.auth_token})
        self.assertEqual(200, resp.status_code)
        self.assertEqual('application/json', resp.content_type)
        self.assertEqual(id1, resp.get_json()[0].get('uuid'))


class ExternalApiInstanceTestCase(ExternalApiTestCase):
    def setUp(self):
        super().setUp()

        def fake_virt_from_db(uuid):
            return {'uuid': uuid}

        self.virt_from_db = mock.patch('shakenfist.instance.Instance.from_db',
                                       fake_virt_from_db)
        self.mock_virt_from_db = self.virt_from_db.start()
        self.addCleanup(self.virt_from_db.stop)

        class FakeConfig(BaseSettings):
            API_ASYNC_WAIT: int = 1

        fake_config = FakeConfig()

        self.config = mock.patch('shakenfist.config.config', fake_config)
        self.mock_config = self.config.start()
        self.addCleanup(self.config.stop)

    @mock.patch('shakenfist.mariadb.enqueue_work_item')
    @mock.patch('shakenfist.instance.Instances',
                return_value=[
                    FakeInstance(
                        namespace='system',
                        uuid='6a973b82-31b3-4780-93e4-04d99ae49f3f',
                        state=[dbo.STATE_CREATED]),
                    FakeInstance(
                        namespace='system',
                        uuid='847b0327-9b17-4148-b4ed-be72b6722c17',
                        state=[dbo.STATE_CREATED])])
    @mock.patch('shakenfist.locks.ClusterLock')
    def test_delete_all_instances(
            self, mock_db_get_lock,
            mock_get_instances, mock_enqueue):

        resp = self.client.delete('/instances',
                                  headers={'Authorization': self.auth_token},
                                  data=json.dumps({
                                      'confirm': True,
                                      'namespace': 'system'
                                  }))
        self.assertEqual(['6a973b82-31b3-4780-93e4-04d99ae49f3f',
                          '847b0327-9b17-4148-b4ed-be72b6722c17'],
                         resp.get_json())
        self.assertEqual(200, resp.status_code)

    @mock.patch('shakenfist.mariadb.enqueue_work_item')
    @mock.patch('shakenfist.instance.Instances',
                return_value=[
                    FakeInstance(
                        namespace='system',
                        uuid='6a973b82-31b3-4780-93e4-04d99ae49f3f',
                        state=[dbo.STATE_CREATED]),
                    FakeInstance(
                        namespace='system',
                        uuid='847b0327-9b17-4148-b4ed-be72b6722c17',
                        state=[dbo.STATE_CREATED])])
    @mock.patch('shakenfist.locks.ClusterLock')
    def test_delete_all_instances_stops_at_unreadable_operations(
            self, mock_db_get_lock, mock_get_instances, mock_enqueue):
        # The second instance's outstanding operations cannot be read, so
        # its delete is refused (issue 4671). The first delete stands, and
        # the caller is told to retry.
        with mock.patch.object(
                FakeInstance, 'enqueue_delete',
                side_effect=[None, exceptions.DatabaseUnavailable('boom')]) \
                as enqueue_delete:
            resp = self.client.delete('/instances',
                                      headers={'Authorization': self.auth_token},
                                      data=json.dumps({
                                          'confirm': True,
                                          'namespace': 'system'
                                      }))

        self.assertEqual(503, resp.status_code)
        self.assertEqual(2, enqueue_delete.call_count)

    def test_post_instance_no_disk(self):
        # `disk` is sent as an explicit null here, and `disk` is
        # declared required, so the validation layer now refuses this
        # before the handler's own "at least one disk" guard runs.
        resp = self.client.post('/instances',
                                headers={'Authorization': self.auth_token},
                                data=json.dumps({
                                    'name': 'test-instance',
                                    'cpus': 1,
                                    'memory': 1024,
                                    'network': [],
                                    'disk': None,
                                    'ssh_key': None,
                                    'user_data': None,
                                    'placed_on': None,
                                    'namespace': None,
                                }))
        self.assertEqual(
            {'error': 'disk: declared required but not supplied',
             'status': 400},
            resp.get_json())
        self.assertEqual(400, resp.status_code)

    def test_post_instance_invalid_disk(self):
        resp = self.client.post('/instances',
                                headers={'Authorization': self.auth_token},
                                data=json.dumps({
                                    'name': 'test-instance',
                                    'cpus': 1,
                                    'memory': 1024,
                                    'network': [],
                                    'disk': ['8@cirros'],
                                    'ssh_key': None,
                                    'user_data': None,
                                    'placed_on': None,
                                    'namespace': None,
                                }))
        # The declared arrayofdict refuses this ahead of the handler's
        # own guard, which remains and answers when API_VALIDATION_MODE
        # is not 'enforce'.
        self.assertEqual(
            {'error': 'disk[0]: Not a valid mapping type.', 'status': 400},
            resp.get_json())
        self.assertEqual(400, resp.status_code)

    def test_post_instance_invalid_disk_in_warn_mode(self):
        # The handler's own guard, which is what answers on the
        # rollback path. Enforcement hides it in the default
        # configuration, and a guard nothing exercises is a guard that
        # rots between here and the next operator who sets 'warn'.
        self.set_validation_mode('warn')

        resp = self.client.post('/instances',
                                headers={'Authorization': self.auth_token},
                                data=json.dumps({
                                    'name': 'test-instance',
                                    'cpus': 1,
                                    'memory': 1024,
                                    'network': [],
                                    'disk': ['8@cirros'],
                                    'ssh_key': None,
                                    'user_data': None,
                                    'placed_on': None,
                                    'namespace': None,
                                }))
        self.assertEqual(
            {'error': 'disk specification should contain JSON objects',
             'status': 400},
            resp.get_json())
        self.assertEqual(400, resp.status_code)

    @mock.patch('shakenfist.artifact.Artifact.from_url')
    def test_post_instance_invalid_network_in_warn_mode(
            self, mock_get_artifact):
        # As above, for the network specification's guard.
        self.set_validation_mode('warn')

        resp = self.client.post('/instances',
                                headers={'Authorization': self.auth_token},
                                data=json.dumps({
                                    'name': 'test-instance',
                                    'cpus': 1,
                                    'memory': 1024,
                                    'network': ['87c15186-5f73-4947-a9fb-2183c4951efc'],
                                    'disk': [{'size': 8,
                                              'base': 'cirros'}],
                                    'ssh_key': None,
                                    'user_data': None,
                                    'placed_on': None,
                                    'namespace': None,
                                }))
        self.assertEqual(
            {'error': 'network specification should contain JSON objects',
             'status': 400},
            resp.get_json())
        self.assertEqual(400, resp.status_code)

    @mock.patch('shakenfist.artifact.Artifact.from_url')
    def test_post_instance_invalid_network(self, mock_get_artifact):
        resp = self.client.post('/instances',
                                headers={'Authorization': self.auth_token},
                                data=json.dumps({
                                    'name': 'test-instance',
                                    'cpus': 1,
                                    'memory': 1024,
                                    'network': ['87c15186-5f73-4947-a9fb-2183c4951efc'],
                                    'disk': [{'size': 8,
                                              'base': 'cirros'}],
                                    'ssh_key': None,
                                    'user_data': None,
                                    'placed_on': None,
                                    'namespace': None,
                                }))
        # As above: the declared arrayofdict answers first now.
        self.assertEqual(
            {'error': 'network[0]: Not a valid mapping type.', 'status': 400},
            resp.get_json())
        self.assertEqual(400, resp.status_code)

    @mock.patch('shakenfist.artifact.Artifact.from_url')
    def test_post_instance_invalid_network_uuid(self, mock_get_artifact):
        resp = self.client.post('/instances',
                                headers={'Authorization': self.auth_token},
                                data=json.dumps({
                                    'name': 'test-instance',
                                    'cpus': 1,
                                    'memory': 1024,
                                    'network': [
                                        {'uuid': '87c15186-5f73-4947-a9fb-2183c4951efc'}],
                                    'disk': [{'size': 8,
                                              'base': 'cirros'}],
                                    'ssh_key': None,
                                    'user_data': None,
                                    'placed_on': None,
                                    'namespace': None,
                                }))
        # The networkspec schema makes network_uuid required, so the
        # validation layer answers before _netdesc_safety_checks() gets
        # a look at this. The handler guard is still there and still
        # says 'network specification is missing network_uuid' -- it is
        # what a cluster running API_VALIDATION_MODE=warn or off
        # answers, because those modes are a rollback and must not hand
        # back a newly unguarded API; test_nested_sweep.py pins that.
        self.assertEqual(
            {'error': 'network[0].network_uuid: Missing data for required '
             'field.', 'status': 400},
            resp.get_json())
        self.assertEqual(400, resp.status_code)

    def test_post_instance_specific_ip(self):
        self.mock_mariadb.create_network('betsy', netblock='10.1.2.0/24',
                                         namespace='two')

        # Request in range IP address
        resp = self.client.post(
            '/instances',
            headers={'Authorization': self.auth_token_two},
            data=json.dumps({
                'name': 'test-instance',
                'cpus': 1,
                'memory': 1024,
                'network': [{'network_uuid': 'betsy',
                            'address': '10.1.2.11'}],
                'disk': [{'size': 8,
                          'base': 'cirros'}],
                'namespace': 'two',
            }))
        self.assertEqual(200, resp.status_code)

        # Request out of range IP address
        resp = self.client.post(
            '/instances',
            headers={'Authorization': self.auth_token_two},
            data=json.dumps({
                'name': 'test-instance',
                'cpus': 1,
                'memory': 1024,
                'network': [{'network_uuid': 'betsy',
                            'address': '10.1.200.11'}],
                'disk': [{'size': 8,
                          'base': 'cirros'}],
                'namespace': 'two',
            }))
        self.assertEqual(400, resp.status_code)

        # Check that instance create API catches duplicate network names
        self.mock_mariadb.create_network('betsy', netblock='10.1.3.0/24',
                                         namespace='two')
        resp = self.client.post(
            '/instances',
            headers={'Authorization': self.auth_token_two},
            data=json.dumps({
                'name': 'test-instance',
                'cpus': 1,
                'memory': 1024,
                'network': [{'network_uuid': 'betsy',
                            'address': '10.1.2.11'}],
                'disk': [{'size': 8,
                          'base': 'cirros'}],
                'namespace': 'two',
            }))
        self.assertEqual(400, resp.status_code)
        self.assertEqual(
            'multiple networks have the name "betsy" in namespace "two"',
            resp.get_json().get('error'))


class ExternalApiCreateAdmissionWalkTestCase(ExternalApiTestCase):
    """The create path claims capacity by walking the candidate list (D7).

    ``find_candidates()`` filters against a metrics snapshot up to a
    minute stale, so its ordered list is a preference. The decision is
    the guarded capacity claim inside ``place_instance()``, and a
    refusal there means another create took the slot in between -- so
    the create walks on rather than failing.
    """

    NODE_A = 'aaaaaaaa-1111-4111-8111-111111111111'
    NODE_B = 'bbbbbbbb-2222-4222-8222-222222222222'
    NODE_C = 'cccccccc-3333-4333-8333-333333333333'

    def _candidates(self, *nodes, dropped_at=None):
        # dropped_at defaults to empty, which is the walk saying nothing
        # about the nodes it did not offer -- a real answer rather than a
        # placeholder, since the affinity tier narrowing records no stage
        # against the nodes it sets aside.
        fake = mock.MagicMock()
        fake.find_candidates.return_value = scheduler.PlacementCandidates(
            candidates=list(nodes), dropped_at=dict(dropped_at or {}))
        return mock.patch(
            'shakenfist.external_api.instance.SCHEDULER', fake)

    def _raises(self, exc):
        """A scheduler whose find_candidates() raises."""
        fake = mock.MagicMock()
        fake.find_candidates.side_effect = exc
        return mock.patch(
            'shakenfist.external_api.instance.SCHEDULER', fake)

    def _full(self, node):
        # Every limit at zero, so any request at all is refused.
        self.mock_mariadb.set_node_capacity(node)

    def _roomy(self, node):
        self.mock_mariadb.set_node_capacity(
            node, limit_cpus=16, limit_memory_mb=65536, limit_disk_gb=500)

    def _post(self, name, cpus=1, hold=None):
        # A sizeless-base disk, so no artifact fetch is enqueued and the
        # create is entirely about placement.
        body = {
            'name': name,
            'cpus': cpus,
            'memory': 1024,
            'network': [],
            'disk': [{'size': 8}],
            'namespace': 'system',
        }
        # The key is absent unless a test names a hold, so every test
        # which does not is posting the body it posted before the
        # parameter existed.
        if hold is not None:
            body['hold'] = hold
        return self.client.post(
            '/instances',
            headers={'Authorization': self.auth_token},
            data=json.dumps(body))

    def _exhaustion_events(self, events, message):
        """The extras of every set level exhaustion event recorded.

        Captured at ``eventlog.add_event``, which is what
        ``baseobject.add_event()`` calls, so this sees the event with
        the object it was addressed to rather than trusting the caller
        to have used the instance.
        """
        found = []
        for call in events.call_args_list:
            # Length-checked rather than indexed blind: this mock sees
            # every event the request wrote, and a caller which passes
            # the message as a keyword would otherwise raise IndexError
            # and report itself as "no exhaustion event".
            if len(call.args) < 4 or call.args[3] != message:
                continue
            found.append((call.args[1], call.args[2],
                          call.kwargs.get('extra')))
        return found

    def test_the_exhaustion_event_publishes_the_summary_not_the_walk(self):
        # The set level event this endpoint writes when every candidate
        # refused. It lands on the instance, whose event log its
        # namespace reads through GET /instance/<ref>/events -- gated
        # on ownership and filtering nothing further -- so it must
        # carry the verdict and not the denials dict, which holds each
        # candidate's own capacity figures and the cluster's totals, or
        # the candidate list, which is which nodes exist (issue 5111).
        # The behaviour is tenant_denial_extra()'s, which is tested
        # directly; this pins the call site, which is the thing that
        # regressed.
        self._full(self.NODE_A)
        self._full(self.NODE_B)

        with mock.patch('shakenfist.eventlog.add_event') as events:
            with self._candidates(self.NODE_A, self.NODE_B):
                resp = self._post('nowhere-to-go')

        self.assertEqual(507, resp.status_code, resp.get_json())

        recorded = self._exhaustion_events(
            events,
            'schedule failed, every candidate refused by capacity guard')
        self.assertEqual(1, len(recorded))
        object_type, object_uuid, extra = recorded[0]
        self.assertEqual(ObjectType.INSTANCE, object_type)
        self.assertEqual(
            {'candidates_refused': 2, 'failing_stages': ['node'],
             'claims': [], 'claim_dimensions': []},
            extra)
        # Belt and braces against the shape coming back under another
        # name: neither node uuid may appear anywhere in it.
        self.assertNotIn(self.NODE_A, json.dumps(extra))
        self.assertNotIn(self.NODE_B, json.dumps(extra))

    def test_a_denied_candidate_is_skipped_for_the_next(self):
        self._full(self.NODE_A)
        self._roomy(self.NODE_B)

        with self._candidates(self.NODE_A, self.NODE_B):
            resp = self._post('walks-on')

        self.assertEqual(200, resp.status_code, resp.get_json())
        self.assertEqual(self.NODE_B, resp.get_json()['node'])
        # ... and only the admitting node was charged.
        self.assertEqual(
            0, self.mock_mariadb.node_capacity[self.NODE_A]['used_cpus'])
        self.assertEqual(
            1, self.mock_mariadb.node_capacity[self.NODE_B]['used_cpus'])

    def test_a_node_with_no_capacity_row_still_admits(self):
        # Mid-upgrade a node the reconciler has not sized admits
        # unguarded rather than the cluster refusing every create.
        self._full(self.NODE_A)

        with self._candidates(self.NODE_A, self.NODE_C):
            resp = self._post('unguarded')

        self.assertEqual(200, resp.status_code, resp.get_json())
        self.assertEqual(self.NODE_C, resp.get_json()['node'])

    def test_every_candidate_denied_is_a_507(self):
        self._full(self.NODE_A)
        self._full(self.NODE_B)

        with self._candidates(self.NODE_A, self.NODE_B):
            resp = self._post('nowhere-to-go')

        self.assertEqual(507, resp.status_code, resp.get_json())
        self.assertIn('2 candidates refused it', resp.get_json()['error'])

    def test_demand_only_refusals_are_waived(self):
        # The D13 demand feedforward spreads bursts across nodes; when
        # no candidate admits and the refusals were on demand alone, the
        # walk retries with the clause waived rather than 507ing a
        # cluster with free real capacity (the smoke CI single-node
        # lockout of 2026-08-14).
        self.mock_mariadb.set_node_capacity(
            self.NODE_A, limit_cpus=16, limit_memory_mb=65536,
            limit_disk_gb=500, expected_demand=9.2, demand_limit=6.0)

        with self._candidates(self.NODE_A):
            resp = self._post('demand-waived')

        self.assertEqual(200, resp.status_code, resp.get_json())
        self.assertEqual(self.NODE_A, resp.get_json()['node'])
        # The waived admission still drew down real capacity and still
        # accumulated its demand contribution.
        row = self.mock_mariadb.node_capacity[self.NODE_A]
        self.assertEqual(1, row['used_cpus'])
        self.assertLess(9.2, row['expected_demand'])

    def test_an_idle_node_admits_a_large_instance_on_the_first_walk(self):
        # Issue #3813 as the walkers see it, rather than as the SQL
        # clause sees it. A CI-sized hypervisor -- two schedulable
        # threads, so a demand budget of 0.75 x 2 = 1.5 -- sitting
        # completely idle must admit an 8-vCPU create on the *first*
        # walk, with no waiver. The clause compares the node's existing
        # demand against that budget and ignores the size of the
        # placement asking; when the placement's charge (8 x 0.6 =
        # 4.8) went on the left-hand side, this refused
        # and only the demand-only waiver rescued it -- a second walk,
        # and a spreader that never spread, for a node that was never
        # busy.
        self.mock_mariadb.set_node_capacity(
            self.NODE_A, limit_cpus=16, limit_memory_mb=65536,
            limit_disk_gb=500, expected_demand=0.0, demand_limit=1.5)

        with mock.patch('shakenfist.instance.add_event_multi') as events:
            with self._candidates(self.NODE_A):
                resp = self._post('idle-node-large-instance', cpus=8)

        self.assertEqual(200, resp.status_code, resp.get_json())
        self.assertEqual(self.NODE_A, resp.get_json()['node'])
        self.assertNotIn(
            'waiving demand guard',
            ' '.join(str(c) for c in events.call_args_list))
        # The charge still landed, so the next create sees a node over
        # budget and spreads.
        row = self.mock_mariadb.node_capacity[self.NODE_A]
        self.assertEqual(8, row['used_cpus'])
        self.assertAlmostEqual(4.8, row['expected_demand'])
        self.assertLess(row['demand_limit'], row['expected_demand'])

    def test_the_waiver_reaches_past_a_genuinely_full_node(self):
        # A mixed exhaustion -- one node full on real capacity, another
        # refused on demand alone -- must also re-walk: the demand-hot
        # node has free real capacity, and pre-D13 it would have
        # admitted this create.
        self._full(self.NODE_A)
        self.mock_mariadb.set_node_capacity(
            self.NODE_B, limit_cpus=16, limit_memory_mb=65536,
            limit_disk_gb=500, expected_demand=9.2, demand_limit=6.0)

        with self._candidates(self.NODE_A, self.NODE_B):
            resp = self._post('waived-mixed')

        self.assertEqual(200, resp.status_code, resp.get_json())
        self.assertEqual(self.NODE_B, resp.get_json()['node'])
        self.assertEqual(
            0, self.mock_mariadb.node_capacity[self.NODE_A]['used_cpus'])

    def test_real_capacity_exhaustion_is_still_a_507(self):
        # The waiver frees only the demand clause. Nodes full on a real
        # dimension stay full through the second pass.
        self._full(self.NODE_A)
        self._full(self.NODE_B)
        self.mock_mariadb.node_capacity[self.NODE_A]['demand_limit'] = 6.0
        self.mock_mariadb.node_capacity[self.NODE_A]['expected_demand'] = 9.2

        with self._candidates(self.NODE_A, self.NODE_B):
            resp = self._post('still-full')

        self.assertEqual(507, resp.status_code, resp.get_json())

    def test_a_database_failure_is_not_a_full_cluster(self):
        # A WriteException means the database could not be reached, not
        # that the cluster is full: asking the next node would only get
        # the same answer, so it must not be caught by the walk. But it
        # must not unwind into the catch-all 500 either (issue 4246):
        # every other create-path failure cleans up the half-built
        # instance and says what went wrong, and a database blip is the
        # most retryable failure of them all. The handler answers a 503
        # with a Retry-After, and error-deletes the instance the same
        # way the capacity refusals do.
        with self._candidates(self.NODE_A, self.NODE_B):
            with mock.patch(
                    'shakenfist.instance.Instance.place_instance',
                    side_effect=exceptions.WriteException(
                        'database gone')) as place:
                with mock.patch('shakenfist.instance.Instance.'
                                'enqueue_delete_due_error') as delete:
                    resp = self._post('database-down')

        self.assertEqual(503, resp.status_code, resp.get_json())
        self.assertEqual('15', resp.headers.get('Retry-After'))
        self.assertIn(
            'could not record placement', resp.get_json()['error'])
        # The walk stopped at the first candidate rather than asking
        # NODE_B the same unanswerable question.
        self.assertEqual(1, place.call_count)
        delete.assert_called_once_with('placement write failed')

    def test_an_unreadable_hold_select_is_not_a_full_cluster(self):
        # The walk reads the namespace's shape bookings before it picks
        # a node, and raises rather than placing the instance as though
        # there were none -- a booking is a promise the cluster made,
        # and discarding it silently is worse than refusing the create.
        # The same reasoning as the failed placement write above
        # therefore applies to the answer: a 503 with a Retry-After and
        # an error-deleted instance, not the catch-all 500 with the
        # half-built instance abandoned in 'initial' (issue 4246).
        self._roomy(self.NODE_A)

        with self._candidates(self.NODE_A, self.NODE_B):
            with mock.patch(
                    'shakenfist.mariadb.get_consumable_claim_holds',
                    side_effect=exceptions.DatabaseUnavailable(
                        'database gone')):
                with mock.patch(
                        'shakenfist.instance.Instance.place_instance') as place:
                    with mock.patch('shakenfist.instance.Instance.'
                                    'enqueue_delete_due_error') as delete:
                        resp = self._post('holds-unreadable')

        self.assertEqual(503, resp.status_code, resp.get_json())
        self.assertEqual('15', resp.headers.get('Retry-After'))
        self.assertIn(
            'could not read capacity state', resp.get_json()['error'])
        # Nothing was placed: the read happens before the walk.
        self.assertFalse(place.called)
        delete.assert_called_once_with('placement capacity read failed')

    def test_an_unreadable_hold_read_in_the_pre_filter_is_a_503(self):
        # The second place one create asks the same question. The
        # capacity pre-filter resolves the namespace's bookings before
        # it drops a node, so the outage reaches the handler from
        # find_candidates() as well as from the walk -- and both must
        # answer alike, or a caller seeing a 503 from one stage and a
        # 507 from the other would conclude the cluster is full when it
        # is merely unreachable. Pinned separately from the walk's arm
        # because the two are different except clauses on different
        # try blocks.
        with self._raises(exceptions.DatabaseUnavailable('database gone')):
            with mock.patch('shakenfist.instance.Instance.'
                            'enqueue_delete_due_error') as delete:
                resp = self._post('prefilter-holds-unreadable')

        self.assertEqual(503, resp.status_code, resp.get_json())
        self.assertEqual('15', resp.headers.get('Retry-After'))
        self.assertIn(
            'could not read capacity state', resp.get_json()['error'])
        # The body names the instance, because the cleanup is
        # best-effort: a caller whose instance survived this needs to be
        # able to delete it once the database returns.
        named = re.search(
            r'for instance ([0-9a-f-]{36})', resp.get_json()['error'])
        self.assertIsNotNone(named, resp.get_json())
        self.assertIn(named.group(1), self.mock_mariadb.instance_objects)
        delete.assert_called_once_with('placement capacity read failed')

    def test_a_pre_filter_hold_read_failure_with_failed_cleanup_is_a_503(self):
        # As for the walk's arm: the cleanup is itself a database write
        # and may fail on the very outage that got here. The 503 is
        # returned regardless, because an instance abandoned in
        # 'initial' is recoverable and a response that never names its
        # uuid is not (issue 4246).
        with self._raises(exceptions.DatabaseUnavailable('database gone')):
            with mock.patch(
                    'shakenfist.instance.Instance.enqueue_delete_due_error',
                    side_effect=exceptions.DatabaseUnavailable('still gone')):
                resp = self._post('prefilter-cleanup-also-down')

        self.assertEqual(503, resp.status_code, resp.get_json())
        self.assertEqual('15', resp.headers.get('Retry-After'))
        self.assertIn(
            'could not read capacity state', resp.get_json()['error'])

    def test_a_database_failure_with_failed_cleanup_is_still_a_503(self):
        # The cleanup is itself a database write, so on the exact
        # outage that reaches this branch it may fail too. That must
        # not turn the honest 503 back into a bare 500: the response
        # names the instance uuid so a caller can delete it once the
        # database returns.
        with self._candidates(self.NODE_A):
            with mock.patch(
                    'shakenfist.instance.Instance.place_instance',
                    side_effect=exceptions.WriteException('database gone')):
                with mock.patch(
                        'shakenfist.instance.Instance.'
                        'enqueue_delete_due_error',
                        side_effect=exceptions.DatabaseUnavailable(
                            'still gone')):
                    resp = self._post('database-still-down')

        self.assertEqual(503, resp.status_code, resp.get_json())
        self.assertEqual('15', resp.headers.get('Retry-After'))


class ExternalApiAffinityRefusalTestCase(
        ExternalApiCreateAdmissionWalkTestCase):
    """The create path answers 409 for an unsatisfiable hard affinity.

    ``AffinityConstraintUnsatisfiable`` is a *subclass* of
    ``LowResourceException``, chosen so that preflight's redirect keeps
    working unchanged. Python matches ``except`` clauses in source
    order, so the only thing standing between a 409 and a 507 is that
    the subclass clause sits above the parent one in
    ``external_api/instance.py``. That is invisible to a scheduler-level
    test: one asserting the exception type passes identically whichever
    clause caught it. These tests are here because this is the only
    level at which the ordering is observable.
    """

    def test_unsatisfiable_affinity_is_a_409(self):
        constraint = ('no node satisfies require_with_tag=[\'database\'] '
                      'at stage affinity_constraints')

        with self._raises(
                exceptions.AffinityConstraintUnsatisfiable(constraint)):
            resp = self._post('affinity-nowhere')

        self.assertEqual(409, resp.status_code, resp.get_json())
        # The body has to name the constraint, or a 409 is no more
        # actionable than the 507 it replaced.
        self.assertIn('require_with_tag', resp.get_json()['error'])
        self.assertIn('affinity_constraints', resp.get_json()['error'])

    def test_a_real_capacity_refusal_is_still_a_507(self):
        # The other half of the ordering. Reversing the two clauses
        # turns every 409 into a 507 and this test keeps passing, so it
        # is the pair that pins the behaviour, not either one alone.
        with self._raises(exceptions.LowResourceException('cluster is full')):
            resp = self._post('really-full')

        self.assertEqual(507, resp.status_code, resp.get_json())
        self.assertIn('cluster is full', resp.get_json()['error'])

    def test_the_refused_instance_is_deleted(self):
        # The instance exists only because it is created before
        # scheduling runs. A 409 that left it behind would leak one per
        # refused create, and the 507 path has always deleted.
        with mock.patch('shakenfist.instance.Instance.'
                        'enqueue_delete_due_error') as delete:
            with self._raises(
                    exceptions.AffinityConstraintUnsatisfiable(
                        'nope', stage='affinity_constraints')):
                resp = self._post('affinity-cleanup')

        self.assertEqual(409, resp.status_code, resp.get_json())
        # The stage rides along so the record left behind says why it was
        # refused (issue 4568); an affinity stage classifies as not worth
        # waiting out, which is the point of carrying it rather than a
        # bare flag.
        delete.assert_called_once_with(
            'scheduling failed', stage='affinity_constraints')


class ExternalApiTransientRefusalContractTestCase(
        ExternalApiAffinityRefusalTestCase):
    """Which of ``POST /instances``' refusals are transient.

    Only the two *scheduling* 507s -- the filter branch
    (``LowResourceException`` from ``SCHEDULER.find_candidates()``) and
    the capacity-guard branch (every candidate refused by
    ``place_instance()``) -- are marked with a ``Retry-After`` header and
    ``transient: true``, so a client can tell a refusal worth retrying
    from one that is not. The ``CongestedNetwork`` 507 from address
    allocation, the affinity 409 and the not-found 404 are left bare:
    none of them is the "CPU/memory freed up within seconds" fact the
    15 s hint encodes.

    There is a further line *inside* the filter branch: a
    ``LowResourceException`` from a structural stage such as
    ``cpu_max_per_instance`` is a real 507 carrying a real stage, but no
    wait clears it, so it publishes ``transient: false`` and no header.
    ``api_base.TRANSIENT_CAPACITY_STAGES`` is the discriminator and
    ``test_capacity_error.py`` pins that every scheduler stage is
    classified; these tests pin that the handler routes each branch
    through it.
    """

    def test_filter_branch_507_is_transient(self):
        # The filter branch: SCHEDULER.find_candidates() raises before
        # any candidate is walked. The stage rides on the exception
        # (SchedulerException.stage, added in 4b) rather than being
        # parsed out of the message; test_scheduler.py already pins
        # that scheduler.py sets it for 'sufficient_idle_cpu' and that
        # deleting the stage= argument there breaks that pin. This test
        # is about the handler faithfully publishing whatever stage it
        # is handed.
        with self._raises(exceptions.LowResourceException(
                'No nodes remaining at scheduling stage sufficient_idle_cpu',
                stage='sufficient_idle_cpu')):
            resp = self._post('filter-branch-full')

        self.assertEqual(507, resp.status_code, resp.get_json())
        self.assertEqual('15', resp.headers.get('Retry-After'))
        body = resp.get_json()
        self.assertIs(True, body['transient'])
        self.assertEqual('sufficient_idle_cpu', body['stage'])

    def test_capacity_guard_507_is_transient(self):
        # The guard branch: every candidate is refused by the capacity
        # guard. Denials may span 'cluster', 'claim' and 'node' across
        # different candidates (D30), so there is no single stage to
        # report and the handler publishes the constant instead.
        self._full(self.NODE_A)
        self._full(self.NODE_B)

        with self._candidates(self.NODE_A, self.NODE_B):
            resp = self._post('guard-branch-full')

        self.assertEqual(507, resp.status_code, resp.get_json())
        self.assertEqual('15', resp.headers.get('Retry-After'))
        body = resp.get_json()
        self.assertIs(True, body['transient'])
        self.assertEqual('capacity_guard', body['stage'])

    def test_structural_filter_507_is_not_transient(self):
        # cpu_max_per_instance means the request asked for more vCPUs
        # than any node will ever host. It is still a 507 and still
        # carries its stage, but a client that retried it would replay
        # an impossible request until its deadline, so it is published
        # as not worth retrying and without a Retry-After to sleep on.
        with self._raises(exceptions.LowResourceException(
                'No nodes remaining at scheduling stage cpu_max_per_instance',
                stage='cpu_max_per_instance')):
            resp = self._post('structural-refusal')

        self.assertEqual(507, resp.status_code, resp.get_json())
        self.assertNotIn('Retry-After', resp.headers)
        body = resp.get_json()
        self.assertIs(False, body['transient'])
        self.assertEqual('cpu_max_per_instance', body['stage'])

    def test_missing_stage_falls_back_to_unknown(self):
        # A LowResourceException raised somewhere that has not been
        # taught to carry a stage. D30 says a 507 that fails to be
        # produced is worse than one with a vague stage, so the handler
        # substitutes 'unknown' rather than raising -- and 'unknown' is
        # in neither classification set, so it is not promised as
        # retryable. The operator guide documents 'unknown' as a value
        # clients may see; this is the branch that produces it.
        error = exceptions.LowResourceException('cluster is full')
        self.assertEqual('', error.stage)

        with self._raises(error):
            resp = self._post('stageless-refusal')

        self.assertEqual(507, resp.status_code, resp.get_json())
        self.assertNotIn('Retry-After', resp.headers)
        body = resp.get_json()
        self.assertEqual('unknown', body['stage'])
        self.assertIs(False, body['transient'])

    def test_congested_network_507_is_not_marked_transient(self):
        # A different fact from scheduling capacity: the network's
        # address pool is exhausted, which a 15 s Retry-After says
        # nothing true about (D29). This 507 is left bare -- it carries
        # no stage at all, so it is not routed through capacity_error()
        # and has no transient field either way.
        self.mock_mariadb.create_network(
            'betsy', netblock='10.1.2.0/24', namespace='two')

        with mock.patch(
                'shakenfist.ipam.IPAM.reserve_random_free_address',
                side_effect=exceptions.CongestedNetwork('no addresses left')):
            resp = self.client.post(
                '/instances',
                headers={'Authorization': self.auth_token_two},
                data=json.dumps({
                    'name': 'congested',
                    'cpus': 1,
                    'memory': 1024,
                    'network': [{'network_uuid': 'betsy'}],
                    'disk': [{'size': 8, 'base': 'cirros'}],
                    'namespace': 'two',
                }))

        self.assertEqual(507, resp.status_code, resp.get_json())
        self.assertNotIn('Retry-After', resp.headers)
        self.assertNotIn('transient', resp.get_json())
        # Pin the test to the branch it names: without this, any other
        # bare 507 from the create path would keep it green.
        self.assertIn('no addresses left', resp.get_json()['error'])

    def test_affinity_409_is_not_marked_transient(self):
        with self._raises(exceptions.AffinityConstraintUnsatisfiable('nope')):
            resp = self._post('affinity-not-transient')

        self.assertEqual(409, resp.status_code, resp.get_json())
        self.assertNotIn('Retry-After', resp.headers)
        self.assertNotIn('transient', resp.get_json())

    def test_candidate_not_found_404_is_not_marked_transient(self):
        with self._raises(exceptions.CandidateNodeNotFoundException('gone')):
            resp = self._post('not-found-not-transient')

        self.assertEqual(404, resp.status_code, resp.get_json())
        self.assertNotIn('Retry-After', resp.headers)
        self.assertNotIn('transient', resp.get_json())


class ExternalApiClaimCeilingTestCase(ExternalApiCreateAdmissionWalkTestCase):
    """``POST /instances`` answers 403 when a namespace is over its claim.

    Every other capacity refusal from this endpoint is a 507: the
    cluster cannot serve the request, and whether a wait would help is
    what ``transient`` says. A namespace which has used the capacity its
    own claim declared is a different fact -- the cluster has the room,
    and the ceiling the namespace asked for is what refused -- so it is
    a 403, it is never transient, and the body names the claim to grow.

    The discriminator is the *whole walk*: 403 only when every candidate
    was refused at the claim stage, 507 for any mixture. That is not a
    detail, and the pair of tests below is what pins it rather than
    either one alone. Reporting a full cluster as a namespace over quota
    would send an operator to grow a claim that was never the problem,
    and reporting a namespace over quota as a full cluster would tell a
    client to wait for capacity that is already free.
    """

    CLAIM = 'd2c4e5a6-0f1b-4c3d-9e8f-7a6b5c4d3e2f'

    def _claim(self, **limits):
        return self.mock_mariadb.set_namespace_claim(
            'system', claim_uuid=self.CLAIM, **limits)

    def _denial(self, stage, claim_uuid=''):
        return exceptions.CapacityAdmissionDenied(
            stage,
            [{'dimension': 'cpus', 'limit': 2.0, 'used': 1.0,
              'requested': 4.0, 'exceeded': True, 'shortfall': 3.0}],
            claim_uuid)

    def test_a_claim_refusal_on_every_candidate_is_a_403(self):
        # The claim guard is namespace-denominated and node-independent,
        # so a namespace which is over refuses at every candidate rather
        # than at some -- both nodes here have ample room, and neither
        # of them is what refused.
        claim = self._claim(
            limit_cpus=2, limit_memory_mb=65536, limit_disk_gb=500)
        self._roomy(self.NODE_A)
        self._roomy(self.NODE_B)

        with self._candidates(self.NODE_A, self.NODE_B):
            resp = self._post('over-its-claim', cpus=4)

        self.assertEqual(403, resp.status_code, resp.get_json())
        # No wait returns quota the namespace is itself holding.
        self.assertNotIn('Retry-After', resp.headers)
        body = resp.get_json()
        self.assertEqual('capacity_claim', body['stage'])
        self.assertIs(False, body['transient'])
        # Which claim, and by how much: the two things an operator needs
        # to act, and the reason this is a 403 the namespace's owner can
        # do something about rather than a 507 only the cluster's owner
        # can.
        self.assertEqual(claim['uuid'], body['claim'])
        self.assertIn(claim['uuid'], body['error'])
        self.assertEqual(
            ['cpus'], [d['dimension'] for d in body['dimensions']])
        # Four vCPUs asked of a claim limited to two, with none of it
        # used: two short, which is what an operator grows the claim by.
        self.assertEqual(2.0, body['dimensions'][0]['shortfall'])
        # Nothing was charged anywhere: a denial rolls its transaction
        # back, and neither roomy node took the instance on the way to
        # the refusal.
        self.assertEqual(2, claim['limit_cpus'])
        self.assertEqual(0, claim['used_cpus'])
        self.assertEqual(
            0, self.mock_mariadb.node_capacity[self.NODE_A]['used_cpus'])

    def test_the_exhaustion_event_and_the_403_are_one_fact(self):
        # A namespace's own claim figures are the namespace's own data,
        # and this response publishes them. So the instance's own
        # record has to publish the same ones: the record the instance
        # carries and the refusal the client reads cannot disagree
        # about what was over (issue 4568), and a tenant told it is
        # three vCPUs short in the body but nothing in its event log
        # has lost the only figures it can act on.
        claim = self._claim(
            limit_cpus=2, limit_memory_mb=65536, limit_disk_gb=500)
        self._roomy(self.NODE_A)
        self._roomy(self.NODE_B)

        with mock.patch('shakenfist.eventlog.add_event') as events:
            with self._candidates(self.NODE_A, self.NODE_B):
                resp = self._post('over-its-claim', cpus=4)

        self.assertEqual(403, resp.status_code, resp.get_json())
        body = resp.get_json()

        recorded = self._exhaustion_events(
            events,
            'schedule failed, every candidate refused by capacity guard')
        self.assertEqual(1, len(recorded))
        _, _, extra = recorded[0]

        self.assertEqual([claim['uuid']], extra['claims'])
        self.assertEqual(2, extra['candidates_refused'])
        self.assertEqual(['claim'], extra['failing_stages'])

        # The response filters to the three fields an operator acts on;
        # the event carries the denial's own dicts, which are a
        # superset. What has to match is the fact: the same dimensions
        # named, with the same limit and the same shortfall.
        self.assertEqual(
            [(d['dimension'], d['limit'], d['shortfall'])
             for d in body['dimensions']],
            [(d['dimension'], d['limit'], d['shortfall'])
             for d in extra['claim_dimensions'] if d['exceeded']])

        # And still no node or cluster figure: a claim refusal says
        # nothing about either, and both nodes here had ample room.
        self.assertNotIn('dimensions', extra)
        self.assertNotIn(self.NODE_A, json.dumps(extra))

    def test_a_mixed_507s_event_publishes_no_claim_figures(self):
        # The other side of the discriminator. A mixed walk is answered
        # 507 with no figures at all, so the event must not publish a
        # claim figure the response withheld -- claim_only_denial()
        # makes that choice once, for both.
        with mock.patch(
                'shakenfist.instance.Instance.place_instance',
                side_effect=[self._denial('claim', self.CLAIM),
                             self._denial('node')]):
            with mock.patch('shakenfist.eventlog.add_event') as events:
                with self._candidates(self.NODE_A, self.NODE_B):
                    resp = self._post('mixed-refusal')

        self.assertEqual(507, resp.status_code, resp.get_json())
        self.assertNotIn('dimensions', resp.get_json())

        recorded = self._exhaustion_events(
            events,
            'schedule failed, every candidate refused by capacity guard')
        self.assertEqual(1, len(recorded))
        _, _, extra = recorded[0]
        self.assertEqual(
            {'candidates_refused': 2, 'failing_stages': ['claim', 'node'],
             'claims': [self.CLAIM], 'claim_dimensions': []},
            extra)

    def test_a_mixed_claim_and_node_refusal_is_still_a_507(self):
        # One candidate refused by the claim, the next by its own
        # capacity. The walk as a whole is then a cluster with no room
        # for this instance, which is a 507 a delete elsewhere can
        # clear -- so the presence of a claim denial is not what decides
        # the status code. Built by raising the denials directly because
        # the admission primitive cannot produce this mixture: the claim
        # stage gives the same answer at every candidate, which is
        # exactly why "every candidate" is the right discriminator.
        with mock.patch(
                'shakenfist.instance.Instance.place_instance',
                side_effect=[self._denial('claim', self.CLAIM),
                             self._denial('node')]):
            with self._candidates(self.NODE_A, self.NODE_B):
                resp = self._post('mixed-refusal')

        self.assertEqual(507, resp.status_code, resp.get_json())
        body = resp.get_json()
        self.assertEqual('capacity_guard', body['stage'])
        self.assertNotIn('claim', body)

    def test_the_instance_records_the_claim_stage_it_was_refused_at(self):
        # The refusal a client reads and the refusal left on the
        # instance have to be the same fact (issue 4568), so the stage
        # recorded before the error-delete is the claim stage and not
        # the guard stage a mixed refusal would record.
        self._claim(limit_cpus=2, limit_memory_mb=65536, limit_disk_gb=500)
        self._roomy(self.NODE_A)

        with mock.patch('shakenfist.instance.Instance.'
                        'enqueue_delete_due_error') as delete:
            with self._candidates(self.NODE_A):
                resp = self._post('records-the-stage', cpus=4)

        self.assertEqual(403, resp.status_code, resp.get_json())
        delete.assert_called_once_with(
            'scheduling failed', stage='capacity_claim')

    def test_a_claim_with_room_still_admits(self):
        # The other half of enforcement: a claim is a ceiling and not a
        # gate, so a placement which fits inside one is admitted and
        # charged against it. Without this, a guard which refused every
        # claimed namespace would pass the tests above.
        claim = self._claim(
            limit_cpus=8, limit_memory_mb=65536, limit_disk_gb=500)
        self._roomy(self.NODE_A)

        with self._candidates(self.NODE_A):
            resp = self._post('inside-its-claim', cpus=4)

        self.assertEqual(200, resp.status_code, resp.get_json())
        self.assertEqual(self.NODE_A, resp.get_json()['node'])
        self.assertEqual(4, claim['used_cpus'])


class ExternalApiBookedRoomRefusalTestCase(
        ExternalApiCreateAdmissionWalkTestCase):
    """``POST /instances`` says when booked room is what refused it.

    The node guard charges room a capacity claim has booked on a node
    alongside room its instances are using, so a node can refuse a
    create while standing well inside its real usage. That refusal is a
    507 like any other -- there is nowhere to put the instance -- but it
    is not one a wait clears: nothing is using the room, so no teardown
    returns it, and a booking stands until its holder spends or releases
    it. Its own stage is the only way to say so, because ``transient``
    is derived from the stage alone.

    The discriminator is the whole walk, exactly as the claim branch's
    is, and the mixtures below are what pin it rather than the positive
    case alone. Reporting a genuinely full cluster as merely booked
    tells a client not to retry something an instance teardown would
    clear in seconds, and sends an operator hunting for a holder who is
    not the problem.
    """

    CLAIM = 'd2c4e5a6-0f1b-4c3d-9e8f-7a6b5c4d3e2f'

    def _booked(self, node):
        # Four vCPUs of room, all of it booked by somebody's claim and
        # none of it in use. A one-vCPU create is refused -- used + held
        # + 1 is 5 against a limit of 4 -- and would have been admitted
        # with the booking taken out, which is the whole of the test the
        # published stage rests on. Memory and disk are roomy and
        # unbooked, so only the vCPU dimension carries the refusal.
        return self.mock_mariadb.set_node_capacity(
            node, limit_cpus=4, limit_memory_mb=65536, limit_disk_gb=500,
            held_cpus=4)

    def _booked_denial(self):
        # The denial a booked-only node reports: over the limit with the
        # booked part counted, inside it without. Raised directly where
        # a test needs a mixture the guard cannot produce by itself.
        return exceptions.CapacityAdmissionDenied(
            'node',
            [{'dimension': 'cpus', 'limit': 4.0, 'used': 4.0,
              'requested': 1.0, 'exceeded': True, 'shortfall': 1.0,
              'held': 4.0}])

    def test_a_booked_refusal_on_every_candidate_is_a_held_507(self):
        self._booked(self.NODE_A)
        self._booked(self.NODE_B)

        with self._candidates(self.NODE_A, self.NODE_B):
            resp = self._post('all-booked')

        self.assertEqual(507, resp.status_code, resp.get_json())
        # No wait returns room that nothing is using.
        self.assertNotIn('Retry-After', resp.headers)
        body = resp.get_json()
        self.assertEqual('capacity_held', body['stage'])
        self.assertIs(False, body['transient'])
        self.assertIn('2 candidates', body['error'])
        # Nothing was charged on the way to the refusal.
        self.assertEqual(
            0, self.mock_mariadb.node_capacity[self.NODE_A]['used_cpus'])
        self.assertEqual(
            0, self.mock_mariadb.node_capacity[self.NODE_B]['used_cpus'])

    def test_the_instance_records_the_stage_the_client_was_told(self):
        # The refusal a client reads and the refusal left on the
        # instance have to be the same fact (issue 4568), so the stage
        # recorded before the error-delete is asserted beside the one in
        # the body rather than on its own.
        self._booked(self.NODE_A)

        with mock.patch('shakenfist.instance.Instance.'
                        'enqueue_delete_due_error') as delete:
            with self._candidates(self.NODE_A):
                resp = self._post('records-the-held-stage')

        self.assertEqual(507, resp.status_code, resp.get_json())
        self.assertEqual('capacity_held', resp.get_json()['stage'])
        delete.assert_called_once_with(
            'scheduling failed', stage='capacity_held')

    def test_a_booked_node_beside_a_full_one_is_still_the_guard_stage(self):
        # One candidate refused because its room is booked, the next
        # because it has none at all. The walk as a whole is a cluster
        # with no room for this instance, which a delete elsewhere can
        # clear -- so it stays transient, and the presence of a booked
        # refusal is not what decides the stage.
        self._booked(self.NODE_A)
        self._full(self.NODE_B)

        with mock.patch('shakenfist.instance.Instance.'
                        'enqueue_delete_due_error') as delete:
            with self._candidates(self.NODE_A, self.NODE_B):
                resp = self._post('booked-and-full')

        self.assertEqual(507, resp.status_code, resp.get_json())
        body = resp.get_json()
        self.assertEqual('capacity_guard', body['stage'])
        self.assertIs(True, body['transient'])
        self.assertIn('Retry-After', resp.headers)
        # The stage recorded on the instance, asserted here as the held
        # case asserts its own: the branch derives both from one value,
        # but the two did once disagree (issue 4568) and the identity is
        # cheaper to assert than to re-derive.
        delete.assert_called_once_with(
            'scheduling failed', stage='capacity_guard')

    def test_a_booked_node_beside_a_claim_refusal_is_the_guard_stage(self):
        # Neither branch may claim a mixture. The claim branch requires
        # *every* denial to be a claim denial and this must not weaken
        # it, and the held branch requires every denial to be a booked
        # node denial -- so a walk carrying one of each is answered by
        # neither and falls through to the guard stage. Raised directly
        # because the admission primitive cannot produce this mixture:
        # the claim guard is namespace-denominated and gives the same
        # answer at every candidate.
        with mock.patch(
                'shakenfist.instance.Instance.place_instance',
                side_effect=[self._booked_denial(),
                             exceptions.CapacityAdmissionDenied(
                                 'claim',
                                 [{'dimension': 'cpus', 'limit': 2.0,
                                   'used': 2.0, 'requested': 1.0,
                                   'exceeded': True, 'shortfall': 1.0}],
                                 self.CLAIM)]):
            with mock.patch('shakenfist.instance.Instance.'
                            'enqueue_delete_due_error') as delete:
                with self._candidates(self.NODE_A, self.NODE_B):
                    resp = self._post('booked-and-over-claim')

        self.assertEqual(507, resp.status_code, resp.get_json())
        body = resp.get_json()
        self.assertEqual('capacity_guard', body['stage'])
        self.assertNotIn('claim', body)
        delete.assert_called_once_with(
            'scheduling failed', stage='capacity_guard')

    def test_a_booked_node_is_not_the_held_stage_when_it_admits(self):
        # The other half: a booking does not make a node refuse. One
        # vCPU of the four is booked, so a one-vCPU create fits and is
        # placed, and a guard which refused every booked node would pass
        # the tests above.
        self.mock_mariadb.set_node_capacity(
            self.NODE_A, limit_cpus=4, limit_memory_mb=65536,
            limit_disk_gb=500, held_cpus=1)

        with self._candidates(self.NODE_A):
            resp = self._post('room-to-spare')

        self.assertEqual(200, resp.status_code, resp.get_json())
        self.assertEqual(self.NODE_A, resp.get_json()['node'])


class HeldOnlyDenialTestCase(base.ShakenFistTestCase):
    """``_held_only_denial()`` on the denial shapes a walk can produce.

    The end-to-end tests above go through the guard, which can only
    produce the mixtures the guard itself produces. These are the
    shapes it cannot: a dimension-less denial from a lost booking, a
    denial whose detail read-back failed, and a demand refusal on a
    booked node.
    """

    def _node(self, dimensions):
        return {'failing_stage': 'node', 'dimensions': dimensions,
                'claim': '', 'demand_only': False}

    def _booked_cpus(self):
        # Over the limit with the booking counted, inside it without.
        return {'dimension': 'cpus', 'limit': 4.0, 'used': 4.0,
                'requested': 1.0, 'exceeded': True, 'shortfall': 1.0,
                'held': 4.0}

    def test_an_empty_walk_is_not_held_only(self):
        self.assertIsNone(api_instance._held_only_denial({}))

    def test_a_booked_walk_returns_its_denial(self):
        denial = self._node([self._booked_cpus()])

        self.assertIs(denial, api_instance._held_only_denial({'a': denial}))

    def test_a_lost_booking_entry_is_not_held_only(self):
        # A create which named a booking that had gone by the time the
        # admission ran is denied at the database tier's own 'hold'
        # stage: nothing was measured and the next thing to try is the
        # same node without the booking, so a retry can clear it. It
        # carries no dimensions either, so this also asserts that the
        # function tolerates an entry which is not a capacity denial
        # rather than reaching into dimensions it does not have.
        lost = {'failing_stage': instance.HOLD_DENIAL_STAGE,
                'dimensions': [], 'claim': '', 'demand_only': False}

        self.assertIsNone(api_instance._held_only_denial(
            {'a': self._node([self._booked_cpus()]), 'b': lost}))
        self.assertIsNone(api_instance._held_only_denial({'b': lost}))

    def test_a_cluster_entry_is_not_held_only(self):
        self.assertIsNone(api_instance._held_only_denial({
            'a': self._node([self._booked_cpus()]),
            'b': {'failing_stage': 'cluster', 'dimensions': [],
                  'claim': '', 'demand_only': False}}))

    def test_a_denial_with_no_dimensions_is_not_held_only(self):
        # The detail is read back after the guard's transaction rolled
        # back and that read is allowed to fail, because the denial is
        # already decided. An empty list therefore means the numbers are
        # unknown, which is not evidence that a booking refused
        # anything.
        self.assertIsNone(api_instance._held_only_denial({'a': self._node([])}))

    def test_a_real_shortage_under_the_booking_is_not_held_only(self):
        # Three of the four vCPUs are in use and the fourth is booked.
        # Taking the booking out still leaves the node one short, so the
        # refusal is a genuine shortage and a delete elsewhere can clear
        # it.
        self.assertIsNone(api_instance._held_only_denial({'a': self._node([
            {'dimension': 'cpus', 'limit': 4.0, 'used': 4.0,
             'requested': 2.0, 'exceeded': True, 'shortfall': 2.0,
             'held': 1.0}])}))

    def test_a_booked_node_beside_a_short_one_is_not_held_only(self):
        # Every candidate, or none. Both entries are node denials, so
        # neither is rejected by the stage test above, and the walk
        # reaches the dimension test as a genuine mixture: one node
        # refused by booked room alone, one with a real shortage under
        # it. The cluster had nowhere to put this instance, which a
        # delete elsewhere can clear, so the walk stays at the guard
        # stage. Asserted here and not only end to end because the
        # guard cannot be made to emit this pair on demand, and a walk
        # of one node cannot tell "every" from "any".
        self.assertIsNone(api_instance._held_only_denial({
            'a': self._node([self._booked_cpus()]),
            'b': self._node([
                {'dimension': 'cpus', 'limit': 4.0, 'used': 4.0,
                 'requested': 2.0, 'exceeded': True, 'shortfall': 2.0,
                 'held': 1.0}])}))

    def test_a_shortage_on_another_dimension_is_not_held_only(self):
        # One dimension booked-only, another genuinely short. The node
        # would have refused this create with every booking on it
        # released, so the booking is not what refused.
        self.assertIsNone(api_instance._held_only_denial({'a': self._node([
            self._booked_cpus(),
            {'dimension': 'memory_mb', 'limit': 2048.0, 'used': 2048.0,
             'requested': 1024.0, 'exceeded': True, 'shortfall': 1024.0,
             'held': 0.0}])}))

    def _consuming_allocation(self, limit, used, held, requested):
        # Built with the producer rather than hand-written, so this
        # suite and _capacity_dimension()'s charged handling are pinned
        # against each other: the node guard drops the request from its
        # allocation clauses for a consuming create, because the room is
        # already sitting in held_* on that row, so the detail reports
        # charged=False -- 'exceeded' recomputes used > limit while
        # 'requested' is still reported. A change to that flag has to
        # fail here rather than silently re-classify a refusal.
        return mariadb._capacity_dimension(
            'cpus', float(limit), float(used), float(requested),
            charged=False, held=float(held))

    def test_a_consuming_denial_refused_on_demand_is_not_held_only(self):
        # The direction the implicit walk can reach and nothing named:
        # a create consuming a booking on a node booked exactly to its
        # limit, refused by the demand clause. The allocation dimension
        # is *not* exceeded -- that is the whole point of dropping the
        # request for a consumption -- yet booked room still makes
        # 'limit < used + requested' true of it, so the second test
        # alone would read this as booked-only and answer a refusal no
        # wait can clear with a permanent stage. The demand dimension
        # carries no 'held' figure and is exceeded, which is what
        # answers no, and a booking has nothing to do with a node's
        # measured load.
        allocation = self._consuming_allocation(
            limit=4, used=4, held=1, requested=1)
        self.assertFalse(allocation['exceeded'])
        self.assertEqual(1.0, allocation['requested'])

        self.assertIsNone(api_instance._held_only_denial({'a': self._node([
            allocation,
            {'dimension': 'demand', 'limit': 12.0, 'used': 12.5,
             'requested': 10.0, 'exceeded': True, 'shortfall': 0.5,
             'cpu_load_1': 4.0, 'expected_demand': 8.5}])}))

    def test_a_consuming_denial_on_a_really_overbooked_row_is_not_held_only(
            self):
        # The other consuming shape: a ground-truth write has booked
        # this node past its limit, so even a create whose room is
        # already held is refused -- the allocation clause is
        # used + held <= limit with no request added, and that is what
        # fails. Taking the booked part back out still leaves the node
        # over, so the overbooking is real usage rather than booked
        # room, and a delete elsewhere clears it.
        allocation = self._consuming_allocation(
            limit=4, used=6, held=1, requested=1)
        self.assertTrue(allocation['exceeded'])

        self.assertIsNone(
            api_instance._held_only_denial({'a': self._node([allocation])}))

    def test_a_demand_refusal_on_a_booked_node_is_not_held_only(self):
        # The demand clause compares measured load and a feedforward
        # estimate, and carries no held figure because a booking has
        # nothing to do with either. Its exceeding is a refusal booked
        # room cannot explain, and it is one the walk's own waiver
        # re-pass exists for, so it must not be published as a booking's
        # doing.
        self.assertIsNone(api_instance._held_only_denial({'a': self._node([
            self._booked_cpus(),
            {'dimension': 'demand', 'limit': 6.0, 'used': 9.2,
             'requested': 1.0, 'exceeded': True, 'shortfall': 3.2,
             'cpu_load_1': 0.2, 'expected_demand': 9.0}])}))

    def test_an_unreported_held_figure_is_not_read_as_zero(self):
        # A reply from an sf-database predating the held wire field
        # carries no held key at all, and absent means "not reported"
        # rather than "nothing booked". Read as zero, every ordinary
        # full node would be published as a booked one.
        self.assertIsNone(api_instance._held_only_denial({'a': self._node([
            {'dimension': 'cpus', 'limit': 4.0, 'used': 4.0,
             'requested': 1.0, 'exceeded': True, 'shortfall': 1.0}])}))


class HeldOnlyAgreementTestCase(base.ShakenFistTestCase):
    """One verdict, asked through both of the paths which publish it.

    Two refusals in this API say "booked room alone refused this": the
    create whose every candidate was refused at the node stage, and the
    shape hold booking whose node guard matched no row. They are
    produced a tier apart and arrive in different record shapes -- a
    denial per candidate keyed by node, and a reply describing the one
    node whose UPDATE failed -- so each normalises at its own edge and
    both ask ``api_base.held_only_walk()``.

    This is the assertion that would rot silently if that stopped being
    true. A second classifier written against the second shape would
    agree on the day it was written and drift afterwards, and the drift
    is invisible until a client gives up on a refusal a teardown would
    have cleared, or retries one that stands until its holder releases
    it. So the figures below are put to both paths and the two answers
    are required to be the same answer, and the right one.

    The equivalent input is a one-candidate walk, because that is all a
    booking refusal can ever describe: it stops at the first node whose
    guarded UPDATE matched no row. "Every candidate, or none" over
    several nodes is the create path's alone and is asserted above.
    """

    # One node's reported figures, and whether booked room alone is
    # what refused them. The cases are the ones which distinguish the
    # verdict rather than every shape a guard can emit: each row is a
    # reason the answer is what it is.
    WALKS = [
        # Over the limit with the booking counted, inside it without.
        ('booked room alone',
         [{'dimension': 'cpus', 'limit': 4.0, 'used': 4.0,
           'requested': 1.0, 'exceeded': True, 'shortfall': 1.0,
           'held': 4.0}],
         True),
        # Three vCPUs in use and the fourth booked: releasing the
        # booking still leaves this two-vCPU request one short, so a
        # delete elsewhere can clear it.
        ('a real shortage under the booking',
         [{'dimension': 'cpus', 'limit': 4.0, 'used': 4.0,
           'requested': 2.0, 'exceeded': True, 'shortfall': 2.0,
           'held': 1.0}],
         False),
        # One dimension booked-only, another genuinely short. The node
        # would have refused with every booking on it released.
        ('a shortage on another dimension',
         [{'dimension': 'cpus', 'limit': 4.0, 'used': 4.0,
           'requested': 1.0, 'exceeded': True, 'shortfall': 1.0,
           'held': 4.0},
          {'dimension': 'memory_mb', 'limit': 2048.0, 'used': 2048.0,
           'requested': 1024.0, 'exceeded': True, 'shortfall': 1024.0,
           'held': 0.0}],
         False),
        # The detail is read back after the refusing transaction rolled
        # back, and that read is allowed to fail. Unknown figures are
        # not evidence a booking refused anything.
        ('no figures reported at all', [], False),
        # A reply from an sf-database predating the held wire field
        # carries no held key, and absent means "not reported" rather
        # than "nothing booked".
        ('an unreported held figure',
         [{'dimension': 'cpus', 'limit': 4.0, 'used': 4.0,
           'requested': 1.0, 'exceeded': True, 'shortfall': 1.0}],
         False),
        # A shape only the placement walk produces -- the booking guard
        # is allocation only and reports no demand dimension -- and the
        # point of one classifier is that it is answered once anyway.
        ('a demand refusal on a booked node',
         [{'dimension': 'cpus', 'limit': 4.0, 'used': 4.0,
           'requested': 1.0, 'exceeded': True, 'shortfall': 1.0,
           'held': 4.0},
          {'dimension': 'demand', 'limit': 6.0, 'used': 9.2,
           'requested': 1.0, 'exceeded': True, 'shortfall': 3.2,
           'cpu_load_1': 0.2, 'expected_demand': 9.0}],
         False),
    ]

    def _create_path(self, dimensions):
        """What the create path's walk of one refusing node answers."""
        return api_instance._held_only_denial(
            {'a': {'failing_stage': api_base.NODE_DENIAL_STAGE,
                   'dimensions': dimensions, 'claim': '',
                   'demand_only': False}}) is not None

    def _booking_path(self, dimensions):
        """What a booking refused by that node's guard answers."""
        return api_auth._claim_refusal_stage(
            ClaimRefused('node_capacity', dimensions=dimensions))

    def test_both_paths_reach_the_same_verdict(self):
        for name, dimensions, held_only in self.WALKS:
            create = self._create_path(dimensions)
            booking = self._booking_path(dimensions)
            self.assertEqual(
                create, booking == api_base.CAPACITY_HELD_STAGE,
                'the two paths disagree about %s' % name)
            self.assertEqual(
                held_only, create,
                'the create path is wrong about %s' % name)

    def test_the_booking_path_publishes_one_of_two_stages(self):
        # The verdict is a boolean and the refusal publishes a stage, so
        # the mapping between them is asserted too: booked room alone is
        # the held stage and anything else is the ordinary cluster
        # guard. Neither is None -- a booking refused by a node always
        # refused somewhere.
        for name, dimensions, held_only in self.WALKS:
            self.assertEqual(
                api_base.CAPACITY_HELD_STAGE if held_only
                else api_base.CAPACITY_GUARD_STAGE,
                self._booking_path(dimensions),
                'the booking path is wrong about %s' % name)

    def test_the_two_stages_disagree_about_waiting(self):
        # Which is the whole reason the classification exists: a client
        # doing the right thing with the contract retries one of these
        # and gives up on the other, so a drift between the publishers
        # is a client giving up on a refusal a teardown would clear.
        self.assertTrue(constants.capacity_refusal_is_transient(
            api_base.CAPACITY_GUARD_STAGE))
        self.assertFalse(constants.capacity_refusal_is_transient(
            api_base.CAPACITY_HELD_STAGE))


class ExternalApiCreateHeldShapeTestCase(ExternalApiCreateAdmissionWalkTestCase):
    """``POST /instances`` consuming a capacity hold the caller names.

    A create may name one of its namespace's capacity holds, and that
    reference is answered rather than treated as a hint. Five ways it
    can fail to be honourable, and where each is answered, is the whole
    contract:

    * A uuid which is not a hold of this namespace's active claim is a
      404 whose body says neither whose hold it is nor whether the uuid
      exists at all.
    * A hold which exists but cannot be used is a 409 carrying a token
      in its own ``reason`` key -- ``consumed``, ``displaced``,
      ``too_small`` or ``node_not_a_candidate``. None of them is a
      capacity refusal, so none is a 507 and none carries a
      ``Retry-After``: no wait makes a taken hold untaken.
    * Four of those five need only the hold's row and the requested
      shape, so they are answered before anything is created. The fifth
      needs the candidate list, which needs the instance, so it is
      answered after it with the half-built instance torn down exactly
      as the capacity refusals on that path tear it down.

    A reference which does resolve pins the create to that hold's node
    and that hold alone. There is no fallback to another hold, no other
    candidate, and a capacity refusal there is the ordinary refusal that
    node would give -- which is what makes the pin worth testing against
    a roomy second candidate rather than against an empty cluster.
    """

    CLAIM = 'f1e2d3c4-0f1b-4c3d-9e8f-7a6b5c4d3e2f'
    OTHER_CLAIM = 'a9b8c7d6-0f1b-4c3d-9e8f-7a6b5c4d3e2f'

    def setUp(self):
        super().setUp()
        # Room to spare, so nothing in this suite is refused by the
        # namespace's own ceiling: these tests are about the booking.
        self.claim = self.mock_mariadb.set_namespace_claim(
            'system', claim_uuid=self.CLAIM, limit_cpus=16,
            limit_memory_mb=65536, limit_disk_gb=500)

    def _exactly_one(self, node):
        """A node sized to exactly the instance ``_post()`` creates."""
        return self.mock_mariadb.set_node_capacity(
            node, limit_cpus=1, limit_memory_mb=1024, limit_disk_gb=8)

    def _book(self, node, claim_uuid=None, cpus=1, memory_mb=1024,
              disk_gb=8):
        """Book one shape onto a node and return its hold uuid."""
        result = mariadb.book_claim_holds(
            claim_uuid or self.CLAIM,
            [{'node_uuid': node, 'cpus': cpus, 'memory_mb': memory_mb,
              'disk_gb': disk_gb}])
        self.assertTrue(result['booked'], result)
        return result['holds'][0]['uuid']

    def _hold(self, hold_uuid):
        return self.mock_mariadb.namespace_claim_holds[hold_uuid]

    def test_another_namespaces_hold_is_not_found(self):
        # Asserted on the body as well as the status, because the status
        # alone is satisfied by a message which names the owner -- and a
        # hold uuid is addressable without a namespace in the URL, so a
        # refusal which distinguished "not yours" from "not there" would
        # hand a caller a probe for other namespaces' bookings.
        self.mock_mariadb.set_namespace_claim(
            'two', claim_uuid=self.OTHER_CLAIM, limit_cpus=16,
            limit_memory_mb=65536, limit_disk_gb=500)
        self._roomy(self.NODE_A)
        theirs = self._book(self.NODE_A, claim_uuid=self.OTHER_CLAIM)

        with mock.patch('shakenfist.instance.Instance.new') as new:
            with self._candidates(self.NODE_A):
                resp = self._post('not-my-hold', hold=theirs)

        self.assertEqual(404, resp.status_code, resp.get_json())
        body = resp.get_json()
        self.assertEqual('namespace claim hold not found', body['error'])
        serialised = json.dumps(body)
        self.assertNotIn('two', serialised)
        self.assertNotIn(self.OTHER_CLAIM, serialised)
        self.assertNotIn(theirs, serialised)
        # A refused reference creates nothing.
        self.assertFalse(new.called)
        self.assertEqual('', self._hold(theirs)['instance_uuid'])

    def test_an_unknown_hold_is_not_found(self):
        # The same answer for a uuid which is nobody's hold, which is
        # what makes the refusal above say nothing: the two are
        # indistinguishable to the caller.
        self._roomy(self.NODE_A)

        with self._candidates(self.NODE_A):
            resp = self._post('no-such-hold', hold=str(uuid4()))

        self.assertEqual(404, resp.status_code, resp.get_json())
        self.assertEqual(
            'namespace claim hold not found', resp.get_json()['error'])

    def test_a_consumed_hold_is_a_409(self):
        self._roomy(self.NODE_A)
        hold = self._book(self.NODE_A)
        # Another create got there first and the row says whose.
        self._hold(hold)['instance_uuid'] = str(uuid4())

        with mock.patch('shakenfist.instance.Instance.new') as new:
            with self._candidates(self.NODE_A):
                resp = self._post('already-spent', hold=hold)

        self.assertEqual(409, resp.status_code, resp.get_json())
        self.assertEqual('consumed', resp.get_json()['reason'])
        self.assertNotIn('Retry-After', resp.headers)
        self.assertFalse(new.called)
        # And no retained-hold pair: a booking another create has spent
        # is the one which did not survive for this caller, so naming it
        # as retained would be untrue.
        self.assertNotIn('hold', resp.get_json())
        self.assertNotIn('hold_retained', resp.get_json())

    def test_a_displaced_hold_is_a_409(self):
        self._roomy(self.NODE_A)
        hold = self._book(self.NODE_A)
        # Booked on no node, so it defends nothing and has nowhere to
        # place this instance.
        self._hold(hold)['node_uuid'] = ''

        with mock.patch('shakenfist.instance.Instance.new') as new:
            with self._candidates(self.NODE_A):
                resp = self._post('nowhere-booked', hold=hold)

        self.assertEqual(409, resp.status_code, resp.get_json())
        self.assertEqual('displaced', resp.get_json()['reason'])
        self.assertNotIn('Retry-After', resp.headers)
        self.assertFalse(new.called)

    def test_a_hold_smaller_than_the_request_is_a_409(self):
        # Short on one dimension only, and one is enough: the create
        # asks for 1024MB and the booking covers half of it.
        self._roomy(self.NODE_A)
        hold = self._book(self.NODE_A, memory_mb=512)

        with mock.patch('shakenfist.instance.Instance.new') as new:
            with self._candidates(self.NODE_A):
                resp = self._post('too-big-for-it', hold=hold)

        self.assertEqual(409, resp.status_code, resp.get_json())
        self.assertEqual('too_small', resp.get_json()['reason'])
        self.assertNotIn('Retry-After', resp.headers)
        self.assertFalse(new.called)
        self.assertEqual('', self._hold(hold)['instance_uuid'])

    def _dropped(self, dropped_at, name='dropped-by-the-filters'):
        """Refuse a held create whose node left the walk at ``dropped_at``.

        The cluster is the same in every case -- both nodes have ample
        room, the booking is on NODE_A and only NODE_B survived the walk
        -- so the only thing which varies between these tests is the
        stage the walk recorded against NODE_A. Which is the point: the
        request, the booking and the cluster say nothing about whether
        this refusal is worth retrying, and the stage says all of it.
        """
        self._roomy(self.NODE_A)
        self._roomy(self.NODE_B)
        hold = self._book(self.NODE_A)

        with mock.patch('shakenfist.instance.Instance.'
                        'enqueue_delete_due_error') as delete:
            with self._candidates(
                    self.NODE_B,
                    dropped_at=({self.NODE_A: dropped_at} if dropped_at
                                else {})):
                resp = self._post(name, hold=hold)

        return resp, delete, hold

    def test_a_hold_dropped_at_a_transient_stage_is_a_507(self):
        # The booked node was dropped on idle memory, which is a
        # momentary shortage: the room comes back when something on that
        # node stops using it, within seconds. So this is the ordinary
        # capacity refusal that node would have given any create, and it
        # is published as one -- with the stage, so the transience and
        # the Retry-After are read off the same classification every
        # other capacity refusal in the API is read off, rather than
        # being decided again here.
        resp, delete, hold = self._dropped('sufficient_idle_memory')

        self.assertEqual(507, resp.status_code, resp.get_json())
        body = resp.get_json()
        self.assertEqual('sufficient_idle_memory', body['stage'])
        self.assertIs(True, body['transient'])
        self.assertEqual('15', resp.headers.get('Retry-After'))
        # Not the 409's token: a client switching on 'reason' must not
        # see this case there any more, because it would give up on a
        # refusal a wait clears.
        self.assertNotIn('reason', body)
        # The record left behind says what the client was told.
        delete.assert_called_once_with(
            'scheduling failed', stage='sufficient_idle_memory')
        # Nothing was placed on the candidate that did have room, and
        # the booking is still there for the retry this response invites.
        self.assertEqual(
            0, self.mock_mariadb.node_capacity[self.NODE_B]['used_cpus'])
        self.assertEqual('', self._hold(hold)['instance_uuid'])

    def test_a_hold_dropped_at_a_permanent_stage_is_a_409(self):
        # cpu_max_per_instance is a fact about the request against the
        # node, not a shortage: the same create would be refused in
        # fifteen seconds and after every instance on the cluster had
        # been deleted. There is nothing to wait for, so the refusal
        # stays the durable conflict it was.
        resp, delete, hold = self._dropped('cpu_max_per_instance')

        self.assertEqual(409, resp.status_code, resp.get_json())
        self.assertEqual(
            'node_not_a_candidate', resp.get_json()['reason'])
        self.assertNotIn('Retry-After', resp.headers)
        # The half-built instance is torn down, exactly as the other
        # refusals on this path tear theirs down, and it carries the
        # stage the walk recorded even though the response does not:
        # the token is what a client switches on, and the stage is what
        # an operator reads off the instance afterwards (issue 4568).
        # The stage classifies as not worth waiting out, so error_
        # transient stays false and the 409's contract does not move.
        delete.assert_called_once_with(
            'scheduling failed', stage='cpu_max_per_instance')
        self.assertFalse(
            constants.capacity_refusal_is_transient('cpu_max_per_instance'))
        self.assertEqual(
            0, self.mock_mariadb.node_capacity[self.NODE_B]['used_cpus'])
        self.assertEqual('', self._hold(hold)['instance_uuid'])

    def test_a_hold_dropped_with_no_stage_recorded_is_a_409(self):
        # The case which must not be read as an oversight. A node the
        # affinity tier narrowing set aside carries no entry at all,
        # because being refused by the company it would have kept is not
        # a filter stage and has no stage label -- so "absent" means "no
        # stage can honestly be named", and the honest answer is the
        # 409 rather than a 507 carrying a stage this handler invented.
        resp, delete, hold = self._dropped(None)

        self.assertEqual(409, resp.status_code, resp.get_json())
        self.assertEqual(
            'node_not_a_candidate', resp.get_json()['reason'])
        self.assertNotIn('Retry-After', resp.headers)
        self.assertNotIn('stage', resp.get_json())
        # Nothing recorded against the instance either, and None rather
        # than an empty string: absent is what "no stage can honestly be
        # named" means on every other path, and a '' would read back as
        # a stage whose name nobody can look up.
        delete.assert_called_once_with('scheduling failed', stage=None)
        self.assertEqual(
            0, self.mock_mariadb.node_capacity[self.NODE_B]['used_cpus'])
        self.assertEqual('', self._hold(hold)['instance_uuid'])

    def test_a_refused_named_hold_is_reported_as_retained(self):
        # The second question a refused caller has: the create failed,
        # but is the room I booked still mine? It is -- nothing on these
        # paths releases or consumes a booking -- and both sides of the
        # split say so, so a client does not have to know which refusal
        # it got in order to find out.
        for index, (stage, status) in enumerate(
                [('sufficient_idle_memory', 507),
                 ('cpu_max_per_instance', 409),
                 (None, 409)]):
            resp, _, hold = self._dropped(
                stage, name='retained-%d' % index)
            body = resp.get_json()
            self.assertEqual(status, resp.status_code, body)
            self.assertEqual(hold, body['hold'], 'stage %s' % stage)
            self.assertIs(True, body['hold_retained'], 'stage %s' % stage)
            # And it really is retained, not merely claimed to be.
            self.assertEqual('', self._hold(hold)['instance_uuid'])

    def test_an_emptied_walk_retains_a_named_hold(self):
        # The other site which can refuse a create that named a booking
        # before any placement is attempted: the walk raised rather than
        # returning a thinner list, so there is no candidate list to ask
        # about the booked node at all. The refusal is about the cluster
        # and the booking is untouched, which is the same answer.
        self._roomy(self.NODE_A)
        hold = self._book(self.NODE_A)

        fake = mock.MagicMock()
        fake.find_candidates.side_effect = exceptions.LowResourceException(
            'No nodes remaining at scheduling stage sufficient_idle_cpu',
            stage='sufficient_idle_cpu')
        with mock.patch(
                'shakenfist.external_api.instance.SCHEDULER', fake):
            resp = self._post('nothing-survived', hold=hold)

        self.assertEqual(507, resp.status_code, resp.get_json())
        body = resp.get_json()
        self.assertEqual('sufficient_idle_cpu', body['stage'])
        self.assertIs(True, body['transient'])
        self.assertEqual(hold, body['hold'])
        self.assertIs(True, body['hold_retained'])
        self.assertEqual('', self._hold(hold)['instance_uuid'])

    def test_an_unsatisfiable_affinity_retains_a_named_hold(self):
        # The third refusal a named booking can meet after the instance
        # exists, and the one the rule nearly had an exception for. Hard
        # affinity emptied the walk, so this refusal is not about the
        # booked node at all -- but the booking is retained here exactly
        # as it is everywhere else, and a caller is told so rather than
        # having to know that this one 409 is different. The 409 itself
        # is unchanged: no reason token, because the constraint is in
        # the sentence, and no stage, because this is not a capacity
        # refusal.
        self._roomy(self.NODE_A)
        hold = self._book(self.NODE_A)

        fake = mock.MagicMock()
        fake.find_candidates.side_effect = (
            exceptions.AffinityConstraintUnsatisfiable(
                "no node satisfies require_with_tag=['database'] at "
                'stage affinity_constraints',
                stage='affinity_constraints'))
        with mock.patch(
                'shakenfist.external_api.instance.SCHEDULER', fake):
            resp = self._post('affinity-with-a-booking', hold=hold)

        self.assertEqual(409, resp.status_code, resp.get_json())
        body = resp.get_json()
        self.assertEqual(hold, body['hold'])
        self.assertIs(True, body['hold_retained'])
        self.assertIn('require_with_tag', body['error'])
        self.assertNotIn('reason', body)
        self.assertNotIn('stage', body)
        self.assertNotIn('Retry-After', resp.headers)
        # And it really is retained, not merely claimed to be.
        self.assertEqual('', self._hold(hold)['instance_uuid'])

    def test_an_unsatisfiable_affinity_without_a_hold_is_unchanged(self):
        # The pair to the test above: a create which named no booking
        # gets the body sf_api.error() builds, untouched, rather than
        # the same two keys rebuilt by this API's own assembler.
        self._roomy(self.NODE_A)

        fake = mock.MagicMock()
        fake.find_candidates.side_effect = (
            exceptions.AffinityConstraintUnsatisfiable(
                'nowhere', stage='affinity_constraints'))
        with mock.patch(
                'shakenfist.external_api.instance.SCHEDULER', fake):
            resp = self._post('affinity-no-booking')

        self.assertEqual(409, resp.status_code, resp.get_json())
        self.assertEqual({'error', 'status'}, set(resp.get_json()))

    def test_a_create_which_named_no_hold_says_nothing_about_one(self):
        # The implicit path, and the limit the fields are deliberately
        # drawn at. A create which names no booking may still consume
        # one -- the placement walk resolves whichever of the
        # namespace's bookings fits best -- but that happens below this
        # handler, which is never told a booking was involved. A caller
        # which asked about no booking is told about none rather than
        # being told about one the handler would have had to guess at.
        self._roomy(self.NODE_A)
        self._book(self.NODE_A)

        fake = mock.MagicMock()
        fake.find_candidates.side_effect = exceptions.LowResourceException(
            'No nodes remaining at scheduling stage sufficient_idle_cpu',
            stage='sufficient_idle_cpu')
        with mock.patch(
                'shakenfist.external_api.instance.SCHEDULER', fake):
            resp = self._post('no-hold-named')

        self.assertEqual(507, resp.status_code, resp.get_json())
        body = resp.get_json()
        # The transience contract both paths carry is still there; only
        # the booking fields are absent.
        self.assertEqual('sufficient_idle_cpu', body['stage'])
        self.assertIs(True, body['transient'])
        self.assertNotIn('hold', body)
        self.assertNotIn('hold_retained', body)

    def test_a_resolvable_hold_places_on_its_node_and_consumes_it(self):
        # The pin is what this asserts, so the cluster is arranged so
        # that an unpinned create would land somewhere else: both nodes
        # are sized to exactly this instance and both carry a booking it
        # fits, and NODE_B leads the candidate list, so the walk's own
        # resolution would place on NODE_B. Naming NODE_A's booking has
        # to beat that, and nothing else about the request says NODE_A.
        self._exactly_one(self.NODE_A)
        self._exactly_one(self.NODE_B)
        mine = self._book(self.NODE_A)
        other = self._book(self.NODE_B)

        with self._candidates(self.NODE_B, self.NODE_A):
            resp = self._post('on-my-own-booking', hold=mine)

        self.assertEqual(200, resp.status_code, resp.get_json())
        self.assertEqual(self.NODE_A, resp.get_json()['node'])
        # The named booking is consumed by this instance...
        self.assertEqual(
            resp.get_json()['uuid'], self._hold(mine)['instance_uuid'])
        # ... the room moved rather than being charged twice ...
        row = self.mock_mariadb.node_capacity[self.NODE_A]
        self.assertEqual(1, row['used_cpus'])
        self.assertEqual(0, row['held_cpus'])
        # ... and the node the walk would have chosen for itself was
        # neither placed on nor drawn down.
        self.assertEqual(
            0, self.mock_mariadb.node_capacity[self.NODE_B]['used_cpus'])
        self.assertEqual('', self._hold(other)['instance_uuid'])

    def test_a_booking_named_in_another_spelling_is_still_found(self):
        # The ``hold`` parameter is declared with the uuid format, which
        # takes every spelling uuid.UUID() takes and hands the handler
        # the caller's own, because that layer is check-only. The
        # rows carry str(uuid4()), so a raw string comparison answered
        # 404 for a booking which exists and is consumable -- while
        # DELETE of the very same reference worked, since the delete
        # path normalises below this layer. Every other test in this
        # class spells a reference exactly as the server answered with
        # it, which is why none of them could see it (review round two,
        # item 1).
        self._roomy(self.NODE_A)
        spellings = {
            'uppercase': str.upper,
            'undashed': lambda u: u.replace('-', ''),
            'braced': lambda u: '{%s}' % u,
            'urn': lambda u: 'urn:uuid:%s' % u,
        }

        for label, spell in spellings.items():
            with self.subTest(spelling=label):
                hold = self._book(self.NODE_A)
                named = spell(hold)
                # Guards the test itself: a spelling which came out
                # canonical would pass whatever the handler did.
                self.assertNotEqual(hold, named)

                with self._candidates(self.NODE_A):
                    resp = self._post('spelled-%s' % label, hold=named)

                self.assertEqual(200, resp.status_code, resp.get_json())
                # Resolved, pinned to the booking's node, and the row
                # the caller named is the row that was consumed.
                self.assertEqual(self.NODE_A, resp.get_json()['node'])
                self.assertEqual(
                    resp.get_json()['uuid'],
                    self._hold(hold)['instance_uuid'])

    def test_a_reference_which_is_not_a_uuid_at_all_is_not_found(self):
        # Pinned at 'warn' because the format refuses this string when
        # validation is enforced: this is the answer once an operator
        # has rolled API_VALIDATION_MODE back, which is the whole reason
        # a handler may not rest on a check-only layer. Parsing the
        # reference is what makes it the undisclosing 404 the three
        # other resolution failures get, rather than the 500 an
        # unhandled ValueError would be.
        self.set_validation_mode('warn')
        self._roomy(self.NODE_A)

        with mock.patch('shakenfist.instance.Instance.new') as new:
            with self._candidates(self.NODE_A):
                resp = self._post('not-even-a-uuid', hold='definitely-not')

        self.assertEqual(404, resp.status_code, resp.get_json())
        self.assertEqual(
            'namespace claim hold not found', resp.get_json()['error'])
        self.assertFalse(new.called)

    def test_a_booking_cannot_be_spent_past_its_claims_own_ceiling(self):
        # A hold is room on a node, not room inside the claim's
        # aggregate, and the two guards are written to different terms:
        # booking is SUM(holds) + requested <= limit and ignores used_*,
        # while the create which consumes the booking is charged used_*
        # + request <= limit like any other create. Both halves are
        # reachable at once, so a claim whose aggregate is already spent
        # books successfully and then cannot spend what it booked.
        #
        # The holder-visible end of that is what this asserts; the
        # database tier's half is ConsumingDenialDetailTestCase. It is
        # the non-promise documented under "What a hold promises, and
        # what it does not" in docs/operator_guide/scheduler.md, and the
        # test is here so the behaviour is pinned where it is described.
        self.mock_mariadb.set_namespace_claim(
            'system', claim_uuid=self.CLAIM, limit_cpus=1,
            limit_memory_mb=65536, limit_disk_gb=500, used_cpus=1)
        self._roomy(self.NODE_A)
        hold = self._book(self.NODE_A)

        with mock.patch('shakenfist.instance.Instance.'
                        'enqueue_delete_due_error') as delete:
            with self._candidates(self.NODE_A):
                resp = self._post('claim-already-spent', hold=hold)

        self.assertEqual(403, resp.status_code, resp.get_json())
        body = resp.get_json()
        self.assertEqual('capacity_claim', body['stage'])
        self.assertIs(False, body['transient'])
        # The refusal says nothing about the booking, because the claim
        # stage is not where a hold is considered -- which is exactly
        # why the operator guide has to say this happens.
        self.assertNotIn(hold, json.dumps(body))
        delete.assert_called_once_with(
            'scheduling failed', stage='capacity_claim')
        # And the room stays booked on the node: the refusal consumed
        # nothing and released nothing.
        self.assertEqual('', self._hold(hold)['instance_uuid'])
        self.assertEqual(
            1, self.mock_mariadb.node_capacity[self.NODE_A]['held_cpus'])

    def test_a_hold_taken_between_the_guard_and_the_admission_is_a_409(self):
        # The race the guard above cannot close: the booking was there
        # when the reference was resolved and gone when the transaction
        # ran. The node said nothing about its room -- it has plenty --
        # so this is not a 507, and the create is not quietly placed
        # without the booking it asked for either.
        self._roomy(self.NODE_A)
        hold = self._book(self.NODE_A)

        def _taken(*args, **kwargs):
            self._hold(hold)['instance_uuid'] = str(uuid4())
            raise exceptions.CapacityAdmissionDenied('hold', [])

        with mock.patch('shakenfist.instance.Instance.place_instance',
                        side_effect=_taken) as place:
            with mock.patch('shakenfist.instance.Instance.'
                            'enqueue_delete_due_error') as delete:
                with self._candidates(self.NODE_A):
                    resp = self._post('lost-the-race', hold=hold)

        self.assertEqual(409, resp.status_code, resp.get_json())
        # The token is read off the row as it stands now rather than
        # guessed at, so it says what actually became of the booking.
        self.assertEqual('consumed', resp.get_json()['reason'])
        # Answered after the instance exists, where the refusals around
        # it carry the pair, and still without it: the omission belongs
        # to this token rather than to the stage.
        self.assertNotIn('hold', resp.get_json())
        self.assertNotIn('hold_retained', resp.get_json())
        # One attempt, and no unheld retry of the same node.
        self.assertEqual(1, place.call_count)
        delete.assert_called_once_with('scheduling failed')

    def test_a_hold_released_between_the_guard_and_the_admission_is_404(self):
        # The same race the other way: the booking is gone rather than
        # spent, so there is no row left to refuse against and the
        # answer is the one a reference that never resolved gets.
        self._roomy(self.NODE_A)
        hold = self._book(self.NODE_A)

        def _released(*args, **kwargs):
            del self.mock_mariadb.namespace_claim_holds[hold]
            raise exceptions.CapacityAdmissionDenied('hold', [])

        with mock.patch('shakenfist.instance.Instance.place_instance',
                        side_effect=_released):
            with mock.patch('shakenfist.instance.Instance.'
                            'enqueue_delete_due_error') as delete:
                with self._candidates(self.NODE_A):
                    resp = self._post('released-mid-create', hold=hold)

        self.assertEqual(404, resp.status_code, resp.get_json())
        self.assertEqual(
            'namespace claim hold not found', resp.get_json()['error'])
        delete.assert_called_once_with('scheduling failed')

    def test_a_create_with_no_hold_key_takes_the_path_it_took_before(self):
        # The regression guard for every create in the cluster. With the
        # key absent nothing resolves a reference, the walk is handed
        # the whole candidate list, and it is handed no booking to pin
        # itself to -- which is what the implicit resolution inside the
        # walk relies on.
        self._roomy(self.NODE_A)
        self._roomy(self.NODE_B)

        with mock.patch('shakenfist.namespace_claim.'
                        'active_claim_hold') as resolve:
            with mock.patch('shakenfist.instance.Instance.'
                            'place_on_candidates',
                            return_value=(self.NODE_A, {})) as walk:
                with self._candidates(self.NODE_A, self.NODE_B):
                    resp = self._post('no-hold-key')

        self.assertEqual(200, resp.status_code, resp.get_json())
        self.assertFalse(resolve.called)
        args, kwargs = walk.call_args
        self.assertEqual([self.NODE_A, self.NODE_B], args[0])
        self.assertEqual('', kwargs['hold'])

    def test_a_create_with_no_hold_key_still_consumes_the_best_fit(self):
        # And the implicit consumption itself still works, which the
        # seam assertion above cannot show. NODE_A is sized to exactly
        # this instance and wholly booked and NODE_B is full, so the
        # only way this create is placed at all is the booking the walk
        # resolved for itself.
        self._exactly_one(self.NODE_A)
        self._full(self.NODE_B)
        hold = self._book(self.NODE_A)

        with self._candidates(self.NODE_B, self.NODE_A):
            resp = self._post('implicit-best-fit')

        self.assertEqual(200, resp.status_code, resp.get_json())
        self.assertEqual(self.NODE_A, resp.get_json()['node'])
        self.assertEqual(
            resp.get_json()['uuid'], self._hold(hold)['instance_uuid'])


class ExternalApiExceptionRecordingTestCase(ExternalApiTestCase):
    """Test that exceptions during JSON serialization are recorded."""

    def test_json_serialization_error_recorded(self):
        """Test that UUID serialization errors are caught by the signal handler.

        Flask-RESTful has its own error handling that bypasses Flask's
        @app.errorhandler decorator. We use the got_request_exception signal
        to record exceptions that occur during JSON response serialization.
        """
        from uuid import UUID

        self.mock_mariadb.create_instance('barry')

        # Mock external_view to return an unserializable UUID
        def bad_external_view(namespace=None, **kwargs):
            return {'uuid': UUID('12345678-1234-5678-1234-567812345678')}

        # Disable testing/debug mode temporarily so exceptions don't propagate
        # and we can verify the signal handler is called
        external_api.app.testing = False
        external_api.app.debug = False
        external_api.app.config['PROPAGATE_EXCEPTIONS'] = False

        try:
            with mock.patch('shakenfist.instance.Instance.external_view',
                            bad_external_view):
                # Make request that will fail during JSON serialization
                resp = self.client.get(
                    '/instances/barry',
                    headers={'Authorization': self.auth_token})

                # The response should be a 500 error
                self.assertEqual(500, resp.status_code)

                # Verify that record_exception was called via the signal
                # The mock is from base.ShakenFistTestCase
                self.mock_record_exception.assert_called()
        finally:
            # Restore testing mode
            external_api.app.testing = True


class ExternalApiInstanceDiskLoopTestCase(ExternalApiInstanceTestCase):
    """Tests for the disk-loop artifact-fetch logic in InstancesEndpoint.post.

    The disk loop resolves the artifact eagerly and passes artifact_uuid into afo_create_and_enqueue, and to build
    instance_start_dependencies passed as depends_on to
    nino_create_and_enqueue.  These tests verify that contract.

    Resolution is by ownership rather than visibility (#3640), so the
    mocks below stand in for owned_from_url_or_new rather than from_url.
    Which resolver runs is the substance of that change rather than an
    incidental detail: from_url could land the fetch -- and so add_index,
    and so delete_old_versions -- on an artifact belonging to another
    namespace. What a caller may boot from is a wider question than what
    it may write to, and it gets answered separately, in the disk_base
    loop rather than here.
    """

    # Valid UUID4 values (version nibble = 4).
    ARTIFACT_UUID = '11111111-2222-4333-8444-555555555555'
    BLOB_UUID = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'
    FETCH_OP_UUID_1 = 'f1111111-2222-4333-8444-000000000001'
    FETCH_OP_UUID_2 = 'f2222222-3333-4444-8555-000000000002'

    def _fake_artifact(self):
        """Return a minimal mock artifact with a uuid and add_event."""
        a = mock.MagicMock()
        a.uuid = self.ARTIFACT_UUID
        return a

    @mock.patch(
        'shakenfist.external_api.instance.nino_create_and_enqueue')
    @mock.patch(
        'shakenfist.instance.afo_create_and_enqueue')
    @mock.patch(
        'shakenfist.external_api.instance.Artifact.owned_from_url_or_new')
    def test_post_instance_disk_loop_enqueues_artifact_fetch(
            self, mock_resolve, mock_afo, mock_nino):
        """A disk with a plain URL triggers afo_create_and_enqueue with
        the artifact UUID and nino_create_and_enqueue with a depends_on list."""
        fake_artifact = self._fake_artifact()
        mock_resolve.return_value = fake_artifact

        fetch_op_uuid = self.FETCH_OP_UUID_1
        from shakenfist.schema.object_types import ObjectType as _OT
        mock_afo.return_value = (_OT.ARTIFACT_FETCH_OP, fetch_op_uuid)
        mock_nino.return_value = (_OT.NODE_INST_NETDESC_OP, str(uuid4()))

        resp = self.client.post(
            '/instances',
            headers={'Authorization': self.auth_token},
            data=json.dumps({
                'name': 'test-disk-loop',
                'cpus': 1,
                'memory': 1024,
                'network': [],
                'disk': [{'size': 8, 'base': 'https://example.com/img.qcow2'}],
                'namespace': 'system',
            }))
        self.assertEqual(200, resp.status_code, resp.get_json())

        # The fetch loop must have resolved the URL by ownership.
        url_arg = 'https://example.com/img.qcow2'
        resolved_urls = [
            c.args[1] if len(c.args) > 1 else c.kwargs.get('url', '')
            for c in mock_resolve.call_args_list
        ]
        self.assertIn(
            url_arg, resolved_urls,
            f'Expected {url_arg!r} in owned_from_url_or_new calls, '
            f'got {resolved_urls!r}')

        # afo_create_and_enqueue must have been called with artifact_uuid
        # matching the resolved artifact's UUID.
        mock_afo.assert_called()
        afo_kwargs = mock_afo.call_args.kwargs
        self.assertEqual(str(afo_kwargs.get('artifact_uuid')),
                         str(self.ARTIFACT_UUID))

        # nino_create_and_enqueue must have been called with a non-None
        # depends_on list that references the fetch operation.
        mock_nino.assert_called()
        nino_kwargs = mock_nino.call_args.kwargs
        depends_on = nino_kwargs.get('depends_on')
        self.assertIsNotNone(depends_on,
                             'depends_on must not be None when there is a fetch op')
        self.assertTrue(
            len(depends_on) > 0,
            'depends_on must contain at least one dependency')
        dep = depends_on[0]
        self.assertEqual(str(dep.op_uuid), fetch_op_uuid)

    @mock.patch(
        'shakenfist.external_api.instance.nino_create_and_enqueue')
    @mock.patch(
        'shakenfist.instance.afo_create_and_enqueue')
    @mock.patch(
        'shakenfist.external_api.instance.Artifact.owned_from_url_or_new')
    def test_post_instance_disk_loop_blob_uuid_branch(
            self, mock_resolve, mock_afo, mock_nino):
        """A disk with blob_uuid resolves the BLOB_URL prefixed URL in the
        artifact-fetch loop."""
        fake_artifact = self._fake_artifact()
        mock_resolve.return_value = fake_artifact

        from shakenfist.schema.object_types import ObjectType as _OT
        mock_afo.return_value = (
            _OT.ARTIFACT_FETCH_OP, self.FETCH_OP_UUID_2)
        mock_nino.return_value = (_OT.NODE_INST_NETDESC_OP, str(uuid4()))

        resp = self.client.post(
            '/instances',
            headers={'Authorization': self.auth_token},
            data=json.dumps({
                'name': 'test-blob-uuid',
                'cpus': 1,
                'memory': 1024,
                'network': [],
                # Spelled as a base rather than as a bare blob_uuid:
                # the diskspec schema publishes
                # additionalProperties: false, so an undocumented key
                # is refused, and blob_uuid is one the handler writes
                # for itself rather than one a caller supplies. The blob
                # URL form is the documented spelling and reaches the
                # same branch -- external_api/instance.py's BLOB_URL
                # arm sets d['blob_uuid'] from it before the fetch loop
                # ever sees the disk.
                'disk': [{'size': 8,
                          'base': f'{BLOB_URL}{self.BLOB_UUID}'}],
                'namespace': 'system',
            }))
        self.assertEqual(200, resp.status_code, resp.get_json())

        # The resolution must be against a URL that includes the BLOB_URL
        # prefix followed by the blob UUID.
        expected_url = f'{BLOB_URL}{self.BLOB_UUID}'
        resolved_urls = [
            c.args[1] if len(c.args) > 1 else c.kwargs.get('url', '')
            for c in mock_resolve.call_args_list
        ]
        self.assertIn(
            expected_url, resolved_urls,
            f'Expected {expected_url!r} in owned_from_url_or_new calls, '
            f'got {resolved_urls!r}')

    @mock.patch(
        'shakenfist.external_api.instance.nino_create_and_enqueue')
    @mock.patch(
        'shakenfist.instance.afo_create_and_enqueue')
    def test_post_instance_no_disks_skips_artifact_fetch(
            self, mock_afo, mock_nino):
        """A disk with no base and no blob_uuid skips afo_create_and_enqueue
        and passes depends_on=None to nino_create_and_enqueue."""
        from shakenfist.schema.object_types import ObjectType as _OT
        mock_nino.return_value = (_OT.NODE_INST_NETDESC_OP, str(uuid4()))

        resp = self.client.post(
            '/instances',
            headers={'Authorization': self.auth_token},
            data=json.dumps({
                'name': 'test-no-fetch',
                'cpus': 1,
                'memory': 1024,
                'network': [],
                # Disk with a size but no base or blob_uuid — empty disk.
                'disk': [{'size': 8}],
                'namespace': 'system',
            }))
        self.assertEqual(200, resp.status_code, resp.get_json())

        # No artifact fetch operation should have been enqueued.
        mock_afo.assert_not_called()

        # nino_create_and_enqueue must have been called with depends_on=None.
        mock_nino.assert_called()
        nino_kwargs = mock_nino.call_args.kwargs
        self.assertIsNone(
            nino_kwargs.get('depends_on'),
            'depends_on must be None when there are no fetch dependencies')


class ExternalApiInstanceDiskBaseTargetTestCase(ExternalApiInstanceTestCase):
    """Which artifact `disk.base` as a plain URL is allowed to land on.

    Booting from a URL somebody else has already fetched used to resolve
    to *their* artifact, and then enqueue a fetch against it. That fetch
    ends in add_index, which ends in delete_old_versions, so any tenant
    who knew the URL of a shared image could roll the system namespace's
    artifact forward and drop the versions underneath it at a moment of
    their choosing. The operator guide says the opposite: a shared
    artifact is one "non-system namespaces should not be able to
    update".

    The obvious narrowing -- resolve by ownership, full stop -- would
    have broken the feature instead of fixing it. Reuse is the entire
    point of sharing an official image, and an artifact with no versions
    yet is treated by transfer_image as "cluster does not have a copy",
    so every namespace would have downloaded and stored its own copy of
    every shared image.

    So the split is per verb rather than per artifact: a visible foreign
    artifact is something to boot from, by resolving it to a blob the
    way the label and snapshot branches already do, and never something
    to fetch into. Both halves are asserted, because a change which only
    stopped the write would look identical here to one which also
    stopped the reuse.
    """

    FOREIGN_BLOB = 'bbbbbbbb-cccc-4ddd-8eee-ffffffffffff'
    URL = 'https://example.com/shared-image.qcow2'

    def setUp(self):
        super().setUp()

        self.foreign = Artifact.new(
            Artifact.TYPE_IMAGE, self.URL, name='shared-image',
            namespace='system')
        self.foreign.state = Artifact.STATE_CREATED

        # The blob machinery is well beyond what this harness has, and
        # irrelevant to the question: all these tests need is for the
        # foreign artifact to have something bootable in it.
        patcher = mock.patch.object(
            Artifact, 'resolve_to_blob', return_value=self.FOREIGN_BLOB)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _create(self, token, namespace, mock_afo, mock_nino):
        mock_afo.return_value = (ObjectType.ARTIFACT_FETCH_OP, str(uuid4()))
        mock_nino.return_value = (
            ObjectType.NODE_INST_NETDESC_OP, str(uuid4()))

        resp = self.client.post(
            '/instances',
            headers={'Authorization': token},
            data=json.dumps({
                'name': 'test-disk-base',
                'cpus': 1,
                'memory': 1024,
                'network': [],
                'disk': [{'size': 8, 'base': self.URL}],
                'namespace': namespace,
            }))
        self.assertEqual(200, resp.status_code, resp.get_json())

        # afo_create_and_enqueue(namespace, url, instance_uuid, ...) -- the
        # url it is handed, and the artifact_uuid alongside it, are the
        # observable answer to "what did this resolve to".
        mock_afo.assert_called()
        return (mock_afo.call_args.args[1],
                str(mock_afo.call_args.kwargs.get('artifact_uuid')))

    def _owned_by(self, namespace):
        return Artifact.owned_from_url(
            Artifact.TYPE_IMAGE, self.URL, namespace=namespace)

    @mock.patch('shakenfist.external_api.instance.nino_create_and_enqueue')
    @mock.patch('shakenfist.instance.afo_create_and_enqueue')
    def test_a_shared_artifact_is_booted_from_and_not_fetched_into(
            self, mock_afo, mock_nino):
        # The fix. The fetch is enqueued against the blob rather than
        # against the URL, so it can neither re-download nor re-index.
        self.foreign.shared = True

        url, _ = self._create(
            self.auth_token_two, 'two', mock_afo, mock_nino)
        self.assertEqual(f'{BLOB_URL}{self.FOREIGN_BLOB}', url)

    @mock.patch('shakenfist.external_api.instance.nino_create_and_enqueue')
    @mock.patch('shakenfist.instance.afo_create_and_enqueue')
    def test_the_fetch_does_not_name_the_foreign_artifact(
            self, mock_afo, mock_nino):
        # The same fix stated on the other argument. artifact_uuid is
        # what the fetch operation records as its target, and it used to
        # be the shared artifact's -- which is how the write reached it.
        self.foreign.shared = True

        _, artifact_uuid = self._create(
            self.auth_token_two, 'two', mock_afo, mock_nino)
        self.assertNotEqual(str(self.foreign.uuid), artifact_uuid)

    @mock.patch('shakenfist.external_api.instance.nino_create_and_enqueue')
    @mock.patch('shakenfist.instance.afo_create_and_enqueue')
    def test_booting_from_a_shared_artifact_creates_nothing(
            self, mock_afo, mock_nino):
        # A property rather than a regression -- it held before the
        # change too, for a different reason. A caller who boots from
        # somebody else's blob should not also acquire an artifact of
        # its own for that URL, or the next boot would fetch it after
        # all and the reuse would last exactly one instance.
        self.foreign.shared = True
        self._create(self.auth_token_two, 'two', mock_afo, mock_nino)

        self.assertIsNone(self._owned_by('two'))

    @mock.patch('shakenfist.external_api.instance.nino_create_and_enqueue')
    @mock.patch('shakenfist.instance.afo_create_and_enqueue')
    def test_an_invisible_artifact_is_not_reused(self, mock_afo, mock_nino):
        # The control which proves the tests above are the sharing
        # rather than the URL. Unshared, so `two` cannot see it, so
        # `two` gets an artifact of its own and a fetch against the URL.
        url, _ = self._create(
            self.auth_token_two, 'two', mock_afo, mock_nino)
        self.assertEqual(self.URL, url)

        mine = self._owned_by('two')
        self.assertIsNotNone(mine)
        self.assertNotEqual(str(self.foreign.uuid), str(mine.uuid))

    @mock.patch('shakenfist.external_api.instance.nino_create_and_enqueue')
    @mock.patch('shakenfist.instance.afo_create_and_enqueue')
    def test_your_own_artifact_is_still_fetched_into(
            self, mock_afo, mock_nino):
        # The control for the whole class. An owner booting from their
        # own URL must still get a real fetch, which is what keeps a
        # cached image up to date -- narrowing this to the blob would
        # freeze every artifact at its first version.
        url, artifact_uuid = self._create(
            self.auth_token, 'system', mock_afo, mock_nino)

        self.assertEqual(self.URL, url)
        self.assertEqual(str(self.foreign.uuid), artifact_uuid)
        self.assertEqual(str(self.foreign.uuid),
                         str(self._owned_by('system').uuid))

    @mock.patch('shakenfist.external_api.instance.nino_create_and_enqueue')
    @mock.patch('shakenfist.instance.afo_create_and_enqueue')
    def test_a_shared_artifact_with_no_blob_falls_through_to_our_own_fetch(
            self, mock_afo, mock_nino):
        # The branch the comment claims and nothing exercised. A visible
        # artifact which passes the safety checks and still resolves to
        # no blob is a half-built one, and that is a reason to fetch our
        # own copy rather than a reason the instance cannot boot -- so
        # this must be a 200 with a URL fetch, not a refusal.
        self.foreign.shared = True
        with mock.patch.object(Artifact, 'resolve_to_blob', return_value=None):
            url, artifact_uuid = self._create(
                self.auth_token_two, 'two', mock_afo, mock_nino)

        self.assertEqual(self.URL, url)
        self.assertNotEqual(str(self.foreign.uuid), artifact_uuid)
        self.assertIsNotNone(self._owned_by('two'))

    @mock.patch('shakenfist.external_api.instance.nino_create_and_enqueue')
    @mock.patch('shakenfist.instance.afo_create_and_enqueue')
    def test_a_not_yet_created_artifact_is_not_booted_from(
            self, mock_afo, mock_nino):
        # The usability half of the same fall-through, one step earlier:
        # an artifact still in STATE_INITIAL fails the safety check, and
        # that too has to fetch rather than refuse. A second URL rather
        # than the fixture's, because an artifact cannot go backwards
        # from created and Artifact.new leaves this one exactly where it
        # needs to be.
        self.URL = 'https://example.com/half-built.qcow2'
        half_built = Artifact.new(
            Artifact.TYPE_IMAGE, self.URL, name='half-built',
            namespace='system')
        half_built.shared = True

        url, _ = self._create(
            self.auth_token_two, 'two', mock_afo, mock_nino)

        # resolve_to_blob is stubbed to answer for the whole class, so a
        # URL fetch here can only mean the state check refused to use it.
        self.assertEqual(self.URL, url)
        self.assertIsNotNone(self._owned_by('two'))

    @mock.patch('shakenfist.external_api.instance.nino_create_and_enqueue')
    @mock.patch('shakenfist.instance.afo_create_and_enqueue')
    def test_resolution_follows_the_target_namespace_not_the_requestor(
            self, mock_afo, mock_nino):
        # system creating an instance in `two`. Resolution uses the
        # target namespace and the safety check uses request_namespace,
        # which is an asymmetry worth pinning: the artifact this lands
        # on must be `two`'s, because `two` is who will own the instance
        # and the fetch, not system's just because system asked.
        self._create(self.auth_token, 'two', mock_afo, mock_nino)

        mine = self._owned_by('two')
        self.assertIsNotNone(mine)
        self.assertNotEqual(str(self.foreign.uuid), str(mine.uuid))

    @mock.patch('shakenfist.external_api.instance.nino_create_and_enqueue')
    @mock.patch('shakenfist.instance.afo_create_and_enqueue')
    def test_a_successful_create_builds_no_refusal(self, mock_afo, mock_nino):
        # The disk.base fall-through asks whether a foreign artifact is
        # usable and carries on either way, so it must ask with the
        # predicate rather than with _artifact_safety_checks. That
        # helper does not return a bare boolean: it builds a Flask 404
        # and sf_api.error logs 'Returning API error: 404' with a
        # traceback as it does. Called for its truthiness, it wrote a
        # refusal into the log of a request which returns 200 and
        # creates an instance -- and 'not visible to us' is the ordinary
        # case here, not an unusual one.
        #
        # Shared and still in STATE_INITIAL, which is the case where
        # the two diverge: `two` can see it, so `theirs` is truthy and
        # the check actually runs, and the state refuses it. An unshared
        # artifact would prove nothing, because from_url returns None
        # and the check is short-circuited before it is reached.
        self.URL = 'https://example.com/half-built-quietly.qcow2'
        half_built = Artifact.new(
            Artifact.TYPE_IMAGE, self.URL, name='half-built-quietly',
            namespace='system')
        half_built.shared = True

        with mock.patch(
                'shakenfist.external_api.instance.sf_api.error',
                side_effect=sf_api.error) as error:
            url, _ = self._create(
                self.auth_token_two, 'two', mock_afo, mock_nino)

        self.assertEqual(self.URL, url)
        error.assert_not_called()
