# Copyright 2019 Michael Still and contributors
import time
from unittest import mock

import grpc
from sqlalchemy.exc import OperationalError

from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.baseobject import DatabaseBackedObjectWithOperations
from shakenfist.schema.cluster_operation_target import ClusterOperationTargetData
from shakenfist.schema.object_state import State
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.sqlalchemy import uuid_column_type
from shakenfist.tests import base
from shakenfist.tests.mock_mariadb import MockMariaDB

TEST_UUID = '12345678-1234-4321-8234-123456789012'
OP_UUID = 'abcd1234-0000-4000-8000-000000000001'
OP_UUID_OLD = 'abcd1234-0000-4000-8000-000000000002'
OP_UUID_NEW = 'abcd1234-0000-4000-8000-000000000003'
OP_UUID_ACTIVE = 'abcd1234-0000-4000-8000-000000000004'


class LastClusterOperationWithTargetsTestCase(base.ShakenFistTestCase):
    """Test last_cluster_operation reads from cluster_operation_targets first."""

    @mock.patch('shakenfist.mariadb.get_latest_cluster_operation_target',
                return_value=ClusterOperationTargetData(
                    operation_uuid=OP_UUID,
                    operation_type='instance_preflight',
                    target_object_type='unknown',
                    target_uuid=TEST_UUID,
                    sequence_number=1,
                    created_at=1000.0
                ))
    def test_lco_reads_from_targets_table(self, mock_get_latest):
        d = DatabaseBackedObjectWithOperations(TEST_UUID)
        result = d.last_cluster_operation
        self.assertEqual(result, {
            'op_type': 'instance_preflight',
            'op_uuid': OP_UUID
        })
        mock_get_latest.assert_called_once_with(
            d.object_type, TEST_UUID, raise_on_error=False)

    @mock.patch('shakenfist.mariadb.get_latest_cluster_operation_target',
                return_value=None)
    def test_lco_returns_none_when_no_targets(self, mock_get_latest):
        d = DatabaseBackedObjectWithOperations(TEST_UUID)
        result = d.last_cluster_operation
        self.assertIsNone(result)
        mock_get_latest.assert_called_once_with(
            d.object_type, TEST_UUID, raise_on_error=False)


class HardDeleteWithTargetsTestCase(base.ShakenFistTestCase):
    """Test hard_delete cleans up cluster_operation_targets."""

    @mock.patch('shakenfist.eventlog.add_event')
    @mock.patch('shakenfist.mariadb.delete_object_events', return_value=None)
    @mock.patch('shakenfist.mariadb.delete_object_metadata',
                return_value=True)
    @mock.patch('shakenfist.mariadb.delete_state', return_value=True)
    @mock.patch(
        'shakenfist.mariadb.delete_cluster_operation_targets_for_object',
        return_value=True)
    def test_hard_delete_cleans_up_targets(
            self, mock_del_targets, mock_del_state,
            mock_del_meta, mock_del_events, mock_event):
        d = DatabaseBackedObjectWithOperations(TEST_UUID)
        d.hard_delete()

        mock_del_targets.assert_called_once_with(
            d.object_type, TEST_UUID)
        mock_del_meta.assert_called_once_with(
            d.object_type, TEST_UUID)
        mock_del_state.assert_called_once_with(
            d.object_type, TEST_UUID)


class ClusterOperationTargetDataTestCase(base.ShakenFistTestCase):
    """Test the Pydantic schema."""

    def test_create_with_all_fields(self):
        data = ClusterOperationTargetData(
            operation_uuid=OP_UUID,
            operation_type='instance_preflight',
            target_object_type='instance',
            target_uuid=TEST_UUID,
            sequence_number=42,
            created_at=1000.0
        )
        self.assertEqual(data.operation_uuid, OP_UUID)
        self.assertEqual(data.operation_type, 'instance_preflight')
        self.assertEqual(data.target_object_type, 'instance')
        self.assertEqual(data.target_uuid, TEST_UUID)
        self.assertEqual(data.sequence_number, 42)
        self.assertEqual(data.created_at, 1000.0)

    def test_sequence_number_defaults_to_none(self):
        data = ClusterOperationTargetData(
            operation_uuid=OP_UUID,
            operation_type='net_op',
            target_object_type='network',
            target_uuid=TEST_UUID,
            created_at=2000.0
        )
        self.assertIsNone(data.sequence_number)

    def test_is_frozen(self):
        data = ClusterOperationTargetData(
            operation_uuid=OP_UUID,
            operation_type='net_op',
            target_object_type='network',
            target_uuid=TEST_UUID,
            created_at=2000.0
        )
        with self.assertRaises(Exception):
            data.operation_type = 'changed'

    def test_external_view(self):
        data = ClusterOperationTargetData(
            operation_uuid=OP_UUID,
            operation_type='instance_preflight',
            target_object_type='instance',
            target_uuid=TEST_UUID,
            sequence_number=1,
            created_at=1000.0
        )
        view = data.external_view()
        self.assertEqual(view['operation_uuid'], OP_UUID)
        self.assertEqual(view['operation_type'], 'instance_preflight')
        self.assertEqual(view['target_object_type'], 'instance')
        self.assertEqual(view['target_uuid'], TEST_UUID)
        self.assertEqual(view['sequence_number'], 1)
        self.assertEqual(view['created_at'], 1000.0)
        # Unset, the flag is the conservative (mutating) value.
        self.assertIs(False, view['observational'])

    def test_external_view_carries_observational(self):
        data = ClusterOperationTargetData(
            operation_uuid=OP_UUID,
            operation_type='node_blob_op',
            target_object_type='blob',
            target_uuid=TEST_UUID,
            sequence_number=1,
            created_at=1000.0,
            observational=True
        )
        self.assertIs(True, data.observational)
        self.assertIs(True, data.external_view()['observational'])


class DirectDeleteStaleClusterOperationTargetsTestCase(
        base.ShakenFistTestCase):
    """Test the SQL-level _direct_delete_stale_cluster_operation_targets."""

    def setUp(self):
        super().setUp()
        from shakenfist.config import BaseSettings

        class _FakeConfig(BaseSettings):
            MARIADB_GATEWAY_HOSTS: list[str] = ['192.168.1.1']
            MARIADB_GATEWAY_PORT: int = 13005
            MARIADB_HOST: str = 'localhost'
            NODE_NAME: str = 'testnode'

        self.config_patch = mock.patch(
            'shakenfist.mariadb.config', _FakeConfig())
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)

    @mock.patch('shakenfist.mariadb._get_object_states_table')
    @mock.patch('shakenfist.mariadb._get_cluster_operation_targets_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_delete_stale_returns_rowcount(
            self, mock_get_engine, mock_get_table, mock_get_states):
        # Build a real table object so SQLAlchemy can build the WHERE
        # clause without complaining about missing columns. We do not
        # care what SQL is generated -- just that the function returns
        # the rowcount the engine reports.
        import sqlalchemy as sa
        metadata = sa.MetaData()
        targets_table = sa.Table(
            'cluster_operation_targets',
            metadata,
            sa.Column('operation_uuid', sa.String(36), primary_key=True),
            sa.Column('created_at', sa.Double()),
        )
        states_table = sa.Table(
            'object_states',
            metadata,
            sa.Column('object_uuid', sa.String(36)),
            sa.Column('state_value', sa.String(32)),
        )
        mock_get_table.return_value = targets_table
        mock_get_states.return_value = states_table

        mock_engine = mock.MagicMock()
        mock_conn = mock.MagicMock()
        mock_result = mock.MagicMock()
        mock_result.rowcount = 4
        mock_conn.execute.return_value = mock_result
        mock_engine.connect.return_value.__enter__ = mock.Mock(
            return_value=mock_conn)
        mock_engine.connect.return_value.__exit__ = mock.Mock(
            return_value=False)
        mock_get_engine.return_value = mock_engine

        result = mariadb._direct_delete_stale_cluster_operation_targets(
            older_than=1234567890.0)

        self.assertEqual(result, 4)
        mock_conn.execute.assert_called_once()
        mock_conn.commit.assert_called_once()

        # Verify the SQL is a DELETE with both an age predicate and a
        # NOT IN subquery referencing object_states. We compile to a
        # string and assert on its shape rather than its exact text.
        executed_stmt = mock_conn.execute.call_args[0][0]
        compiled = str(executed_stmt.compile(
            compile_kwargs={'literal_binds': True}))
        self.assertIn('DELETE FROM cluster_operation_targets', compiled)
        self.assertIn('created_at < 1234567890', compiled)
        self.assertIn('NOT IN', compiled)
        self.assertIn('object_states', compiled)
        self.assertIn("'queued'", compiled)
        self.assertIn("'preflight'", compiled)
        self.assertIn("'executing'", compiled)

    @mock.patch('shakenfist.mariadb._get_object_states_table')
    @mock.patch('shakenfist.mariadb._get_cluster_operation_targets_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_delete_stale_returns_zero_on_operational_error(
            self, mock_get_engine, mock_get_table, mock_get_states):
        from sqlalchemy.exc import OperationalError
        import sqlalchemy as sa

        metadata = sa.MetaData()
        targets_table = sa.Table(
            'cluster_operation_targets',
            metadata,
            sa.Column('operation_uuid', sa.String(36), primary_key=True),
            sa.Column('created_at', sa.Double()),
        )
        states_table = sa.Table(
            'object_states',
            metadata,
            sa.Column('object_uuid', sa.String(36)),
            sa.Column('state_value', sa.String(32)),
        )
        mock_get_table.return_value = targets_table
        mock_get_states.return_value = states_table

        mock_engine = mock.MagicMock()
        mock_conn = mock.MagicMock()
        mock_conn.execute.side_effect = OperationalError(
            'stmt', {}, Exception('boom'))
        mock_engine.connect.return_value.__enter__ = mock.Mock(
            return_value=mock_conn)
        mock_engine.connect.return_value.__exit__ = mock.Mock(
            return_value=False)
        mock_get_engine.return_value = mock_engine

        result = mariadb._direct_delete_stale_cluster_operation_targets(
            older_than=1234567890.0)

        self.assertEqual(result, 0)


class MockDeleteStaleClusterOperationTargetsTestCase(
        base.ShakenFistTestCase):
    """Verify the in-memory mock implements the prune semantics.

    The mock is what unit tests rely on; any deviation between it and
    the real SQL behaviour would mask bugs.
    """

    def setUp(self):
        super().setUp()
        self.mock_mariadb = MockMariaDB(self, node_count=1)
        self.mock_mariadb.setup()

    def test_mock_prunes_old_terminal_keeps_active_and_recent(self):
        now = time.time()

        # Three target rows: old+terminal, old+active, recent.
        self.mock_mariadb.seed_cluster_operation_target(
            operation_uuid=OP_UUID_OLD,
            operation_type='instance_preflight',
            target_object_type='instance',
            target_uuid=TEST_UUID,
            created_at=now - 7_200)
        self.mock_mariadb.seed_cluster_operation_target(
            operation_uuid=OP_UUID_ACTIVE,
            operation_type='instance_preflight',
            target_object_type='instance',
            target_uuid=TEST_UUID,
            created_at=now - 7_200)
        self.mock_mariadb.seed_cluster_operation_target(
            operation_uuid=OP_UUID_NEW,
            operation_type='instance_preflight',
            target_object_type='instance',
            target_uuid=TEST_UUID,
            created_at=now - 60)

        # Mark the "active" operation as in-flight. The other two have
        # no object_states row, which the prune treats as eligible.
        mariadb.set_state(
            'instance_preflight', OP_UUID_ACTIVE,
            State(value='executing', update_time=now - 7_200))

        deleted = mariadb.delete_stale_cluster_operation_targets(3_600)

        self.assertEqual(deleted, 1)
        self.assertIsNone(
            mariadb.get_cluster_operation_target(OP_UUID_OLD))
        self.assertIsNotNone(
            mariadb.get_cluster_operation_target(OP_UUID_ACTIVE))
        self.assertIsNotNone(
            mariadb.get_cluster_operation_target(OP_UUID_NEW))


class HasPendingClusterOperationTestCase(base.ShakenFistTestCase):
    """Test has_pending_cluster_operation() on DatabaseBackedObjectWithOperations."""

    @mock.patch('shakenfist.mariadb.has_pending_cluster_operation_target',
                return_value=False)
    def test_no_targets_returns_false(self, mock_has_pending):
        d = DatabaseBackedObjectWithOperations(TEST_UUID)
        result = d.has_pending_cluster_operation()
        self.assertFalse(result)
        mock_has_pending.assert_called_once_with(d.object_type, TEST_UUID)

    @mock.patch('shakenfist.mariadb.has_pending_cluster_operation_target',
                return_value=True)
    def test_in_flight_target_returns_true(self, mock_has_pending):
        d = DatabaseBackedObjectWithOperations(TEST_UUID)
        result = d.has_pending_cluster_operation()
        self.assertTrue(result)
        mock_has_pending.assert_called_once_with(d.object_type, TEST_UUID)

    @mock.patch('shakenfist.mariadb.has_pending_cluster_operation_target')
    def test_in_memory_object_short_circuits(self, mock_has_pending):
        d = DatabaseBackedObjectWithOperations(TEST_UUID, in_memory_only=True)
        result = d.has_pending_cluster_operation()
        self.assertFalse(result)
        mock_has_pending.assert_not_called()


class HasPendingClusterOperationQueryTestCase(base.ShakenFistTestCase):
    """Test has_pending_cluster_operation_target dispatcher routing."""

    @mock.patch('shakenfist.mariadb._direct_has_pending_cluster_operation_target',
                return_value=False)
    @mock.patch('shakenfist.mariadb._use_database_service', return_value=False)
    def test_routes_to_direct_when_no_service(
            self, mock_use_svc, mock_direct):
        result = mariadb.has_pending_cluster_operation_target(
            'instance', TEST_UUID)
        self.assertFalse(result)
        mock_direct.assert_called_once_with('instance', TEST_UUID)

    @mock.patch('shakenfist.mariadb._grpc_has_pending_cluster_operation_target',
                return_value=True)
    @mock.patch('shakenfist.mariadb._use_database_service', return_value=True)
    def test_routes_to_grpc_when_service_enabled(
            self, mock_use_svc, mock_grpc):
        result = mariadb.has_pending_cluster_operation_target(
            'instance', TEST_UUID)
        self.assertTrue(result)
        mock_grpc.assert_called_once_with('instance', TEST_UUID)


class HasPendingFailsClosedOnBothTransportsTestCase(
        base.ShakenFistTestCase):
    """A read which did not happen answers True, whatever stopped it.

    The callers act on False by deleting or reconciling the object -- the
    two blob reapers (issue 5182), the network maintain pass's
    reconciliation guards, and Network.delete() -- and every one of them
    asks outside a try. So this query owes them an answer rather than an
    exception, and the gRPC path owes the same answer as the direct one.

    The gRPC clause was DatabaseCallFailed, which meant the fail-safe
    covered a refused call and missed the commoner shape: an exhausted
    retry budget arrives as plain DatabaseUnavailable, escaped to the
    reaper, and ended the whole pass instead of skipping one blob.
    """

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_grpc_an_exhausted_retry_budget_answers_pending(self, mock_stub):
        # The shape the narrow clause missed. _grpc_call() raises this
        # once its UNAVAILABLE retries are spent -- a database tier
        # which is down, or mid rolling restart.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseUnavailable('tier')):
            self.assertTrue(
                mariadb._grpc_has_pending_cluster_operation_target(
                    ObjectType.BLOB, TEST_UUID))

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_grpc_a_refused_call_answers_pending(self, mock_stub):
        # The shape it already covered, kept so widening the clause
        # cannot be mistaken for moving the behaviour.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'boom', code=grpc.StatusCode.INTERNAL)):
            self.assertTrue(
                mariadb._grpc_has_pending_cluster_operation_target(
                    ObjectType.BLOB, TEST_UUID))

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_grpc_an_older_database_answers_pending(self, mock_stub):
        # UNIMPLEMENTED, the mixed-version window. This query has no
        # fallback to choose, so it fails closed like any other failure
        # rather than reporting the object idle to a reaper.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'old', code=grpc.StatusCode.UNIMPLEMENTED)):
            self.assertTrue(
                mariadb._grpc_has_pending_cluster_operation_target(
                    ObjectType.BLOB, TEST_UUID))

    @mock.patch('shakenfist.mariadb._get_object_states_table')
    @mock.patch('shakenfist.mariadb._get_cluster_operation_targets_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_direct_a_failed_read_answers_pending(
            self, mock_get_engine, mock_get_table, mock_get_states):
        # The transport the gRPC path now matches. Asserted here rather
        # than assumed, because "the two agree" is the property.
        mock_get_table.return_value = mock.MagicMock()
        mock_get_states.return_value = mock.MagicMock()
        mock_get_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('lock wait timeout exceeded'))

        self.assertTrue(
            mariadb._direct_has_pending_cluster_operation_target(
                ObjectType.BLOB, TEST_UUID))


class DirectHasPendingClusterOperationTargetTestCase(
        base.ShakenFistTestCase):
    """Test the SQL-level _direct_has_pending_cluster_operation_target.

    Covers no targets, one in-flight, one terminal, terminal-then-in-flight
    (the latest-only race fix), and multiple terminal.
    """

    def setUp(self):
        super().setUp()
        from shakenfist.config import BaseSettings

        class _FakeConfig(BaseSettings):
            MARIADB_GATEWAY_HOSTS: list[str] = ['192.168.1.1']
            MARIADB_GATEWAY_PORT: int = 13005
            MARIADB_HOST: str = 'localhost'
            NODE_NAME: str = 'testnode'

        self.config_patch = mock.patch(
            'shakenfist.mariadb.config', _FakeConfig())
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)

    def _make_tables(self):
        import sqlalchemy as sa
        metadata = sa.MetaData()
        targets_table = sa.Table(
            'cluster_operation_targets',
            metadata,
            sa.Column('operation_uuid', sa.String(36), primary_key=True),
            sa.Column('target_object_type', sa.String(32)),
            sa.Column('target_uuid', sa.String(36)),
            sa.Column('observational', sa.Boolean(), nullable=False,
                      server_default=sa.false()),
        )
        states_table = sa.Table(
            'object_states',
            metadata,
            sa.Column('object_uuid', sa.String(36)),
            sa.Column('state_value', sa.String(32)),
        )
        return targets_table, states_table

    def _make_engine(self, scalar_result):
        mock_engine = mock.MagicMock()
        mock_conn = mock.MagicMock()
        mock_conn.execute.return_value.scalar.return_value = scalar_result
        mock_engine.connect.return_value.__enter__ = mock.Mock(
            return_value=mock_conn)
        mock_engine.connect.return_value.__exit__ = mock.Mock(
            return_value=False)
        return mock_engine, mock_conn

    @mock.patch('shakenfist.mariadb._get_object_states_table')
    @mock.patch('shakenfist.mariadb._get_cluster_operation_targets_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_no_targets_returns_false(
            self, mock_get_engine, mock_get_table, mock_get_states):
        targets_table, states_table = self._make_tables()
        mock_get_table.return_value = targets_table
        mock_get_states.return_value = states_table
        mock_engine, mock_conn = self._make_engine(scalar_result=False)
        mock_get_engine.return_value = mock_engine

        result = mariadb._direct_has_pending_cluster_operation_target(
            'instance', TEST_UUID)

        self.assertFalse(result)
        mock_conn.execute.assert_called_once()

    @mock.patch('shakenfist.mariadb._get_object_states_table')
    @mock.patch('shakenfist.mariadb._get_cluster_operation_targets_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_one_in_flight_target_returns_true(
            self, mock_get_engine, mock_get_table, mock_get_states):
        targets_table, states_table = self._make_tables()
        mock_get_table.return_value = targets_table
        mock_get_states.return_value = states_table
        mock_engine, mock_conn = self._make_engine(scalar_result=True)
        mock_get_engine.return_value = mock_engine

        result = mariadb._direct_has_pending_cluster_operation_target(
            'instance', TEST_UUID)

        self.assertTrue(result)

    @mock.patch('shakenfist.mariadb._get_object_states_table')
    @mock.patch('shakenfist.mariadb._get_cluster_operation_targets_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_one_terminal_target_returns_false(
            self, mock_get_engine, mock_get_table, mock_get_states):
        targets_table, states_table = self._make_tables()
        mock_get_table.return_value = targets_table
        mock_get_states.return_value = states_table
        # Terminal operation — JOIN to object_states finds no active rows.
        mock_engine, mock_conn = self._make_engine(scalar_result=False)
        mock_get_engine.return_value = mock_engine

        result = mariadb._direct_has_pending_cluster_operation_target(
            'instance', TEST_UUID)

        self.assertFalse(result)

    @mock.patch('shakenfist.mariadb._get_object_states_table')
    @mock.patch('shakenfist.mariadb._get_cluster_operation_targets_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_terminal_then_in_flight_returns_true(
            self, mock_get_engine, mock_get_table, mock_get_states):
        """The latest-only race: a later terminal op must not hide an earlier
        in-flight op. The query must check ALL rows, not just the latest."""
        targets_table, states_table = self._make_tables()
        mock_get_table.return_value = targets_table
        mock_get_states.return_value = states_table
        # Scalar would return True because the JOIN finds the in-flight row.
        mock_engine, mock_conn = self._make_engine(scalar_result=True)
        mock_get_engine.return_value = mock_engine

        result = mariadb._direct_has_pending_cluster_operation_target(
            'instance', TEST_UUID)

        self.assertTrue(result)

        # Verify the SQL shape: must contain state_value IN (...) with all
        # three active states. This ensures the query actually checks state
        # rather than just counting rows.
        executed_stmt = mock_conn.execute.call_args[0][0]
        compiled = str(executed_stmt.compile(
            compile_kwargs={'literal_binds': True}))
        self.assertIn('state_value IN', compiled)
        self.assertIn("'queued'", compiled)
        self.assertIn("'preflight'", compiled)
        self.assertIn("'executing'", compiled)

    @mock.patch('shakenfist.mariadb._get_object_states_table')
    @mock.patch('shakenfist.mariadb._get_cluster_operation_targets_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_multiple_terminal_targets_returns_false(
            self, mock_get_engine, mock_get_table, mock_get_states):
        targets_table, states_table = self._make_tables()
        mock_get_table.return_value = targets_table
        mock_get_states.return_value = states_table
        # All operations terminal — no JOIN match.
        mock_engine, mock_conn = self._make_engine(scalar_result=False)
        mock_get_engine.return_value = mock_engine

        result = mariadb._direct_has_pending_cluster_operation_target(
            'instance', TEST_UUID)

        self.assertFalse(result)


HOTPLUG_INSTANCE_UUID = 'eeee1111-1111-4111-8111-111111111111'
HOTPLUG_NETWORK_UUID = 'ffff1111-1111-4111-8111-111111111111'
HOTPLUG_INTERFACE_UUID = 'aaaa2222-2222-4222-8222-222222222222'
HOTPLUG_NODE_UUID = 'bbbb3333-3333-4333-8333-333333333333'


class HotPlugTripleTargetRegressionTestCase(base.ShakenFistTestCase):
    """Unit-level regression for the hot-plug triple-target bug.

    This test mocks mariadb.create_and_enqueue_cluster_operation so
    it only proves the schema's target_fields declaration and the
    enqueue_cluster_operation() call-site fan-out are correct: the
    three targets must reach the atomic enqueue via its ``targets``
    argument. It does NOT exercise the actual database UNIQUE
    constraint -- see HotPlugTargetWriteIntegrationTestCase below
    for that.

    Originally added for commit 8923391c. Kept for fast feedback;
    the integration test catches the deeper bug.
    """

    def setUp(self):
        super().setUp()
        self.mock_create_and_enqueue = mock.patch(
            'shakenfist.mariadb.create_and_enqueue_cluster_operation',
            return_value=(True, ''),
        ).start()
        self.mock_add_event_multi = mock.patch(
            'shakenfist.schema.operations.util.eventlog.add_event_multi',
        ).start()
        self.mock_time = mock.patch(
            'shakenfist.schema.operations.util.time.time',
            return_value=5000.0,
        ).start()
        self.addCleanup(mock.patch.stopall)

    def test_hot_plug_enqueue_writes_three_target_rows(self):
        """Three cluster_operation_targets rows must be written: instance,
        network, and interface. They now travel in the atomic enqueue's
        ``targets`` argument. This locks in that the original CI failure
        from commit 8923391c cannot regress.
        """
        from shakenfist.schema.operations.node_inst_net_iface_op import (
            create_and_enqueue, model_tasks)
        from shakenfist.schema.operations.baseclusteroperation import PRIORITY

        create_and_enqueue(
            HOTPLUG_NODE_UUID,
            HOTPLUG_INSTANCE_UUID,
            HOTPLUG_NETWORK_UUID,
            HOTPLUG_INTERFACE_UUID,
            [model_tasks.hot_plug_instance_interface],
            PRIORITY.user_waiting,
        )

        targets = self.mock_create_and_enqueue.call_args.kwargs['targets']
        self.assertEqual(3, len(targets))
        self.assertEqual(
            {ObjectType.INSTANCE, ObjectType.NETWORK, ObjectType.INTERFACE},
            {object_type for object_type, _ in targets},
        )
        self.assertEqual(
            {HOTPLUG_INSTANCE_UUID, HOTPLUG_NETWORK_UUID,
             HOTPLUG_INTERFACE_UUID},
            {target_uuid for _, target_uuid in targets},
        )


class HotPlugTargetWriteIntegrationTestCase(base.ShakenFistTestCase):
    """Integration regression: hot-plug must persist three target rows.

    Seeds target rows into a real in-memory SQLite engine so the
    actual UNIQUE constraint is exercised. The pre-fix schema (v1)
    declared operation_uuid UNIQUE, which silently dropped every
    target row after the first. The
    fixed schema (v2) replaces that with a composite UNIQUE on
    (operation_uuid, target_object_type, target_uuid).

    Also asserts has_pending_cluster_operation_target() sees the
    network target while the op is queued -- the exact gate that
    was being bypassed in the recurring "Recreating not okay
    network on hypervisor" CI failure.
    """

    def setUp(self):
        super().setUp()

        # Late imports: sqlalchemy is heavy at import time and only
        # this test class needs it; pulling it in lazily keeps the
        # rest of the test suite's import phase fast. The shakenfist
        # mariadb module is rebound locally as ``mariadb_mod`` so
        # test methods can call ``self._mariadb.<fn>()`` without
        # shadowing the module-level ``mariadb`` import the file
        # uses elsewhere.
        import sqlalchemy as sa
        from shakenfist import mariadb as mariadb_mod

        # Build an isolated MetaData for this test so the global
        # module-level metadata (which other tests share) isn't
        # affected. We rebuild the two tables under test against it.
        self._sa = sa
        self._mariadb = mariadb_mod
        self._metadata = sa.MetaData()

        # Use Integer (not BigInteger) so SQLite's rowid alias kicks
        # in for AUTOINCREMENT. Production runs on MariaDB which uses
        # BigInteger; the column type isn't what we're testing here.
        self._targets_table = sa.Table(
            'cluster_operation_targets',
            self._metadata,
            sa.Column('sequence_number', sa.Integer(),
                      primary_key=True, autoincrement=True),
            sa.Column('operation_uuid', sa.String(36), nullable=False),
            sa.Column('operation_type', sa.String(64), nullable=False),
            sa.Column('target_object_type', sa.String(64),
                      nullable=False),
            sa.Column('target_uuid', sa.String(36), nullable=False),
            sa.Column('created_at', sa.Double(), nullable=False),
            sa.Column('observational', sa.Boolean(), nullable=False,
                      server_default=sa.false()),
            sa.UniqueConstraint(
                'operation_uuid', 'target_object_type', 'target_uuid',
                name='uq_cot_op_target'),
        )
        self._states_table = sa.Table(
            'object_states',
            self._metadata,
            sa.Column('object_uuid', sa.String(36), nullable=False),
            sa.Column('object_type', sa.String(64), nullable=False),
            sa.Column('state_value', sa.String(64), nullable=False),
            sa.Column('update_time', sa.Double(), nullable=False),
            sa.Column('message', sa.String(1024), nullable=True),
            sa.PrimaryKeyConstraint('object_type', 'object_uuid'),
        )

        # SQLite :memory: databases are per-connection by default;
        # pool with StaticPool so every checkout shares one DB.
        # Late import for the same reason sa is late above -- only
        # this fixture needs the pool class.
        from sqlalchemy.pool import StaticPool
        self._engine = sa.create_engine(
            'sqlite:///:memory:',
            connect_args={'check_same_thread': False},
            poolclass=StaticPool)
        self._metadata.create_all(self._engine)

        # Route the mariadb helpers at the real in-memory engine and
        # tables. The helper under test (_direct_has_pending_cluster_
        # operation_target) reads these accessors and the table objects each
        # invocation.
        self._patches = [
            mock.patch(
                'shakenfist.mariadb._get_engine',
                return_value=self._engine),
            mock.patch(
                'shakenfist.mariadb._get_cluster_operation_targets_table',
                return_value=self._targets_table),
            mock.patch(
                'shakenfist.mariadb._get_object_states_table',
                return_value=self._states_table),
            mock.patch(
                'shakenfist.mariadb._use_database_service',
                return_value=False),
        ]
        for p in self._patches:
            p.start()
        self.addCleanup(mock.patch.stopall)

    def _insert_op_state(self, op_uuid, state_value):
        """Drop a row in the fake object_states table for an op."""
        with self._engine.begin() as conn:
            conn.execute(self._states_table.insert().values(
                object_uuid=op_uuid,
                object_type='node_inst_net_iface_op',
                state_value=state_value,
                update_time=1000.0,
                message=None,
            ))

    def _write_target(self, operation_uuid, operation_type,
                      target_object_type, target_uuid, created_at):
        """Insert a target row straight into the fake table.

        Production writes these rows inside the atomic enqueue
        transaction; this fixture builds only the targets and states
        tables, so it seeds the rows directly.
        """
        with self._engine.begin() as conn:
            conn.execute(self._targets_table.insert().values(
                operation_uuid=operation_uuid,
                operation_type=operation_type,
                target_object_type=target_object_type,
                target_uuid=target_uuid,
                created_at=created_at))
        return True

    def _count_target_rows(self):
        with self._engine.connect() as conn:
            return conn.execute(
                self._sa.select(self._sa.func.count()).select_from(
                    self._targets_table)).scalar()

    def _target_rows(self):
        with self._engine.connect() as conn:
            return list(conn.execute(
                self._sa.select(self._targets_table)).mappings())

    def test_three_target_rows_persisted(self):
        """All three (instance, network, interface) targets land in
        the table -- the v1 schema dropped the latter two."""
        op_uuid = 'cccc1111-1111-4111-8111-111111111111'
        op_type = 'node_inst_net_iface_op'

        for field, target_uuid, target_type in (
                ('instance', HOTPLUG_INSTANCE_UUID, 'instance'),
                ('network', HOTPLUG_NETWORK_UUID, 'network'),
                ('interface', HOTPLUG_INTERFACE_UUID, 'interface')):
            ok = self._write_target(
                operation_uuid=op_uuid,
                operation_type=op_type,
                target_object_type=target_type,
                target_uuid=target_uuid,
                created_at=1000.0)
            self.assertTrue(ok, f'write for {field} target should succeed')

        self.assertEqual(3, self._count_target_rows())

        rows = self._target_rows()
        target_uuids = {r['target_uuid'] for r in rows}
        self.assertEqual(
            {HOTPLUG_INSTANCE_UUID, HOTPLUG_NETWORK_UUID,
             HOTPLUG_INTERFACE_UUID},
            target_uuids)
        target_types = {r['target_object_type'] for r in rows}
        self.assertEqual({'instance', 'network', 'interface'},
                         target_types)

    def test_pending_network_target_visible_while_op_queued(self):
        """has_pending_cluster_operation_target(NETWORK, uuid) must
        return True while the op is in 'queued' state. This is the
        gate Network.is_okay() uses to defer the maintainer. The
        v1 schema bug dropped this target row, making the gate
        useless for hot-plug.
        """
        op_uuid = 'cccc1111-1111-4111-8111-111111111111'

        self._insert_op_state(op_uuid, 'queued')
        ok = self._write_target(
            operation_uuid=op_uuid,
            operation_type='node_inst_net_iface_op',
            target_object_type='network',
            target_uuid=HOTPLUG_NETWORK_UUID,
            created_at=1000.0)
        self.assertTrue(ok)

        result = (
            self._mariadb._direct_has_pending_cluster_operation_target(
                'network', HOTPLUG_NETWORK_UUID))
        self.assertTrue(result)

    def test_pending_returns_false_after_op_completes(self):
        """Once the op state moves to 'complete', the gate releases."""
        op_uuid = 'cccc1111-1111-4111-8111-111111111111'

        self._insert_op_state(op_uuid, 'complete')
        self._write_target(
            operation_uuid=op_uuid,
            operation_type='node_inst_net_iface_op',
            target_object_type='network',
            target_uuid=HOTPLUG_NETWORK_UUID,
            created_at=1000.0)

        result = (
            self._mariadb._direct_has_pending_cluster_operation_target(
                'network', HOTPLUG_NETWORK_UUID))
        self.assertFalse(result)

    def test_full_enqueue_persists_three_rows(self):
        """End-to-end: calling node_inst_net_iface_op.create_and_enqueue
        must result in three persisted cluster_operation_targets rows
        (instance, network, interface) in the real database, not just
        three call-sites.

        This is the test the v1 schema bug would have failed: the
        UNIQUE(operation_uuid) constraint silently dropped the
        network and interface rows after the instance row landed.
        """
        # Late import to keep the schema module (and its transitive
        # cluster-operation-target machinery) out of this test file's
        # import path -- only this one method needs it, and pulling
        # it at module scope would couple every test in the file to
        # the operation-schema import chain.
        from shakenfist.schema.operations.node_inst_net_iface_op import (
            create_and_enqueue, model_tasks)
        from shakenfist.schema.operations.baseclusteroperation import PRIORITY

        # The real atomic function writes the target rows in the same
        # transaction as the op/state/work-queue rows (whose tables
        # this fixture does not build). We stub that function and have
        # the stub persist just the ``targets`` it is handed into this
        # fixture's SQLite engine, so the composite UNIQUE constraint is
        # exercised on the exact three targets the enqueue call-site
        # forwards.
        def _persist_targets(*args, **kwargs):
            for target_object_type, target_uuid in (
                    kwargs.get('targets') or []):
                self._write_target(
                    operation_uuid=kwargs['op_uuid'],
                    operation_type=kwargs['operation_type'],
                    target_object_type=target_object_type,
                    target_uuid=target_uuid,
                    created_at=kwargs['created_at'])
            return True, ''

        with mock.patch(
                'shakenfist.mariadb.create_and_enqueue_cluster_operation',
                side_effect=_persist_targets):
            _, op_uuid = create_and_enqueue(
                HOTPLUG_NODE_UUID,
                HOTPLUG_INSTANCE_UUID,
                HOTPLUG_NETWORK_UUID,
                HOTPLUG_INTERFACE_UUID,
                [model_tasks.hot_plug_instance_interface],
                PRIORITY.user_waiting,
            )

        self.assertEqual(3, self._count_target_rows())

        rows = self._target_rows()
        for r in rows:
            self.assertEqual(op_uuid, r['operation_uuid'])
            self.assertEqual('node_inst_net_iface_op', r['operation_type'])

        target_uuids = {r['target_uuid'] for r in rows}
        self.assertEqual(
            {HOTPLUG_INSTANCE_UUID, HOTPLUG_NETWORK_UUID,
             HOTPLUG_INTERFACE_UUID},
            target_uuids)
        target_types = {r['target_object_type'] for r in rows}
        self.assertEqual({'instance', 'network', 'interface'},
                         target_types)


NETWORK_UUID = 'aaaa9999-9999-4999-8999-999999999999'
OP_UUID_T1 = 'bbbb9999-9999-4999-8999-000000000001'
OP_UUID_T2 = 'bbbb9999-9999-4999-8999-000000000002'
OP_UUID_T3 = 'bbbb9999-9999-4999-8999-000000000003'
OP_UUID_OTHER_TYPE = 'bbbb9999-9999-4999-8999-000000000004'
OP_UUID_QUEUED = 'bbbb9999-9999-4999-8999-000000000005'


class GetRecentTerminalOpStatesForTargetTestCase(base.ShakenFistTestCase):
    """Direct SQL test for _direct_get_recent_terminal_op_states_for_target.

    Drives the helper against a real in-memory SQLite engine so we exercise
    the actual JOIN, ORDER BY, LIMIT, and the op_type filter.
    """

    def setUp(self):
        super().setUp()

        import sqlalchemy as sa
        from shakenfist import mariadb as mariadb_mod

        self._sa = sa
        self._mariadb = mariadb_mod
        self._metadata = sa.MetaData()

        self._targets_table = sa.Table(
            'cluster_operation_targets',
            self._metadata,
            sa.Column('sequence_number', sa.Integer(),
                      primary_key=True, autoincrement=True),
            sa.Column('operation_uuid', sa.String(36), nullable=False),
            sa.Column('operation_type', sa.String(64), nullable=False),
            sa.Column('target_object_type', sa.String(64),
                      nullable=False),
            sa.Column('target_uuid', sa.String(36), nullable=False),
            sa.Column('created_at', sa.Double(), nullable=False),
            sa.Column('observational', sa.Boolean(), nullable=False,
                      server_default=sa.false()),
        )
        self._states_table = sa.Table(
            'object_states',
            self._metadata,
            sa.Column('object_uuid', sa.String(36), nullable=False),
            sa.Column('object_type', sa.String(64), nullable=False),
            sa.Column('state_value', sa.String(64), nullable=False),
            sa.Column('update_time', sa.Double(), nullable=False),
            sa.Column('message', sa.String(1024), nullable=True),
            sa.PrimaryKeyConstraint('object_type', 'object_uuid'),
        )

        from sqlalchemy.pool import StaticPool
        self._engine = sa.create_engine(
            'sqlite:///:memory:',
            connect_args={'check_same_thread': False},
            poolclass=StaticPool)
        self._metadata.create_all(self._engine)

        self._patches = [
            mock.patch(
                'shakenfist.mariadb._get_engine',
                return_value=self._engine),
            mock.patch(
                'shakenfist.mariadb._get_cluster_operation_targets_table',
                return_value=self._targets_table),
            mock.patch(
                'shakenfist.mariadb._get_object_states_table',
                return_value=self._states_table),
            mock.patch(
                'shakenfist.mariadb._use_database_service',
                return_value=False),
        ]
        for p in self._patches:
            p.start()
        self.addCleanup(mock.patch.stopall)

    def _insert_target(self, op_uuid, op_type, target_type, target_uuid,
                       created_at):
        with self._engine.begin() as conn:
            conn.execute(self._targets_table.insert().values(
                operation_uuid=op_uuid,
                operation_type=op_type,
                target_object_type=target_type,
                target_uuid=target_uuid,
                created_at=created_at,
            ))

    def _insert_state(self, op_uuid, op_type, state_value, update_time):
        with self._engine.begin() as conn:
            conn.execute(self._states_table.insert().values(
                object_uuid=op_uuid,
                object_type=op_type,
                state_value=state_value,
                update_time=update_time,
                message=None,
            ))

    def test_empty_when_no_targets(self):
        """No cluster_operation_targets rows -> empty list."""
        results = (
            self._mariadb._direct_get_recent_terminal_op_states_for_target(
                'network', NETWORK_UUID, limit=10))
        self.assertEqual([], results)

    def test_limit_is_honoured(self):
        """3 matching terminal rows with limit=2 returns 2 rows."""
        self._insert_target(OP_UUID_T1, 'net_op', 'network',
                            NETWORK_UUID, 1000.0)
        self._insert_state(OP_UUID_T1, 'net_op', 'complete', 1001.0)
        self._insert_target(OP_UUID_T2, 'net_op', 'network',
                            NETWORK_UUID, 2000.0)
        self._insert_state(OP_UUID_T2, 'net_op', 'error', 2001.0)
        self._insert_target(OP_UUID_T3, 'net_op', 'network',
                            NETWORK_UUID, 3000.0)
        self._insert_state(OP_UUID_T3, 'net_op', 'error', 3001.0)

        results = (
            self._mariadb._direct_get_recent_terminal_op_states_for_target(
                'network', NETWORK_UUID, limit=2))
        self.assertEqual(2, len(results))

    def test_results_ordered_newest_first(self):
        """Rows are returned in descending update_time order."""
        self._insert_target(OP_UUID_T1, 'net_op', 'network',
                            NETWORK_UUID, 1000.0)
        self._insert_state(OP_UUID_T1, 'net_op', 'complete', 1001.0)
        self._insert_target(OP_UUID_T2, 'net_op', 'network',
                            NETWORK_UUID, 2000.0)
        self._insert_state(OP_UUID_T2, 'net_op', 'error', 2001.0)
        self._insert_target(OP_UUID_T3, 'net_op', 'network',
                            NETWORK_UUID, 3000.0)
        self._insert_state(OP_UUID_T3, 'net_op', 'abort', 3001.0)

        results = (
            self._mariadb._direct_get_recent_terminal_op_states_for_target(
                'network', NETWORK_UUID, limit=10))
        self.assertEqual(3, len(results))
        # Newest first by update_time: T3 (3001) -> T2 (2001) -> T1 (1001)
        self.assertEqual(OP_UUID_T3, results[0][0])
        self.assertEqual('abort', results[0][1])
        self.assertEqual(3001.0, results[0][2])
        self.assertEqual(OP_UUID_T2, results[1][0])
        self.assertEqual(OP_UUID_T1, results[2][0])

    def test_op_type_filter_narrows_results(self):
        """op_type filter excludes rows with non-matching operation_type."""
        self._insert_target(OP_UUID_T1, 'net_op', 'network',
                            NETWORK_UUID, 1000.0)
        self._insert_state(OP_UUID_T1, 'net_op', 'complete', 1001.0)
        self._insert_target(OP_UUID_OTHER_TYPE, 'instance_preflight',
                            'network', NETWORK_UUID, 2000.0)
        self._insert_state(OP_UUID_OTHER_TYPE, 'instance_preflight',
                           'complete', 2001.0)

        # Without filter: both rows visible.
        unfiltered = (
            self._mariadb._direct_get_recent_terminal_op_states_for_target(
                'network', NETWORK_UUID, limit=10))
        self.assertEqual(2, len(unfiltered))

        # With op_type='net_op': only the net_op row.
        filtered = (
            self._mariadb._direct_get_recent_terminal_op_states_for_target(
                'network', NETWORK_UUID, limit=10, op_type='net_op'))
        self.assertEqual(1, len(filtered))
        self.assertEqual(OP_UUID_T1, filtered[0][0])

    def test_terminal_state_filter_excludes_active_ops(self):
        """Ops in non-terminal states (e.g. 'queued') are excluded."""
        self._insert_target(OP_UUID_T1, 'net_op', 'network',
                            NETWORK_UUID, 1000.0)
        self._insert_state(OP_UUID_T1, 'net_op', 'complete', 1001.0)
        self._insert_target(OP_UUID_QUEUED, 'net_op', 'network',
                            NETWORK_UUID, 2000.0)
        self._insert_state(OP_UUID_QUEUED, 'net_op', 'queued', 2001.0)

        results = (
            self._mariadb._direct_get_recent_terminal_op_states_for_target(
                'network', NETWORK_UUID, limit=10))
        self.assertEqual(1, len(results))
        self.assertEqual(OP_UUID_T1, results[0][0])

    def test_terminal_state_filter_includes_all_four_states(self):
        """All four terminal states (complete, abort, deleted, error) are
        included by the filter."""
        for op_uuid, state in [
            (OP_UUID_T1, 'complete'),
            (OP_UUID_T2, 'abort'),
            (OP_UUID_T3, 'error'),
            (OP_UUID_OTHER_TYPE, 'deleted'),
        ]:
            self._insert_target(op_uuid, 'net_op', 'network',
                                NETWORK_UUID, 1000.0)
            self._insert_state(op_uuid, 'net_op', state, 1000.0)

        results = (
            self._mariadb._direct_get_recent_terminal_op_states_for_target(
                'network', NETWORK_UUID, limit=10))
        self.assertEqual(4, len(results))

    def test_target_uuid_filter_isolates_objects(self):
        """Empty list when no targets exist for the queried target_uuid."""
        # Insert a row for a DIFFERENT network uuid; the query should
        # not see it.
        other_uuid = 'cccc9999-9999-4999-8999-000000000099'
        self._insert_target(OP_UUID_T1, 'net_op', 'network',
                            other_uuid, 1000.0)
        self._insert_state(OP_UUID_T1, 'net_op', 'complete', 1001.0)

        results = (
            self._mariadb._direct_get_recent_terminal_op_states_for_target(
                'network', NETWORK_UUID, limit=10))
        self.assertEqual([], results)


class GetRecentTerminalOpStatesRoutingTestCase(base.ShakenFistTestCase):
    """Public wrapper routes to _direct or _grpc based on _use_database_service."""

    @mock.patch(
        'shakenfist.mariadb._direct_get_recent_terminal_op_states_for_target',
        return_value=[('op-uuid', 'complete', 1000.0)])
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_routes_to_direct_when_no_service(
            self, mock_use_svc, mock_direct):
        result = mariadb.get_recent_terminal_op_states_for_target(
            'network', NETWORK_UUID, limit=5, op_type='net_op')
        self.assertEqual([('op-uuid', 'complete', 1000.0)], result)
        mock_direct.assert_called_once_with(
            'network', NETWORK_UUID, 5, 'net_op')

    @mock.patch(
        'shakenfist.mariadb._grpc_get_recent_terminal_op_states_for_target',
        return_value=[])
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_routes_to_grpc_when_service_enabled(
            self, mock_use_svc, mock_grpc):
        result = mariadb.get_recent_terminal_op_states_for_target(
            'network', NETWORK_UUID, limit=1)
        self.assertEqual([], result)
        mock_grpc.assert_called_once_with(
            'network', NETWORK_UUID, 1, None)


# ---------------------------------------------------------------------------
# list_cluster_operations_for_target — SQL layer and routing tests
# ---------------------------------------------------------------------------

LIST_TARGET_UUID = 'dddd8888-8888-4888-8888-888888888888'
LIST_OP_UUID_1 = 'eeee8888-8888-4888-8888-000000000001'
LIST_OP_UUID_2 = 'eeee8888-8888-4888-8888-000000000002'
LIST_OP_UUID_3 = 'eeee8888-8888-4888-8888-000000000003'


class DirectListClusterOperationsForTargetTestCase(
        base.ShakenFistTestCase):
    """SQL-layer tests for _direct_list_cluster_operations_for_target.

    Drives the helper against a real in-memory SQLite engine so the
    actual JOIN, ORDER BY, and the target_object_type / target_uuid
    WHERE filters are exercised.
    """

    def setUp(self):
        super().setUp()

        import sqlalchemy as sa
        from shakenfist import mariadb as mariadb_mod
        from sqlalchemy.pool import StaticPool

        self._sa = sa
        self._mariadb = mariadb_mod
        self._metadata = sa.MetaData()

        self._targets_table = sa.Table(
            'cluster_operation_targets',
            self._metadata,
            sa.Column('sequence_number', sa.Integer(),
                      primary_key=True, autoincrement=True),
            sa.Column('operation_uuid', sa.String(36), nullable=False),
            sa.Column('operation_type', sa.String(64), nullable=False),
            sa.Column('target_object_type', sa.String(64),
                      nullable=False),
            sa.Column('target_uuid', sa.String(36), nullable=False),
            sa.Column('created_at', sa.Double(), nullable=False),
            sa.Column('observational', sa.Boolean(), nullable=False,
                      server_default=sa.false()),
        )
        # cluster_operations.uuid is a uuid_column_type() column exactly as in
        # production. An earlier version of this fixture used String(36)
        # here, which stored the dashed UUID form and so happened to
        # match the dashed String in cluster_operation_targets on a
        # naive JOIN -- masking the production bug where the Uuid()
        # column's storage form has no dashes and the JOIN never
        # matched. Using the real type makes these tests a faithful
        # regression guard for _direct_list_cluster_operations_for_target.
        self._ops_table = sa.Table(
            'cluster_operations',
            self._metadata,
            sa.Column('uuid', uuid_column_type(), primary_key=True),
            sa.Column('operation_type', sa.String(64), nullable=False),
            sa.Column('created_at', sa.Double(), nullable=False),
            sa.Column('node_uuid', uuid_column_type(), nullable=True),
            sa.Column('instance_uuid', uuid_column_type(), nullable=True),
            sa.Column('network_uuid', uuid_column_type(), nullable=True),
            sa.Column('priority', sa.String(32), nullable=True),
            sa.Column('metadata_json', sa.JSON(), nullable=False),
        )

        self._engine = sa.create_engine(
            'sqlite:///:memory:',
            connect_args={'check_same_thread': False},
            poolclass=StaticPool)
        self._metadata.create_all(self._engine)

        self._patches = [
            mock.patch(
                'shakenfist.mariadb._get_engine',
                return_value=self._engine),
            mock.patch(
                'shakenfist.mariadb._get_cluster_operation_targets_table',
                return_value=self._targets_table),
            mock.patch(
                'shakenfist.mariadb._get_cluster_operations_table',
                return_value=self._ops_table),
            mock.patch(
                'shakenfist.mariadb._use_database_service',
                return_value=False),
        ]
        for p in self._patches:
            p.start()
        self.addCleanup(mock.patch.stopall)

    def _insert_op(self, op_uuid, op_type, created_at,
                   metadata=None):
        from uuid import UUID
        if metadata is None:
            metadata = {}
        with self._engine.begin() as conn:
            conn.execute(self._ops_table.insert().values(
                # A Uuid() column binds UUID objects, not strings --
                # production passes UUID objects here too.
                uuid=UUID(op_uuid),
                operation_type=op_type,
                created_at=created_at,
                node_uuid=None,
                instance_uuid=None,
                network_uuid=None,
                priority=None,
                metadata_json=metadata,
            ))

    def _insert_target(self, op_uuid, op_type, target_type,
                       target_uuid, created_at, observational=None):
        values = {
            'operation_uuid': op_uuid,
            'operation_type': op_type,
            'target_object_type': target_type,
            'target_uuid': target_uuid,
            'created_at': created_at,
        }
        # None leaves the column to its server default, as an older
        # daemon's INSERT does.
        if observational is not None:
            values['observational'] = observational
        with self._engine.begin() as conn:
            conn.execute(self._targets_table.insert().values(**values))

    def test_empty_when_no_matches(self):
        """Empty list when no target rows exist for the given uuid."""
        results = (
            self._mariadb._direct_list_cluster_operations_for_target(
                'network', LIST_TARGET_UUID))
        self.assertEqual([], results)

    def test_filters_by_target_object_type(self):
        """Rows for a different target_object_type are excluded."""
        self._insert_op(LIST_OP_UUID_1, 'net_op', 1000.0)
        self._insert_op(LIST_OP_UUID_2, 'instance_preflight', 2000.0)
        # Same target_uuid but different target_object_types.
        self._insert_target(
            LIST_OP_UUID_1, 'net_op', 'network',
            LIST_TARGET_UUID, 1000.0)
        self._insert_target(
            LIST_OP_UUID_2, 'instance_preflight', 'instance',
            LIST_TARGET_UUID, 2000.0)

        results = (
            self._mariadb._direct_list_cluster_operations_for_target(
                'network', LIST_TARGET_UUID))
        self.assertEqual(1, len(results))
        self.assertEqual(str(LIST_OP_UUID_1), results[0]['uuid'])

    def test_filters_by_target_uuid(self):
        """Rows for a different target_uuid are excluded."""
        other_uuid = 'ffff8888-8888-4888-8888-000000000099'
        self._insert_op(LIST_OP_UUID_1, 'net_op', 1000.0)
        self._insert_op(LIST_OP_UUID_2, 'net_op', 2000.0)
        self._insert_target(
            LIST_OP_UUID_1, 'net_op', 'network',
            LIST_TARGET_UUID, 1000.0)
        self._insert_target(
            LIST_OP_UUID_2, 'net_op', 'network',
            other_uuid, 2000.0)

        results = (
            self._mariadb._direct_list_cluster_operations_for_target(
                'network', LIST_TARGET_UUID))
        self.assertEqual(1, len(results))
        self.assertEqual(str(LIST_OP_UUID_1), results[0]['uuid'])

    def test_returns_newest_first_by_created_at(self):
        """Results are ordered by cluster_operations.created_at DESC."""
        self._insert_op(LIST_OP_UUID_1, 'net_op', 1000.0)
        self._insert_op(LIST_OP_UUID_2, 'net_op', 3000.0)
        self._insert_op(LIST_OP_UUID_3, 'net_op', 2000.0)
        for op_uuid, ts in [
            (LIST_OP_UUID_1, 1000.0),
            (LIST_OP_UUID_2, 3000.0),
            (LIST_OP_UUID_3, 2000.0),
        ]:
            self._insert_target(
                op_uuid, 'net_op', 'network',
                LIST_TARGET_UUID, ts)

        results = (
            self._mariadb._direct_list_cluster_operations_for_target(
                'network', LIST_TARGET_UUID))
        self.assertEqual(3, len(results))
        # Newest first: OP2 (3000) -> OP3 (2000) -> OP1 (1000).
        self.assertEqual(str(LIST_OP_UUID_2), results[0]['uuid'])
        self.assertEqual(str(LIST_OP_UUID_3), results[1]['uuid'])
        self.assertEqual(str(LIST_OP_UUID_1), results[2]['uuid'])

    def test_includes_observational_ops_and_reports_the_flag(self):
        """Unlike has_pending and get_latest, the listing is unfiltered,
        and each op carries the flag stored on its target row."""
        self._insert_op(LIST_OP_UUID_1, 'node_blob_op', 1000.0,
                        metadata={'tasks': ['verify_size_and_checksum']})
        self._insert_op(LIST_OP_UUID_2, 'node_blob_op', 2000.0)
        self._insert_op(LIST_OP_UUID_3, 'node_blob_op', 3000.0)
        self._insert_target(
            LIST_OP_UUID_1, 'node_blob_op', 'blob',
            LIST_TARGET_UUID, 1000.0, observational=True)
        self._insert_target(
            LIST_OP_UUID_2, 'node_blob_op', 'blob',
            LIST_TARGET_UUID, 2000.0, observational=False)
        self._insert_target(
            LIST_OP_UUID_3, 'node_blob_op', 'blob',
            LIST_TARGET_UUID, 3000.0)

        results = (
            self._mariadb._direct_list_cluster_operations_for_target(
                'blob', LIST_TARGET_UUID))
        self.assertEqual(
            [(LIST_OP_UUID_3, False), (LIST_OP_UUID_2, False),
             (LIST_OP_UUID_1, True)],
            [(r['uuid'], r['observational']) for r in results])
        # The op's own metadata is still flattened in alongside it.
        self.assertEqual(['verify_size_and_checksum'], results[2]['tasks'])

    @mock.patch('shakenfist.mariadb._get_cluster_operations_table')
    @mock.patch('shakenfist.mariadb._get_cluster_operation_targets_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_returns_empty_list_on_operational_error(
            self, mock_get_engine, mock_get_table, mock_get_ops_table):
        """OperationalError is caught and an empty list is returned."""
        from sqlalchemy.exc import OperationalError as SAOperationalError
        import sqlalchemy as sa
        from shakenfist.config import BaseSettings

        class _FakeConfig(BaseSettings):
            MARIADB_GATEWAY_HOSTS: list[str] = ['192.168.1.1']
            MARIADB_GATEWAY_PORT: int = 13005
            MARIADB_HOST: str = 'localhost'
            NODE_NAME: str = 'testnode'

        # Build minimal table stubs for SQLAlchemy to construct the
        # JOIN statement without complaining about missing columns.
        metadata = sa.MetaData()
        targets_table = sa.Table(
            'cluster_operation_targets_err',
            metadata,
            sa.Column('operation_uuid', sa.String(36), primary_key=True),
            sa.Column('target_object_type', sa.String(64)),
            sa.Column('target_uuid', sa.String(36)),
            sa.Column('observational', sa.Boolean(), nullable=False,
                      server_default=sa.false()),
        )
        ops_table = sa.Table(
            'cluster_operations_err',
            metadata,
            sa.Column('uuid', sa.String(36), primary_key=True),
            sa.Column('operation_type', sa.String(64)),
            sa.Column('created_at', sa.Double()),
            sa.Column('metadata_json', sa.JSON()),
        )
        mock_get_table.return_value = targets_table
        mock_get_ops_table.return_value = ops_table

        mock_engine = mock.MagicMock()
        mock_conn = mock.MagicMock()
        mock_conn.execute.side_effect = SAOperationalError(
            'stmt', {}, Exception('db down'))
        mock_engine.connect.return_value.__enter__ = mock.Mock(
            return_value=mock_conn)
        mock_engine.connect.return_value.__exit__ = mock.Mock(
            return_value=False)
        mock_get_engine.return_value = mock_engine

        with mock.patch('shakenfist.mariadb.config', _FakeConfig()):
            result = (
                mariadb._direct_list_cluster_operations_for_target(
                    'network', LIST_TARGET_UUID))

        self.assertEqual([], result)


class PublicListClusterOperationsForTargetTestCase(
        base.ShakenFistTestCase):
    """Public wrapper routes to _direct_* or _grpc_* correctly."""

    @mock.patch(
        'shakenfist.mariadb._direct_list_cluster_operations_for_target',
        return_value=[{'uuid': LIST_OP_UUID_1, 'operation_type': 'net_op',
                       'created_at': 1000.0}])
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_routes_to_direct_when_no_service(
            self, mock_use_svc, mock_direct):
        result = mariadb.list_cluster_operations_for_target(
            'network', LIST_TARGET_UUID)
        self.assertEqual(1, len(result))
        self.assertEqual(LIST_OP_UUID_1, result[0]['uuid'])
        mock_direct.assert_called_once_with('network', LIST_TARGET_UUID)

    @mock.patch(
        'shakenfist.mariadb._grpc_list_cluster_operations_for_target',
        return_value=[])
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_routes_to_grpc_when_service_enabled(
            self, mock_use_svc, mock_grpc):
        result = mariadb.list_cluster_operations_for_target(
            'network', LIST_TARGET_UUID)
        self.assertEqual([], result)
        mock_grpc.assert_called_once_with('network', LIST_TARGET_UUID)


class TargetReadsRaiseOnErrorTestCase(base.ShakenFistTestCase):
    """The by-object target readers fail open by default and closed on
    request.

    Instance.enqueue_delete() acts on an empty listing, so it asks for
    the exception (issue 4671). Every other reader keeps the quiet
    answer.
    """

    def setUp(self):
        super().setUp()
        from shakenfist.config import BaseSettings

        class _FakeConfig(BaseSettings):
            MARIADB_GATEWAY_HOSTS: list[str] = ['192.168.1.1']
            MARIADB_GATEWAY_PORT: int = 13005
            MARIADB_HOST: str = 'localhost'
            NODE_NAME: str = 'testnode'

        self.config_patch = mock.patch(
            'shakenfist.mariadb.config', _FakeConfig())
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)

    def _failing_engine(self):
        from sqlalchemy.exc import OperationalError
        mock_engine = mock.MagicMock()
        mock_conn = mock.MagicMock()
        mock_conn.execute.side_effect = OperationalError(
            'stmt', {}, Exception('boom'))
        mock_engine.connect.return_value.__enter__ = mock.Mock(
            return_value=mock_conn)
        mock_engine.connect.return_value.__exit__ = mock.Mock(
            return_value=False)
        return mock_engine

    @mock.patch('shakenfist.mariadb._get_object_states_table')
    @mock.patch('shakenfist.mariadb._get_cluster_operation_targets_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_direct_listing(self, mock_get_engine, mock_get_table,
                            mock_get_states):
        import sqlalchemy as sa
        metadata = sa.MetaData()
        mock_get_table.return_value = sa.Table(
            'cluster_operation_targets', metadata,
            sa.Column('operation_uuid', sa.String(36), primary_key=True),
            sa.Column('target_object_type', sa.String(32)),
            sa.Column('target_uuid', sa.String(36)),
            sa.Column('sequence_number', sa.Integer()),
            sa.Column('observational', sa.Boolean()))
        mock_get_states.return_value = sa.Table(
            'object_states', metadata,
            sa.Column('object_uuid', sa.String(36)),
            sa.Column('state_value', sa.String(32)))
        mock_get_engine.return_value = self._failing_engine()

        self.assertEqual(
            [], mariadb._direct_get_cluster_operation_targets_for_object(
                'instance', TEST_UUID, pending_only=True))
        with self.assertRaises(exceptions.DatabaseUnavailable):
            mariadb._direct_get_cluster_operation_targets_for_object(
                'instance', TEST_UUID, pending_only=True,
                raise_on_error=True)

        self.assertIsNone(
            mariadb._direct_get_latest_cluster_operation_target(
                'instance', TEST_UUID))
        with self.assertRaises(exceptions.DatabaseUnavailable):
            mariadb._direct_get_latest_cluster_operation_target(
                'instance', TEST_UUID, raise_on_error=True)

    @mock.patch('shakenfist.mariadb._grpc_call', side_effect=exceptions.DatabaseCallFailed(
        'a failed call', code=grpc.StatusCode.INTERNAL))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_grpc_listing(self, mock_stub, mock_call):
        # raise_on_error is the direct path's flag: over gRPC a failed
        # call raises whoever asks, because the arm which answered an
        # empty listing could only ever see the UNIMPLEMENTED of a
        # mixed-version window (issue 5019). An empty listing from this
        # path is now an object with nothing outstanding, and only that.
        for raise_on_error in (False, True):
            with self.assertRaises(exceptions.DatabaseUnavailable):
                mariadb._grpc_get_cluster_operation_targets_for_object(
                    ObjectType.INSTANCE, TEST_UUID, pending_only=True,
                    raise_on_error=raise_on_error)
            with self.assertRaises(exceptions.DatabaseUnavailable):
                mariadb._grpc_get_latest_cluster_operation_target(
                    ObjectType.INSTANCE, TEST_UUID,
                    raise_on_error=raise_on_error)

    @mock.patch('shakenfist.mariadb._direct_get_cluster_operation_targets_for_object',
                return_value=[])
    @mock.patch('shakenfist.mariadb._direct_get_latest_cluster_operation_target',
                return_value=None)
    @mock.patch('shakenfist.mariadb._use_database_service', return_value=False)
    def test_public_readers_pass_the_flag(
            self, mock_use_svc, mock_latest, mock_listing):
        mariadb.get_cluster_operation_targets_for_object(
            'instance', TEST_UUID, pending_only=True, raise_on_error=True)
        mock_listing.assert_called_once_with(
            'instance', TEST_UUID, True, True)
        mariadb.get_latest_cluster_operation_target(
            'instance', TEST_UUID, raise_on_error=True)
        mock_latest.assert_called_once_with('instance', TEST_UUID, True)
