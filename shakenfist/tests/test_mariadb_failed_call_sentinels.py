# Copyright 2026 Michael Still and contributors

"""A failed gRPC call cannot read as data in a mariadb.py wrapper (issue 5019).

Since issue 3373's work, ``_grpc_call`` raises DatabaseCallFailed for a
non-retryable status and DatabaseUnavailable once retries are exhausted.
Neither is a ``grpc.RpcError``, so the two hundred ``except
grpc.RpcError`` clauses in ``mariadb.py`` could only ever see
UNIMPLEMENTED -- while still reading, to anyone looking at them, like a
deliberate "log this failure and return a sentinel".

They are gone. UNIMPLEMENTED now travels as a DatabaseCallFailed too,
carrying its status code for the handful of wrappers which have a real
mixed-version fallback and test for it. This file holds the invariant
that keeps it that way, and the surviving fallbacks' behaviour.
"""

import ast
import inspect
from unittest import mock

import grpc

from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.object_state import State
from shakenfist.tests import base


# The only functions in mariadb.py entitled to handle a raw
# grpc.RpcError, each because it deliberately does not call through
# _grpc_call(): it drives the stub itself to observe its own wall time,
# to pet the watchdog around a long call, or to avoid _grpc_call's
# retries. _grpc_call is itself on the list because it is where the
# translation happens.
RPC_ERROR_HANDLERS_ALLOWED = {
    '_grpc_call',
    '_grpc_prune_events',
    '_grpc_get_object_events',
    '_grpc_delete_object_events',
}


def _rpc_error_handler_owners(source):
    """Name every function holding an `except grpc.RpcError` clause."""
    tree = ast.parse(source)
    owners = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for sub in ast.walk(node):
            if not isinstance(sub, ast.ExceptHandler) or not sub.type:
                continue
            caught = ast.unparse(sub.type)
            if 'grpc.RpcError' not in caught:
                continue
            # Attribute the clause to the innermost enclosing function.
            inner = [
                f for f in ast.walk(node)
                if isinstance(f, ast.FunctionDef) and f is not node
                and f.lineno <= sub.lineno <= (f.end_lineno or f.lineno)
            ]
            if not inner:
                owners.add(node.name)
    return owners


class RpcErrorIsNotHandledByWrappersTestCase(base.ShakenFistTestCase):
    def test_only_the_deliberate_bypasses_handle_an_rpc_error(self):
        # The guard on the sweep. A new wrapper which catches
        # grpc.RpcError is either dead code -- _grpc_call raises
        # DatabaseCallFailed for every status now -- or a direct stub
        # call which belongs on the list above with a reason.
        owners = _rpc_error_handler_owners(
            inspect.getsource(mariadb))
        self.assertEqual(RPC_ERROR_HANDLERS_ALLOWED, owners)

    def test_no_wrapper_catches_rpc_error_in_a_tuple(self):
        # The same clause written as `except (grpc.RpcError,
        # DatabaseCallFailed)`: the RpcError member is unreachable, and
        # naming it tells a reader that a raw RpcError still arrives.
        source = inspect.getsource(mariadb)
        self.assertNotIn('grpc.RpcError, exceptions.', source)
        self.assertNotIn('exceptions.DatabaseUnavailable, grpc.RpcError',
                         source)


class SweptWrappersPropagateTestCase(base.ShakenFistTestCase):
    """A wrapper whose sentinel arm was deleted now propagates."""

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_a_failed_write_is_not_reported_as_a_refusal(self, mock_stub):
        # _grpc_set_state returned False on a failed call, which is the
        # same False it returns when the write was refused.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'boom', code=grpc.StatusCode.INTERNAL)):
            self.assertRaises(
                exceptions.DatabaseCallFailed,
                mariadb._grpc_set_state,
                ObjectType.BLOB, 'a-uuid', State(value='created',
                                                 update_time=0.0))

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_unimplemented_is_not_reported_as_a_refusal(self, mock_stub):
        # The status the deleted clauses could actually see. An
        # sf-database which does not implement SetObjectState has not
        # refused the write.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'old', code=grpc.StatusCode.UNIMPLEMENTED)):
            self.assertRaises(
                exceptions.DatabaseCallFailed,
                mariadb._grpc_set_state,
                ObjectType.BLOB, 'a-uuid', State(value='created',
                                                 update_time=0.0))


class SurvivingFallbacksTestCase(base.ShakenFistTestCase):
    """The five wrappers which do have a mixed-version fallback."""

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_restart_claims_absorbs_unimplemented_only(self, mock_stub):
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'old', code=grpc.StatusCode.UNIMPLEMENTED)):
            self.assertFalse(
                mariadb._grpc_work_queue_restart_claims_by('any-net', 'w1'))

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_restart_claims_raises_on_a_real_failure(self, mock_stub):
        # False here would read as "there were no claims to clear".
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'boom', code=grpc.StatusCode.INTERNAL)):
            self.assertRaises(
                exceptions.DatabaseCallFailed,
                mariadb._grpc_work_queue_restart_claims_by, 'any-net', 'w1')

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_list_unclaimed_absorbs_unimplemented_only(self, mock_stub):
        # None, not an empty page: an empty page would make the caller
        # publish the reassuring zero this sweep exists to avoid.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'old', code=grpc.StatusCode.UNIMPLEMENTED)):
            self.assertIsNone(
                mariadb._grpc_work_queue_list_unclaimed(30.0, 100))

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_list_unclaimed_reports_any_failure_as_a_failed_read(
            self, mock_stub):
        # This wrapper is the exception that proves the rule: None is
        # not a sentinel here, it is the failed-read answer its caller
        # reads, distinct from the empty page it must never invent. So
        # both arms answer None -- they differ only in what they log.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'boom', code=grpc.StatusCode.RESOURCE_EXHAUSTED)):
            self.assertIsNone(
                mariadb._grpc_work_queue_list_unclaimed(30.0, 100))

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_find_coalescible_reports_coalescing_unavailable(self, mock_stub):
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'old', code=grpc.StatusCode.UNIMPLEMENTED)):
            self.assertRaises(
                exceptions.CoalescingUnavailable,
                mariadb._grpc_find_existing_coalescible_op,
                'net_op', [('network_uuid', 'n')], 'task')

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_find_coalescible_raises_a_real_failure(self, mock_stub):
        # Not CoalescingUnavailable: the caller treats that as "this
        # cluster cannot coalesce" and inserts, which is the wrong
        # answer to a transport failure.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'boom', code=grpc.StatusCode.INTERNAL)):
            self.assertRaises(
                exceptions.DatabaseCallFailed,
                mariadb._grpc_find_existing_coalescible_op,
                'net_op', [('network_uuid', 'n')], 'task')

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_fold_reports_coalescing_unavailable(self, mock_stub):
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'old', code=grpc.StatusCode.UNIMPLEMENTED)):
            self.assertRaises(
                exceptions.CoalescingUnavailable,
                mariadb._grpc_fold_coalescible_siblings,
                'net_op', [('network_uuid', 'n')], ['task'], 'op-uuid')

    @mock.patch('shakenfist.mariadb._get_database_stub')
    def test_claim_siblings_reports_coalescing_unavailable(self, mock_stub):
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'old', code=grpc.StatusCode.UNIMPLEMENTED)):
            self.assertRaises(
                exceptions.CoalescingUnavailable,
                mariadb._grpc_claim_coalescible_siblings,
                'net_op', [('network_uuid', 'n')], ['task'], 'op-uuid')
