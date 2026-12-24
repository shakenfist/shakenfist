# Copyright 2026 Michael Still and contributors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Every transaction in mariadb.py is accounted for by name.

A guarded UPDATE has to be its transaction's first statement. From
MariaDB 11.6.2 ``innodb_snapshot_isolation`` defaults ON, so a
transaction whose read view was opened by a plain SELECT aborts with
ER_CHECKREAD rather than blocking and re-evaluating its WHERE against
the rows as committed -- which is 46 of 50 concurrent admissions
exhausting their retry budget and 500ing an instance create, measured
rather than predicted (see standards.md, "A guarded UPDATE must be the
transaction's first statement").

The invariant is well covered where somebody thought to cover it: five
admission and release shapes, the three claim CRUD transactions and the
two hold transactions all assert the first statement on the
transactional connection. All of that coverage is opt-in, though, and
the convention itself lives in comments -- so a transaction added
tomorrow has no ordering assertion unless its author happens to know to
write one, and nothing fails if they do not. The defect class is
invisible on a pull request as well as in review: the live MariaDB suite
is where ER_CHECKREAD actually binds and it only runs in the merge
queue.

So this is a census rather than a behavioural test. It lists every
``engine.begin()`` block in mariadb.py and what keeps its ordering
correct, and fails when the file and the list disagree. A new
transaction therefore has to be classified before it can merge: either
it opens with a guarded UPDATE and a named test says so -- which this
also checks still exists, so the census cannot name a test somebody
deleted -- or it carries no guarded UPDATE at all and the entry says
why.

A census is a weaker check than deriving the answer from the source, and
deliberately so: the real transactions build their statements in nested
helpers called in an order no static walk can see (the admission's
``_claim_node()`` is defined above the cluster drawdown it runs after),
so a static "first statement" is a different claim from the one the
invariant makes. What this fails on is the omission, which is the way
the invariant has actually been broken.
"""

import ast
import os

from shakenfist.tests import base


TESTS = os.path.dirname(os.path.abspath(__file__))
MARIADB_PATH = os.path.join(os.path.dirname(TESTS), 'mariadb.py')

# A transaction which opens with a guarded UPDATE, and the test that
# pins it: (module, class, method). Each is checked to exist.
PINNED = {
    '_direct_admit_instance_placement._admit': (
        'test_mariadb_capacity_admission.py',
        'SnapshotIsolationInvariantTestCase',
        'test_an_unclaimed_admission_opens_with_the_cluster_update'),
    '_direct_release_instance_placement._release': (
        'test_mariadb_capacity_admission.py',
        'SnapshotIsolationInvariantTestCase',
        'test_a_release_opens_with_the_floored_namespace_decrement'),
    '_direct_create_namespace_claim._create': (
        'test_mariadb_capacity_claims.py',
        'CreateNamespaceClaimTestCase',
        'test_the_transaction_opens_with_the_guarded_update'),
    '_direct_update_namespace_claim._attempt': (
        'test_mariadb_capacity_claims.py',
        'UpdateNamespaceClaimTestCase',
        'test_the_transaction_opens_with_the_guarded_update'),
    '_direct_delete_namespace_claim._attempt': (
        'test_mariadb_capacity_claims.py',
        'DeleteNamespaceClaimTestCase',
        'test_the_transaction_opens_with_the_guarded_update'),
    '_direct_book_claim_holds._book': (
        'test_mariadb_capacity_holds.py',
        'BookClaimHoldsTestCase',
        'test_nothing_reads_inside_the_transaction_before_the_guard'),
    '_direct_release_claim_holds._attempt': (
        'test_mariadb_capacity_holds.py',
        'ReleaseClaimHoldsTestCase',
        'test_nothing_reads_inside_the_transaction_before_the_guard'),
    # This one has a second ordering rule on top of the invariant: every
    # plain read must also come after the container's locking read,
    # because the first plain SELECT is what pins the consistent-read
    # snapshot the capacity guard is evaluated against. The live
    # counterpart demonstrates what a read hoisted above that lock costs.
    '_direct_complete_blob_extraction._commit': (
        'test_mariadb_blob_entries_commit.py',
        'BlobEntryCommitTransactionTestCase',
        'test_the_transaction_opens_with_the_guarded_update'),
}

# A transaction with no guarded UPDATE in it, and why it has none. The
# invariant is about a write whose WHERE is the guard: a transaction
# which never re-evaluates one has no ordering to get wrong. The count
# is the number of engine.begin() blocks in that function, because the
# schema helpers open one per step.
UNGUARDED = {
    '_add_missing_node_metrics_columns': (
        1, 'DDL: ALTER TABLE ADD COLUMN, which commits implicitly and '
           'guards nothing'),
    '_add_missing_scheduler_node_capacity_columns': (
        1, 'DDL, as above'),
    '_add_missing_namespace_claims_columns': (
        1, 'DDL, as above'),
    '_ensure_cluster_locks_schema': (
        2, 'DDL, as above: one block reads the column list and one alters'),
    '_ensure_trusted_issuer_attributes_schema': (
        2, 'DDL, as above'),
    '_ensure_namespace_claim_holds_schema': (
        1, 'DDL, as above: the v1 -> v2 ALTER which adds displaced_from'),
    '_direct_record_event_batch': (
        1, 'INSERT IGNORE only, in one batch; no statement has a guard '
           'clause to re-evaluate'),
    '_direct_delete_orphaned_artifact_attributes': (
        1, 'a single DELETE whose NOT EXISTS is its whole predicate, with '
           'no earlier statement to open a read view'),
}


def _transactions(path):
    """Every ``engine.begin()`` block, keyed by its enclosing functions.

    The key is the dotted chain of function names around the block,
    which is what makes the admission's ``_admit`` closure
    distinguishable from the release's ``_release``.
    """
    with open(path) as f:
        tree = ast.parse(f.read())

    found = {}
    stack = []

    def walk(node):
        pushed = False
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            stack.append(node.name)
            pushed = True
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                context = item.context_expr
                if (isinstance(context, ast.Call)
                        and isinstance(context.func, ast.Attribute)
                        and context.func.attr == 'begin'
                        and isinstance(context.func.value, ast.Name)
                        and context.func.value.id == 'engine'):
                    key = '.'.join(stack)
                    found.setdefault(key, []).append(node.lineno)
        for child in ast.iter_child_nodes(node):
            walk(child)
        if pushed:
            stack.pop()

    walk(tree)
    return found


def _test_methods(path, class_name):
    """The method names defined on a class, read without importing it."""
    with open(path) as f:
        tree = ast.parse(f.read())

    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return {child.name for child in node.body
                    if isinstance(child, (ast.FunctionDef,
                                          ast.AsyncFunctionDef))}
    return None


class TransactionCensusTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.transactions = _transactions(MARIADB_PATH)

    def test_the_walk_finds_the_transactions(self):
        # A floor, so a walk broken into finding nothing fails here
        # rather than passing every other test in this file vacuously.
        # Well below the sixteen blocks the file held when this was
        # written: its job is to catch zero, not to track the count.
        self.assertGreater(
            sum(len(lines) for lines in self.transactions.values()), 10)

    def test_every_transaction_is_classified(self):
        unclassified = sorted(
            '%s (line %d)' % (key, line)
            for key, lines in self.transactions.items()
            for line in lines
            if key not in PINNED and key not in UNGUARDED)
        self.assertEqual(
            [], unclassified,
            'a new engine.begin() transaction in mariadb.py is not in this '
            'census. If it opens with a guarded UPDATE, assert that and add '
            'it to PINNED naming the test; if it carries no guarded UPDATE, '
            'add it to UNGUARDED saying why. See the module docstring, and '
            'standards.md on ER_CHECKREAD. Unclassified: %s' % unclassified)

    def test_the_census_names_no_transaction_that_is_gone(self):
        # The other direction: an entry for a function which no longer
        # opens a transaction is a census which has stopped describing
        # the file, and would hide the next addition behind a stale row.
        self.assertEqual(
            [], sorted((set(PINNED) | set(UNGUARDED))
                       - set(self.transactions)))

    def test_each_unguarded_entry_counts_its_blocks(self):
        # The count is in the census so that a second transaction added
        # to a schema helper is an addition this test sees, rather than
        # one the existing entry silently covers.
        for key, (count, _reason) in UNGUARDED.items():
            self.assertEqual(count, len(self.transactions.get(key, [])), key)

    def test_each_unguarded_entry_gives_a_reason(self):
        for key, (_count, reason) in UNGUARDED.items():
            self.assertTrue(reason.strip(), key)

    def test_every_pinned_transaction_names_a_test_that_exists(self):
        for key, (module, class_name, method) in PINNED.items():
            path = os.path.join(TESTS, module)
            self.assertTrue(os.path.exists(path), '%s: %s' % (key, path))
            methods = _test_methods(path, class_name)
            self.assertIsNotNone(
                methods, '%s: %s has no %s' % (key, module, class_name))
            self.assertIn(method, methods, '%s: %s.%s' % (key, class_name,
                                                          method))
