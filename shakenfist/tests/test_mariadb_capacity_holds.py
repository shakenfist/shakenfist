# Copyright 2026 Michael Still and contributors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Tests for the shape hold booking primitive.

Covers the SQL layer of _direct_book_claim_holds(), the hold read, the
claim-side sum invariant where the claim create also asserts it, the
gRPC wrappers and the NamespaceClaim method that chooses the nodes --
against mocked engines in the same style as
test_mariadb_capacity_admission.py: statement shapes are verified by
compiling what was executed, not by running it.

The two statements that end a consumption -- a held instance's delete
returning its booking to unconsumed, and a move carrying one to the
node its instance is arriving on -- are driven through the placement
router from test_mariadb_capacity_admission.py, because the fixtures
for those two transactions already live there.

Two things in here cannot be tested this way and are tested in
test_mariadb_capacity_holds_live.py instead: that the guards actually
bind against real rows, and that two concurrent bookings of one claim
cannot both pass the sum invariant. The second is entirely a property
of InnoDB re-evaluating a guarded UPDATE's WHERE -- including the
subquery in it -- against the rows as committed by whoever held the
lock first, and no mock can say anything about it.
"""

import json
import re
from types import SimpleNamespace
from unittest import mock
from uuid import UUID

import grpc
import sqlalchemy as sa
from sqlalchemy.exc import OperationalError

from shakenfist.daemons.database import main as database_main
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist import namespace_claim
from shakenfist.protos import database_pb2
from shakenfist import scheduler as scheduler_module
from shakenfist.tests import base
from shakenfist.tests import test_mariadb_capacity_admission as placement


MYSQL_DIALECT = sa.dialects.mysql.dialect()

# The verb and the table of a compiled statement, for the order
# assertions.
_SHAPE = re.compile(r'^(SELECT|UPDATE|DELETE FROM|INSERT INTO) ([a-z_]+)')

# The two halves of a held_* move, as the mysql dialect renders them.
_HELD_CREDIT = 'held_cpus=(scheduler_node_capacity.held_cpus + %s)'
_HELD_DEBIT = 'held_cpus=(scheduler_node_capacity.held_cpus - %s)'

CLAIM1 = UUID('cccccccc-cccc-cccc-cccc-cccccccccccc')
NODE1 = UUID('11111111-1111-1111-1111-111111111111')
NODE2 = UUID('22222222-2222-2222-2222-222222222222')
HOLD1 = UUID('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
INST1 = UUID('eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee')


def _compiled(stmt):
    """Compile an executed statement for shape assertions."""
    compiled = stmt.compile(dialect=MYSQL_DIALECT)
    return str(compiled).strip(), compiled.params


def _params(stmt):
    return stmt.compile(dialect=MYSQL_DIALECT).params


def _named_uuid_count(stmt):
    """How many uuids does an IN list actually name?

    The list binds as one expanding parameter, so this is its length --
    what a real database would report as the rowcount for rows which all
    still exist.
    """
    for value in _params(stmt).values():
        if isinstance(value, (list, tuple)):
            return len(value)
    return 0


def _statement_shapes(texts):
    """Each statement as its verb and the table it touches.

    Enough to assert the canonical write order without pinning the
    columns a statement happens to project, which is what the
    shape-specific tests are for.
    """
    shapes = []
    for text in texts:
        match = _SHAPE.match(' '.join(text.split()))
        shapes.append(f'{match.group(1)} {match.group(2)}' if match else text)
    return shapes


def _claim_row(uuid=CLAIM1, namespace='ci-1', limit_cpus=16,
               limit_memory_mb=16384, limit_disk_gb=200, used_cpus=4,
               used_memory_mb=4096, used_disk_gb=40, state='active'):
    """A row in the shape _claim_select() projects."""
    return SimpleNamespace(
        uuid=uuid, namespace=namespace, limit_cpus=limit_cpus,
        limit_memory_mb=limit_memory_mb, limit_disk_gb=limit_disk_gb,
        used_cpus=used_cpus, used_memory_mb=used_memory_mb,
        used_disk_gb=used_disk_gb, peak_used_cpus=used_cpus,
        peak_used_memory_mb=used_memory_mb, peak_used_disk_gb=used_disk_gb,
        state=state, expires_at=1800000000.0, updated_at=1799990000.0)


def _capacity_row(node_uuid=NODE1, limit_cpus=16, limit_memory_mb=16384,
                  limit_disk_gb=200, used_cpus=2, used_memory_mb=2048,
                  used_disk_gb=20, held_cpus=4, held_memory_mb=4096,
                  held_disk_gb=40):
    return SimpleNamespace(
        node_uuid=node_uuid, limit_cpus=limit_cpus,
        limit_memory_mb=limit_memory_mb, limit_disk_gb=limit_disk_gb,
        used_cpus=used_cpus, used_memory_mb=used_memory_mb,
        used_disk_gb=used_disk_gb, expected_demand=0.0,
        held_cpus=held_cpus, held_memory_mb=held_memory_mb,
        held_disk_gb=held_disk_gb, updated_at=None)


def _hold_row(uuid=HOLD1, claim_uuid=CLAIM1, node_uuid=NODE1,
              instance_uuid=None, cpus=4, memory_mb=4096, disk_gb=40,
              displaced_from=None):
    """A row in the shape _hold_select() projects."""
    return SimpleNamespace(
        uuid=uuid, claim_uuid=claim_uuid, namespace='ci-1', cpus=cpus,
        memory_mb=memory_mb, disk_gb=disk_gb, node_uuid=node_uuid,
        displaced_from=displaced_from, instance_uuid=instance_uuid,
        created_at=1799000000.0, updated_at=1799000000.0)


def _hold_sums(cpus=4, memory_mb=4096, disk_gb=40):
    """The row the claim-stage denial detail's aggregate read returns."""
    return SimpleNamespace(cpus=cpus, memory_mb=memory_mb, disk_gb=disk_gb)


def _instance_row(uuid=INST1, cpus=2, memory_mb=2048, disk_gb=20):
    """A row in the shape the consuming-allocation read projects.

    ``disk_spec`` is JSON text rather than a list, which is what the
    LONGTEXT column it lives in really hands back: the sum has to decode
    it before it can add anything up.
    """
    return SimpleNamespace(uuid=uuid, cpus=cpus, memory=memory_mb,
                           disk_spec=json.dumps([{'size': disk_gb}]))


class _HoldRouter:
    """Routes a mocked connection's execute() to canned rows and rowcounts.

    A booking probes the claim on its own connection and then issues a
    fixed sequence of guarded writes inside a transaction, so statements
    are recorded separately per connection kind. That is what lets the
    tests assert the ER_CHECKREAD invariant directly: nothing inside the
    transaction may read before the first guarded UPDATE.
    """

    def __init__(self, claim=_claim_row(), node_row=_capacity_row(),
                 hold_rows=None, hold_sums=None, cluster_row=None,
                 rowcounts=None, instance_rows=None):
        self.claim = claim
        self.node_row = node_row
        # The consuming instances a release's residue arithmetic reads.
        # None is not the same as []: a router given no rows answers
        # that read with nothing, which is a set of holds whose
        # instances have all gone.
        self.instance_rows = instance_rows or []
        # Only the claim create reaches cluster_capacity; a booking
        # never touches it, and a router given no row says so.
        self.cluster_row = cluster_row
        self.hold_rows = hold_rows
        self.hold_sums = hold_sums if hold_sums is not None else _hold_sums()
        self.context = 'autocommit'
        self.transactional = []
        self.autocommit = []
        self.rowcounts = {
            'claim_update': 1,
            'node_update': 1,
            'hold_insert': 1,
            'cluster_update': 1,
            # None means "however many uuids the DELETE actually
            # names", which is what a real database reports for rows
            # that all still exist. A test about a row that vanished
            # underneath a release overrides it with a number.
            'hold_delete': None,
            'node_clamp': 1,
        }
        self.rowcounts.update(rowcounts or {})
        self.executed = []

    def _result(self, rows=None, rowcount=0):
        result = mock.MagicMock()
        result.fetchall.return_value = rows or []
        result.first.return_value = rows[0] if rows else None
        result.rowcount = rowcount
        return result

    def on(self, context):
        """A connection execute() side effect tagged with its context."""
        def _execute(stmt, *args, **kwargs):
            self.context = context
            return self(stmt, *args, **kwargs)
        return _execute

    def __call__(self, stmt, *args, **kwargs):
        text, _ = _compiled(stmt)
        self.executed.append((text, stmt))
        if self.context == 'transaction':
            self.transactional.append(text)
        else:
            self.autocommit.append(text)

        if text.startswith('SELECT'):
            # The consuming-allocation read, told apart by the one
            # column nothing else here projects.
            if 'instances.disk_spec' in text:
                return self._result(rows=self.instance_rows)
            if 'FROM namespace_claim_holds' in text:
                # The denial detail's aggregate read has no uuid column
                # to project, which is what tells it from a row read.
                if 'sum(' in text:
                    return self._result(
                        rows=[self.hold_sums] if self.hold_sums else [])
                rows = (self.hold_rows if self.hold_rows is not None
                        else [_hold_row()])
                return self._result(rows=rows)
            if 'FROM namespace_claims' in text:
                return self._result(rows=[self.claim] if self.claim else [])
            if 'FROM scheduler_node_capacity' in text:
                if self.node_row is None:
                    return self._result()
                return self._result(rows=[self.node_row])
            if 'FROM cluster_capacity' in text:
                if self.cluster_row is None:
                    return self._result()
                return self._result(rows=[self.cluster_row])
            return self._result()

        if text.startswith('UPDATE cluster_capacity'):
            return self._result(rowcount=self.rowcounts['cluster_update'])
        if text.startswith('UPDATE namespace_claims'):
            return self._result(rowcount=self.rowcounts['claim_update'])
        if text.startswith('UPDATE scheduler_node_capacity'):
            # The floored form, which only runs when the guarded one
            # matched nothing, is told apart by its GREATEST rather than
            # by a counter of its own: the two are the same statement
            # prefix against the same row.
            if 'greatest(' in text:
                return self._result(rowcount=self.rowcounts['node_clamp'])
            return self._result(rowcount=self.rowcounts['node_update'])
        if text.startswith('INSERT INTO namespace_claim_holds'):
            return self._result(rowcount=self.rowcounts['hold_insert'])
        if text.startswith('DELETE FROM namespace_claim_holds'):
            rowcount = self.rowcounts['hold_delete']
            if rowcount is None:
                rowcount = _named_uuid_count(stmt)
            return self._result(rowcount=rowcount)
        if text.startswith('DELETE FROM namespace_claims'):
            return self._result(rowcount=self.rowcounts['claim_update'])
        return self._result()

    def statements(self, prefix):
        return [text for text, _ in self.executed if text.startswith(prefix)]

    def of(self, prefix):
        """Every executed statement object whose text starts with prefix."""
        return [stmt for text, stmt in self.executed
                if text.startswith(prefix)]


class _HoldMixin:
    """Runs a booking against a routed mock engine."""

    def _run(self, router, **kwargs):
        engine = mock.MagicMock()
        transaction = mock.MagicMock()
        transaction.execute.side_effect = router.on('transaction')
        autocommit = mock.MagicMock()
        autocommit.execute.side_effect = router.on('autocommit')
        engine.begin.return_value.__enter__.return_value = transaction
        engine.connect.return_value.__enter__.return_value = autocommit
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            return self._call(**kwargs)


class HoldSumGuardTestCase(base.ShakenFistTestCase):
    """The one rendering of the claim-side invariant."""

    def _where(self, requested=0):
        stmt = sa.update(mariadb._get_namespace_claims_table()).where(
            mariadb._claim_hold_sum_guard('cpus', CLAIM1, requested)).values(
                updated_at=sa.func.now())
        text, _ = _compiled(stmt)
        return ' '.join(text.split('WHERE', 1)[1].split())

    def test_the_sum_rides_inside_the_statement_as_a_subquery(self):
        # The whole point: a SELECT SUM(...) in front of the guarded
        # UPDATE re-introduces ER_CHECKREAD under
        # innodb_snapshot_isolation, and a subquery inside the DML does
        # not. The form is the defence, so the form is asserted.
        where = self._where()
        self.assertIn('(SELECT sum(namespace_claim_holds.cpus)', where)
        self.assertIn('FROM namespace_claim_holds', where)
        self.assertIn('WHERE namespace_claim_holds.claim_uuid = %s', where)
        self.assertIn('namespace_claims.limit_cpus >=', where)

    def test_the_empty_sum_is_coalesced_to_zero(self):
        # Load bearing rather than defensive: SUM over no rows is NULL
        # and x >= NULL is not true, so without this the first booking
        # against a claim, and every claim create, fails its own guard.
        self.assertIn('coalesce((SELECT sum(namespace_claim_holds.cpus)',
                      self._where())

    def test_the_request_is_added_to_the_booked_sum(self):
        stmt = sa.update(mariadb._get_namespace_claims_table()).where(
            mariadb._claim_hold_sum_guard('cpus', CLAIM1, 7)).values(
                updated_at=sa.func.now())
        _, params = _compiled(stmt)
        self.assertIn(7, params.values())
        self.assertIn(') + %s', self._where(requested=7))

    def test_every_dimension_is_guarded_the_same_way(self):
        for dimension in mariadb.CAPACITY_DIMENSIONS:
            stmt = sa.update(mariadb._get_namespace_claims_table()).where(
                mariadb._claim_hold_sum_guard(dimension, CLAIM1)).values(
                    updated_at=sa.func.now())
            text, _ = _compiled(stmt)
            self.assertIn(
                f'coalesce((SELECT sum(namespace_claim_holds.{dimension})',
                ' '.join(text.split()))


class BookClaimHoldsTestCase(_HoldMixin, base.ShakenFistTestCase):
    """The guarded booking transaction."""

    def _call(self, **kwargs):
        args = {
            'claim_uuid': str(CLAIM1),
            'shapes': [{'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
                        'node_uuid': str(NODE1)}],
        }
        args.update(kwargs)
        return mariadb._direct_book_claim_holds(**args)

    def test_a_booking_writes_one_row_per_shape_and_charges_each_node(self):
        router = _HoldRouter()
        result = self._run(router, shapes=[
            {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
             'node_uuid': str(NODE1)},
            {'cpus': 2, 'memory_mb': 2048, 'disk_gb': 20,
             'node_uuid': str(NODE2)},
        ])

        self.assertTrue(result['booked'], result['error'])
        [insert] = router.of('INSERT INTO namespace_claim_holds')
        params = _params(insert)
        self.assertEqual(4, params['cpus_m0'])
        self.assertEqual(2, params['cpus_m1'])
        self.assertEqual(NODE1, params['node_uuid_m0'])
        self.assertEqual(NODE2, params['node_uuid_m1'])
        # Exactly the two nodes named, one statement each.
        charged = [_params(stmt)['node_uuid_1']
                   for stmt in router.of('UPDATE scheduler_node_capacity')]
        self.assertEqual([NODE1, NODE2], charged)

    def test_the_tables_are_taken_in_the_canonical_order(self):
        # cluster_capacity is not touched -- a hold lives inside its
        # claim's limits, which are already inside claimed_*, so there
        # is no cluster-side counter to move -- and the hold rows go
        # last, after the claim and the node they are booked against.
        router = _HoldRouter()
        self.assertTrue(self._run(router)['booked'])
        self.assertEqual([], router.statements('UPDATE cluster_capacity'))
        order = [text.split(' ')[0] + ' ' + text.split(' ')[1] + ' '
                 + text.split(' ')[2]
                 for text in router.transactional]
        self.assertEqual('UPDATE namespace_claims SET', order[0])
        self.assertTrue(order[1].startswith('UPDATE scheduler_node_capacity'))
        self.assertTrue(order[2].startswith('INSERT INTO'))
        self.assertIn('namespace_claim_holds', router.transactional[2])

    def test_nothing_reads_inside_the_transaction_before_the_guard(self):
        # The ER_CHECKREAD invariant, asserted rather than commented:
        # the first statement on the transactional connection has to be
        # the guarded UPDATE, and the claim's hold sum rides inside it.
        router = _HoldRouter()
        self.assertTrue(self._run(router)['booked'])
        self.assertTrue(router.transactional[0].startswith(
            'UPDATE namespace_claims'))
        self.assertIn('coalesce((SELECT sum(namespace_claim_holds.cpus)',
                      ' '.join(router.transactional[0].split()))
        reads_before = [text for text in router.transactional[:1]
                        if text.startswith('SELECT')]
        self.assertEqual([], reads_before)

    def test_the_claim_probe_runs_outside_the_transaction(self):
        router = _HoldRouter()
        self.assertTrue(self._run(router)['booked'])
        self.assertTrue(any(text.startswith('SELECT')
                            and 'FROM namespace_claims' in text
                            for text in router.autocommit))

    def test_the_claim_statement_tests_but_does_not_charge_the_claim(self):
        # Held room is not counted on the claim row: used_* there is
        # instance usage, and a second copy of the booking on the claim
        # would be a ledger that agrees with the hold rows only until
        # the next write.
        router = _HoldRouter()
        self.assertTrue(self._run(router)['booked'])
        [update] = router.of('UPDATE namespace_claims')
        text, _ = _compiled(update)
        sets = text.split('SET', 1)[1].split('WHERE', 1)[0]
        self.assertNotIn('used_', sets)
        self.assertNotIn('held_', sets)
        self.assertIn('updated_at=now()', ' '.join(sets.split()))

    def test_the_node_guard_tests_used_plus_held_plus_request(self):
        router = _HoldRouter()
        self.assertTrue(self._run(router)['booked'])
        [update] = router.of('UPDATE scheduler_node_capacity')
        text, _ = _compiled(update)
        where = ' '.join(text.split('WHERE', 1)[1].split())
        for dimension in mariadb.CAPACITY_DIMENSIONS:
            self.assertIn(
                f'scheduler_node_capacity.used_{dimension} + '
                f'scheduler_node_capacity.held_{dimension} + %s <= '
                f'scheduler_node_capacity.limit_{dimension}', where)

    def test_the_node_statement_moves_held_and_nothing_else(self):
        router = _HoldRouter()
        self.assertTrue(self._run(router)['booked'])
        [update] = router.of('UPDATE scheduler_node_capacity')
        text, _ = _compiled(update)
        sets = ' '.join(text.split('SET', 1)[1].split('WHERE', 1)[0].split())
        for dimension in mariadb.CAPACITY_DIMENSIONS:
            self.assertIn(
                f'held_{dimension}=(scheduler_node_capacity.'
                f'held_{dimension} + %s)', sets)
            self.assertNotIn(f'used_{dimension}=', sets)
        self.assertNotIn('expected_demand=', sets)

    def test_the_node_rows_are_taken_in_uuid_order(self):
        # Two statements against one table, so a fixed intra-table order
        # is what stops two bookings touching the same pair of nodes in
        # opposite orders from deadlocking instead of queueing. The
        # caller's order is deliberately not honoured here.
        router = _HoldRouter()
        self.assertTrue(self._run(router, shapes=[
            {'cpus': 1, 'memory_mb': 1, 'disk_gb': 1,
             'node_uuid': str(NODE2)},
            {'cpus': 1, 'memory_mb': 1, 'disk_gb': 1,
             'node_uuid': str(NODE1)},
        ])['booked'])
        charged = [_params(stmt)['node_uuid_1']
                   for stmt in router.of('UPDATE scheduler_node_capacity')]
        self.assertEqual([NODE1, NODE2], charged)

    def test_two_shapes_on_one_node_are_charged_together(self):
        # One guarded statement for the node, asking for the sum: a pair
        # that fits one at a time and not together has to be refused,
        # which it cannot be if each shape is tested on its own.
        router = _HoldRouter()
        self.assertTrue(self._run(router, shapes=[
            {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
             'node_uuid': str(NODE1)},
            {'cpus': 2, 'memory_mb': 2048, 'disk_gb': 20,
             'node_uuid': str(NODE1)},
        ])['booked'])
        [update] = router.of('UPDATE scheduler_node_capacity')
        params = _params(update)
        self.assertEqual(6, params['held_cpus_1'])
        self.assertEqual(6144, params['held_memory_mb_1'])
        self.assertEqual(60, params['held_disk_gb_1'])
        self.assertEqual(6, params['param_1'])
        # And still two hold rows: the holds are the ground truth and
        # two bookings of one shape are two holds.
        [insert] = router.of('INSERT INTO namespace_claim_holds')
        self.assertEqual(2, _params(insert)['cpus_m1'])

    def test_the_claim_guard_charges_the_whole_booking(self):
        router = _HoldRouter()
        self.assertTrue(self._run(router, shapes=[
            {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
             'node_uuid': str(NODE1)},
            {'cpus': 2, 'memory_mb': 2048, 'disk_gb': 20,
             'node_uuid': str(NODE2)},
        ])['booked'])
        [update] = router.of('UPDATE namespace_claims')
        self.assertIn(6, _params(update).values())
        self.assertIn(6144, _params(update).values())

    def test_the_hold_rows_start_unconsumed(self):
        router = _HoldRouter()
        self.assertTrue(self._run(router)['booked'])
        [insert] = router.of('INSERT INTO namespace_claim_holds')
        self.assertIsNone(_params(insert)['instance_uuid_m0'])

    def test_the_hold_rows_carry_the_claims_namespace(self):
        router = _HoldRouter(claim=_claim_row(namespace='ci-7'))
        self.assertTrue(self._run(router)['booked'])
        [insert] = router.of('INSERT INTO namespace_claim_holds')
        self.assertEqual('ci-7', _params(insert)['namespace_m0'])

    def test_the_timestamps_come_from_the_server(self):
        router = _HoldRouter()
        self.assertTrue(self._run(router)['booked'])
        [insert] = router.of('INSERT INTO namespace_claim_holds')
        text, _ = _compiled(insert)
        self.assertIn('now(6), now(6))', text)

    def test_the_timestamps_are_stamped_to_the_microsecond(self):
        # The hold columns are DATETIME(6), and a plain NOW() into one
        # stores whole seconds with six zeroes after them: the column
        # would look precise while the rows still ordered by second,
        # leaving a shrink's "most recently booked first" to the uuid
        # tie-break. The column type is only half the change; this
        # statement is the other half.
        router = _HoldRouter()
        self._run(router)
        [insert] = router.of('INSERT INTO namespace_claim_holds')
        text, _ = _compiled(insert)
        self.assertNotIn('now(),', text)
        # A literal rather than a bound parameter, because MariaDB will
        # not take the precision as one.
        self.assertNotIn('now(%s)', text)

    def test_the_claim_and_node_rows_keep_whole_second_stamps(self):
        # Only the hold rows are ordered against each other, so only
        # they pay for the precision: namespace_claims and
        # scheduler_node_capacity stay plain DATETIME with a plain
        # NOW(), and a booking must not start writing them a value
        # their columns would truncate anyway.
        router = _HoldRouter()
        self._run(router)
        for prefix in ('UPDATE namespace_claims',
                       'UPDATE scheduler_node_capacity'):
            [stmt] = router.of(prefix)
            text, _ = _compiled(stmt)
            self.assertIn('updated_at=now()', text, prefix)

    def test_a_refused_claim_guard_writes_nothing(self):
        # All or nothing: the node is never touched and no hold row is
        # written, because the whole transaction rolls back.
        router = _HoldRouter(rowcounts={'claim_update': 0})
        result = self._run(router)

        self.assertTrue(result['success'], result['error'])
        self.assertFalse(result['booked'])
        self.assertEqual('claim_capacity', result['refused_reason'])
        self.assertEqual([], result['holds'])
        self.assertEqual([], router.statements('UPDATE '
                                               'scheduler_node_capacity'))
        self.assertEqual([], router.statements('INSERT'))

    def test_a_refused_claim_guard_names_the_dimensions_that_failed(self):
        router = _HoldRouter(
            claim=_claim_row(limit_cpus=16),
            hold_sums=_hold_sums(cpus=14, memory_mb=1024, disk_gb=10),
            rowcounts={'claim_update': 0})
        result = self._run(router, shapes=[
            {'cpus': 4, 'memory_mb': 1024, 'disk_gb': 10,
             'node_uuid': str(NODE1)}])

        detail = {d['dimension']: d for d in result['dimensions']}
        self.assertEqual(16.0, detail['cpus']['limit'])
        self.assertEqual(14.0, detail['cpus']['used'])
        self.assertEqual(4.0, detail['cpus']['requested'])
        self.assertTrue(detail['cpus']['exceeded'])
        self.assertEqual(2.0, detail['cpus']['shortfall'])
        self.assertFalse(detail['memory_mb']['exceeded'])

    def test_a_refused_node_guard_writes_no_hold_row(self):
        router = _HoldRouter(rowcounts={'node_update': 0})
        result = self._run(router, shapes=[
            {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
             'node_uuid': str(NODE1)},
            {'cpus': 2, 'memory_mb': 2048, 'disk_gb': 20,
             'node_uuid': str(NODE2)},
        ])

        self.assertTrue(result['success'], result['error'])
        self.assertFalse(result['booked'])
        self.assertEqual('node_capacity', result['refused_reason'])
        self.assertEqual([], result['holds'])
        self.assertEqual([], router.statements('INSERT'))
        # And it stopped at the first node rather than charging the rest.
        self.assertEqual(
            1, len(router.statements('UPDATE scheduler_node_capacity')))

    def test_a_node_denial_reports_used_plus_held_as_used(self):
        # The guard tested used + held, so the detail has to say so:
        # reporting used_* alone would describe a refusal that did not
        # happen and read as a defect.
        router = _HoldRouter(
            node_row=_capacity_row(limit_cpus=16, used_cpus=6, held_cpus=8),
            rowcounts={'node_update': 0})
        result = self._run(router, shapes=[
            {'cpus': 4, 'memory_mb': 1024, 'disk_gb': 10,
             'node_uuid': str(NODE1)}])

        detail = {d['dimension']: d for d in result['dimensions']}
        self.assertEqual(14.0, detail['cpus']['used'])
        self.assertEqual(4.0, detail['cpus']['requested'])
        self.assertTrue(detail['cpus']['exceeded'])

    def test_a_node_with_no_capacity_row_refuses_rather_than_failing_open(self):
        # Deliberately the opposite of what an instance admission does
        # with the same missing row. Admitting an instance unguarded
        # records where a machine already is; granting a booking against
        # a row nothing has sized promises room the cluster may have no
        # way to keep.
        router = _HoldRouter(node_row=None, rowcounts={'node_update': 0})
        result = self._run(router)

        self.assertFalse(result['booked'])
        self.assertEqual('node_capacity', result['refused_reason'])
        # Nothing to read back, so no detail is invented for it.
        self.assertEqual([], result['dimensions'])
        self.assertEqual([], router.statements('INSERT'))

    def test_a_claim_that_is_gone_refuses_as_not_found(self):
        router = _HoldRouter(claim=None)
        result = self._run(router)

        self.assertTrue(result['success'], result['error'])
        self.assertFalse(result['booked'])
        self.assertEqual('not_found', result['refused_reason'])
        self.assertEqual([], router.transactional)

    def test_an_expired_claim_refuses_as_not_active(self):
        # An expired claim's limits are not in claimed_*, so there is no
        # cluster-side aggregate for its bookings to sit inside.
        router = _HoldRouter(claim=_claim_row(state='expired'))
        result = self._run(router)

        self.assertFalse(result['booked'])
        self.assertEqual('not_active', result['refused_reason'])
        self.assertEqual([], router.transactional)

    def test_the_claim_guard_also_tests_coverage_in_sql(self):
        # The probe is time-of-check-to-time-of-use racy, so the
        # statement carries the coverage test as well: a claim that
        # lapses between the probe and the transaction is still refused.
        router = _HoldRouter()
        self.assertTrue(self._run(router)['booked'])
        [update] = router.of('UPDATE namespace_claims')
        text, _ = _compiled(update)
        self.assertIn('namespace_claims.state = %s', text)
        self.assertIn('active', _params(update).values())

    def test_an_empty_booking_is_an_error_not_a_success(self):
        # Refused for the reason find_candidates_for_shapes() refuses an
        # empty set: a caller asking whether a booking fits would read
        # success as "all of it does".
        router = _HoldRouter()
        result = self._run(router, shapes=[])

        self.assertFalse(result['success'])
        self.assertIn('at least one shape', result['error'])
        self.assertEqual([], router.executed)

    def test_a_shape_with_no_node_is_an_error(self):
        # Choosing nodes belongs to the scheduler, above this tier, so a
        # shape without one is a caller defect rather than a capacity
        # decision this function could make for itself.
        router = _HoldRouter()
        result = self._run(router, shapes=[
            {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40}])

        self.assertFalse(result['success'])
        self.assertIn('names no node', result['error'])
        self.assertEqual([], router.executed)

    def test_a_malformed_node_is_an_error(self):
        router = _HoldRouter()
        result = self._run(router, shapes=[
            {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
             'node_uuid': 'not-a-uuid'}])

        self.assertFalse(result['success'])
        self.assertIn('malformed node', result['error'])

    def test_a_malformed_claim_uuid_is_an_error(self):
        router = _HoldRouter()
        result = self._run(router, claim_uuid='not-a-uuid')

        self.assertFalse(result['success'])
        self.assertIn('malformed uuid', result['error'])
        self.assertEqual([], router.executed)

    def test_a_negative_shape_is_an_error(self):
        router = _HoldRouter()
        result = self._run(router, shapes=[
            {'cpus': -1, 'memory_mb': 4096, 'disk_gb': 40,
             'node_uuid': str(NODE1)}])

        self.assertFalse(result['success'])
        self.assertIn('cannot be negative', result['error'])

    def test_a_transient_failure_retries_the_whole_transaction(self):
        router = _HoldRouter()
        attempts = []

        def _flaky(stmt, *args, **kwargs):
            router.context = 'transaction'
            text, _ = _compiled(stmt)
            if text.startswith('UPDATE namespace_claims'):
                attempts.append(text)
                if len(attempts) == 1:
                    raise OperationalError(
                        'stmt', {}, Exception(1213, 'deadlock'))
            return router(stmt, *args, **kwargs)

        engine = mock.MagicMock()
        transaction = mock.MagicMock()
        transaction.execute.side_effect = _flaky
        autocommit = mock.MagicMock()
        autocommit.execute.side_effect = router.on('autocommit')
        engine.begin.return_value.__enter__.return_value = transaction
        engine.connect.return_value.__enter__.return_value = autocommit
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine), \
                mock.patch('shakenfist.mariadb.time.sleep'):
            result = mariadb._direct_book_claim_holds(str(CLAIM1), [
                {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
                 'node_uuid': str(NODE1)}])

        self.assertTrue(result['booked'], result['error'])
        self.assertEqual(2, len(attempts))

    def test_a_database_error_is_a_failure_and_not_a_refusal(self):
        router = _HoldRouter()
        engine = mock.MagicMock()
        engine.begin.side_effect = OperationalError(
            'stmt', {}, Exception(1146, 'no such table'))
        autocommit = mock.MagicMock()
        autocommit.execute.side_effect = router.on('autocommit')
        engine.connect.return_value.__enter__.return_value = autocommit
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            result = mariadb._direct_book_claim_holds(str(CLAIM1), [
                {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
                 'node_uuid': str(NODE1)}])

        self.assertFalse(result['success'])
        self.assertEqual('', result['refused_reason'])
        self.assertIn('MariaDB error', result['error'])


class ClaimCreateHoldInvariantTestCase(_HoldMixin, base.ShakenFistTestCase):
    """The claim create asserts the same invariant, in the same form."""

    def _call(self, **kwargs):
        args = {
            'claim_uuid': str(CLAIM1), 'namespace': 'ci-1',
            'limit_cpus': 16, 'limit_memory_mb': 16384,
            'limit_disk_gb': 200, 'expires_in_seconds': 3600,
        }
        args.update(kwargs)
        return mariadb._direct_create_namespace_claim(**args)

    def _router(self, **kwargs):
        # No active claim for the namespace, so the create's existence
        # probe passes; the cluster singleton is present so its mirror
        # guard can admit the claim.
        return _HoldRouter(
            claim=None,
            cluster_row=SimpleNamespace(
                id=1, total_cpus=144, total_memory_mb=393216,
                total_disk_gb=1000, claimed_cpus=0, claimed_memory_mb=0,
                claimed_disk_gb=0, unclaimed_used_cpus=0,
                unclaimed_used_memory_mb=0, unclaimed_used_disk_gb=0),
            **kwargs)

    def test_the_create_guards_the_hold_sum_in_the_same_form(self):
        # Unreachable today -- a fresh uuid4 has no hold rows -- and
        # here so that both of the statements which set a claim's limits
        # assert the invariant, rather than only the one where it can
        # currently fail.
        router = self._router()
        result = self._run(router)

        self.assertTrue(result['created'], result['error'])
        guards = [text for text in router.statements('UPDATE '
                                                     'namespace_claims')
                  if 'namespace_claim_holds' in text]
        self.assertEqual(1, len(guards))
        for dimension in mariadb.CAPACITY_DIMENSIONS:
            self.assertIn(
                f'coalesce((SELECT sum(namespace_claim_holds.{dimension})',
                ' '.join(guards[0].split()))

    def test_the_guard_comes_after_the_insert_it_guards(self):
        router = self._router()
        self.assertTrue(self._run(router)['created'])
        inserted = [index for index, text in enumerate(router.transactional)
                    if text.startswith('INSERT INTO namespace_claims')]
        guarded = [index for index, text in enumerate(router.transactional)
                   if text.startswith('UPDATE namespace_claims')
                   and 'namespace_claim_holds' in text]
        self.assertLess(inserted[0], guarded[0])

    def test_a_claim_uuid_that_already_holds_is_a_failed_write(self):
        # Not a refusal: a refusal is a guard saying no to something the
        # caller asked for, and this says the claim row and the hold
        # rows disagree about a state neither can reach.
        router = self._router(rowcounts={'claim_update': 0})
        result = self._run(router)

        self.assertFalse(result['success'])
        self.assertFalse(result['created'])
        self.assertEqual('', result['refused_reason'])
        self.assertIn('already carries holds', result['error'])


class ReadClaimHoldsTestCase(_HoldMixin, base.ShakenFistTestCase):
    """The hold listing."""

    def _call(self, **kwargs):
        args = {'claim_uuid': str(CLAIM1)}
        args.update(kwargs)
        return mariadb._direct_get_namespace_claim_holds(**args)

    def test_a_listing_reads_the_claims_holds_oldest_first(self):
        router = _HoldRouter(hold_rows=[_hold_row()])
        holds = self._run(router)

        self.assertEqual(1, len(holds))
        self.assertEqual(str(HOLD1), holds[0]['uuid'])
        self.assertEqual(str(NODE1), holds[0]['node_uuid'])
        self.assertEqual('', holds[0]['instance_uuid'])
        [select] = router.of('SELECT')
        text, _ = _compiled(select)
        self.assertIn('ORDER BY namespace_claim_holds.created_at, '
                      'namespace_claim_holds.uuid', ' '.join(text.split()))
        self.assertIn('namespace_claim_holds.claim_uuid = %s', text)

    def test_the_timestamps_are_converted_server_side(self):
        router = _HoldRouter(hold_rows=[_hold_row()])
        self._run(router)
        [select] = router.of('SELECT')
        text, _ = _compiled(select)
        self.assertIn('unix_timestamp(namespace_claim_holds.created_at)', text)

    def test_a_consumed_hold_reports_its_instance(self):
        router = _HoldRouter(hold_rows=[_hold_row(instance_uuid=INST1)])
        [hold] = self._run(router)
        self.assertEqual(str(INST1), hold['instance_uuid'])

    def test_a_displaced_hold_reports_an_empty_node(self):
        router = _HoldRouter(hold_rows=[_hold_row(node_uuid=None)])
        [hold] = self._run(router)
        self.assertEqual('', hold['node_uuid'])

    def test_a_claim_with_no_holds_reads_as_empty(self):
        router = _HoldRouter(hold_rows=[])
        self.assertEqual([], self._run(router))

    def test_a_malformed_uuid_holds_nothing(self):
        router = _HoldRouter()
        self.assertEqual([], self._run(router, claim_uuid='not-a-uuid'))

    def test_a_failed_read_raises_rather_than_reading_as_empty(self):
        # An empty list has to mean "no holds". A release path handed one
        # by a database that was merely unwell would conclude there was
        # nothing to give back and move the counters accordingly.
        engine = mock.MagicMock()
        engine.connect.return_value.__enter__.return_value.execute \
            .side_effect = OperationalError(
                'stmt', {}, Exception(2006, 'server has gone away'))
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            self.assertRaises(
                exceptions.DatabaseUnavailable,
                mariadb._direct_get_namespace_claim_holds, str(CLAIM1))


class DisplacedHoldReadTestCase(_HoldMixin, base.ShakenFistTestCase):
    """The cluster-wide read of bookings charged to no node.

    What the resources summary publishes. The answer is deliberately
    the shape the reconcile pass reports a displacement in, so the
    standing report and the pass's own outcome need one parser between
    them.
    """

    def _call(self, **kwargs):
        return mariadb._direct_get_displaced_claim_holds(**kwargs)

    def test_the_read_asks_for_bookings_on_no_node(self):
        router = _HoldRouter(hold_rows=[_hold_row(node_uuid=None)])
        holds = self._run(router)

        self.assertEqual(1, len(holds))
        [select] = router.of('SELECT')
        text, _ = _compiled(select)
        self.assertIn('namespace_claim_holds.node_uuid IS NULL', text)
        self.assertIn('ORDER BY namespace_claim_holds.created_at, '
                      'namespace_claim_holds.uuid', ' '.join(text.split()))
        # No claim term: a booking on no node cannot be reported under
        # a node, so the question is asked of every claim at once.
        self.assertNotIn('claim_uuid = %s', text)

    def test_an_entry_is_the_relocated_booking_shape(self):
        router = _HoldRouter(hold_rows=[
            _hold_row(node_uuid=None, displaced_from=NODE2)])
        [hold] = self._run(router)

        self.assertEqual({
            'hold': str(HOLD1), 'claim': str(CLAIM1), 'namespace': 'ci-1',
            'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
            'left_node': str(NODE2), 'node': '',
        }, hold)

    def test_left_node_comes_from_the_row(self):
        # The standing report names the same node the pass which
        # displaced the booking named, because that pass wrote it into
        # the row in the same statement that cleared node_uuid. Without
        # the column this field could only ever be empty here, which is
        # what it was before the column existed.
        router = _HoldRouter(hold_rows=[
            _hold_row(node_uuid=None, displaced_from=NODE2)])
        [hold] = self._run(router)
        self.assertEqual(str(NODE2), hold['left_node'])
        self.assertEqual('', hold['node'])

    def test_a_booking_displaced_before_the_column_existed_is_empty(self):
        # No backfill was possible: clearing node_uuid is what loses the
        # node, so for a row already displaced at upgrade time the fact
        # is gone. It reads as "displaced, origin not recorded" rather
        # than as an error, and the next displacement records one.
        router = _HoldRouter(hold_rows=[_hold_row(node_uuid=None)])
        [hold] = self._run(router)
        self.assertEqual('', hold['left_node'])
        self.assertEqual('', hold['node'])

    def test_nothing_displaced_reads_as_empty(self):
        self.assertEqual([], self._run(_HoldRouter(hold_rows=[])))

    def test_a_failed_read_raises_rather_than_reading_as_empty(self):
        # "Nothing is displaced" is a claim about the cluster, and an
        # operator acts on it: a summary which published it because the
        # read failed would say the cluster is holding bookings open
        # which it is not.
        engine = mock.MagicMock()
        engine.connect.return_value.__enter__.return_value.execute \
            .side_effect = OperationalError(
                'stmt', {}, Exception(2006, 'server has gone away'))
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            self.assertRaises(
                exceptions.DatabaseUnavailable,
                mariadb._direct_get_displaced_claim_holds)


class ConsumableHoldReadTestCase(_HoldMixin, base.ShakenFistTestCase):
    """The read a create makes before it chooses a node.

    Every test the best-fit rule makes is pushed into SQL, so the
    assertions here are about the statement rather than about a sieve in
    Python. Which holds actually come back against a real server, and in
    which order, is test_mariadb_capacity_holds_live.py's.
    """

    def _call(self, **kwargs):
        args = {'namespace': 'ci-1', 'node_uuids': [str(NODE1), str(NODE2)],
                'cpus': 2, 'memory_mb': 2048, 'disk_gb': 20}
        args.update(kwargs)
        return mariadb._direct_get_consumable_claim_holds(**args)

    def _hold_select(self, router):
        return [stmt for text, stmt in router.executed
                if text.startswith('SELECT')
                and 'FROM namespace_claim_holds' in text][0]

    def test_the_read_is_scoped_to_the_namespaces_active_claim(self):
        # A hold belongs to a claim, and the claim is resolved from the
        # namespace rather than taken from the caller: a create asks
        # "what has my namespace booked", never "is this hold mine".
        router = _HoldRouter(hold_rows=[_hold_row()])
        holds = self._run(router)

        self.assertEqual(1, len(holds))
        where = ' '.join(_compiled(self._hold_select(router))[0].split())
        self.assertIn('namespace_claim_holds.claim_uuid = %s', where)
        claim_selects = [text for text, _ in router.executed
                         if text.startswith('SELECT')
                         and 'FROM namespace_claims' in text]
        self.assertEqual(1, len(claim_selects))
        self.assertIn('namespace_claims.state = %s', claim_selects[0])

    def test_only_unconsumed_holds_are_offered(self):
        # A hold whose instance_uuid is set has had its room moved into
        # used_* already. Offering it again would consume one booking
        # twice.
        router = _HoldRouter(hold_rows=[_hold_row()])
        self._run(router)
        self.assertIn(
            'namespace_claim_holds.instance_uuid IS NULL',
            _compiled(self._hold_select(router))[0])

    def test_the_candidate_list_is_an_in_clause_and_not_a_sieve(self):
        # Restricting to the candidates in SQL is what makes a held
        # create obey the filters an unheld one obeys: every node in
        # that list has already satisfied the create's hard affinity and
        # the live pre-filters, so a second evaluation of either is
        # neither needed nor wanted.
        router = _HoldRouter(hold_rows=[_hold_row()])
        self._run(router)
        text, params = _compiled(self._hold_select(router))
        self.assertIn('namespace_claim_holds.node_uuid IN', text)
        named = [v for v in params.values() if isinstance(v, (list, tuple))]
        self.assertEqual([[NODE1, NODE2]], named)

    def test_the_request_must_fit_on_all_three_dimensions(self):
        router = _HoldRouter(hold_rows=[_hold_row()])
        self._run(router)
        where = ' '.join(_compiled(self._hold_select(router))[0].split())
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertIn(f'namespace_claim_holds.{dimension} >= %s', where)

    def test_the_order_is_best_fit_then_oldest_then_uuid(self):
        # Smallest by memory, then vCPUs, then disk, so the first row
        # for a node is that node's best fit and the larger bookings are
        # left for the larger creates they were taken for. Oldest-first
        # mirrors the shrink rule's newest-first, so one ordering key
        # governs both ends of a hold's life; the uuid is only reached
        # when two bookings share a microsecond.
        router = _HoldRouter(hold_rows=[_hold_row()])
        self._run(router)
        text, _ = _compiled(self._hold_select(router))
        self.assertIn(
            'ORDER BY namespace_claim_holds.memory_mb, '
            'namespace_claim_holds.cpus, namespace_claim_holds.disk_gb, '
            'namespace_claim_holds.created_at, namespace_claim_holds.uuid',
            ' '.join(text.split()))

    def test_a_namespace_with_no_active_claim_reads_no_holds(self):
        # What this feature costs a namespace which does not use it has
        # to be one indexed claim read and nothing more.
        router = _HoldRouter(claim=None)
        self.assertEqual([], self._run(router))
        self.assertEqual([], [text for text, _ in router.executed
                              if 'namespace_claim_holds' in text])

    def test_an_empty_candidate_list_opens_no_connection(self):
        router = _HoldRouter()
        self.assertEqual([], self._run(router, node_uuids=[]))
        self.assertEqual([], router.executed)

    def test_a_malformed_candidate_is_skipped_rather_than_fatal(self):
        # A candidate list is node uuids by construction, so this is a
        # programming error. The worst a skip can cost is a create that
        # is unheld when it could have been held; refusing the create
        # outright would be a worse answer to the same defect.
        router = _HoldRouter(hold_rows=[_hold_row()])
        self.assertEqual(
            1, len(self._run(router, node_uuids=['nope', str(NODE1)])))
        _, params = _compiled(self._hold_select(router))
        named = [v for v in params.values() if isinstance(v, (list, tuple))]
        self.assertEqual([[NODE1]], named)

    def test_every_candidate_malformed_reads_as_unheld(self):
        router = _HoldRouter()
        self.assertEqual([], self._run(router, node_uuids=['nope']))
        self.assertEqual([], router.executed)

    def test_a_failed_read_raises_rather_than_reading_as_empty(self):
        # An empty list has to mean "nothing to consume". A create that
        # read a database blip as that would quietly stop honouring its
        # namespace's bookings, which is the one failure a hold exists
        # to prevent.
        engine = mock.MagicMock()
        engine.connect.return_value.__enter__.return_value.execute \
            .side_effect = OperationalError(
                'stmt', {}, Exception(2006, 'server has gone away'))
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            self.assertRaises(
                exceptions.DatabaseUnavailable,
                mariadb._direct_get_consumable_claim_holds,
                'ci-1', [str(NODE1)], 2, 2048, 20)


class HoldGrpcWrapperTestCase(base.ShakenFistTestCase):
    """The client side of the two hold RPCs this step implements."""

    def setUp(self):
        super().setUp()
        self.stub = mock.MagicMock()
        patcher = mock.patch('shakenfist.mariadb._get_database_stub',
                             return_value=self.stub)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_booking_sends_every_shape_with_its_node(self):
        self.stub.BookNamespaceClaimHolds.return_value = \
            database_pb2.BookNamespaceClaimHoldsReply(
                success=True, booked=True, holds=[
                    database_pb2.NamespaceClaimHold(
                        uuid=str(HOLD1), claim_uuid=str(CLAIM1),
                        namespace='ci-1', cpus=4, memory_mb=4096,
                        disk_gb=40, node_uuid=str(NODE1))])

        result = mariadb._grpc_book_claim_holds(str(CLAIM1), [
            {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
             'node_uuid': str(NODE1)}])

        self.assertTrue(result['booked'])
        self.assertEqual(str(NODE1), result['holds'][0]['node_uuid'])
        self.assertEqual('', result['holds'][0]['instance_uuid'])
        request = self.stub.BookNamespaceClaimHolds.call_args[0][0]
        self.assertEqual(str(CLAIM1), request.claim_uuid)
        self.assertEqual(1, len(request.shapes))
        self.assertEqual(str(NODE1), request.shapes[0].node_uuid)
        self.assertEqual(4096, request.shapes[0].memory_mb)

    def test_a_booking_refusal_carries_its_dimensions_back(self):
        reply = database_pb2.BookNamespaceClaimHoldsReply(
            success=True, booked=False, refused_reason='claim_capacity')
        reply.dimensions.add(dimension='cpus', limit=16.0, used=14.0,
                             requested=4.0, exceeded=True, shortfall=2.0)
        self.stub.BookNamespaceClaimHolds.return_value = reply

        result = mariadb._grpc_book_claim_holds(str(CLAIM1), [
            {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
             'node_uuid': str(NODE1)}])

        self.assertFalse(result['booked'])
        self.assertEqual('claim_capacity', result['refused_reason'])
        self.assertEqual(2.0, result['dimensions'][0]['shortfall'])

    def test_an_unreachable_database_is_a_failed_booking(self):
        self.stub.BookNamespaceClaimHolds.side_effect = \
            exceptions.DatabaseUnavailable('down')
        result = mariadb._grpc_book_claim_holds(str(CLAIM1), [
            {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
             'node_uuid': str(NODE1)}])

        self.assertFalse(result['success'])
        self.assertFalse(result['booked'])
        self.assertIn('database unavailable', result['error'])

    def test_a_listing_converts_every_hold(self):
        self.stub.GetNamespaceClaimHolds.return_value = \
            database_pb2.GetNamespaceClaimHoldsReply(holds=[
                database_pb2.NamespaceClaimHold(
                    uuid=str(HOLD1), claim_uuid=str(CLAIM1),
                    namespace='ci-1', cpus=4, memory_mb=4096, disk_gb=40,
                    node_uuid=str(NODE1), instance_uuid=str(INST1),
                    created_at=1799000000.0, updated_at=1799000001.0)])

        [hold] = mariadb._grpc_get_namespace_claim_holds(str(CLAIM1))
        self.assertEqual(str(INST1), hold['instance_uuid'])
        self.assertEqual(1799000001.0, hold['updated_at'])

    def test_a_failed_listing_raises_rather_than_reading_as_empty(self):
        # The convention this tier states for every reply whose only
        # payload is a repeated field: an empty list means "none", so a
        # failure has to raise.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'refused', grpc.StatusCode.INTERNAL)):
            self.assertRaises(
                exceptions.DatabaseUnavailable,
                mariadb._grpc_get_namespace_claim_holds, str(CLAIM1))

    def test_the_consumable_read_sends_the_shape_and_the_candidates(self):
        self.stub.GetConsumableNamespaceClaimHolds.return_value = \
            database_pb2.GetConsumableNamespaceClaimHoldsReply(holds=[
                database_pb2.NamespaceClaimHold(
                    uuid=str(HOLD1), claim_uuid=str(CLAIM1),
                    namespace='ci-1', cpus=4, memory_mb=4096, disk_gb=40,
                    node_uuid=str(NODE1))])

        [hold] = mariadb._grpc_get_consumable_claim_holds(
            'ci-1', [str(NODE1), str(NODE2)], 2, 2048, 20)

        self.assertEqual(str(HOLD1), hold['uuid'])
        self.assertEqual('', hold['instance_uuid'])
        request = self.stub.GetConsumableNamespaceClaimHolds.call_args[0][0]
        self.assertEqual('ci-1', request.namespace)
        self.assertEqual([str(NODE1), str(NODE2)], list(request.node_uuids))
        self.assertEqual((2, 2048, 20), (request.cpus, request.memory_mb,
                                         request.disk_gb))

    def test_the_consumable_read_takes_the_bounded_budget(self):
        # It runs on the instance-create hot path with a user waiting
        # behind it, so it gets the same budget the admission it
        # precedes gets rather than the default worst case.
        with mock.patch('shakenfist.mariadb._grpc_call') as called:
            called.return_value = \
                database_pb2.GetConsumableNamespaceClaimHoldsReply()
            mariadb._grpc_get_consumable_claim_holds(
                'ci-1', [str(NODE1)], 2, 2048, 20)
        self.assertEqual(
            mariadb.BOUNDED_QUERY_TIMEOUT, called.call_args[1]['timeout'])
        self.assertEqual(1, called.call_args[1]['max_slow_failures'])

    def test_a_failed_consumable_read_raises(self):
        # Same convention, and here the cost of getting it wrong is a
        # create that silently stops honouring its namespace's
        # bookings.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'refused', grpc.StatusCode.INTERNAL)):
            self.assertRaises(
                exceptions.DatabaseUnavailable,
                mariadb._grpc_get_consumable_claim_holds,
                'ci-1', [str(NODE1)], 2, 2048, 20)

    def test_the_displaced_read_converts_every_booking(self):
        # Unmarshalled by the reconcile reply's own reader, because the
        # servicer fills the same message: one definition of a
        # displaced booking on the wire, and one reader of it.
        self.stub.GetDisplacedNamespaceClaimHolds.return_value = \
            database_pb2.GetDisplacedNamespaceClaimHoldsReply(holds=[
                database_pb2.RelocatedHold(
                    hold=str(HOLD1), claim=str(CLAIM1), namespace='ci-1',
                    cpus=4, memory_mb=4096, disk_gb=40)])

        [hold] = mariadb._grpc_get_displaced_claim_holds()

        self.assertEqual({
            'hold': str(HOLD1), 'claim': str(CLAIM1), 'namespace': 'ci-1',
            'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
            'left_node': '', 'node': '',
        }, hold)

    def test_a_failed_displaced_read_raises(self):
        # Same convention, and here the cost of getting it wrong is an
        # operator told the cluster is holding bookings open which it
        # is not.
        with mock.patch('shakenfist.mariadb._grpc_call',
                        side_effect=exceptions.DatabaseCallFailed(
                            'refused', grpc.StatusCode.INTERNAL)):
            self.assertRaises(
                exceptions.DatabaseUnavailable,
                mariadb._grpc_get_displaced_claim_holds)


class HoldPublicDispatchTestCase(base.ShakenFistTestCase):
    """The public wrappers pick a tier and change nothing else."""

    def test_booking_dispatches_to_grpc_when_the_service_is_in_use(self):
        with mock.patch('shakenfist.mariadb._use_database_service',
                        return_value=True), \
                mock.patch('shakenfist.mariadb._grpc_book_claim_holds',
                           return_value='grpc') as booked:
            self.assertEqual('grpc', mariadb.book_claim_holds('c', []))
        booked.assert_called_once_with('c', [])

    def test_booking_dispatches_direct_otherwise(self):
        with mock.patch('shakenfist.mariadb._use_database_service',
                        return_value=False), \
                mock.patch('shakenfist.mariadb._direct_book_claim_holds',
                           return_value='direct') as booked:
            self.assertEqual('direct', mariadb.book_claim_holds('c', []))
        booked.assert_called_once_with('c', [])

    def test_a_listing_dispatches_to_grpc_when_the_service_is_in_use(self):
        with mock.patch('shakenfist.mariadb._use_database_service',
                        return_value=True), \
                mock.patch(
                    'shakenfist.mariadb._grpc_get_namespace_claim_holds',
                    return_value=['grpc']) as listed:
            self.assertEqual(
                ['grpc'], mariadb.get_namespace_claim_holds('c'))
        listed.assert_called_once_with('c')

    def test_a_listing_dispatches_direct_otherwise(self):
        with mock.patch('shakenfist.mariadb._use_database_service',
                        return_value=False), \
                mock.patch(
                    'shakenfist.mariadb._direct_get_namespace_claim_holds',
                    return_value=['direct']) as listed:
            self.assertEqual(
                ['direct'], mariadb.get_namespace_claim_holds('c'))
        listed.assert_called_once_with('c')

    def test_the_consumable_read_dispatches_to_grpc(self):
        with mock.patch('shakenfist.mariadb._use_database_service',
                        return_value=True), \
                mock.patch(
                    'shakenfist.mariadb._grpc_get_consumable_claim_holds',
                    return_value=['grpc']) as read:
            self.assertEqual(['grpc'], mariadb.get_consumable_claim_holds(
                'ci-1', ['n'], 2, 2048, 20))
        read.assert_called_once_with('ci-1', ['n'], 2, 2048, 20)

    def test_the_consumable_read_dispatches_direct_otherwise(self):
        with mock.patch('shakenfist.mariadb._use_database_service',
                        return_value=False), \
                mock.patch(
                    'shakenfist.mariadb._direct_get_consumable_claim_holds',
                    return_value=['direct']) as read:
            self.assertEqual(['direct'], mariadb.get_consumable_claim_holds(
                'ci-1', ['n'], 2, 2048, 20))
        read.assert_called_once_with('ci-1', ['n'], 2, 2048, 20)

    def test_the_displaced_read_dispatches_to_grpc(self):
        with mock.patch('shakenfist.mariadb._use_database_service',
                        return_value=True), \
                mock.patch(
                    'shakenfist.mariadb._grpc_get_displaced_claim_holds',
                    return_value=['grpc']) as read:
            self.assertEqual(['grpc'], mariadb.get_displaced_claim_holds())
        read.assert_called_once_with()

    def test_the_displaced_read_dispatches_direct_otherwise(self):
        with mock.patch('shakenfist.mariadb._use_database_service',
                        return_value=False), \
                mock.patch(
                    'shakenfist.mariadb._direct_get_displaced_claim_holds',
                    return_value=['direct']) as read:
            self.assertEqual(['direct'], mariadb.get_displaced_claim_holds())
        read.assert_called_once_with()


class HoldServicerTestCase(base.ShakenFistTestCase):
    """The servicer handlers behind the two implemented RPCs."""

    def setUp(self):
        super().setUp()
        self.service = database_main.DatabaseService.__new__(
            database_main.DatabaseService)
        self.service.monitor = mock.MagicMock()
        self.context = mock.MagicMock()

    def _hold(self, **kwargs):
        hold = {
            'uuid': str(HOLD1), 'claim_uuid': str(CLAIM1),
            'namespace': 'ci-1', 'cpus': 4, 'memory_mb': 4096,
            'disk_gb': 40, 'node_uuid': str(NODE1),
            'displaced_from': '', 'instance_uuid': '',
            'created_at': 1799000000.0, 'updated_at': 1799000000.0,
        }
        hold.update(kwargs)
        return hold

    def test_booking_forwards_the_shapes_and_the_reply(self):
        with mock.patch('shakenfist.mariadb._direct_book_claim_holds',
                        return_value={
                            'success': True, 'error': '', 'booked': True,
                            'refused_reason': '', 'dimensions': [],
                            'holds': [self._hold()]}) as booked:
            request = database_pb2.BookNamespaceClaimHoldsRequest(
                claim_uuid=str(CLAIM1), shapes=[
                    database_pb2.NamespaceClaimHoldShape(
                        cpus=4, memory_mb=4096, disk_gb=40,
                        node_uuid=str(NODE1))])
            reply = self.service.BookNamespaceClaimHolds(
                request, self.context)

        self.assertTrue(reply.booked)
        self.assertEqual(str(NODE1), reply.holds[0].node_uuid)
        self.assertEqual('', reply.holds[0].instance_uuid)
        booked.assert_called_once_with(str(CLAIM1), [
            {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
             'node_uuid': str(NODE1)}])

    def test_a_listing_is_served_from_the_direct_read(self):
        with mock.patch(
                'shakenfist.mariadb._direct_get_namespace_claim_holds',
                return_value=[self._hold(instance_uuid=str(INST1))]):
            reply = self.service.GetNamespaceClaimHolds(
                database_pb2.GetNamespaceClaimHoldsRequest(
                    claim_uuid=str(CLAIM1)), self.context)
        self.assertEqual(str(INST1), reply.holds[0].instance_uuid)

    def test_a_failed_listing_sets_internal(self):
        with mock.patch(
                'shakenfist.mariadb._direct_get_namespace_claim_holds',
                side_effect=exceptions.DatabaseUnavailable('down')):
            reply = self.service.GetNamespaceClaimHolds(
                database_pb2.GetNamespaceClaimHoldsRequest(
                    claim_uuid=str(CLAIM1)), self.context)
        self.assertEqual([], list(reply.holds))
        self.context.set_code.assert_called_once_with(
            grpc.StatusCode.INTERNAL)

    def test_the_consumable_read_is_served_from_the_direct_read(self):
        with mock.patch(
                'shakenfist.mariadb._direct_get_consumable_claim_holds',
                return_value=[self._hold()]) as read:
            reply = self.service.GetConsumableNamespaceClaimHolds(
                database_pb2.GetConsumableNamespaceClaimHoldsRequest(
                    namespace='ci-1', node_uuids=[str(NODE1), str(NODE2)],
                    cpus=2, memory_mb=2048, disk_gb=20), self.context)
        self.assertEqual(str(HOLD1), reply.holds[0].uuid)
        read.assert_called_once_with(
            'ci-1', [str(NODE1), str(NODE2)], 2, 2048, 20)

    def test_every_hold_rpc_has_a_prometheus_counter(self):
        # The Monitor's counter list is a hand-maintained enumeration,
        # so a new RPC silently loses its metric unless it is
        # registered: the RPC works and the operator has no way to see
        # it being used.
        with mock.patch.object(database_main.daemon.WorkerPoolDaemon,
                               '__init__', return_value=None), \
                mock.patch.object(database_main, 'start_http_server'), \
                mock.patch.object(database_main, 'Gauge'), \
                mock.patch.object(database_main, 'Counter'):
            monitor = database_main.Monitor('test')
        for name in ('book_namespace_claim_holds',
                     'get_namespace_claim_holds',
                     'get_consumable_namespace_claim_holds',
                     'get_displaced_namespace_claim_holds',
                     'release_namespace_claim_holds'):
            self.assertIn(name, monitor.counters)

    def test_a_failed_consumable_read_sets_internal(self):
        with mock.patch(
                'shakenfist.mariadb._direct_get_consumable_claim_holds',
                side_effect=exceptions.DatabaseUnavailable('down')):
            reply = self.service.GetConsumableNamespaceClaimHolds(
                database_pb2.GetConsumableNamespaceClaimHoldsRequest(
                    namespace='ci-1', node_uuids=[str(NODE1)],
                    cpus=2, memory_mb=2048, disk_gb=20), self.context)
        self.assertEqual([], list(reply.holds))
        self.context.set_code.assert_called_once_with(
            grpc.StatusCode.INTERNAL)

    def test_the_displaced_read_is_served_from_the_direct_read(self):
        # Splatted into RelocatedHold, which raises on an unknown field
        # name, so a key added to the standing report without the
        # pass's own reply fails here rather than diverging quietly.
        displaced = {
            'hold': str(HOLD1), 'claim': str(CLAIM1), 'namespace': 'ci-1',
            'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
            'left_node': '', 'node': '',
        }
        with mock.patch(
                'shakenfist.mariadb._direct_get_displaced_claim_holds',
                return_value=[displaced]) as read:
            reply = self.service.GetDisplacedNamespaceClaimHolds(
                database_pb2.GetDisplacedNamespaceClaimHoldsRequest(),
                self.context)
        self.assertEqual(str(HOLD1), reply.holds[0].hold)
        self.assertEqual('', reply.holds[0].node)
        read.assert_called_once_with()

    def test_a_failed_displaced_read_sets_internal(self):
        with mock.patch(
                'shakenfist.mariadb._direct_get_displaced_claim_holds',
                side_effect=exceptions.DatabaseUnavailable('down')):
            reply = self.service.GetDisplacedNamespaceClaimHolds(
                database_pb2.GetDisplacedNamespaceClaimHoldsRequest(),
                self.context)
        self.assertEqual([], list(reply.holds))
        self.context.set_code.assert_called_once_with(
            grpc.StatusCode.INTERNAL)


class ClaimBookHoldsTestCase(base.ShakenFistTestCase):
    """NamespaceClaim.book_holds(), which is where the nodes are chosen."""

    def setUp(self):
        super().setUp()
        self.claim = namespace_claim.NamespaceClaim({
            'uuid': str(CLAIM1), 'namespace': 'ci-1', 'version': 1})
        events = mock.patch.object(
            namespace_claim.NamespaceClaim, 'add_event')
        self.add_event = events.start()
        self.addCleanup(events.stop)

    def _scheduler(self, assignment):
        scheduler = mock.MagicMock()
        # The walk hands each shape its own candidate list and the stage
        # every node it dropped left at, so a fake of it has to answer
        # in the same type the booking path reads.
        scheduler.find_candidates_for_shapes.return_value = {
            index: scheduler_module.PlacementCandidates(
                candidates=candidates, dropped_at={})
            for index, candidates in assignment.items()}
        return scheduler

    def test_each_shape_is_booked_on_the_head_of_its_own_list(self):
        # The head is the node the scheduler charged that shape to, and
        # every shape after it was ranked as though it were there, so
        # anything further down the list is arithmetic nobody did.
        scheduler = self._scheduler({0: [str(NODE1), str(NODE2)],
                                     1: [str(NODE2), str(NODE1)]})
        with mock.patch('shakenfist.mariadb.book_claim_holds',
                        return_value={
                            'success': True, 'error': '', 'booked': True,
                            'refused_reason': '', 'dimensions': [],
                            'holds': []}) as booked:
            self.claim.book_holds([
                {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40},
                {'cpus': 2, 'memory_mb': 2048, 'disk_gb': 20},
            ], scheduler=scheduler)

        booked.assert_called_once_with(str(CLAIM1), [
            {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
             'node_uuid': str(NODE1)},
            {'cpus': 2, 'memory_mb': 2048, 'disk_gb': 20,
             'node_uuid': str(NODE2)},
        ])

    def test_the_shapes_reach_the_scheduler_in_the_namespace(self):
        scheduler = self._scheduler({0: [str(NODE1)]})
        with mock.patch('shakenfist.mariadb.book_claim_holds',
                        return_value={
                            'success': True, 'error': '', 'booked': True,
                            'refused_reason': '', 'dimensions': [],
                            'holds': []}):
            self.claim.book_holds(
                [{'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40}],
                scheduler=scheduler)

        shapes = scheduler.find_candidates_for_shapes.call_args[0][0]
        self.assertEqual(1, len(shapes))
        self.assertEqual('ci-1', shapes[0].namespace)
        self.assertEqual(4, shapes[0].cpus)
        self.assertEqual({}, shapes[0].affinity)
        self.assertIsNone(shapes[0].instance_uuid)

    def test_a_refused_placement_propagates_with_its_stage_and_shape(self):
        # Not translated into a claim refusal: the stage says why
        # nothing fitted and the shape index says which request it was,
        # and a caller cannot act on either if they are collapsed.
        refusal = exceptions.LowResourceException(
            'no nodes', stage='sufficient_idle_cpu')
        refusal.shape = 1
        scheduler = mock.MagicMock()
        scheduler.find_candidates_for_shapes.side_effect = refusal

        with mock.patch('shakenfist.mariadb.book_claim_holds') as booked:
            raised = self.assertRaises(
                exceptions.LowResourceException, self.claim.book_holds,
                [{'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40},
                 {'cpus': 8, 'memory_mb': 8192, 'disk_gb': 80}],
                scheduler=scheduler)

        self.assertEqual('sufficient_idle_cpu', raised.stage)
        self.assertEqual(1, raised.shape)
        booked.assert_not_called()

    def test_a_refused_booking_raises_claim_refused_with_its_detail(self):
        scheduler = self._scheduler({0: [str(NODE1)]})
        with mock.patch('shakenfist.mariadb.book_claim_holds',
                        return_value={
                            'success': True, 'error': '', 'booked': False,
                            'refused_reason': 'node_capacity',
                            'dimensions': [{'dimension': 'cpus',
                                            'limit': 16.0, 'used': 14.0,
                                            'requested': 4.0,
                                            'exceeded': True}],
                            'holds': []}):
            raised = self.assertRaises(
                namespace_claim.ClaimRefused, self.claim.book_holds,
                [{'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40}],
                scheduler=scheduler)

        self.assertEqual('node_capacity', raised.reason)
        self.assertTrue(raised.dimensions[0]['exceeded'])

    def test_a_failed_write_raises_rather_than_refusing(self):
        scheduler = self._scheduler({0: [str(NODE1)]})
        with mock.patch('shakenfist.mariadb.book_claim_holds',
                        return_value={
                            'success': False, 'error': 'MariaDB error: boom',
                            'booked': False, 'refused_reason': '',
                            'dimensions': [], 'holds': []}):
            self.assertRaises(
                exceptions.WriteException, self.claim.book_holds,
                [{'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40}],
                scheduler=scheduler)

    def test_a_booking_is_recorded_against_the_claim(self):
        scheduler = self._scheduler({0: [str(NODE1)]})
        hold = {
            'uuid': str(HOLD1), 'claim_uuid': str(CLAIM1),
            'namespace': 'ci-1', 'cpus': 4, 'memory_mb': 4096,
            'disk_gb': 40, 'node_uuid': str(NODE1),
            'displaced_from': '', 'instance_uuid': '',
            'created_at': 1799000000.0, 'updated_at': 1799000000.0,
        }
        with mock.patch('shakenfist.mariadb.book_claim_holds',
                        return_value={
                            'success': True, 'error': '', 'booked': True,
                            'refused_reason': '', 'dimensions': [],
                            'holds': [hold]}):
            booked = self.claim.book_holds(
                [{'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40}],
                scheduler=scheduler)

        self.assertEqual([hold], booked)
        extra = self.add_event.call_args[1]['extra']
        self.assertEqual(str(HOLD1), extra['holds'][0]['uuid'])
        self.assertEqual(str(NODE1), extra['holds'][0]['node'])

    def test_an_empty_request_is_refused_before_the_scheduler_runs(self):
        scheduler = mock.MagicMock()
        self.assertRaises(ValueError, self.claim.book_holds, [],
                          scheduler=scheduler)
        scheduler.find_candidates_for_shapes.assert_not_called()


HOLD2 = UUID('bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb')
CLAIM2 = UUID('dddddddd-dddd-dddd-dddd-dddddddddddd')


class HoldGuardShapeTestCase(base.ShakenFistTestCase):
    """The two guards a release and a shrink assert their plan with."""

    def _sum_where(self, **kwargs):
        stmt = sa.update(mariadb._get_namespace_claims_table()).where(
            mariadb._claim_hold_sum_guard('cpus', CLAIM1, **kwargs)).values(
                updated_at=sa.func.now())
        text, params = _compiled(stmt)
        return ' '.join(text.split('WHERE', 1)[1].split()), params

    def test_a_literal_limit_replaces_the_column_being_rewritten(self):
        # A shrink's WHERE is evaluated against the row as it stands, so
        # a guard reading limit_cpus there would test the limit about to
        # be replaced and pass every time.
        where, params = self._sum_where(limit=4)
        self.assertNotIn('namespace_claims.limit_cpus >=', where)
        self.assertIn('coalesce((SELECT sum(namespace_claim_holds.cpus)',
                      where)
        self.assertIn(4, params.values())

    def test_the_released_holds_are_left_out_of_the_sum(self):
        # The hold rows are deleted after the claim UPDATE -- they are
        # last in the canonical order -- so the sum that statement has to
        # assert is over the holds which will still be there.
        where, _ = self._sum_where(limit=4, excluding=[HOLD1])
        self.assertIn('namespace_claim_holds.uuid NOT IN', where)

    def test_excluding_nothing_leaves_the_sum_unrestricted(self):
        where, _ = self._sum_where(excluding=[])
        self.assertNotIn('NOT IN', where)

    def test_the_count_guard_counts_rows_rather_than_room(self):
        # Completeness, not capacity: this asks whether a row exists,
        # and a zero-sized hold is a row like any other.
        stmt = sa.update(mariadb._get_namespace_claims_table()).where(
            mariadb._claim_hold_count_guard(CLAIM1, 2)).values(
                updated_at=sa.func.now())
        text, params = _compiled(stmt)
        where = ' '.join(text.split('WHERE', 1)[1].split())
        self.assertIn('(SELECT count(*) AS count_1 FROM '
                      'namespace_claim_holds', where)
        self.assertIn('namespace_claim_holds.claim_uuid = %s', where)
        self.assertIn(2, params.values())


class NodeClampCounterTestCase(base.ShakenFistTestCase):
    """A node row's two drawdown ledgers get two clamp labels."""

    def test_the_used_ledger_is_the_bare_node_uuid(self):
        # Unchanged from before held_* existed, because this label is on
        # the wire in every clamp an ordinary move has ever reported.
        self.assertEqual(
            str(NODE1),
            mariadb._node_clamp_counter(
                NODE1, ('used_cpus', 'used_memory_mb', 'used_disk_gb')))

    def test_the_held_ledger_is_suffixed(self):
        self.assertEqual(
            '%s:held' % NODE1,
            mariadb._node_clamp_counter(
                NODE1, ('held_cpus', 'held_memory_mb', 'held_disk_gb')))

    def test_the_two_labels_differ(self):
        # The point of the whole function: one move can clamp both
        # ledgers of one node, and two clamps entries carrying the same
        # counter name are only tellable apart by their shortfalls,
        # which is the ambiguity issue 4050 exists to remove.
        self.assertNotEqual(
            mariadb._node_clamp_counter(
                NODE1, ('used_cpus', 'used_memory_mb', 'used_disk_gb')),
            mariadb._node_clamp_counter(
                NODE1, ('held_cpus', 'held_memory_mb', 'held_disk_gb')))

    def test_a_third_ledger_has_no_label_and_says_so(self):
        # Derived from the columns rather than passed in, so a triple
        # added to this row without a label here is a loud failure
        # instead of a silently reused node uuid.
        self.assertRaises(
            ValueError, mariadb._node_clamp_counter, NODE1,
            ('peak_used_cpus', 'peak_used_memory_mb', 'peak_used_disk_gb'))

    def test_the_label_follows_the_counters_actually_moved(self):
        # Asserted through the decrement rather than the helper, because
        # the helper being right is worth nothing if the call site
        # passes the wrong triple.
        statements = []

        def _execute(stmt, *args, **kwargs):
            text, _ = _compiled(stmt)
            statements.append(text)
            result = mock.MagicMock()
            result.first.return_value = _capacity_row(
                held_cpus=1, held_memory_mb=1024, held_disk_gb=10)
            result.rowcount = 0 if len(statements) == 1 else 1
            return result

        conn = mock.MagicMock()
        conn.execute.side_effect = _execute
        _, clamp = mariadb._floored_node_hold_decrement(
            conn, NODE1, 4, 4096, 40)

        self.assertIn('held_cpus', statements[0])
        self.assertNotIn('used_cpus', statements[0])
        self.assertEqual('%s:held' % NODE1, clamp['counter'])


class FlooredHoldDecrementTestCase(base.ShakenFistTestCase):
    """held_* comes back guarded first and floored at zero on a miss."""

    def _run(self, guarded_rowcount, clamp_rowcount=1, row=None):
        statements = []

        def _execute(stmt, *args, **kwargs):
            text, _ = _compiled(stmt)
            statements.append(text)
            result = mock.MagicMock()
            result.first.return_value = row
            if not text.startswith('UPDATE'):
                result.rowcount = 0
            elif len([t for t in statements
                      if t.startswith('UPDATE')]) == 1:
                result.rowcount = guarded_rowcount
            else:
                result.rowcount = clamp_rowcount
            return result

        conn = mock.MagicMock()
        conn.execute.side_effect = _execute
        touched, clamp = mariadb._floored_node_hold_decrement(
            conn, NODE1, 4, 4096, 40)
        return touched, clamp, statements

    def test_the_ordinary_case_is_one_guarded_update(self):
        touched, clamp, statements = self._run(guarded_rowcount=1)
        self.assertTrue(touched)
        self.assertIsNone(clamp)
        self.assertEqual(1, len(statements))
        self.assertIn('scheduler_node_capacity.held_cpus >= ', statements[0])
        self.assertIn('held_cpus=(scheduler_node_capacity.held_cpus - ',
                      statements[0])

    def test_used_counters_are_not_touched(self):
        # The placements a node is hosting are a different ledger from
        # the shapes booked on it, and a release of one must not credit
        # the other.
        _, _, statements = self._run(guarded_rowcount=1)
        self.assertNotIn('used_cpus', statements[0])

    def test_a_counter_already_too_low_is_clamped_rather_than_negative(self):
        # The reconciler recomputes held_* from the hold rows, so a
        # release racing a pass can find the counter already lower than
        # the room it is giving back. Going negative there would hand out
        # capacity that does not exist.
        row = _capacity_row(held_cpus=1, held_memory_mb=1024, held_disk_gb=10)
        touched, clamp, statements = self._run(guarded_rowcount=0, row=row)

        self.assertTrue(touched)
        self.assertIsNotNone(clamp)
        # The held_* label, not the bare node uuid: a move can clamp
        # both of a node row's ledgers and the two entries have to be
        # tellable apart.
        self.assertEqual('%s:held' % NODE1, clamp['counter'])
        self.assertEqual(3, clamp['shortfall_cpus'])
        self.assertEqual(3072, clamp['shortfall_memory_mb'])
        self.assertEqual(30, clamp['shortfall_disk_gb'])
        clamped = [t for t in statements if t.startswith('UPDATE')][-1]
        self.assertIn('greatest(%s, scheduler_node_capacity.held_cpus - ',
                      clamped)

    def test_a_node_with_no_capacity_row_is_not_a_clamp(self):
        touched, clamp, _ = self._run(guarded_rowcount=0, clamp_rowcount=0)
        self.assertFalse(touched)
        self.assertIsNone(clamp)


class ReleaseClaimHoldsTestCase(_HoldMixin, base.ShakenFistTestCase):
    """The guarded release transaction."""

    def _call(self, **kwargs):
        args = {'claim_uuid': str(CLAIM1), 'hold_uuids': [str(HOLD1)],
                'all_holds': False}
        args.update(kwargs)
        return mariadb._direct_release_claim_holds(**args)

    def test_an_empty_request_without_the_flag_is_refused(self):
        # proto3 cannot tell a repeated field left unset from one
        # explicitly empty, and releasing is destructive, so the wide
        # reading of an empty request must not be the default.
        router = _HoldRouter(hold_rows=[_hold_row()])
        self.assertRaises(ValueError, self._run, router, hold_uuids=[])
        self.assertEqual([], router.statements('DELETE'))

    def test_the_guard_refuses_before_anything_is_read(self):
        engine = mock.MagicMock()
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            self.assertRaises(
                ValueError, mariadb._direct_release_claim_holds,
                str(CLAIM1), [])
        engine.connect.assert_not_called()
        engine.begin.assert_not_called()

    def test_a_release_credits_the_node_and_deletes_the_row(self):
        router = _HoldRouter(hold_rows=[_hold_row(cpus=4, memory_mb=4096,
                                                  disk_gb=40)])
        result = self._run(router)

        self.assertTrue(result['success'], result['error'])
        self.assertEqual([str(HOLD1)],
                         [hold['uuid'] for hold in result['released']])
        [decrement] = router.of('UPDATE scheduler_node_capacity')
        text, params = _compiled(decrement)
        self.assertIn('held_cpus=(scheduler_node_capacity.held_cpus - ', text)
        self.assertEqual(NODE1, params['node_uuid_1'])
        self.assertEqual(1, len(router.of('DELETE FROM '
                                          'namespace_claim_holds')))

    def test_the_tables_are_taken_in_the_canonical_order(self):
        # namespace_claims, then the node rows, then the hold rows --
        # the same order a booking takes them in, which is what keeps a
        # release and a booking queueing rather than deadlocking.
        router = _HoldRouter(hold_rows=[_hold_row()])
        self.assertTrue(self._run(router)['success'])
        tables = [text.split()[1] if text.startswith('UPDATE')
                  else text.split()[2]
                  for text in router.transactional
                  if text.startswith(('UPDATE', 'DELETE'))]
        self.assertEqual(['namespace_claims', 'scheduler_node_capacity',
                          'namespace_claim_holds'], tables)

    def test_nothing_reads_inside_the_transaction_before_the_guard(self):
        # The ER_CHECKREAD invariant: a plain SELECT first establishes
        # the read view early and makes every later guarded UPDATE
        # against a contended row abort under
        # innodb_snapshot_isolation.
        router = _HoldRouter(hold_rows=[_hold_row()])
        self.assertTrue(self._run(router)['success'])
        self.assertTrue(router.transactional[0].startswith(
            'UPDATE namespace_claims'), router.transactional[0])

    def test_the_probes_run_outside_the_transaction(self):
        router = _HoldRouter(hold_rows=[_hold_row()])
        self._run(router)
        self.assertTrue(
            all(text.startswith('SELECT') for text in router.autocommit),
            router.autocommit)

    def test_the_claim_row_is_locked_but_not_charged(self):
        # A hold's room is not counted on the claim row, so the only
        # reason to touch it is the lock every writer of this claim's
        # holds takes first.
        router = _HoldRouter(hold_rows=[_hold_row()])
        self._run(router)
        [claim_update] = router.of('UPDATE namespace_claims')
        text, _ = _compiled(claim_update)
        self.assertIn('SET updated_at=now()', text)
        for column in ('used_cpus', 'limit_cpus'):
            self.assertNotIn(f'{column}=', text)

    def test_a_named_release_does_not_assert_the_hold_count(self):
        # Releasing named holds does not care whether somebody booked
        # another one; releasing all of them does.
        router = _HoldRouter(hold_rows=[_hold_row()])
        self._run(router)
        [claim_update] = router.of('UPDATE namespace_claims')
        text, _ = _compiled(claim_update)
        self.assertNotIn('count(*)', text)

    def test_releasing_everything_asserts_the_count_it_read(self):
        router = _HoldRouter(hold_rows=[_hold_row(), _hold_row(uuid=HOLD2)])
        result = self._run(router, hold_uuids=[], all_holds=True)

        self.assertEqual(2, len(result['released']))
        [claim_update] = router.of('UPDATE namespace_claims')
        text, params = _compiled(claim_update)
        self.assertIn('count(*)', text)
        self.assertIn(2, params.values())
        # And the read it counted against was unrestricted.
        [read] = [text for text, _ in router.executed
                  if text.startswith('SELECT')
                  and 'FROM namespace_claim_holds' in text]
        self.assertNotIn('uuid IN', read)

    def test_a_named_release_is_scoped_to_the_claim(self):
        # A uuid belonging to somebody else's claim reads as absent
        # rather than as a hold this caller may release.
        router = _HoldRouter(hold_rows=[_hold_row()])
        self._run(router)
        [read] = [text for text, _ in router.executed
                  if text.startswith('SELECT')
                  and 'FROM namespace_claim_holds' in text]
        self.assertIn('namespace_claim_holds.claim_uuid = %s', read)
        self.assertIn('namespace_claim_holds.uuid IN', read)

    def test_two_holds_on_one_node_are_credited_together(self):
        router = _HoldRouter(hold_rows=[
            _hold_row(cpus=4, memory_mb=4096, disk_gb=40),
            _hold_row(uuid=HOLD2, cpus=2, memory_mb=2048, disk_gb=20)])
        self._run(router, hold_uuids=[str(HOLD1), str(HOLD2)])

        [decrement] = router.of('UPDATE scheduler_node_capacity')
        params = _params(decrement)
        self.assertIn(6, params.values())
        self.assertIn(6144, params.values())

    def test_the_node_rows_are_taken_in_uuid_order(self):
        router = _HoldRouter(hold_rows=[
            _hold_row(uuid=HOLD1, node_uuid=NODE2),
            _hold_row(uuid=HOLD2, node_uuid=NODE1)])
        self._run(router, hold_uuids=[str(HOLD1), str(HOLD2)])

        charged = [_params(stmt)['node_uuid_1']
                   for stmt in router.of('UPDATE scheduler_node_capacity')]
        self.assertEqual([NODE1, NODE2], charged)

    def test_a_displaced_hold_credits_nothing_and_still_goes(self):
        router = _HoldRouter(hold_rows=[_hold_row(node_uuid=None)])
        result = self._run(router)

        self.assertEqual(1, len(result['released']))
        self.assertEqual([], router.statements(
            'UPDATE scheduler_node_capacity'))
        self.assertEqual(1, len(router.of('DELETE FROM '
                                          'namespace_claim_holds')))

    def test_nothing_to_release_opens_no_transaction(self):
        # A decrement here would credit a node for room no row holds any
        # more, which is what makes a repeat release harmful rather than
        # merely redundant.
        router = _HoldRouter(hold_rows=[])
        result = self._run(router)

        self.assertTrue(result['success'])
        self.assertEqual([], result['released'])
        self.assertEqual([], router.transactional)

    def test_a_clamped_decrement_is_reported_with_its_drift(self):
        router = _HoldRouter(hold_rows=[_hold_row(cpus=4, memory_mb=4096,
                                                  disk_gb=40)],
                             node_row=_capacity_row(held_cpus=1,
                                                    held_memory_mb=1024,
                                                    held_disk_gb=10),
                             rowcounts={'node_update': 0})
        result = self._run(router)

        self.assertTrue(result['success'], result['error'])
        self.assertTrue(result['clamped'])
        self.assertEqual(1, len(result['clamps']))
        self.assertEqual(3, result['clamps'][0]['shortfall_cpus'])

    def test_a_row_that_vanished_under_the_release_retries_and_gives_up(self):
        router = _HoldRouter(hold_rows=[_hold_row()],
                             rowcounts={'hold_delete': 0})
        result = self._run(router)

        self.assertFalse(result['success'])
        self.assertIn('kept changing', result['error'])
        self.assertEqual([], result['released'])
        self.assertEqual(
            mariadb._CLAIM_STALE_MAX_ATTEMPTS,
            len(router.of('DELETE FROM namespace_claim_holds')))

    def test_a_claim_whose_row_is_gone_still_releases_its_orphans(self):
        # The room is charged to real nodes, a claim uuid is never
        # reused, and nothing can book against a claim that is not
        # there, so there is no row to lock and no race to lose.
        router = _HoldRouter(claim=None, hold_rows=[_hold_row()])
        result = self._run(router)

        self.assertTrue(result['success'], result['error'])
        self.assertEqual(1, len(result['released']))
        self.assertEqual([], router.statements('UPDATE namespace_claims'))
        self.assertTrue(router.transactional[0].startswith(
            'UPDATE scheduler_node_capacity'), router.transactional[0])

    def test_a_malformed_uuid_is_an_error(self):
        router = _HoldRouter(hold_rows=[_hold_row()])
        for kwargs in ({'claim_uuid': 'not-a-uuid'},
                       {'hold_uuids': ['not-a-uuid']}):
            result = self._run(router, **kwargs)
            self.assertFalse(result['success'])
            self.assertIn('malformed uuid', result['error'])

    def test_a_database_error_is_a_failure_and_not_a_silent_release(self):
        router = _HoldRouter(hold_rows=[_hold_row()])
        engine = mock.MagicMock()
        engine.connect.return_value.__enter__.return_value.execute \
            .side_effect = router.on('autocommit')
        engine.begin.side_effect = OperationalError(
            'UPDATE', {}, Exception('gone'))
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            result = mariadb._direct_release_claim_holds(
                str(CLAIM1), [str(HOLD1)])

        self.assertFalse(result['success'])
        self.assertIn('MariaDB error', result['error'])
        self.assertEqual([], result['released'])


class ShrinkReleaseSetTestCase(base.ShakenFistTestCase):
    """Which holds a shrink gives back, and in which order."""

    def _hold(self, uuid, cpus):
        return mariadb._hold_row_to_dict(
            _hold_row(uuid=uuid, cpus=cpus, memory_mb=1, disk_gb=1))

    def test_a_shrink_the_holds_fit_inside_releases_nothing(self):
        rows = [self._hold(HOLD1, 2), self._hold(HOLD2, 2)]
        self.assertEqual([], mariadb._holds_a_shrink_releases(
            rows, {'cpus': 4, 'memory_mb': 100, 'disk_gb': 100}, {'cpus'}))

    def test_the_most_recently_booked_hold_goes_first(self):
        rows = [self._hold(HOLD1, 2), self._hold(HOLD2, 2)]
        releasing = mariadb._holds_a_shrink_releases(
            rows, {'cpus': 2, 'memory_mb': 100, 'disk_gb': 100}, {'cpus'})
        self.assertEqual([str(HOLD2)], [row['uuid'] for row in releasing])

    def test_it_stops_as_soon_as_the_claim_fits(self):
        rows = [self._hold(UUID(int=index), 1) for index in range(1, 6)]
        releasing = mariadb._holds_a_shrink_releases(
            rows, {'cpus': 3, 'memory_mb': 100, 'disk_gb': 100}, {'cpus'})
        self.assertEqual([str(UUID(int=5)), str(UUID(int=4))],
                         [row['uuid'] for row in releasing])

    def test_a_shrink_to_nothing_releases_everything(self):
        rows = [self._hold(HOLD1, 2), self._hold(HOLD2, 2)]
        releasing = mariadb._holds_a_shrink_releases(
            rows, {'cpus': 0, 'memory_mb': 100, 'disk_gb': 100}, {'cpus'})
        self.assertEqual(2, len(releasing))

    def test_only_the_dimensions_being_shrunk_are_considered(self):
        # Releasing a booking to correct a dimension nobody touched
        # would be the database deciding something the operator did not
        # ask for.
        rows = [self._hold(HOLD1, 2)]
        self.assertEqual([], mariadb._holds_a_shrink_releases(
            rows, {'cpus': 4, 'memory_mb': 0, 'disk_gb': 0}, {'cpus'}))


class ClaimDeleteReleaseTestCase(_HoldMixin, base.ShakenFistTestCase):
    """Deleting a claim gives its bookings back in the same transaction."""

    def _call(self, **kwargs):
        args = {'claim_uuid': str(CLAIM1)}
        args.update(kwargs)
        return mariadb._direct_delete_namespace_claim(**args)

    def test_the_holds_go_with_the_claim(self):
        router = _HoldRouter(hold_rows=[_hold_row(cpus=4, memory_mb=4096,
                                                  disk_gb=40)],
                             cluster_row=_capacity_row())
        result = self._run(router)

        self.assertTrue(result['deleted'], result['error'])
        self.assertEqual([str(HOLD1)],
                         [hold['uuid'] for hold in result['released_holds']])
        [decrement] = router.of('UPDATE scheduler_node_capacity')
        text, _ = _compiled(decrement)
        self.assertIn('held_cpus=(scheduler_node_capacity.held_cpus - ', text)
        self.assertEqual(1, len(router.of('DELETE FROM '
                                          'namespace_claim_holds')))

    def test_the_release_is_in_the_transaction_that_removes_the_row(self):
        # One transaction, in the canonical order: the singleton, the
        # claim row, then the node rows and the hold rows. A hold that
        # outlived its claim would be room charged to a node with
        # nothing left to account for it.
        router = _HoldRouter(hold_rows=[_hold_row()],
                             cluster_row=_capacity_row())
        self._run(router)
        tables = []
        for text in router.transactional:
            if text.startswith('UPDATE'):
                tables.append(text.split()[1])
            elif text.startswith('DELETE'):
                tables.append(text.split()[2])
        self.assertEqual(['cluster_capacity', 'namespace_claims',
                          'scheduler_node_capacity',
                          'namespace_claim_holds'], tables)

    def test_the_claim_delete_asserts_the_hold_count_it_read(self):
        # A booking that landed between the probe and here would
        # otherwise outlive the claim it belongs inside.
        router = _HoldRouter(hold_rows=[_hold_row()],
                             cluster_row=_capacity_row())
        self._run(router)
        [delete] = router.of('DELETE FROM namespace_claims')
        text, params = _compiled(delete)
        self.assertIn('count(*)', text)
        self.assertIn(1, params.values())

    def test_a_claim_with_no_holds_touches_no_hold_row(self):
        router = _HoldRouter(hold_rows=[], cluster_row=_capacity_row())
        result = self._run(router)

        self.assertTrue(result['deleted'])
        self.assertEqual([], result['released_holds'])
        self.assertEqual([], router.statements(
            'UPDATE scheduler_node_capacity'))
        self.assertEqual([], router.statements(
            'DELETE FROM namespace_claim_holds'))

    def test_an_expired_claims_holds_are_released_too(self):
        # Its limits are already out of claimed_*, but held_* is a
        # per-node counter and the node is charged until the booking
        # stops existing.
        router = _HoldRouter(claim=_claim_row(state='expired'),
                             hold_rows=[_hold_row()],
                             cluster_row=_capacity_row())
        result = self._run(router)

        self.assertTrue(result['deleted'])
        self.assertEqual(1, len(result['released_holds']))
        self.assertEqual(0, result['returned_cpus'])

    def test_a_clamped_hold_decrement_is_reported_as_clamped(self):
        router = _HoldRouter(hold_rows=[_hold_row(cpus=4)],
                             cluster_row=_capacity_row(),
                             node_row=_capacity_row(held_cpus=1),
                             rowcounts={'node_update': 0})
        result = self._run(router)

        self.assertTrue(result['deleted'], result['error'])
        self.assertTrue(result['clamped'])


class ShrinkReleaseStatementTestCase(_HoldMixin, base.ShakenFistTestCase):
    """A shrink's releases ride in the transaction that lowers the limit."""

    def _call(self, **kwargs):
        args = {'claim_uuid': str(CLAIM1), 'fields': ['limit_cpus'],
                'limit_cpus': 4, 'limit_memory_mb': 0, 'limit_disk_gb': 0,
                'expires_in_seconds': 0}
        args.update(kwargs)
        return mariadb._direct_update_namespace_claim(**args)

    def test_a_shrink_releases_the_newest_hold_and_credits_its_node(self):
        router = _HoldRouter(
            claim=_claim_row(limit_cpus=16, used_cpus=0),
            cluster_row=_capacity_row(),
            hold_rows=[_hold_row(uuid=HOLD1, cpus=4),
                       _hold_row(uuid=HOLD2, cpus=4)])
        result = self._run(router, limit_cpus=4)

        self.assertTrue(result['updated'], result['error'])
        self.assertEqual([str(HOLD2)],
                         [hold['uuid'] for hold in result['released_holds']])
        [decrement] = router.of('UPDATE scheduler_node_capacity')
        text, _ = _compiled(decrement)
        self.assertIn('held_cpus=(scheduler_node_capacity.held_cpus - ', text)

    def test_the_limit_change_and_the_releases_are_one_transaction(self):
        # A shrink that lowered the limit in one transaction and
        # released the bookings in another would leave a window in which
        # the claim was over its new limit with nothing to show for it.
        router = _HoldRouter(
            claim=_claim_row(limit_cpus=16, used_cpus=0),
            cluster_row=_capacity_row(),
            hold_rows=[_hold_row(uuid=HOLD1, cpus=8)])
        self._run(router, limit_cpus=4)

        tables = []
        for text in router.transactional:
            if text.startswith('UPDATE'):
                tables.append(text.split()[1])
            elif text.startswith('DELETE'):
                tables.append(text.split()[2])
        self.assertEqual(['cluster_capacity', 'namespace_claims',
                          'scheduler_node_capacity',
                          'namespace_claim_holds'], tables)

    def test_the_claim_update_asserts_what_will_be_left(self):
        # The holds are deleted after this statement, so the sum it has
        # to assert is over the ones that will still be there -- against
        # the new limit, as a literal, because the column it would
        # otherwise read is the one being replaced.
        router = _HoldRouter(
            claim=_claim_row(limit_cpus=16, used_cpus=0),
            cluster_row=_capacity_row(),
            hold_rows=[_hold_row(uuid=HOLD1, cpus=8)])
        self._run(router, limit_cpus=4)

        [claim_update] = router.of('UPDATE namespace_claims')
        text, params = _compiled(claim_update)
        where = ' '.join(text.split('WHERE', 1)[1].split())
        self.assertIn('coalesce((SELECT sum(namespace_claim_holds.cpus)',
                      where)
        self.assertIn('namespace_claim_holds.uuid NOT IN', where)
        # The shrink floor is still used_* and is still there.
        self.assertIn('namespace_claims.used_cpus <= ', where)
        self.assertIn(4, params.values())

    def test_a_shrink_the_holds_fit_inside_changes_no_hold(self):
        router = _HoldRouter(
            claim=_claim_row(limit_cpus=16, used_cpus=0),
            cluster_row=_capacity_row(),
            hold_rows=[_hold_row(uuid=HOLD1, cpus=2)])
        result = self._run(router, limit_cpus=4)

        self.assertTrue(result['updated'], result['error'])
        self.assertEqual([], result['released_holds'])
        self.assertEqual([], router.statements(
            'DELETE FROM namespace_claim_holds'))
        self.assertEqual([], router.statements(
            'UPDATE scheduler_node_capacity'))

    def test_a_grow_reads_no_hold_and_guards_no_sum(self):
        router = _HoldRouter(claim=_claim_row(limit_cpus=4),
                             cluster_row=_capacity_row(),
                             hold_rows=[_hold_row(uuid=HOLD1, cpus=2)])
        result = self._run(router, limit_cpus=8)

        self.assertTrue(result['updated'], result['error'])
        self.assertEqual([], result['released_holds'])
        self.assertEqual(
            [], [text for text, _ in router.executed
                 if text.startswith('SELECT')
                 and 'FROM namespace_claim_holds' in text])

    def test_the_shrink_floor_still_refuses_a_shrink_below_usage(self):
        # Raising the floor to used + held was rejected: returning
        # capacity must not be harder than taking it. The floor itself
        # is untouched, and a shrink under used_* is still below_usage
        # rather than a release.
        router = _HoldRouter(
            claim=_claim_row(limit_cpus=16, used_cpus=8),
            cluster_row=_capacity_row(),
            hold_rows=[_hold_row(uuid=HOLD1, cpus=4)],
            rowcounts={'claim_update': 0})
        result = self._run(router, limit_cpus=4)

        self.assertFalse(result['updated'])
        self.assertEqual('below_usage', result['refused_reason'])
        self.assertEqual([], result['released_holds'])
        self.assertEqual([], router.statements(
            'DELETE FROM namespace_claim_holds'))


class HoldResidueTestCase(base.ShakenFistTestCase):
    """What of a booking is in its node's held_* counters.

    One quantity with two renderings in the tree, and this is the
    Python one: the other is the projection the reconciler's fold uses,
    which restates these counters from the hold rows on every pass. The
    live suite is what proves the two agree against a real server; what
    this says is that the Python side means what the other one does.
    """

    def test_an_unconsumed_booking_holds_its_whole_size(self):
        row = mariadb._hold_row_to_dict(
            _hold_row(cpus=8, memory_mb=8192, disk_gb=80))
        self.assertEqual(mariadb._hold_size(row),
                         mariadb._hold_residue(row, None))

    def test_a_consumed_booking_holds_what_its_instance_did_not_take(self):
        row = mariadb._hold_row_to_dict(
            _hold_row(cpus=8, memory_mb=8192, disk_gb=80,
                      instance_uuid=INST1))
        self.assertEqual(
            {'cpus': 6, 'memory_mb': 6144, 'disk_gb': 60},
            mariadb._hold_residue(
                row, {'cpus': 2, 'memory_mb': 2048, 'disk_gb': 20}))

    def test_an_instance_grown_past_its_booking_holds_nothing(self):
        # Per dimension, so a booking an instance has outgrown on one
        # axis still holds what it has left on the others, and none of
        # them can go negative and cancel out another booking's room.
        row = mariadb._hold_row_to_dict(
            _hold_row(cpus=4, memory_mb=4096, disk_gb=40,
                      instance_uuid=INST1))
        self.assertEqual(
            {'cpus': 0, 'memory_mb': 1024, 'disk_gb': 0},
            mariadb._hold_residue(
                row, {'cpus': 8, 'memory_mb': 3072, 'disk_gb': 40}))

    def test_a_booking_whose_instance_is_gone_holds_its_whole_size(self):
        # Which is the answer the fold's LEFT JOIN and COALESCE give it
        # too: nothing is drawing on the booking, so the node is
        # charged for all of it again.
        row = mariadb._hold_row_to_dict(
            _hold_row(cpus=8, instance_uuid=INST1))
        self.assertEqual(8, mariadb._hold_residue(row, None)['cpus'])


class HoldConsumptionReadTestCase(base.ShakenFistTestCase):
    """The read that turns consuming instances into their allocations."""

    def _run(self, router, rows):
        engine = mock.MagicMock()
        autocommit = mock.MagicMock()
        autocommit.execute.side_effect = router.on('autocommit')
        engine.connect.return_value.__enter__.return_value = autocommit
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            consumed = mariadb._read_hold_consumption(rows)
        return consumed, engine

    def test_a_set_with_nothing_consumed_opens_no_connection(self):
        # Which is what keeps an ordinary release exactly the
        # statements it has always been: no hold in the set names an
        # instance, so there is nothing to ask about.
        router = _HoldRouter()
        rows = [mariadb._hold_row_to_dict(_hold_row())]
        consumed, engine = self._run(router, rows)

        self.assertEqual({}, consumed)
        engine.connect.assert_not_called()
        self.assertEqual([], router.executed)

    def test_the_read_names_only_the_consuming_instances(self):
        router = _HoldRouter(instance_rows=[_instance_row()])
        rows = [mariadb._hold_row_to_dict(_hold_row(instance_uuid=INST1)),
                mariadb._hold_row_to_dict(_hold_row(uuid=HOLD2))]
        consumed, _ = self._run(router, rows)

        [read] = router.of('SELECT')
        text, params = _compiled(read)
        self.assertIn('FROM instances', text)
        [named] = [value for value in params.values()
                   if isinstance(value, (list, tuple))]
        self.assertEqual([INST1], list(named))
        self.assertEqual({str(INST1): {'cpus': 2, 'memory_mb': 2048,
                                       'disk_gb': 20}}, consumed)

    def test_an_instance_that_is_gone_is_absent_from_the_map(self):
        router = _HoldRouter()
        rows = [mariadb._hold_row_to_dict(_hold_row(instance_uuid=INST1))]
        consumed, _ = self._run(router, rows)

        self.assertEqual({}, consumed)
        self.assertEqual(1, len(router.of('SELECT')))

    def test_the_disk_request_is_summed_from_the_spec_text(self):
        instance = _instance_row()
        instance.disk_spec = json.dumps(
            [{'size': 20}, {'size': 8}, {'base': 'cirros'}])
        router = _HoldRouter(instance_rows=[instance])
        rows = [mariadb._hold_row_to_dict(_hold_row(instance_uuid=INST1))]
        consumed, _ = self._run(router, rows)

        self.assertEqual(28, consumed[str(INST1)]['disk_gb'])

    def test_an_unreadable_disk_spec_counts_as_no_disk(self):
        # The answer the fold's JSON_TYPE guard gives it, so the
        # booking keeps its whole disk booked rather than the two
        # halves of the ledger disagreeing about one instance.
        instance = _instance_row()
        instance.disk_spec = 'not json at all'
        router = _HoldRouter(instance_rows=[instance])
        rows = [mariadb._hold_row_to_dict(_hold_row(instance_uuid=INST1))]
        consumed, _ = self._run(router, rows)

        self.assertEqual(0, consumed[str(INST1)]['disk_gb'])


class ConsumedHoldReleaseTestCase(_HoldMixin, base.ShakenFistTestCase):
    """What a release gives a node back for a booking an instance took.

    The consuming instance's request left held_* when it was admitted
    and is in used_*, which a release of the booking does not touch, so
    the credit is the booking's residue. These assert it on the amounts
    the statements carry; the live suite asserts the resulting counters
    against the fold that recomputes them.
    """

    def _call(self, **kwargs):
        args = {'claim_uuid': str(CLAIM1), 'hold_uuids': [str(HOLD1)],
                'all_holds': False}
        args.update(kwargs)
        return mariadb._direct_release_claim_holds(**args)

    def _decrement(self, router):
        [decrement] = router.of('UPDATE scheduler_node_capacity')
        return _params(decrement)

    def test_a_consumed_bookings_credit_is_its_residue(self):
        router = _HoldRouter(
            hold_rows=[_hold_row(cpus=8, memory_mb=8192, disk_gb=80,
                                 instance_uuid=INST1)],
            instance_rows=[_instance_row(cpus=2, memory_mb=2048,
                                         disk_gb=20)])
        result = self._run(router)

        self.assertTrue(result['success'], result['error'])
        params = self._decrement(router)
        self.assertEqual([6, 6144, 60],
                         [params['held_cpus_1'], params['held_memory_mb_1'],
                          params['held_disk_gb_1']])

    def test_an_unconsumed_bookings_credit_is_the_whole_size(self):
        # The statements an unconsumed release issues are the
        # statements it has always issued, down to the amounts: the
        # residue arithmetic cannot change a path it does not apply to.
        router = _HoldRouter(
            hold_rows=[_hold_row(cpus=8, memory_mb=8192, disk_gb=80)])
        self.assertTrue(self._run(router)['success'])

        self.assertEqual(
            ['SELECT namespace_claim_holds', 'SELECT namespace_claims',
             'UPDATE namespace_claims', 'UPDATE scheduler_node_capacity',
             'DELETE FROM namespace_claim_holds'],
            _statement_shapes([text for text, _ in router.executed]))
        params = self._decrement(router)
        self.assertEqual([8, 8192, 80],
                         [params['held_cpus_1'], params['held_memory_mb_1'],
                          params['held_disk_gb_1']])

    def test_two_bookings_on_one_node_credit_their_residues_together(self):
        # The per-node total is what the statement carries, and each
        # booking contributes what it still holds rather than its size.
        router = _HoldRouter(
            hold_rows=[_hold_row(uuid=HOLD1, cpus=8, instance_uuid=INST1),
                       _hold_row(uuid=HOLD2, cpus=4)],
            instance_rows=[_instance_row(cpus=2)])
        self.assertTrue(self._run(router, hold_uuids=[
            str(HOLD1), str(HOLD2)])['success'])

        self.assertEqual(10, self._decrement(router)['held_cpus_1'])

    def test_a_fully_consumed_booking_still_takes_the_node_lock(self):
        # Decrementing by nothing is deliberate. The statement is what
        # takes that node's capacity row lock, and the two statements
        # which end a consumption rely on a release holding it before
        # the hold row moves.
        router = _HoldRouter(
            hold_rows=[_hold_row(cpus=2, memory_mb=2048, disk_gb=20,
                                 instance_uuid=INST1)],
            instance_rows=[_instance_row()])
        self.assertTrue(self._run(router)['success'])

        params = self._decrement(router)
        self.assertEqual([0, 0, 0],
                         [params['held_cpus_1'], params['held_memory_mb_1'],
                          params['held_disk_gb_1']])

    def test_no_clamp_is_reported_where_none_is_due(self):
        # The over-decrement this arithmetic replaces drove the counter
        # under and reported a clamp for it, which a reader could have
        # learned to expect. A credit the node can cover reports
        # nothing.
        router = _HoldRouter(
            hold_rows=[_hold_row(cpus=8, memory_mb=8192, disk_gb=80,
                                 instance_uuid=INST1)],
            instance_rows=[_instance_row()])
        result = self._run(router)

        self.assertFalse(result['clamped'])
        self.assertEqual([], result['clamps'])
        self.assertEqual(
            [], [text for text, _ in router.executed
                 if 'greatest(' in text])

    def test_the_allocation_read_runs_outside_the_transaction(self):
        router = _HoldRouter(
            hold_rows=[_hold_row(cpus=8, instance_uuid=INST1)],
            instance_rows=[_instance_row()])
        self._run(router)

        self.assertEqual(
            [], [text for text in router.transactional
                 if text.startswith('SELECT')])
        self.assertEqual(
            1, len([text for text in router.autocommit
                    if 'instances.disk_spec' in text]))


class ConsumedHoldClaimDeleteTestCase(_HoldMixin, base.ShakenFistTestCase):
    """A claim delete ends a consumed booking too.

    It does not filter consumed rows out of the set it hands over -- a
    booking ends with its claim whether an instance is drawing on it or
    not -- so it has to credit the residue as well.
    """

    def _call(self, **kwargs):
        args = {'claim_uuid': str(CLAIM1)}
        args.update(kwargs)
        return mariadb._direct_delete_namespace_claim(**args)

    def test_a_claim_delete_credits_the_residue(self):
        router = _HoldRouter(
            hold_rows=[_hold_row(cpus=8, memory_mb=8192, disk_gb=80,
                                 instance_uuid=INST1)],
            instance_rows=[_instance_row()],
            cluster_row=_capacity_row())
        result = self._run(router)

        self.assertTrue(result['deleted'], result['error'])
        [decrement] = router.of('UPDATE scheduler_node_capacity')
        params = _params(decrement)
        self.assertEqual([6, 6144, 60],
                         [params['held_cpus_1'], params['held_memory_mb_1'],
                          params['held_disk_gb_1']])


class ConsumedHoldShrinkTestCase(_HoldMixin, base.ShakenFistTestCase):
    """A shrink gives a consumed booking back net of its consumer."""

    def _call(self, **kwargs):
        args = {'claim_uuid': str(CLAIM1), 'fields': ['limit_cpus'],
                'limit_cpus': 4, 'limit_memory_mb': 0, 'limit_disk_gb': 0,
                'expires_in_seconds': 0}
        args.update(kwargs)
        return mariadb._direct_update_namespace_claim(**args)

    def test_a_shrink_credits_the_residue(self):
        router = _HoldRouter(
            claim=_claim_row(limit_cpus=16, used_cpus=0),
            cluster_row=_capacity_row(),
            hold_rows=[_hold_row(uuid=HOLD1, cpus=4),
                       _hold_row(uuid=HOLD2, cpus=8, instance_uuid=INST1)],
            instance_rows=[_instance_row(cpus=2)])
        result = self._run(router, limit_cpus=4)

        self.assertEqual([str(HOLD2)],
                         [hold['uuid'] for hold in result['released_holds']])
        [decrement] = router.of('UPDATE scheduler_node_capacity')
        self.assertEqual(6, _params(decrement)['held_cpus_1'])

    def test_a_shrink_weighs_the_whole_size_against_the_claim(self):
        # The claim side is deliberately unchanged: a booking is room
        # inside its claim's limits for its whole life, consumed or
        # not, so which bookings a shrink has to give back is decided
        # from their sizes. Only the node credit is net of a consumer.
        router = _HoldRouter(
            claim=_claim_row(limit_cpus=16, used_cpus=0),
            cluster_row=_capacity_row(),
            hold_rows=[_hold_row(uuid=HOLD1, cpus=8, instance_uuid=INST1)],
            instance_rows=[_instance_row(cpus=2)])
        result = self._run(router, limit_cpus=6)

        # A residue of 6 would have fitted the new limit of 6 and
        # released nothing; the booking's size of 8 does not.
        self.assertEqual([str(HOLD1)],
                         [hold['uuid'] for hold in result['released_holds']])


class HoldReleaseGrpcTestCase(base.ShakenFistTestCase):
    """The client and server sides of the release RPC."""

    def setUp(self):
        super().setUp()
        self.stub = mock.MagicMock()
        patcher = mock.patch('shakenfist.mariadb._get_database_stub',
                             return_value=self.stub)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_release_carries_its_rows_and_clamps_back(self):
        self.stub.ReleaseNamespaceClaimHolds.return_value = \
            database_pb2.ReleaseNamespaceClaimHoldsReply(
                success=True, released=[
                    database_pb2.NamespaceClaimHold(
                        uuid=str(HOLD1), claim_uuid=str(CLAIM1),
                        namespace='ci-1', cpus=4, node_uuid=str(NODE1))],
                clamped=True, clamps=[
                    database_pb2.CapacityClampDetail(
                        counter=str(NODE1), shortfall_cpus=3)])

        result = mariadb._grpc_release_claim_holds(
            str(CLAIM1), [str(HOLD1)])

        self.assertTrue(result['success'])
        self.assertEqual(str(HOLD1), result['released'][0]['uuid'])
        self.assertTrue(result['clamped'])
        self.assertEqual(3, result['clamps'][0]['shortfall_cpus'])
        request = self.stub.ReleaseNamespaceClaimHolds.call_args[0][0]
        self.assertEqual([str(HOLD1)], list(request.hold_uuids))
        self.assertFalse(request.all_holds)

    def test_asking_for_all_sets_the_flag_rather_than_sending_nothing(self):
        self.stub.ReleaseNamespaceClaimHolds.return_value = \
            database_pb2.ReleaseNamespaceClaimHoldsReply(success=True)
        mariadb._grpc_release_claim_holds(str(CLAIM1), [], all_holds=True)
        request = self.stub.ReleaseNamespaceClaimHolds.call_args[0][0]
        self.assertEqual([], list(request.hold_uuids))
        self.assertTrue(request.all_holds)

    def test_an_empty_request_never_reaches_the_wire(self):
        self.assertRaises(ValueError, mariadb._grpc_release_claim_holds,
                          str(CLAIM1), [])
        self.stub.ReleaseNamespaceClaimHolds.assert_not_called()

    def test_an_unreachable_database_is_a_failed_release(self):
        self.stub.ReleaseNamespaceClaimHolds.side_effect = \
            exceptions.DatabaseUnavailable('down')
        result = mariadb._grpc_release_claim_holds(str(CLAIM1), [str(HOLD1)])
        self.assertFalse(result['success'])
        self.assertEqual([], result['released'])

    def test_an_update_carries_its_released_holds_back(self):
        self.stub.UpdateNamespaceClaim.return_value = \
            database_pb2.UpdateNamespaceClaimReply(
                success=True, updated=True, released_holds=[
                    database_pb2.NamespaceClaimHold(
                        uuid=str(HOLD1), node_uuid=str(NODE1))])
        result = mariadb._grpc_update_namespace_claim(
            str(CLAIM1), ['limit_cpus'], 4, 0, 0, 0)
        self.assertEqual(str(HOLD1), result['released_holds'][0]['uuid'])

    def test_a_delete_carries_its_released_holds_back(self):
        self.stub.DeleteNamespaceClaim.return_value = \
            database_pb2.DeleteNamespaceClaimReply(
                success=True, deleted=True, released_holds=[
                    database_pb2.NamespaceClaimHold(
                        uuid=str(HOLD1), node_uuid=str(NODE1))])
        result = mariadb._grpc_delete_namespace_claim(str(CLAIM1))
        self.assertEqual(str(HOLD1), result['released_holds'][0]['uuid'])


class HoldReleaseServicerTestCase(base.ShakenFistTestCase):
    """The servicer handler behind the release RPC."""

    def setUp(self):
        super().setUp()
        self.service = database_main.DatabaseService.__new__(
            database_main.DatabaseService)
        self.service.monitor = mock.MagicMock()
        self.context = mock.MagicMock()

    def _released(self):
        return {
            'uuid': str(HOLD1), 'claim_uuid': str(CLAIM1),
            'namespace': 'ci-1', 'cpus': 4, 'memory_mb': 4096,
            'disk_gb': 40, 'node_uuid': str(NODE1),
            'displaced_from': '', 'instance_uuid': '',
            'created_at': 1799000000.0, 'updated_at': 1799000000.0,
        }

    def test_the_rows_and_the_clamps_both_reach_the_reply(self):
        with mock.patch(
                'shakenfist.mariadb._direct_release_claim_holds',
                return_value={
                    'success': True, 'error': '',
                    'released': [self._released()], 'clamped': True,
                    'clamps': [{'counter': '%s:held' % NODE1,
                                'shortfall_cpus': 3,
                                'shortfall_memory_mb': 0,
                                'shortfall_disk_gb': 0}]}) as released:
            reply = self.service.ReleaseNamespaceClaimHolds(
                database_pb2.ReleaseNamespaceClaimHoldsRequest(
                    claim_uuid=str(CLAIM1), hold_uuids=[str(HOLD1)]),
                self.context)

        self.assertEqual(str(HOLD1), reply.released[0].uuid)
        self.assertTrue(reply.clamped)
        self.assertEqual(3, reply.clamps[0].shortfall_cpus)
        released.assert_called_once_with(
            str(CLAIM1), [str(HOLD1)], all_holds=False)

    def test_an_empty_request_is_an_invalid_argument(self):
        reply = self.service.ReleaseNamespaceClaimHolds(
            database_pb2.ReleaseNamespaceClaimHoldsRequest(
                claim_uuid=str(CLAIM1)), self.context)
        self.assertFalse(reply.success)
        self.context.set_code.assert_called_once_with(
            grpc.StatusCode.INVALID_ARGUMENT)

    def test_an_update_reply_names_the_holds_a_shrink_released(self):
        with mock.patch(
                'shakenfist.mariadb._direct_update_namespace_claim',
                return_value={
                    'success': True, 'error': '', 'updated': True,
                    'refused_reason': '', 'dimensions': [], 'claim': None,
                    'released_holds': [self._released()]}):
            reply = self.service.UpdateNamespaceClaim(
                database_pb2.UpdateNamespaceClaimRequest(
                    uuid=str(CLAIM1), fields=['limit_cpus'], limit_cpus=4),
                self.context)
        self.assertEqual(str(HOLD1), reply.released_holds[0].uuid)

    def test_a_delete_reply_names_the_holds_it_released(self):
        with mock.patch(
                'shakenfist.mariadb._direct_delete_namespace_claim',
                return_value={
                    'success': True, 'error': '', 'deleted': True,
                    'returned_cpus': 0, 'returned_memory_mb': 0,
                    'returned_disk_gb': 0, 'clamped': False,
                    'released_holds': [self._released()]}):
            reply = self.service.DeleteNamespaceClaim(
                database_pb2.DeleteNamespaceClaimRequest(uuid=str(CLAIM1)),
                self.context)
        self.assertEqual(str(HOLD1), reply.released_holds[0].uuid)


class HoldReleaseDispatchTestCase(base.ShakenFistTestCase):
    """The public wrapper picks a tier and keeps the guard on both."""

    def test_a_release_dispatches_to_grpc_when_the_service_is_in_use(self):
        with mock.patch('shakenfist.mariadb._use_database_service',
                        return_value=True), \
                mock.patch('shakenfist.mariadb._grpc_release_claim_holds',
                           return_value=mariadb._empty_release_holds_result()
                           ) as released:
            mariadb.release_claim_holds(str(CLAIM1), [str(HOLD1)])
        released.assert_called_once_with(str(CLAIM1), [str(HOLD1)], False)

    def test_a_release_dispatches_direct_otherwise(self):
        with mock.patch('shakenfist.mariadb._use_database_service',
                        return_value=False), \
                mock.patch('shakenfist.mariadb._direct_release_claim_holds',
                           return_value=mariadb._empty_release_holds_result()
                           ) as released:
            mariadb.release_claim_holds(str(CLAIM1), all_holds=True)
        released.assert_called_once_with(str(CLAIM1), [], True)

    def test_an_empty_request_is_refused_before_either_tier(self):
        with mock.patch('shakenfist.mariadb._use_database_service',
                        return_value=False), \
                mock.patch('shakenfist.mariadb._direct_release_claim_holds'
                           ) as released:
            self.assertRaises(ValueError, mariadb.release_claim_holds,
                              str(CLAIM1))
        released.assert_not_called()


class ClaimReleaseHoldsTestCase(base.ShakenFistTestCase):
    """NamespaceClaim.release_holds(), and the events a release leaves."""

    def setUp(self):
        super().setUp()
        self.claim = namespace_claim.NamespaceClaim({
            'uuid': str(CLAIM1), 'namespace': 'ci-1', 'version': 1})
        events = mock.patch.object(
            namespace_claim.NamespaceClaim, 'add_event')
        self.add_event = events.start()
        self.addCleanup(events.stop)

    def _hold(self):
        return {
            'uuid': str(HOLD1), 'claim_uuid': str(CLAIM1),
            'namespace': 'ci-1', 'cpus': 4, 'memory_mb': 4096,
            'disk_gb': 40, 'node_uuid': str(NODE1),
            'displaced_from': '', 'instance_uuid': '',
            'created_at': 1799000000.0, 'updated_at': 1799000000.0,
        }

    def test_a_release_is_recorded_against_the_claim(self):
        with mock.patch('shakenfist.mariadb.release_claim_holds',
                        return_value={
                            'success': True, 'error': '',
                            'released': [self._hold()], 'clamped': False,
                            'clamps': []}):
            released = self.claim.release_holds([str(HOLD1)])

        self.assertEqual(1, len(released))
        extra = self.add_event.call_args[1]['extra']
        self.assertEqual(str(HOLD1), extra['holds'][0]['uuid'])
        self.assertEqual(str(NODE1), extra['holds'][0]['node'])

    def test_releasing_nothing_records_nothing(self):
        with mock.patch('shakenfist.mariadb.release_claim_holds',
                        return_value=mariadb._empty_release_holds_result()):
            self.assertEqual([], self.claim.release_holds(all_holds=True))
        self.add_event.assert_not_called()

    def test_a_failed_release_raises_rather_than_reporting_room_back(self):
        with mock.patch('shakenfist.mariadb.release_claim_holds',
                        return_value={
                            'success': False, 'error': 'down',
                            'released': [], 'clamped': False, 'clamps': []}):
            self.assertRaises(exceptions.WriteException,
                              self.claim.release_holds, [str(HOLD1)])

    def test_a_shrinks_releases_are_evented_on_the_claim(self):
        with mock.patch('shakenfist.mariadb.update_namespace_claim',
                        return_value={
                            'success': True, 'error': '', 'updated': True,
                            'refused_reason': '', 'dimensions': [],
                            'claim': None,
                            'released_holds': [self._hold()]}):
            self.claim.update(limit_cpus=4, fields=['limit_cpus'])

        messages = [call[0][1] for call in self.add_event.call_args_list]
        self.assertIn('released shape holds to shrink the claim', messages)
        extra = self.add_event.call_args[1]['extra']
        self.assertEqual(str(HOLD1), extra['holds'][0]['uuid'])

    def test_an_update_that_released_nothing_events_only_the_update(self):
        with mock.patch('shakenfist.mariadb.update_namespace_claim',
                        return_value={
                            'success': True, 'error': '', 'updated': True,
                            'refused_reason': '', 'dimensions': [],
                            'claim': None, 'released_holds': []}):
            self.claim.update(limit_cpus=8, fields=['limit_cpus'])
        self.assertEqual(1, self.add_event.call_count)


class ConsumedHoldGuardTestCase(base.ShakenFistTestCase):
    """The one rendering of what a statement ending a consumption acts on."""

    def _where(self):
        stmt = sa.update(
            mariadb._get_namespace_claim_holds_table()).where(
                mariadb._consumed_hold_guard(
                    mariadb._hold_row_to_dict(
                        _hold_row(instance_uuid=INST1)),
                    INST1)).values(cpus=1)
        text, params = _compiled(stmt)
        return ' '.join(text.split('WHERE', 1)[1].split()), params

    def test_it_names_the_row_the_instance_and_the_node(self):
        # Every term is an identity test. The row alone would let a
        # release credit a booking which had moved to another node since
        # the probe read it, and the instance term is what makes a
        # second, concurrent release of one instance match nothing.
        where, _ = self._where()
        self.assertIn('namespace_claim_holds.uuid = %s', where)
        self.assertIn('namespace_claim_holds.instance_uuid = %s', where)
        self.assertIn('namespace_claim_holds.node_uuid = %s', where)

    def test_it_tests_no_capacity_at_all(self):
        # A consumption ending is not a capacity decision: the sizes
        # come from the row the probe already read, and a dimension test
        # here could only refuse to give back room that is owed.
        where, _ = self._where()
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertNotIn(f'namespace_claim_holds.{dimension} >=', where)

    def test_the_uuids_bind_as_the_row_says_they_are(self):
        _, params = self._where()
        self.assertIn(HOLD1, params.values())
        self.assertIn(INST1, params.values())
        self.assertIn(NODE1, params.values())


class ReleasedHoldTestCase(placement._PlacementMixin,
                           base.ShakenFistTestCase):
    """What a held instance's delete does to its booking.

    The arithmetic is asserted against a real server in
    test_mariadb_capacity_holds_live.py. What can only be asserted here
    is the shape of the statements and the order they run in: which
    amount moves, which row is guarded, and that the delete every
    unheld instance in the cluster takes is untouched by any of it.
    """

    def _call(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': '', 'cpus': 2, 'memory_mb': 2048, 'disk_gb': 20,
        }
        args.update(kwargs)
        return mariadb._direct_release_instance_placement(**args)

    def _router(self, **kwargs):
        args = {
            'claim': placement._claim_row(used_cpus=8),
            'reference_nodes': [NODE1],
            # A booking strictly larger than the instance on every
            # dimension, which is the case the arithmetic is easy to get
            # wrong in.
            'holds': [_hold_row(cpus=8, memory_mb=8192, disk_gb=80,
                                instance_uuid=INST1)],
        }
        args.update(kwargs)
        return placement._PlacementRouter(**args)

    def _node_updates(self, router):
        return [text for text in router.statements('UPDATE')
                if text.startswith('UPDATE scheduler_node_capacity')]

    def _credits(self, router):
        """The statements which put room back into held_*."""
        return [text for text in self._node_updates(router)
                if _HELD_CREDIT in text]

    def test_the_booking_is_returned_to_unconsumed_and_credited(self):
        router = self._router()
        result = self._run(router)

        self.assertTrue(result['released'])
        clears = router.statements('UPDATE namespace_claim_holds')
        self.assertEqual(1, len(clears))
        self.assertIn('instance_uuid=NULL', clears[0])
        self.assertIn('updated_at=now(6)', clears[0])
        self.assertEqual(1, len(self._credits(router)))

    def test_the_credit_is_the_request_and_not_the_booking(self):
        # The residue never left held_*, so crediting the booking's size
        # would charge the node that residue a second time on every
        # delete. The booking is 8/8192/80 and the instance 2/2048/20.
        router = self._router()
        self._run(router)

        credit = [stmt for stmt in router.of('UPDATE scheduler_node_capacity')
                  if _HELD_CREDIT in _compiled(stmt)[0]][0]
        text, params = _compiled(credit)
        self.assertIn(
            'held_memory_mb=(scheduler_node_capacity.held_memory_mb + %s)',
            text)
        self.assertIn(
            'held_disk_gb=(scheduler_node_capacity.held_disk_gb + %s)', text)
        self.assertEqual(
            [2, 2048, 20],
            [value for value in params.values() if isinstance(value, int)])

    def test_the_credit_leaves_used_and_demand_alone(self):
        # Two statements against one row, each moving its own triple:
        # the decrement gives used_* back and this gives held_* back, so
        # one statement moving both would move the node's total.
        router = self._router()
        self._run(router)

        credit = self._credits(router)[0]
        self.assertNotIn('used_cpus=', credit)
        self.assertNotIn('expected_demand=', credit)

    def test_the_reply_names_the_booking_as_unconsumed(self):
        # What the caller events. The row keeps its claim, its node and
        # its size -- it was not released -- and the empty instance is
        # what says it is available again.
        result = self._run(self._router())

        self.assertEqual(1, len(result['unconsumed_holds']))
        freed = result['unconsumed_holds'][0]
        self.assertEqual(str(HOLD1), freed['uuid'])
        self.assertEqual(str(CLAIM1), freed['claim_uuid'])
        self.assertEqual(str(NODE1), freed['node_uuid'])
        self.assertEqual('', freed['instance_uuid'])
        self.assertEqual((8, 8192, 80),
                         (freed['cpus'], freed['memory_mb'],
                          freed['disk_gb']))

    def test_the_booking_row_is_not_deleted(self):
        # Releasing the row would turn every delete-and-recreate into a
        # race the holder can lose, which is the thing a booking exists
        # to prevent.
        router = self._router()
        self._run(router)
        self.assertEqual([], [text for text, _ in router.executed
                              if text.startswith(
                                  'DELETE FROM namespace_claim_holds')])

    def test_the_clear_comes_after_the_node_decrement(self):
        # namespace_claim_holds is last in the canonical table order,
        # and the credit comes after the clear because that is what
        # makes it conditional on it. The credited row is already locked
        # by the decrement, so the second statement takes no new lock.
        router = self._router()
        self._run(router)

        self.assertEqual(
            ['UPDATE namespace_claims', 'UPDATE scheduler_node_capacity',
             'UPDATE namespace_claim_holds',
             'UPDATE scheduler_node_capacity',
             'SELECT scheduler_node_capacity',
             'DELETE FROM object_references'],
            _statement_shapes(router.transactional))

    def test_a_clear_that_matches_nothing_credits_nothing(self):
        # The booking ended under us between the probe and the
        # transaction's first lock. Whoever ended it has already taken
        # its room off the node, so a credit here would book that room
        # twice -- and the release itself still succeeds, because the
        # placement's own capacity did go back.
        router = self._router(rowcounts={'hold_clear': 0})
        result = self._run(router)

        self.assertTrue(result['released'])
        self.assertEqual([], result['unconsumed_holds'])
        self.assertEqual([], self._credits(router))

    def test_a_second_release_opens_no_transaction_at_all(self):
        # The instance_location rows are the record of what is charged,
        # so once they are gone there is nothing to release: no counter
        # moves, and the booking is not credited a second time. The
        # first release cleared instance_uuid, so the probe's hold read
        # -- which filters on it -- matches nothing the second time
        # round, which is what leaves this release with no work at all.
        router = self._router(reference_nodes=[], holds=[])
        result = self._run(router)

        self.assertFalse(result['released'])
        self.assertEqual([], result['unconsumed_holds'])
        self.assertEqual([], router.transactional)
        self.assertEqual([], router.statements('UPDATE'))

    def test_a_stranded_booking_is_cleared_with_no_placement_left(self):
        # Issue 5389's sibling: hard_delete()'s backstop exists for the
        # cases _delete_globally() can miss, and a booking consumed by
        # an instance with no surviving instance_location row is one of
        # them. Before this it was stranded -- instance_uuid stayed set,
        # so every read of a spendable booking filtered it out and the
        # room was owed to the claim but unspendable by it.
        router = self._router(reference_nodes=[])
        result = self._run(router)

        clears = router.statements('UPDATE namespace_claim_holds')
        self.assertEqual(1, len(clears))
        self.assertIn('instance_uuid=NULL', clears[0])
        self.assertEqual(1, len(result['unconsumed_holds']))
        self.assertEqual(
            str(HOLD1), result['unconsumed_holds'][0]['uuid'])
        self.assertEqual(
            '', result['unconsumed_holds'][0]['instance_uuid'])

    def test_a_stranded_booking_clear_moves_no_counter(self):
        # The reference rows are the sole authority for what is charged,
        # so with none left this must not credit held_* or decrement
        # used_*: the room may never have been charged at all. The
        # reconciler recomputes held_* from the row this corrected.
        router = self._router(reference_nodes=[])
        result = self._run(router)

        self.assertFalse(result['released'])
        self.assertEqual([], self._node_updates(router))
        self.assertEqual(
            [], [text for text in router.statements('UPDATE')
                 if text.startswith('UPDATE namespace_claims')])

    def test_a_stranded_booking_clear_opens_with_a_guarded_update(self):
        # The ER_CHECKREAD invariant holds on this path too: the hold
        # clear is itself a guarded UPDATE, so it is a legal first
        # statement and the probe's reads stay in autocommit.
        router = self._router(reference_nodes=[])
        self._run(router)

        self.assertEqual(
            ['UPDATE namespace_claim_holds'],
            _statement_shapes(router.transactional))

    def test_a_named_release_leaves_another_nodes_booking_alone(self):
        # A named release is a filter over the located rows, and with
        # nothing located it must not reach past the node it named --
        # the row and its charge always travel together. The probe's
        # hold read is therefore narrowed to that node rather than
        # asking about every node this instance booked on.
        router = self._router(reference_nodes=[])
        self._run(router, node_uuid=str(NODE2))

        reads = [text for text in router.autocommit
                 if 'FROM namespace_claim_holds' in text]
        self.assertEqual(1, len(reads))
        self.assertIn('node_uuid IN', reads[0])

    def test_an_unnamed_release_asks_about_every_node(self):
        # hard_delete()'s sweep names no node, and the booking it has to
        # find may be on a node this instance has no reference row for
        # -- which is the whole case. So the read is by instance uuid
        # alone, with no node filter to exclude it.
        router = self._router(reference_nodes=[])
        self._run(router)

        reads = [text for text in router.autocommit
                 if 'FROM namespace_claim_holds' in text]
        self.assertEqual(1, len(reads))
        self.assertNotIn('node_uuid IN', reads[0])

    def test_a_stranded_booking_clear_does_not_read_the_claim(self):
        # Nothing on this path decrements a claim's counters, and the
        # hold row names its own claim, so the branch select the charged
        # path needs is not issued here.
        router = self._router(reference_nodes=[])
        self._run(router)

        self.assertEqual(
            [], [text for text in router.autocommit
                 if 'FROM namespace_claims' in text])

    def test_the_booking_read_runs_outside_the_transaction(self):
        # The ER_CHECKREAD invariant: the transaction's first statement
        # must be a guarded or floored UPDATE, so this read belongs on
        # the probe connection beside the reference lookup.
        router = self._router()
        self._run(router)

        self.assertEqual(
            1, len([text for text in router.autocommit
                    if 'FROM namespace_claim_holds' in text]))
        self.assertEqual([], [text for text in router.transactional
                              if 'FROM namespace_claim_holds' in text])

    def test_the_read_is_scoped_to_the_instance_and_its_nodes(self):
        # A booking standing on another node is left to the release of
        # the placement which is actually there: the counter credited
        # has to be one this transaction is already moving.
        router = self._router()
        self._run(router)

        read = [stmt for stmt in router.of('SELECT')
                if 'FROM namespace_claim_holds' in _compiled(stmt)[0]][0]
        text, params = _compiled(read)
        self.assertIn('namespace_claim_holds.instance_uuid = %s', text)
        self.assertIn('namespace_claim_holds.node_uuid IN', text)
        self.assertIn(INST1, params.values())
        self.assertIn([NODE1], [value for value in params.values()
                                if isinstance(value, list)])

    def test_an_unclaimed_namespaces_delete_is_the_statements_it_always_was(
            self):
        # The path every ordinary delete in the cluster takes. A booking
        # lives inside a claim, so a namespace with no active one cannot
        # be holding any and its delete reads nothing extra: these are
        # the four statements it issued before bookings existed.
        router = self._router(claim=None)
        result = self._run(router)

        self.assertTrue(result['released'])
        self.assertEqual([], [text for text, _ in router.executed
                              if 'namespace_claim_holds' in text])
        self.assertEqual(
            ['UPDATE cluster_capacity', 'UPDATE scheduler_node_capacity',
             'SELECT scheduler_node_capacity',
             'DELETE FROM object_references'],
            _statement_shapes(router.transactional))

    def test_a_claimed_namespace_with_no_booking_writes_no_hold_row(self):
        # The other ordinary delete: a claim exists, so the read runs,
        # and nothing comes back. No hold statement and no credit.
        router = self._router(holds=[])
        result = self._run(router)

        self.assertTrue(result['released'])
        self.assertEqual([], result['unconsumed_holds'])
        self.assertEqual([], router.statements('UPDATE namespace_claim_holds'))
        self.assertEqual(1, len(self._node_updates(router)))


class MovedHoldTestCase(placement._PlacementMixin, base.ShakenFistTestCase):
    """What a move does to a booking the instance has already consumed."""

    def _call(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': str(NODE2), 'old_node_uuid': str(NODE1),
            'cpus': 2, 'memory_mb': 2048, 'disk_gb': 20,
            'demand_add': 1.0, 'target_load': 0.0, 'enforce': True,
            'placement_json': '{"node": "n"}',
        }
        args.update(kwargs)
        return mariadb._direct_admit_instance_placement(**args)

    def _router(self, **kwargs):
        args = {
            'claim': placement._claim_row(used_cpus=8),
            'node_row': placement._capacity_row(node_uuid=NODE2),
            'holds': [_hold_row(cpus=8, memory_mb=8192, disk_gb=80,
                                instance_uuid=INST1)],
        }
        args.update(kwargs)
        return placement._PlacementRouter(**args)

    def _held_moves(self, router):
        return [text for text in router.statements('UPDATE')
                if text.startswith('UPDATE scheduler_node_capacity')
                and 'held_cpus=' in text]

    def test_the_booking_follows_the_instance(self):
        router = self._router()
        result = self._run(router)

        self.assertTrue(result['admitted'],
                        f'{result["error"]} {result["failing_stage"]}')
        carries = router.of('UPDATE namespace_claim_holds')
        self.assertEqual(1, len(carries))
        text, params = _compiled(carries[0])
        self.assertIn('node_uuid=%s', text)
        self.assertIn('updated_at=now(6)', text)
        self.assertIn(NODE2, params.values())

    def test_the_residue_moves_and_not_the_whole_booking(self):
        # The request travels in the pair of node UPDATEs the move
        # already issues, so what is left for these two is the booking
        # less that request: 8/8192/80 less 2/2048/20.
        router = self._router()
        self._run(router)

        moves = [stmt for stmt in router.of('UPDATE scheduler_node_capacity')
                 if 'held_cpus=' in _compiled(stmt)[0]]
        self.assertEqual(2, len(moves))
        for stmt in moves:
            _, params = _compiled(stmt)
            self.assertEqual(
                {6, 6144, 60},
                {value for value in params.values()
                 if isinstance(value, int)})

    def test_the_carry_comes_after_both_node_rows(self):
        # The canonical table order again, and for the move it is what
        # keeps the carry from deadlocking against a concurrent booking
        # of the same claim and node. The two residue statements follow
        # the carry, because its rowcount is what makes them conditional.
        router = self._router()
        self._run(router)

        self.assertEqual(
            ['UPDATE scheduler_node_capacity',
             'UPDATE scheduler_node_capacity',
             'UPDATE namespace_claim_holds',
             'UPDATE scheduler_node_capacity',
             'UPDATE scheduler_node_capacity'],
            _statement_shapes([
                text for text in router.transactional
                if text.startswith('UPDATE scheduler_node_capacity')
                or text.startswith('UPDATE namespace_claim_holds')]))

    def test_one_node_gives_the_residue_up_and_the_other_takes_it(self):
        # Two statements, one per node, and the order between them is
        # the intra-table discipline the move's own pair of UPDATEs
        # keeps: two moves crossing between one pair of nodes must not
        # take the rows in opposite orders. Here the instance is moving
        # from the lower uuid to the higher, so the node giving the
        # residue up goes first; the reverse case is below.
        router = self._router()
        self._run(router)
        moves = self._held_moves(router)
        self.assertEqual(2, len(moves))
        self.assertIn(_HELD_DEBIT, moves[0])
        self.assertIn(_HELD_CREDIT, moves[1])

    def test_a_move_to_the_lower_uuid_reverses_the_pair(self):
        router = self._router(
            node_row=placement._capacity_row(node_uuid=NODE1),
            holds=[_hold_row(node_uuid=NODE2, cpus=8, memory_mb=8192,
                             disk_gb=80, instance_uuid=INST1)])
        self._run(router, node_uuid=str(NODE1), old_node_uuid=str(NODE2))
        moves = self._held_moves(router)
        self.assertEqual(2, len(moves))
        self.assertIn(_HELD_CREDIT, moves[0])
        self.assertIn(_HELD_DEBIT, moves[1])

    def test_a_carry_that_matches_nothing_moves_no_counter(self):
        # The booking ended under us: it has already been taken off the
        # old node by whoever ended it, and moving a residue it no
        # longer has would book room on the new node that nothing owes.
        router = self._router(rowcounts={'hold_carry': 0})
        result = self._run(router)

        self.assertTrue(result['admitted'])
        self.assertEqual([], self._held_moves(router))
        self.assertEqual([], result['carried_holds'])

    def test_a_booking_the_instance_exactly_fills_moves_no_counter(self):
        # Its residue is nothing, so there is no held_* room anywhere to
        # move -- but the row still has to follow the instance, or the
        # next reconcile pass books it back onto the old node.
        router = self._router(
            holds=[_hold_row(cpus=2, memory_mb=2048, disk_gb=20,
                             instance_uuid=INST1)])
        result = self._run(router)

        self.assertEqual(1, len(result['carried_holds']))
        self.assertEqual([], self._held_moves(router))

    def test_the_reply_names_the_booking_on_its_new_node(self):
        result = self._run(self._router())

        carried = result['carried_holds'][0]
        self.assertEqual(str(HOLD1), carried['uuid'])
        self.assertEqual(str(NODE2), carried['node_uuid'])
        # A move does not end a consumption, so the instance stays.
        self.assertEqual(str(INST1), carried['instance_uuid'])
        self.assertEqual((8, 8192, 80),
                         (carried['cpus'], carried['memory_mb'],
                          carried['disk_gb']))

    def test_a_create_looks_for_no_booking_to_carry(self):
        # The path every create in the cluster takes, held or not: there
        # is no old node, so there is nothing to carry and the probe
        # does not ask.
        router = self._router()
        result = self._run(router, old_node_uuid='')

        self.assertTrue(result['admitted'])
        self.assertEqual([], [text for text, _ in router.executed
                              if 'namespace_claim_holds' in text])
        self.assertEqual([], result['carried_holds'])

    def test_a_move_in_an_unclaimed_namespace_reads_nothing(self):
        # A booking can only be consumed under an active claim, so an
        # unclaimed namespace's move pays nothing for this at all.
        router = self._router(claim=None)
        self.assertTrue(self._run(router)['admitted'])
        self.assertEqual([], [text for text, _ in router.executed
                              if 'namespace_claim_holds' in text])

    # ------------------------------------------------------------------
    # A move which is also a consumption: the preflight redirect of a
    # held create onto a node which carries a fitting booking of its
    # own. Two bookings are in play and exactly one of them may end up
    # consumed -- two would have the pair of nodes charged one request
    # short for the life of the instance, in a state the reconciler's
    # own fold agrees with, so no agreement test can see it.
    # ------------------------------------------------------------------

    def test_a_consuming_move_returns_the_old_booking_and_takes_the_new(self):
        router = self._router()
        result = self._run(router, hold_uuid=str(HOLD2))

        self.assertTrue(result['admitted'],
                        f'{result["error"]} {result["failing_stage"]}')
        statements = router.statements('UPDATE namespace_claim_holds')
        self.assertEqual(2, len(statements))
        # One take, naming the consuming instance, and one return to
        # unconsumed. Neither is a carry: no statement moves a hold
        # row's node.
        self.assertEqual(
            1, len([text for text in statements
                    if 'instance_uuid=NULL' in text]))
        self.assertEqual(
            [], [text for text in statements if 'node_uuid=%s' in text])

    def test_a_consuming_move_carries_nothing(self):
        result = self._run(self._router(), hold_uuid=str(HOLD2))

        self.assertEqual([], result['carried_holds'])
        self.assertEqual(1, len(result['unconsumed_holds']))
        returned = result['unconsumed_holds'][0]
        self.assertEqual(str(HOLD1), returned['uuid'])
        # Returned where it stands, on the node being left, because
        # that is the node its holder booked it on.
        self.assertEqual(str(NODE1), returned['node_uuid'])
        self.assertEqual('', returned['instance_uuid'])

    def test_the_returned_booking_is_credited_the_request_not_its_size(self):
        # The booking's residue never left held_*, so the amount that
        # goes back is the instance's own request -- 2/2048/20 of an
        # 8/8192/80 booking. Crediting the size would charge the node
        # the residue twice, which is the defect step 4e2 fixed on the
        # release path.
        router = self._router()
        self._run(router, hold_uuid=str(HOLD2))

        credits = [text for text in self._held_moves(router)
                   if _HELD_CREDIT in text]
        self.assertEqual(1, len(credits))
        _, params = _compiled(
            [stmt for text, stmt in router.executed
             if text.startswith('UPDATE scheduler_node_capacity')
             and _HELD_CREDIT in text][0])
        self.assertEqual(
            {2, 2048, 20},
            {value for value in params.values() if isinstance(value, int)})

    def test_a_return_that_matches_nothing_credits_nothing(self):
        # The booking ended under us between the probe and the
        # transaction's first lock, exactly as a carry can: whoever
        # ended it has already taken its room off the node.
        router = self._router(rowcounts={'hold_clear': 0})
        result = self._run(router, hold_uuid=str(HOLD2))

        self.assertTrue(result['admitted'])
        self.assertEqual([], result['unconsumed_holds'])
        self.assertEqual(
            [], [text for text in self._held_moves(router)
                 if _HELD_CREDIT in text])

    def test_an_ordinary_move_still_carries(self):
        # The guard on the branch above: a move which consumes nothing
        # is the carry it always was.
        result = self._run(self._router())

        self.assertEqual(1, len(result['carried_holds']))
        self.assertEqual([], result['unconsumed_holds'])
