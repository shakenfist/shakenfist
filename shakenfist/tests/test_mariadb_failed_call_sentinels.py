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
from shakenfist import mariadb_hard_delete
from shakenfist.schema.object_state import State
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base


# The only functions entitled to handle a raw grpc.RpcError, per client
# wrapper module. Each is listed because it deliberately does not call
# through _grpc_call(): it drives the stub itself to observe its own wall
# time, to pet the watchdog around a long call, or to avoid _grpc_call's
# retries. _grpc_call is itself on the list because it is where the
# translation happens.
#
# mariadb_hard_delete.py is on the same footing as mariadb.py -- a client
# wrapper module over the same stub, whose own RpcError arm this sweep
# removed -- so it is checked here rather than left to grow one back.
RPC_ERROR_HANDLERS_ALLOWED = {
    'mariadb': {
        '_grpc_call',
        '_grpc_prune_events',
        '_grpc_get_object_events',
        '_grpc_delete_object_events',
    },
    'mariadb_hard_delete': set(),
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
        #
        # One assertion over both modules rather than a subTest each:
        # a subTest failure is reported without a test name that a
        # caller can read back, and this way a reader of the failure
        # sees every offending function in both modules at once.
        owners = {
            module.__name__.rsplit('.', 1)[-1]: _rpc_error_handler_owners(
                inspect.getsource(module))
            for module in (mariadb, mariadb_hard_delete)
        }
        self.assertEqual(RPC_ERROR_HANDLERS_ALLOWED, owners)

    def test_a_tuple_member_is_seen_whichever_order_it_is_written(self):
        # The reader's own coverage, because the pin above can only
        # prove a clean tree stays clean. `except (grpc.RpcError,
        # exceptions.DatabaseCallFailed)` is the same unreachable arm as
        # the bare clause -- the RpcError member cannot fire, and naming
        # it tells a reader a raw RpcError still arrives.
        #
        # This replaced a pair of substring assertions over the module
        # source, which only matched one member order each and so missed
        # the clause written the other way round.
        seen = {}
        for caught in ('(grpc.RpcError, exceptions.DatabaseCallFailed)',
                       '(exceptions.DatabaseCallFailed, grpc.RpcError)',
                       'grpc.RpcError'):
            seen[caught] = _rpc_error_handler_owners(
                'def _grpc_something():\n'
                '    try:\n'
                '        pass\n'
                f'    except {caught}:\n'
                '        return None\n')
        self.assertEqual(
            {caught: {'_grpc_something'} for caught in seen}, seen)

    def test_an_unrelated_handler_is_not_reported(self):
        # The negative control: a reader which answered "every function
        # with any except clause" would pass the test above and make the
        # allow-list meaningless.
        owners = _rpc_error_handler_owners(
            'def _grpc_something():\n'
            '    try:\n'
            '        pass\n'
            '    except exceptions.DatabaseCallFailed:\n'
            '        return None\n')
        self.assertEqual(set(), owners)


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
