# Copyright 2026 Michael Still and contributors
#
# Instance, network and artifact views carry has_pending_operations, the
# answer to has_pending_cluster_operation(), so a client need not read
# last_cluster_operation (which a later terminal op masks) and walk the chain.

import time
import uuid
from unittest import mock

import sqlalchemy as sa
from sqlalchemy.exc import OperationalError

from shakenfist import artifact
from shakenfist import baseobject
from shakenfist import exceptions
from shakenfist import instance
from shakenfist import mariadb
from shakenfist.config import BaseSettings
from shakenfist.config import SFConfig
from shakenfist.network import network
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB
from shakenfist.tests.test_external_api import ExternalApiTestCase


class HasPendingOperationsFixture(base.ShakenFistTestCase):
    """One stored instance, network and in-memory artifact.

    Shared by the view tests and by the failed-read tests below, which
    need the same three objects but none of each other's assertions.
    """

    def setUp(self):
        super().setUp()

        fake_config = SFConfig(
            STORAGE_PATH='/a/b/c', DISK_BUS='virtio', ZONE='sfzone',
            NODE_NAME='node01')
        patcher = mock.patch('shakenfist.instance.config', fake_config)
        patcher.start()
        self.addCleanup(patcher.stop)

        patcher = mock.patch(
            'shakenfist.baseobject.get_minimum_object_version',
            return_value=6)
        patcher.start()
        self.addCleanup(patcher.stop)

        patcher = mock.patch(
            'shakenfist.schema.object_reference.request_namespace',
            return_value='system')
        patcher.start()
        self.addCleanup(patcher.stop)

        self.mock_mariadb = MockMariaDB(self, node_count=4)
        self.mock_mariadb.setup()

        self.instance_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_instance(
            'cirros', self.instance_uuid,
            set_state=instance.Instance.STATE_CREATED)
        self.inst = instance.Instance.from_db(self.instance_uuid)

        self.network_uuid = str(uuid.uuid4())
        self.mock_mariadb.create_network('bobnet', self.network_uuid)
        self.net = network.Network.from_db(self.network_uuid)

        self.art = artifact.Artifact.new(
            artifact.Artifact.TYPE_IMAGE, artifact.BLOB_URL + 'abc123',
            namespace='system')


class HasPendingOperationsViewTestCase(HasPendingOperationsFixture):
    def _views(self):
        return {
            'instance': self.inst.external_view(),
            'network': self.net.external_view(),
            'artifact': self.art.external_view_without_index(),
        }

    def test_key_follows_has_pending_cluster_operation(self):
        for value in (True, False):
            with mock.patch.object(
                    baseobject.DatabaseBackedObjectWithOperations,
                    'has_pending_cluster_operation', return_value=value):
                for name, view in self._views().items():
                    self.assertIs(value, view['has_pending_operations'], name)

    def test_in_memory_artifact_reports_false_without_a_database_call(self):
        self.assertTrue(self.art.in_memory_only)
        with mock.patch(
                'shakenfist.mariadb.has_pending_cluster_operation_target'
        ) as has_pending:
            view = self.art.external_view_without_index()
        self.assertIs(False, view['has_pending_operations'])
        has_pending.assert_not_called()

    def test_base_view_does_not_carry_the_key(self):
        self.assertNotIn(
            'has_pending_operations', self.inst._external_view())
        self.assertNotIn(
            'has_pending_operations', self.net._external_view())

    def _seed(self, op_uuid, state, observational=False):
        self.mock_mariadb.seed_cluster_operation_target(
            op_uuid, 'node_inst_op', ObjectType.INSTANCE, self.instance_uuid,
            time.time(), observational=observational)
        self.mock_mariadb.mariadb_states[f'node_inst_op/{op_uuid}'] = {
            'object_type': 'node_inst_op', 'object_uuid': op_uuid,
            'state_value': state, 'update_time': time.time(),
            'message': None}

    def test_view_through_the_mock_targets(self):
        self.assertIs(
            False, self.inst.external_view()['has_pending_operations'])

        self._seed(str(uuid.uuid4()), 'complete')
        self._seed(str(uuid.uuid4()), 'queued', observational=True)
        self.assertIs(
            False, self.inst.external_view()['has_pending_operations'])

        for state in ('queued', 'preflight', 'executing'):
            op_uuid = str(uuid.uuid4())
            self._seed(op_uuid, state)
            self.assertIs(
                True, self.inst.external_view()['has_pending_operations'],
                state)
            self.mock_mariadb.mariadb_states[
                f'node_inst_op/{op_uuid}']['state_value'] = 'complete'


class HasPendingOperationsFailedReadTestCase(HasPendingOperationsFixture):
    """A failed read fails closed for a gate, and raises for a view.

    has_pending_cluster_operation_target() answers True for a read which
    did not happen, because every caller which acts on False deletes or
    reconciles the object. The three external views only report the
    answer, so there that fail-safe is a fabricated
    ``has_pending_operations: true`` a client cannot tell from a real
    in-flight operation. They ask for the exception instead, which the
    API renders as a 503 (issue 5214).
    """

    def setUp(self):
        super().setUp()

        class _FakeConfig(BaseSettings):
            MARIADB_GATEWAY_HOSTS: list[str] = ['192.168.1.1']
            MARIADB_GATEWAY_PORT: int = 13005
            MARIADB_HOST: str = 'localhost'
            NODE_NAME: str = 'testnode'

        patcher = mock.patch('shakenfist.mariadb.config', _FakeConfig())
        patcher.start()
        self.addCleanup(patcher.stop)

    def _fail_the_direct_read(self):
        metadata = sa.MetaData()
        targets_table = sa.Table(
            'cluster_operation_targets', metadata,
            sa.Column('operation_uuid', sa.String(36), primary_key=True),
            sa.Column('target_object_type', sa.String(32)),
            sa.Column('target_uuid', sa.String(36)),
            sa.Column('observational', sa.Boolean(), nullable=False,
                      server_default=sa.false()))
        states_table = sa.Table(
            'object_states', metadata,
            sa.Column('object_uuid', sa.String(36)),
            sa.Column('state_value', sa.String(32)))

        conn = mock.MagicMock()
        conn.execute.side_effect = OperationalError(
            'SELECT 1', {}, Exception('lock wait timeout exceeded'))
        engine = mock.MagicMock()
        engine.connect.return_value.__enter__ = mock.Mock(return_value=conn)
        engine.connect.return_value.__exit__ = mock.Mock(return_value=False)

        for name, value in (
                ('_get_engine', engine),
                ('_get_cluster_operation_targets_table', targets_table),
                ('_get_object_states_table', states_table)):
            patcher = mock.patch(
                f'shakenfist.mariadb.{name}', return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_direct_read_failure_fails_closed_by_default(self):
        self._fail_the_direct_read()
        self.assertIs(
            True,
            mariadb._direct_has_pending_cluster_operation_target(
                ObjectType.INSTANCE, self.instance_uuid))

    def test_direct_read_failure_raises_when_asked(self):
        self._fail_the_direct_read()
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._direct_has_pending_cluster_operation_target,
            ObjectType.INSTANCE, self.instance_uuid, True)

    def _fail_the_grpc_read(self):
        patcher = mock.patch('shakenfist.mariadb._get_database_stub')
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch(
            'shakenfist.mariadb._grpc_call',
            side_effect=exceptions.DatabaseCallFailed('the tier refused'))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_grpc_read_failure_fails_closed_by_default(self):
        self._fail_the_grpc_read()
        self.assertIs(
            True,
            mariadb._grpc_has_pending_cluster_operation_target(
                ObjectType.INSTANCE, self.instance_uuid))

    def test_grpc_read_failure_raises_when_asked(self):
        self._fail_the_grpc_read()
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._grpc_has_pending_cluster_operation_target,
            ObjectType.INSTANCE, self.instance_uuid, True)

    def test_the_mixin_defaults_to_failing_closed(self):
        # The two blob reapers, the network maintain pass's guards and
        # Network.delete() read through this default, and must keep
        # deferring on a failed read rather than seeing an exception.
        with mock.patch(
                'shakenfist.mariadb.has_pending_cluster_operation_target',
                return_value=True) as has_pending:
            self.assertIs(True, self.inst.has_pending_cluster_operation())
        has_pending.assert_called_once_with(
            ObjectType.INSTANCE, self.instance_uuid, raise_on_error=False)

    def _reader_which_raises_only_when_asked(
            self, object_type, target_uuid, raise_on_error=False):
        # What the real reader now does: the fail-safe True unless the
        # caller asked for the exception.
        if raise_on_error:
            raise exceptions.DatabaseUnavailable('the read did not happen')
        return True

    def test_each_view_asks_the_reader_to_raise(self):
        # A stored artifact, because the one setUp builds is a blob
        # reference and so in_memory_only, which answers False without
        # reading anything.
        stored = artifact.Artifact.new(
            artifact.Artifact.TYPE_IMAGE, 'http://example.com/cirros.img',
            namespace='system')
        self.assertFalse(stored.in_memory_only)

        with mock.patch(
                'shakenfist.mariadb.has_pending_cluster_operation_target',
                side_effect=self._reader_which_raises_only_when_asked):
            for name, view in (
                    ('instance', self.inst.external_view),
                    ('network', self.net.external_view),
                    ('artifact', stored.external_view_without_index)):
                try:
                    view()
                except exceptions.DatabaseUnavailable:
                    continue
                self.fail(f'the {name} view did not raise on a failed read')


class HasPendingOperationsApiStatusTestCase(ExternalApiTestCase):
    """A view whose pending read failed answers 503, not a fabricated true.

    The fail-safe answer is honest for a caller which defers on it. In a
    view it is indistinguishable from a real in-flight operation, so a
    client polling has_pending_operations through a database outage would
    wait forever on an object which is idle. 503 with a Retry-After says
    what actually happened, and matches what the same views do when a
    blob reference count cannot be read.
    """

    def _fail_the_pending_read(self):
        def _reader(object_type, target_uuid, raise_on_error=False):
            if raise_on_error:
                raise exceptions.DatabaseUnavailable('the read did not happen')
            return True

        return mock.patch(
            'shakenfist.mariadb.has_pending_cluster_operation_target',
            side_effect=_reader)

    def _assert_503(self, path):
        with self._fail_the_pending_read():
            resp = self.client.get(
                path, headers={'Authorization': self.auth_token})
        self.assertEqual(503, resp.status_code, path)
        self.assertEqual('database unavailable, please retry',
                         resp.get_json()['error'])
        self.assertIn('Retry-After', resp.headers)

    def test_get_instance_is_503(self):
        self.mock_mariadb.create_instance('banana')
        self._assert_503(
            '/instances/12345678-1234-4321-8234-000000000001')

    def test_get_network_is_503(self):
        self.mock_mariadb.create_network('banana', namespace='system')
        self._assert_503(
            '/networks/12345678-1234-4321-8234-000000000001')

    def test_get_artifact_is_503(self):
        a = artifact.Artifact.new(
            artifact.Artifact.TYPE_IMAGE, 'http://example.com/cirros.img',
            namespace='system')
        self._assert_503(f'/artifacts/{a.uuid}')

    def test_the_listing_is_503_as_well(self):
        # The list endpoints render the same view, so one unreadable
        # object refuses the whole listing rather than reporting a
        # fabricated answer for that one object. That is the deliberate
        # choice: the narrower option is to omit the field.
        self.mock_mariadb.create_instance('banana')
        self._assert_503('/instances')
