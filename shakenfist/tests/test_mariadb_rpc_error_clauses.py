# Copyright 2026 Michael Still and contributors
#
# Nothing a server can answer leaves mariadb._grpc_call() as a
# grpc.RpcError: every status arrives as exceptions.DatabaseCallFailed,
# or as DatabaseUnavailable once retries are exhausted. So an `except
# grpc.RpcError` clause around a _grpc_call() cannot fire, and one which
# looks like a deliberate "log the error and return a sentinel" is a
# sentinel for a condition that never arrives -- the shape issue 5019
# removed from 226 of the 234 clauses this module had.
#
# This test stops them coming back. test_database_unavailable.py pins
# the property itself (nothing escapes _grpc_call as an RpcError); this
# pins that no wrapper is written as though it could.

import ast
import os

import shakenfist
from shakenfist.tests import base


#: The only functions entitled to catch grpc.RpcError, each because it
#: invokes a stub method directly rather than through _grpc_call(), for
#: a reason its own docstring gives. _grpc_call() is where the
#: translation happens.
ALLOWED = {
    '_grpc_call',
    '_grpc_prune_events',
    '_grpc_get_object_events',
    '_grpc_delete_object_events',
}


def _clauses(path):
    """Every function in path which catches grpc.RpcError."""
    with open(path) as f:
        tree = ast.parse(f.read())

    found = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Try):
                continue
            for handler in sub.handlers:
                if handler.type is None:
                    continue
                named = ast.unparse(handler.type)
                if 'RpcError' in named:
                    found.setdefault(node.name, []).append(handler.lineno)
    return found


class RpcErrorClauseTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.root = os.path.dirname(os.path.abspath(shakenfist.__file__))

    def test_only_the_direct_stub_callers_catch_rpc_error(self):
        found = _clauses(os.path.join(self.root, 'mariadb.py'))
        self.assertEqual(
            set(), set(found) - ALLOWED,
            'these functions catch grpc.RpcError but reach the database '
            'through _grpc_call(), which never raises one: %s' % {
                name: lines for name, lines in found.items()
                if name not in ALLOWED})

    def test_each_allowed_function_still_exists(self):
        # The negative control. Without it the test above would pass by
        # the allow-list going stale -- a renamed or deleted function
        # leaves an entry which excuses whatever later takes its name.
        found = _clauses(os.path.join(self.root, 'mariadb.py'))
        self.assertEqual(ALLOWED, set(found))

    def test_no_other_module_catches_rpc_error_from_a_wrapper(self):
        # The wrappers' callers are in the same position: mariadb.py is
        # the only module which talks to a stub, so everything else sees
        # DatabaseCallFailed or DatabaseUnavailable.
        offenders = {}
        for dirpath, dirnames, filenames in os.walk(self.root):
            if 'tests' in dirpath.split(os.sep) or 'protos' in dirpath:
                continue
            for name in filenames:
                if not name.endswith('.py') or name == 'mariadb.py':
                    continue
                path = os.path.join(dirpath, name)
                found = _clauses(path)
                if found:
                    offenders[os.path.relpath(path, self.root)] = found
        self.assertEqual({}, offenders)
