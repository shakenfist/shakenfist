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


#: The wrappers whose None, [], False or 0 is read as an authoritative
#: answer by a caller which then acts on it, so a failed call must raise
#: rather than be absorbed. Each one's reason, with the issue number of
#: the outage that taught it, is in the "Wrappers whose absent answer is
#: authoritative" table in docs/developer_guide/database_internals.md.
#:
#: Issue 5019 deleted the `except grpc.RpcError` arm which used to carry
#: that reason beside the code, leaving each of these a bare
#: `_grpc_call()` indistinguishable from the two hundred wrappers whose
#: answer is not load bearing. The list exists so the distinction is
#: checked rather than remembered.
AUTHORITATIVE_ABSENCE = {
    # The auth path: None or [] reads as an empty key set and answers
    # 401 (issues 3522, 3836).
    '_grpc_get_namespace_attributes',
    '_grpc_get_namespace_key_by_name',
    '_grpc_find_namespace_keys',
    '_grpc_get_namespace_key_attributes',
    # The federated exchange: absence is a refusal to believe a token.
    '_grpc_get_trusted_issuer',
    '_grpc_get_trusted_issuer_by_name',
    '_grpc_get_all_trusted_issuers',
    '_grpc_get_trusted_issuer_attributes',
    '_grpc_get_mapping_rule',
    '_grpc_get_mapping_rule_by_name',
    '_grpc_get_mapping_rules_in_namespace',
    '_grpc_get_all_mapping_rules',
    '_grpc_find_mapping_rules',
    '_grpc_get_mapping_rule_attributes',
    # The rate limit on the one unauthenticated endpoint: 0 attempts
    # reads as "allow".
    '_grpc_record_federated_exchange',
    '_grpc_count_federated_attempt',
    # The queue workers discard a work item for an operation which
    # reads absent (issue 3716).
    '_grpc_get_cluster_operation',
    # Only success=False on an OK status is a UNIQUE collision.
    '_grpc_create_network_interface',
    # The work queue: success=False is a work item which was not
    # inserted, and zeros are an idle queue the maintain pass stops
    # deferring on (issue 5215).
    '_grpc_work_queue_enqueue',
    '_grpc_work_queue_length',
    # A claim which read absent would have the object layer conclude it
    # was deleted.
    '_grpc_get_namespace_claim',
    '_grpc_get_namespace_claims',
    '_grpc_get_namespace_claim_holds',
    '_grpc_get_consumable_claim_holds',
    '_grpc_get_displaced_claim_holds',
}


#: The sentence each of them carries, which is how a reader at the call
#: site finds the table. Asserted rather than trusted: a docstring
#: pointer nobody checks is one rewrite away from being wrong.
ABSENCE_MARKER = 'Absence is authoritative here'


#: What a clause outside any function is reported as. A module-level
#: try/except is not hypothetical bookkeeping: it is where an import
#: guard or a lazily built stub would go, and the first version of this
#: test walked only function bodies, so one would have been invisible to
#: it. A name no function can have, so it can never be allow-listed by
#: accident.
MODULE_SCOPE = '<module>'


def _clauses(path):
    """Every scope in path which catches grpc.RpcError.

    Keyed by the name of the nearest enclosing function, or
    MODULE_SCOPE for a clause at module level. Nearest rather than
    outermost: a handler inside a closure belongs to the closure, so
    allow-listing the function it is defined in does not silently
    excuse it.
    """
    with open(path) as f:
        return _clauses_in(f.read())


def _clauses_in(source):
    """The body of _clauses(), taking source rather than a path.

    Split out so the walker can be tested on code which is not in the
    tree -- a module-level clause, a closure -- rather than only on a
    tree which happens not to contain one.
    """
    tree = ast.parse(source)

    found = {}
    scope = [MODULE_SCOPE]

    def visit(node):
        pushed = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if pushed:
            scope.append(node.name)
        if isinstance(node, ast.Try):
            for handler in node.handlers:
                if handler.type is None:
                    continue
                if 'RpcError' in ast.unparse(handler.type):
                    found.setdefault(scope[-1], []).append(handler.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child)
        if pushed:
            scope.pop()

    visit(tree)
    return found


class ClauseWalkerTestCase(base.ShakenFistTestCase):
    """The walker's own coverage, on code which is not in the tree.

    The tests below are only as good as what _clauses() can see, and a
    walker which saw nothing would pass every one of them. These pin
    the two scopes a tree-shaped test cannot reach today.
    """

    def test_a_module_level_clause_is_seen(self):
        self.assertEqual(
            {MODULE_SCOPE: [3]},
            _clauses_in('try:\n'
                        '    pass\n'
                        'except grpc.RpcError:\n'
                        '    pass\n'))

    def test_a_clause_in_a_closure_is_attributed_to_the_closure(self):
        # Not to the function the closure is defined in, which is what
        # allow-listing an outer name would otherwise excuse.
        found = _clauses_in('def _grpc_call():\n'
                            '    def inner():\n'
                            '        try:\n'
                            '            pass\n'
                            '        except grpc.RpcError:\n'
                            '            pass\n')
        self.assertEqual({'inner': [5]}, found)

    def test_an_unrelated_handler_is_not_seen(self):
        # The negative control: a walker which reported every handler
        # would pass both tests above.
        self.assertEqual(
            {},
            _clauses_in('try:\n'
                        '    pass\n'
                        'except ValueError:\n'
                        '    pass\n'))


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


class AuthoritativeAbsenceTestCase(base.ShakenFistTestCase):
    """The wrappers a failed call must not be absorbed by.

    The clause which used to raise is gone, so what stops the next
    contributor writing `except exceptions.DatabaseCallFailed: return
    None` here is this test rather than a comment -- the exception type
    changed with issue 5019, so the `except grpc.RpcError` guard above
    would not see the new shape.
    """

    def setUp(self):
        super().setUp()
        self.path = os.path.join(
            os.path.dirname(os.path.abspath(shakenfist.__file__)),
            'mariadb.py')
        with open(self.path) as f:
            self.tree = ast.parse(f.read())
        self.functions = {
            node.name: node for node in ast.walk(self.tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def test_each_named_wrapper_still_exists(self):
        # The negative control. Every assertion below is vacuous for a
        # name which is not in the file, so a rename would otherwise
        # retire the guard silently.
        self.assertEqual(
            set(),
            AUTHORITATIVE_ABSENCE - set(self.functions))

    def test_none_of_them_absorbs_a_failed_call(self):
        # A return inside an except clause is the shape: it answers the
        # caller something the call did not establish. Raising,
        # re-raising or translating one exception into another is fine,
        # which is why this looks for a return rather than for a
        # handler.
        offenders = {}
        for name in sorted(AUTHORITATIVE_ABSENCE & set(self.functions)):
            node = self.functions[name]
            for sub in ast.walk(node):
                if not isinstance(sub, ast.ExceptHandler):
                    continue
                returns = [
                    stmt.lineno for stmt in ast.walk(sub)
                    if isinstance(stmt, ast.Return)]
                if returns:
                    offenders.setdefault(name, []).extend(returns)
        self.assertEqual(
            {}, offenders,
            'these wrappers answer their caller from an except clause, '
            'but their absent answer is authoritative -- see '
            'docs/developer_guide/database_internals.md: %s' % offenders)

    def test_each_of_them_points_at_the_reason(self):
        missing = []
        for name in sorted(AUTHORITATIVE_ABSENCE & set(self.functions)):
            doc = ast.get_docstring(self.functions[name]) or ''
            if ABSENCE_MARKER not in doc:
                missing.append(name)
        self.assertEqual([], missing)

    def test_the_marker_is_not_everywhere(self):
        # The negative control for the test above: a marker every
        # wrapper carried would prove nothing about these ones.
        carriers = {
            name for name, node in self.functions.items()
            if ABSENCE_MARKER in (ast.get_docstring(node) or '')}
        self.assertEqual(AUTHORITATIVE_ABSENCE, carriers)
