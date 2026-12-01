# Copyright 2026 Michael Still and contributors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Tests for the placement admission primitive.

Covers the pure retry-classification and denial-detail helpers, and the
SQL layer of _direct_admit_instance_placement() /
_direct_release_instance_placement() against mocked engines in the same
style as test_mariadb_capacity_reconcile.py: statement shapes are
verified by compiling what was executed, not by running it.

Execution against a real server -- where the guards actually bind, the
uuid forms actually have to match and the driver's rowcount semantics
actually matter -- is test_mariadb_capacity_admission_live.py.
"""

import ast
import inspect
import re
import textwrap
from types import SimpleNamespace
from unittest import mock
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import OperationalError

from shakenfist.daemons.database import main as database_main
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.protos import database_pb2
from shakenfist import scheduler
from shakenfist.tests import base
from shakenfist.tests import mock_mariadb as mock_mariadb_fixture


MYSQL_DIALECT = sa.dialects.mysql.dialect()

NODE1 = UUID('11111111-1111-1111-1111-111111111111')
NODE2 = UUID('22222222-2222-2222-2222-222222222222')
INST1 = UUID('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
CLAIM1 = UUID('cccccccc-cccc-cccc-cccc-cccccccccccc')
HOLD1 = UUID('dddddddd-dddd-dddd-dddd-dddddddddddd')

PLACEMENT_JSON = '{"node": "11111111-1111-1111-1111-111111111111", ' \
                 '"placement_attempts": 1}'


def _compiled(stmt):
    """Compile an executed statement for shape assertions."""
    compiled = stmt.compile(dialect=MYSQL_DIALECT)
    return str(compiled), compiled.params


def _operational_error(errno):
    """A SQLAlchemy OperationalError carrying a MariaDB errno."""
    return OperationalError('stmt', {}, Exception(errno, 'boom'))


def _claim_row(uuid=CLAIM1, limit_cpus=16, limit_memory_mb=16384,
               limit_disk_gb=100, used_cpus=0, used_memory_mb=0,
               used_disk_gb=0):
    # The high-water mark mirrors used_* here, which is what a claim
    # that has only ever grown holds. It is on the row because the
    # release path's clamp detail reads whichever columns it decrements,
    # so a release that wrongly reached for the mark must fail on the
    # number rather than on a missing attribute.
    return SimpleNamespace(
        uuid=uuid, namespace='ci-1', limit_cpus=limit_cpus,
        limit_memory_mb=limit_memory_mb, limit_disk_gb=limit_disk_gb,
        used_cpus=used_cpus, used_memory_mb=used_memory_mb,
        used_disk_gb=used_disk_gb, peak_used_cpus=used_cpus,
        peak_used_memory_mb=used_memory_mb, peak_used_disk_gb=used_disk_gb,
        state='active')


def _capacity_row(node_uuid=NODE1, limit_cpus=48, limit_memory_mb=196608,
                  limit_disk_gb=500, used_cpus=6, used_memory_mb=6144,
                  used_disk_gb=33, expected_demand=8.5, held_cpus=2,
                  held_memory_mb=2048, held_disk_gb=11):
    return SimpleNamespace(
        node_uuid=node_uuid, limit_cpus=limit_cpus,
        limit_memory_mb=limit_memory_mb, limit_disk_gb=limit_disk_gb,
        used_cpus=used_cpus, used_memory_mb=used_memory_mb,
        used_disk_gb=used_disk_gb, expected_demand=expected_demand,
        held_cpus=held_cpus, held_memory_mb=held_memory_mb,
        held_disk_gb=held_disk_gb, updated_at=None)


def _cluster_row(total_cpus=144, claimed_cpus=16, unclaimed_used_cpus=8):
    return SimpleNamespace(
        id=1, total_cpus=total_cpus, total_memory_mb=393216,
        total_disk_gb=1000, claimed_cpus=claimed_cpus,
        claimed_memory_mb=16384, claimed_disk_gb=100,
        unclaimed_used_cpus=unclaimed_used_cpus,
        unclaimed_used_memory_mb=8192, unclaimed_used_disk_gb=64)


class _PlacementRouter:
    """Routes a mocked connection's execute() to canned rows and rowcounts.

    An admission reads its branch and presence probes in autocommit and
    then issues a fixed sequence of guarded writes inside a transaction;
    each test says what it wants each of them to return and this
    dispatches on the compiled statement text. Every executed statement
    is recorded so the tests can assert on shapes as well as outcomes,
    and recorded separately per connection kind so a test can assert the
    ER_CHECKREAD invariant: nothing inside the transaction reads before
    the first guarded UPDATE.
    """

    def __init__(self, claim=None, node_row=_capacity_row(),
                 cluster_row=_cluster_row(), rowcounts=None,
                 reference_nodes=None, holds=None):
        self.claim = claim
        self.node_row = node_row
        self.cluster_row = cluster_row
        self.reference_nodes = reference_nodes or []
        # The hold rows the probe read: what this instance has already
        # consumed, which only a release and a move look for.
        self.holds = holds or []
        self.context = 'autocommit'
        self.transactional = []
        self.autocommit = []
        self.rowcounts = {
            'claim_update': 1,
            'cluster_update': 1,
            'node_claim': 1,
            'node_decrement': 1,
            'node_clamp': 1,
            'namespace_decrement': 1,
            'namespace_clamp': 1,
            'attributes': 1,
            'references': 1,
            # The guarded take of a hold a consuming create is drawing
            # on. Zero is the lost race: another create got there first,
            # or the row moved, shrank or went.
            'hold_take': 1,
            # The two statements that end a consumption: a release
            # returning the hold to unconsumed, and a move carrying it
            # to the node its instance is arriving on. Zero means the
            # booking ended under us between the probe and the
            # transaction, which credits no counter.
            'hold_clear': 1,
            'hold_carry': 1,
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
        """A connection-level execute() side effect tagged as autocommit or not."""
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
            if 'FROM namespace_claim_holds' in text:
                return self._result(rows=self.holds)
            if 'FROM namespace_claims' in text:
                return self._result(
                    rows=[self.claim] if self.claim else [])
            if 'FROM scheduler_node_capacity' in text:
                if self.node_row is None:
                    return self._result()
                return self._result(rows=[self.node_row])
            if 'FROM cluster_capacity' in text:
                if self.cluster_row is None:
                    return self._result()
                return self._result(rows=[self.cluster_row])
            if 'FROM node_metrics' in text:
                return self._result(rows=[SimpleNamespace(
                    cpu_load_1=4.0, cpu_schedulable=16)])
            if 'FROM object_references' in text:
                return self._result(rows=[
                    SimpleNamespace(source_uuid=str(node))
                    for node in self.reference_nodes])
            return self._result()

        if 'UPDATE namespace_claims' in text:
            # Three writers compile against this table and the
            # classification is on the arithmetic, not on GREATEST:
            # since the admission drawdown raises the used_* high-water
            # mark with GREATEST(column, column + %s), 'greatest' alone
            # no longer tells a drawdown from the release path's
            # GREATEST(%s, column - %s) floor. Only the release
            # subtracts, and only its clamp leads GREATEST with a bind.
            if ' - %s' not in text:
                key = 'claim_update'
            elif 'greatest(%s,' in text.lower():
                key = 'namespace_clamp'
            else:
                key = 'namespace_decrement'
            return self._result(rowcount=self.rowcounts[key])
        if 'UPDATE cluster_capacity' in text:
            key = ('namespace_clamp' if 'greatest' in text.lower()
                   else ('cluster_update' if ' - %s' not in text
                         else 'namespace_decrement'))
            return self._result(rowcount=self.rowcounts[key])
        if 'UPDATE scheduler_node_capacity' in text:
            # expected_demand is tested before GREATEST, and the order
            # is load bearing: only the drawdown charges demand, and a
            # consuming create's drawdown now also carries GREATEST on
            # its held_* decrement. Asking about GREATEST first would
            # route that statement to the release path's clamp.
            if 'expected_demand=' in text:
                return self._result(rowcount=self.rowcounts['node_claim'])
            if 'greatest' in text.lower():
                return self._result(rowcount=self.rowcounts['node_clamp'])
            return self._result(rowcount=self.rowcounts['node_decrement'])
        if 'UPDATE namespace_claim_holds' in text:
            # Three writers compile against this table and the SET
            # clause is what tells them apart: a take names the
            # consuming instance, a release nulls it, and a move's carry
            # writes the node instead. The WHERE renders its
            # comparisons with spaces, so a SET-clause test cannot
            # match one of those by accident.
            if 'instance_uuid=NULL' in text:
                key = 'hold_clear'
            elif 'node_uuid=%s' in text:
                key = 'hold_carry'
            else:
                key = 'hold_take'
            return self._result(rowcount=self.rowcounts[key])
        if 'UPDATE instance_attributes' in text:
            return self._result(rowcount=self.rowcounts['attributes'])
        if 'object_references' in text:
            return self._result(rowcount=self.rowcounts['references'])
        return self._result()

    def statements(self, prefix):
        return [text for text, _ in self.executed if text.startswith(prefix)]

    def of(self, prefix):
        """Every executed statement object whose text starts with prefix."""
        return [stmt for text, stmt in self.executed
                if text.startswith(prefix)]


class _PlacementMixin:
    """Runs an admission or release against a routed mock engine.

    The transactional connection (``engine.begin()``) and the autocommit
    one (``engine.connect()``, where the probes and the denial detail
    read run) are separate mocks over the same router, so tests can tell
    which statement ran where.
    """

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


class AdmitBranchSelectionTestCase(_PlacementMixin, base.ShakenFistTestCase):
    """Which of the two D14 branches an admission draws down."""

    def _call(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': str(NODE1), 'old_node_uuid': '', 'cpus': 4,
            'memory_mb': 4096, 'disk_gb': 20, 'demand_add': 10.0,
            'target_load': 0.75, 'enforce': True,
            'placement_json': PLACEMENT_JSON,
        }
        args.update(kwargs)
        return mariadb._direct_admit_instance_placement(**args)

    def test_unclaimed_namespace_draws_down_the_cluster_row(self):
        router = _PlacementRouter(claim=None)
        result = self._run(router)

        self.assertTrue(result['admitted'])
        updates = router.statements('UPDATE')
        self.assertTrue(any('UPDATE cluster_capacity' in u for u in updates))
        self.assertFalse(any('UPDATE namespace_claims' in u for u in updates))

    def test_cluster_guard_is_d14_unclaimed_shape(self):
        router = _PlacementRouter(claim=None)
        self._run(router)
        [update] = [text for text in router.statements('UPDATE')
                    if 'UPDATE cluster_capacity' in text]
        # unclaimed_used + x <= total - claimed, per dimension.
        self.assertIn('unclaimed_used_cpus + %s', update)
        self.assertIn('total_cpus - cluster_capacity.claimed_cpus', update)
        self.assertIn('unclaimed_used_disk_gb + %s', update)

    def test_claimed_namespace_draws_down_the_claim_row(self):
        router = _PlacementRouter(claim=_claim_row())
        result = self._run(router)

        self.assertTrue(result['admitted'])
        updates = router.statements('UPDATE')
        self.assertTrue(any('UPDATE namespace_claims' in u for u in updates))
        # D14: the claim was accounted against the cluster row when it
        # was created, so drawing it down again here would double count.
        self.assertFalse(any('UPDATE cluster_capacity' in u
                             for u in updates))

    def test_the_drawdown_raises_the_high_water_mark(self):
        # The claim's used_* counters carry a high-water mark, raised in
        # the same statement that draws them down so it needs no extra
        # round trip and no lock this transaction does not already hold.
        router = _PlacementRouter(claim=_claim_row())
        self._run(router)
        [update] = [text for text in router.statements('UPDATE')
                    if 'UPDATE namespace_claims' in text]
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertIn(
                f'peak_used_{dimension}=greatest('
                f'namespace_claims.peak_used_{dimension}, '
                f'namespace_claims.used_{dimension} + %s)', update)

    def test_the_mark_is_assigned_before_the_counter_it_marks(self):
        # Load bearing, and invisible in a review that reads the
        # expression without the statement around it: MariaDB evaluates
        # an UPDATE's assignments left to right and a later one sees the
        # *updated* value of an earlier column, so
        # GREATEST(peak_used_cpus, used_cpus + cpus) rendered after
        # used_cpus=used_cpus+cpus records a peak one whole allocation
        # too high on every admission. values() cannot express this --
        # it renders the SET clause in table column order whatever order
        # the keywords are written in, and the peak columns are defined
        # after the counters they mark -- hence ordered_values(). The
        # arithmetic itself is proven against a real server by
        # test_mariadb_capacity_admission_live.py.
        router = _PlacementRouter(claim=_claim_row())
        self._run(router)
        [update] = [text for text in router.statements('UPDATE')
                    if 'UPDATE namespace_claims' in text]
        sets = update.split('SET', 1)[1].split('WHERE', 1)[0]
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertLess(
                sets.index(f'peak_used_{dimension}='),
                sets.index(f' used_{dimension}='),
                f'peak_used_{dimension} must be assigned first: {sets}')

    def test_the_claim_increment_is_guarded_by_the_claims_own_ceiling(self):
        # The ceiling is enforced, so the increment carries it in its
        # WHERE rather than naming the primary key alone: a drawdown
        # which would take used_* past limit_* matches no row, and the
        # transaction rolls back. The guard being *in the statement* is
        # what makes it atomic -- a check made before the UPDATE would
        # be a race, and this is the assertion that says the check is
        # not one.
        router = _PlacementRouter(claim=_claim_row())
        self._run(router)
        [update] = [text for text in router.statements('UPDATE')
                    if 'UPDATE namespace_claims' in text]
        self.assertIn('used_cpus=', update)
        where = update.split('WHERE', 1)[1]
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertIn(
                f'namespace_claims.used_{dimension} + %s <= '
                f'namespace_claims.limit_{dimension}', where,
                f'the {dimension} ceiling is not in the increment: {where}')

    def test_the_claim_guard_survives_a_missing_node_capacity_row(self):
        # The node, cluster and claim guards are independent flags. A
        # node without a capacity row admits with its node and cluster
        # guards failing open, which is a statement about *this node's*
        # limits being absent from the totals those guards test, and a
        # claim's limits are namespace-denominated and node-independent,
        # so a missing node row must not drop the claim guard with them.
        # If claim_guarded ever gets folded back into node_present, a
        # namespace mid-upgrade stops being bounded by what it claimed
        # and this is what says so.
        router = _PlacementRouter(claim=_claim_row(), node_row=None)
        result = self._run(router)

        self.assertTrue(result['admitted'])
        # The node had no capacity row, so its guard and the cluster's
        # did fail open...
        self.assertTrue(result['unguarded'])
        [update] = [text for text in router.statements('UPDATE')
                    if 'UPDATE namespace_claims' in text]
        # ...and the claim's did not.
        self.assertIn('limit_cpus', update)
        self.assertIn('limit_memory_mb', update)
        self.assertIn('limit_disk_gb', update)

    def test_enforce_false_still_disables_the_claim_guard(self):
        # Ground-truth writers (enforce=False) record where a domain
        # already is, and a guard cannot refuse reality -- which is the
        # one thing an enforced claim ceiling does not change, and the
        # reason the over-limit read-back below still has a caller.
        router = _PlacementRouter(claim=_claim_row())
        self._run(router, enforce=False)
        [update] = [text for text in router.statements('UPDATE')
                    if 'UPDATE namespace_claims' in text]
        self.assertNotIn('<=', update.split('WHERE', 1)[1])

    def test_claim_lookup_requires_active_and_unexpired(self):
        router = _PlacementRouter(claim=None)
        self._run(router)
        [select] = [text for text in router.statements('SELECT')
                    if 'FROM namespace_claims' in text]
        self.assertIn('namespace_claims.state = %s', select)
        self.assertIn('namespace_claims.expires_at > now()', select)


class AdmitOverClaimAccountingTestCase(
        _PlacementMixin, base.ShakenFistTestCase):
    """The over-limit read-back, taken after the write it reads.

    An admission which has just pushed a namespace past the limits its
    own claim declared has to *say* so, because nothing else in the
    system watches for it. Only an unguarded write can get there -- a
    guarded one is refused by the ceiling -- so these admissions are
    unguarded, which is a ground-truth writer recording where a libvirt
    domain already is.

    The router returns the same canned claim row for both the branch
    probe and the read-back, so a row seeded with post-increment
    counters is what an over-claim admission sees on its way out.
    """

    def _call(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': str(NODE1), 'old_node_uuid': '', 'cpus': 4,
            'memory_mb': 4096, 'disk_gb': 20, 'demand_add': 10.0,
            'target_load': 0.75, 'enforce': False,
            'placement_json': PLACEMENT_JSON,
        }
        args.update(kwargs)
        return mariadb._direct_admit_instance_placement(**args)

    def test_an_over_claim_admission_is_admitted_and_reported(self):
        router = _PlacementRouter(claim=_claim_row(
            limit_cpus=8, used_cpus=10, limit_memory_mb=16384,
            used_memory_mb=8192, limit_disk_gb=100, used_disk_gb=40))
        result = self._run(router)

        self.assertTrue(result['admitted'])
        # The placement landed, so nothing about this reads as a
        # refusal: 'failing_stage' and 'dimensions' mean "this was
        # refused" and must keep meaning only that.
        self.assertEqual('', result['failing_stage'])
        self.assertEqual([], result['dimensions'])

        self.assertTrue(result['claim_over_limit'])
        detail = {d['dimension']: d for d in result['claim_dimensions']}
        # Only the dimension actually over is named.
        self.assertEqual(['cpus'], list(detail))
        self.assertEqual(8.0, detail['cpus']['limit'])
        # used is what the claim held before this admission, so the
        # triple reads exactly as a denial's does.
        self.assertEqual(6.0, detail['cpus']['used'])
        self.assertEqual(4.0, detail['cpus']['requested'])
        self.assertTrue(detail['cpus']['exceeded'])

    def test_every_over_dimension_is_named(self):
        router = _PlacementRouter(claim=_claim_row(
            limit_cpus=8, used_cpus=10, limit_memory_mb=4096,
            used_memory_mb=8192, limit_disk_gb=10, used_disk_gb=40))
        result = self._run(router)
        self.assertTrue(result['claim_over_limit'])
        self.assertEqual(
            ['cpus', 'memory_mb', 'disk_gb'],
            [d['dimension'] for d in result['claim_dimensions']])

    def test_a_within_limits_admission_reports_nothing(self):
        router = _PlacementRouter(claim=_claim_row(
            limit_cpus=16, used_cpus=8, limit_memory_mb=16384,
            used_memory_mb=8192, limit_disk_gb=100, used_disk_gb=40))
        result = self._run(router)

        self.assertTrue(result['admitted'])
        self.assertFalse(result['claim_over_limit'])
        self.assertEqual([], result['claim_dimensions'])

    def test_exactly_at_the_limit_is_not_over_it(self):
        # The guard is used + x <= limit, so a claim sitting exactly on
        # its ceiling has not exceeded it -- and the read-back has to
        # recompute the same comparison, or an exactly-full namespace
        # would be reported over on every placement.
        router = _PlacementRouter(claim=_claim_row(
            limit_cpus=8, used_cpus=8, limit_memory_mb=16384,
            used_memory_mb=8192, limit_disk_gb=100, used_disk_gb=40))
        result = self._run(router)
        self.assertFalse(result['claim_over_limit'])

    def test_an_unclaimed_namespace_reads_the_claim_row_back_at_all(self):
        # No claim branch ran, so there is nothing this admission could
        # have pushed over a limit and no read-back to pay for.
        router = _PlacementRouter(claim=None)
        result = self._run(router)

        self.assertTrue(result['admitted'])
        self.assertFalse(result['claim_over_limit'])
        # The only namespace_claims read is the branch probe, and it ran
        # outside the transaction.
        self.assertEqual([], [text for text in router.transactional
                              if 'FROM namespace_claims' in text])

    def test_the_read_back_happens_after_the_write_it_reads(self):
        # The ER_CHECKREAD invariant: a read inside the transaction is
        # only legal because we already hold that row's lock.
        router = _PlacementRouter(claim=_claim_row(
            limit_cpus=8, used_cpus=10))
        self._run(router)

        transactional = router.transactional
        write = transactional.index(
            [t for t in transactional
             if t.startswith('UPDATE namespace_claims')][0])
        read = transactional.index(
            [t for t in transactional
             if t.startswith('SELECT') and 'FROM namespace_claims' in t][0])
        self.assertLess(write, read)
        # And nothing at all read before that first write.
        self.assertEqual(0, write)


class AdmitGuardTestCase(_PlacementMixin, base.ShakenFistTestCase):
    """The node guard, the enforce flag and the unguarded fail-open."""

    def _call(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': str(NODE1), 'old_node_uuid': '', 'cpus': 4,
            'memory_mb': 4096, 'disk_gb': 20, 'demand_add': 10.0,
            'target_load': 0.75, 'enforce': True,
            'placement_json': PLACEMENT_JSON,
        }
        args.update(kwargs)
        return mariadb._direct_admit_instance_placement(**args)

    def _node_update(self, router):
        return [text for text in router.statements('UPDATE')
                if 'UPDATE scheduler_node_capacity' in text][0]

    def test_node_guard_covers_three_dimensions_and_demand(self):
        router = _PlacementRouter()
        self._run(router)
        update = self._node_update(router)
        self.assertIn('used_cpus + %s', update)
        self.assertIn('used_memory_mb + %s', update)
        self.assertIn('used_disk_gb + %s', update)
        # The D13 feedforward clause reads the measured inputs from the
        # typed node_metrics columns inside the transaction.
        self.assertIn('node_metrics.cpu_load_1', update)
        self.assertIn('node_metrics.cpu_schedulable', update)
        self.assertIn('expected_demand', update)

    def test_the_node_guard_charges_booked_room_as_well_as_used(self):
        # Room a capacity claim has booked on this node binds every
        # namespace's creates, including the holder's own unheld ones,
        # so each allocation clause tests the sum of the two counters.
        router = _PlacementRouter()
        self._run(router)
        where = self._node_update(router).split('WHERE', 1)[1]
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertIn(
                f'scheduler_node_capacity.used_{dimension} + '
                f'scheduler_node_capacity.held_{dimension} + %s '
                f'<= scheduler_node_capacity.limit_{dimension}', where)

    def test_the_guard_charges_booked_room_and_moves_none_of_it(self):
        # An unheld admission records an instance arriving, which
        # charges the used counters, and draws on nobody's booking. A
        # held counter which moved here would hand the same room out
        # twice, once to this instance and once to whoever booked it.
        # The one statement that does move a held counter is the
        # consuming create's, which names the hold it is drawing on;
        # AdmitConsumingHoldTestCase covers it.
        router = _PlacementRouter()
        self._run(router)
        sets = self._node_update(router).split('SET', 1)[1].split(
            'WHERE', 1)[0]
        self.assertIn('used_cpus=', sets)
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertNotIn(f'held_{dimension}=', sets)

    def test_demand_clause_passes_when_metrics_are_null(self):
        # A node whose resources daemon has not published typed columns
        # has no bound to compute, so the clause must not deny it.
        router = _PlacementRouter()
        self._run(router)
        self.assertIn('IS NULL', self._node_update(router))

    def test_demand_clause_is_skipped_for_a_non_positive_target_load(self):
        # An unset proto3 double reads as 0.0. A caller mid-upgrade that
        # does not send target_load must not have every placement denied.
        self.assertIsNone(mariadb._demand_guard_clause(NODE1, 0.0))
        self.assertIsNone(mariadb._demand_guard_clause(NODE1, -1.0))
        self.assertIsNotNone(mariadb._demand_guard_clause(NODE1, 0.75))

    def test_the_demand_clause_does_not_charge_the_placement(self):
        # Issue #3813: the clause compared a per-request charge against
        # a per-node budget, which made it unsatisfiable below 3.34
        # schedulable threads whatever the node's real headroom. The
        # charge is gone, and structurally so -- the helper does not
        # take one, so wiring it back in cannot be a one-line edit at
        # the call site -- while the same UPDATE still adds it to
        # expected_demand for the next decision.
        self.assertNotIn(
            'demand_add',
            inspect.signature(mariadb._demand_guard_clause).parameters)

        clause = mariadb._demand_guard_clause(NODE1, 0.75)
        text, params = _compiled(sa.select(sa.literal(1)).where(clause))
        self.assertIn('cpu_load_1', text)
        self.assertIn('cpu_schedulable', text)
        self.assertIn('expected_demand', text)
        # The only numbers bound into the comparison are the target load
        # and the coalesce default for a NULL measured load. Anything
        # else is a per-request term that does not belong here.
        self.assertEqual(
            {0.0, 0.75},
            {v for v in params.values() if isinstance(v, float)})

        # The charge does still reach the SET, so a burst spreads.
        router = _PlacementRouter()
        self._run(router)
        update = self._node_update(router)
        self.assertIn('expected_demand=(scheduler_node_capacity.'
                      'expected_demand + %s)', update)
        # ... and the comparison is now node state on both sides.
        self.assertIn('scheduler_node_capacity.expected_demand <= %s * '
                      '(SELECT node_metrics.cpu_schedulable', update)

    def test_enforce_false_keeps_the_counters_and_drops_the_guards(self):
        router = _PlacementRouter(claim=None)
        result = self._run(router, enforce=False)

        self.assertTrue(result['admitted'])
        node_update = self._node_update(router)
        # Still incrementing.
        self.assertIn('SET used_cpus=', node_update)
        # But the only WHERE left is the primary key.
        where = node_update.split('WHERE', 1)[1]
        self.assertIn('node_uuid', where)
        self.assertNotIn('<=', where)

        cluster_update = [text for text in router.statements('UPDATE')
                          if 'UPDATE cluster_capacity' in text][0]
        self.assertNotIn('<=', cluster_update.split('WHERE', 1)[1])

    def test_missing_node_row_admits_unguarded(self):
        # Mid-upgrade a node can have no capacity row. Fail closed
        # here would make the whole cluster refuse creates.
        router = _PlacementRouter(node_row=None)
        result = self._run(router)

        self.assertTrue(result['admitted'])
        self.assertTrue(result['unguarded'])
        self.assertEqual([], [text for text in router.statements('UPDATE')
                              if 'UPDATE scheduler_node_capacity' in text])
        # And the remaining guards are dropped with it: the cluster
        # totals do not include a node that has no capacity row.
        cluster_update = [text for text in router.statements('UPDATE')
                          if 'UPDATE cluster_capacity' in text][0]
        self.assertNotIn('<=', cluster_update.split('WHERE', 1)[1])

    def test_missing_cluster_row_admits_unguarded(self):
        # A cluster whose reconciler has never run has no singleton to
        # draw down; denying every create until it does would be worse.
        router = _PlacementRouter(cluster_row=None)
        result = self._run(router)

        self.assertTrue(result['admitted'])
        self.assertTrue(result['unguarded'])
        self.assertEqual([], [text for text in router.statements('UPDATE')
                              if 'UPDATE cluster_capacity' in text])
        # The node guard still applies -- that row exists.
        self.assertIn('<=', self._node_update(router).split('WHERE', 1)[1])

    def test_a_missing_node_row_alone_is_the_node_not_sized(self):
        # The singleton exists, so the reconciler has run and declined
        # to size this one node. That is the designed fail-open.
        router = _PlacementRouter(node_row=None)
        result = self._run(router)

        self.assertTrue(result['unguarded'])
        self.assertEqual(
            mariadb.UNGUARDED_NODE_NOT_SIZED, result['unguarded_reason'])

    def test_a_missing_singleton_is_never_reconciled(self):
        # No singleton means no pass has ever completed, which is a
        # statement about the whole cluster rather than this node.
        router = _PlacementRouter(cluster_row=None)
        result = self._run(router)

        self.assertTrue(result['unguarded'])
        self.assertEqual(
            mariadb.UNGUARDED_NEVER_RECONCILED, result['unguarded_reason'])

    def test_neither_row_present_reports_the_cluster_wide_reason(self):
        # Issue 4087's actual shape: a cluster in its first minutes has
        # neither, and the useful thing to say is that nothing at all is
        # guarded, not that this one node happens to be unsized.
        router = _PlacementRouter(node_row=None, cluster_row=None)
        result = self._run(router)

        self.assertTrue(result['unguarded'])
        self.assertEqual(
            mariadb.UNGUARDED_NEVER_RECONCILED, result['unguarded_reason'])

    def test_a_move_still_reports_the_cluster_wide_reason(self):
        # A move skips the cluster branch entirely, so the fail-open it
        # trips is the node branch's. The reason still has to come from
        # the probe: this cluster has no singleton, and reporting the
        # narrower "one unsized node" for it would hide issue 4087
        # behind the ordinary mid-upgrade state.
        router = _PlacementRouter(node_row=None, cluster_row=None)
        result = self._run(router, old_node_uuid=str(NODE2))

        self.assertTrue(result['unguarded'])
        self.assertEqual(
            mariadb.UNGUARDED_NEVER_RECONCILED, result['unguarded_reason'])

    def test_a_claimed_namespace_still_reports_the_cluster_wide_reason(self):
        # Same shape as the move: a claimed namespace charges its claim
        # instead of the singleton, so the cluster branch never runs.
        router = _PlacementRouter(
            claim=_claim_row(), node_row=None, cluster_row=None)
        result = self._run(router)

        self.assertTrue(result['unguarded'])
        self.assertEqual(
            mariadb.UNGUARDED_NEVER_RECONCILED, result['unguarded_reason'])

    def test_a_guarded_admission_reports_no_reason(self):
        # The reason must not leak onto an admission which was guarded,
        # or an event trail reads as a fail-open that never happened.
        router = _PlacementRouter()
        result = self._run(router)

        self.assertTrue(result['admitted'])
        self.assertFalse(result['unguarded'])
        self.assertEqual('', result['unguarded_reason'])

    def test_post_admit_counters_come_from_a_pk_select(self):
        # MariaDB has no UPDATE ... RETURNING.
        router = _PlacementRouter(node_row=_capacity_row(
            used_cpus=10, used_memory_mb=10240, used_disk_gb=53,
            expected_demand=18.5))
        result = self._run(router)
        self.assertEqual(10, result['node_used_cpus'])
        self.assertEqual(10240, result['node_used_memory_mb'])
        self.assertEqual(53, result['node_used_disk_gb'])
        self.assertEqual(18.5, result['node_expected_demand'])


# The guard an unheld create's admission compiles to, pinned as a
# literal rather than described by assertions about its parts.
#
# Every instance create in the cluster goes through this statement, and
# consumption added a second rendering of it beside this one. A pinned
# literal is the only assertion that notices a refactor which moved a
# term, reordered the SET or made the consuming form leak into the
# ordinary path: the per-part assertions above all pass for a statement
# that has quietly grown a held_* decrement or lost its request term.
# If this fails, the question is not "fix the string" but "which path
# changed, and was it the unheld one".
UNHELD_NODE_GUARD = (
    'UPDATE scheduler_node_capacity SET '
    'used_cpus=(scheduler_node_capacity.used_cpus + %s), '
    'used_memory_mb=(scheduler_node_capacity.used_memory_mb + %s), '
    'used_disk_gb=(scheduler_node_capacity.used_disk_gb + %s), '
    'expected_demand=(scheduler_node_capacity.expected_demand + %s), '
    'updated_at=now() '
    'WHERE scheduler_node_capacity.node_uuid = %s '
    'AND scheduler_node_capacity.used_cpus + '
    'scheduler_node_capacity.held_cpus + %s '
    '<= scheduler_node_capacity.limit_cpus '
    'AND scheduler_node_capacity.used_memory_mb + '
    'scheduler_node_capacity.held_memory_mb + %s '
    '<= scheduler_node_capacity.limit_memory_mb '
    'AND scheduler_node_capacity.used_disk_gb + '
    'scheduler_node_capacity.held_disk_gb + %s '
    '<= scheduler_node_capacity.limit_disk_gb '
    'AND ((SELECT node_metrics.cpu_schedulable FROM node_metrics '
    'WHERE node_metrics.node_uuid = %s) IS NULL '
    'OR coalesce((SELECT node_metrics.cpu_load_1 FROM node_metrics '
    'WHERE node_metrics.node_uuid = %s), %s) + '
    'scheduler_node_capacity.expected_demand '
    '<= %s * (SELECT node_metrics.cpu_schedulable FROM node_metrics '
    'WHERE node_metrics.node_uuid = %s))')


class AdmitConsumingHoldTestCase(_PlacementMixin, base.ShakenFistTestCase):
    """A create drawing on a shape its namespace's claim already booked.

    Three statement-level facts, which is all a mocked connection can
    say: the node guard stops charging the request it is no longer
    paying for, the SET moves that request from held_* to used_*, and
    the hold row is taken by a guarded UPDATE that runs last. That the
    arithmetic actually balances, that the guards bind, and that two
    creates cannot take one hold are
    test_mariadb_capacity_holds_live.py's.
    """

    def _call(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': str(NODE1), 'old_node_uuid': '', 'cpus': 4,
            'memory_mb': 4096, 'disk_gb': 20, 'demand_add': 10.0,
            'target_load': 0.75, 'enforce': True,
            'placement_json': PLACEMENT_JSON, 'hold_uuid': str(HOLD1),
        }
        args.update(kwargs)
        return mariadb._direct_admit_instance_placement(**args)

    def _router(self, **kwargs):
        kwargs.setdefault('claim', _claim_row())
        return _PlacementRouter(**kwargs)

    def _node_update(self, router):
        return [text for text in router.statements('UPDATE')
                if 'UPDATE scheduler_node_capacity' in text][0]

    def _take(self, router):
        return [text for text in router.statements('UPDATE')
                if 'UPDATE namespace_claim_holds' in text][0]

    def test_an_unheld_creates_guard_is_what_it_has_always_been(self):
        # The path every create in the cluster takes, asserted as a
        # whole statement. See UNHELD_NODE_GUARD above for why this is
        # a pinned literal and not a set of assertions about its parts.
        router = _PlacementRouter(claim=_claim_row())
        self._run(router, hold_uuid='')
        self.assertEqual(
            UNHELD_NODE_GUARD, ' '.join(self._node_update(router).split()))

    def test_an_unheld_create_touches_no_hold_row(self):
        # The read is the create path's, and this tier is handed a hold
        # or it is not. A statement against the holds table on a create
        # that named none would be taking somebody's booking by
        # accident.
        router = _PlacementRouter(claim=_claim_row())
        self._run(router, hold_uuid='')
        self.assertEqual([], [text for text, _ in router.executed
                              if 'namespace_claim_holds' in text])

    def test_the_consuming_guard_drops_the_requests_own_term(self):
        # The whole promise of a hold: the room is already booked on
        # this node, so charging it again here would let an allocation
        # dimension refuse a create on the one node its holder reserved
        # for it. The clause still asserts the node's existing
        # commitments fit, so an overbooked row cannot be drawn on.
        router = self._router()
        self._run(router)
        where = ' '.join(
            self._node_update(router).split('WHERE', 1)[1].split())
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertIn(
                f'scheduler_node_capacity.used_{dimension} + '
                f'scheduler_node_capacity.held_{dimension} '
                f'<= scheduler_node_capacity.limit_{dimension}', where)
            self.assertNotIn(
                f'scheduler_node_capacity.held_{dimension} + %s', where)

    def test_the_consuming_set_moves_the_request_between_the_counters(self):
        # used_* += request and held_* -= request in the one statement,
        # which is what leaves used_* + held_* where it was. The
        # decrement is floored for the reason every other decrement of
        # these counters is: the reconciler recomputes held_* from the
        # hold rows on a cycle, and a counter it has not yet corrected
        # must not be driven negative from here.
        router = self._router()
        self._run(router)
        sets = ' '.join(self._node_update(router).split(
            'SET', 1)[1].split('WHERE', 1)[0].split())
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertIn(
                f'used_{dimension}=(scheduler_node_capacity.'
                f'used_{dimension} + %s)', sets)
            self.assertIn(
                f'held_{dimension}=greatest(%s, scheduler_node_capacity.'
                f'held_{dimension} - %s)', sets)

    def test_the_amounts_moved_are_the_requests_and_not_the_holds(self):
        # The hold may be larger than the create -- best fit does not
        # promise an exact match -- and moving the hold's size would
        # drop used_* + held_* by the difference on every consumption.
        # Nothing in this statement reads the hold row, which is what
        # makes that unproducible; the binds are the proof.
        router = self._router()
        self._run(router, cpus=4, memory_mb=4096, disk_gb=20)
        [stmt] = router.of('UPDATE scheduler_node_capacity')
        _, params = _compiled(stmt)
        amounts = sorted(v for v in params.values() if isinstance(v, int))
        # Three zero floors, and each of the three requests twice --
        # once into used_* and once out of held_*.
        self.assertEqual([0, 0, 0, 4, 4, 20, 20, 4096, 4096], amounts)

    def test_the_demand_clause_is_untouched_by_a_hold(self):
        # A hold books room; it promises nothing about load. The shape
        # was booked when the node was quiet and is consumed whenever
        # its holder gets round to it, so the feedforward clause has to
        # ask the same question it asks every other create.
        router = self._router()
        self._run(router)
        update = self._node_update(router)
        self.assertIn('node_metrics.cpu_load_1', update)
        self.assertIn('node_metrics.cpu_schedulable', update)
        self.assertIn('IS NULL', update)

    def test_the_take_names_the_hold_the_claim_the_node_and_the_sizes(self):
        # Seven terms, and each of them is load bearing. uuid and
        # claim_uuid together are the ownership test -- the tier that
        # resolved the reference did so namespace-scoped and this must
        # not depend on it. instance_uuid IS NULL is what stops two
        # creates taking one hold. node_uuid pins the booking to the
        # node being charged. The three sizes are the proof the floored
        # decrement above relies on.
        router = self._router()
        self._run(router)
        where = ' '.join(self._take(router).split('WHERE', 1)[1].split())
        self.assertIn('namespace_claim_holds.uuid = %s', where)
        self.assertIn('namespace_claim_holds.claim_uuid = %s', where)
        self.assertIn('namespace_claim_holds.instance_uuid IS NULL', where)
        self.assertIn('namespace_claim_holds.node_uuid = %s', where)
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertIn(
                f'namespace_claim_holds.{dimension} >= %s', where)

    def test_the_take_records_the_instance_and_stamps_microseconds(self):
        # NOW(6) and not NOW(): the column is DATETIME(6) and a plain
        # NOW() into one stores whole seconds, which coarsens the
        # booking order a shrink acts on without anything looking wrong.
        router = self._router()
        self._run(router)
        sets = self._take(router).split('SET', 1)[1].split('WHERE', 1)[0]
        self.assertIn('instance_uuid=%s', sets)
        self.assertIn('updated_at=now(6)', sets)
        _, params = _compiled(router.of('UPDATE namespace_claim_holds')[0])
        self.assertIn(INST1, params.values())
        self.assertIn(HOLD1, params.values())
        self.assertIn(CLAIM1, params.values())
        self.assertIn(NODE1, params.values())

    def test_the_take_is_the_last_write_of_the_capacity_family(self):
        # namespace_claim_holds is last in the canonical table order, so
        # a consumption takes the capacity row and then the hold row --
        # the same order a booking takes them in. Taking the hold first
        # would hold the two locks in the opposite order from a
        # concurrent booking of the same claim and node, and the two
        # could deadlock rather than queue. There is no data dependency
        # pulling the other way: the SET above moves the request, which
        # this caller already has.
        router = self._router()
        self._run(router)
        order = [text.split(' SET')[0] for text in router.transactional
                 if text.startswith('UPDATE')]
        self.assertEqual(
            ['UPDATE namespace_claims', 'UPDATE scheduler_node_capacity',
             'UPDATE namespace_claim_holds', 'UPDATE instance_attributes'],
            order)

    def test_a_move_takes_both_node_rows_before_the_hold(self):
        # Two node rows in uuid order and then the hold, so the
        # intra-table discipline and the inter-table one both hold on
        # the path that touches the most rows.
        router = self._router(reference_nodes=[NODE2])
        self._run(router, old_node_uuid=str(NODE2))
        order = [text.split(' SET')[0] for text in router.transactional
                 if text.startswith('UPDATE')]
        self.assertEqual(
            ['UPDATE scheduler_node_capacity',
             'UPDATE scheduler_node_capacity',
             'UPDATE namespace_claim_holds', 'UPDATE instance_attributes'],
            order)

    def test_a_lost_take_denies_at_its_own_stage_and_not_a_capacity_one(self):
        # The caller's next move is this same node without a hold --
        # there may well be ordinary room on it -- rather than the next
        # candidate, so the two denials cannot wear one name.
        router = self._router(rowcounts={'hold_take': 0})
        result = self._run(router)

        self.assertTrue(result['success'])
        self.assertFalse(result['admitted'])
        self.assertEqual('hold', result['failing_stage'])
        self.assertEqual([], result['dimensions'])

    def test_a_lost_take_rolls_the_node_charge_back_with_it(self):
        # Which is why the take can afford to run last: the transaction
        # has already charged the node and the claim when the take
        # fails, and aborting undoes both. Nothing is left charged for
        # an instance that was not placed.
        router = self._router(rowcounts={'hold_take': 0})
        self._run(router)
        # The attribute write is the statement after the take, so its
        # absence is the abort.
        self.assertEqual(
            [], [text for text in router.transactional
                 if text.startswith('UPDATE instance_attributes')])

    def test_a_namespace_with_no_active_claim_cannot_consume(self):
        # A hold lives inside a claim. A caller holding a hold uuid
        # whose claim has lapsed is told the hold is gone, which is what
        # it is: the expiry sweep has released the row or is about to.
        router = _PlacementRouter(claim=None)
        result = self._run(router)

        self.assertFalse(result['admitted'])
        self.assertEqual('hold', result['failing_stage'])
        self.assertEqual(
            [], [text for text, _ in router.executed
                 if 'namespace_claim_holds' in text])

    def test_a_malformed_hold_uuid_is_an_error_and_not_a_denial(self):
        router = self._router()
        result = self._run(router, hold_uuid='not-a-uuid')

        self.assertFalse(result['success'])
        self.assertIn('malformed uuid', result['error'])
        self.assertEqual([], router.executed)


class ConsumingDenialDetailTestCase(_PlacementMixin,
                                    base.ShakenFistTestCase):
    """What a refused consuming create publishes per dimension.

    The published detail is not only diagnostic: the walkers read
    ``exceeded`` back through ``CapacityAdmissionDenied.demand_only`` to
    decide whether to re-walk with the demand clause waived. So the
    detail has to recompute the comparison the guard actually made, and
    for a consuming create that comparison has no request term. Getting
    it wrong is silent in the dangerous direction -- a node booked
    exactly to its limit is the normal state for a held create, so every
    such create would report three exceeded allocation dimensions, lose
    the waiver, and be refused on a node its own holder had reserved.
    """

    def _call(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': str(NODE1), 'old_node_uuid': '', 'cpus': 4,
            'memory_mb': 4096, 'disk_gb': 40, 'demand_add': 10.0,
            'target_load': 0.75, 'enforce': True,
            'placement_json': PLACEMENT_JSON, 'hold_uuid': str(HOLD1),
        }
        args.update(kwargs)
        return mariadb._direct_admit_instance_placement(**args)

    def _router(self, over=0, rowcounts=None):
        """A node booked to its limit on all three dimensions.

        ``used + held`` equals ``limit`` exactly, which is what a node
        whose spare room is entirely booked looks like, and ``over``
        pushes it past -- the state a ground-truth write can leave
        behind, where the consuming clause really does refuse.
        ``expected_demand`` is above the bound the router's metrics row
        implies (0.75 x 16 schedulable threads, less a measured load of
        4.0), so the demand clause is what refused.
        """
        return _PlacementRouter(
            claim=_claim_row(),
            node_row=_capacity_row(
                limit_cpus=16, used_cpus=12 + over, held_cpus=4,
                limit_memory_mb=16384, used_memory_mb=12288 + over,
                held_memory_mb=4096,
                limit_disk_gb=200, used_disk_gb=160 + over,
                held_disk_gb=40,
                expected_demand=8.5),
            rowcounts=rowcounts or {'node_claim': 0})

    def _by_dimension(self, result):
        return {d['dimension']: d for d in result['dimensions']}

    def _exceeded(self, result):
        return {d['dimension'] for d in result['dimensions']
                if d['exceeded']}

    def test_a_demand_refusal_on_a_fully_booked_node_is_demand_only(self):
        result = self._run(self._router())

        self.assertEqual('node', result['failing_stage'])
        self.assertEqual({'demand'}, self._exceeded(result))
        # The property is what gates the waiver, so assert the property
        # and not only the dimension list it is derived from.
        self.assertTrue(exceptions.CapacityAdmissionDenied(
            result['failing_stage'], result['dimensions']).demand_only)

    def test_the_unexceeded_dimensions_still_report_what_was_asked(self):
        # charged=False changes which comparison is recomputed, not what
        # is published: an operator reading the event still needs the
        # request this placement would have added and how much of used
        # is somebody's booking.
        details = self._by_dimension(self._run(self._router()))

        for dimension, requested, held in (('cpus', 4.0, 4.0),
                                           ('memory_mb', 4096.0, 4096.0),
                                           ('disk_gb', 40.0, 40.0)):
            detail = details[dimension]
            self.assertFalse(detail['exceeded'], dimension)
            self.assertEqual(requested, detail['requested'], dimension)
            self.assertEqual(held, detail['held'], dimension)
            # used carries the sum the guard compared, and shortfall is
            # derived from the same effective value as exceeded, so the
            # two never disagree about which dimensions are over.
            self.assertEqual(detail['limit'], detail['used'], dimension)
            self.assertEqual(0.0, detail['shortfall'], dimension)

    def test_an_unheld_create_on_the_same_row_is_not_demand_only(self):
        # The regression guard for the other direction. This row has no
        # room for an unheld create, so its allocation dimensions must
        # still report exceeded and the waiver must stay shut -- the fix
        # must not make every node denial look demand-only.
        result = self._run(self._router(), hold_uuid='')

        self.assertEqual('node', result['failing_stage'])
        self.assertEqual({'cpus', 'memory_mb', 'disk_gb', 'demand'},
                         self._exceeded(result))
        self.assertFalse(exceptions.CapacityAdmissionDenied(
            result['failing_stage'], result['dimensions']).demand_only)

    def test_an_overbooked_row_still_names_its_allocation_dimensions(self):
        # charged=False must not hide a refusal the consuming clause
        # really made. A ground-truth write admits past the guard, so
        # used + held can sit above limit; a consuming create is then
        # refused on the allocation clause, and the denial has to say so
        # rather than claim a waivable demand refusal.
        result = self._run(self._router(over=1))

        self.assertEqual('node', result['failing_stage'])
        self.assertEqual({'cpus', 'memory_mb', 'disk_gb', 'demand'},
                         self._exceeded(result))
        self.assertFalse(exceptions.CapacityAdmissionDenied(
            result['failing_stage'], result['dimensions']).demand_only)
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            detail = self._by_dimension(result)[dimension]
            self.assertEqual(1.0, detail['shortfall'], dimension)

    def test_a_claim_denial_is_unaffected_by_the_hold(self):
        # A hold sits inside the claim's own limits, so the claim side
        # is blind to it and its detail still charges the request. The
        # claim here holds nothing yet, so these dimensions are over
        # only *because* the request is charged -- which is what makes
        # this the discriminating case rather than an incidental one.
        router = self._router(rowcounts={'claim_update': 0,
                                         'node_claim': 0})
        result = self._run(router, cpus=20, memory_mb=20000, disk_gb=140)

        self.assertEqual('claim', result['failing_stage'])
        self.assertEqual({'cpus', 'memory_mb', 'disk_gb'},
                         self._exceeded(result))
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertEqual(0.0, self._by_dimension(result)[dimension][
                'used'], dimension)


class AdmitDenialTestCase(_PlacementMixin, base.ShakenFistTestCase):
    """rowcount 0 on a guarded UPDATE aborts and reports why."""

    def _call(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': str(NODE1), 'old_node_uuid': '', 'cpus': 4,
            'memory_mb': 4096, 'disk_gb': 20, 'demand_add': 10.0,
            'target_load': 0.75, 'enforce': True,
            'placement_json': PLACEMENT_JSON,
        }
        args.update(kwargs)
        return mariadb._direct_admit_instance_placement(**args)

    def test_cluster_denial_names_its_stage_and_aborts(self):
        router = _PlacementRouter(
            claim=None, rowcounts={'cluster_update': 0},
            cluster_row=_cluster_row(
                total_cpus=20, claimed_cpus=0, unclaimed_used_cpus=18))
        result = self._run(router)

        self.assertTrue(result['success'])
        self.assertFalse(result['admitted'])
        self.assertEqual('cluster', result['failing_stage'])
        # Nothing downstream of the failing guard ran.
        self.assertEqual([], [text for text in router.statements('UPDATE')
                              if 'instance_attributes' in text])

    def test_cluster_denial_detail_uses_the_unclaimed_limit(self):
        router = _PlacementRouter(
            claim=None, rowcounts={'cluster_update': 0},
            cluster_row=_cluster_row(
                total_cpus=20, claimed_cpus=0, unclaimed_used_cpus=18))
        result = self._run(router)

        detail = {d['dimension']: d for d in result['dimensions']}
        self.assertEqual(20.0, detail['cpus']['limit'])
        self.assertEqual(18.0, detail['cpus']['used'])
        self.assertEqual(4.0, detail['cpus']['requested'])
        self.assertTrue(detail['cpus']['exceeded'])
        # The dimensions which did fit say so, so the audit event and the
        # 507 name the binding one rather than all three.
        self.assertFalse(detail['memory_mb']['exceeded'])

    def test_the_cluster_stage_reports_the_shared_cluster_triple(self):
        # An admission refused at the cluster stage and a claim refused
        # by the mirror guard read the same row against the same
        # effective limit, so one function computes the detail for both.
        # What is worth pinning is that they agree: a second copy of the
        # arithmetic passes every test which only checks that one of
        # them is right, which is how two of them came to exist (issue
        # 5115).
        router = _PlacementRouter(
            claim=None, rowcounts={'cluster_update': 0},
            cluster_row=_cluster_row(
                total_cpus=20, claimed_cpus=0, unclaimed_used_cpus=18))
        result = self._run(router)

        engine = mock.MagicMock()
        autocommit = mock.MagicMock()
        autocommit.execute.side_effect = router.on('autocommit')
        engine.connect.return_value.__enter__.return_value = autocommit
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            shared = mariadb._cluster_capacity_dimensions(
                {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 20})

        self.assertEqual(shared, result['dimensions'])

    def test_the_cluster_stage_migrates_nothing(self):
        # The one argument the two callers differ on. A claim create
        # moves a namespace's drawdown out of the unclaimed sums and so
        # reports the state after that move; an admission moves nothing
        # between the sums, so it passes no migration figure and the
        # detail describes the row as it stands. Passing one here would
        # credit the refusal with room it never had.
        router = _PlacementRouter(
            claim=None, rowcounts={'cluster_update': 0},
            cluster_row=_cluster_row(
                total_cpus=20, claimed_cpus=0, unclaimed_used_cpus=18))
        with mock.patch('shakenfist.mariadb._cluster_capacity_dimensions',
                        return_value=[]) as mock_dimensions:
            result = self._run(router)

        self.assertEqual('cluster', result['failing_stage'])
        mock_dimensions.assert_called_once_with(
            {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 20})

    def test_claim_denial_reports_the_claim_limits(self):
        # A rowcount of zero on the claim increment is the ceiling
        # refusing, and the denial has to say which dimension was over
        # and by how much against what -- a refusal an operator cannot
        # size a claim from is not actionable. The figures come from a
        # read taken after the rollback, so this is also what says that
        # read happens at all.
        router = _PlacementRouter(
            claim=_claim_row(limit_cpus=8, used_cpus=6),
            rowcounts={'claim_update': 0})
        result = self._run(router)

        self.assertEqual('claim', result['failing_stage'])
        detail = {d['dimension']: d for d in result['dimensions']}
        self.assertEqual(8.0, detail['cpus']['limit'])
        self.assertEqual(6.0, detail['cpus']['used'])
        self.assertTrue(detail['cpus']['exceeded'])

    def test_a_claim_denial_names_the_claim_it_was_refused_against(self):
        # A refusal an operator can act on has to say which claim to
        # grow, not merely which namespace overspent: a namespace whose
        # claim was grown by delete-and-create leaves a trail spanning
        # several claims, and the namespace name alone cannot pick one
        # out.
        router = _PlacementRouter(
            claim=_claim_row(limit_cpus=8, used_cpus=6),
            rowcounts={'claim_update': 0})
        result = self._run(router)

        self.assertEqual('claim', result['failing_stage'])
        self.assertEqual(str(CLAIM1), result['claim_uuid'])
        # Nothing was charged -- the transaction rolled back -- so the
        # uuid is an identity and not an accounting entry.
        self.assertFalse(result['claim_over_limit'])
        self.assertEqual([], result['claim_dimensions'])

    def test_a_node_denial_names_no_claim(self):
        # The discriminating case: the namespace *does* hold a claim, so
        # a reply that reported it here would tell an operator to grow a
        # claim that was never the constraint. The node refused, and the
        # claim is not what has to change.
        router = _PlacementRouter(
            claim=_claim_row(), node_row=_capacity_row(used_cpus=47),
            rowcounts={'node_claim': 0})
        result = self._run(router)

        self.assertEqual('node', result['failing_stage'])
        self.assertEqual('', result['claim_uuid'])

    def test_a_cluster_denial_names_no_claim(self):
        # An unclaimed namespace refused by D14's unclaimed guard has no
        # claim to name at all.
        router = _PlacementRouter(
            claim=None, rowcounts={'cluster_update': 0},
            cluster_row=_cluster_row(
                total_cpus=20, claimed_cpus=0, unclaimed_used_cpus=18))
        result = self._run(router)

        self.assertEqual('cluster', result['failing_stage'])
        self.assertEqual('', result['claim_uuid'])

    def test_a_claim_stage_denial_can_never_carry_an_empty_claim_uuid(self):
        # The contradiction this invariant forbids: a refusal that says
        # it was the claim which refused, and then cannot say which
        # claim. Asserted two ways, because each catches a different
        # regression.
        #
        # First over every denial shape the primitive can produce, so a
        # future stage that forgets to carry the uuid fails here.
        scenarios = {
            'claim': _PlacementRouter(
                claim=_claim_row(limit_cpus=8, used_cpus=6),
                rowcounts={'claim_update': 0}),
            'cluster': _PlacementRouter(
                claim=None, rowcounts={'cluster_update': 0}),
            'node': _PlacementRouter(
                claim=_claim_row(), rowcounts={'node_claim': 0}),
        }
        for stage, router in scenarios.items():
            result = self._run(router)
            self.assertEqual(stage, result['failing_stage'])
            if stage == 'claim':
                self.assertNotEqual(
                    '', result['claim_uuid'],
                    'a claim-stage denial must name the claim that '
                    'refused')
            else:
                self.assertEqual(
                    '', result['claim_uuid'],
                    f'a {stage} denial was refused against no claim')

        # And then at every raise site, because the assertions above can
        # only test the denial shapes this test happens to build: a
        # second claim-stage raise added later would refuse with no claim
        # named and nothing here would notice. Read from the syntax tree
        # rather than matching the source line, so re-wrapping the raise
        # does not fail a test about its arguments.
        tree = ast.parse(textwrap.dedent(
            inspect.getsource(mariadb._direct_admit_instance_placement)))

        def _stage_of(node):
            # Either call form, because this test is about the arguments
            # a raise carries and must not fail a rewrite that only
            # moves them.
            if node.args and isinstance(node.args[0], ast.Constant):
                return node.args[0].value
            for keyword in node.keywords:
                if (keyword.arg == 'stage'
                        and isinstance(keyword.value, ast.Constant)):
                    return keyword.value.value
            return None

        claim_raises = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == '_AdmissionDenied'
            and _stage_of(node) == 'claim']

        self.assertEqual(
            1, len(claim_raises),
            'the number of claim-stage denial sites changed; each one '
            'must name the claim that refused')
        for node in claim_raises:
            self.assertEqual(
                2, len(node.args) + len(node.keywords),
                'a claim-stage denial was raised with the stage alone '
                'and no uuid for the claim that refused; either '
                "_AdmissionDenied('claim', uuid) or claim_uuid=uuid "
                'satisfies this')

    def test_node_denial_reports_the_demand_dimension_too(self):
        # A node guard can refuse on the D13 clause with every
        # allocation dimension fitting, and a denial with no exceeded
        # dimension at all is exactly what an operator needs told.
        router = _PlacementRouter(rowcounts={'node_claim': 0})
        result = self._run(router)

        self.assertEqual('node', result['failing_stage'])
        detail = {d['dimension']: d for d in result['dimensions']}
        self.assertIn('demand', detail)
        # 0.75 x 16 schedulable threads.
        self.assertEqual(12.0, detail['demand']['limit'])
        # cpu_load_1 of 4.0 plus the row's expected_demand of 8.5.
        self.assertEqual(12.5, detail['demand']['used'])
        self.assertEqual(10.0, detail['demand']['requested'])
        self.assertTrue(detail['demand']['exceeded'])
        self.assertFalse(detail['cpus']['exceeded'])
        # The two terms of used mean different things -- ground truth
        # versus feedforward estimate -- so they are also reported
        # separately (issue 3913), and only on the demand dimension.
        self.assertEqual(4.0, detail['demand']['cpu_load_1'])
        self.assertEqual(8.5, detail['demand']['expected_demand'])
        self.assertNotIn('cpu_load_1', detail['cpus'])
        self.assertNotIn('expected_demand', detail['cpus'])

    def test_a_node_denial_names_the_held_term(self):
        # A node with five of its twelve cpus placed and four booked
        # refuses a four cpu request, where the placed term alone (5 + 4
        # of 12) would have fitted it. The detail has to recompute the
        # comparison the guard made, or a refusal arrives naming no
        # exceeded dimension at all -- and it has to say how much of
        # used was a booking, because "this node is full" and "this node
        # is booked" are different facts for whoever reads the event.
        router = _PlacementRouter(node_row=_capacity_row(
            limit_cpus=12, used_cpus=5, held_cpus=4, expected_demand=0.0),
            rowcounts={'node_claim': 0})
        result = self._run(router)

        self.assertEqual('node', result['failing_stage'])
        detail = {d['dimension']: d for d in result['dimensions']}
        self.assertEqual(12.0, detail['cpus']['limit'])
        self.assertEqual(9.0, detail['cpus']['used'])
        self.assertEqual(4.0, detail['cpus']['held'])
        self.assertEqual(4.0, detail['cpus']['requested'])
        self.assertTrue(detail['cpus']['exceeded'])
        self.assertEqual(1.0, detail['cpus']['shortfall'])
        # The placed term on its own does fit, which is what makes this
        # a refusal the held term caused.
        self.assertLessEqual(
            detail['cpus']['used'] - detail['cpus']['held']
            + detail['cpus']['requested'], detail['cpus']['limit'])

    def test_the_held_term_is_reported_only_where_there_is_one(self):
        # The node stage has a held account; the claim and cluster
        # stages do not, and the demand dimension is not an allocation
        # at all. A zero on any of those would say a guard weighed a
        # term it never read.
        router = _PlacementRouter(rowcounts={'node_claim': 0})
        node = {d['dimension']: d for d in self._run(router)['dimensions']}
        for dimension in ('cpus', 'memory_mb', 'disk_gb'):
            self.assertIn('held', node[dimension])
        self.assertNotIn('held', node['demand'])

        router = _PlacementRouter(claim=_claim_row(limit_cpus=8, used_cpus=6),
                                  rowcounts={'claim_update': 0})
        claim = self._run(router)
        self.assertEqual('claim', claim['failing_stage'])
        for dimension in claim['dimensions']:
            self.assertNotIn('held', dimension)

        router = _PlacementRouter(claim=None,
                                  rowcounts={'cluster_update': 0})
        cluster = self._run(router)
        self.assertEqual('cluster', cluster['failing_stage'])
        for dimension in cluster['dimensions']:
            self.assertNotIn('held', dimension)

    def test_an_allocation_denial_with_quiet_demand_is_not_waivable(self):
        # The converse of the demand-only case, and the one that decides
        # the waiver does *not* fire: a node refused on cpus while its
        # demand sits comfortably under target must report exactly
        # {'cpus'} as exceeded. Asserting this alongside
        # test_a_node_under_target_does_not_report_demand_exceeded
        # matters because that test passes for the weaker reason that
        # nothing at all is exceeded.
        router = _PlacementRouter(
            node_row=_capacity_row(used_cpus=47, expected_demand=0.5),
            rowcounts={'node_claim': 0})
        result = self._run(router)

        detail = {d['dimension']: d for d in result['dimensions']}
        self.assertTrue(detail['cpus']['exceeded'])
        self.assertFalse(detail['demand']['exceeded'])
        self.assertEqual(
            {'cpus'},
            {d['dimension'] for d in result['dimensions'] if d['exceeded']})

        denial = exceptions.CapacityAdmissionDenied(
            result['failing_stage'], result['dimensions'])
        self.assertFalse(denial.demand_only)

    def test_a_node_under_target_does_not_report_demand_exceeded(self):
        # The discriminating case for an uncharged demand clause.
        # Measured load 4.0 plus
        # expected_demand 0.5 is 4.5 against a budget of 12.0, so the
        # clause passed on demand and the node refused on something
        # else. Charging the placement's 10.0 would push 4.5 over 12.0
        # and report a refusal the clause never made -- which would
        # then make the denial look demand_only and fire the
        # demand-only waiver for a denial it must not touch.
        router = _PlacementRouter(
            node_row=_capacity_row(expected_demand=0.5),
            rowcounts={'node_claim': 0})
        result = self._run(router)

        detail = {d['dimension']: d for d in result['dimensions']}
        self.assertEqual(12.0, detail['demand']['limit'])
        self.assertEqual(4.5, detail['demand']['used'])
        self.assertEqual(10.0, detail['demand']['requested'])
        self.assertFalse(detail['demand']['exceeded'])

        denial = exceptions.CapacityAdmissionDenied(
            result['failing_stage'], result['dimensions'])
        self.assertFalse(denial.demand_only)

    def test_denied_admission_is_not_an_rpc_failure(self):
        # A caller that conflated the two would walk to the next
        # candidate on a database blip and eventually 507 a create that
        # had plenty of capacity.
        router = _PlacementRouter(claim=None,
                                  rowcounts={'cluster_update': 0})
        result = self._run(router)
        self.assertTrue(result['success'])
        self.assertEqual('', result['error'])


class MockDoubleClaimDenialTestCase(base.ShakenFistTestCase):
    """The double's denial reply carries claim_uuid, as the real one does.

    Callers are written against mock_mariadb, so a field the primitive
    reports and the double does not is a field no caller-side test can
    exercise -- which is how the admitted path's claim_uuid came to be
    the only one populated in the first place.
    """

    def setUp(self):
        super().setUp()
        self.db = mock_mariadb_fixture.MockMariaDB(self, node_count=1)
        # The double only tests this row for presence.
        self.db.instance_attributes[str(INST1)] = SimpleNamespace()

    def _admit(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': str(NODE1), 'cpus': 4, 'memory_mb': 4096,
            'disk_gb': 20, 'placement_json': PLACEMENT_JSON,
        }
        args.update(kwargs)
        return self.db._mariadb_admit_instance_placement(**args)

    def test_a_claim_denial_names_the_claim_that_refused(self):
        claim = self.db.set_namespace_claim(
            'ci-1', limit_cpus=2, limit_memory_mb=16384, limit_disk_gb=100,
            claim_uuid=CLAIM1)
        self.db.set_node_capacity(
            NODE1, limit_cpus=48, limit_memory_mb=196608, limit_disk_gb=500)

        result = self._admit()

        self.assertEqual('claim', result['failing_stage'])
        self.assertEqual(claim['uuid'], result['claim_uuid'])
        # The denial charged nothing, exactly as the rollback does.
        self.assertEqual(0, claim['used_cpus'])

    def test_a_node_denial_names_no_claim(self):
        self.db.set_namespace_claim(
            'ci-1', limit_cpus=48, limit_memory_mb=196608,
            limit_disk_gb=500, claim_uuid=CLAIM1)
        self.db.set_node_capacity(
            NODE1, limit_cpus=2, limit_memory_mb=196608, limit_disk_gb=500)

        result = self._admit()

        self.assertEqual('node', result['failing_stage'])
        self.assertEqual('', result['claim_uuid'])

    def test_an_admission_still_names_the_claim_it_charged(self):
        # The property the double already had, kept: adding the denial
        # case must not have moved the assignment off the admitted path.
        claim = self.db.set_namespace_claim(
            'ci-1', limit_cpus=48, limit_memory_mb=196608,
            limit_disk_gb=500, claim_uuid=CLAIM1)
        self.db.set_node_capacity(
            NODE1, limit_cpus=48, limit_memory_mb=196608, limit_disk_gb=500)

        result = self._admit()

        self.assertTrue(result['admitted'])
        self.assertEqual(claim['uuid'], result['claim_uuid'])


class AdmitMoveTestCase(_PlacementMixin, base.ShakenFistTestCase):
    """The old node's floored decrement, and reference rewriting."""

    def _call(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': str(NODE2), 'old_node_uuid': str(NODE1), 'cpus': 4,
            'memory_mb': 4096, 'disk_gb': 20, 'demand_add': 10.0,
            'target_load': 0.75, 'enforce': True,
            'placement_json': PLACEMENT_JSON,
        }
        args.update(kwargs)
        return mariadb._direct_admit_instance_placement(**args)

    def test_move_decrements_the_old_node_and_claims_the_new_one(self):
        router = _PlacementRouter()
        result = self._run(router)

        self.assertTrue(result['admitted'])
        node_updates = [text for text in router.statements('UPDATE')
                        if 'UPDATE scheduler_node_capacity' in text]
        self.assertEqual(2, len(node_updates))
        # The lower uuid is touched first whichever direction the move
        # goes, so two moves crossing between the same pair of nodes
        # cannot take each other's rows in opposite orders.
        self.assertNotIn('expected_demand=', node_updates[0])
        self.assertIn('expected_demand=', node_updates[1])

    def test_move_to_a_lower_uuid_still_touches_rows_in_uuid_order(self):
        router = _PlacementRouter()
        self._run(router, node_uuid=str(NODE1), old_node_uuid=str(NODE2))
        node_updates = [text for text in router.statements('UPDATE')
                        if 'UPDATE scheduler_node_capacity' in text]
        self.assertEqual(2, len(node_updates))
        # NODE1 is the target here and sorts first, so its claim runs
        # before the decrement of NODE2.
        self.assertIn('expected_demand=', node_updates[0])
        self.assertNotIn('expected_demand=', node_updates[1])

    def test_a_move_does_not_touch_the_namespace_side(self):
        # Both the cluster singleton's unclaimed sums and a claim's
        # used_* are namespace-denominated and node-independent, and a
        # move never changes namespace, so there is nothing to wash: an
        # increment here has no matching decrement (the old node's row
        # is the other side of the ledger) and inflates the namespace by
        # one instance per move until the next reconcile pass.
        router = _PlacementRouter(claim=None)
        self._run(router)
        self.assertEqual([], [text for text in router.statements('UPDATE')
                              if 'UPDATE cluster_capacity' in text])

    def test_a_move_does_not_draw_down_a_claim_either(self):
        # ...and with no claim branch there is no over-limit read-back
        # either: a move consumes nothing new on the namespace side, so
        # it cannot have pushed the claim over anything. A claim already
        # over its limits -- which an unguarded ground-truth write can
        # still produce -- must therefore not be reported again on every
        # subsequent move of an unrelated instance.
        router = _PlacementRouter(claim=_claim_row(
            limit_cpus=8, used_cpus=10))
        result = self._run(router)
        self.assertEqual([], [text for text in router.statements('UPDATE')
                              if 'UPDATE namespace_claims' in text])
        self.assertFalse(result['claim_over_limit'])
        self.assertEqual([], result['claim_dimensions'])
        self.assertEqual([], [text for text in router.transactional
                              if 'FROM namespace_claims' in text])

    def test_expected_demand_is_never_decremented(self):
        # The D13 term decays with instance age and the reconciler
        # recomputes it, so crediting the original contribution back
        # would over-credit a node whose contribution had decayed.
        router = _PlacementRouter()
        self._run(router)
        decrement = [text for text in router.statements('UPDATE')
                     if 'UPDATE scheduler_node_capacity' in text
                     and 'expected_demand=' not in text][0]
        self.assertIn('used_cpus=', decrement)

    def test_floored_decrement_clamps_and_says_so(self):
        router = _PlacementRouter(rowcounts={'node_decrement': 0},
                                  node_row=_capacity_row(
                                      used_cpus=1, used_memory_mb=1024,
                                      used_disk_gb=5))
        result = self._run(router)

        self.assertTrue(result['admitted'])
        self.assertTrue(result['clamped'])
        clamps = [text for text in router.statements('UPDATE')
                  if 'greatest' in text.lower()]
        self.assertEqual(1, len(clamps))
        self.assertIn('greatest', clamps[0].lower())
        # It is the *old* node's counters a move can clamp, and the
        # detail names it -- not the move's target (issue 4050).
        self.assertEqual([{
            'counter': str(NODE1),
            'shortfall_cpus': 3,
            'shortfall_memory_mb': 3072,
            'shortfall_disk_gb': 15}], result['clamps'])

    def test_a_clean_move_reports_no_clamp_detail(self):
        router = _PlacementRouter()
        result = self._run(router)
        self.assertTrue(result['admitted'])
        self.assertFalse(result['clamped'])
        self.assertEqual([], result['clamps'])

    def test_absent_old_node_row_is_not_a_clamp(self):
        # The fail-open again: no row at all is not the same condition
        # as a row whose counters are already too low.
        router = _PlacementRouter(rowcounts={'node_decrement': 0,
                                             'node_clamp': 0})
        result = self._run(router)
        self.assertTrue(result['admitted'])
        self.assertFalse(result['clamped'])

    def test_replacing_onto_the_same_node_is_not_a_move(self):
        router = _PlacementRouter()
        self._run(router, node_uuid=str(NODE1), old_node_uuid=str(NODE1))
        node_updates = [text for text in router.statements('UPDATE')
                        if 'UPDATE scheduler_node_capacity' in text]
        self.assertEqual(1, len(node_updates))
        self.assertIn('expected_demand=', node_updates[0])

    def test_every_stale_reference_row_is_deleted_before_the_insert(self):
        # Deleting only the old node's row is what let duplicate
        # placement rows survive, and the reconciler's ledger charges an
        # instance to every node holding one.
        router = _PlacementRouter()
        self._run(router)
        refs = [text for text, _ in router.executed
                if 'object_references' in text and not
                text.startswith('SELECT')]
        self.assertEqual(2, len(refs))
        self.assertTrue(refs[0].startswith('DELETE'))
        self.assertNotIn('source_uuid', refs[0])
        self.assertTrue(refs[1].startswith('INSERT'))

    def test_reference_insert_matches_record_relationship_conventions(self):
        router = _PlacementRouter()
        self._run(router)
        insert = [(text, stmt) for text, stmt in router.executed
                  if text.startswith('INSERT INTO object_references')][0]
        params = insert[1].compile(dialect=MYSQL_DIALECT).params
        # The enum columns store the member value, and the uuid columns
        # the dashed 36 character form -- the conventions the
        # reconciler's ground-truth query reads.
        self.assertEqual('node', params['source_object_type'])
        self.assertEqual('instance', params['target_object_type'])
        self.assertEqual('instance_location', params['relationship'])
        self.assertIsNone(params['relationship_value'])
        self.assertEqual(str(NODE2), params['source_uuid'])
        self.assertEqual(str(INST1), params['target_uuid'])


class AdmitInputValidationTestCase(_PlacementMixin, base.ShakenFistTestCase):
    """Bad input fails the RPC rather than being papered over."""

    def _call(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': str(NODE1), 'old_node_uuid': '', 'cpus': 4,
            'memory_mb': 4096, 'disk_gb': 20, 'demand_add': 10.0,
            'target_load': 0.75, 'enforce': True,
            'placement_json': PLACEMENT_JSON,
        }
        args.update(kwargs)
        return mariadb._direct_admit_instance_placement(**args)

    def test_missing_attributes_row_is_an_error_not_a_denial(self):
        # Callers create instances before placing them, so a missing
        # attributes row is a bug. Inserting one here would produce a row
        # missing every other attribute the create path sets.
        router = _PlacementRouter(rowcounts={'attributes': 0})
        result = self._run(router)

        self.assertFalse(result['success'])
        self.assertFalse(result['admitted'])
        self.assertIn('instance_attributes', result['error'])
        # And the placement references were not rewritten.
        self.assertEqual([], [text for text, _ in router.executed
                              if text.startswith('DELETE')])

    def test_malformed_uuid_is_refused_before_any_write(self):
        router = _PlacementRouter()
        result = self._run(router, node_uuid='not-a-uuid')
        self.assertFalse(result['success'])
        self.assertIn('malformed uuid', result['error'])
        self.assertEqual([], router.executed)

    def test_empty_placement_json_is_refused(self):
        router = _PlacementRouter()
        result = self._run(router, placement_json='')
        self.assertFalse(result['success'])
        self.assertEqual([], router.executed)

    def test_invalid_placement_json_is_refused(self):
        # The column is JSON typed, so garbage would otherwise surface
        # as an opaque MariaDB error deep inside the transaction.
        router = _PlacementRouter()
        result = self._run(router, placement_json='{not json')
        self.assertFalse(result['success'])
        self.assertIn('valid JSON', result['error'])
        self.assertEqual([], router.executed)

    def _run_with_transaction_error(self, error):
        """A working probe connection and a transaction that always fails."""
        router = _PlacementRouter()
        engine = mock.MagicMock()
        transaction = mock.MagicMock()
        transaction.execute.side_effect = error
        autocommit = mock.MagicMock()
        autocommit.execute.side_effect = router.on('autocommit')
        engine.begin.return_value.__enter__.return_value = transaction
        engine.connect.return_value.__enter__.return_value = autocommit
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            return self._call()

    def test_operational_error_is_a_failed_rpc(self):
        result = self._run_with_transaction_error(_operational_error(1064))
        self.assertFalse(result['success'])
        self.assertFalse(result['admitted'])
        self.assertIn('MariaDB error', result['error'])

    def test_integrity_error_is_a_failed_rpc(self):
        result = self._run_with_transaction_error(
            IntegrityError('stmt', {}, Exception('x')))
        self.assertFalse(result['success'])

    def test_a_failed_probe_is_a_failed_rpc(self):
        # The probes moved out of the transaction, but they are still
        # part of the operation: a database that cannot answer them must
        # not read as an admission or a denial.
        engine = mock.MagicMock()
        autocommit = mock.MagicMock()
        autocommit.execute.side_effect = _operational_error(2006)
        engine.connect.return_value.__enter__.return_value = autocommit
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            result = self._call()
        self.assertFalse(result['success'])
        self.assertFalse(result['admitted'])
        self.assertIn('MariaDB error', result['error'])
        engine.begin.assert_not_called()


class ReleaseTestCase(_PlacementMixin, base.ShakenFistTestCase):
    """Floored decrements, idempotence and the no-op reply."""

    def _call(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': '', 'cpus': 4, 'memory_mb': 4096, 'disk_gb': 20,
        }
        args.update(kwargs)
        return mariadb._direct_release_instance_placement(**args)

    def test_release_follows_the_references(self):
        router = _PlacementRouter(claim=None, reference_nodes=[NODE1])
        result = self._run(router)

        self.assertTrue(result['released'])
        self.assertFalse(result['clamped'])
        updates = router.statements('UPDATE')
        self.assertTrue(any('UPDATE cluster_capacity' in u for u in updates))
        self.assertTrue(any('UPDATE scheduler_node_capacity' in u
                            for u in updates))
        self.assertEqual(1, len([text for text, _ in router.executed
                                 if text.startswith('DELETE')]))

    def test_a_release_leaves_the_high_water_mark_alone(self):
        # A high-water mark does not come down, and a release is exactly
        # the event it exists to survive: the whole defect it answers is
        # a namespace that deleted its instances before anybody asked
        # what it used. Neither the guarded decrement nor its clamp may
        # name the mark.
        router = _PlacementRouter(claim=_claim_row(used_cpus=8),
                                  reference_nodes=[NODE1],
                                  rowcounts={'namespace_decrement': 0})
        self._run(router)
        claim_updates = [text for text in router.statements('UPDATE')
                         if 'UPDATE namespace_claims' in text]
        # Both the guarded decrement and the clamp behind it ran.
        self.assertEqual(2, len(claim_updates), claim_updates)
        for update in claim_updates:
            self.assertIn('used_cpus=', update)
            self.assertNotIn('peak_used', update)

    def test_release_runs_in_canonical_order(self):
        # The same order admission uses (cluster or claim, then node), so
        # a release cannot deadlock against a concurrent admission.
        router = _PlacementRouter(claim=None, reference_nodes=[NODE1])
        self._run(router)
        updates = router.statements('UPDATE')
        self.assertIn('cluster_capacity', updates[0])
        self.assertIn('scheduler_node_capacity', updates[1])

    def test_release_of_a_claimed_namespace_hits_the_claim(self):
        router = _PlacementRouter(claim=_claim_row(used_cpus=8),
                                  reference_nodes=[NODE1])
        self._run(router)
        updates = router.statements('UPDATE')
        self.assertTrue(any('UPDATE namespace_claims' in u for u in updates))
        self.assertFalse(any('UPDATE cluster_capacity' in u
                             for u in updates))

    def test_a_named_node_still_consults_the_references(self):
        # A named node filters the located rows rather than replacing
        # them, so the lookup runs in both call forms.
        router = _PlacementRouter(claim=None, reference_nodes=[NODE2])
        result = self._run(router, node_uuid=str(NODE2))

        self.assertTrue(result['released'])
        self.assertEqual(1, len([text for text in router.statements('SELECT')
                                 if 'FROM object_references' in text]))

    def test_a_named_node_holding_no_reference_releases_nothing(self):
        # The repeated-delete shape: _delete_globally() names the node
        # from the never-cleared placement attribute, and an instance
        # which ended in state error reaches it on every delete attempt.
        # Trusting the name would decrement the counters again each
        # time, and the floors cannot catch it because other instances'
        # usage keeps the counters above the released amount.
        router = _PlacementRouter(claim=None, reference_nodes=[])
        result = self._run(router, node_uuid=str(NODE2))

        self.assertTrue(result['success'])
        self.assertFalse(result['released'])
        self.assertEqual([], router.statements('UPDATE'))
        self.assertEqual([], [text for text, _ in router.executed
                              if text.startswith('DELETE')])

    def test_a_named_node_which_is_not_the_located_one_releases_nothing(self):
        router = _PlacementRouter(claim=None, reference_nodes=[NODE1])
        result = self._run(router, node_uuid=str(NODE2))

        self.assertTrue(result['success'])
        self.assertFalse(result['released'])
        self.assertEqual([], router.statements('UPDATE'))

    def test_a_named_node_releases_only_its_own_row(self):
        router = _PlacementRouter(claim=None,
                                  reference_nodes=[NODE1, NODE2])
        result = self._run(router, node_uuid=str(NODE2))

        self.assertTrue(result['released'])
        node_updates = [text for text in router.statements('UPDATE')
                        if 'UPDATE scheduler_node_capacity' in text]
        self.assertEqual(1, len(node_updates))

    def test_a_named_node_release_deletes_only_its_own_row(self):
        # The rows deleted are exactly the rows credited back. A
        # historical duplicate on another node keeps both its row and
        # its charge -- deleting it without a decrement would strand
        # that node's charge until the next reconcile pass.
        router = _PlacementRouter(claim=None,
                                  reference_nodes=[NODE1, NODE2])
        result = self._run(router, node_uuid=str(NODE2))

        self.assertTrue(result['released'])
        deletes = [stmt for text, stmt in router.executed
                   if text.startswith('DELETE')]
        self.assertEqual(1, len(deletes))
        _, params = _compiled(deletes[0])
        sources = [v for k, v in params.items()
                   if k.startswith('source_uuid')]
        self.assertEqual([[str(NODE2)]], sources)

    def test_double_release_is_a_harmless_no_op(self):
        # No reference rows and no node named: nothing was held, so
        # decrementing would take capacity from an instance that never
        # had it.
        router = _PlacementRouter(claim=None, reference_nodes=[])
        result = self._run(router)

        self.assertTrue(result['success'])
        self.assertFalse(result['released'])
        self.assertEqual([], router.statements('UPDATE'))
        self.assertEqual([], [text for text, _ in router.executed
                              if text.startswith('DELETE')])

    def test_clamped_node_decrement_is_reported(self):
        router = _PlacementRouter(claim=None, reference_nodes=[NODE1],
                                  rowcounts={'node_decrement': 0},
                                  node_row=_capacity_row(
                                      used_cpus=1, used_memory_mb=1024,
                                      used_disk_gb=5))
        result = self._run(router)
        self.assertTrue(result['released'])
        self.assertTrue(result['clamped'])
        # The detail says which counter drifted -- the node whose row
        # clamped, which the caller's node_uuid argument need not name
        # -- and by how much per dimension (issue 4050).
        self.assertEqual([{
            'counter': str(NODE1),
            'shortfall_cpus': 3,
            'shortfall_memory_mb': 3072,
            'shortfall_disk_gb': 15}], result['clamps'])

    def test_clamped_namespace_decrement_is_reported(self):
        router = _PlacementRouter(claim=None, reference_nodes=[NODE1],
                                  rowcounts={'namespace_decrement': 0},
                                  cluster_row=_cluster_row(
                                      unclaimed_used_cpus=1))
        result = self._run(router)
        self.assertTrue(result['clamped'])
        # An unclaimed namespace's release decrements the cluster
        # singleton's unclaimed sums, and the detail names that counter
        # rather than any node.
        self.assertEqual([{
            'counter': 'cluster_unclaimed',
            'shortfall_cpus': 3,
            'shortfall_memory_mb': 0,
            'shortfall_disk_gb': 0}], result['clamps'])

    def test_a_clean_release_reports_no_clamp_detail(self):
        router = _PlacementRouter(claim=None, reference_nodes=[NODE1])
        result = self._run(router)
        self.assertTrue(result['released'])
        self.assertFalse(result['clamped'])
        self.assertEqual([], result['clamps'])

    def test_duplicate_placements_release_every_node_once(self):
        router = _PlacementRouter(claim=None,
                                  reference_nodes=[NODE1, NODE2, NODE1])
        self._run(router)
        node_updates = [text for text in router.statements('UPDATE')
                        if 'UPDATE scheduler_node_capacity' in text]
        self.assertEqual(2, len(node_updates))
        # The namespace side is charged once per instance however many
        # nodes hold a reference.
        cluster_updates = [text for text in router.statements('UPDATE')
                           if 'UPDATE cluster_capacity' in text]
        self.assertEqual(1, len(cluster_updates))

    def test_malformed_uuid_is_refused(self):
        router = _PlacementRouter()
        result = self._run(router, node_uuid='not-a-uuid')
        self.assertFalse(result['success'])
        self.assertIn('malformed uuid', result['error'])


class SnapshotIsolationInvariantTestCase(_PlacementMixin,
                                         base.ShakenFistTestCase):
    """No plain SELECT may precede the first guarded UPDATE.

    innodb_snapshot_isolation is ON by default from MariaDB 11.6.2. A
    plain SELECT inside the transaction establishes its read view early,
    and every later guarded UPDATE against a row another admission has
    since changed then aborts with ER_CHECKREAD (1020) rather than
    blocking and re-evaluating its WHERE. A benchmark predicted it, and
    validation against a server with the variable ON reproduced it as 46
    of 50 concurrent admissions exhausting the retry budget and 500ing
    an instance create.

    These are the structural regression tests for that. The live suite's
    PlacementAdmissionConcurrencyLiveTestCase is the behavioural one,
    but it only bites against a real server with the variable ON, which
    the debian-12 CI runner does not have.
    """

    def _admit(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': str(NODE1), 'old_node_uuid': '', 'cpus': 4,
            'memory_mb': 4096, 'disk_gb': 20, 'demand_add': 10.0,
            'target_load': 0.75, 'enforce': True,
            'placement_json': PLACEMENT_JSON,
        }
        args.update(kwargs)
        return mariadb._direct_admit_instance_placement(**args)

    def _release(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': '', 'cpus': 4, 'memory_mb': 4096, 'disk_gb': 20,
        }
        args.update(kwargs)
        return mariadb._direct_release_instance_placement(**args)

    def _assert_opens_with_an_update(self, router):
        self.assertNotEqual(
            [], router.transactional,
            'the transaction issued no statements at all')
        self.assertTrue(
            router.transactional[0].startswith('UPDATE'),
            'the transaction opened with %r, which is not a guarded '
            'UPDATE -- see the ER_CHECKREAD invariant in mariadb.py'
            % router.transactional[0].split('\n')[0])

    def _assert_no_read_before_the_first_write(self, router):
        writes = [i for i, text in enumerate(router.transactional)
                  if not text.startswith('SELECT')]
        self.assertNotEqual([], writes)
        self.assertEqual(
            [], [text for text in router.transactional[:writes[0]]
                 if text.startswith('SELECT')])

    def test_an_unclaimed_admission_opens_with_the_cluster_update(self):
        self._call = self._admit
        router = _PlacementRouter(claim=None)
        self._run(router)
        self._assert_opens_with_an_update(router)
        self.assertIn('UPDATE cluster_capacity', router.transactional[0])

    def test_a_claimed_admission_opens_with_the_claim_update(self):
        self._call = self._admit
        router = _PlacementRouter(claim=_claim_row())
        self._run(router)
        self._assert_opens_with_an_update(router)
        self.assertIn('UPDATE namespace_claims', router.transactional[0])

    def test_a_move_opens_with_a_node_update(self):
        # A move skips the cluster/claim stage entirely, so the first
        # statement is one of the two scheduler_node_capacity writes.
        self._call = self._admit
        router = _PlacementRouter(claim=None)
        self._run(router, old_node_uuid=str(NODE2))
        self._assert_opens_with_an_update(router)
        self.assertIn('UPDATE scheduler_node_capacity',
                      router.transactional[0])

    def test_a_fully_unguarded_admission_still_opens_with_an_update(self):
        # No node capacity row and no cluster singleton: every guard
        # fails open, and the first statement is the placement attribute
        # write. Still an UPDATE, still no early read view.
        self._call = self._admit
        router = _PlacementRouter(claim=None, node_row=None,
                                  cluster_row=None)
        result = self._run(router)
        self.assertTrue(result['admitted'])
        self.assertTrue(result['unguarded'])
        self._assert_opens_with_an_update(router)

    def test_a_release_opens_with_the_floored_namespace_decrement(self):
        self._call = self._release
        router = _PlacementRouter(claim=None, reference_nodes=[NODE1])
        self._run(router)
        self._assert_opens_with_an_update(router)
        self.assertIn('UPDATE cluster_capacity', router.transactional[0])

    def test_the_probes_run_outside_the_transaction(self):
        self._call = self._admit
        router = _PlacementRouter(claim=_claim_row())
        self._run(router)
        # The branch select and both presence probes ran in autocommit.
        self.assertTrue(any('FROM namespace_claims' in text
                            for text in router.autocommit))
        self.assertTrue(any('FROM scheduler_node_capacity' in text
                            for text in router.autocommit))
        self.assertTrue(any('FROM cluster_capacity' in text
                            for text in router.autocommit))

    def test_the_reference_lookup_runs_outside_the_release_transaction(self):
        self._call = self._release
        router = _PlacementRouter(claim=None, reference_nodes=[NODE1])
        self._run(router)
        self.assertTrue(any('FROM object_references' in text
                            for text in router.autocommit))
        # The invariant is that no read establishes a read view before
        # the first guarded UPDATE, not that the transaction never
        # reads: the post-release counter read below is a read after our
        # own writes, which is the same thing admission does.
        self._assert_no_read_before_the_first_write(router)
        self.assertEqual(
            [], [text for text in router.transactional
                 if text.startswith('SELECT')
                 and 'FROM object_references' in text])

    def test_the_post_release_counter_read_is_allowed_after_our_writes(self):
        # The release half of the counter read, and safe for the same
        # reason as the admission half: the capacity row it reads is
        # locked by the decrement this transaction already issued.
        self._call = self._release
        router = _PlacementRouter(claim=None, reference_nodes=[NODE1])
        self._run(router)
        self._assert_no_read_before_the_first_write(router)
        self.assertTrue(
            any(text.startswith('SELECT')
                and 'FROM scheduler_node_capacity' in text
                for text in router.transactional))

    def test_the_post_admit_counter_read_is_allowed_after_our_writes(self):
        # Reads after our own writes are safe: those rows are locked by
        # the UPDATEs we already issued, so they cannot move under us.
        self._call = self._admit
        router = _PlacementRouter(claim=None)
        self._run(router)
        self._assert_no_read_before_the_first_write(router)
        self.assertTrue(any(text.startswith('SELECT')
                            for text in router.transactional))

    def test_a_double_release_opens_no_transaction_at_all(self):
        self._call = self._release
        router = _PlacementRouter(claim=None, reference_nodes=[])
        result = self._run(router)
        self.assertFalse(result['released'])
        self.assertEqual([], router.transactional)


class FlooredDecrementTestCase(base.ShakenFistTestCase):
    """_floored_node_decrement's three outcomes."""

    def _run(self, guarded_rowcount, clamp_rowcount, row='default'):
        # The clamp path is guarded UPDATE (miss), pre-clamp SELECT,
        # clamp UPDATE; the ordinary path never reaches the SELECT.
        if row == 'default':
            row = _capacity_row(used_cpus=1, used_memory_mb=1024,
                                used_disk_gb=5)
        conn = mock.MagicMock()
        guarded = mock.MagicMock()
        guarded.rowcount = guarded_rowcount
        select = mock.MagicMock()
        select.first.return_value = row
        clamp = mock.MagicMock()
        clamp.rowcount = clamp_rowcount
        conn.execute.side_effect = [guarded, select, clamp]
        return mariadb._floored_node_decrement(conn, NODE1, 4, 4096, 20), conn

    def test_guarded_decrement_wins_the_ordinary_case(self):
        (touched, clamp_detail), conn = self._run(1, 1)
        self.assertTrue(touched)
        self.assertIsNone(clamp_detail)
        # Neither the pre-clamp read nor the clamp statement was issued.
        self.assertEqual(1, conn.execute.call_count)

    def test_guard_miss_clamps_at_zero(self):
        (touched, clamp_detail), conn = self._run(0, 1)
        self.assertTrue(touched)
        self.assertEqual(3, conn.execute.call_count)
        text, _ = _compiled(conn.execute.call_args_list[2].args[0])
        self.assertIn('greatest', text.lower())
        # The detail names this node and carries the observed drift --
        # released minus the pre-clamp counters, floored at zero -- not
        # the release's own allocation (issue 4050).
        self.assertEqual({
            'counter': str(NODE1),
            'shortfall_cpus': 3,
            'shortfall_memory_mb': 3072,
            'shortfall_disk_gb': 15}, clamp_detail)

    def test_clean_dimensions_report_a_zero_shortfall(self):
        # Only memory drifted: the other two subtract cleanly and say
        # so, rather than reporting the whole released allocation.
        (_, clamp_detail), _ = self._run(
            0, 1, row=_capacity_row(used_cpus=6, used_memory_mb=1024,
                                    used_disk_gb=33))
        self.assertEqual({
            'counter': str(NODE1),
            'shortfall_cpus': 0,
            'shortfall_memory_mb': 3072,
            'shortfall_disk_gb': 0}, clamp_detail)

    def test_absent_row_is_neither_touched_nor_clamped(self):
        (touched, clamp_detail), _ = self._run(0, 0, row=None)
        self.assertFalse(touched)
        self.assertIsNone(clamp_detail)

    def test_guarded_form_tests_used_against_the_release(self):
        (_, _), conn = self._run(1, 1)
        text, _ = _compiled(conn.execute.call_args_list[0].args[0])
        self.assertIn('used_cpus >= %s', text)
        self.assertIn('used_memory_mb >= %s', text)
        self.assertIn('used_disk_gb >= %s', text)


class TransactionRetryTestCase(base.ShakenFistTestCase):
    """Which MariaDB errors re-run the whole transaction (D1)."""

    def test_transient_errnos_are_retryable(self):
        for errno in (1213, 1205, 1020):
            self.assertTrue(
                mariadb._is_retryable_transaction_error(
                    _operational_error(errno)),
                f'{errno} should be retried')

    def test_other_errnos_are_not_retryable(self):
        for errno in (1064, 1146, 1062, 2006):
            self.assertFalse(
                mariadb._is_retryable_transaction_error(
                    _operational_error(errno)),
                f'{errno} should not be retried')

    def test_an_error_with_no_orig_is_not_retryable(self):
        self.assertFalse(
            mariadb._is_retryable_transaction_error(
                OperationalError('stmt', {}, None)))

    def test_retry_runs_again_until_it_succeeds(self):
        attempts = []

        def _flaky():
            attempts.append(1)
            if len(attempts) < 3:
                raise _operational_error(1213)
            return 'done'

        with mock.patch('shakenfist.mariadb.time.sleep'):
            self.assertEqual(
                'done', mariadb._retry_transaction(_flaky, 'test'))
        self.assertEqual(3, len(attempts))

    def test_retry_gives_up_and_re_raises(self):
        with mock.patch('shakenfist.mariadb.time.sleep'):
            self.assertRaises(
                OperationalError, mariadb._retry_transaction,
                lambda: (_ for _ in ()).throw(_operational_error(1205)),
                'test')

    def test_a_non_transient_error_is_not_retried(self):
        attempts = []

        def _broken():
            attempts.append(1)
            raise _operational_error(1064)

        self.assertRaises(
            OperationalError, mariadb._retry_transaction, _broken, 'test')
        self.assertEqual(1, len(attempts))

    def test_the_lock_paths_keep_their_narrower_classification(self):
        # _retry_on_deadlock guards the cluster lock paths, where a 1205
        # means a lease genuinely could not be taken inside the caller's
        # budget. Widening it would eat the caller's acquire timeout.
        self.assertTrue(
            mariadb._is_innodb_deadlock(_operational_error(1213)))
        self.assertFalse(
            mariadb._is_innodb_deadlock(_operational_error(1205)))


class DimensionDetailTestCase(base.ShakenFistTestCase):
    """_capacity_dimension recomputes the guard comparison honestly."""

    def test_exceeded_is_the_guard_comparison(self):
        for used, requested, limit, expected in (
                (6, 4, 10, False),      # exactly fits
                (7, 4, 10, True),
                (0, 48, 48, False),
                (0, 49, 48, True)):
            detail = mariadb._capacity_dimension(
                'cpus', limit, used, requested)
            self.assertEqual(expected, detail['exceeded'],
                             f'{used}+{requested} vs {limit}')

    def test_values_are_floats_for_the_fractional_demand_dimension(self):
        detail = mariadb._capacity_dimension('demand', 12.0, 12.5, 10.0)
        self.assertIsInstance(detail['limit'], float)
        self.assertIsInstance(detail['used'], float)
        self.assertTrue(detail['exceeded'])

    def test_an_uncharged_dimension_reports_state_not_state_plus_request(self):
        # Two clauses test the row's existing state alone and add no
        # request: the demand clause, and a consuming create's three
        # allocation clauses. The detail has to do the same or it names
        # refusals the guard did not make. requested is still reported,
        # because an operator wants to know what the placement would
        # have added.
        for used, requested, limit, charged, expected in (
                (11.0, 10.0, 12.0, True, True),
                (11.0, 10.0, 12.0, False, False),
                (12.5, 10.0, 12.0, False, True),
                (12.0, 0.5, 12.0, False, False)):
            detail = mariadb._capacity_dimension(
                'demand', limit, used, requested, charged=charged)
            self.assertEqual(
                expected, detail['exceeded'],
                f'used {used} requested {requested} limit {limit} '
                f'charged {charged}')
            self.assertEqual(float(requested), detail['requested'])

    def test_the_demand_breakdown_is_present_only_when_supplied(self):
        # The demand dimension's used is two terms that mean different
        # things -- measured load and the feedforward estimate -- so a
        # caller that has them reports them separately (issue 3913). The
        # allocation dimensions have no such split and must not grow
        # spurious zero-valued keys.
        detail = mariadb._capacity_dimension(
            'demand', 12.0, 12.5, 10.0, charged=False,
            cpu_load_1=4.0, expected_demand=8.5)
        self.assertEqual(4.0, detail['cpu_load_1'])
        self.assertEqual(8.5, detail['expected_demand'])
        self.assertEqual(detail['used'],
                         detail['cpu_load_1'] + detail['expected_demand'])

        detail = mariadb._capacity_dimension('cpus', 48.0, 46.0, 4.0)
        self.assertNotIn('cpu_load_1', detail)
        self.assertNotIn('expected_demand', detail)

    def test_the_held_term_is_present_only_when_supplied(self):
        # The node stage's used is two terms as well -- room instances
        # occupy and room a claim has booked -- and which one bound
        # decides whether a refusal means "full", "booked" or "the
        # counter has drifted". Zero is an honest value for a node
        # holding nothing, so a stage with no held account at all must
        # report no key rather than a zero.
        detail = mariadb._capacity_dimension('cpus', 48.0, 46.0, 4.0, held=6.0)
        self.assertEqual(6.0, detail['held'])
        self.assertEqual(46.0, detail['used'])
        self.assertTrue(detail['exceeded'])

        self.assertNotIn('held', mariadb._capacity_dimension(
            'cpus', 48.0, 40.0, 4.0))
        self.assertNotIn('held', mariadb._capacity_dimension(
            'demand', 12.0, 12.5, 10.0, charged=False))

    def test_the_held_term_cannot_be_supplied_by_position(self):
        # Keyword-only for the same reason charged is: the value decides
        # how a refusal reads, and landing in the right argument slot by
        # accident is not a decision anybody made.
        self.assertRaises(
            TypeError, mariadb._capacity_dimension,
            'cpus', 48.0, 46.0, 4.0, 6.0)

    def test_shortfall_is_floored_at_zero_when_it_fits(self):
        # used + requested (46 + 4 = 50) is under the limit (100), so
        # there is no shortfall -- and, critically, not a negative one:
        # a signed value here would be headroom, which the three other
        # fields already let a reader derive.
        detail = mariadb._capacity_dimension('cpus', 100.0, 46.0, 4.0)
        self.assertFalse(detail['exceeded'])
        self.assertEqual(0.0, detail['shortfall'])

    def test_shortfall_is_the_amount_over_the_limit(self):
        # used + requested (46 + 4 = 50) is 2 over the limit (48).
        detail = mariadb._capacity_dimension('cpus', 48.0, 46.0, 4.0)
        self.assertTrue(detail['exceeded'])
        self.assertEqual(2.0, detail['shortfall'])

    def test_shortfall_never_disagrees_with_exceeded(self):
        # One dimension that fits (shortfall 0.0) and one that does not
        # (a positive shortfall), exercised together so a reader can
        # never see 'exceeded': False alongside a nonzero shortfall or
        # vice versa.
        fits = mariadb._capacity_dimension('memory_mb', 16384.0, 4096.0,
                                           4096.0)
        over = mariadb._capacity_dimension('cpus', 16.0, 15.0, 4.0)
        self.assertFalse(fits['exceeded'])
        self.assertEqual(0.0, fits['shortfall'])
        self.assertTrue(over['exceeded'])
        self.assertEqual(3.0, over['shortfall'])

    def test_shortfall_on_an_uncharged_dimension_ignores_requested(self):
        # The demand dimension's exceeded test is used > limit, not
        # used + requested > limit, because the clause does not
        # charge the placement (issue #3813), and shortfall has to
        # track the same effective-used value or the two fields would
        # disagree about which dimension is over.
        detail = mariadb._capacity_dimension(
            'demand', 12.0, 12.5, 10.0, charged=False)
        self.assertTrue(detail['exceeded'])
        self.assertEqual(0.5, detail['shortfall'])

        detail = mariadb._capacity_dimension(
            'demand', 12.0, 11.0, 10.0, charged=False)
        self.assertFalse(detail['exceeded'])
        self.assertEqual(0.0, detail['shortfall'])


class ServicerRoundTripTestCase(base.ShakenFistTestCase):
    """The result dicts survive the trip through the proto and back.

    The keys _direct_ produces, the proto field names, and the keys the
    caller reads are kept in sync by nothing but care, so exercise both
    layers against each other.
    """

    ADMITTED = {
        'success': True, 'error': '', 'admitted': True, 'unguarded': False,
        'clamped': True,
        # A move whose old-node decrement clamped: the detail behind the
        # boolean, which is what the caller's audit event records
        # (issue 4050). Both of that node's ledgers clamped here -- the
        # placement's own used_* charge and the held_* residue of the
        # booking it carried off -- which is the one reply shape where
        # the same node appears twice, so the two labels travel through
        # the proto and come back distinguishable.
        'clamps': [{'counter': str(NODE2), 'shortfall_cpus': 2,
                    'shortfall_memory_mb': 0, 'shortfall_disk_gb': 7},
                   {'counter': '%s:held' % NODE2, 'shortfall_cpus': 6,
                    'shortfall_memory_mb': 6144, 'shortfall_disk_gb': 60}],
        'failing_stage': '', 'dimensions': [],
        'node_used_cpus': 10, 'node_used_memory_mb': 10240,
        'node_used_disk_gb': 53, 'node_expected_demand': 18.5,
        'claim_over_limit': False, 'claim_dimensions': [],
        # An unclaimed namespace charges the cluster singleton, so there
        # is no claim to name and the empty string is what says so.
        'claim_uuid': '',
        # Guarded, so there is no fail-open to give a reason for.
        'unguarded_reason': '',
        # The same move carrying a booking it had consumed on the node
        # it left: the row comes back naming the node it now stands on,
        # and still naming the instance consuming it, because a move
        # does not end a consumption.
        'carried_holds': [
            {'uuid': str(HOLD1), 'claim_uuid': str(CLAIM1),
             'namespace': 'ci-1', 'cpus': 8, 'memory_mb': 8192,
             'disk_gb': 80, 'node_uuid': str(NODE1),
             'displaced_from': '',
             'instance_uuid': str(INST1), 'created_at': 1799000000.5,
             'updated_at': 1799000001.25},
        ],
        # This move consumed nothing on the node it arrived on, so it
        # carried its booking instead of returning it. CONSUMING_MOVE
        # below is the other way round.
        'unconsumed_holds': [],
    }
    DENIED = {
        'success': True, 'error': '', 'admitted': False, 'unguarded': False,
        'clamped': False, 'clamps': [], 'failing_stage': 'node',
        'dimensions': [
            # used is the sum the node guard tested and held is the
            # booked part of it, so an operator reading the refusal can
            # tell a full node from a booked one.
            {'dimension': 'cpus', 'limit': 48.0, 'used': 46.0,
             'requested': 4.0, 'exceeded': True, 'shortfall': 2.0,
             'held': 6.0},
            # The demand breakdown keys (issue 3913) ride along; the
            # cpus dimension above must come back without them, and the
            # demand dimension without the held term, which the
            # dict-equality assertions check exactly.
            {'dimension': 'demand', 'limit': 12.0, 'used': 12.5,
             'requested': 10.0, 'exceeded': True, 'shortfall': 0.5,
             'cpu_load_1': 4.0, 'expected_demand': 8.5},
        ],
        'node_used_cpus': 0, 'node_used_memory_mb': 0,
        'node_used_disk_gb': 0, 'node_expected_demand': 0.0,
        'claim_over_limit': False, 'claim_dimensions': [],
        # The node refused, so no claim was consulted and there is none
        # to name. See CLAIM_DENIED for the stage that does name one.
        'claim_uuid': '',
        'unguarded_reason': '',
        # A create, so there is no booking to carry or return.
        'carried_holds': [],
        'unconsumed_holds': [],
    }
    CLAIM_DENIED = {
        'success': True, 'error': '', 'admitted': False, 'unguarded': False,
        'clamped': False, 'clamps': [], 'failing_stage': 'claim',
        'dimensions': [
            {'dimension': 'cpus', 'limit': 8.0, 'used': 6.0,
             'requested': 4.0, 'exceeded': True, 'shortfall': 2.0},
        ],
        'node_used_cpus': 0, 'node_used_memory_mb': 0,
        'node_used_disk_gb': 0, 'node_expected_demand': 0.0,
        # Nothing was charged -- the transaction rolled back -- so this
        # is not the over-limit accounting; it is which claim refused,
        # and therefore which claim an operator has to grow.
        'claim_over_limit': False, 'claim_dimensions': [],
        'claim_uuid': str(CLAIM1),
        'unguarded_reason': '',
        # A create, so there is no booking to carry or return.
        'carried_holds': [],
        'unconsumed_holds': [],
    }
    OVER_CLAIM = {
        'success': True, 'error': '', 'admitted': True, 'unguarded': False,
        'clamped': False, 'clamps': [], 'failing_stage': '',
        'dimensions': [],
        'node_used_cpus': 10, 'node_used_memory_mb': 10240,
        'node_used_disk_gb': 53, 'node_expected_demand': 18.5,
        'claim_over_limit': True,
        'claim_dimensions': [
            {'dimension': 'cpus', 'limit': 8.0, 'used': 6.0,
             'requested': 4.0, 'exceeded': True, 'shortfall': 2.0},
        ],
        # Which claim was charged, so the namespace-side audit event can
        # name it after the claim itself has been deleted and recreated.
        'claim_uuid': str(CLAIM1),
        'unguarded_reason': '',
        # A create, so there is no booking to carry or return.
        'carried_holds': [],
        'unconsumed_holds': [],
    }
    CONSUMING_MOVE = {
        'success': True, 'error': '', 'admitted': True, 'unguarded': False,
        'clamped': False, 'clamps': [], 'failing_stage': '',
        'dimensions': [],
        'node_used_cpus': 10, 'node_used_memory_mb': 10240,
        'node_used_disk_gb': 53, 'node_expected_demand': 18.5,
        'claim_over_limit': False, 'claim_dimensions': [],
        'claim_uuid': '',
        'unguarded_reason': '',
        # A move which also consumed a booking on the node it arrived
        # on: exactly one booking may end up consumed, so the one on the
        # node it left went back to its holder rather than travelling.
        'carried_holds': [],
        'unconsumed_holds': [
            {'uuid': str(HOLD1), 'claim_uuid': str(CLAIM1),
             'namespace': 'ci-1', 'cpus': 8, 'memory_mb': 8192,
             'disk_gb': 80, 'node_uuid': str(NODE2),
             'displaced_from': '',
             'instance_uuid': '', 'created_at': 1799000000.5,
             'updated_at': 1799000001.25},
        ],
    }

    def _servicer(self):
        servicer = database_main.DatabaseService.__new__(
            database_main.DatabaseService)
        servicer.monitor = mock.MagicMock()
        return servicer

    def _admit_reply(self, direct_result):
        request = database_pb2.AdmitInstancePlacementRequest(
            instance_uuid=str(INST1), namespace='ci-1',
            node_uuid=str(NODE1), cpus=4, memory_mb=4096, disk_gb=20,
            demand_add=10.0, target_load=0.75, enforce=True,
            placement_json=PLACEMENT_JSON)
        with mock.patch(
                'shakenfist.mariadb._direct_admit_instance_placement',
                return_value=direct_result):
            return self._servicer().AdmitInstancePlacement(
                request, mock.MagicMock())

    def _unpack(self, reply):
        stub = mock.MagicMock()
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=stub), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply) as mock_call:
            unpacked = mariadb._grpc_admit_instance_placement(
                str(INST1), 'ci-1', str(NODE1), '', 4, 4096, 20, 10.0,
                0.75, True, PLACEMENT_JSON)
        return unpacked, mock_call

    def test_admitted_round_trip_preserves_every_field(self):
        unpacked, _ = self._unpack(self._admit_reply(self.ADMITTED))
        self.assertEqual(self.ADMITTED, unpacked)

    def test_a_named_hold_crosses_the_tier_boundary(self):
        # Both halves of the new request field: the client puts it on
        # the wire and the servicer hands it to the direct function. A
        # servicer that dropped it would turn every consuming create
        # into an ordinary one, charging the room twice until the next
        # reconcile pass, with nothing failing.
        request = database_pb2.AdmitInstancePlacementRequest(
            instance_uuid=str(INST1), namespace='ci-1',
            node_uuid=str(NODE1), cpus=4, memory_mb=4096, disk_gb=20,
            demand_add=10.0, target_load=0.75, enforce=True,
            placement_json=PLACEMENT_JSON, hold_uuid=str(HOLD1))
        with mock.patch(
                'shakenfist.mariadb._direct_admit_instance_placement',
                return_value=self.ADMITTED) as direct:
            self._servicer().AdmitInstancePlacement(
                request, mock.MagicMock())
        self.assertEqual(str(HOLD1), direct.call_args[0][-1])

        stub = mock.MagicMock()
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=stub), \
                mock.patch('shakenfist.mariadb._grpc_call') as call:
            call.return_value = database_pb2.AdmitInstancePlacementReply(
                success=True, admitted=True)
            mariadb._grpc_admit_instance_placement(
                str(INST1), 'ci-1', str(NODE1), '', 4, 4096, 20, 10.0,
                0.75, True, PLACEMENT_JSON, str(HOLD1))
        self.assertEqual(str(HOLD1), call.call_args[0][1].hold_uuid)

    def test_a_returned_booking_round_trips(self):
        # The reply field a consuming move reports its returned booking
        # in, both halves of it: a servicer that dropped it, or a client
        # that did not unpack it, would leave the caller unable to event
        # a booking which is on offer again.
        unpacked, _ = self._unpack(self._admit_reply(self.CONSUMING_MOVE))
        self.assertEqual(self.CONSUMING_MOVE, unpacked)

    def test_denied_round_trip_preserves_the_dimension_detail(self):
        unpacked, _ = self._unpack(self._admit_reply(self.DENIED))
        self.assertEqual(self.DENIED, unpacked)

    def test_a_claim_denial_round_trip_names_the_claim(self):
        # The reply builder sets claim_uuid for every outcome rather
        # than only the admitted one, so the denial path needed no wire
        # change -- which is worth a test rather than a note, because a
        # future refactor that moved the assignment under an
        # ``if admitted`` would be invisible otherwise.
        unpacked, _ = self._unpack(self._admit_reply(self.CLAIM_DENIED))
        self.assertEqual(self.CLAIM_DENIED, unpacked)

    def test_a_reply_without_the_breakdown_reads_as_absent_not_zero(self):
        # Mixed-version window: an sf-database predating the optional
        # cpu_load_1/expected_demand fields never sets them, and that
        # must unpack as "no breakdown available" rather than as a
        # breakdown of zeroes under a non-zero used -- which would read
        # as an estimator defect that is not there (issue 3913).
        reply = database_pb2.AdmitInstancePlacementReply(
            success=True, admitted=False, failing_stage='node')
        reply.dimensions.add(dimension='demand', limit=12.0, used=12.5,
                             requested=10.0, exceeded=True, shortfall=0.5)
        unpacked, _ = self._unpack(reply)
        self.assertEqual(
            [{'dimension': 'demand', 'limit': 12.0, 'used': 12.5,
              'requested': 10.0, 'exceeded': True, 'shortfall': 0.5}],
            unpacked['dimensions'])
        # Same window, same reasoning for claim_uuid: proto3's default
        # for an unset string is empty, which is exactly what "no claim
        # was charged" reads as, so an old server cannot fabricate one.
        self.assertEqual('', unpacked['claim_uuid'])

    def test_a_reply_without_a_shortfall_reads_as_absent_not_zero(self):
        # The same window again, and the one field where the proto3
        # default is actively misleading: a dimension flagged exceeded
        # cannot honestly carry a shortfall of zero, because zero means
        # it was not over. An sf-database predating the field must
        # therefore unpack with no shortfall key at all -- which is what
        # ci_headroom_report.py reads to say "this series predates the
        # field" rather than printing 0.000 under a refusal.
        reply = database_pb2.AdmitInstancePlacementReply(
            success=True, admitted=False, failing_stage='node')
        reply.dimensions.add(dimension='cpus', limit=8.0, used=6.0,
                             requested=4.0, exceeded=True)
        unpacked, _ = self._unpack(reply)
        self.assertEqual(
            [{'dimension': 'cpus', 'limit': 8.0, 'used': 6.0,
              'requested': 4.0, 'exceeded': True}],
            unpacked['dimensions'])
        self.assertNotIn('shortfall', unpacked['dimensions'][0])

    def test_a_reply_without_a_held_term_reads_as_absent_not_zero(self):
        # The mixed-version window again. An sf-database predating the
        # field reports a node's used without saying how much of it was
        # booked, and that has to read as "not reported" rather than as
        # a node which has booked nothing -- the second would say the
        # whole of used is instances, which is a claim the old server
        # never made.
        reply = database_pb2.AdmitInstancePlacementReply(
            success=True, admitted=False, failing_stage='node')
        reply.dimensions.add(dimension='cpus', limit=8.0, used=6.0,
                             requested=4.0, exceeded=True, shortfall=2.0)
        unpacked, _ = self._unpack(reply)
        self.assertNotIn('held', unpacked['dimensions'][0])

    def test_over_claim_round_trip_preserves_the_over_limit_detail(self):
        # An admitted placement carrying over-limit detail: the two
        # dimension lists must not bleed into each other, because
        # 'dimensions' means refused and this one was not.
        reply = self._admit_reply(self.OVER_CLAIM)
        self.assertEqual([], list(reply.dimensions))
        self.assertEqual(1, len(reply.claim_dimensions))
        unpacked, _ = self._unpack(reply)
        self.assertEqual(self.OVER_CLAIM, unpacked)

    def test_admission_uses_the_bounded_budget(self):
        # This is on the instance create hot path with a user waiting.
        _, mock_call = self._unpack(self._admit_reply(self.ADMITTED))
        self.assertEqual(mariadb.BOUNDED_QUERY_TIMEOUT,
                         mock_call.call_args.kwargs['timeout'])
        self.assertEqual(1, mock_call.call_args.kwargs['max_slow_failures'])

    def test_request_carries_the_scheduler_constants(self):
        # The database daemon needs no copy of the scheduler config.
        captured = {}

        def _capture(method, request, **kwargs):
            captured['request'] = request
            return self._admit_reply(self.ADMITTED)

        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=mock.MagicMock()), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           side_effect=_capture):
            mariadb._grpc_admit_instance_placement(
                str(INST1), 'ci-1', str(NODE1), '', 4, 4096, 20, 10.0,
                0.75, True, PLACEMENT_JSON)
        self.assertEqual(10.0, captured['request'].demand_add)
        self.assertEqual(0.75, captured['request'].target_load)

    def test_release_round_trip(self):
        released = {'success': True, 'error': '', 'released': True,
                    'clamped': True,
                    # Two counters drifted at once -- the cluster's
                    # unclaimed sums and a node's row -- which is
                    # exactly the ambiguity the bare boolean could not
                    # express (issue 4050).
                    'clamps': [
                        {'counter': 'cluster_unclaimed',
                         'shortfall_cpus': 4, 'shortfall_memory_mb': 0,
                         'shortfall_disk_gb': 0},
                        {'counter': str(NODE1), 'shortfall_cpus': 0,
                         'shortfall_memory_mb': 2048,
                         'shortfall_disk_gb': 20},
                    ],
                    'counters_node_uuid': str(NODE1),
                    'node_used_cpus': 6, 'node_used_memory_mb': 8192,
                    'node_used_disk_gb': 40, 'node_expected_demand': 1.5,
                    # The counter that clamped is the cluster's
                    # unclaimed sums, so this is an unclaimed namespace
                    # and it can hold no booking at all. The held
                    # release is its own round trip below.
                    'unconsumed_holds': []}
        request = database_pb2.ReleaseInstancePlacementRequest(
            instance_uuid=str(INST1), namespace='ci-1', cpus=4,
            memory_mb=4096, disk_gb=20)
        with mock.patch(
                'shakenfist.mariadb._direct_release_instance_placement',
                return_value=released):
            reply = self._servicer().ReleaseInstancePlacement(
                request, mock.MagicMock())

        stub = mock.MagicMock()
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=stub), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply):
            unpacked = mariadb._grpc_release_instance_placement(
                str(INST1), 'ci-1', '', 4, 4096, 20)
        self.assertEqual(released, unpacked)

    def test_a_freed_booking_round_trip_keeps_its_node_and_size(self):
        # The release of a held instance. The booking is the thing a
        # caller events, and it is the whole row rather than a uuid
        # because an event naming only a uuid cannot say what came back
        # or where. An empty instance_uuid is what says it is available
        # again, and the node and the three dimensions are unchanged by
        # the delete -- the row is not released, only unconsumed.
        freed = {'success': True, 'error': '', 'released': True,
                 'clamped': False, 'clamps': [],
                 'counters_node_uuid': str(NODE1),
                 'node_used_cpus': 6, 'node_used_memory_mb': 8192,
                 'node_used_disk_gb': 40, 'node_expected_demand': 1.5,
                 'unconsumed_holds': [
                     {'uuid': str(HOLD1), 'claim_uuid': str(CLAIM1),
                      'namespace': 'ci-1', 'cpus': 8, 'memory_mb': 8192,
                      'disk_gb': 80, 'node_uuid': str(NODE1),
                      'displaced_from': '',
                      'instance_uuid': '', 'created_at': 1799000000.5,
                      'updated_at': 1799000002.75},
                 ]}
        request = database_pb2.ReleaseInstancePlacementRequest(
            instance_uuid=str(INST1), namespace='ci-1', cpus=2,
            memory_mb=2048, disk_gb=20)
        with mock.patch(
                'shakenfist.mariadb._direct_release_instance_placement',
                return_value=freed):
            reply = self._servicer().ReleaseInstancePlacement(
                request, mock.MagicMock())

        stub = mock.MagicMock()
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=stub), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply):
            unpacked = mariadb._grpc_release_instance_placement(
                str(INST1), 'ci-1', '', 2, 2048, 20)
        self.assertEqual(freed, unpacked)

    def test_a_reply_without_clamp_detail_reads_as_not_reported(self):
        # Mixed-version window: an sf-database predating the clamps
        # field can still say clamped=True, and that must unpack as an
        # empty detail list -- "not reported" -- rather than failing or
        # inventing a counter (issue 4050).
        reply = database_pb2.ReleaseInstancePlacementReply(
            success=True, released=True, clamped=True)
        stub = mock.MagicMock()
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=stub), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply):
            unpacked = mariadb._grpc_release_instance_placement(
                str(INST1), 'ci-1', '', 4, 4096, 20)
        self.assertTrue(unpacked['clamped'])
        self.assertEqual([], unpacked['clamps'])

    def test_servicer_swallows_an_unexpected_exception(self):
        request = database_pb2.AdmitInstancePlacementRequest(
            instance_uuid=str(INST1), namespace='ci-1',
            node_uuid=str(NODE1), placement_json=PLACEMENT_JSON)
        with mock.patch(
                'shakenfist.mariadb._direct_admit_instance_placement',
                side_effect=ValueError('boom')):
            reply = self._servicer().AdmitInstancePlacement(
                request, mock.MagicMock())
        self.assertFalse(reply.success)
        self.assertFalse(reply.admitted)

    def test_database_unavailable_is_a_failed_rpc_not_a_denial(self):
        from shakenfist import exceptions

        stub = mock.MagicMock()
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=stub), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           side_effect=exceptions.DatabaseUnavailable('no')):
            result = mariadb._grpc_admit_instance_placement(
                str(INST1), 'ci-1', str(NODE1), '', 4, 4096, 20, 10.0,
                0.75, True, PLACEMENT_JSON)
        self.assertFalse(result['success'])
        self.assertFalse(result['admitted'])

    def test_both_rpcs_have_a_prometheus_counter(self):
        # The Monitor's counter list is a hand-maintained enumeration, so
        # a new RPC silently loses its metric unless it is registered.
        with mock.patch.object(database_main.daemon.WorkerPoolDaemon,
                               '__init__', return_value=None), \
                mock.patch.object(database_main, 'start_http_server'), \
                mock.patch.object(database_main, 'Gauge'), \
                mock.patch.object(database_main, 'Counter'):
            monitor = database_main.Monitor('test')
        self.assertIn('admit_instance_placement', monitor.counters)
        self.assertIn('release_instance_placement', monitor.counters)


class PublicRoutingTestCase(base.ShakenFistTestCase):
    """The public entry points route and supply the scheduler config."""

    @mock.patch('shakenfist.mariadb._grpc_admit_instance_placement')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_admit_routes_to_grpc_with_derived_demand(self, _use, mock_grpc):
        with mock.patch.object(mariadb.config,
                               'SCHEDULER_DEMAND_PER_VCPU', 2.5), \
                mock.patch.object(mariadb.config,
                                  'SCHEDULER_TARGET_LOAD', 0.75):
            mariadb.admit_instance_placement(
                str(INST1), 'ci-1', str(NODE1), 4, 4096, 20,
                PLACEMENT_JSON)
        mock_grpc.assert_called_once_with(
            str(INST1), 'ci-1', str(NODE1), '', 4, 4096, 20, 10.0, 0.75,
            True, PLACEMENT_JSON, '')

    @mock.patch('shakenfist.mariadb._direct_admit_instance_placement')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_admit_routes_to_direct(self, _use, mock_direct):
        with mock.patch.object(mariadb.config,
                               'SCHEDULER_DEMAND_PER_VCPU', 2.5), \
                mock.patch.object(mariadb.config,
                                  'SCHEDULER_TARGET_LOAD', 0.75):
            mariadb.admit_instance_placement(
                str(INST1), 'ci-1', str(NODE1), 4, 4096, 20,
                PLACEMENT_JSON, old_node_uuid=str(NODE2), enforce=False)
        mock_direct.assert_called_once_with(
            str(INST1), 'ci-1', str(NODE1), str(NODE2), 4, 4096, 20, 10.0,
            0.75, False, PLACEMENT_JSON, '')

    @mock.patch('shakenfist.mariadb._grpc_admit_instance_placement')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_waiving_demand_sends_a_zero_target_load(self, _use, mock_grpc):
        # enforce_demand=False is expressed as a zero target load, which
        # the guard clause treats as "disabled" -- but the demand_add is
        # still sent, because the admission still accumulates the
        # placement's demand contribution for later enforced admissions
        # to see.
        with mock.patch.object(mariadb.config,
                               'SCHEDULER_DEMAND_PER_VCPU', 2.5), \
                mock.patch.object(mariadb.config,
                                  'SCHEDULER_TARGET_LOAD', 0.75):
            mariadb.admit_instance_placement(
                str(INST1), 'ci-1', str(NODE1), 4, 4096, 20,
                PLACEMENT_JSON, enforce_demand=False)
        mock_grpc.assert_called_once_with(
            str(INST1), 'ci-1', str(NODE1), '', 4, 4096, 20, 10.0, 0.0,
            True, PLACEMENT_JSON, '')

    @mock.patch('shakenfist.mariadb._grpc_admit_instance_placement')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_a_named_hold_reaches_the_grpc_tier(self, _use, mock_grpc):
        mariadb.admit_instance_placement(
            str(INST1), 'ci-1', str(NODE1), 4, 4096, 20, PLACEMENT_JSON,
            hold_uuid=str(HOLD1))
        self.assertEqual(str(HOLD1), mock_grpc.call_args[0][-1])

    @mock.patch('shakenfist.mariadb._direct_admit_instance_placement')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_a_named_hold_reaches_the_direct_tier(self, _use, mock_direct):
        mariadb.admit_instance_placement(
            str(INST1), 'ci-1', str(NODE1), 4, 4096, 20, PLACEMENT_JSON,
            hold_uuid=str(HOLD1))
        self.assertEqual(str(HOLD1), mock_direct.call_args[0][-1])

    @mock.patch('shakenfist.mariadb._grpc_release_instance_placement')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_release_routes_to_grpc(self, _use, mock_grpc):
        mariadb.release_instance_placement(
            str(INST1), 'ci-1', 4, 4096, 20)
        mock_grpc.assert_called_once_with(
            str(INST1), 'ci-1', '', 4, 4096, 20)

    @mock.patch('shakenfist.mariadb._direct_release_instance_placement')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_release_routes_to_direct(self, _use, mock_direct):
        mariadb.release_instance_placement(
            str(INST1), 'ci-1', 4, 4096, 20, node_uuid=str(NODE1))
        mock_direct.assert_called_once_with(
            str(INST1), 'ci-1', str(NODE1), 4, 4096, 20)

    @mock.patch('shakenfist.mariadb._grpc_get_scheduler_node_capacity')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_get_capacity_routes_to_grpc(self, _use, mock_grpc):
        mock_grpc.return_value = mariadb.SchedulerNodeCapacityRead(
            rows=[], degraded=False)
        self.assertEqual(
            mariadb.SchedulerNodeCapacityRead(rows=[], degraded=False),
            mariadb.get_scheduler_node_capacity())
        mock_grpc.assert_called_once_with()

    @mock.patch('shakenfist.mariadb._direct_get_scheduler_node_capacity')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_get_capacity_routes_to_direct(self, _use, mock_direct):
        mock_direct.return_value = mariadb.SchedulerNodeCapacityRead(
            rows=[], degraded=False)
        self.assertEqual(
            mariadb.SchedulerNodeCapacityRead(rows=[], degraded=False),
            mariadb.get_scheduler_node_capacity())
        mock_direct.assert_called_once_with()


class GetSchedulerNodeCapacityTestCase(base.ShakenFistTestCase):
    """Reading the counters back, which is what admission drew down.

    summarize_resources() publishes these numbers, so a reader which
    silently dropped or retyped a column would advertise headroom that
    admission does not agree with -- the exact disagreement deleting the
    issue-3498 stopgap was supposed to make impossible.
    """

    EXPECTED = {
        'node_uuid': str(NODE1),
        'limit_cpus': 48,
        'limit_memory_mb': 196608,
        'limit_disk_gb': 500,
        'used_cpus': 6,
        'used_memory_mb': 6144,
        'used_disk_gb': 33,
        'expected_demand': 8.5,
        'held_cpus': 2,
        'held_memory_mb': 2048,
        'held_disk_gb': 11,
    }

    def _run_direct(self, rows=None, error=None):
        engine = mock.MagicMock()
        conn = mock.MagicMock()
        if error is not None:
            conn.execute.side_effect = error
        else:
            conn.execute.return_value.fetchall.return_value = rows or []
        engine.connect.return_value.__enter__.return_value = conn
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            return mariadb._direct_get_scheduler_node_capacity(), conn

    def test_every_column_is_read_and_typed(self):
        read, conn = self._run_direct(rows=[_capacity_row()])
        self.assertEqual([self.EXPECTED], read.rows)
        self.assertFalse(read.degraded)
        text, _ = _compiled(conn.execute.call_args.args[0])
        self.assertTrue(text.startswith('SELECT'))
        self.assertIn('FROM scheduler_node_capacity', text)
        # No filtering: the table is one row per schedulable hypervisor.
        self.assertNotIn('WHERE', text)

    def test_an_empty_table_reads_as_no_rows(self):
        # And is *not* degraded: a cluster the reconciler has not
        # reached yet reads this way on every schedule, so a caller
        # which treated emptiness as a failure would cry wolf on every
        # create there.
        read, _ = self._run_direct(rows=[])
        self.assertEqual([], read.rows)
        self.assertFalse(read.degraded)

    def test_a_database_error_reads_as_no_rows(self):
        # A node with no row is charged nothing and guarded by nothing,
        # so an unreadable table degrades to "nothing is counted" rather
        # than to an exception out of an admin endpoint. The swallow
        # stays; the flag beside it is how a caller tells this outcome
        # from the empty table above.
        read, _ = self._run_direct(error=_operational_error(2006))
        self.assertEqual([], read.rows)
        self.assertTrue(read.degraded)

    def _servicer(self):
        servicer = database_main.DatabaseService.__new__(
            database_main.DatabaseService)
        servicer.monitor = mock.MagicMock()
        return servicer

    def test_round_trip_through_the_rpc(self):
        with mock.patch(
                'shakenfist.mariadb._direct_get_scheduler_node_capacity',
                return_value=mariadb.SchedulerNodeCapacityRead(
                    rows=[self.EXPECTED], degraded=False)):
            reply = self._servicer().GetSchedulerNodeCapacity(
                database_pb2.GetSchedulerNodeCapacityRequest(),
                mock.MagicMock())

        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=mock.MagicMock()), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply):
            unpacked = mariadb._grpc_get_scheduler_node_capacity()
        self.assertEqual([self.EXPECTED], unpacked.rows)
        self.assertFalse(unpacked.degraded)

    def test_a_failed_rpc_reads_as_degraded(self):
        # The swallow at the client end is deliberate (issue 3586's
        # watchdog window), so the read still returns rather than
        # raising -- but it now says the counters were not read, which
        # is what the scheduler publishes against the instance.
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=mock.MagicMock()), \
                mock.patch(
                    'shakenfist.mariadb._grpc_call',
                    side_effect=exceptions.DatabaseUnavailable('nope')):
            read = mariadb._grpc_get_scheduler_node_capacity()
        self.assertEqual([], read.rows)
        self.assertTrue(read.degraded)

    def test_a_degraded_daemon_read_crosses_the_wire(self):
        # Every daemon except sf-database reaches this table over gRPC,
        # so a MariaDB-side failure inside the database tier has to be
        # forwarded or it arrives at the scheduler as an empty table --
        # which is a normal state and would be read as one.
        with mock.patch(
                'shakenfist.mariadb._direct_get_scheduler_node_capacity',
                return_value=mariadb.SchedulerNodeCapacityRead(
                    rows=[], degraded=True)):
            reply = self._servicer().GetSchedulerNodeCapacity(
                database_pb2.GetSchedulerNodeCapacityRequest(),
                mock.MagicMock())
        self.assertTrue(reply.degraded)

        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=mock.MagicMock()), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply):
            unpacked = mariadb._grpc_get_scheduler_node_capacity()
        self.assertEqual([], unpacked.rows)
        self.assertTrue(unpacked.degraded)

    def test_the_capacity_read_uses_the_bounded_budget(self):
        # This read sits in front of the admission RPC on the create hot
        # path (find_candidates(), and the queues daemon preflight), so
        # it carries the same bounded budget. An unbounded read in front
        # of a bounded write reopens the issue-3586 watchdog window that
        # bounding the write closed.
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=mock.MagicMock()), \
                mock.patch('shakenfist.mariadb._grpc_call') as mock_call:
            mock_call.return_value.rows = []
            mariadb._grpc_get_scheduler_node_capacity()
        self.assertEqual(mariadb.BOUNDED_QUERY_TIMEOUT,
                         mock_call.call_args.kwargs['timeout'])
        self.assertEqual(1, mock_call.call_args.kwargs['max_slow_failures'])

    def test_servicer_swallows_an_unexpected_exception(self):
        with mock.patch(
                'shakenfist.mariadb._direct_get_scheduler_node_capacity',
                side_effect=ValueError('boom')):
            reply = self._servicer().GetSchedulerNodeCapacity(
                database_pb2.GetSchedulerNodeCapacityRequest(),
                mock.MagicMock())
        self.assertEqual(0, len(reply.rows))
        # An exception escaping the direct read is the same outcome as a
        # read which reported itself degraded, and must not be delivered
        # as a table which is merely empty.
        self.assertTrue(reply.degraded)

    def test_the_rpc_has_a_prometheus_counter(self):
        with mock.patch.object(database_main.daemon.WorkerPoolDaemon,
                               '__init__', return_value=None), \
                mock.patch.object(database_main, 'start_http_server'), \
                mock.patch.object(database_main, 'Gauge'), \
                mock.patch.object(database_main, 'Counter'):
            monitor = database_main.Monitor('test')
        self.assertIn('get_scheduler_node_capacity', monitor.counters)

    def test_held_counters_survive_the_wire_distinct_from_used(self):
        # Each counter carries its own value, so a reader that mapped a
        # held figure onto the wrong field, or onto used_*, is caught.
        reply = database_pb2.GetSchedulerNodeCapacityReply()
        reply.rows.add(**self.EXPECTED)
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=mock.MagicMock()), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply):
            row = mariadb._grpc_get_scheduler_node_capacity().rows[0]
        self.assertEqual((2, 2048, 11),
                         (row['held_cpus'], row['held_memory_mb'],
                          row['held_disk_gb']))
        self.assertEqual((6, 6144, 33),
                         (row['used_cpus'], row['used_memory_mb'],
                          row['used_disk_gb']))

    def test_a_reply_without_held_counters_reads_as_zero(self):
        # A database daemon that predates the fields sends a row without
        # them. The client must read that as nothing held rather than
        # raise, so a rolling upgrade does not break the scheduler.
        old = {k: v for k, v in self.EXPECTED.items()
               if not k.startswith('held_')}
        reply = database_pb2.GetSchedulerNodeCapacityReply()
        reply.rows.add(**old)
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=mock.MagicMock()), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply):
            read = mariadb._grpc_get_scheduler_node_capacity()
        self.assertFalse(read.degraded)
        row = read.rows[0]
        self.assertEqual((0, 0, 0),
                         (row['held_cpus'], row['held_memory_mb'],
                          row['held_disk_gb']))

    def test_the_hold_rpcs_have_prometheus_counters(self):
        with mock.patch.object(database_main.daemon.WorkerPoolDaemon,
                               '__init__', return_value=None), \
                mock.patch.object(database_main, 'start_http_server'), \
                mock.patch.object(database_main, 'Gauge'), \
                mock.patch.object(database_main, 'Counter'):
            monitor = database_main.Monitor('test')
        for name in ('book_namespace_claim_holds',
                     'get_namespace_claim_holds',
                     'release_namespace_claim_holds'):
            self.assertIn(name, monitor.counters)

    def test_the_mock_accessor_returns_the_held_counters(self):
        # The mock's read reply is its seeded dict, so it must carry the
        # same keys the real accessor does or a test would pass against
        # fields production lacks.
        fixture = mock_mariadb_fixture.MockMariaDB.__new__(
            mock_mariadb_fixture.MockMariaDB)
        fixture.node_capacity = {}
        fixture.node_capacity_read_degraded = False
        fixture.set_node_capacity(str(NODE1), held_cpus=3, held_memory_mb=5,
                                  held_disk_gb=7)
        row = fixture._mariadb_get_scheduler_node_capacity().rows[0]
        self.assertEqual(set(self.EXPECTED), set(row))
        self.assertEqual((3, 5, 7), (row['held_cpus'], row['held_memory_mb'],
                                     row['held_disk_gb']))


class HoldRpcTestCase(base.ShakenFistTestCase):
    """The hold RPCs on the wire, and what they do with a bad request.

    The transactions behind them are covered in
    test_mariadb_capacity_holds.py and its live sibling; what is here is
    the wire surface, and that a request the handler cannot act on
    answers failure rather than something shaped like a success.
    """

    def _servicer(self):
        servicer = database_main.DatabaseService.__new__(
            database_main.DatabaseService)
        servicer.monitor = mock.MagicMock()
        return servicer

    def test_a_booking_of_a_malformed_claim_is_a_failure(self):
        reply = self._servicer().BookNamespaceClaimHolds(
            database_pb2.BookNamespaceClaimHoldsRequest(claim_uuid='c'),
            mock.MagicMock())
        self.assertFalse(reply.success)
        self.assertFalse(reply.booked)

    def test_a_release_of_a_malformed_claim_is_a_failure(self):
        # all_holds set, so this reaches the uuid parse rather than
        # stopping at the empty-request guard below. Without the flag
        # this test would pass on the guard and stop saying anything
        # about the release itself.
        reply = self._servicer().ReleaseNamespaceClaimHolds(
            database_pb2.ReleaseNamespaceClaimHoldsRequest(
                claim_uuid='c', all_holds=True),
            mock.MagicMock())
        self.assertFalse(reply.success)
        self.assertEqual(0, len(reply.released))

    def test_a_release_naming_nothing_at_all_is_refused(self):
        # An empty hold_uuids with all_holds unset must not be read as
        # "release everything": proto3 cannot tell a repeated field left
        # unset from one explicitly empty, so that sentinel would make a
        # caller whose list went missing ask for every hold the claim
        # has, in a request identical to the one it meant to send.
        reply = self._servicer().ReleaseNamespaceClaimHolds(
            database_pb2.ReleaseNamespaceClaimHoldsRequest(claim_uuid='c'),
            mock.MagicMock())
        self.assertFalse(reply.success)
        self.assertIn('all_holds', reply.error)
        self.assertEqual(0, len(reply.released))

    def test_the_release_guard_is_not_only_in_the_servicer(self):
        # The release paths inside the database tier call the direct
        # function, so a guard that lived only in the servicer would be
        # bypassed by exactly the callers that release in bulk.
        self.assertRaises(
            ValueError, mariadb._direct_release_claim_holds, 'c', [])
        # The same request with the flag set gets past the guard and is
        # then refused for the uuid, which is what says the guard is
        # about the empty list and nothing else.
        result = mariadb._direct_release_claim_holds('c', [], True)
        self.assertFalse(result['success'])
        self.assertIn('malformed uuid', result['error'])

    def test_listing_a_claim_with_no_holds_is_empty(self):
        reply = self._servicer().GetNamespaceClaimHolds(
            database_pb2.GetNamespaceClaimHoldsRequest(claim_uuid='c'),
            mock.MagicMock())
        self.assertEqual(0, len(reply.holds))

    def test_a_null_node_and_instance_cross_as_empty_strings(self):
        message = database_main.DatabaseService._hold_message({
            'uuid': 'h', 'claim_uuid': 'c', 'namespace': 'ns', 'cpus': 1,
            'memory_mb': 2, 'disk_gb': 3, 'node_uuid': None,
            'displaced_from': None,
            'instance_uuid': None, 'created_at': 1.0, 'updated_at': 2.0})
        self.assertEqual('', message.node_uuid)
        self.assertEqual('', message.displaced_from)
        self.assertEqual('', message.instance_uuid)


def _singleton_row(updated_at=1761350400.0, **overrides):
    """A cluster_capacity row as the singleton read's projection returns it."""
    values = {
        'total_cpus': 144, 'total_memory_mb': 393216, 'total_disk_gb': 1000,
        'claimed_cpus': 16, 'claimed_memory_mb': 16384,
        'claimed_disk_gb': 100, 'unclaimed_used_cpus': 8,
        'unclaimed_used_memory_mb': 8192, 'unclaimed_used_disk_gb': 64,
        'updated_at': updated_at,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class GetClusterCapacityTestCase(base.ShakenFistTestCase):
    """Reading the cluster_capacity singleton both cluster-wide guards use.

    The guards are UPDATEs which never read the row back, so this read is
    the only way an operator sees the ledger they test against. A reader
    which dropped a column, or published an absent or unreadable row as a
    ledger of zeroes, would report headroom neither guard agrees with.
    """

    EXPECTED = {
        'total_cpus': 144,
        'total_memory_mb': 393216,
        'total_disk_gb': 1000,
        'claimed_cpus': 16,
        'claimed_memory_mb': 16384,
        'claimed_disk_gb': 100,
        'unclaimed_used_cpus': 8,
        'unclaimed_used_memory_mb': 8192,
        'unclaimed_used_disk_gb': 64,
        'updated_at': 1761350400.0,
        'unallocated_cpus': 120,
        'unallocated_memory_mb': 368640,
        'unallocated_disk_gb': 836,
    }

    def _run_direct(self, row=None, error=None):
        engine = mock.MagicMock()
        conn = mock.MagicMock()
        if error is not None:
            conn.execute.side_effect = error
        else:
            conn.execute.return_value.first.return_value = row
        engine.connect.return_value.__enter__.return_value = conn
        with mock.patch('shakenfist.mariadb._get_engine',
                        return_value=engine):
            return mariadb._direct_get_cluster_capacity(), conn

    def test_every_counter_is_read_and_typed(self):
        read, conn = self._run_direct(row=_singleton_row())
        self.assertEqual(self.EXPECTED, read.row)
        self.assertFalse(read.degraded)
        text, params = _compiled(conn.execute.call_args.args[0])
        self.assertTrue(text.startswith('SELECT'))
        self.assertIn('FROM cluster_capacity', text)
        self.assertIn('WHERE cluster_capacity.id = %s', text)
        self.assertEqual([1], list(params.values()))
        # Converted server side, as the claims read converts its own
        # DATETIMEs: the column is written from the server's clock.
        self.assertIn('unix_timestamp(cluster_capacity.updated_at)', text)
        for name in mariadb.CLUSTER_CAPACITY_COUNTERS:
            self.assertIn(f'cluster_capacity.{name}', text)

    def test_an_absent_row_is_not_a_ledger_of_zeroes(self):
        # The normal state of a cluster that has never reconciled, so it
        # is not degraded -- but the counters are unknown, not zero.
        read, _ = self._run_direct(row=None)
        self.assertIsNone(read.row)
        self.assertFalse(read.degraded)

    def test_a_database_error_reads_as_degraded(self):
        read, _ = self._run_direct(error=_operational_error(2006))
        self.assertIsNone(read.row)
        self.assertTrue(read.degraded)

    def test_unallocated_is_total_less_claimed_less_unclaimed_used(self):
        self.assertEqual(
            {'unallocated_cpus': 120, 'unallocated_memory_mb': 368640,
             'unallocated_disk_gb': 836},
            mariadb._cluster_unallocated(self.EXPECTED))

    def test_an_over_promised_cluster_publishes_a_negative_headroom(self):
        # The reconciler rebuilds claimed_* from every active claim's
        # limits whether or not they fit, so a cluster which shrank
        # under its claims is over-promised. Clamping would hide it.
        read, _ = self._run_direct(row=_singleton_row(
            total_cpus=20, claimed_cpus=16, unclaimed_used_cpus=8))
        self.assertEqual(-4, read.row['unallocated_cpus'])

    def _servicer(self):
        servicer = database_main.DatabaseService.__new__(
            database_main.DatabaseService)
        servicer.monitor = mock.MagicMock()
        return servicer

    def _unpack(self, reply):
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=mock.MagicMock()), \
                mock.patch('shakenfist.mariadb._grpc_call',
                           return_value=reply):
            return mariadb._grpc_get_cluster_capacity()

    def test_round_trip_through_the_rpc(self):
        with mock.patch(
                'shakenfist.mariadb._direct_get_cluster_capacity',
                return_value=mariadb.ClusterCapacityRead(
                    row=dict(self.EXPECTED), degraded=False)):
            reply = self._servicer().GetClusterCapacity(
                database_pb2.GetClusterCapacityRequest(), mock.MagicMock())
        self.assertTrue(reply.present)
        self.assertFalse(reply.degraded)

        unpacked = self._unpack(reply)
        self.assertEqual(self.EXPECTED, unpacked.row)
        self.assertFalse(unpacked.degraded)

    def test_an_absent_row_crosses_the_wire_as_absent(self):
        with mock.patch(
                'shakenfist.mariadb._direct_get_cluster_capacity',
                return_value=mariadb.ClusterCapacityRead(
                    row=None, degraded=False)):
            reply = self._servicer().GetClusterCapacity(
                database_pb2.GetClusterCapacityRequest(), mock.MagicMock())
        self.assertFalse(reply.present)
        self.assertFalse(reply.degraded)

        unpacked = self._unpack(reply)
        self.assertIsNone(unpacked.row)
        self.assertFalse(unpacked.degraded)

    def test_a_degraded_daemon_read_crosses_the_wire(self):
        # Every daemon except sf-database reaches the row over gRPC, so
        # a MariaDB-side failure inside the database tier has to be
        # forwarded or it arrives as an absent row -- a normal state,
        # which would be published as one.
        with mock.patch(
                'shakenfist.mariadb._direct_get_cluster_capacity',
                return_value=mariadb.ClusterCapacityRead(
                    row=None, degraded=True)):
            reply = self._servicer().GetClusterCapacity(
                database_pb2.GetClusterCapacityRequest(), mock.MagicMock())
        self.assertTrue(reply.degraded)

        unpacked = self._unpack(reply)
        self.assertIsNone(unpacked.row)
        self.assertTrue(unpacked.degraded)

    def test_a_failed_rpc_reads_as_degraded(self):
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=mock.MagicMock()), \
                mock.patch(
                    'shakenfist.mariadb._grpc_call',
                    side_effect=exceptions.DatabaseUnavailable('nope')):
            read = mariadb._grpc_get_cluster_capacity()
        self.assertIsNone(read.row)
        self.assertTrue(read.degraded)

    def test_the_singleton_read_uses_the_bounded_budget(self):
        # The admin summary reads this beside the per-node counters, and
        # both have to give up the same way.
        with mock.patch('shakenfist.mariadb._get_database_stub',
                        return_value=mock.MagicMock()), \
                mock.patch('shakenfist.mariadb._grpc_call') as mock_call:
            mock_call.return_value = database_pb2.GetClusterCapacityReply()
            mariadb._grpc_get_cluster_capacity()
        self.assertEqual(mariadb.BOUNDED_QUERY_TIMEOUT,
                         mock_call.call_args.kwargs['timeout'])
        self.assertEqual(1, mock_call.call_args.kwargs['max_slow_failures'])

    def test_servicer_swallows_an_unexpected_exception(self):
        with mock.patch(
                'shakenfist.mariadb._direct_get_cluster_capacity',
                side_effect=ValueError('boom')):
            reply = self._servicer().GetClusterCapacity(
                database_pb2.GetClusterCapacityRequest(), mock.MagicMock())
        self.assertFalse(reply.present)
        self.assertTrue(reply.degraded)

    def test_the_rpc_has_a_prometheus_counter(self):
        with mock.patch.object(database_main.daemon.WorkerPoolDaemon,
                               '__init__', return_value=None), \
                mock.patch.object(database_main, 'start_http_server'), \
                mock.patch.object(database_main, 'Gauge'), \
                mock.patch.object(database_main, 'Counter'):
            monitor = database_main.Monitor('test')
        self.assertIn('get_cluster_capacity', monitor.counters)

    @mock.patch('shakenfist.mariadb._grpc_get_cluster_capacity')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_get_cluster_capacity_routes_to_grpc(self, _use, mock_grpc):
        mock_grpc.return_value = mariadb.ClusterCapacityRead(
            row=None, degraded=False)
        self.assertEqual(mock_grpc.return_value,
                         mariadb.get_cluster_capacity())
        mock_grpc.assert_called_once_with()

    @mock.patch('shakenfist.mariadb._direct_get_cluster_capacity')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_get_cluster_capacity_routes_to_direct(self, _use, mock_direct):
        mock_direct.return_value = mariadb.ClusterCapacityRead(
            row=None, degraded=False)
        self.assertEqual(mock_direct.return_value,
                         mariadb.get_cluster_capacity())
        mock_direct.assert_called_once_with()


class DemandOnlyDenialTestCase(base.ShakenFistTestCase):
    """CapacityAdmissionDenied.demand_only decides waiver eligibility.

    The walkers' second pass hinges on this property, so its edges are
    pinned: a denial is waivable only when the node stage refused and
    the D13 demand term was the only exceeded dimension.
    """

    def _denial(self, failing_stage, exceeded_dimensions):
        dimensions = [
            {'dimension': d, 'limit': 6.0, 'used': 9.2, 'requested': 2.5,
             'exceeded': d in exceeded_dimensions}
            for d in ('cpus', 'memory_mb', 'disk_gb', 'demand')]
        return exceptions.CapacityAdmissionDenied(
            failing_stage, dimensions)

    def test_a_demand_only_node_denial_is_waivable(self):
        self.assertTrue(self._denial('node', {'demand'}).demand_only)

    def test_a_real_dimension_makes_it_unwaivable(self):
        self.assertFalse(
            self._denial('node', {'demand', 'cpus'}).demand_only)

    def test_a_cluster_stage_denial_is_never_waivable(self):
        # The cluster and claim stages have no demand term; a 'demand'
        # dimension appearing there would be a bug, not a waiver.
        self.assertFalse(self._denial('cluster', {'demand'}).demand_only)

    def test_no_exceeded_dimension_is_not_waivable(self):
        self.assertFalse(self._denial('node', set()).demand_only)


class GuardAndPrefilterAgreementTestCase(_PlacementMixin,
                                         base.ShakenFistTestCase):
    """The scheduler's pre-filter and the SQL guard answer alike.

    These are two implementations of one comparison, in two languages,
    on two tiers. When they disagree in the permissive direction the
    pre-filter keeps a node in the candidate list that the guard then
    refuses, and a burst of creates is attracted to that node and
    refused one at a time -- which is issue 3636, and is why the ledger
    terms are in the filters at all. So the agreement is asserted
    directly, for one row and one shape at a time, rather than inferred
    from each side passing its own tests.

    The guard's side is read out of the statement it actually compiles:
    the clause for each dimension is located in the UPDATE's WHERE,
    every term in it is resolved against the row, and the comparison is
    evaluated here. A term the guard stops charging disappears from the
    parse and the verdicts diverge; a term it starts charging appears
    and has to be a column of the row or the parse fails.

    Two deliberate limits. The measured figures are made generous,
    because the guard has no measured term for the pre-filter to agree
    with -- what can disagree is the ledger arithmetic, and that is what
    is compared. And disk is exempt: the disk pre-filter reads no
    capacity row at all, so on that dimension the two knowingly
    disagree (see _has_sufficient_disk()).
    """

    # The dimensions the guard and the pre-filter both charge, each
    # with the predicate which charges it. Disk is absent on purpose,
    # per the class docstring.
    AGREED = (('cpus', '_has_sufficient_cpu'),
              ('memory_mb', '_has_sufficient_ram'))

    # Generous enough that the ledger is what decides. cpu_schedulable
    # keeps the live CPU ceiling out of the comparison and memory_max
    # keeps the KSM ratio out of it.
    METRICS = {
        'cpu_schedulable': 1024,
        'cpu_total_instance_vcpus': 0,
        'memory_available': 1 << 30,
        'memory_reserved_mb': 0,
        'memory_max': 1 << 30,
        'memory_total_instance_actual': 0,
    }

    def _call(self, **kwargs):
        args = {
            'instance_uuid': str(INST1), 'namespace': 'ci-1',
            'node_uuid': str(NODE1), 'old_node_uuid': '', 'cpus': 4,
            'memory_mb': 4096, 'disk_gb': 20, 'demand_add': 10.0,
            'target_load': 0.75, 'enforce': True,
            'placement_json': PLACEMENT_JSON,
        }
        args.update(kwargs)
        return mariadb._direct_admit_instance_placement(**args)

    def _guard_where(self):
        """The node guard's compiled WHERE, as the admission sends it."""
        router = _PlacementRouter()
        self._run(router)
        [update] = [text for text in router.statements('UPDATE')
                    if 'UPDATE scheduler_node_capacity' in text]
        return update.split('WHERE', 1)[1]

    def _guard_admits(self, where, row, request, dimension):
        """Evaluate the guard's clause for one dimension against one row.

        One dimension at a time, because the statement's verdict is the
        conjunction of its clauses: a term dropped from the cpus clause
        is invisible in the whole-statement answer whenever the memory
        clause refuses too.

        The clause is ``used_<dimension> + <terms> <= limit_``, and the
        terms are resolved by name: a column of the row, or the bind
        carrying this dimension's request. Anything else is a term this
        test cannot account for, and fails rather than being ignored.
        """
        clause = re.search(
            rf'scheduler_node_capacity\.used_{dimension} \+ (.*?) '
            rf'<= scheduler_node_capacity\.limit_{dimension}', where)
        self.assertIsNotNone(
            clause, f'no {dimension} clause in the guard: {where}')
        charged = row[f'used_{dimension}']
        for term in clause.group(1).split(' + '):
            if term == '%s':
                charged += request[dimension]
                continue
            column = term.replace('scheduler_node_capacity.', '')
            self.assertIn(
                column, row,
                f'the guard charges {column}, which is not a counter '
                f'this test knows how to resolve')
            charged += row[column]
        return charged <= row[f'limit_{dimension}']

    def _prefilter_admits(self, row, request, predicate):
        """One ledger-denominated pre-filter stage, on the same row.

        ``Scheduler`` is built without running __init__ so that nothing
        has to be mocked for a metrics refresh these predicates do not
        read. They take everything they read from the snapshot and the
        shape, so a future one that reaches for ``self`` instead fails
        here loudly rather than being silently satisfied by a mock.
        """
        node = str(NODE1)
        snapshot = scheduler.PlacementSnapshot(
            {node: dict(self.METRICS)}, lambda: ({node: dict(row)}, False))
        shape = scheduler.PlacementShape(
            cpus=request['cpus'], memory_mb=request['memory_mb'],
            disk_gb=request['disk_gb'], affinity={}, namespace='ci-1')
        s = scheduler.Scheduler.__new__(scheduler.Scheduler)
        ok, _ = getattr(s, predicate)(
            mock.MagicMock(), shape, node, snapshot)
        return ok

    def _row(self, used=0, held=0, dimension='cpus'):
        """A capacity row tight on one dimension and roomy on the others.

        The limits are 12 cpus and 12288 MB; ``used`` and ``held`` are
        in whole vCPUs and are scaled to 1024 MB each for the memory
        dimension, so one table of cases drives both.
        """
        row = {
            'node_uuid': str(NODE1),
            'limit_cpus': 12, 'used_cpus': 0, 'held_cpus': 0,
            'limit_memory_mb': 12288, 'used_memory_mb': 0,
            'held_memory_mb': 0,
            'limit_disk_gb': 120, 'used_disk_gb': 0, 'held_disk_gb': 0,
            'expected_demand': 0.0,
        }
        scale = 1 if dimension == 'cpus' else 1024
        row[f'used_{dimension}'] = used * scale
        row[f'held_{dimension}'] = held * scale
        return row

    def test_the_guard_and_the_prefilter_agree_on_the_same_row(self):
        where = self._guard_where()
        # Each case is (used, held, requested, the verdict both sides
        # must reach), in whole vCPUs against a limit of 12. The
        # expected verdict is written out as well as compared, so a
        # change which made both sides wrong in the same direction
        # still fails.
        cases = [
            ('room for it', 4, 4, 4, True),
            ('exactly at the limit, all booked', 0, 8, 4, True),
            ('exactly at the limit, both terms', 4, 4, 4, True),
            ('one over, on the booked term', 5, 4, 4, False),
            ('full of placements', 12, 0, 1, False),
            ('full of bookings', 0, 12, 1, False),
            ('neither term alone would refuse it', 7, 4, 2, False),
        ]
        for dimension, predicate in self.AGREED:
            for name, used, held, wanted, expected in cases:
                row = self._row(used, held, dimension)
                scale = 1 if dimension == 'cpus' else 1024
                request = {'cpus': 0, 'memory_mb': 0, 'disk_gb': 0}
                request[dimension] = wanted * scale
                guard = self._guard_admits(where, row, request, dimension)
                prefilter = self._prefilter_admits(row, request, predicate)
                self.assertEqual(
                    expected, guard, f'guard, {dimension}, {name}')
                self.assertEqual(
                    guard, prefilter,
                    f'the guard and the pre-filter disagree about '
                    f'"{name}" on {dimension}: guard says {guard}, '
                    f'pre-filter says {prefilter}')

    def test_a_node_with_no_capacity_row_is_neither_guarded_nor_filtered(self):
        # The fail-open both sides have to take together. A node the
        # reconciler has not sized is admitted unguarded, so a
        # pre-filter that refused it would prune a candidate the cluster
        # is willing to place on -- and it has no held counter to read
        # either way.
        router = _PlacementRouter(node_row=None)
        result = self._run(router)
        self.assertTrue(result['admitted'])
        self.assertTrue(result['unguarded'])
        self.assertEqual(mariadb.UNGUARDED_NODE_NOT_SIZED,
                         result['unguarded_reason'])

        node = str(NODE1)
        snapshot = scheduler.PlacementSnapshot(
            {node: dict(self.METRICS)}, lambda: ({}, False))
        shape = scheduler.PlacementShape(
            cpus=4, memory_mb=4096, disk_gb=20, affinity={},
            namespace='ci-1')
        s = scheduler.Scheduler.__new__(scheduler.Scheduler)
        for _, predicate in self.AGREED:
            ok, reason = getattr(s, predicate)(
                mock.MagicMock(), shape, node, snapshot)
            self.assertTrue(ok, f'{predicate} refused an unsized node')
            self.assertIsNone(reason)
