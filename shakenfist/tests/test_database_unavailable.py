# Copyright 2019 Michael Still and contributors

"""Tests for DatabaseUnavailable propagation (issue 3373).

An unreachable database service must surface as a distinct exception,
not as the same None/False/[] return values that mean "object not
found", and the hot paths that intentionally shrug off an unreachable
database must catch it explicitly.
"""

import inspect
import json
import uuid
from unittest import mock

import grpc
from sqlalchemy.exc import OperationalError

from shakenfist import baseobject
from shakenfist import exceptions
from shakenfist import federation
from shakenfist import locks
from shakenfist import mapping_rule
from shakenfist import mariadb
from shakenfist import trusted_issuer
from shakenfist.daemons import daemon
from shakenfist.daemons.database import main as daemons_database_main
from shakenfist.daemons.queues import main as queues_main
from shakenfist.daemons.queues import workitem as queues_workitem
from shakenfist.protos import database_pb2
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base


class FakeRpcError(grpc.RpcError):
    def __init__(self, code, details=None):
        self._code = code
        self._details = details

    def code(self):
        return self._code

    def details(self):
        return self._details


class GrpcCallRetryExhaustionTestCase(base.ShakenFistTestCase):
    # 'shakenfist.mariadb.time' (not '...time.sleep') so the real time
    # module is untouched; see the note on ClusterLockAcquireTestCase.
    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_unavailable_exhaustion_raises_database_unavailable(
            self, mock_stub, mock_reset, mock_time):
        method = mock.MagicMock(
            side_effect=FakeRpcError(grpc.StatusCode.UNAVAILABLE))
        method._method = b'/shakenfist.protos.DatabaseService/GetNode'
        mock_stub.return_value.GetNode = method

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._grpc_call, method, mock.MagicMock())
        self.assertEqual(mariadb.GRPC_UNAVAILABLE_RETRIES, method.call_count)

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_unavailable_patience_outlasts_reconnect_backoff(
            self, mock_stub, mock_reset, mock_time):
        # UNAVAILABLE fails fast, so it gets a larger retry budget than the
        # old three attempts: a brief window with no READY backend (the
        # database-tier rolling restart, #3430) must be ridden out, not
        # amplified into a cluster-wide DatabaseUnavailable storm. Here the
        # call only succeeds on the fifth attempt -- beyond the deadline
        # budget of GRPC_RETRIES, within GRPC_UNAVAILABLE_RETRIES.
        method = mock.MagicMock(
            side_effect=[FakeRpcError(grpc.StatusCode.UNAVAILABLE)] * 4 +
            ['ok'])
        method._method = b'/shakenfist.protos.DatabaseService/GetNode'
        mock_stub.return_value.GetNode = method

        self.assertEqual('ok', mariadb._grpc_call(method, mock.MagicMock()))
        self.assertEqual(5, method.call_count)
        mock_reset.assert_not_called()

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_deadline_exceeded_capped_below_unavailable_budget(
            self, mock_stub, mock_reset, mock_time):
        # Every DEADLINE_EXCEEDED attempt blocks for the full GRPC_TIMEOUT
        # before failing, so those stay capped at GRPC_RETRIES even though
        # the fast-failing UNAVAILABLE budget is larger -- otherwise the
        # extended patience would stretch a wedged-subchannel caller's
        # worst case from ~1.5 to ~3 minutes.
        method = mock.MagicMock(
            side_effect=FakeRpcError(grpc.StatusCode.DEADLINE_EXCEEDED))
        method._method = b'/shakenfist.protos.DatabaseService/GetNode'
        mock_stub.return_value.GetNode = method

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._grpc_call, method, mock.MagicMock())
        self.assertEqual(mariadb.GRPC_RETRIES, method.call_count)

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_exhaustion_reports_the_status_code_and_budget(
            self, mock_stub, mock_reset, mock_time):
        # Issue 3607: 262 of these were logged in 23 minutes with
        # exception_class and stack_trace both null, so nothing recorded
        # whether the calls timed out, were cancelled, or hit a resource
        # limit -- nor that "after 1 attempts" is the bounded budget doing
        # its job rather than a broken retry loop.
        method = mock.MagicMock(side_effect=FakeRpcError(
            grpc.StatusCode.DEADLINE_EXCEEDED, 'Deadline Exceeded'))
        method._method = (
            '/shakenfist.protos.DatabaseService/GetNodeDaemonState')
        mock_stub.return_value.GetNodeDaemonState = method

        try:
            mariadb._grpc_call(
                method, mock.MagicMock(),
                timeout=mariadb.BOUNDED_QUERY_TIMEOUT, max_slow_failures=1)
            self.fail('DatabaseUnavailable not raised')
        except exceptions.DatabaseUnavailable as e:
            message = str(e)
        self.assertIn('GetNodeDaemonState', message)
        self.assertIn('failed after 1 attempts', message)
        self.assertIn(f'deadline {mariadb.BOUNDED_QUERY_TIMEOUT}s', message)
        self.assertIn('slow attempt budget 1', message)
        self.assertIn('DEADLINE_EXCEEDED', message)
        self.assertIn('Deadline Exceeded', message)

    def test_error_description_survives_a_bare_rpc_error(self):
        # grpc.RpcError itself has neither code() nor details(); only the
        # subclass the runtime raises does. The describer must not blow up
        # on the bare one _grpc_call seeds last_error with.
        self.assertIn(
            'RpcError', mariadb._describe_rpc_error(grpc.RpcError()))

    def test_error_description_of_a_closed_channel_value_error(self):
        # The other thing _grpc_call can exhaust on is the concurrent
        # channel-close ValueError, which has no gRPC status at all.
        described = mariadb._describe_rpc_error(
            ValueError('Cannot invoke RPC on closed channel!'))
        self.assertIn('ValueError', described)
        self.assertIn('closed channel', described)

    @mock.patch('shakenfist.mariadb.LOG')
    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_non_retryable_rpc_error_raises_call_failed(
            self, mock_stub, mock_reset, mock_time, mock_log):
        # A non-retryable code still fails on the first attempt, but it
        # leaves as DatabaseCallFailed rather than as an RpcError the
        # wrappers would read as "no such object" (issue 3373).
        method = mock.MagicMock(
            side_effect=FakeRpcError(grpc.StatusCode.INTERNAL))
        method._method = b'/shakenfist.protos.DatabaseService/GetNode'
        mock_stub.return_value.GetNode = method

        self.assertRaises(
            exceptions.DatabaseCallFailed,
            mariadb._grpc_call, method, mock.MagicMock())
        self.assertEqual(1, method.call_count)
        mock_log.error.assert_called_once()

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_call_failed_is_a_database_unavailable(
            self, mock_stub, mock_reset, mock_time):
        # The subclass is what keeps the ~30 sites which already
        # tolerate "the database did not answer me" tolerating this
        # too, so it is asserted rather than left to the hierarchy.
        method = mock.MagicMock(
            side_effect=FakeRpcError(grpc.StatusCode.RESOURCE_EXHAUSTED))
        method._method = b'/shakenfist.protos.DatabaseService/GetNode'
        mock_stub.return_value.GetNode = method

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._grpc_call, method, mock.MagicMock())

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_call_failed_carries_the_status_code(
            self, mock_stub, mock_reset, mock_time):
        # _log_failed_read() names INVALID_ARGUMENT as a caller bug
        # rather than a database fault, and it can only do that if the
        # code survives the translation.
        method = mock.MagicMock(
            side_effect=FakeRpcError(grpc.StatusCode.INVALID_ARGUMENT))
        method._method = b'/shakenfist.protos.DatabaseService/GetNode'
        mock_stub.return_value.GetNode = method

        try:
            mariadb._grpc_call(method, mock.MagicMock())
            self.fail('expected DatabaseCallFailed')
        except exceptions.DatabaseCallFailed as e:
            self.assertEqual(grpc.StatusCode.INVALID_ARGUMENT, e.code())

    @mock.patch('shakenfist.mariadb.LOG')
    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_unimplemented_raises_call_failed_carrying_its_code(
            self, mock_stub, mock_reset, mock_time, mock_log):
        # UNIMPLEMENTED is how an sf-database older than an RPC
        # answers. Re-raising it as the RpcError it arrived as, so the
        # wrappers with a fallback could test for it, left every other
        # wrapper's `except grpc.RpcError` clause reading as a
        # deliberate sentinel when that was the only code it could
        # still catch (issue 5019). It now leaves as a
        # DatabaseCallFailed like every other non-retryable code,
        # carrying the status so a fallback can still choose it, but
        # logged at warning: it arrives on every call of an upgrade
        # window.
        method = mock.MagicMock(
            side_effect=FakeRpcError(grpc.StatusCode.UNIMPLEMENTED))
        method._method = b'/shakenfist.protos.DatabaseService/GetNode'
        mock_stub.return_value.GetNode = method

        try:
            mariadb._grpc_call(method, mock.MagicMock())
            self.fail('expected DatabaseCallFailed')
        except exceptions.DatabaseCallFailed as e:
            self.assertEqual(grpc.StatusCode.UNIMPLEMENTED, e.code())
        self.assertEqual(1, method.call_count)
        mock_log.warning.assert_called_once()
        mock_log.error.assert_not_called()

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_no_status_code_leaves_as_an_rpc_error(
            self, mock_stub, mock_reset, mock_time):
        # The property the wrappers rest on: nothing a server can
        # answer reaches a caller as a grpc.RpcError, so a wrapper
        # cannot have an `except grpc.RpcError` clause which both fires
        # and means something. Over every status code rather than the
        # few tested individually above, because a code grpcio adds
        # later would otherwise reinstate the dead handlers issue 5019
        # removed.
        for code in grpc.StatusCode:
            if code == grpc.StatusCode.OK:
                continue
            method = mock.MagicMock(side_effect=FakeRpcError(code))
            method._method = b'/shakenfist.protos.DatabaseService/GetNode'
            mock_stub.return_value.GetNode = method
            try:
                mariadb._grpc_call(method, mock.MagicMock())
                self.fail(f'expected a raise for {code}')
            except grpc.RpcError:
                self.fail(f'{code} escaped as a grpc.RpcError')
            except exceptions.DatabaseUnavailable as e:
                self.assertNotIsInstance(e, grpc.RpcError)

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_unavailable_retry_keeps_the_channel(
            self, mock_stub, mock_reset, mock_time):
        # An UNAVAILABLE means the backend is unreachable and round_robin
        # already routes around it, so the retry must reuse the warm channel
        # rather than discard it for a cold one (#3430). A rebuild here would
        # amplify a single gateway's restart into a client-wide outage.
        method = mock.MagicMock(
            side_effect=[FakeRpcError(grpc.StatusCode.UNAVAILABLE), 'ok'])
        method._method = b'/shakenfist.protos.DatabaseService/GetNode'
        mock_stub.return_value.GetNode = method

        self.assertEqual('ok', mariadb._grpc_call(method, mock.MagicMock()))
        self.assertEqual(2, method.call_count)
        mock_reset.assert_not_called()

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_deadline_exceeded_retry_rebuilds_the_channel(
            self, mock_stub, mock_reset, mock_time):
        # A DEADLINE_EXCEEDED is the wedged-subchannel signature: round_robin
        # still thinks the subchannel is READY, so the channel must be rebuilt
        # to shed it before the retry.
        method = mock.MagicMock(
            side_effect=[
                FakeRpcError(grpc.StatusCode.DEADLINE_EXCEEDED), 'ok'])
        method._method = b'/shakenfist.protos.DatabaseService/GetNode'
        mock_stub.return_value.GetNode = method

        self.assertEqual('ok', mariadb._grpc_call(method, mock.MagicMock()))
        self.assertEqual(2, method.call_count)
        mock_reset.assert_called_once()

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_mixed_retry_sequence_rebuilds_only_for_deadline(
            self, mock_stub, mock_reset, mock_time):
        # The rebuild decision is per attempt, not per call: an UNAVAILABLE
        # followed by a DEADLINE_EXCEEDED must keep the warm channel for the
        # first retry and rebuild exactly once for the deadline attempt.
        method = mock.MagicMock(
            side_effect=[
                FakeRpcError(grpc.StatusCode.UNAVAILABLE),
                FakeRpcError(grpc.StatusCode.DEADLINE_EXCEEDED),
                'ok'])
        method._method = b'/shakenfist.protos.DatabaseService/GetNode'
        mock_stub.return_value.GetNode = method

        self.assertEqual('ok', mariadb._grpc_call(method, mock.MagicMock()))
        self.assertEqual(3, method.call_count)
        mock_reset.assert_called_once()

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_cancelled_retry_rebuilds_the_channel(
            self, mock_stub, mock_reset, mock_time):
        # A CANCELLED never comes from the server -- a stopping sf-database
        # surfaces as UNAVAILABLE -- it means the channel our in-flight call
        # was riding on was torn down locally (issue 3605). So retry, and
        # rebuild first, because that channel is closed and reusing it only
        # earns a "closed channel" ValueError on every remaining attempt.
        method = mock.MagicMock(
            side_effect=[FakeRpcError(grpc.StatusCode.CANCELLED), 'ok'])
        method._method = b'/shakenfist.protos.DatabaseService/GetNode'
        mock_stub.return_value.GetNode = method

        self.assertEqual('ok', mariadb._grpc_call(method, mock.MagicMock()))
        self.assertEqual(2, method.call_count)
        mock_reset.assert_called_once()

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_cancelled_exhaustion_raises_database_unavailable(
            self, mock_stub, mock_reset, mock_time):
        # A cancellation fails fast (nothing waited out a deadline), so it
        # gets the larger fast-failing budget, and once that is spent the
        # caller sees DatabaseUnavailable rather than an RpcError the
        # wrappers would translate into "object not found".
        method = mock.MagicMock(
            side_effect=FakeRpcError(grpc.StatusCode.CANCELLED))
        method._method = b'/shakenfist.protos.DatabaseService/GetNode'
        mock_stub.return_value.GetNode = method

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._grpc_call, method, mock.MagicMock())
        self.assertEqual(mariadb.GRPC_UNAVAILABLE_RETRIES, method.call_count)

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_cancelled_dequeue_is_not_reported_as_an_empty_queue(
            self, mock_stub, mock_reset, mock_time):
        # The failure that made this matter: a Dequeue cancelled mid-flight
        # during a redeploy was caught by the wrapper and returned as [],
        # which the queues daemon cannot tell apart from "no work waiting".
        method = mock.MagicMock(
            side_effect=FakeRpcError(grpc.StatusCode.CANCELLED))
        method._method = b'/shakenfist.protos.DatabaseService/Dequeue'
        mock_stub.return_value.Dequeue = method

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._grpc_work_queue_dequeue_batch, ['queue-1'], 'sf-3', 1)

    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_cancelled_write_is_not_reported_as_a_failed_write(
            self, mock_stub, mock_reset, mock_time):
        # Same shape on the write side: a cancelled SetNodeDaemonState used
        # to return False, which reads as "the database refused this", not
        # "we could not ask".
        method = mock.MagicMock(
            side_effect=FakeRpcError(grpc.StatusCode.CANCELLED))
        method._method = (
            b'/shakenfist.protos.DatabaseService/SetNodeDaemonState')
        mock_stub.return_value.SetNodeDaemonState = method

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._grpc_set_node_daemon_state,
            uuid.UUID('11111111-1111-1111-1111-111111111111'), 'api',
            'running', 1234.0, None)

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseUnavailable('down'))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_client_wrapper_does_not_swallow_outage(
            self, mock_use, mock_stub, mock_call):
        # The wrappers catch grpc.RpcError and return "not found";
        # DatabaseUnavailable must propagate through them instead.
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_node_by_fqdn, 'sf-1')


class NamespaceAttributesFetchFailureTestCase(base.ShakenFistTestCase):
    """Issue 3522: a failed namespace key set fetch must raise, not read
    as an authoritative "no attributes row" (which the auth path treats
    as an empty key set and answers with a 401)."""

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'oversized reply', grpc.StatusCode.RESOURCE_EXHAUSTED))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_grpc_error_raises_database_unavailable(
            self, mock_use, mock_stub, mock_call):
        # The trigger from issue 3521: a keys blob over the 4MiB message
        # cap fails RESOURCE_EXHAUSTED, which is not retryable and so
        # reaches the wrapper as a DatabaseCallFailed on the first
        # attempt rather than as a DatabaseUnavailable from _grpc_call's
        # retry exhaustion.
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_namespace_attributes, 'banana')

    @mock.patch('shakenfist.mariadb._get_engine')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_direct_operational_error_raises_database_unavailable(
            self, mock_use, mock_engine):
        # The direct path feeds the database daemon's servicer: swallowing
        # an OperationalError there made the daemon reply found=False, so
        # a MariaDB outage read as "namespace has no keys" cluster-wide.
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_namespace_attributes, 'banana')


class NamespaceKeyFetchFailureTestCase(base.ShakenFistTestCase):
    """Issue 3522, now that namespace keys are objects: the auth path reads
    keys via find_namespace_keys (/auth) and get_namespace_key_by_name
    (token validation), so those reads must also raise on failure
    rather than conflating an outage with "no such key"."""

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'oversized reply', grpc.StatusCode.RESOURCE_EXHAUSTED))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_grpc_find_error_raises_database_unavailable(
            self, mock_use, mock_stub, mock_call):
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.find_namespace_keys, 'banana', False, 0.0)

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'oversized reply', grpc.StatusCode.RESOURCE_EXHAUSTED))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_grpc_point_read_error_raises_database_unavailable(
            self, mock_use, mock_stub, mock_call):
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_namespace_key_by_name, 'banana', 'key1')

    @mock.patch('shakenfist.mariadb._get_engine')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_direct_find_operational_error_raises_database_unavailable(
            self, mock_use, mock_engine):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.find_namespace_keys, 'banana', False, 0.0)

    @mock.patch('shakenfist.mariadb._get_engine')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_direct_point_read_operational_error_raises_database_unavailable(
            self, mock_use, mock_engine):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_namespace_key_by_name, 'banana', 'key1')


class AttributeReadFailureTestCase(base.ShakenFistTestCase):
    """Issue 3836: the attribute readers return None for "no such row",
    so a failed read must raise instead of reading as an absent row.
    Callers such as the zombie repair path treat None as authoritative."""

    KEY_UUID = uuid.UUID('11111111-1111-1111-1111-111111111111')

    # (public reader, direct reader, gRPC reader)
    READERS = [
        ('get_namespace_key_attributes',
         '_direct_get_namespace_key_attributes',
         '_grpc_get_namespace_key_attributes'),
        ('get_trusted_issuer_attributes',
         '_direct_get_trusted_issuer_attributes',
         '_grpc_get_trusted_issuer_attributes'),
        ('get_mapping_rule_attributes',
         '_direct_get_mapping_rule_attributes',
         '_grpc_get_mapping_rule_attributes'),
    ]

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_direct_operational_error_raises_database_unavailable(
            self, mock_engine):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        for _, direct, _ in self.READERS:
            with self.subTest(reader=direct):
                self.assertRaises(
                    exceptions.DatabaseUnavailable,
                    getattr(mariadb, direct), self.KEY_UUID)

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'oversized reply', grpc.StatusCode.RESOURCE_EXHAUSTED))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_grpc_error_raises_database_unavailable(
            self, mock_stub, mock_call):
        for _, _, grpc_reader in self.READERS:
            with self.subTest(reader=grpc_reader):
                self.assertRaises(
                    exceptions.DatabaseUnavailable,
                    getattr(mariadb, grpc_reader), self.KEY_UUID)

    @mock.patch('shakenfist.mariadb._get_engine')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_public_wrappers_raise_on_direct_failure(
            self, mock_use, mock_engine):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        for public, _, _ in self.READERS:
            with self.subTest(reader=public):
                self.assertRaises(
                    exceptions.DatabaseUnavailable,
                    getattr(mariadb, public), self.KEY_UUID)


class CredentialPointAndListReadFailureTestCase(base.ShakenFistTestCase):
    """Issue 5017: the trusted issuer and mapping rule point, by-name and
    listing reads are the paths the federated exchange and the orphan
    reconciler's liveness predicates resolve a credential with. Their
    gRPC twins raise, so until this landed the answer a caller got for a
    database blip -- "no such issuer" or "the database is unavailable" --
    depended on whether the cluster runs the database service."""

    ISSUER_UUID = uuid.UUID('22222222-2222-2222-2222-222222222222')
    RULE_UUID = uuid.UUID('33333333-3333-3333-3333-333333333333')

    # (public reader, direct reader, gRPC reader, arguments)
    READERS = [
        ('get_trusted_issuer', '_direct_get_trusted_issuer',
         '_grpc_get_trusted_issuer', (ISSUER_UUID,)),
        ('get_trusted_issuer_by_name', '_direct_get_trusted_issuer_by_name',
         '_grpc_get_trusted_issuer_by_name', ('keystone',)),
        ('get_all_trusted_issuers', '_direct_get_all_trusted_issuers',
         '_grpc_get_all_trusted_issuers', ()),
        ('get_mapping_rule', '_direct_get_mapping_rule',
         '_grpc_get_mapping_rule', (RULE_UUID,)),
        ('get_mapping_rule_by_name', '_direct_get_mapping_rule_by_name',
         '_grpc_get_mapping_rule_by_name', ('banana', 'rule1')),
        ('get_mapping_rules_in_namespace',
         '_direct_get_mapping_rules_in_namespace',
         '_grpc_get_mapping_rules_in_namespace', ('banana',)),
        ('get_all_mapping_rules', '_direct_get_all_mapping_rules',
         '_grpc_get_all_mapping_rules', ()),
    ]

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_direct_operational_error_raises_database_unavailable(
            self, mock_engine):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        for _, direct, _, args in self.READERS:
            with self.subTest(reader=direct):
                self.assertRaises(
                    exceptions.DatabaseUnavailable,
                    getattr(mariadb, direct), *args)

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'oversized reply', grpc.StatusCode.RESOURCE_EXHAUSTED))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_grpc_error_raises_database_unavailable(
            self, mock_stub, mock_call):
        for _, _, grpc_reader, args in self.READERS:
            with self.subTest(reader=grpc_reader):
                self.assertRaises(
                    exceptions.DatabaseUnavailable,
                    getattr(mariadb, grpc_reader), *args)

    @mock.patch('shakenfist.mariadb._get_engine')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_public_wrappers_raise_on_direct_failure(
            self, mock_use, mock_engine):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        for public, _, _, args in self.READERS:
            with self.subTest(reader=public):
                self.assertRaises(
                    exceptions.DatabaseUnavailable,
                    getattr(mariadb, public), *args)

    @mock.patch('shakenfist.mariadb._get_engine')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_by_name_lookups_do_not_report_a_blip_as_absent(
            self, mock_use, mock_engine):
        # The read path the liveness predicates cite. None here means
        # "no such live object" and nothing else.
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            trusted_issuer.TrustedIssuer.from_db_by_name, 'keystone')
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mapping_rule.MappingRule.from_db_by_name, 'banana', 'rule1')
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mapping_rule.rules_in_namespace, 'banana')

    @mock.patch('shakenfist.mariadb._get_engine')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_the_issuer_listing_does_not_invent_an_untrusted_cluster(
            self, mock_use, mock_engine):
        # issuer_claiming_url() is both the exchange's issuer resolution
        # and the uniqueness check which refuses a second issuer for one
        # iss. An empty listing would answer "nobody claims this URL" to
        # both, which refuses a valid token and lets two issuers claim
        # one iss.
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            federation.issuer_claiming_url, 'https://idp.example.com')

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_the_servicer_does_not_answer_with_an_empty_reply(
            self, mock_engine):
        # A reply whose only payload is a repeated field has nowhere to
        # say "the read failed", so the status has to carry it or the
        # client reads the empty list as an answer.
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        servicer = daemons_database_main.DatabaseService(mock.MagicMock())

        for method, request in [
                ('GetTrustedIssuerByName',
                 database_pb2.GetTrustedIssuerByNameRequest(name='keystone')),
                ('GetAllTrustedIssuers',
                 database_pb2.GetAllTrustedIssuersRequest()),
                ('GetMappingRulesInNamespace',
                 database_pb2.GetMappingRulesInNamespaceRequest(
                     namespace='banana')),
                ('GetAllMappingRules',
                 database_pb2.GetAllMappingRulesRequest())]:
            with self.subTest(method=method):
                context = mock.MagicMock()
                getattr(servicer, method)(request, context)
                context.set_code.assert_called_once()
                self.assertNotEqual(
                    grpc.StatusCode.OK,
                    context.set_code.call_args[0][0])


class GrpcCallMethodNameTestCase(base.ShakenFistTestCase):
    # The wire method name is read from the private ``_method`` attribute of
    # grpcio's multicallable so the retry path can re-resolve a fresh bound
    # method by name. That attribute's type differs across grpcio releases and
    # stub flavours -- older unregistered multicallables expose ``bytes``,
    # current registered multicallables (our generated stubs use
    # ``_registered_method=True``) expose ``str``. Both must work; assuming
    # ``bytes`` and calling ``.decode()`` unconditionally crashed every gRPC
    # database call with ``AttributeError`` against current grpcio.
    @mock.patch('shakenfist.mariadb.time')
    @mock.patch('shakenfist.mariadb._reset_database_stub')
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def _assert_retry_reresolves(
            self, wire_method, mock_stub, mock_reset, mock_time):
        # First attempt fails DEADLINE_EXCEEDED (which rebuilds the channel),
        # so the retry must re-resolve the method by name off a fresh stub --
        # the code path that depends on parsing ``_method``.
        failing = mock.MagicMock(
            side_effect=FakeRpcError(grpc.StatusCode.DEADLINE_EXCEEDED))
        failing._method = wire_method
        succeeding = mock.MagicMock(return_value='ok')
        mock_stub.return_value.GetNode = succeeding

        self.assertEqual(
            'ok', mariadb._grpc_call(failing, mock.MagicMock()))
        # The retry resolved GetNode by name from the fresh stub and called it.
        succeeding.assert_called_once()

    def test_method_name_from_bytes(self):
        self._assert_retry_reresolves(
            b'/shakenfist.protos.DatabaseService/GetNode')

    def test_method_name_from_str(self):
        # The regression: current grpcio hands us a ``str`` here.
        self._assert_retry_reresolves(
            '/shakenfist.protos.DatabaseService/GetNode')


class CheckDaemonStateTestCase(base.ShakenFistTestCase):
    NODE_UUID = '11111111-1111-1111-1111-111111111111'

    def _daemon(self):
        # Build a bare Daemon without running __init__ (which sets a
        # process title, installs signal handlers, etc). check_daemon_state
        # only needs these attributes.
        d = daemon.Daemon.__new__(daemon.Daemon)
        d.daemon_name = 'queues'
        d.abort_path = '/run/sf/queues.abort'
        d._last_daemon_state_check = 0.0
        d._daemon_state_poll_interval = daemon.DAEMON_STATE_POLL_INTERVAL
        return d

    @mock.patch('shakenfist.daemons.daemon.set_abort_path')
    @mock.patch('shakenfist.daemons.daemon.mariadb.get_node_daemon_state',
                side_effect=exceptions.DatabaseUnavailable('down'))
    def test_unavailable_database_is_skipped(
            self, mock_get_state, mock_set_abort):
        with mock.patch.object(daemon.config, 'NODE_UUID', self.NODE_UUID):
            self._daemon().check_daemon_state()
        mock_set_abort.assert_not_called()

    @mock.patch('shakenfist.daemons.daemon.set_abort_path')
    @mock.patch('shakenfist.daemons.daemon.Node.this_node')
    @mock.patch('shakenfist.daemons.daemon.mariadb.get_node_daemon_state',
                return_value=mock.Mock(value=daemon.Node.DAEMON_STATE_RUNNING))
    def test_does_not_fetch_the_node_object(
            self, mock_get_state, mock_this_node, mock_set_abort):
        # The whole point: reach the daemon-state row directly by UUID,
        # never via Node.this_node() (which costs a get_node round trip).
        with mock.patch.object(daemon.config, 'NODE_UUID', self.NODE_UUID):
            self._daemon().check_daemon_state()
        mock_this_node.assert_not_called()
        # bounded=True: the poll runs upstream of the systemd watchdog pet
        # and must not block past WatchdogSec on a stalled database (3586).
        mock_get_state.assert_called_once_with(
            uuid.UUID(self.NODE_UUID), 'queues', bounded=True)

    @mock.patch('shakenfist.daemons.daemon.set_abort_path')
    @mock.patch('shakenfist.daemons.daemon.mariadb.get_node_daemon_state')
    def test_abort_set_on_stopping_and_stopped(
            self, mock_get_state, mock_set_abort):
        for state in (daemon.Node.DAEMON_STATE_STOPPING,
                      daemon.Node.DAEMON_STATE_STOPPED):
            mock_set_abort.reset_mock()
            mock_get_state.return_value = mock.Mock(value=state)
            with mock.patch.object(daemon.config, 'NODE_UUID', self.NODE_UUID):
                self._daemon().check_daemon_state()
            mock_set_abort.assert_called_once()

    @mock.patch('shakenfist.daemons.daemon.set_abort_path')
    @mock.patch('shakenfist.daemons.daemon.mariadb.get_node_daemon_state')
    def test_no_abort_on_running_or_missing(
            self, mock_get_state, mock_set_abort):
        for row in (mock.Mock(value=daemon.Node.DAEMON_STATE_RUNNING), None):
            mock_get_state.return_value = row
            with mock.patch.object(daemon.config, 'NODE_UUID', self.NODE_UUID):
                self._daemon().check_daemon_state()
            mock_set_abort.assert_not_called()

    @mock.patch('shakenfist.daemons.daemon.set_abort_path')
    @mock.patch('shakenfist.daemons.daemon.mariadb.get_node_daemon_state',
                return_value=None)
    def test_missing_node_uuid_is_skipped(
            self, mock_get_state, mock_set_abort):
        with mock.patch.object(daemon.config, 'NODE_UUID', None):
            self._daemon().check_daemon_state()
        mock_get_state.assert_not_called()
        mock_set_abort.assert_not_called()

    @mock.patch('shakenfist.daemons.daemon.set_abort_path')
    @mock.patch('shakenfist.daemons.daemon.mariadb.get_node_daemon_state',
                return_value=mock.Mock(value=daemon.Node.DAEMON_STATE_RUNNING))
    def test_read_is_rate_limited(self, mock_get_state, mock_set_abort):
        d = self._daemon()
        with mock.patch.object(daemon.config, 'NODE_UUID', self.NODE_UUID):
            # First call reads (last-check timestamp starts at 0.0).
            d.check_daemon_state()
            self.assertEqual(1, mock_get_state.call_count)

            # A second call within the interval must not touch the database.
            d.check_daemon_state()
            self.assertEqual(1, mock_get_state.call_count)

            # Once the interval has elapsed, the read happens again.
            d._last_daemon_state_check -= (daemon.DAEMON_STATE_POLL_INTERVAL + 1)
            d.check_daemon_state()
            self.assertEqual(2, mock_get_state.call_count)

    @mock.patch('shakenfist.daemons.daemon.set_abort_path')
    @mock.patch('shakenfist.daemons.daemon.mariadb.get_node_daemon_state',
                side_effect=exceptions.DatabaseUnavailable('down'))
    def test_poll_backs_off_while_the_database_cannot_answer(
            self, mock_get_state, mock_set_abort):
        # Re-asking every two seconds during a database stall is what piled
        # abandoned reads onto sf-database and sustained the failure burst
        # in issue 3607.
        d = self._daemon()
        with mock.patch.object(daemon.config, 'NODE_UUID', self.NODE_UUID):
            expected = daemon.DAEMON_STATE_POLL_INTERVAL
            for _ in range(10):
                d._last_daemon_state_check = 0.0
                d.check_daemon_state()
                expected = min(expected * 2,
                               daemon.DAEMON_STATE_POLL_MAX_INTERVAL)
                self.assertEqual(expected, d._daemon_state_poll_interval)

        # Capped, not unbounded.
        self.assertEqual(daemon.DAEMON_STATE_POLL_MAX_INTERVAL,
                         d._daemon_state_poll_interval)

    @mock.patch('shakenfist.daemons.daemon.set_abort_path')
    @mock.patch('shakenfist.daemons.daemon.mariadb.get_node_daemon_state')
    def test_poll_backoff_resets_on_success(
            self, mock_get_state, mock_set_abort):
        d = self._daemon()
        d._daemon_state_poll_interval = daemon.DAEMON_STATE_POLL_MAX_INTERVAL
        mock_get_state.return_value = mock.Mock(
            value=daemon.Node.DAEMON_STATE_RUNNING)

        with mock.patch.object(daemon.config, 'NODE_UUID', self.NODE_UUID):
            d.check_daemon_state()

        self.assertEqual(daemon.DAEMON_STATE_POLL_INTERVAL,
                         d._daemon_state_poll_interval)

    @mock.patch('shakenfist.daemons.daemon.set_abort_path')
    @mock.patch('shakenfist.daemons.daemon.mariadb.get_node_daemon_state',
                side_effect=exceptions.DatabaseUnavailable('down'))
    def test_backoff_actually_suppresses_the_next_read(
            self, mock_get_state, mock_set_abort):
        d = self._daemon()
        with mock.patch.object(daemon.config, 'NODE_UUID', self.NODE_UUID):
            d.check_daemon_state()
            self.assertEqual(1, mock_get_state.call_count)

            # The base interval has elapsed, but the backed off one has not.
            d._last_daemon_state_check -= (
                daemon.DAEMON_STATE_POLL_INTERVAL + 1)
            d.check_daemon_state()
            self.assertEqual(1, mock_get_state.call_count)


class ClusterLockAcquireTestCase(base.ShakenFistTestCase):
    # Patch the whole time module *as referenced by shakenfist.locks*
    # rather than time.time itself: locks.py does a plain "import
    # time", so patching 'shakenfist.locks.time.time' would replace
    # time.time process-wide, and on Python <= 3.12 the logging module
    # calls time.time() for every LogRecord and consumes the
    # side_effect sequence.
    @mock.patch('shakenfist.locks.time')
    @mock.patch('shakenfist.locks.mariadb.get_cluster_lock_holder',
                return_value={'holder': None})
    @mock.patch('shakenfist.locks.mariadb.acquire_cluster_lock',
                side_effect=exceptions.DatabaseUnavailable('down'))
    def test_unavailable_database_retries_until_lock_timeout(
            self, mock_acquire, mock_holder, mock_time):
        mock_time.time.side_effect = [0, 0, 0.5, 1, 1.5]
        mock_time.sleep.return_value = None

        lock = locks.ClusterLock('instance', 'uuid', 'test-lock', timeout=1)
        self.assertRaises(exceptions.LockException, lock.__enter__)
        self.assertEqual(2, mock_acquire.call_count)


class BlockUntilHealthyTestCase(base.ShakenFistTestCase):
    @mock.patch('shakenfist.daemons.queues.main.daemon.check_abort_path',
                return_value=False)
    @mock.patch('shakenfist.daemons.queues.main._health_checks',
                side_effect=exceptions.DatabaseUnavailable('down'))
    def test_unavailable_database_is_unhealthy(
            self, mock_checks, mock_abort):
        # The exception must be treated as "not healthy yet" rather
        # than escaping the wait loop; the pending-shutdown abort path
        # then terminates the loop.
        queues_main._block_until_healthy(abort_path='/run/sf/queues.abort')
        mock_checks.assert_called_once()


class FederationRepliesFailClosedTestCase(base.ShakenFistTestCase):
    """A reply nobody could produce must not read as a permissive one.

    Both federation replies used to signal failure by carrying a
    non-empty `error`, which left the fail closed property resting on
    string formatting. An exception raised with no args -- `KeyError()`,
    a bare `AttributeError()` -- has an empty `str()`, so the reply
    arrived as `attempts=0, error=''`. Read as a count, that says
    "nobody has tried this minute", which is an allow on the one
    unauthenticated endpoint in the API.

    `ok` has to be set deliberately on the success path, so no
    formatting accident can produce one. Each refusal below is paired
    with the corresponding success, because a client which raised
    unconditionally would satisfy the refusals on its own.
    """

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_counter_failure_with_no_message_still_refuses(self, mock_stub):
        mock_stub.return_value.CountFederatedAttempt.return_value = \
            database_pb2.CountFederatedAttemptReply(
                attempts=0, error='', ok=False)

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._grpc_count_federated_attempt, '10.0.0.1', 1234)

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_counted_attempt_is_returned(self, mock_stub):
        mock_stub.return_value.CountFederatedAttempt.return_value = \
            database_pb2.CountFederatedAttemptReply(
                attempts=7, error='', ok=True)

        self.assertEqual(
            7, mariadb._grpc_count_federated_attempt('10.0.0.1', 1234))

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_claim_failure_with_no_message_still_refuses(self, mock_stub):
        mock_stub.return_value.RecordFederatedExchange.return_value = \
            database_pb2.RecordFederatedExchangeReply(
                recorded=False, error='', ok=False)

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._grpc_record_federated_exchange,
            'token-1', uuid.uuid4(), 1.0)

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_first_claim_is_recorded(self, mock_stub):
        mock_stub.return_value.RecordFederatedExchange.return_value = \
            database_pb2.RecordFederatedExchangeReply(
                recorded=True, error='', ok=True)

        self.assertTrue(mariadb._grpc_record_federated_exchange(
            'token-1', uuid.uuid4(), 1.0))

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_an_already_claimed_pair_is_a_replay_not_a_failure(self, mock_stub):
        # recorded False with ok True is the replay answer. It has to stay
        # distinguishable from "we could not find out": both refuse the
        # exchange, but only one of them should wake anybody up.
        mock_stub.return_value.RecordFederatedExchange.return_value = \
            database_pb2.RecordFederatedExchangeReply(
                recorded=False, error='', ok=True)

        self.assertFalse(mariadb._grpc_record_federated_exchange(
            'token-1', uuid.uuid4(), 1.0))


class CorruptMappingRuleOverGrpcTestCase(base.ShakenFistTestCase):
    """A damaged rule must stay a damaged rule across the RPC.

    The exchange refuses a rule it cannot decode with a generic 401,
    and external_view() marks it unusable so one bad row does not take
    a namespace's listing down. Both are driven by catching
    CorruptMappingRule in the API process, and the decode happens in
    sf-database, so neither works unless the fault survives the trip.

    These drive the real servicer method and the real client wrapper.
    Patching MappingRule._attributes -- which is how the behavioural
    tests in test_federated_exchange.py and test_rules.py raise this --
    exercises only the single-process path and would pass just as
    happily with the RPC flattening the fault into INTERNAL.
    """

    def setUp(self):
        super().setUp()
        self.rule_uuid = uuid.uuid4()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())

    @mock.patch('shakenfist.mariadb._direct_get_mapping_rule_attributes')
    def test_the_servicer_reports_corruption_as_a_field(self, mock_get):
        mock_get.side_effect = exceptions.CorruptMappingRule(
            f'mapping rule {self.rule_uuid} has undecodable scopes')
        context = mock.MagicMock()

        reply = self.servicer.GetMappingRuleAttributes(
            database_pb2.GetMappingRuleAttributesRequest(
                uuid=str(self.rule_uuid)),
            context)

        self.assertTrue(reply.corrupt)
        # found stays True: the row is there and cannot be read, which
        # is not the same answer as no such row.
        self.assertTrue(reply.found)
        # Not an error status. INTERNAL is what made this invisible.
        context.set_code.assert_not_called()

    @mock.patch('shakenfist.mariadb._direct_get_mapping_rule_attributes')
    def test_the_servicer_does_not_return_the_rule_uuid(self, mock_get):
        # The exception text names the rule, and the exchange is
        # unauthenticated, so the uuid must not ride back in the reply.
        mock_get.side_effect = exceptions.CorruptMappingRule(
            f'mapping rule {self.rule_uuid} has undecodable scopes')
        context = mock.MagicMock()

        reply = self.servicer.GetMappingRuleAttributes(
            database_pb2.GetMappingRuleAttributesRequest(
                uuid=str(self.rule_uuid)),
            context)

        context.set_details.assert_not_called()
        self.assertNotIn(str(self.rule_uuid), str(reply))

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_the_client_re_raises_corruption(self, mock_stub):
        mock_stub.return_value.GetMappingRuleAttributes.return_value = \
            database_pb2.GetMappingRuleAttributesReply(
                found=True, corrupt=True)

        # CorruptMappingRule, not DatabaseUnavailable. The API tells
        # them apart: one refuses the exchange, the other is a 503.
        self.assertRaises(
            exceptions.CorruptMappingRule,
            mariadb._grpc_get_mapping_rule_attributes, self.rule_uuid)

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_missing_row_is_still_not_corruption(self, mock_stub):
        mock_stub.return_value.GetMappingRuleAttributes.return_value = \
            database_pb2.GetMappingRuleAttributesReply(found=False)

        self.assertIsNone(
            mariadb._grpc_get_mapping_rule_attributes(self.rule_uuid))

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_healthy_row_is_still_returned(self, mock_stub):
        # Without this an implementation which raised unconditionally
        # would pass everything above.
        mock_stub.return_value.GetMappingRuleAttributes.return_value = \
            database_pb2.GetMappingRuleAttributesReply(
                found=True,
                data=database_pb2.MappingRuleAttributesProto(
                    uuid=str(self.rule_uuid),
                    issuer='an-issuer',
                    bound_claims=json.dumps({'repo': 'shakenfist/shakenfist'}),
                    scopes=json.dumps(['namespace']),
                    key_ttl=3600,
                    key_name_prefix='ci'))

        attrs = mariadb._grpc_get_mapping_rule_attributes(self.rule_uuid)
        self.assertEqual('an-issuer', attrs.issuer)
        self.assertEqual(['namespace'], attrs.scopes)


class ClusterOperationFetchFailureTestCase(base.ShakenFistTestCase):
    """Issue 3716: a failed cluster operation fetch must raise, not read
    as an authoritative "no such operation". The queue workers discard a
    work item whose operation lookup returns None, so conflating a
    database failure with not-found silently loses queued operations (a
    "Too many connections" storm dropped 596 of them, two of which were
    network_destroys whose vxlans leaked permanently)."""

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'servicer raised', grpc.StatusCode.INTERNAL))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_grpc_error_raises_database_unavailable(
            self, mock_use, mock_stub, mock_call):
        # INTERNAL is what the database daemon's servicer returns when
        # the direct path raises; it is not retryable and so reaches the
        # wrapper as a DatabaseCallFailed on the first attempt rather
        # than as a DatabaseUnavailable from _grpc_call's retry
        # exhaustion.
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_cluster_operation, str(uuid.uuid4()))

    @mock.patch('shakenfist.mariadb._get_engine')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_direct_operational_error_raises_database_unavailable(
            self, mock_use, mock_engine):
        # The direct path feeds the database daemon's servicer:
        # swallowing an OperationalError there made the daemon reply
        # found=False, so a MariaDB outage read as "operation does not
        # exist" cluster-wide.
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('Too many connections'))
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_cluster_operation, str(uuid.uuid4()))


class FailedCallIsNotAbsenceTestCase(base.ShakenFistTestCase):
    """The two halves of what a failed call now does to a wrapper.

    #3370's crash loop came from `GetNodeByFqdn` answering "no such
    node" while the node record existed and the tier was simply
    unreachable. The exhausted-retry case was closed by the first half
    of issue 3373; this is the non-retryable one, where the tier
    answered and the answer was a failure.
    """

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'servicer raised', code=grpc.StatusCode.INTERNAL))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_conflating_wrapper_no_longer_answers_none(
            self, mock_stub, mock_call):
        # This wrapper has one None for both facts, so it must not get
        # to pick: the failure propagates instead.
        self.assertRaises(
            exceptions.DatabaseCallFailed,
            mariadb._grpc_get_node_by_fqdn, 'sf-1')

    @mock.patch('shakenfist.mariadb._grpc_call',
                return_value=database_pb2.GetNodeReply(found=False))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_genuine_miss_is_still_none(self, mock_stub, mock_call):
        # The negative control: absence is still reported as absence.
        self.assertIsNone(mariadb._grpc_get_node_by_fqdn('sf-1'))

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'servicer raised', code=grpc.StatusCode.INTERNAL))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_wrapper_which_can_say_so_still_says_so(
            self, mock_stub, mock_call):
        # get_state_checked() exists to report an unreadable state row,
        # and (False, None) is how it does that, so it keeps catching a
        # failed call rather than letting it escape to a caller which
        # would have to learn a new exception to hold its dependency.
        self.assertEqual(
            (False, None),
            mariadb._grpc_get_state_checked(ObjectType.INSTANCE, 'abc'))

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseUnavailable('unreachable'))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_an_unreachable_tier_escapes_even_that_wrapper(
            self, mock_stub, mock_call):
        # The other half of the clause above, and the reason it names
        # DatabaseCallFailed rather than the parent it subclasses: an
        # exhausted retry budget is not one object's read failing, it is
        # every read failing, so it aborts the pass instead of being
        # reported per object. Without this test the clause could be
        # widened to the parent and nothing would notice.
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._grpc_get_state_checked, ObjectType.INSTANCE, 'abc')


class StrictInstanceLookupTestCase(base.ShakenFistTestCase):
    """Before the cleaner deletes an unknown domain's disks it must be
    able to tell a genuine miss apart from a lookup that merely failed.
    ``get_instance(..., strict=True)`` re-raises what the non-strict path
    -- kept for every other caller -- quietly turns into None (issue
    3373's first half covers the exhausted-outage case already; this
    covers the non-retryable one)."""

    INST_UUID = uuid.uuid4()

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'boom', code=grpc.StatusCode.UNKNOWN))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_grpc_strict_non_retryable_error_raises(
            self, mock_use, mock_stub, mock_call):
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_instance, self.INST_UUID, strict=True)

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'boom', code=grpc.StatusCode.UNKNOWN))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_grpc_non_strict_non_retryable_error_also_raises(
            self, mock_use, mock_stub, mock_call):
        # The non-strict path used to answer None here, which is what
        # made strict=True necessary for each caller in turn. A failed
        # call no longer arrives as an RpcError, so the wrapper cannot
        # report it as a missing instance whether or not the caller
        # thought to opt in (issue 3373).
        self.assertRaises(
            exceptions.DatabaseCallFailed,
            mariadb.get_instance, self.INST_UUID)

    @mock.patch('shakenfist.mariadb._grpc_call',
                return_value=database_pb2.GetInstanceReply(found=False))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_grpc_strict_miss_returns_none(
            self, mock_use, mock_stub, mock_call):
        # A genuine miss still reads as no such instance, strict or not.
        self.assertIsNone(
            mariadb.get_instance(self.INST_UUID, strict=True))

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseUnavailable('down'))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_grpc_exhausted_outage_raises_strict(
            self, mock_use, mock_stub, mock_call):
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_instance, self.INST_UUID, strict=True)

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseUnavailable('down'))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_grpc_exhausted_outage_raises_non_strict(
            self, mock_use, mock_stub, mock_call):
        # DatabaseUnavailable is not a grpc.RpcError, so it always
        # escapes the wrapper's except clause, strict or not.
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_instance, self.INST_UUID)

    @mock.patch('shakenfist.mariadb._get_engine')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_direct_strict_operational_error_raises(
            self, mock_use, mock_engine):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_instance, self.INST_UUID, strict=True)

    @mock.patch('shakenfist.mariadb._get_engine')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_direct_non_strict_operational_error_returns_none(
            self, mock_use, mock_engine):
        # Today's behaviour, kept for every other caller.
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        self.assertIsNone(mariadb.get_instance(self.INST_UUID))

    def test_the_grpc_path_does_not_take_strict(self):
        # strict has nothing to switch on over gRPC -- every failed
        # call raises, so a None is already a confirmed absence -- and
        # a parameter the body cannot read is an invitation to
        # "restore" the None return it used to guard.
        #
        # Deliberately not combined with the call-site test below: that
        # one has to mock _grpc_get_instance, and a MagicMock's
        # signature is (*args, **kwargs), so the assertion would pass
        # for any signature at all. Found by mutation, not by reading.
        self.assertNotIn(
            'strict',
            inspect.signature(mariadb._grpc_get_instance).parameters)

    @mock.patch('shakenfist.mariadb._grpc_get_instance', return_value=None)
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_strict_is_not_passed_to_the_grpc_path(
            self, mock_use, mock_grpc_get):
        # The direct path still takes it, because there it is the only
        # thing that separates an OperationalError from a miss.
        mariadb.get_instance(self.INST_UUID, strict=True)

        mock_grpc_get.assert_called_once_with(self.INST_UUID)

    @mock.patch('shakenfist.mariadb._direct_get_instance', return_value=None)
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_strict_is_still_passed_to_the_direct_path(
            self, mock_use, mock_direct_get):
        # The negative control for the test above: dropping strict from
        # both paths would pass it, and would silently give the cleaner
        # a miss for an OperationalError.
        mariadb.get_instance(self.INST_UUID, strict=True)

        mock_direct_get.assert_called_once_with(self.INST_UUID, strict=True)

    @mock.patch('shakenfist.mariadb._grpc_get_instance')
    @mock.patch('shakenfist.mariadb._object_cache_get')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_strict_skips_the_cache_read(
            self, mock_use, mock_cache_get, mock_grpc_get):
        # The object cache only ever holds hits (issue 3373's
        # get_instance docstring), so a strict caller that is about to
        # act on an absence must not be answered from it.
        mock_cache_get.return_value = mock.sentinel.cached_hit
        mock_grpc_get.return_value = None

        result = mariadb.get_instance(self.INST_UUID, strict=True)

        mock_cache_get.assert_not_called()
        self.assertIsNone(result)


class CountReferencesToServicerTestCase(base.ShakenFistTestCase):
    """A CountReply has nowhere to say "the count failed", and zero is
    what both blob reapers delete on, so the servicer must set a status
    rather than answer one. Until issue 5181 it caught every exception
    and answered CountReply(count=0) with an OK status, so a lock wait
    timeout on the gateway reached every node in the cluster as a
    genuine "nothing uses this blob"."""

    TARGET_UUID = uuid.uuid4()

    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())

    def _request(self, target_type=None):
        return database_pb2.CountReferencesToRequest(
            target_type=(ObjectType.BLOB.proto_id if target_type is None
                         else target_type),
            target_uuid=str(self.TARGET_UUID))

    @mock.patch('shakenfist.mariadb._get_object_references_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_a_failed_read_sets_unavailable(self, mock_engine, mock_table):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('lock wait timeout'))
        context = mock.MagicMock()

        self.servicer.CountReferencesTo(self._request(), context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.UNAVAILABLE)

    @mock.patch('shakenfist.mariadb._direct_count_references_to',
                side_effect=ValueError('a bug in the handler'))
    def test_an_unexpected_exception_sets_internal(self, mock_count):
        context = mock.MagicMock()

        self.servicer.CountReferencesTo(self._request(), context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)

    def test_an_undecodable_object_type_sets_invalid_argument(self):
        # A type this build cannot resolve is a caller bug, and answering
        # zero for it said "nothing references this object" about an
        # object the servicer could not even name.
        context = mock.MagicMock()

        self.servicer.CountReferencesTo(self._request(target_type=31337),
                                        context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.INVALID_ARGUMENT)

    @mock.patch('shakenfist.mariadb._direct_count_references_to',
                return_value=0)
    def test_a_genuine_zero_is_not_an_error(self, mock_count):
        # The negative control: a servicer which failed every count
        # would pass the tests above too.
        context = mock.MagicMock()

        reply = self.servicer.CountReferencesTo(self._request(), context)

        context.set_code.assert_not_called()
        self.assertEqual(0, reply.count)


class CountReferencesToDirectTestCase(base.ShakenFistTestCase):
    """The direct reader behind both the servicer and a direct-mode
    cluster. Its docstring used to end "or 0 on error"."""

    @mock.patch('shakenfist.mariadb._get_object_references_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_a_failed_count_raises(self, mock_engine, mock_table):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('lock wait timeout'))

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._direct_count_references_to,
            ObjectType.BLOB, str(uuid.uuid4()))


class GetInstanceServicerTestCase(base.ShakenFistTestCase):
    """The database daemon's GetInstance must answer a MariaDB error with
    an error status, not found=False. The client cannot tell an OK
    found=False from a genuine miss, so a strict lookup (the cleaner's,
    before it deletes an unknown domain and its disks) would otherwise
    read a database outage as "this instance does not exist".

    The status is UNAVAILABLE and not INTERNAL: this pinned INTERNAL
    until #5452, which is how 423 reads failed outright in a two minute
    outage instead of retrying a surviving gateway. Both are equally
    not-a-miss, which is all this case needs."""

    INST_UUID = uuid.uuid4()

    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())

    @mock.patch('shakenfist.mariadb._get_instances_table')
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_operational_error_is_unavailable_not_a_miss(
            self, mock_engine, mock_table):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('server has gone away'))
        context = mock.MagicMock()

        reply = self.servicer.GetInstance(
            database_pb2.GetInstanceRequest(uuid=str(self.INST_UUID)),
            context)

        context.set_code.assert_called_once_with(
            grpc.StatusCode.UNAVAILABLE)
        self.assertFalse(reply.found)

    @mock.patch('shakenfist.mariadb._direct_get_instance', return_value=None)
    def test_genuine_miss_is_not_an_error(self, mock_get):
        # The negative control: a servicer which failed every read would
        # pass the test above too.
        context = mock.MagicMock()

        reply = self.servicer.GetInstance(
            database_pb2.GetInstanceRequest(uuid=str(self.INST_UUID)),
            context)

        context.set_code.assert_not_called()
        self.assertFalse(reply.found)

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'servicer raised', grpc.StatusCode.INTERNAL))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_a_failed_reply_reaches_every_caller(
            self, mock_use, mock_stub, mock_call):
        # What the client makes of a failed reply: every caller sees it,
        # whether or not it asked to. DatabaseCallFailed is still the
        # right exception to drive this with -- it is what an INTERNAL
        # arrives as, it subclasses the DatabaseUnavailable an exhausted
        # UNAVAILABLE retry raises, and it is the narrower of the two, so
        # a wrapper which passed this would pass the looser case too.
        #
        # This asserted a None for the non-strict caller until issue
        # 5019. The None came from an `except grpc.RpcError` arm which
        # #4981 had already made unreachable for INTERNAL, so the
        # behaviour asserted here was the pre-#4981 one, and it is the
        # behaviour StrictInstanceLookupTestCase's
        # test_grpc_non_strict_non_retryable_error_also_raises says
        # must not happen -- a failed read reported as a missing
        # instance is #3373, whether or not the caller opted in.
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_instance, self.INST_UUID, strict=True)
        self.assertRaises(
            exceptions.DatabaseCallFailed,
            mariadb.get_instance, self.INST_UUID)


class QueuesWorkItemDatabaseUnavailableTestCase(base.ShakenFistTestCase):
    """Issue 3716: a database outage during the queue worker's operation
    lookup must leave the work item claimed for the stuck-row reaper to
    re-queue, not resolve (and so permanently discard) it."""

    OP_UUID = 'f34e9c4c-3b17-41ca-9bc1-2f5c23111412'

    def _make_job(self):
        with mock.patch('shakenfist.daemons.queues.workitem.daemon'):
            return queues_workitem.Job(
                'banana-user-facing', f'job-{self.OP_UUID}',
                {
                    'operation_type': 'node_net_op',
                    'operation_uuid': self.OP_UUID
                })

    def test_lookup_outage_abandons_work_item(self):
        job = self._make_job()
        with mock.patch(
            'shakenfist.daemons.queues.workitem.mariadb'
        ) as mock_mariadb, mock.patch(
            'shakenfist.daemons.queues.workitem.util_concurrency'
        ), mock.patch(
            'shakenfist.daemons.queues.workitem.get_object_class'
        ) as mock_goc:
            mock_goc.return_value.from_db.side_effect = \
                exceptions.DatabaseUnavailable('down')

            # Must not raise (the worker thread lives on), and must not
            # resolve the work item (the stuck-row reaper re-queues it).
            job.execute()
            mock_mariadb.resolve_work_item.assert_not_called()

    def test_missing_operation_still_resolves(self):
        # A lookup which authoritatively finds nothing is still a
        # discard: the operation was hard-deleted, not lost.
        job = self._make_job()
        with mock.patch(
            'shakenfist.daemons.queues.workitem.mariadb'
        ) as mock_mariadb, mock.patch(
            'shakenfist.daemons.queues.workitem.util_concurrency'
        ), mock.patch(
            'shakenfist.daemons.queues.workitem.get_object_class'
        ) as mock_goc:
            mock_goc.return_value.from_db.return_value = None

            job.execute()
            mock_mariadb.resolve_work_item.assert_called_once_with(
                'banana-user-facing', f'job-{self.OP_UUID}')

    def test_successful_execution_resolves(self):
        job = self._make_job()
        with mock.patch(
            'shakenfist.daemons.queues.workitem.mariadb'
        ) as mock_mariadb, mock.patch(
            'shakenfist.daemons.queues.workitem.util_concurrency'
        ), mock.patch.object(
            job, '_cluster_operation_execute'
        ):
            job.execute()
            mock_mariadb.resolve_work_item.assert_called_once_with(
                'banana-user-facing', f'job-{self.OP_UUID}')

    def test_resolve_outage_does_not_kill_the_worker(self):
        job = self._make_job()
        with mock.patch(
            'shakenfist.daemons.queues.workitem.mariadb'
        ) as mock_mariadb, mock.patch(
            'shakenfist.daemons.queues.workitem.util_concurrency'
        ), mock.patch.object(
            job, '_cluster_operation_execute'
        ):
            mock_mariadb.resolve_work_item.side_effect = \
                exceptions.DatabaseUnavailable('down')

            # The row stays claimed and the stuck-row reaper re-queues
            # it, exactly as for a worker crash.
            job.execute()


class ReferenceReadFailureTestCase(base.ShakenFistTestCase):
    """A failed reference read must survive as None all the way up.

    The cleaner's deletion test is an OR over two lists, and the node's
    own blob locations are the second one. Every layer of that read used
    to flatten failure to [], so the complement-set hazard of #3638 was
    reachable through it even after get_active_blob_uuids() was fixed.
    """

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'reply too large',
                    code=grpc.StatusCode.RESOURCE_EXHAUSTED))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_oversized_reply_is_a_failed_read(self, mock_stub, mock_call):
        # RESOURCE_EXHAUSTED is not retryable, so _grpc_call translates
        # it to DatabaseCallFailed rather than spending the retry
        # budget. This wrapper reports a failed read distinguishably --
        # None, never [] -- so it catches that too.
        self.assertIsNone(
            mariadb._grpc_get_references_from(ObjectType.NODE, 'sf-1'))

    @mock.patch('shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed(
                    'unimplemented', grpc.StatusCode.UNIMPLEMENTED))
    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_unimplemented_is_also_a_failed_read(self, mock_stub, mock_call):
        # The mixed-version code takes the same arm: an sf-database
        # which cannot answer this RPC has not told us the node holds no
        # blobs.
        self.assertIsNone(
            mariadb._grpc_get_references_from(ObjectType.NODE, 'sf-1'))

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_operational_error_is_a_failed_read(self, mock_engine):
        # The likelier failure: MariaDB itself errors while sf-database
        # is healthy. This is the path the servicer runs.
        mock_engine.return_value.connect.side_effect = OperationalError(
            'select', {}, Exception('lock wait timeout'))

        self.assertIsNone(
            mariadb._direct_get_references_from(ObjectType.NODE, 'sf-1'))

    @mock.patch('shakenfist.mariadb._get_references_from', return_value=None)
    def test_node_blob_uuids_raises(self, mock_refs):
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_node_blob_uuids, 'sf-1')

    @mock.patch('shakenfist.mariadb._get_references_from', return_value=[])
    def test_node_with_no_blobs_does_not_raise(self, mock_refs):
        # The negative control: an empty answer is a real answer.
        self.assertEqual([], mariadb.get_node_blob_uuids('sf-1'))

    @mock.patch('shakenfist.mariadb._get_references_from', return_value=None)
    def test_tolerant_accessor_still_collapses(self, mock_refs):
        # get_references_from() keeps collapsing deliberately, because
        # every one of its callers iterates the result. Pinning that
        # keeps the decision a decision rather than an oversight.
        self.assertEqual(
            [], mariadb.get_references_from(ObjectType.NODE, 'sf-1'))


class ObjectIteratorFailedReadTestCase(base.ShakenFistTestCase):
    """The iterators are the widest consumer of a failed list read.

    A tier-wide failure propagates out of them on purpose: catching it
    would turn a read that did not happen into an iteration that found
    nothing, which is the #3638 hazard rebuilt in every Blobs(),
    IPAMs() and AgentOperations() caller at once.
    """

    def _make_iterator(self):
        it = baseobject.DatabaseBackedObjectIterator()
        it.base_object = mock.MagicMock()
        it.base_object.object_type = ObjectType.BLOB
        it.base_object.ACTIVE_STATES = ['created']
        return it

    @mock.patch('shakenfist.baseobject.mariadb.get_objects_by_state',
                side_effect=exceptions.DatabaseUnavailable('down'))
    def test_tier_down_reaches_the_caller(self, mock_get):
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            list, self._make_iterator().get_iterator())

    @mock.patch('shakenfist.baseobject.mariadb.get_objects_by_state',
                return_value=None)
    def test_per_reply_failure_still_truncates(self, mock_get):
        # Pinned as a known gap rather than asserted as correct: the
        # None shape does collapse to an empty iteration here, which is
        # safe only while every iterator caller iterates the result
        # rather than complementing it. The gap is recorded in
        # PLAN-grpc-bounded-replies.md.
        self.assertEqual([], list(self._make_iterator().get_iterator()))

    @mock.patch('shakenfist.baseobject.mariadb.get_objects_by_state',
                return_value=[])
    def test_genuinely_empty_is_not_an_error(self, mock_get):
        # The negative control: an empty answer is a real answer, and
        # the propagation above is not simply "iterators always raise".
        self.assertEqual([], list(self._make_iterator().get_iterator()))


class MalformedReadRequestTestCase(base.ShakenFistTestCase):
    """An unresolvable object type is not a database outage.

    The servicers set INVALID_ARGUMENT for a proto_id they cannot
    resolve, and the wrappers fold every RpcError into the same
    failed-read return. That is fine for the return value -- a caller
    which could not read the list is stuck either way -- but it would
    otherwise send an operator looking for a database fault that does
    not exist, so the log line has to name it.
    """

    @mock.patch('shakenfist.mariadb.LOG')
    def test_invalid_argument_is_named_as_a_caller_bug(self, mock_log):
        mariadb._log_failed_read(
            'GetObjectsByState',
            FakeRpcError(grpc.StatusCode.INVALID_ARGUMENT),
            {'object_type': 'blob'})
        mock_log.with_fields.assert_called_with({'object_type': 'blob'})
        self.assertIn(
            'caller bug',
            mock_log.with_fields.return_value.error.call_args[0][0])

    @mock.patch('shakenfist.mariadb.LOG')
    def test_a_transient_failure_is_not(self, mock_log):
        mock_log.reset_mock()
        mariadb._log_failed_read(
            'GetObjectsByState',
            FakeRpcError(grpc.StatusCode.RESOURCE_EXHAUSTED),
            {'object_type': 'blob'})
        self.assertNotIn(
            'caller bug',
            mock_log.with_fields.return_value.error.call_args[0][0])
