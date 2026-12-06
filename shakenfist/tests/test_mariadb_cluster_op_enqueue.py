# Copyright 2026 Michael Still and contributors
#
# Tests for _direct_create_and_enqueue_cluster_operation(). This is
# the only multi-table atomic write in mariadb.py, so the tests focus on
# proving the three inserts run inside a single connection
# context and commit exactly once -- and that any failure rolls
# the whole transaction back.

from unittest import mock
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import OperationalError

from shakenfist.daemons.database import main as database_main
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.config import BaseSettings
from shakenfist.protos import database_pb2
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base


class FakeConfig(BaseSettings):
    MARIADB_GATEWAY_HOSTS: list[str] = ['192.168.1.1']
    MARIADB_GATEWAY_PORT: int = 13005
    MARIADB_HOST: str = 'localhost'
    NODE_NAME: str = 'testnode'


fake_config = FakeConfig()


OP_UUID_STR = '11111111-1111-4111-8111-111111111111'
NODE_UUID_STR = 'aaaa1111-1111-4111-8111-111111111111'
INSTANCE_UUID_STR = 'bbbb1111-1111-4111-8111-111111111111'
NETWORK_UUID_STR = 'cccc1111-1111-4111-8111-111111111111'


def _make_mock_engine():
    """Build a mock engine whose connect() works as a context manager."""
    mock_engine = mock.MagicMock()
    mock_conn = mock.MagicMock()
    mock_engine.connect.return_value.__enter__ = mock.Mock(
        return_value=mock_conn)
    mock_engine.connect.return_value.__exit__ = mock.Mock(
        return_value=False)
    return mock_engine, mock_conn


def _make_deadlock_error():
    """Build a SQLAlchemy OperationalError whose orig is shaped
    like the mysqldb driver's deadlock exception (errno 1213)."""
    orig = Exception(
        1213, 'Deadlock found when trying to get lock; '
              'try restarting transaction')
    return OperationalError('stmt', {}, orig)


def _make_metadata(**overrides):
    metadata = {
        'uuid': OP_UUID_STR,
        'node_uuid': NODE_UUID_STR,
        'instance_uuid': INSTANCE_UUID_STR,
        'network_uuid': NETWORK_UUID_STR,
        'priority': 'user_waiting',
        'tasks': ['fetch_image', 'provision_interfaces'],
    }
    metadata.update(overrides)
    return metadata


class CreateAndEnqueueClusterOperationTestCase(base.ShakenFistTestCase):
    """Tests for _direct_create_and_enqueue_cluster_operation()."""

    def setUp(self):
        super().setUp()
        self.config = mock.patch(
            'shakenfist.mariadb.config', fake_config)
        self.config.start()
        self.addCleanup(self.config.stop)

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_happy_path_writes_three_rows_and_commits_once(
            self, mock_get_engine):
        mock_engine, mock_conn = _make_mock_engine()
        mock_get_engine.return_value = mock_engine

        from uuid import UUID
        success, error = (
            mariadb._direct_create_and_enqueue_cluster_operation(
                UUID(OP_UUID_STR),
                'node_net_op',
                _make_metadata(),
                1000.0,
                'node-clusteroperation-user_waiting',
            )
        )

        self.assertTrue(success)
        self.assertEqual('', error)
        # Three inserts (cluster_operations, object_states,
        # work_queue) then one commit.
        self.assertEqual(mock_conn.execute.call_count, 3)
        mock_conn.commit.assert_called_once()

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_targets_written_in_same_transaction(
            self, mock_get_engine):
        mock_engine, mock_conn = _make_mock_engine()
        mock_get_engine.return_value = mock_engine

        from uuid import UUID
        from shakenfist.schema.object_types import ObjectType
        success, error = (
            mariadb._direct_create_and_enqueue_cluster_operation(
                UUID(OP_UUID_STR),
                'node_inst_net_iface_op',
                _make_metadata(),
                1000.0,
                'node-clusteroperation-user_waiting',
                targets=[
                    (ObjectType.INSTANCE, INSTANCE_UUID_STR),
                    (ObjectType.NETWORK, NETWORK_UUID_STR),
                ],
            )
        )

        self.assertTrue(success)
        self.assertEqual('', error)
        # Three base inserts (cluster_operations, object_states,
        # work_queue) plus one insert per target, all before a
        # single commit -- the atomicity that makes an enqueued op
        # and its target rows visible together.
        self.assertEqual(mock_conn.execute.call_count, 5)
        mock_conn.commit.assert_called_once()

    def _target_row_params(self, mock_get_engine, **kwargs):
        """Enqueue with two targets, returning each target insert's params."""
        mock_engine, mock_conn = _make_mock_engine()
        mock_get_engine.return_value = mock_engine

        success, _ = mariadb._direct_create_and_enqueue_cluster_operation(
            UUID(OP_UUID_STR),
            'node_inst_net_iface_op',
            _make_metadata(),
            1000.0,
            'node-clusteroperation-user_waiting',
            targets=[
                (ObjectType.INSTANCE, INSTANCE_UUID_STR),
                (ObjectType.NETWORK, NETWORK_UUID_STR),
            ],
            **kwargs)
        self.assertTrue(success)

        # The first three inserts are cluster_operations, object_states
        # and work_queue; the rest are the target rows, all before the
        # single commit.
        self.assertEqual(mock_conn.execute.call_count, 5)
        mock_conn.commit.assert_called_once()
        return [
            c[0][0].compile().params
            for c in mock_conn.execute.call_args_list[3:]]

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_observational_flag_stamped_on_every_target_row(
            self, mock_get_engine):
        rows = self._target_row_params(
            mock_get_engine, observational=True)
        self.assertEqual(
            [INSTANCE_UUID_STR, NETWORK_UUID_STR],
            [r['target_uuid'] for r in rows])
        self.assertEqual([True, True], [r['observational'] for r in rows])

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_mutating_flag_stamped_on_every_target_row(
            self, mock_get_engine):
        rows = self._target_row_params(
            mock_get_engine, observational=False)
        self.assertEqual([False, False], [r['observational'] for r in rows])

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_observational_defaults_to_mutating(self, mock_get_engine):
        rows = self._target_row_params(mock_get_engine)
        self.assertEqual([False, False], [r['observational'] for r in rows])

    @mock.patch(
        'shakenfist.mariadb._direct_get_cluster_operation',
        return_value=None)
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_duplicate_cluster_operation_rolls_back(
            self, mock_get_engine, mock_get_op):
        mock_engine, mock_conn = _make_mock_engine()
        # First execute (cluster_operations insert) raises duplicate,
        # and no committed row exists -- so this is not our own
        # earlier attempt and must still report failure.
        mock_conn.execute.side_effect = IntegrityError(
            'insert', {}, Exception('duplicate'))
        mock_get_engine.return_value = mock_engine

        from uuid import UUID
        success, error = (
            mariadb._direct_create_and_enqueue_cluster_operation(
                UUID(OP_UUID_STR),
                'node_net_op',
                _make_metadata(),
                1000.0,
                'node-clusteroperation-user_waiting',
            )
        )

        self.assertFalse(success)
        self.assertIn('duplicate', error)
        # Only the first execute was attempted; no commit.
        self.assertEqual(mock_conn.execute.call_count, 1)
        mock_conn.commit.assert_not_called()

    @mock.patch('shakenfist.mariadb._direct_get_cluster_operation')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_duplicate_from_own_committed_attempt_is_success(
            self, mock_get_engine, mock_get_op):
        # The gRPC client retries this RPC on DEADLINE_EXCEEDED with
        # the identical op_uuid, so when the first attempt committed
        # and only the reply was lost, the retry hits the duplicate
        # primary key. The committed row proves the enqueue happened,
        # so the retry must report success rather than sending the
        # caller down its error path for work that runs anyway
        # (issue 4217).
        mock_engine, mock_conn = _make_mock_engine()
        mock_conn.execute.side_effect = IntegrityError(
            'insert', {}, Exception('duplicate'))
        mock_get_engine.return_value = mock_engine
        mock_get_op.return_value = {
            'uuid': OP_UUID_STR,
            'operation_type': 'node_net_op',
        }

        success, error = (
            mariadb._direct_create_and_enqueue_cluster_operation(
                UUID(OP_UUID_STR),
                'node_net_op',
                _make_metadata(),
                1000.0,
                'node-clusteroperation-user_waiting',
            )
        )

        self.assertTrue(success)
        self.assertEqual('', error)
        # The failed transaction never committed; the success is the
        # earlier attempt's commit, not a new one.
        mock_conn.commit.assert_not_called()

    @mock.patch('shakenfist.mariadb._direct_get_cluster_operation')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_duplicate_of_different_operation_type_still_fails(
            self, mock_get_engine, mock_get_op):
        # A committed row of a different operation_type is not our
        # own earlier attempt -- it is a genuine uuid collision,
        # which stays a failure.
        mock_engine, mock_conn = _make_mock_engine()
        mock_conn.execute.side_effect = IntegrityError(
            'insert', {}, Exception('duplicate'))
        mock_get_engine.return_value = mock_engine
        mock_get_op.return_value = {
            'uuid': OP_UUID_STR,
            'operation_type': 'net_op',
        }

        success, error = (
            mariadb._direct_create_and_enqueue_cluster_operation(
                UUID(OP_UUID_STR),
                'node_net_op',
                _make_metadata(),
                1000.0,
                'node-clusteroperation-user_waiting',
            )
        )

        self.assertFalse(success)
        self.assertIn('duplicate', error)
        mock_conn.commit.assert_not_called()

    @mock.patch('shakenfist.mariadb._direct_get_cluster_operation')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_duplicate_with_failed_existence_check_still_fails(
            self, mock_get_engine, mock_get_op):
        # If the existence check itself cannot read the database, we
        # cannot prove the earlier attempt committed, and a false
        # success would drop the work entirely (issue 3631) -- so the
        # duplicate stays a failure.
        mock_engine, mock_conn = _make_mock_engine()
        mock_conn.execute.side_effect = IntegrityError(
            'insert', {}, Exception('duplicate'))
        mock_get_engine.return_value = mock_engine
        mock_get_op.side_effect = exceptions.DatabaseUnavailable('down')

        success, error = (
            mariadb._direct_create_and_enqueue_cluster_operation(
                UUID(OP_UUID_STR),
                'node_net_op',
                _make_metadata(),
                1000.0,
                'node-clusteroperation-user_waiting',
            )
        )

        self.assertFalse(success)
        self.assertIn('duplicate', error)
        mock_conn.commit.assert_not_called()

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_operational_error_on_state_rolls_back(
            self, mock_get_engine):
        mock_engine, mock_conn = _make_mock_engine()
        # First insert succeeds, second (state upsert) raises.
        mock_conn.execute.side_effect = [
            mock.Mock(),
            OperationalError('upsert', {}, Exception('DB down')),
        ]
        mock_get_engine.return_value = mock_engine

        from uuid import UUID
        success, error = (
            mariadb._direct_create_and_enqueue_cluster_operation(
                UUID(OP_UUID_STR),
                'node_net_op',
                _make_metadata(),
                1000.0,
                'node-clusteroperation-user_waiting',
            )
        )

        self.assertFalse(success)
        # The cause is logged, never returned: the reason crosses the
        # database tier and a SQLAlchemy error carries its statement
        # (#5027).
        self.assertNotIn('DB down', error)
        self.assertEqual(mariadb._RESULT_ERROR_DATABASE, error)
        # Only two executes attempted (third would be work_queue).
        self.assertEqual(mock_conn.execute.call_count, 2)
        mock_conn.commit.assert_not_called()

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_operational_error_on_work_queue_rolls_back(
            self, mock_get_engine):
        mock_engine, mock_conn = _make_mock_engine()
        mock_conn.execute.side_effect = [
            mock.Mock(),
            mock.Mock(),
            OperationalError('insert', {}, Exception('DB down')),
        ]
        mock_get_engine.return_value = mock_engine

        from uuid import UUID
        success, error = (
            mariadb._direct_create_and_enqueue_cluster_operation(
                UUID(OP_UUID_STR),
                'node_net_op',
                _make_metadata(),
                1000.0,
                'node-clusteroperation-user_waiting',
            )
        )

        self.assertFalse(success)
        # The cause is logged, never returned: the reason crosses the
        # database tier and a SQLAlchemy error carries its statement
        # (#5027).
        self.assertNotIn('DB down', error)
        self.assertEqual(mariadb._RESULT_ERROR_DATABASE, error)
        self.assertEqual(mock_conn.execute.call_count, 3)
        mock_conn.commit.assert_not_called()

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_delay_sets_scheduled_at(self, mock_get_engine):
        mock_engine, mock_conn = _make_mock_engine()
        mock_get_engine.return_value = mock_engine

        from uuid import UUID
        mariadb._direct_create_and_enqueue_cluster_operation(
            UUID(OP_UUID_STR),
            'node_net_op',
            _make_metadata(),
            1000.0,
            'node-clusteroperation-user_waiting',
            delay=60.0,
        )

        # Third insert is the work_queue row.
        queue_stmt = mock_conn.execute.call_args_list[2][0][0]
        params = queue_stmt.compile().params
        self.assertEqual(params['scheduled_at'], 1060.0)
        self.assertEqual(params['created_at'], 1000.0)
        self.assertEqual(params['attempts'], 0)

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_metadata_columns_are_extracted(self, mock_get_engine):
        mock_engine, mock_conn = _make_mock_engine()
        mock_get_engine.return_value = mock_engine

        from uuid import UUID
        mariadb._direct_create_and_enqueue_cluster_operation(
            UUID(OP_UUID_STR),
            'node_net_op',
            _make_metadata(),
            1000.0,
            'node-clusteroperation-user_waiting',
        )

        # First insert is the cluster_operations row.
        cluster_stmt = mock_conn.execute.call_args_list[0][0][0]
        params = cluster_stmt.compile().params
        self.assertEqual(
            str(params['uuid']), OP_UUID_STR)
        self.assertEqual(params['operation_type'], 'node_net_op')
        self.assertEqual(params['created_at'], 1000.0)
        self.assertEqual(str(params['node_uuid']), NODE_UUID_STR)
        self.assertEqual(
            str(params['instance_uuid']), INSTANCE_UUID_STR)
        self.assertEqual(
            str(params['network_uuid']), NETWORK_UUID_STR)
        self.assertEqual(params['priority'], 'user_waiting')

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_missing_optional_uuids_become_null(
            self, mock_get_engine):
        mock_engine, mock_conn = _make_mock_engine()
        mock_get_engine.return_value = mock_engine

        metadata = {
            'uuid': OP_UUID_STR,
            'node_uuid': NODE_UUID_STR,
            'priority': 'background',
            'tasks': ['x'],
        }

        from uuid import UUID
        mariadb._direct_create_and_enqueue_cluster_operation(
            UUID(OP_UUID_STR),
            'net_op',
            metadata,
            1000.0,
            'node-clusteroperation-background',
        )

        cluster_stmt = mock_conn.execute.call_args_list[0][0][0]
        params = cluster_stmt.compile().params
        self.assertIsNone(params['instance_uuid'])
        self.assertIsNone(params['network_uuid'])

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_work_queue_payload_shape(self, mock_get_engine):
        mock_engine, mock_conn = _make_mock_engine()
        mock_get_engine.return_value = mock_engine

        from uuid import UUID
        mariadb._direct_create_and_enqueue_cluster_operation(
            UUID(OP_UUID_STR),
            'node_net_op',
            _make_metadata(),
            1000.0,
            'node-clusteroperation-user_waiting',
        )

        queue_stmt = mock_conn.execute.call_args_list[2][0][0]
        params = queue_stmt.compile().params
        self.assertEqual(
            params['payload'],
            {
                'operation_type': 'node_net_op',
                'operation_uuid': OP_UUID_STR,
            })
        self.assertEqual(
            params['queue_name'],
            'node-clusteroperation-user_waiting')
        self.assertIsNone(params['claimed_at'])
        self.assertIsNone(params['claimed_by'])

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_state_row_shape(self, mock_get_engine):
        mock_engine, mock_conn = _make_mock_engine()
        mock_get_engine.return_value = mock_engine

        from uuid import UUID
        mariadb._direct_create_and_enqueue_cluster_operation(
            UUID(OP_UUID_STR),
            'node_net_op',
            _make_metadata(),
            1000.0,
            'node-clusteroperation-user_waiting',
        )

        # Second insert is the object_states upsert.
        state_stmt = mock_conn.execute.call_args_list[1][0][0]
        params = state_stmt.compile().params
        self.assertEqual(params['object_uuid'], OP_UUID_STR)
        self.assertEqual(params['object_type'], 'node_net_op')
        self.assertEqual(params['state_value'], 'queued')
        self.assertEqual(params['update_time'], 1000.0)
        self.assertIsNone(params['message'])


class CreateAndEnqueueDeadlockRetryTestCase(base.ShakenFistTestCase):
    """Issue 3631: deadlock retries on the enqueue transaction.

    This is the widest transaction in mariadb.py and so the most
    likely deadlock victim. Before this it had no retry at all, so an
    InnoDB 1213 permanently dropped a cluster operation -- observed on
    sfcbr as a network delete whose net_op never ran.
    """

    def setUp(self):
        super().setUp()
        self.config = mock.patch(
            'shakenfist.mariadb.config', fake_config)
        self.config.start()
        self.addCleanup(self.config.stop)

        # Don't actually sleep through the backoff.
        mock.patch('shakenfist.mariadb.time.sleep').start()
        self.addCleanup(mock.patch.stopall)

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_deadlock_is_retried_and_succeeds(self, mock_get_engine):
        mock_engine, mock_conn = _make_mock_engine()
        # First attempt deadlocks on the object_states upsert -- the
        # exact statement seen failing in the issue -- then the whole
        # transaction is replayed and succeeds.
        mock_conn.execute.side_effect = [
            mock.Mock(),
            _make_deadlock_error(),
            mock.Mock(),
            mock.Mock(),
            mock.Mock(),
        ]
        mock_get_engine.return_value = mock_engine

        success, error = (
            mariadb._direct_create_and_enqueue_cluster_operation(
                UUID(OP_UUID_STR),
                'net_op',
                _make_metadata(),
                1000.0,
                'networknode-clusteroperation-user_waiting',
            )
        )

        self.assertTrue(success)
        self.assertEqual('', error)
        # Two executes for the failed attempt, three for the retry.
        self.assertEqual(5, mock_conn.execute.call_count)
        mock_conn.commit.assert_called_once()

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_sustained_deadlock_reports_failure(self, mock_get_engine):
        mock_engine, mock_conn = _make_mock_engine()
        mock_conn.execute.side_effect = _make_deadlock_error()
        mock_get_engine.return_value = mock_engine

        success, error = (
            mariadb._direct_create_and_enqueue_cluster_operation(
                UUID(OP_UUID_STR),
                'net_op',
                _make_metadata(),
                1000.0,
                'networknode-clusteroperation-user_waiting',
            )
        )

        self.assertFalse(success)
        self.assertNotIn('Deadlock found', error)
        self.assertEqual(mariadb._RESULT_ERROR_DATABASE, error)
        self.assertEqual(
            mariadb._DEADLOCK_MAX_ATTEMPTS,
            mock_conn.execute.call_count)
        mock_conn.commit.assert_not_called()

    @mock.patch(
        'shakenfist.mariadb._direct_get_cluster_operation',
        return_value=None)
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_duplicate_uuid_is_not_retried(
            self, mock_get_engine, mock_get_op):
        # An IntegrityError is a permanent failure, not a transient
        # one -- replaying it just inserts the same duplicate again.
        mock_engine, mock_conn = _make_mock_engine()
        mock_conn.execute.side_effect = IntegrityError(
            'insert', {}, Exception('duplicate'))
        mock_get_engine.return_value = mock_engine

        success, error = (
            mariadb._direct_create_and_enqueue_cluster_operation(
                UUID(OP_UUID_STR),
                'net_op',
                _make_metadata(),
                1000.0,
                'networknode-clusteroperation-user_waiting',
            )
        )

        self.assertFalse(success)
        self.assertIn('duplicate', error)
        self.assertEqual(1, mock_conn.execute.call_count)


class GrpcCreateAndEnqueueClusterOperationTestCase(base.ShakenFistTestCase):
    """Tests for _grpc_create_and_enqueue_cluster_operation().

    Issue 3524: the client used to return only bool(reply.success),
    discarding reply.error entirely, so a failed enqueue reported by
    the database service surfaced as an undiagnosable bare 'Failed to
    enqueue cluster operation' at the schema layer. These tests pin
    the (success, error) propagation contract.
    """

    def _call(self):
        from uuid import UUID
        return mariadb._grpc_create_and_enqueue_cluster_operation(
            UUID(OP_UUID_STR),
            'node_net_op',
            _make_metadata(),
            1000.0,
            'node-clusteroperation-user_waiting',
        )

    @mock.patch('shakenfist.mariadb._grpc_call')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_success_returns_empty_error(
            self, mock_stub, mock_call):
        mock_call.return_value = mock.Mock(success=True, error='')

        success, error = self._call()

        self.assertTrue(success)
        self.assertEqual('', error)

    @mock.patch('shakenfist.mariadb._grpc_call')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_failure_reply_propagates_service_error(
            self, mock_stub, mock_call):
        mock_call.return_value = mock.Mock(
            success=False,
            error='duplicate cluster_operation uuid: boom')

        success, error = self._call()

        self.assertFalse(success)
        self.assertEqual(
            'duplicate cluster_operation uuid: boom', error)

    @mock.patch('shakenfist.mariadb._grpc_call')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_failed_call_reports_a_written_reason(
            self, mock_stub, mock_call):
        import grpc
        mock_call.side_effect = exceptions.DatabaseCallFailed(
            'service unavailable', grpc.StatusCode.INTERNAL)

        success, error = self._call()

        self.assertFalse(success)
        self.assertNotIn('service unavailable', error)
        self.assertEqual(mariadb._RESULT_ERROR_UNAVAILABLE, error)


class CreateAndEnqueueObservationalWireTestCase(base.ShakenFistTestCase):
    """The observational flag crosses the gRPC hop intact.

    It is one field on CreateAndEnqueueClusterOperationRequest, set by
    the client wrapper and handed to the direct writer by the database
    service handler, which stamps it on every target row.
    """

    def _wrapper_request(self, **kwargs):
        with mock.patch('shakenfist.mariadb._get_database_stub'), \
                mock.patch('shakenfist.mariadb._grpc_call') as mock_call:
            mock_call.return_value = mock.Mock(success=True, error='')
            success, _ = mariadb._grpc_create_and_enqueue_cluster_operation(
                UUID(OP_UUID_STR),
                'node_inst_op',
                _make_metadata(),
                1000.0,
                'node-clusteroperation-user_waiting',
                targets=[(ObjectType.INSTANCE, INSTANCE_UUID_STR)],
                **kwargs)
        self.assertTrue(success)
        return mock_call.call_args[0][1]

    def test_wrapper_sends_observational(self):
        request = self._wrapper_request(observational=True)
        self.assertTrue(request.observational)
        self.assertEqual(1, len(request.targets))

    def test_wrapper_sends_mutating_by_default(self):
        request = self._wrapper_request()
        self.assertFalse(request.observational)

    def test_public_function_passes_observational_to_grpc(self):
        with mock.patch(
                'shakenfist.mariadb._use_database_service',
                return_value=True), \
                mock.patch(
                    'shakenfist.mariadb'
                    '._grpc_create_and_enqueue_cluster_operation',
                    return_value=(True, '')) as mock_grpc:
            mariadb.create_and_enqueue_cluster_operation(
                OP_UUID_STR, 'node_inst_op', _make_metadata(), 1000.0,
                'node-clusteroperation-user_waiting',
                observational=True)
        self.assertIs(True, mock_grpc.call_args.kwargs['observational'])

    def test_public_function_passes_observational_to_direct(self):
        with mock.patch(
                'shakenfist.mariadb._use_database_service',
                return_value=False), \
                mock.patch(
                    'shakenfist.mariadb'
                    '._direct_create_and_enqueue_cluster_operation',
                    return_value=(True, '')) as mock_direct:
            mariadb.create_and_enqueue_cluster_operation(
                OP_UUID_STR, 'node_inst_op', _make_metadata(), 1000.0,
                'node-clusteroperation-user_waiting',
                observational=True)
        self.assertIs(True, mock_direct.call_args.kwargs['observational'])

    def _handler_direct_call(self, request):
        servicer = database_main.DatabaseService.__new__(
            database_main.DatabaseService)
        servicer.monitor = mock.MagicMock()
        with mock.patch(
                'shakenfist.mariadb'
                '._direct_create_and_enqueue_cluster_operation',
                return_value=(True, '')) as mock_direct:
            reply = servicer.CreateAndEnqueueClusterOperation(
                request, mock.MagicMock())
        self.assertTrue(reply.success)
        mock_direct.assert_called_once()
        return mock_direct.call_args

    def _request(self, **kwargs):
        return database_pb2.CreateAndEnqueueClusterOperationRequest(
            uuid=OP_UUID_STR,
            operation_type='node_inst_op',
            created_at=1000.0,
            queue_name='node-clusteroperation-user_waiting',
            metadata_json='{}',
            targets=[
                database_pb2.CreateAndEnqueueClusterOperationTarget(
                    target_object_type=ObjectType.INSTANCE.proto_id,
                    target_uuid=INSTANCE_UUID_STR),
            ],
            **kwargs)

    def test_handler_passes_observational_through(self):
        call = self._handler_direct_call(self._request(observational=True))
        self.assertIs(True, call.kwargs['observational'])
        self.assertEqual(
            [(ObjectType.INSTANCE, INSTANCE_UUID_STR)], call.args[6])

    def test_handler_treats_older_client_as_mutating(self):
        # An older client does not set the field, so the handler sees
        # the proto3 default -- false, the conservative value.
        call = self._handler_direct_call(self._request())
        self.assertIs(False, call.kwargs['observational'])
