# Copyright 2026 Michael Still and contributors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Live-MariaDB tests for the shape hold booking primitive.

These tests run only when SF_MARIADB_TEST_DSN points at a disposable
MariaDB database (CI provides one via tools/ci-enum-widening-test.sh,
which runs every test_mariadb_*_live module behind one MariaDB install;
developers can point at a local instance). The unit tests in
test_mariadb_capacity_holds.py all run against a mocked connection and
assert on compiled statement text, which cannot exercise the parts most
likely to break:

* the claim-side sum invariant actually binding -- that
  ``limit_* >= COALESCE(SUM(holds), 0) + requested`` inside an UPDATE
  WHERE really does refuse the booking that would overflow the claim
  and admit the one that exactly fits,
* the per-node guard actually binding against real ``used_*`` and
  ``held_*`` columns, including a booking refused on the second of two
  nodes leaving the first node's counters where they were,
* **concurrency, which is the whole reason the invariant has the shape
  it has.** "Two bookings of one claim cannot both pass the sum" is
  entirely a property of InnoDB re-evaluating a guarded UPDATE's WHERE
  -- subquery included -- against the rows as committed by whoever held
  the lock first, and no mock can say anything about it. A separate
  SELECT SUM(...) ahead of the UPDATE would pass every unit test in the
  sibling module and still let two bookings overfill a claim,
* the ER_CHECKREAD invariant. The booking transaction opens with a
  guarded UPDATE whose WHERE carries the sum, which is only observably
  necessary against a server with ``innodb_snapshot_isolation`` ON (the
  default from MariaDB 11.6.2). The concurrency case reports the regime
  it ran under,
* the real CREATE TABLE for namespace_claim_holds, which the unit suite
  can only assert as rendered DDL,
* the arithmetic of a consumption ending. A node's ``used_* + held_*``
  not moving when a held instance is deleted, and neither node being
  charged twice when one is moved, are facts about columns the unit
  suite never arrives at -- it can only say which statement was issued
  with which amount. The delete-then-recreate cycle is here for the
  same reason: it is three transactions and a read agreeing about one
  booking.

DESTRUCTIVE: tables in the target database are dropped during cleanup.
Never point SF_MARIADB_TEST_DSN at a real deployment. The
test_mariadb_*_live modules share one database (and this one flips its
collation to utf8mb4_bin for the duration of each test), so they must be
run serially -- ``stestr run --serial``, as CI does.
"""

import functools
import json
import os
import sys
import threading
import time
import unittest
from unittest import mock
from uuid import UUID
from uuid import uuid4

import sqlalchemy as sa
from testtools import content

from shakenfist.constants import GiB
from shakenfist import mariadb
from shakenfist.schema import sqlalchemy as sf_sqlalchemy
from shakenfist.schema.object_types import ObjectType
from shakenfist.tests import base


DSN_ENV = 'SF_MARIADB_TEST_DSN'

TEST_TABLES = [
    'scheduler_node_capacity',
    'namespace_claims',
    'namespace_claim_holds',
    'cluster_capacity',
    'node_metrics',
    'object_references',
    'object_states',
    'instances',
    # Consumption runs a real admission, which writes the placement
    # attribute in the same transaction that takes the hold.
    'instance_attributes',
    'nodes',
    'schema_versions',
]

# How many holders race for the last room in the claim.
RACE_THREADS = 8
RACE_ROUNDS = 5

# How many creates race for one hold.
CONSUME_THREADS = 4
CONSUME_ROUNDS = 5


class _LiveHoldFixture(base.ShakenFistTestCase):
    """Shared live-MariaDB scaffolding for the suites in this module."""

    ENGINE_KWARGS: dict = {}

    def _prepare_database(self):
        self.engine = sa.create_engine(os.environ[DSN_ENV],
                                       **self.ENGINE_KWARGS)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self._drop_tables)
        self._drop_tables()

        # utf8mb4_bin, for the same reason the other capacity live
        # suites use it: the shared usage aggregation spans two enum
        # storage conventions whose spellings differ only in case, so a
        # binding naming the wrong one is papered over by the default
        # collations and silently matches nothing under a _bin one.
        with self.engine.connect() as conn:
            database = conn.execute(sa.text('SELECT DATABASE()')).scalar()
            previous_collation = conn.execute(sa.text(
                'SELECT @@collation_database')).scalar()
            conn.execute(sa.text(
                f'ALTER DATABASE `{database}` CHARACTER SET utf8mb4 '
                f'COLLATE utf8mb4_bin'))
            conn.commit()
        self.addCleanup(self._restore_collation, database,
                        previous_collation)

        mariadb._ensure_schema_versions_table(self.engine)
        for ensure in (mariadb._ensure_object_states_schema,
                       mariadb._ensure_object_references_schema,
                       mariadb._ensure_nodes_schema,
                       mariadb._ensure_instances_schema,
                       mariadb._ensure_instance_attributes_schema,
                       mariadb._ensure_node_metrics_schema,
                       mariadb._ensure_scheduler_node_capacity_schema,
                       mariadb._ensure_namespace_claims_schema,
                       mariadb._ensure_namespace_claim_holds_schema,
                       mariadb._ensure_cluster_capacity_schema):
            ensure(self.engine)

        patcher = mock.patch('shakenfist.mariadb._get_engine',
                             return_value=self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _drop_tables(self):
        with self.engine.connect() as conn:
            for table in TEST_TABLES:
                conn.execute(sa.text(f'DROP TABLE IF EXISTS {table}'))
            conn.commit()

    def _restore_collation(self, database, collation):
        with self.engine.connect() as conn:
            conn.execute(sa.text(
                f'ALTER DATABASE `{database}` COLLATE {collation}'))
            conn.commit()

    def _fill_required(self, table, known):
        """Fill NOT NULL columns these suites do not care about."""
        row = dict(known)
        for col in table.columns:
            if (col.name in row or col.nullable
                    or col.server_default is not None
                    or col.default is not None):
                continue
            if isinstance(col.type, (sa.Integer, sa.BigInteger)):
                row[col.name] = 0
            elif isinstance(col.type, (sa.Float, sa.Double)):
                row[col.name] = 0.0
            elif isinstance(col.type, sa.JSON):
                row[col.name] = {}
            elif isinstance(col.type, sa.Boolean):
                row[col.name] = False
            elif isinstance(col.type, sa.Uuid):
                row[col.name] = uuid4()
            else:
                row[col.name] = ''
        return row

    def _insert(self, conn, table, **known):
        conn.execute(sa.insert(table).values(
            self._fill_required(table, known)))

    def _set_cluster(self, total_cpus=1000000, total_memory_mb=100000000,
                     total_disk_gb=10000000):
        table = mariadb._get_cluster_capacity_table()
        with self.engine.connect() as conn:
            conn.execute(sa.delete(table))
            self._insert(conn, table, id=1, total_cpus=total_cpus,
                         total_memory_mb=total_memory_mb,
                         total_disk_gb=total_disk_gb,
                         updated_at=sa.func.now())
            conn.commit()

    def _add_node(self, limit_cpus=16, limit_memory_mb=16384,
                  limit_disk_gb=200, used_cpus=0, used_memory_mb=0,
                  used_disk_gb=0, held_cpus=0, held_memory_mb=0,
                  held_disk_gb=0):
        """Seed a hypervisor with a capacity row a booking can charge."""
        node = uuid4()
        capacity_t = mariadb._get_scheduler_node_capacity_table()
        metrics_t = mariadb._get_node_metrics_table()

        with self.engine.connect() as conn:
            self._insert(conn, capacity_t, node_uuid=node,
                         limit_cpus=limit_cpus,
                         limit_memory_mb=limit_memory_mb,
                         limit_disk_gb=limit_disk_gb, used_cpus=used_cpus,
                         used_memory_mb=used_memory_mb,
                         used_disk_gb=used_disk_gb, held_cpus=held_cpus,
                         held_memory_mb=held_memory_mb,
                         held_disk_gb=held_disk_gb, expected_demand=0.0,
                         updated_at=sa.func.now())
            self._insert(conn, metrics_t, node_uuid=node,
                         cpu_schedulable=limit_cpus, cpu_load_1=0.5,
                         memory_max=65536, memory_reserved_mb=2048,
                         disk_free_instances=500 * GiB,
                         disk_reservation_gb=20, metrics_json={},
                         is_hypervisor=True, timestamp=time.time(),
                         fqdn=f'n-{str(node)[:8]}')
            conn.commit()
        return node

    def _create_claim(self, namespace='ci-1', limit_cpus=16,
                      limit_memory_mb=16384, limit_disk_gb=200,
                      expires_in_seconds=3600, claim_uuid=None):
        result = mariadb._direct_create_namespace_claim(
            str(claim_uuid or uuid4()), namespace, limit_cpus,
            limit_memory_mb, limit_disk_gb, expires_in_seconds)
        self.assertTrue(result['created'],
                        f'{result["error"]} {result["refused_reason"]}')
        return result['claim']['uuid']

    def _book(self, claim_uuid, shapes):
        return mariadb._direct_book_claim_holds(claim_uuid, shapes)

    def _shape(self, node, cpus=4, memory_mb=4096, disk_gb=40):
        return {'cpus': cpus, 'memory_mb': memory_mb, 'disk_gb': disk_gb,
                'node_uuid': str(node)}

    def _node_row(self, node):
        table = mariadb._get_scheduler_node_capacity_table()
        with self.engine.connect() as conn:
            return conn.execute(sa.select(table).where(
                table.c.node_uuid == node)).first()

    def _hold_rows(self, claim_uuid=None):
        table = mariadb._get_namespace_claim_holds_table()
        statement = sa.select(table)
        if claim_uuid is not None:
            statement = statement.where(
                table.c.claim_uuid == UUID(claim_uuid))
        with self.engine.connect() as conn:
            return conn.execute(statement).fetchall()

    def _claim_row(self, claim_uuid):
        table = mariadb._get_namespace_claims_table()
        with self.engine.connect() as conn:
            return conn.execute(sa.select(table).where(
                table.c.uuid == UUID(claim_uuid))).first()

    def _set_claim_used(self, claim_uuid, cpus=0, memory_mb=0, disk_gb=0):
        """Charge the claim as though it were hosting instances.

        The shrink floor is about the claim's own usage, and seeding the
        counter is how a test gets there without having to place real
        instances in a suite that is about bookings.
        """
        table = mariadb._get_namespace_claims_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(table).where(
                table.c.uuid == UUID(claim_uuid)).values(
                    used_cpus=cpus, used_memory_mb=memory_mb,
                    used_disk_gb=disk_gb))
            conn.commit()

    def _lapse_claim(self, claim_uuid):
        """Put the claim's expiry in the past, leaving its state active.

        Which is the state the reconciler's expiry sweep exists to find:
        coverage that has run out but which nothing has lapsed yet.
        """
        table = mariadb._get_namespace_claims_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(table).where(
                table.c.uuid == UUID(claim_uuid)).values(
                    expires_at=sa.text('NOW() - INTERVAL 1 HOUR')))
            conn.commit()

    def _set_instance_state(self, instance, state_value):
        """Give an instance an object_states row, without reaping it.

        ``deleted`` here is the window both reconcile folds have to
        agree across: ``used_*`` stops counting the instance the moment
        this row says so, while the instance row itself survives until
        the hard delete collects it. The uuid is written dashed,
        because that is the form this table stores (pitfall 6).
        """
        with self.engine.connect() as conn:
            self._insert(conn, mariadb._get_object_states_table(),
                         object_type=ObjectType.INSTANCE,
                         object_uuid=str(instance),
                         state_value=state_value, update_time=time.time())
            conn.commit()

    def _make_schedulable(self, node):
        """Give a node the rows the reconciler needs to keep its row.

        A pass deletes the capacity row of anything that is not an
        active hypervisor it can find in the nodes table, so a test
        which runs a pass and then reads held_* has to seed both.
        """
        with self.engine.connect() as conn:
            self._insert(conn, mariadb._get_nodes_table(), uuid=node,
                         fqdn=f'n-{str(node)[:8]}')
            self._insert(conn, mariadb._get_object_states_table(),
                         object_type=ObjectType.NODE, object_uuid=str(node),
                         state_value='created', update_time=time.time())
            conn.commit()

    def _reconcile(self):
        return mariadb._direct_reconcile_scheduler_capacity(2.5, 600, 1.0)

    def _release(self, claim_uuid, hold_uuids=None, all_holds=False):
        return mariadb._direct_release_claim_holds(
            claim_uuid, hold_uuids or [], all_holds)

    def _shrink(self, claim_uuid, **limits):
        fields = [f'limit_{name}' for name in limits]
        return mariadb._direct_update_namespace_claim(
            claim_uuid, fields, limits.get('cpus', 0),
            limits.get('memory_mb', 0), limits.get('disk_gb', 0), 0)

    # ------------------------------------------------------------------
    # Consumption
    # ------------------------------------------------------------------

    def _add_instance(self, namespace='ci-1', cpus=2, memory_mb=2048,
                      disk_gb=20):
        """An instance row and its attribute row, ready to be placed.

        The admission writes the placement attribute in the same
        transaction that takes the hold, so an instance with no
        attribute row aborts the transaction before the arithmetic is
        visible.
        """
        instance = uuid4()
        with self.engine.connect() as conn:
            self._insert(conn, mariadb._get_instances_table(), uuid=instance,
                         cpus=cpus, memory=memory_mb,
                         disk_spec=json.dumps([{'size': disk_gb}]),
                         namespace=namespace, name=str(instance)[:8])
            self._insert(conn, mariadb._get_instance_attributes_table(),
                         uuid=instance, placement=json.dumps(None))
            conn.commit()
        return instance

    def _admit(self, node, instance, hold='', namespace='ci-1', cpus=2,
               memory_mb=2048, disk_gb=20, target_load=2.5, enforce=True,
               old_node=''):
        return mariadb._direct_admit_instance_placement(
            str(instance), namespace, str(node),
            str(old_node) if old_node else '', cpus, memory_mb,
            disk_gb, cpus * 0.5, target_load, enforce,
            json.dumps({'node': str(node), 'placement_attempts': 1}),
            str(hold) if hold else '')

    def _release_placement(self, instance, node='', namespace='ci-1', cpus=2,
                           memory_mb=2048, disk_gb=20):
        """Give a placement's capacity back, as a delete does."""
        return mariadb._direct_release_instance_placement(
            str(instance), namespace, str(node) if node else '', cpus,
            memory_mb, disk_gb)

    def _consumable(self, nodes, namespace='ci-1', cpus=2, memory_mb=2048,
                    disk_gb=20):
        """What a create of this shape on these nodes could consume."""
        return mariadb._direct_get_consumable_claim_holds(
            namespace, [str(node) for node in nodes], cpus, memory_mb,
            disk_gb)

    def _counters(self, node):
        """``(used, held)`` per dimension, as two triples."""
        row = self._node_row(node)
        return ((int(row.used_cpus), int(row.used_memory_mb),
                 int(row.used_disk_gb)),
                (int(row.held_cpus), int(row.held_memory_mb),
                 int(row.held_disk_gb)))

    def _held(self, node):
        """The node's ``held_*`` triple, in the fold's own order."""
        return self._counters(node)[1]

    def _reconciler_held(self, node):
        """What the reconciler's own fold recomputes as this node's held_*.

        The authority on ``held_*``: a pass restates the counter from
        this, so an incremental writer whose arithmetic disagrees leaves
        a number the next pass contradicts. Asserting a writer against
        this rather than against a literal is what makes a test about
        the two definitions agreeing, instead of about one of them
        matching whatever the test's author believed it to be.
        """
        with self.engine.connect() as conn:
            return mariadb._reconcile_fetch_held(conn).get(node, (0, 0, 0))

    def _set_instance_allocation(self, instance, cpus, memory_mb, disk_gb):
        """Grow an instance row behind the ledger's back.

        Which is how a test reaches the case the fold's per-hold clamp
        exists for: an instance drawing more than the booking it
        consumed was ever booked for. No transition credits this, so
        the counters are left as they were and the next pass is what
        restates them.
        """
        table = mariadb._get_instances_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(table).where(
                table.c.uuid == instance).values(
                    cpus=cpus, memory=memory_mb,
                    disk_spec=json.dumps([{'size': disk_gb}])))
            conn.commit()

    def _charge(self, node):
        """``(used + held)`` per dimension on a node, which must not move."""
        row = self._node_row(node)
        return {
            'cpus': int(row.used_cpus) + int(row.held_cpus),
            'memory_mb': int(row.used_memory_mb) + int(row.held_memory_mb),
            'disk_gb': int(row.used_disk_gb) + int(row.held_disk_gb),
        }

    def _hold_row(self, hold_uuid):
        table = mariadb._get_namespace_claim_holds_table()
        with self.engine.connect() as conn:
            return conn.execute(sa.select(table).where(
                table.c.uuid == UUID(str(hold_uuid)))).first()

    def _set_node_used(self, node, **used):
        """Charge a node's used_* counters as placements would."""
        table = mariadb._get_scheduler_node_capacity_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(table).where(
                table.c.node_uuid == node).values(**used))
            conn.commit()

    def _report(self, label, text):
        self.addDetail(label, content.text_content(text))
        sys.stderr.write(f'\n{label}: {text}\n')


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class HoldBookingLiveTestCase(_LiveHoldFixture):
    """Run real bookings against a real MariaDB, where the guards bind."""

    def setUp(self):
        super().setUp()
        self._prepare_database()
        self._set_cluster()

    # ------------------------------------------------------------------
    # Booking
    # ------------------------------------------------------------------

    def test_a_booking_charges_exactly_the_nodes_it_names(self):
        node_a = self._add_node()
        node_b = self._add_node()
        spare = self._add_node()
        claim = self._create_claim()

        result = self._book(claim, [
            self._shape(node_a, cpus=4, memory_mb=4096, disk_gb=40),
            self._shape(node_b, cpus=2, memory_mb=2048, disk_gb=20),
        ])

        self.assertTrue(result['booked'], result['error'])
        self.assertEqual(2, len(result['holds']))
        self.assertEqual(str(node_a), result['holds'][0]['node_uuid'])
        self.assertEqual(str(node_b), result['holds'][1]['node_uuid'])
        self.assertEqual('ci-1', result['holds'][0]['namespace'])
        self.assertEqual('', result['holds'][0]['instance_uuid'])

        self.assertEqual(4, self._node_row(node_a).held_cpus)
        self.assertEqual(4096, self._node_row(node_a).held_memory_mb)
        self.assertEqual(40, self._node_row(node_a).held_disk_gb)
        self.assertEqual(2, self._node_row(node_b).held_cpus)
        self.assertEqual(0, self._node_row(spare).held_cpus)

        # One row per shape, and nothing on the claim row moved: a
        # hold's room is not counted in the claim's used_*.
        self.assertEqual(2, len(self._hold_rows(claim)))
        self.assertEqual(
            0, mariadb._direct_get_namespace_claim(claim)['used_cpus'])

    def test_a_booking_does_not_charge_the_cluster_singleton(self):
        # A hold sits inside its claim's limits, and those limits are
        # already inside claimed_*, so a cluster-side counter would be a
        # second ledger that agreed with the first until the next write.
        node = self._add_node()
        claim = self._create_claim(limit_cpus=16)
        table = mariadb._get_cluster_capacity_table()
        with self.engine.connect() as conn:
            before = conn.execute(sa.select(table)).first()

        self.assertTrue(self._book(claim, [self._shape(node)])['booked'])

        with self.engine.connect() as conn:
            after = conn.execute(sa.select(table)).first()
        self.assertEqual(before.claimed_cpus, after.claimed_cpus)
        self.assertEqual(before.unclaimed_used_cpus, after.unclaimed_used_cpus)

    def test_a_booking_that_exactly_fills_the_claim_is_admitted(self):
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=1000)
        claim = self._create_claim(limit_cpus=8, limit_memory_mb=8192,
                                   limit_disk_gb=80)

        result = self._book(claim, [
            self._shape(node, cpus=8, memory_mb=8192, disk_gb=80)])

        self.assertTrue(result['booked'], result['refused_reason'])
        self.assertEqual(8, self._node_row(node).held_cpus)

    def test_a_booking_over_the_claims_limit_is_refused_whole(self):
        node_a = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                                limit_disk_gb=1000)
        node_b = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                                limit_disk_gb=1000)
        claim = self._create_claim(limit_cpus=8, limit_memory_mb=100000,
                                   limit_disk_gb=1000)

        result = self._book(claim, [
            self._shape(node_a, cpus=5, memory_mb=1024, disk_gb=10),
            self._shape(node_b, cpus=4, memory_mb=1024, disk_gb=10),
        ])

        self.assertTrue(result['success'], result['error'])
        self.assertFalse(result['booked'])
        self.assertEqual('claim_capacity', result['refused_reason'])
        detail = {d['dimension']: d for d in result['dimensions']}
        self.assertEqual(8.0, detail['cpus']['limit'])
        self.assertEqual(0.0, detail['cpus']['used'])
        self.assertEqual(9.0, detail['cpus']['requested'])
        self.assertTrue(detail['cpus']['exceeded'])
        self.assertFalse(detail['memory_mb']['exceeded'])

        # All or nothing: neither node moved and no row was written.
        self.assertEqual(0, self._node_row(node_a).held_cpus)
        self.assertEqual(0, self._node_row(node_b).held_cpus)
        self.assertEqual([], self._hold_rows(claim))

    def test_holds_already_booked_count_against_the_claim(self):
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=1000)
        claim = self._create_claim(limit_cpus=8, limit_memory_mb=100000,
                                   limit_disk_gb=1000)
        self.assertTrue(self._book(claim, [
            self._shape(node, cpus=6, memory_mb=1024, disk_gb=10)])['booked'])

        result = self._book(claim, [
            self._shape(node, cpus=3, memory_mb=1024, disk_gb=10)])

        self.assertFalse(result['booked'])
        self.assertEqual('claim_capacity', result['refused_reason'])
        detail = {d['dimension']: d for d in result['dimensions']}
        self.assertEqual(6.0, detail['cpus']['used'])
        self.assertEqual(3.0, detail['cpus']['requested'])
        # And the room the first booking took is still booked.
        self.assertEqual(6, self._node_row(node).held_cpus)
        self.assertEqual(1, len(self._hold_rows(claim)))

    def test_a_second_booking_inside_the_limit_is_admitted(self):
        # The other half of the test above, so the guard cannot
        # degenerate into "one booking per claim".
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=1000)
        claim = self._create_claim(limit_cpus=8, limit_memory_mb=100000,
                                   limit_disk_gb=1000)
        self.assertTrue(self._book(claim, [
            self._shape(node, cpus=6, memory_mb=1024, disk_gb=10)])['booked'])

        self.assertTrue(self._book(claim, [
            self._shape(node, cpus=2, memory_mb=1024, disk_gb=10)])['booked'])
        self.assertEqual(8, self._node_row(node).held_cpus)
        self.assertEqual(2, len(self._hold_rows(claim)))

    def test_a_booking_over_a_nodes_room_is_refused_whole(self):
        node_a = self._add_node(limit_cpus=16)
        node_b = self._add_node(limit_cpus=4)
        claim = self._create_claim(limit_cpus=100, limit_memory_mb=1000000,
                                   limit_disk_gb=10000)

        result = self._book(claim, [
            self._shape(node_a, cpus=4, memory_mb=1024, disk_gb=10),
            self._shape(node_b, cpus=8, memory_mb=1024, disk_gb=10),
        ])

        self.assertTrue(result['success'], result['error'])
        self.assertFalse(result['booked'])
        self.assertEqual('node_capacity', result['refused_reason'])
        detail = {d['dimension']: d for d in result['dimensions']}
        self.assertEqual(4.0, detail['cpus']['limit'])
        self.assertEqual(8.0, detail['cpus']['requested'])
        self.assertTrue(detail['cpus']['exceeded'])

        # The node that did fit was charged inside the same transaction
        # and rolled back with it.
        self.assertEqual(0, self._node_row(node_a).held_cpus)
        self.assertEqual(0, self._node_row(node_b).held_cpus)
        self.assertEqual([], self._hold_rows(claim))

    def test_the_node_guard_counts_placements_as_well_as_holds(self):
        # used + held + request <= limit. A node with eight of its
        # sixteen cpus placed and four booked has four left, so a
        # five-cpu booking does not fit although neither term alone
        # would refuse it.
        node = self._add_node(limit_cpus=16, used_cpus=8, held_cpus=4)
        claim = self._create_claim(limit_cpus=100, limit_memory_mb=1000000,
                                   limit_disk_gb=10000)

        refused = self._book(claim, [
            self._shape(node, cpus=5, memory_mb=1024, disk_gb=10)])
        self.assertFalse(refused['booked'])
        self.assertEqual('node_capacity', refused['refused_reason'])
        detail = {d['dimension']: d for d in refused['dimensions']}
        self.assertEqual(12.0, detail['cpus']['used'])

        # Four fits exactly.
        self.assertTrue(self._book(claim, [
            self._shape(node, cpus=4, memory_mb=1024, disk_gb=10)])['booked'])
        self.assertEqual(8, self._node_row(node).held_cpus)

    def test_two_shapes_on_one_node_cannot_both_take_the_last_of_it(self):
        # Each shape fits on its own; together they do not, and the
        # guard has to see the pair rather than each in turn.
        node = self._add_node(limit_cpus=10)
        claim = self._create_claim(limit_cpus=100, limit_memory_mb=1000000,
                                   limit_disk_gb=10000)

        result = self._book(claim, [
            self._shape(node, cpus=6, memory_mb=1024, disk_gb=10),
            self._shape(node, cpus=6, memory_mb=1024, disk_gb=10),
        ])

        self.assertFalse(result['booked'])
        self.assertEqual('node_capacity', result['refused_reason'])
        self.assertEqual(0, self._node_row(node).held_cpus)

    def test_a_node_with_no_capacity_row_is_refused(self):
        # Deliberately the opposite of what an instance admission does
        # with the same missing row: admitting an instance unguarded
        # records where a machine already is, while granting a booking
        # against a row nothing has sized promises room the cluster may
        # have no way to keep.
        claim = self._create_claim()

        result = self._book(claim, [self._shape(uuid4())])

        self.assertTrue(result['success'], result['error'])
        self.assertFalse(result['booked'])
        self.assertEqual('node_capacity', result['refused_reason'])
        self.assertEqual([], result['dimensions'])
        self.assertEqual([], self._hold_rows(claim))

    def test_a_zero_sized_booking_reads_as_a_pass_not_a_denial(self):
        # The driver's rowcount semantics, which only a real server can
        # show: mysqldb sets CLIENT_FOUND_ROWS, so rowcount is rows
        # matched. A booking whose SET changes nothing -- a zero shape,
        # or a re-booking inside the same second, which leaves
        # updated_at where it was -- must read as "the guard passed".
        node = self._add_node()
        claim = self._create_claim()

        first = self._book(claim, [
            self._shape(node, cpus=0, memory_mb=0, disk_gb=0)])
        self.assertTrue(first['booked'], first['refused_reason'])
        second = self._book(claim, [
            self._shape(node, cpus=0, memory_mb=0, disk_gb=0)])
        self.assertTrue(second['booked'], second['refused_reason'])
        self.assertEqual(2, len(self._hold_rows(claim)))
        self.assertEqual(0, self._node_row(node).held_cpus)

    def test_an_expired_claim_cannot_book(self):
        # An expired claim's limits are not in claimed_*, so there is no
        # cluster-side aggregate for its bookings to sit inside.
        node = self._add_node()
        claim = self._create_claim()
        claims_t = mariadb._get_namespace_claims_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(claims_t).where(
                claims_t.c.uuid == UUID(claim)).values(
                    state=mariadb.CLAIM_STATE_EXPIRED))
            conn.commit()

        result = self._book(claim, [self._shape(node)])

        self.assertTrue(result['success'], result['error'])
        self.assertFalse(result['booked'])
        self.assertEqual('not_active', result['refused_reason'])
        self.assertEqual([], self._hold_rows(claim))

    def test_a_claim_that_is_not_there_cannot_book(self):
        node = self._add_node()
        result = self._book(str(uuid4()), [self._shape(node)])

        self.assertTrue(result['success'], result['error'])
        self.assertFalse(result['booked'])
        self.assertEqual('not_found', result['refused_reason'])
        self.assertEqual(0, self._node_row(node).held_cpus)

    # ------------------------------------------------------------------
    # Reading back
    # ------------------------------------------------------------------

    def test_the_listing_returns_what_was_booked_oldest_first(self):
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=1000)
        claim = self._create_claim(limit_cpus=100, limit_memory_mb=100000,
                                   limit_disk_gb=1000)
        # No wait between them: created_at carries microseconds, so two
        # bookings back to back are genuinely ordered rather than tied.
        first = self._book(claim, [
            self._shape(node, cpus=4, memory_mb=1024, disk_gb=10)])
        second = self._book(claim, [
            self._shape(node, cpus=2, memory_mb=1024, disk_gb=10)])

        listed = mariadb._direct_get_namespace_claim_holds(claim)

        self.assertEqual(
            [first['holds'][0]['uuid'], second['holds'][0]['uuid']],
            [hold['uuid'] for hold in listed])
        self.assertLess(listed[0]['created_at'], listed[1]['created_at'])
        self.assertEqual(str(node), listed[0]['node_uuid'])
        self.assertEqual('', listed[0]['instance_uuid'])

    def test_another_claims_holds_are_not_listed(self):
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=1000)
        mine = self._create_claim(namespace='ci-1')
        theirs = self._create_claim(namespace='ci-2')
        self.assertTrue(self._book(mine, [
            self._shape(node, cpus=1, memory_mb=1, disk_gb=1)])['booked'])

        self.assertEqual(
            [], mariadb._direct_get_namespace_claim_holds(theirs))
        self.assertEqual(
            1, len(mariadb._direct_get_namespace_claim_holds(mine)))

    def test_a_claim_with_no_holds_lists_nothing(self):
        claim = self._create_claim()
        self.assertEqual(
            [], mariadb._direct_get_namespace_claim_holds(claim))

    # ------------------------------------------------------------------
    # The claim create's copy of the invariant
    # ------------------------------------------------------------------

    def test_a_claim_create_asserts_the_invariant_it_cannot_fail(self):
        # The guard is on the create path so that both statements which
        # set a claim's limits carry it. A normally created claim has a
        # fresh uuid and so no holds, and COALESCE is what makes an
        # empty sum zero rather than NULL -- without it this create
        # would fail its own guard.
        self.assertIsNotNone(self._create_claim())

    def test_a_claim_created_over_existing_holds_fails_its_invariant(self):
        # Unreachable in production, and asserted here because that is
        # the only way to know the guard is live rather than inert.
        holds_t = mariadb._get_namespace_claim_holds_table()
        claim_uuid = uuid4()
        with self.engine.connect() as conn:
            self._insert(conn, holds_t, uuid=uuid4(), claim_uuid=claim_uuid,
                         namespace='ci-1', cpus=20, memory_mb=1024,
                         disk_gb=10, node_uuid=uuid4(), instance_uuid=None,
                         created_at=sa.func.now(), updated_at=sa.func.now())
            conn.commit()

        result = mariadb._direct_create_namespace_claim(
            str(claim_uuid), 'ci-1', 16, 16384, 200, 3600)

        self.assertFalse(result['success'])
        self.assertFalse(result['created'])
        self.assertEqual('', result['refused_reason'])
        self.assertIn('already carries holds', result['error'])
        # And the whole transaction rolled back, cluster row included.
        claims_t = mariadb._get_namespace_claims_table()
        with self.engine.connect() as conn:
            self.assertEqual(
                0, conn.execute(sa.select(sa.func.count()).select_from(
                    claims_t)).scalar())
            cluster = conn.execute(sa.select(
                mariadb._get_cluster_capacity_table())).first()
        self.assertEqual(0, cluster.claimed_cpus)

    def test_a_claim_created_over_holds_it_covers_still_lands(self):
        # The boundary on the other side: limits that do cover the hold
        # rows are admitted, so the guard is an inequality rather than
        # "any hold at all refuses".
        holds_t = mariadb._get_namespace_claim_holds_table()
        claim_uuid = uuid4()
        with self.engine.connect() as conn:
            self._insert(conn, holds_t, uuid=uuid4(), claim_uuid=claim_uuid,
                         namespace='ci-1', cpus=16, memory_mb=1024,
                         disk_gb=10, node_uuid=uuid4(), instance_uuid=None,
                         created_at=sa.func.now(), updated_at=sa.func.now())
            conn.commit()

        result = mariadb._direct_create_namespace_claim(
            str(claim_uuid), 'ci-1', 16, 16384, 200, 3600)

        self.assertTrue(result['created'], result['error'])


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class HoldConsumptionLiveTestCase(_LiveHoldFixture):
    """A real create drawing on a real booking, where the guards bind.

    The unit suite can only assert the shape of the statements. The
    whole point of consumption is an arithmetic identity -- a node's
    used_* + held_* is the same number after a consuming create as
    before it -- and the point of the guard change is that a node whose
    counters exactly fill its limits still admits the create its holder
    booked room for. Neither is visible without real columns to move.
    """

    def setUp(self):
        super().setUp()
        self._prepare_database()
        self._set_cluster()

    def _book_one(self, claim, node, cpus=4, memory_mb=4096, disk_gb=40):
        result = self._book(claim, [
            self._shape(node, cpus=cpus, memory_mb=memory_mb,
                        disk_gb=disk_gb)])
        self.assertTrue(result['booked'],
                        f'{result["error"]} {result["refused_reason"]}')
        return result['holds'][0]['uuid']

    def test_a_booking_cannot_be_spent_past_its_claims_own_ceiling(self):
        # The claim stage is blind to holds by design: it guards used_*
        # + request <= limit_* with no hold term, and it is not gated on
        # whether the create consumes one. The booking guard is the
        # other way round -- SUM(holds) + requested <= limit, ignoring
        # used_* -- so both halves are reachable at once, and a claim
        # whose aggregate is already spent by other instances books
        # successfully and then cannot spend what it booked. That is the
        # non-promise documented under "What a hold promises, and what
        # it does not" in docs/operator_guide/scheduler.md.
        #
        # Live, because this is a property of the server re-evaluating a
        # guarded UPDATE's WHERE. The unit tier's
        # ConsumingDenialDetailTestCase forces the claim update's
        # rowcount to 0 to test what a refusal publishes, so it cannot
        # say whether the guard binds for a consuming create at all --
        # which is how mutation 32 (the claim guard dropped when
        # consuming) survived both tiers until this test existed.
        node = self._add_node()
        claim = self._create_claim(limit_cpus=4, limit_memory_mb=4096,
                                   limit_disk_gb=40)
        hold = self._book_one(node=node, claim=claim, cpus=4,
                              memory_mb=4096, disk_gb=40)

        # An ordinary unheld create spends the claim's whole aggregate.
        # It fits on the node beside the booking (used + held + request
        # is 8 of 16 vCPUs), so nothing here is a node refusal.
        spender = self._add_instance(cpus=4, memory_mb=4096, disk_gb=40)
        first = self._admit(node, spender, cpus=4, memory_mb=4096,
                            disk_gb=40)
        self.assertTrue(first['admitted'],
                        f'{first["error"]} {first["failing_stage"]}')

        # And now the holder cannot use the room it booked.
        holder = self._add_instance(cpus=4, memory_mb=4096, disk_gb=40)
        result = self._admit(node, holder, hold=hold, cpus=4,
                             memory_mb=4096, disk_gb=40)

        self.assertFalse(result['admitted'])
        self.assertEqual('claim', result['failing_stage'])
        # The refusal rolls back whole: the booking is still unconsumed
        # and the room it reserved is still charged to the node, which
        # is what makes this a 403 the holder can act on rather than a
        # booking quietly lost.
        self.assertIsNone(self._hold_row(hold).instance_uuid)
        self.assertEqual((4, 4096, 40), self._held(node))

    def test_a_booking_is_taken_however_the_reference_is_spelled(self):
        # The real take parses the reference before the transaction
        # opens -- hold_key = UUID(hold_uuid) -- so the server answers a
        # reference in any spelling uuid.UUID() accepts, which is
        # exactly the breadth the hold parameter's declared uuid format
        # publishes. Asserted against a real server because this is the
        # side the mock double has to mirror and did not: an uppercase
        # reference resolved for the handler and was then refused by the
        # double's take, which the handler read as a lost race (review
        # round two, item 1). With the double fixed, this is what says
        # the double is now mirroring the truth rather than a shared
        # mistake.
        node = self._add_node(limit_cpus=64, limit_memory_mb=65536,
                              limit_disk_gb=800)
        claim = self._create_claim(limit_cpus=64, limit_memory_mb=65536,
                                   limit_disk_gb=800)
        spellings = (
            ('uppercase', str.upper),
            ('undashed', lambda u: u.replace('-', '')),
            ('braced', lambda u: '{%s}' % u),
            ('urn', lambda u: 'urn:uuid:%s' % u),
        )

        for label, spell in spellings:
            with self.subTest(spelling=label):
                hold = self._book_one(node=node, claim=claim)
                instance = self._add_instance()
                named = spell(hold)
                # Guards the test: a spelling which came out canonical
                # would pass whatever the statement did.
                self.assertNotEqual(hold, named)

                before = self._charge(node)
                result = self._admit(node, instance, hold=named)

                self.assertTrue(
                    result['admitted'],
                    f'{result["error"]} {result["failing_stage"]}')
                # The row the caller named is the row that was taken,
                # and the arithmetic is the ordinary consuming one.
                self.assertEqual(
                    str(instance),
                    str(self._hold_row(hold).instance_uuid))
                self.assertEqual(before, self._charge(node))

    def test_used_plus_held_is_unchanged_by_a_consumption(self):
        # The identity the whole feature turns on, with a hold strictly
        # larger than the instance on every dimension -- the case the
        # arithmetic is easy to get wrong in, because the amount that
        # leaves held_* is the request and not the booking.
        node = self._add_node()
        claim = self._create_claim()
        hold = self._book_one(node=node, claim=claim, cpus=8,
                              memory_mb=8192, disk_gb=80)
        instance = self._add_instance(cpus=2, memory_mb=2048, disk_gb=20)

        before = self._charge(node)
        result = self._admit(node, instance, hold=hold)

        self.assertTrue(result['admitted'],
                        f'{result["error"]} {result["failing_stage"]}')
        self.assertEqual(before, self._charge(node))

        # And the two counters really did move, in opposite directions:
        # an identity that held because nothing moved would be no test
        # at all.
        row = self._node_row(node)
        self.assertEqual((2, 2048, 20), (int(row.used_cpus),
                                         int(row.used_memory_mb),
                                         int(row.used_disk_gb)))
        self.assertEqual((6, 6144, 60), (int(row.held_cpus),
                                         int(row.held_memory_mb),
                                         int(row.held_disk_gb)))

    def test_the_hold_row_records_the_instance_and_keeps_its_size(self):
        # The row is the ground truth the reconciler folds, and its
        # residue is size less the consuming instance's request. A take
        # that shrank the row would make the fold compute that residue
        # twice.
        node = self._add_node()
        claim = self._create_claim()
        hold = self._book_one(node=node, claim=claim, cpus=8,
                              memory_mb=8192, disk_gb=80)
        instance = self._add_instance()

        self.assertTrue(self._admit(node, instance, hold=hold)['admitted'])

        row = self._hold_row(hold)
        self.assertEqual(str(instance), str(row.instance_uuid))
        self.assertEqual((8, 8192, 80), (int(row.cpus), int(row.memory_mb),
                                         int(row.disk_gb)))
        self.assertEqual(str(node), str(row.node_uuid))

    def test_a_reconcile_pass_agrees_with_the_counters(self):
        # The counters this transaction moved have to be the ones the
        # reconciler recomputes from ground truth, or the drawdown and
        # the fold are two ledgers that only agree until the next pass.
        node = self._add_node()
        self._make_schedulable(node)
        claim = self._create_claim()
        hold = self._book_one(node=node, claim=claim, cpus=8,
                              memory_mb=8192, disk_gb=80)
        instance = self._add_instance()

        self.assertTrue(self._admit(node, instance, hold=hold)['admitted'])
        after_admit = self._charge(node)

        self.assertIsNotNone(self._reconcile())
        self.assertEqual(after_admit, self._charge(node))
        row = self._node_row(node)
        self.assertEqual((6, 6144, 60), (int(row.held_cpus),
                                         int(row.held_memory_mb),
                                         int(row.held_disk_gb)))

    def test_a_consuming_create_is_admitted_on_a_node_with_no_room_left(self):
        # The point of a hold, and the one thing a holder is buying: the
        # node's used_* + held_* already equals its limit on all three
        # dimensions, so every other namespace's creates are refused
        # here, and the holder's is not.
        node = self._add_node(limit_cpus=16, limit_memory_mb=16384,
                              limit_disk_gb=200)
        claim = self._create_claim()
        hold = self._book_one(node=node, claim=claim, cpus=4,
                              memory_mb=4096, disk_gb=40)
        self._set_node_used(node, used_cpus=12, used_memory_mb=12288,
                            used_disk_gb=160)
        self.assertEqual({'cpus': 16, 'memory_mb': 16384, 'disk_gb': 200},
                         self._charge(node))

        held = self._admit(
            node, self._add_instance(cpus=4, memory_mb=4096, disk_gb=40),
            hold=hold, cpus=4, memory_mb=4096, disk_gb=40)
        self.assertTrue(held['admitted'],
                        f'{held["error"]} {held["failing_stage"]}')
        self.assertEqual({'cpus': 16, 'memory_mb': 16384, 'disk_gb': 200},
                         self._charge(node))

    def test_an_unheld_create_on_that_same_node_is_still_refused(self):
        # The negative control for the test above: the guard change must
        # not have made the node admit everything. Same node, same
        # counters, no hold named.
        node = self._add_node(limit_cpus=16, limit_memory_mb=16384,
                              limit_disk_gb=200)
        claim = self._create_claim()
        self._book_one(node=node, claim=claim, cpus=4, memory_mb=4096,
                       disk_gb=40)
        self._set_node_used(node, used_cpus=12, used_memory_mb=12288,
                            used_disk_gb=160)

        unheld = self._admit(
            node, self._add_instance(cpus=4, memory_mb=4096, disk_gb=40),
            cpus=4, memory_mb=4096, disk_gb=40)
        self.assertFalse(unheld['admitted'])
        self.assertEqual('node', unheld['failing_stage'])

    def test_a_consuming_create_is_still_refused_on_demand(self):
        # A hold books room and promises nothing about load. The shape
        # was booked when the node was quiet and is consumed whenever
        # its holder gets round to it, so the feedforward clause has to
        # refuse here exactly as it would an unheld create.
        node = self._add_node()
        claim = self._create_claim()
        hold = self._book_one(node=node, claim=claim, cpus=8,
                              memory_mb=8192, disk_gb=80)
        instance = self._add_instance()
        metrics_t = mariadb._get_node_metrics_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(metrics_t).where(
                metrics_t.c.node_uuid == node).values(
                    cpu_load_1=64.0, cpu_schedulable=4))
            conn.commit()

        before = self._charge(node)
        result = self._admit(node, instance, hold=hold, target_load=0.75)

        self.assertFalse(result['admitted'])
        self.assertEqual('node', result['failing_stage'])
        self.assertEqual(before, self._charge(node))
        self.assertIsNone(self._hold_row(hold).instance_uuid)

    def test_a_hold_too_small_on_one_dimension_is_not_taken(self):
        # Per dimension, not all three at once: a guard that tested the
        # three as a block would pass this test for the wrong reason.
        node = self._add_node()
        claim = self._create_claim()
        for short in ('cpus', 'memory_mb', 'disk_gb'):
            sizes = {'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40}
            request = dict(sizes)
            request[short] = sizes[short] + 1
            hold = self._book_one(node=node, claim=claim, **sizes)
            instance = self._add_instance(**request)

            before = self._charge(node)
            result = self._admit(node, instance, hold=hold, **request)

            self.assertTrue(result['success'], f'{short}: {result["error"]}')
            self.assertFalse(result['admitted'], short)
            self.assertEqual('hold', result['failing_stage'], short)
            self.assertEqual(before, self._charge(node), short)
            self.assertIsNone(self._hold_row(hold).instance_uuid, short)
            self._release(claim, [hold])

    def test_a_hold_on_another_node_is_not_taken(self):
        # A hold defends a shape on a node. Consuming it anywhere else
        # would move room the other node never booked.
        node = self._add_node()
        elsewhere = self._add_node()
        claim = self._create_claim()
        hold = self._book_one(node=elsewhere, claim=claim)
        instance = self._add_instance()

        result = self._admit(node, instance, hold=hold)

        self.assertFalse(result['admitted'])
        self.assertEqual('hold', result['failing_stage'])
        self.assertIsNone(self._hold_row(hold).instance_uuid)

    def test_another_claims_hold_cannot_be_consumed_through_this_one(self):
        # Defence in depth. The tier that resolves a hold reference does
        # so namespace-scoped, and this statement must not depend on its
        # having done so.
        node = self._add_node()
        mine = self._create_claim(namespace='ci-1')
        theirs = self._create_claim(namespace='ci-2')
        hold = self._book_one(node=node, claim=theirs)
        instance = self._add_instance(namespace='ci-1')

        result = self._admit(node, instance, hold=hold, namespace='ci-1')

        self.assertFalse(result['admitted'])
        self.assertEqual('hold', result['failing_stage'])
        self.assertIsNone(self._hold_row(hold).instance_uuid)
        self.assertEqual([], self._hold_rows(mine))

    def test_an_already_consumed_hold_cannot_be_consumed_again(self):
        # instance_uuid IS NULL is the whole of the consumption state,
        # so this is the sequential form of the race the concurrency
        # suite below runs.
        node = self._add_node()
        claim = self._create_claim()
        hold = self._book_one(node=node, claim=claim, cpus=8,
                              memory_mb=8192, disk_gb=80)
        first = self._add_instance()
        self.assertTrue(self._admit(node, first, hold=hold)['admitted'])

        after_first = self._charge(node)
        result = self._admit(node, self._add_instance(), hold=hold)

        self.assertFalse(result['admitted'])
        self.assertEqual('hold', result['failing_stage'])
        self.assertEqual(after_first, self._charge(node))
        self.assertEqual(str(first), str(self._hold_row(hold).instance_uuid))

    def test_a_displaced_hold_cannot_be_consumed(self):
        # A hold with no node is booked on nothing, so there is no room
        # on this node for it to move.
        node = self._add_node()
        claim = self._create_claim()
        hold = self._book_one(node=node, claim=claim)
        holds_t = mariadb._get_namespace_claim_holds_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(holds_t).where(
                holds_t.c.uuid == UUID(hold)).values(node_uuid=None))
            conn.commit()

        result = self._admit(node, self._add_instance(), hold=hold)

        self.assertFalse(result['admitted'])
        self.assertEqual('hold', result['failing_stage'])

    def test_a_namespace_whose_claim_lapsed_cannot_consume(self):
        node = self._add_node()
        claim = self._create_claim()
        hold = self._book_one(node=node, claim=claim)
        self._lapse_claim(claim)

        result = self._admit(node, self._add_instance(), hold=hold)

        self.assertFalse(result['admitted'])
        self.assertEqual('hold', result['failing_stage'])

    def test_a_lost_take_leaves_no_placement_behind(self):
        # The take runs last, after the node charge and the claim
        # drawdown, so what makes that safe is that a zero rowcount
        # aborts the whole transaction. Nothing may be left charged, or
        # placed, for an instance that was refused.
        node = self._add_node()
        claim = self._create_claim()
        hold = self._book_one(node=node, claim=claim)
        instance = self._add_instance()
        other = self._add_instance()
        self.assertTrue(self._admit(node, other, hold=hold)['admitted'])
        before = self._charge(node)
        claim_before = self._claim_row(claim)

        result = self._admit(node, instance, hold=hold)

        self.assertEqual('hold', result['failing_stage'])
        self.assertEqual(before, self._charge(node))
        claim_after = self._claim_row(claim)
        self.assertEqual(
            (int(claim_before.used_cpus), int(claim_before.used_memory_mb),
             int(claim_before.used_disk_gb)),
            (int(claim_after.used_cpus), int(claim_after.used_memory_mb),
             int(claim_after.used_disk_gb)))
        refs_t = mariadb._get_object_references_table()
        with self.engine.connect() as conn:
            rows = conn.execute(sa.select(refs_t).where(
                refs_t.c.target_uuid == str(instance))).fetchall()
        self.assertEqual([], rows)

    def test_the_claim_is_charged_exactly_as_it_is_for_any_create(self):
        # A hold sits inside the claim's own limits, so the claim's
        # used_* has to rise by the instance's request on a consuming
        # create exactly as it does on an unheld one. The claim side is
        # deliberately blind to holds.
        node = self._add_node()
        claim = self._create_claim()
        hold = self._book_one(node=node, claim=claim, cpus=8,
                              memory_mb=8192, disk_gb=80)
        instance = self._add_instance(cpus=2, memory_mb=2048, disk_gb=20)

        self.assertTrue(self._admit(node, instance, hold=hold)['admitted'])

        row = self._claim_row(claim)
        self.assertEqual((2, 2048, 20), (int(row.used_cpus),
                                         int(row.used_memory_mb),
                                         int(row.used_disk_gb)))

    def test_the_consumable_read_offers_the_best_fit_first(self):
        # The order the create path takes the first row of, against a
        # real server: smallest by memory, then vCPUs, then disk, then
        # oldest, with everything that does not fit left out.
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=1000)
        elsewhere = self._add_node()
        claim = self._create_claim(limit_cpus=100, limit_memory_mb=100000,
                                   limit_disk_gb=1000)
        too_small = self._book_one(node=node, claim=claim, cpus=1,
                                   memory_mb=1024, disk_gb=10)
        biggest = self._book_one(node=node, claim=claim, cpus=16,
                                 memory_mb=16384, disk_gb=160)
        best = self._book_one(node=node, claim=claim, cpus=4,
                              memory_mb=4096, disk_gb=40)
        other_node = self._book_one(node=elsewhere, claim=claim, cpus=4,
                                    memory_mb=4096, disk_gb=40)

        offered = mariadb._direct_get_consumable_claim_holds(
            'ci-1', [str(node)], 2, 2048, 20)

        self.assertEqual([best, biggest], [h['uuid'] for h in offered])
        self.assertNotIn(too_small, [h['uuid'] for h in offered])
        self.assertNotIn(other_node, [h['uuid'] for h in offered])

    def test_the_consumable_read_leaves_out_what_has_been_consumed(self):
        node = self._add_node()
        claim = self._create_claim()
        hold = self._book_one(node=node, claim=claim, cpus=8,
                              memory_mb=8192, disk_gb=80)
        self.assertTrue(self._admit(
            node, self._add_instance(), hold=hold)['admitted'])

        self.assertEqual([], mariadb._direct_get_consumable_claim_holds(
            'ci-1', [str(node)], 2, 2048, 20))

    def test_the_consumable_read_is_namespace_scoped(self):
        node = self._add_node()
        self._create_claim(namespace='ci-1')
        theirs = self._create_claim(namespace='ci-2')
        hold = self._book_one(node=node, claim=theirs)

        self.assertEqual([], mariadb._direct_get_consumable_claim_holds(
            'ci-1', [str(node)], 2, 2048, 20))
        self.assertEqual(
            [hold],
            [h['uuid'] for h in mariadb._direct_get_consumable_claim_holds(
                'ci-2', [str(node)], 2, 2048, 20)])


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class HoldLifecycleLiveTestCase(_LiveHoldFixture):
    """A consumption ending: the instance deleted, or moved to another node.

    The identity is the same one consumption keeps -- a node's used_* +
    held_* does not move -- read in the other direction, and it is only
    visible against real columns. Every case here books a shape strictly
    larger than the instance that consumes it, because the amount which
    moves is the instance's request and the booking's size is the
    plausible wrong answer.
    """

    def setUp(self):
        super().setUp()
        self._prepare_database()
        self._set_cluster()

    def _book_one(self, claim, node, cpus=8, memory_mb=8192, disk_gb=80):
        result = self._book(claim, [
            self._shape(node, cpus=cpus, memory_mb=memory_mb,
                        disk_gb=disk_gb)])
        self.assertTrue(result['booked'],
                        f'{result["error"]} {result["refused_reason"]}')
        return result['holds'][0]['uuid']

    def _consumed(self, node, claim=None):
        """A node carrying one booking of 8/8192/80, consumed by 2/2048/20."""
        claim = claim or self._create_claim()
        hold = self._book_one(claim=claim, node=node)
        instance = self._add_instance()
        result = self._admit(node, instance, hold=hold)
        self.assertTrue(result['admitted'],
                        f'{result["error"]} {result["failing_stage"]}')
        return claim, hold, instance

    # ------------------------------------------------------------------
    # The delete
    # ------------------------------------------------------------------

    def test_used_plus_held_is_unchanged_by_a_delete(self):
        # The identity in the other direction, and the counters
        # individually as well as their sum: an identity that held
        # because nothing moved would be no test at all.
        node = self._add_node()
        _, hold, instance = self._consumed(node)
        self.assertEqual(((2, 2048, 20), (6, 6144, 60)),
                         self._counters(node))
        before = self._charge(node)

        result = self._release_placement(instance, node=node)

        self.assertTrue(result['released'], result['error'])
        self.assertEqual(before, self._charge(node))
        self.assertEqual(((0, 0, 0), (8, 8192, 80)), self._counters(node))

        # And the booking is unconsumed, still itself, and still here.
        row = self._hold_row(hold)
        self.assertIsNone(row.instance_uuid)
        self.assertEqual(str(node), str(row.node_uuid))
        self.assertEqual((8, 8192, 80), (int(row.cpus), int(row.memory_mb),
                                         int(row.disk_gb)))

    def test_the_delete_names_the_booking_it_freed(self):
        node = self._add_node()
        claim, hold, instance = self._consumed(node)

        result = self._release_placement(instance, node=node)

        self.assertEqual(1, len(result['unconsumed_holds']))
        freed = result['unconsumed_holds'][0]
        self.assertEqual(hold, freed['uuid'])
        self.assertEqual(claim, freed['claim_uuid'])
        self.assertEqual(str(node), freed['node_uuid'])
        self.assertEqual('', freed['instance_uuid'])
        self.assertEqual((8, 8192, 80), (freed['cpus'], freed['memory_mb'],
                                         freed['disk_gb']))

    def test_a_second_release_moves_no_counter_and_credits_nothing(self):
        # The instance_location rows are the record of what is charged,
        # so a repeat delete has nothing to give back -- and must not
        # book the booking's room a second time, which no floor could
        # catch because an increment has none.
        node = self._add_node()
        _, hold, instance = self._consumed(node)
        self.assertTrue(self._release_placement(instance, node=node)[
            'released'])
        after_first = self._counters(node)

        result = self._release_placement(instance, node=node)

        self.assertFalse(result['released'])
        self.assertEqual([], result['unconsumed_holds'])
        self.assertEqual(after_first, self._counters(node))
        self.assertEqual(((0, 0, 0), (8, 8192, 80)), self._counters(node))
        self.assertIsNone(self._hold_row(hold).instance_uuid)

    def test_an_unnamed_release_frees_the_booking_too(self):
        # The delete path's other call form: it knows the instance and
        # follows its reference rows to the node.
        node = self._add_node()
        _, hold, instance = self._consumed(node)

        result = self._release_placement(instance)

        self.assertTrue(result['released'], result['error'])
        self.assertEqual(1, len(result['unconsumed_holds']))
        self.assertEqual(((0, 0, 0), (8, 8192, 80)), self._counters(node))
        self.assertIsNone(self._hold_row(hold).instance_uuid)

    def test_an_unheld_instances_delete_credits_no_booking(self):
        # The same node, the same claim, a booking standing on it, and
        # an instance which did not consume it: the delete gives back
        # only what it took, and the booking is untouched.
        node = self._add_node()
        claim = self._create_claim()
        hold = self._book_one(claim=claim, node=node)
        instance = self._add_instance()
        self.assertTrue(self._admit(node, instance)['admitted'])
        self.assertEqual(((2, 2048, 20), (8, 8192, 80)),
                         self._counters(node))

        result = self._release_placement(instance, node=node)

        self.assertTrue(result['released'], result['error'])
        self.assertEqual([], result['unconsumed_holds'])
        self.assertEqual(((0, 0, 0), (8, 8192, 80)), self._counters(node))
        self.assertIsNone(self._hold_row(hold).instance_uuid)

    def test_a_reconcile_pass_agrees_with_the_counters_after_a_delete(self):
        # The counters this transaction moved have to be the ones the
        # reconciler recomputes from the hold rows, or the credit and
        # the fold are two ledgers which only agree until the next pass.
        node = self._add_node()
        self._make_schedulable(node)
        _, _, instance = self._consumed(node)
        self.assertTrue(self._release_placement(instance, node=node)[
            'released'])
        after_delete = self._counters(node)

        self.assertIsNotNone(self._reconcile())

        self.assertEqual(after_delete, self._counters(node))
        self.assertEqual(((0, 0, 0), (8, 8192, 80)), self._counters(node))

    def test_delete_then_recreate_takes_the_same_booking_back(self):
        # The cycle the callers this work serves depend on, end to end:
        # resolve, consume, delete, resolve again, consume again. If the
        # delete released the booking instead of unconsuming it, the
        # second resolve would find nothing and the recreate would be
        # racing every other namespace for the room.
        node = self._add_node(limit_cpus=8, limit_memory_mb=8192,
                              limit_disk_gb=80)
        self._make_schedulable(node)
        claim = self._create_claim(limit_cpus=8, limit_memory_mb=8192,
                                   limit_disk_gb=80)
        _, hold, instance = self._consumed(node, claim=claim)
        after_first = self._counters(node)

        self.assertTrue(self._release_placement(instance, node=node)[
            'released'])

        # The booking is on offer again, to this namespace and for this
        # shape, which is what a create resolves before it picks a node.
        self.assertEqual(
            [hold], [h['uuid'] for h in self._consumable([node])])

        replacement = self._add_instance()
        result = self._admit(node, replacement, hold=hold)

        self.assertTrue(result['admitted'],
                        f'{result["error"]} {result["failing_stage"]}')
        self.assertEqual(after_first, self._counters(node))
        self.assertEqual(str(replacement),
                         str(self._hold_row(hold).instance_uuid))
        # The node is exactly full on every dimension, so nothing but
        # this booking could have admitted that second create.
        self.assertEqual([], self._consumable([node]))

        # And the whole cycle agrees with the fold the reconciler
        # computes from the rows, which is the check that catches a
        # credit this transaction got right and the pass does not.
        self.assertIsNotNone(self._reconcile())
        self.assertEqual(after_first, self._counters(node))

    # ------------------------------------------------------------------
    # The move
    # ------------------------------------------------------------------

    def test_a_move_carries_the_booking_and_charges_neither_node_twice(self):
        node_a = self._add_node()
        node_b = self._add_node()
        _, hold, instance = self._consumed(node_a)

        result = self._admit(node_b, instance, old_node=node_a)

        self.assertTrue(result['admitted'],
                        f'{result["error"]} {result["failing_stage"]}')
        # The whole booking and the whole placement are on the new node
        # and the old one carries nothing at all.
        self.assertEqual(((0, 0, 0), (0, 0, 0)), self._counters(node_a))
        self.assertEqual(((2, 2048, 20), (6, 6144, 60)),
                         self._counters(node_b))
        row = self._hold_row(hold)
        self.assertEqual(str(node_b), str(row.node_uuid))
        # A move does not end a consumption.
        self.assertEqual(str(instance), str(row.instance_uuid))
        self.assertEqual((8, 8192, 80), (int(row.cpus), int(row.memory_mb),
                                         int(row.disk_gb)))

    def test_the_move_names_the_booking_it_carried(self):
        node_a = self._add_node()
        node_b = self._add_node()
        _, hold, instance = self._consumed(node_a)

        result = self._admit(node_b, instance, old_node=node_a)

        self.assertEqual(1, len(result['carried_holds']))
        carried = result['carried_holds'][0]
        self.assertEqual(hold, carried['uuid'])
        self.assertEqual(str(node_b), carried['node_uuid'])
        self.assertEqual(str(instance), carried['instance_uuid'])

    def test_a_move_back_carries_it_back(self):
        # Two moves in opposite directions over one pair of nodes, which
        # is the shape the uuid ordering exists for, and the arithmetic
        # has to be reversible: the second move must leave the pair
        # exactly where the first found it.
        node_a = self._add_node()
        node_b = self._add_node()
        _, hold, instance = self._consumed(node_a)
        before = (self._counters(node_a), self._counters(node_b))

        self.assertTrue(self._admit(
            node_b, instance, old_node=node_a)['admitted'])
        self.assertTrue(self._admit(
            node_a, instance, old_node=node_b)['admitted'])

        self.assertEqual(
            before, (self._counters(node_a), self._counters(node_b)))
        self.assertEqual(str(node_a), str(self._hold_row(hold).node_uuid))

    def test_a_move_of_an_unheld_instance_moves_no_booking(self):
        # A booking standing on the node an unheld instance is leaving
        # must not travel with it: the room is still owed on that node.
        node_a = self._add_node()
        node_b = self._add_node()
        claim = self._create_claim()
        hold = self._book_one(claim=claim, node=node_a)
        instance = self._add_instance()
        self.assertTrue(self._admit(node_a, instance)['admitted'])

        result = self._admit(node_b, instance, old_node=node_a)

        self.assertTrue(result['admitted'],
                        f'{result["error"]} {result["failing_stage"]}')
        self.assertEqual([], result['carried_holds'])
        self.assertEqual(((0, 0, 0), (8, 8192, 80)), self._counters(node_a))
        self.assertEqual(((2, 2048, 20), (0, 0, 0)), self._counters(node_b))
        self.assertEqual(str(node_a), str(self._hold_row(hold).node_uuid))

    def test_a_reconcile_pass_agrees_with_the_counters_after_a_move(self):
        node_a = self._add_node()
        node_b = self._add_node()
        self._make_schedulable(node_a)
        self._make_schedulable(node_b)
        _, _, instance = self._consumed(node_a)
        self.assertTrue(self._admit(
            node_b, instance, old_node=node_a)['admitted'])
        after_move = (self._counters(node_a), self._counters(node_b))

        self.assertIsNotNone(self._reconcile())

        self.assertEqual(
            after_move, (self._counters(node_a), self._counters(node_b)))
        self.assertEqual(((0, 0, 0), (0, 0, 0)), self._counters(node_a))
        self.assertEqual(((2, 2048, 20), (6, 6144, 60)),
                         self._counters(node_b))

    # ------------------------------------------------------------------
    # The move which is also a consumption: a held create whose node
    # fails preflight is redirected onto a candidate which may carry a
    # fitting booking of its own, and the walk resolves it there. Both
    # statements then have something to act on, and only one of them may
    # act: two bookings consumed by one instance leave the pair of nodes
    # charged one request short for the life of the instance, in a state
    # the reconciler's fold agrees with -- so the agreement tests above
    # cannot see it and only the sum can.
    # ------------------------------------------------------------------

    def _two_booked_nodes(self):
        """Two nodes, each carrying an 8/8192/80 booking of one claim.

        The first booking is consumed by a 2/2048/20 instance, as a held
        create leaves it; the second is unconsumed, as the node the
        redirect lands on carries it.
        """
        node_a = self._add_node()
        node_b = self._add_node()
        claim = self._create_claim()
        _, hold_a, instance = self._consumed(node_a, claim=claim)
        hold_b = self._book_one(claim=claim, node=node_b)
        return node_a, node_b, claim, hold_a, hold_b, instance

    def test_a_consuming_move_leaves_exactly_one_booking_consumed(self):
        node_a, node_b, claim, hold_a, hold_b, instance = (
            self._two_booked_nodes())

        result = self._admit(node_b, instance, old_node=node_a, hold=hold_b)

        self.assertTrue(result['admitted'],
                        f'{result["error"]} {result["failing_stage"]}')
        # The take won: the booking on the node arrived at is the one
        # the instance is drawing on, and the one on the node it left
        # went back to its holder where it was booked.
        self.assertEqual(str(instance),
                         str(self._hold_row(hold_b).instance_uuid))
        self.assertIsNone(self._hold_row(hold_a).instance_uuid)
        self.assertEqual(str(node_a), str(self._hold_row(hold_a).node_uuid))
        self.assertEqual(
            [str(instance)],
            [str(row.instance_uuid) for row in self._hold_rows(claim)
             if row.instance_uuid is not None])

    def test_a_consuming_move_moves_no_room_off_the_pair(self):
        # The identity the phase turns on, over the pair rather than one
        # node: both bookings and the instance are inside one claim, so
        # the two nodes' used + held is the same number before and
        # after. Consuming two bookings leaves it one request short.
        node_a, node_b, _, _, hold_b, instance = self._two_booked_nodes()
        before = (self._charge(node_a), self._charge(node_b))

        self.assertTrue(self._admit(
            node_b, instance, old_node=node_a, hold=hold_b)['admitted'])

        self.assertEqual(before, (self._charge(node_a), self._charge(node_b)))
        # And the counters individually, which is what says the room
        # moved the way it was meant to rather than netting out.
        self.assertEqual(((0, 0, 0), (8, 8192, 80)), self._counters(node_a))
        self.assertEqual(((2, 2048, 20), (6, 6144, 60)),
                         self._counters(node_b))

    def test_a_consuming_moves_counters_are_what_the_fold_recomputes(self):
        # The incremental arithmetic against the reconciler's own fold,
        # which is the check that catches a transition both ends of the
        # ledger got wrong in the same way -- and the check the double
        # consumption slipped past, because the fold computes
        # ``size - request`` for each of two rows just as the counters
        # did.
        node_a, node_b, _, _, hold_b, instance = self._two_booked_nodes()
        self._make_schedulable(node_a)
        self._make_schedulable(node_b)

        self.assertTrue(self._admit(
            node_b, instance, old_node=node_a, hold=hold_b)['admitted'])

        for node in (node_a, node_b):
            self.assertEqual(self._reconciler_held(node), self._held(node))
        after = (self._counters(node_a), self._counters(node_b))
        self.assertIsNotNone(self._reconcile())
        self.assertEqual(after, (self._counters(node_a), self._counters(node_b)))

    def test_a_consuming_move_reports_the_booking_it_returned(self):
        node_a, node_b, _, hold_a, hold_b, instance = (
            self._two_booked_nodes())

        result = self._admit(node_b, instance, old_node=node_a, hold=hold_b)

        self.assertEqual([], result['carried_holds'])
        [returned] = result['unconsumed_holds']
        self.assertEqual(hold_a, returned['uuid'])
        self.assertEqual(str(node_a), returned['node_uuid'])
        self.assertEqual('', returned['instance_uuid'])

    def test_the_returned_booking_can_be_consumed_again(self):
        # What returning it rather than carrying it is worth: the
        # booking is still on the node its holder booked it on, and the
        # next create in that namespace can draw on it there.
        node_a, node_b, _, hold_a, hold_b, instance = (
            self._two_booked_nodes())
        self.assertTrue(self._admit(
            node_b, instance, old_node=node_a, hold=hold_b)['admitted'])

        self.assertEqual([hold_a],
                         [h['uuid'] for h in self._consumable([node_a])])
        replacement = self._add_instance()
        result = self._admit(node_a, replacement, hold=hold_a)

        self.assertTrue(result['admitted'],
                        f'{result["error"]} {result["failing_stage"]}')
        self.assertEqual(((2, 2048, 20), (6, 6144, 60)),
                         self._counters(node_a))

    def test_a_delete_after_a_move_frees_the_booking_on_the_new_node(self):
        # The two transactions composed, which is where a disagreement
        # about which node a carried booking stands on would show: the
        # delete credits the node the booking is on now.
        node_a = self._add_node()
        node_b = self._add_node()
        _, hold, instance = self._consumed(node_a)
        self.assertTrue(self._admit(
            node_b, instance, old_node=node_a)['admitted'])

        result = self._release_placement(instance, node=node_b)

        self.assertTrue(result['released'], result['error'])
        self.assertEqual(((0, 0, 0), (0, 0, 0)), self._counters(node_a))
        self.assertEqual(((0, 0, 0), (8, 8192, 80)), self._counters(node_b))
        self.assertIsNone(self._hold_row(hold).instance_uuid)
        self.assertEqual(str(node_b), str(self._hold_row(hold).node_uuid))


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class HoldConsumptionConcurrencyLiveTestCase(_LiveHoldFixture):
    """Several creates racing for one booking against a real MariaDB.

    "Two creates cannot take one hold" is entirely a property of InnoDB
    re-evaluating the take's WHERE against the row as committed by
    whoever held the lock first, so no mock can say anything about it: a
    probe-then-update would pass every unit test in the sibling module
    and hand one booking to every racer. This is the only place the
    guard is visible.
    """

    ENGINE_KWARGS = {'pool_size': CONSUME_THREADS + 8, 'max_overflow': 8,
                     'pool_timeout': 120}

    def setUp(self):
        super().setUp()
        self._prepare_database()
        self._set_cluster()
        self._report_server_regime()

    def _report_server_regime(self):
        with self.engine.connect() as conn:
            version = conn.execute(sa.text('SELECT VERSION()')).scalar()
            try:
                snapshot = conn.execute(sa.text(
                    'SELECT @@innodb_snapshot_isolation')).scalar()
            except sa.exc.OperationalError:
                snapshot = 'absent (server predates it)'
        self._report('server-regime', (
            f'MariaDB {version}, innodb_snapshot_isolation {snapshot}'))

    def _run_concurrently(self, calls):
        """Fire every call at once; return the replies.

        The barrier is load bearing, for the reason the booking race
        gives: without it thread startup staggers the calls enough that
        the first transaction commits before the last begins.
        """
        barrier = threading.Barrier(len(calls))
        outcomes = [None] * len(calls)
        failures = []

        def _worker(index, call):
            try:
                barrier.wait(timeout=120)
                outcomes[index] = call()
            except BaseException as e:
                failures.append(f'{type(e).__name__}: {e}')

        threads = [threading.Thread(target=_worker, args=(index, call))
                   for index, call in enumerate(calls)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=300)

        self.assertEqual([], failures, 'a call raised instead of replying')
        self.assertNotIn(None, outcomes, 'a worker did not complete')
        return outcomes

    def test_concurrent_consumptions_of_one_hold_admit_exactly_one(self):
        # Four creates, one booking, and a node with room for all four
        # of them so no capacity guard can refuse anybody. The take is
        # therefore the only thing that can, and exactly one create may
        # land -- with the node charged once and the hold row naming the
        # winner.
        for round_number in range(CONSUME_ROUNDS):
            node = self._add_node(limit_cpus=1000, limit_memory_mb=1024000,
                                  limit_disk_gb=10000)
            namespace = f'ns-{round_number}'
            claim = self._create_claim(
                namespace=namespace, limit_cpus=1000,
                limit_memory_mb=1024000, limit_disk_gb=10000)
            result = self._book(claim, [
                self._shape(node, cpus=8, memory_mb=8192, disk_gb=80)])
            self.assertTrue(result['booked'], f'round {round_number}')
            hold = result['holds'][0]['uuid']
            instances = [
                self._add_instance(namespace=namespace, cpus=2,
                                   memory_mb=2048, disk_gb=20)
                for _ in range(CONSUME_THREADS)]
            before = self._charge(node)

            replies = self._run_concurrently([
                functools.partial(self._admit, node, instance, hold=hold,
                                  namespace=namespace)
                for instance in instances])

            for reply in replies:
                self.assertTrue(reply['success'],
                                f'round {round_number}: {reply["error"]}')
            admitted = [r for r in replies if r['admitted']]
            self.assertEqual(
                1, len(admitted),
                f'round {round_number}: {len(admitted)} of '
                f'{CONSUME_THREADS} creates took one hold')
            for reply in replies:
                if reply['admitted']:
                    continue
                self.assertEqual('hold', reply['failing_stage'],
                                 f'round {round_number}')

            # One create's worth of room moved, and only one.
            self.assertEqual(before, self._charge(node),
                             f'round {round_number}')
            row = self._node_row(node)
            self.assertEqual((2, 2048, 20),
                             (int(row.used_cpus), int(row.used_memory_mb),
                              int(row.used_disk_gb)),
                             f'round {round_number}')
            self.assertEqual((6, 6144, 60),
                             (int(row.held_cpus), int(row.held_memory_mb),
                              int(row.held_disk_gb)),
                             f'round {round_number}')
            consumer = str(self._hold_row(hold).instance_uuid)
            self.assertIn(consumer, [str(i) for i in instances],
                          f'round {round_number}')

        self._report('consume-race-shape', (
            f'{CONSUME_ROUNDS} rounds x {CONSUME_THREADS} threads, 1 '
            f'admitted and {CONSUME_THREADS - 1} refused per round'))

    def test_a_booking_racing_a_consumption_leaves_the_counters_right(self):
        # The order the take runs in is what keeps these two from
        # deadlocking rather than queueing: a booking takes the capacity
        # row then the hold row, and so does a consumption. Both
        # succeed, and the node's used_* + held_* rises by exactly the
        # new booking.
        node = self._add_node(limit_cpus=1000, limit_memory_mb=1024000,
                              limit_disk_gb=10000)
        claim = self._create_claim(limit_cpus=1000,
                                   limit_memory_mb=1024000,
                                   limit_disk_gb=10000)
        result = self._book(claim, [
            self._shape(node, cpus=8, memory_mb=8192, disk_gb=80)])
        self.assertTrue(result['booked'], result['error'])
        hold = result['holds'][0]['uuid']
        instance = self._add_instance(cpus=2, memory_mb=2048, disk_gb=20)
        before = self._charge(node)

        consumed, booked = self._run_concurrently([
            functools.partial(self._admit, node, instance, hold=hold),
            functools.partial(
                self._book, claim,
                [self._shape(node, cpus=1, memory_mb=1024, disk_gb=10)]),
        ])

        self.assertTrue(consumed['admitted'],
                        f'{consumed["error"]} {consumed["failing_stage"]}')
        self.assertTrue(booked['booked'],
                        f'{booked["error"]} {booked["refused_reason"]}')
        after = self._charge(node)
        self.assertEqual(
            {'cpus': before['cpus'] + 1,
             'memory_mb': before['memory_mb'] + 1024,
             'disk_gb': before['disk_gb'] + 10}, after)


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class HoldConcurrencyLiveTestCase(_LiveHoldFixture):
    """Adversarially concurrent bookings against a real MariaDB.

    The suite above proves each guard binds. This one proves the
    claim-side sum invariant binds *under contention*, which is the only
    property that distinguishes the subquery-inside-the-UPDATE form from
    a SELECT SUM(...) in front of it -- and which no mock can test,
    because the guarantee is entirely a property of InnoDB
    re-evaluating a guarded UPDATE's WHERE against the rows as committed
    by whoever held the lock first.

    It is also the only place an ER_CHECKREAD regression in the booking
    transaction is visible, so it reports the server regime it ran
    under. CI's live lane runs it against Debian 13's MariaDB, where
    innodb_snapshot_isolation is ON.
    """

    ENGINE_KWARGS = {'pool_size': RACE_THREADS + 8, 'max_overflow': 8,
                     'pool_timeout': 120}

    def setUp(self):
        super().setUp()
        self._prepare_database()
        self._set_cluster()
        self._report_server_regime()

    def _report_server_regime(self):
        with self.engine.connect() as conn:
            version = conn.execute(sa.text('SELECT VERSION()')).scalar()
            collation = conn.execute(sa.text(
                'SELECT @@collation_database')).scalar()
            try:
                snapshot = conn.execute(sa.text(
                    'SELECT @@innodb_snapshot_isolation')).scalar()
            except sa.exc.OperationalError:
                snapshot = 'absent (server predates it)'
        self._report('server-regime', (
            f'MariaDB {version}, collation {collation}, '
            f'innodb_snapshot_isolation {snapshot}'))

    def _run_concurrently(self, calls):
        """Fire every call at once; return the replies.

        The barrier is load bearing: without it thread startup staggers
        the calls enough that the first transaction commits before the
        last begins, and the race never happens.
        """
        barrier = threading.Barrier(len(calls))
        outcomes = [None] * len(calls)
        failures = []

        def _worker(index, call):
            try:
                barrier.wait(timeout=120)
                outcomes[index] = call()
            except BaseException as e:
                failures.append(f'{type(e).__name__}: {e}')

        threads = [threading.Thread(target=_worker, args=(index, call))
                   for index, call in enumerate(calls)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=300)

        self.assertEqual([], failures, 'a call raised instead of replying')
        self.assertNotIn(None, outcomes, 'a worker did not complete')
        return outcomes

    def test_concurrent_bookings_cannot_both_pass_the_sum_invariant(self):
        # Eight holders, each booking the claim's whole cpu allowance
        # onto a node with room for all eight of them. The node guard
        # therefore refuses nobody, so the claim-side sum is the only
        # thing that can, and exactly one booking may land.
        for round_number in range(RACE_ROUNDS):
            node = self._add_node(limit_cpus=1000, limit_memory_mb=1024000,
                                  limit_disk_gb=10000)
            claim = self._create_claim(
                namespace=f'ns-{round_number}', limit_cpus=8,
                limit_memory_mb=1024000, limit_disk_gb=10000)

            replies = self._run_concurrently([
                functools.partial(
                    self._book, claim,
                    [self._shape(node, cpus=8, memory_mb=1, disk_gb=1)])
                for _ in range(RACE_THREADS)])

            for reply in replies:
                self.assertTrue(reply['success'],
                                f'round {round_number}: {reply["error"]}')
            booked = [r for r in replies if r['booked']]
            self.assertEqual(
                1, len(booked),
                f'round {round_number}: {len(booked)} of {RACE_THREADS} '
                f'bookings took one claim\'s worth of room')
            for reply in replies:
                if reply['booked']:
                    continue
                self.assertEqual('claim_capacity', reply['refused_reason'],
                                 f'round {round_number}')

            rows = self._hold_rows(claim)
            self.assertEqual(1, len(rows), f'round {round_number}')
            self.assertEqual(8, sum(row.cpus for row in rows),
                             f'round {round_number}')
            self.assertEqual(8, self._node_row(node).held_cpus,
                             f'round {round_number}')

        self._report('hold-race-shape', (
            f'{RACE_ROUNDS} rounds x {RACE_THREADS} threads, 1 booked '
            f'and {RACE_THREADS - 1} refused per round'))

    def test_a_burst_of_bookings_fills_a_claim_exactly(self):
        # The same invariant at the boundary rather than all or nothing:
        # eight holders each asking for one cpu of a five cpu claim fill
        # it exactly and no further, whichever order they commit in.
        node = self._add_node(limit_cpus=1000, limit_memory_mb=1024000,
                              limit_disk_gb=10000)
        claim = self._create_claim(limit_cpus=5, limit_memory_mb=1024000,
                                   limit_disk_gb=10000)

        replies = self._run_concurrently([
            functools.partial(
                self._book, claim,
                [self._shape(node, cpus=1, memory_mb=1, disk_gb=1)])
            for _ in range(RACE_THREADS)])

        for reply in replies:
            self.assertTrue(reply['success'], reply['error'])
        booked = [r for r in replies if r['booked']]
        self.assertEqual(5, len(booked))
        rows = self._hold_rows(claim)
        self.assertEqual(5, len(rows))
        self.assertEqual(5, sum(row.cpus for row in rows))
        self.assertEqual(5, self._node_row(node).held_cpus)
        self._report('hold-burst-shape', (
            f'{RACE_THREADS} concurrent one-cpu bookings of a five cpu '
            f'claim: {len(booked)} booked, sum exactly at the limit'))

    def test_concurrent_bookings_of_one_node_cannot_overfill_it(self):
        # The node side of the same question, with the claim deliberately
        # too large to be what refuses: eight holders in eight namespaces
        # each booking four of a node's sixteen cpus, so exactly four of
        # them fit.
        node = self._add_node(limit_cpus=16, limit_memory_mb=1024000,
                              limit_disk_gb=10000)
        claims = [self._create_claim(
            namespace=f'ns-{index}', limit_cpus=1000,
            limit_memory_mb=1024000, limit_disk_gb=10000)
            for index in range(RACE_THREADS)]

        replies = self._run_concurrently([
            functools.partial(
                self._book, claim,
                [self._shape(node, cpus=4, memory_mb=1, disk_gb=1)])
            for claim in claims])

        for reply in replies:
            self.assertTrue(reply['success'], reply['error'])
        booked = [r for r in replies if r['booked']]
        self.assertEqual(4, len(booked))
        for reply in replies:
            if not reply['booked']:
                self.assertEqual('node_capacity', reply['refused_reason'])
        row = self._node_row(node)
        self.assertEqual(16, row.held_cpus)
        self.assertLessEqual(row.used_cpus + row.held_cpus, row.limit_cpus)
        self.assertEqual(4, len(self._hold_rows()))
        self._report('hold-node-race-shape', (
            f'{RACE_THREADS} concurrent four-cpu bookings of a sixteen cpu '
            f'node: {len(booked)} booked, held exactly at the limit'))

    def test_concurrent_bookings_of_separate_claims_all_land(self):
        # The hold rows are written last and are the only place two
        # bookings of different claims meet, through the index on
        # claim_uuid. Whatever contention that creates has to resolve by
        # queueing or by whole-transaction retry rather than by failing,
        # so every one of these must land.
        node = self._add_node(limit_cpus=1000, limit_memory_mb=1024000,
                              limit_disk_gb=10000)
        claims = [self._create_claim(
            namespace=f'ns-{index}', limit_cpus=100,
            limit_memory_mb=1024000, limit_disk_gb=10000)
            for index in range(RACE_THREADS)]

        replies = self._run_concurrently([
            functools.partial(
                self._book, claim,
                [self._shape(node, cpus=2, memory_mb=1, disk_gb=1)])
            for claim in claims])

        for reply in replies:
            self.assertTrue(reply['success'], reply['error'])
            self.assertTrue(reply['booked'], reply['refused_reason'])
        self.assertEqual(RACE_THREADS, len(self._hold_rows()))
        self.assertEqual(2 * RACE_THREADS, self._node_row(node).held_cpus)
        self._report('hold-cross-claim-race', (
            f'{RACE_THREADS} concurrent bookings of separate claims: all '
            f'landed, node held equals the sum of the rows'))


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class HoldReleaseLiveTestCase(_LiveHoldFixture):
    """The three things that end a hold, against a real MariaDB.

    A hold ends when its claim is deleted, when the expiry sweep lapses
    the claim, or when a shrink leaves the claim's limits under the sum
    of its bookings. It deliberately does *not* end when an instance is
    deleted -- that is a later phase, and callers which delete and
    recreate under one claim depend on the booking surviving.

    What the mocked suite cannot say is whether the guards bind and
    whether the counters actually come back: a floored decrement, a
    DELETE scoped to one claim, and an expiry sweep that has to find the
    holds of a claim it lapsed in the same transaction are all
    statements whose behaviour is the database's rather than ours.
    """

    def setUp(self):
        super().setUp()
        self._prepare_database()
        self._set_cluster()

    # ------------------------------------------------------------------
    # Releasing on request
    # ------------------------------------------------------------------

    def test_a_named_release_credits_the_node_and_deletes_the_row(self):
        node = self._add_node()
        claim = self._create_claim()
        booked = self._book(claim, [
            self._shape(node, cpus=4, memory_mb=4096, disk_gb=40)])
        self.assertTrue(booked['booked'], booked['error'])

        result = self._release(claim, [booked['holds'][0]['uuid']])

        self.assertTrue(result['success'], result['error'])
        self.assertEqual([booked['holds'][0]['uuid']],
                         [hold['uuid'] for hold in result['released']])
        self.assertFalse(result['clamped'])
        self.assertEqual(0, self._node_row(node).held_cpus)
        self.assertEqual(0, self._node_row(node).held_memory_mb)
        self.assertEqual(0, self._node_row(node).held_disk_gb)
        self.assertEqual([], self._hold_rows(claim))

    def test_one_of_two_holds_leaves_the_other_booked(self):
        node = self._add_node()
        claim = self._create_claim()
        booked = self._book(claim, [
            self._shape(node, cpus=4, memory_mb=4096, disk_gb=40),
            self._shape(node, cpus=2, memory_mb=2048, disk_gb=20)])

        self._release(claim, [booked['holds'][1]['uuid']])

        self.assertEqual(4, self._node_row(node).held_cpus)
        self.assertEqual(4096, self._node_row(node).held_memory_mb)
        rows = self._hold_rows(claim)
        self.assertEqual(1, len(rows))
        self.assertEqual(booked['holds'][0]['uuid'], str(rows[0].uuid))

    def test_releasing_everything_takes_every_hold_on_two_nodes(self):
        node_a = self._add_node()
        node_b = self._add_node()
        claim = self._create_claim()
        self._book(claim, [
            self._shape(node_a, cpus=4, memory_mb=4096, disk_gb=40),
            self._shape(node_b, cpus=2, memory_mb=2048, disk_gb=20)])

        result = self._release(claim, all_holds=True)

        self.assertEqual(2, len(result['released']))
        self.assertEqual(0, self._node_row(node_a).held_cpus)
        self.assertEqual(0, self._node_row(node_b).held_cpus)
        self.assertEqual([], self._hold_rows(claim))

    def test_a_repeat_release_is_a_no_op_rather_than_a_second_credit(self):
        node = self._add_node(held_cpus=0)
        claim = self._create_claim()
        booked = self._book(claim, [self._shape(node, cpus=4)])
        hold = booked['holds'][0]['uuid']

        self.assertEqual(1, len(self._release(claim, [hold])['released']))
        again = self._release(claim, [hold])

        self.assertTrue(again['success'], again['error'])
        self.assertEqual([], again['released'])
        self.assertEqual(0, self._node_row(node).held_cpus)

    def test_another_claims_hold_cannot_be_released_through_this_one(self):
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=1000)
        mine = self._create_claim(namespace='ci-1')
        theirs = self._create_claim(namespace='ci-2')
        booked = self._book(theirs, [self._shape(node, cpus=4)])

        result = self._release(mine, [booked['holds'][0]['uuid']])

        self.assertTrue(result['success'], result['error'])
        self.assertEqual([], result['released'])
        self.assertEqual(1, len(self._hold_rows(theirs)))
        self.assertEqual(4, self._node_row(node).held_cpus)

    def test_an_empty_request_without_the_flag_is_refused(self):
        claim = self._create_claim()
        self.assertRaises(ValueError, self._release, claim)

    def test_a_release_cannot_drive_a_counter_negative(self):
        # The reconciler recomputes held_* from the hold rows, so a
        # release can find the counter already lower than the room it is
        # giving back. A negative counter would hand out capacity that
        # does not exist.
        node = self._add_node()
        claim = self._create_claim()
        booked = self._book(claim, [self._shape(node, cpus=4,
                                                memory_mb=4096, disk_gb=40)])
        capacity = mariadb._get_scheduler_node_capacity_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(capacity).where(
                capacity.c.node_uuid == node).values(
                    held_cpus=1, held_memory_mb=1024, held_disk_gb=10))
            conn.commit()

        result = self._release(claim, [booked['holds'][0]['uuid']])

        self.assertTrue(result['success'], result['error'])
        self.assertTrue(result['clamped'])
        self.assertEqual('%s:held' % node, result['clamps'][0]['counter'])
        self.assertEqual(3, result['clamps'][0]['shortfall_cpus'])
        row = self._node_row(node)
        self.assertEqual(0, row.held_cpus)
        self.assertEqual(0, row.held_memory_mb)
        self.assertEqual(0, row.held_disk_gb)

    def test_released_room_can_be_booked_again(self):
        # The point of the whole exercise: the claim and the node both
        # have the room back, not just the row gone.
        node = self._add_node(limit_cpus=8, limit_memory_mb=100000,
                              limit_disk_gb=1000)
        claim = self._create_claim(limit_cpus=8, limit_memory_mb=100000,
                                   limit_disk_gb=1000)
        booked = self._book(claim, [self._shape(node, cpus=8, memory_mb=1,
                                                disk_gb=1)])
        refused = self._book(claim, [self._shape(node, cpus=8, memory_mb=1,
                                                 disk_gb=1)])
        self.assertFalse(refused['booked'])

        self._release(claim, [booked['holds'][0]['uuid']])

        again = self._book(claim, [self._shape(node, cpus=8, memory_mb=1,
                                               disk_gb=1)])
        self.assertTrue(again['booked'], again['refused_reason'])

    def test_a_displaced_hold_is_released_without_a_node_to_credit(self):
        node = self._add_node()
        claim = self._create_claim()
        booked = self._book(claim, [self._shape(node, cpus=4)])
        holds = mariadb._get_namespace_claim_holds_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(holds).where(
                holds.c.uuid == UUID(booked['holds'][0]['uuid'])).values(
                    node_uuid=None))
            conn.commit()

        result = self._release(claim, all_holds=True)

        self.assertEqual(1, len(result['released']))
        self.assertEqual('', result['released'][0]['node_uuid'])
        self.assertEqual([], self._hold_rows(claim))
        # The counter was not credited, because this hold was not
        # charged to that node any more. The reconciler owns the
        # discrepancy, and correcting it here would credit a node twice
        # for one booking.
        self.assertEqual(4, self._node_row(node).held_cpus)

    # ------------------------------------------------------------------
    # Releasing because the claim went away
    # ------------------------------------------------------------------

    def test_deleting_a_claim_releases_its_holds(self):
        node_a = self._add_node()
        node_b = self._add_node()
        claim = self._create_claim()
        self._book(claim, [self._shape(node_a, cpus=4, memory_mb=4096,
                                       disk_gb=40),
                           self._shape(node_b, cpus=2, memory_mb=2048,
                                       disk_gb=20)])

        result = mariadb._direct_delete_namespace_claim(claim)

        self.assertTrue(result['deleted'], result['error'])
        self.assertEqual(2, len(result['released_holds']))
        self.assertEqual(0, self._node_row(node_a).held_cpus)
        self.assertEqual(0, self._node_row(node_b).held_cpus)
        self.assertEqual([], self._hold_rows(claim))

    def test_deleting_a_claim_with_no_holds_still_works(self):
        claim = self._create_claim()
        result = mariadb._direct_delete_namespace_claim(claim)
        self.assertTrue(result['deleted'], result['error'])
        self.assertEqual([], result['released_holds'])

    def test_an_expired_claims_holds_go_when_the_claim_does(self):
        node = self._add_node()
        claim = self._create_claim()
        self._book(claim, [self._shape(node, cpus=4)])
        claims = mariadb._get_namespace_claims_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(claims).where(
                claims.c.uuid == UUID(claim)).values(state='expired'))
            conn.commit()

        result = mariadb._direct_delete_namespace_claim(claim)

        self.assertTrue(result['deleted'], result['error'])
        self.assertEqual(1, len(result['released_holds']))
        self.assertEqual(0, self._node_row(node).held_cpus)

    # ------------------------------------------------------------------
    # Releasing because the claim lapsed
    # ------------------------------------------------------------------

    def test_the_expiry_sweep_releases_a_lapsed_claims_holds(self):
        # An expired claim's limits are not in claimed_* -- the rebuild
        # in this same pass sums active claims only -- so there is no
        # aggregate left for a booking to sit inside and release is the
        # only honest outcome.
        node = self._add_node()
        self._make_schedulable(node)
        claim = self._create_claim()
        self._book(claim, [self._shape(node, cpus=4, memory_mb=4096,
                                       disk_gb=40)])
        self._lapse_claim(claim)

        result = self._reconcile()

        self.assertIsNotNone(result)
        self.assertEqual(1, result['claims_expired'])
        self.assertEqual([], self._hold_rows(claim))
        row = self._node_row(node)
        self.assertEqual(0, row.held_cpus)
        self.assertEqual(0, row.held_memory_mb)
        self.assertEqual(0, row.held_disk_gb)
        self.assertEqual('expired', self._claim_row(claim).state)

    def test_an_active_claims_holds_survive_a_pass(self):
        node = self._add_node()
        self._make_schedulable(node)
        claim = self._create_claim()
        self._book(claim, [self._shape(node, cpus=4)])

        self.assertIsNotNone(self._reconcile())

        self.assertEqual(1, len(self._hold_rows(claim)))
        self.assertEqual(4, self._node_row(node).held_cpus)

    def test_a_second_pass_finds_nothing_left_to_release(self):
        node = self._add_node()
        self._make_schedulable(node)
        claim = self._create_claim()
        self._book(claim, [self._shape(node, cpus=4)])
        self._lapse_claim(claim)

        self._reconcile()
        self.assertIsNotNone(self._reconcile())

        self.assertEqual([], self._hold_rows(claim))
        self.assertEqual(0, self._node_row(node).held_cpus)

    # ------------------------------------------------------------------
    # Releasing because the claim shrank
    # ------------------------------------------------------------------

    def test_a_shrink_releases_the_most_recently_booked_hold_first(self):
        # Two bookings back to back, microseconds apart, which the
        # DATETIME(6) created_at can tell apart. This is the case the
        # precision exists for: at whole seconds these two would tie and
        # the release order would be the uuid tie-break instead.
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=10000)
        claim = self._create_claim(limit_cpus=8, limit_memory_mb=100000,
                                   limit_disk_gb=10000)
        first = self._book(claim, [self._shape(node, cpus=4, memory_mb=1,
                                               disk_gb=1)])
        second = self._book(claim, [self._shape(node, cpus=4, memory_mb=1,
                                                disk_gb=1)])
        self.assertTrue(second['booked'], second['refused_reason'])
        # Not a tie, and not ordered by uuid either: whichever way the
        # uuids fall, the later booking has the later timestamp.
        self.assertLess(first['holds'][0]['created_at'],
                        second['holds'][0]['created_at'])

        result = self._shrink(claim, cpus=4)

        self.assertTrue(result['updated'], result['refused_reason'])
        self.assertEqual([second['holds'][0]['uuid']],
                         [hold['uuid'] for hold in result['released_holds']])
        self.assertEqual([first['holds'][0]['uuid']],
                         [str(row.uuid) for row in self._hold_rows(claim)])
        self.assertEqual(4, self._node_row(node).held_cpus)
        self.assertEqual(4, self._claim_row(claim).limit_cpus)

    def test_the_hold_timestamps_really_carry_microseconds(self):
        # Both halves of the precision, against the server rather than
        # against rendered SQL: the column keeps a fraction, and the
        # statement writes one. A plain NOW() into a DATETIME(6) column
        # stores .000000, so a column type changed on its own would
        # leave this reading zero and the ordering rule quietly back at
        # second resolution.
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=10000)
        claim = self._create_claim(limit_cpus=100,
                                   limit_memory_mb=100000,
                                   limit_disk_gb=10000)
        self._book(claim, [self._shape(node, cpus=1, memory_mb=1,
                                       disk_gb=1)])

        [row] = self._hold_rows(claim)
        self.assertNotEqual(0, row.created_at.microsecond)
        self.assertNotEqual(0, row.updated_at.microsecond)

        table = mariadb._get_namespace_claim_holds_table()
        with self.engine.connect() as conn:
            for column in ('created_at', 'updated_at'):
                declared = conn.execute(sa.text(
                    'SELECT column_type FROM information_schema.columns '
                    'WHERE table_schema = DATABASE() '
                    'AND table_name = :t AND column_name = :c'),
                    {'t': table.name, 'c': column}).scalar()
                self.assertEqual('datetime(6)', declared, column)

    def test_a_shrink_stops_as_soon_as_the_claim_fits(self):
        # Four holds, half the limit to give back, and so exactly two
        # released. They are booked in one call and so share a
        # timestamp by construction, which makes which two go
        # unspecified -- correctly so: a shrink gives back the least it
        # can, and when bookings are simultaneous there is no "most
        # recent" among them to prefer.
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=10000)
        claim = self._create_claim(limit_cpus=8, limit_memory_mb=100000,
                                   limit_disk_gb=10000)
        for _ in range(4):
            booked = self._book(claim, [self._shape(node, cpus=2,
                                                    memory_mb=1, disk_gb=1)])
            self.assertTrue(booked['booked'], booked['refused_reason'])

        result = self._shrink(claim, cpus=4)

        self.assertTrue(result['updated'], result['refused_reason'])
        self.assertEqual(2, len(result['released_holds']))
        rows = self._hold_rows(claim)
        self.assertEqual(2, len(rows))
        self.assertEqual(4, sum(row.cpus for row in rows))
        self.assertEqual(4, self._node_row(node).held_cpus)
        self.assertEqual(4, self._claim_row(claim).limit_cpus)

    def test_a_shrink_the_holds_fit_inside_changes_no_hold(self):
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=10000)
        claim = self._create_claim(limit_cpus=16, limit_memory_mb=100000,
                                   limit_disk_gb=10000)
        self._book(claim, [self._shape(node, cpus=4, memory_mb=1,
                                       disk_gb=1)])

        result = self._shrink(claim, cpus=8)

        self.assertTrue(result['updated'], result['refused_reason'])
        self.assertEqual([], result['released_holds'])
        self.assertEqual(1, len(self._hold_rows(claim)))
        self.assertEqual(4, self._node_row(node).held_cpus)

    def test_a_shrink_to_nothing_releases_every_hold(self):
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=10000)
        claim = self._create_claim(limit_cpus=8, limit_memory_mb=100000,
                                   limit_disk_gb=10000)
        self._book(claim, [self._shape(node, cpus=4, memory_mb=1, disk_gb=1),
                           self._shape(node, cpus=4, memory_mb=1,
                                       disk_gb=1)])

        result = self._shrink(claim, cpus=0)

        self.assertTrue(result['updated'], result['refused_reason'])
        self.assertEqual(2, len(result['released_holds']))
        self.assertEqual([], self._hold_rows(claim))
        self.assertEqual(0, self._node_row(node).held_cpus)

    def test_the_shrink_floor_is_still_used_and_not_used_plus_held(self):
        # Raising the floor to used + held was rejected twice in the
        # design: it would make giving capacity back harder than taking
        # it, because an operator would have to find and release every
        # booking first. So a shrink below used_* is still refused, and
        # a shrink that only crosses the holds is not.
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=10000)
        claim = self._create_claim(limit_cpus=16, limit_memory_mb=100000,
                                   limit_disk_gb=10000)
        self._book(claim, [self._shape(node, cpus=8, memory_mb=1,
                                       disk_gb=1)])
        self._set_claim_used(claim, cpus=6)

        under_usage = self._shrink(claim, cpus=4)
        self.assertFalse(under_usage['updated'])
        self.assertEqual('below_usage', under_usage['refused_reason'])
        self.assertEqual([], under_usage['released_holds'])
        self.assertEqual(1, len(self._hold_rows(claim)))
        self.assertEqual(16, self._claim_row(claim).limit_cpus)

        over_usage = self._shrink(claim, cpus=6)
        self.assertTrue(over_usage['updated'], over_usage['refused_reason'])
        self.assertEqual(1, len(over_usage['released_holds']))
        self.assertEqual([], self._hold_rows(claim))
        self.assertEqual(0, self._node_row(node).held_cpus)

    def test_a_shrink_of_one_dimension_leaves_the_others_alone(self):
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=10000)
        claim = self._create_claim(limit_cpus=8, limit_memory_mb=8192,
                                   limit_disk_gb=80)
        self._book(claim, [self._shape(node, cpus=2, memory_mb=8192,
                                       disk_gb=80)])

        result = self._shrink(claim, cpus=1)

        self.assertTrue(result['updated'], result['refused_reason'])
        self.assertEqual(1, len(result['released_holds']))
        row = self._claim_row(claim)
        self.assertEqual(1, row.limit_cpus)
        self.assertEqual(8192, row.limit_memory_mb)
        self.assertEqual(80, row.limit_disk_gb)

    def test_a_grow_releases_nothing(self):
        node = self._add_node(limit_cpus=100, limit_memory_mb=100000,
                              limit_disk_gb=10000)
        claim = self._create_claim(limit_cpus=8, limit_memory_mb=100000,
                                   limit_disk_gb=10000)
        self._book(claim, [self._shape(node, cpus=8, memory_mb=1,
                                       disk_gb=1)])

        result = self._shrink(claim, cpus=16)

        self.assertTrue(result['updated'], result['refused_reason'])
        self.assertEqual([], result['released_holds'])
        self.assertEqual(1, len(self._hold_rows(claim)))


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class ConsumedHoldReleaseLiveTestCase(_LiveHoldFixture):
    """Ending a booking an instance is drawing on.

    Only part of a consumed booking is in its node's ``held_*``: the
    consuming instance's own request moved into ``used_*`` when it was
    admitted, and nothing puts it back while that instance is still
    there. So every path that ends such a booking has to give the node
    back what is left of it rather than its whole size -- and what the
    result is measured against here is not a number this file believes
    but the reconciler's own fold, which is what the counter is
    restated from on the next pass. Agreeing with it is the invariant;
    any particular figure is just today's arithmetic.

    **Every case books a second, unconsumed shape on the same node**,
    and that is load bearing rather than decoration. Without it a
    credit of the whole size lands on a counter it would drive below
    zero, the floor catches it, and the wrong answer and the right one
    are both zero -- which is why the single-booking tests in this
    module all passed while the arithmetic was wrong.
    """

    def setUp(self):
        super().setUp()
        self._prepare_database()
        self._set_cluster()

    def _consume(self, node, hold, cpus=2, memory_mb=2048, disk_gb=20):
        """Place a new instance of this shape on the node, taking a hold."""
        instance = self._add_instance(cpus=cpus, memory_mb=memory_mb,
                                      disk_gb=disk_gb)
        admitted = self._admit(node, instance, hold=hold, cpus=cpus,
                               memory_mb=memory_mb, disk_gb=disk_gb)
        self.assertTrue(admitted['admitted'], admitted['failing_stage'])
        return instance

    def _one_claim_pair(self, node):
        """An older unconsumed booking and a newer consumed one, one claim.

        4/4096/40 booked first and left alone, then 8/8192/80 booked and
        consumed by a 2/2048/20 instance. The booking is strictly larger
        than its instance on every dimension, so its residue is non-zero
        everywhere and a credit of the size is visibly not a credit of
        the residue. Returns ``(claim, consumed hold uuid)``.
        """
        claim = self._create_claim()
        self._book(claim, [self._shape(node, 4, 4096, 40)])
        booked = self._book(claim, [self._shape(node, 8, 8192, 80)])
        self.assertTrue(booked['booked'], booked['error'])
        hold = booked['holds'][0]['uuid']
        self._consume(node, hold)
        self.assertEqual(((2, 2048, 20), (10, 10240, 100)),
                         self._counters(node))
        return claim, hold

    def _two_claim_pair(self, node):
        """A consumed booking on one claim, an unconsumed one on another.

        The shape the paths that end *every* hold of a claim need: the
        surviving booking has to belong to a claim that is still active,
        or there is nothing left on the node for an over-credit to be
        visible in. Returns ``(claim, consumed hold uuid)``.
        """
        other = self._create_claim(namespace='ci-2')
        self._book(other, [self._shape(node, 4, 4096, 40)])
        claim = self._create_claim()
        booked = self._book(claim, [self._shape(node, 8, 8192, 80)])
        self.assertTrue(booked['booked'], booked['error'])
        hold = booked['holds'][0]['uuid']
        self._consume(node, hold)
        self.assertEqual(((2, 2048, 20), (10, 10240, 100)),
                         self._counters(node))
        return claim, hold

    def test_a_shrink_leaves_the_node_what_the_fold_recomputes(self):
        # The case the defect was found in. Shrinking the claim to four
        # vCPUs releases the consumed booking and leaves the older one,
        # so what the node should still hold is that booking alone.
        node = self._add_node()
        claim, hold = self._one_claim_pair(node)

        result = self._shrink(claim, cpus=4)

        self.assertTrue(result['updated'], result['error'])
        self.assertEqual([hold],
                         [row['uuid'] for row in result['released_holds']])
        self.assertEqual(self._reconciler_held(node), self._held(node))
        self.assertEqual((4, 4096, 40), self._held(node))

    def test_a_pass_after_that_shrink_moves_nothing(self):
        # The other direction on the same invariant: if the writer and
        # the fold agree, a pass is a no-op for this counter. A writer
        # which over-credited would be corrected here instead, which is
        # the window a node can over-admit in.
        node = self._add_node()
        claim, _ = self._one_claim_pair(node)
        self._make_schedulable(node)
        self.assertTrue(self._shrink(claim, cpus=4)['updated'])
        before = self._counters(node)

        self.assertIsNotNone(self._reconcile())

        self.assertEqual(before, self._counters(node))

    def test_a_claim_delete_leaves_the_node_what_the_fold_recomputes(self):
        node = self._add_node()
        claim, hold = self._two_claim_pair(node)

        result = mariadb._direct_delete_namespace_claim(claim)

        self.assertTrue(result['deleted'], result['error'])
        self.assertEqual([hold],
                         [row['uuid'] for row in result['released_holds']])
        self.assertFalse(result['clamped'])
        self.assertEqual(self._reconciler_held(node), self._held(node))
        self.assertEqual((4, 4096, 40), self._held(node))

    def test_a_named_release_leaves_the_node_what_the_fold_recomputes(self):
        # Nothing above the database tier refuses to release a consumed
        # booking -- the REST route hands the uuid straight down -- so
        # this path is in scope exactly like the other three. It is also
        # the one whose reply carries the clamps, which the old
        # arithmetic reported here for a credit that was simply too
        # large.
        node = self._add_node()
        claim, hold = self._two_claim_pair(node)

        result = self._release(claim, [hold])

        self.assertTrue(result['success'], result['error'])
        self.assertEqual([hold], [row['uuid'] for row in result['released']])
        self.assertFalse(result['clamped'])
        self.assertEqual([], result['clamps'])
        self.assertEqual(self._reconciler_held(node), self._held(node))
        self.assertEqual((4, 4096, 40), self._held(node))

    def test_the_instance_keeps_its_room_after_its_booking_is_released(self):
        # Releasing the booking takes back only what the booking still
        # held: the instance is still placed, still charged to used_*,
        # and the node's total commitment therefore falls by exactly
        # the residue.
        node = self._add_node()
        claim, hold = self._two_claim_pair(node)
        before = self._charge(node)

        self.assertTrue(self._release(claim, [hold])['success'])

        after = self._charge(node)
        self.assertEqual((2, 2048, 20), self._counters(node)[0])
        self.assertEqual({'cpus': 6, 'memory_mb': 6144, 'disk_gb': 60},
                         {dimension: before[dimension] - after[dimension]
                          for dimension in before})

    def test_the_expiry_sweep_leaves_the_counters_the_fold_recomputes(self):
        # This path is self-correcting and the test says so rather than
        # claiming more than it proves: the sweep runs inside a pass
        # which restates held_* from the fold a few statements later, in
        # the same transaction, so no credit it could make is visible
        # afterwards. What is asserted is the whole pass's answer, with
        # the lapsed claim's consumed booking in it. The amount the
        # sweep's own statement carries is asserted in the mocked
        # reconciler suite, which is the only place it can be seen.
        node = self._add_node()
        self._make_schedulable(node)
        claim, _ = self._two_claim_pair(node)
        self._lapse_claim(claim)

        result = self._reconcile()

        self.assertIsNotNone(result)
        self.assertEqual(1, result['claims_expired'])
        self.assertEqual([], self._hold_rows(claim))
        self.assertEqual(self._reconciler_held(node), self._held(node))
        self.assertEqual((4, 4096, 40), self._held(node))

    def test_an_instance_grown_past_its_booking_is_credited_nothing(self):
        # The per-hold clamp the fold has, on the writer's side. The
        # instance now draws more than was ever booked for it, so the
        # booking holds nothing and ending it credits nothing -- rather
        # than cancelling out the other claim's genuine room, which a
        # negative would.
        node = self._add_node()
        claim, hold = self._two_claim_pair(node)
        self._set_instance_allocation(
            self._hold_row(hold).instance_uuid, 12, 12288, 120)
        before = self._held(node)

        result = self._release(claim, [hold])

        self.assertTrue(result['success'], result['error'])
        self.assertFalse(result['clamped'])
        self.assertEqual([], result['clamps'])
        self.assertEqual(before, self._held(node))
        self.assertEqual([], self._hold_rows(claim))

    def test_a_consumed_bookings_whole_size_still_binds_its_claim(self):
        # The claim side is deliberately untouched by any of this. A
        # booking is room inside its claim's limits for its whole life,
        # consumed or not, so which bookings a shrink has to give back
        # is decided from their sizes: a shrink to six vCPUs would have
        # left this booking's residue of six alone, and does not.
        node = self._add_node()
        claim = self._create_claim()
        booked = self._book(claim, [self._shape(node, 8, 8192, 80)])
        hold = booked['holds'][0]['uuid']
        self._consume(node, hold)

        result = self._shrink(claim, cpus=6)

        self.assertTrue(result['updated'], result['error'])
        self.assertEqual([hold],
                         [row['uuid'] for row in result['released_holds']])


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class DeletedConsumerHeldFoldLiveTestCase(_LiveHoldFixture):
    """The held fold across a consuming instance's delete backlog.

    Issue 5390. A consumed booking's residue is its size less the
    consuming instance's request, and ``used_*`` carries the other half
    -- so the two halves of ``used + held`` are only consistent while
    both folds agree about which instances count. The usage fold stops
    counting an instance the moment its state reads ``deleted``; the
    held fold has to stop netting it out at the same moment, or the node
    under-charges the booking for as long as the delete backlog holds
    the row, and another namespace can be admitted into room this claim
    is still owed.

    **This can only be asserted against a real server.** The filter
    joins ``object_states`` on a uuid reassembled into the dashed form
    that table stores, and a join across the two forms matches nothing
    -- which reads here as "the instance is not deleted" and leaves the
    residue exactly where the defect left it. A mocked connection
    returns whatever rows the test handed it whatever the join says.
    """

    def setUp(self):
        super().setUp()
        self._prepare_database()
        self._set_cluster()

    def _consumed_booking(self, node):
        """8/8192/80 booked and consumed by a 2/2048/20 instance.

        Strictly larger than its instance on every dimension, so the
        residue is non-zero everywhere and restoring the whole size is
        visibly not the same answer as leaving the residue alone.
        Returns the consuming instance.
        """
        claim = self._create_claim()
        booked = self._book(claim, [self._shape(node, 8, 8192, 80)])
        self.assertTrue(booked['booked'], booked['error'])
        instance = self._add_instance(cpus=2, memory_mb=2048, disk_gb=20)
        admitted = self._admit(node, instance, hold=booked['holds'][0]['uuid'])
        self.assertTrue(admitted['admitted'], admitted['failing_stage'])
        self.assertEqual(((2, 2048, 20), (6, 6144, 60)),
                         self._counters(node))
        return instance

    def test_a_deleted_consumers_request_stops_netting_out(self):
        # The fold's own answer, which is what the next pass restates
        # the counter from. With the instance live the residue is the
        # booking less its request; with the instance deleted the usage
        # fold has already dropped it, so the whole booking is held
        # again and nothing is lost between the two counters.
        node = self._add_node()
        instance = self._consumed_booking(node)

        self.assertEqual((6, 6144, 60), self._reconciler_held(node))

        self._set_instance_state(instance, 'deleted')

        self.assertEqual((8, 8192, 80), self._reconciler_held(node))

    def test_used_plus_held_survives_the_delete_backlog(self):
        # The invariant, through a real pass rather than through the
        # fold alone: a hold charges its node its full size for its
        # whole life, and a deleted-but-unreaped consumer must not move
        # that total. Before the filter the pass wrote 0 used and 6 held
        # against a booking of 8, so the node had two vCPUs of this
        # claim's room to give somebody else.
        node = self._add_node()
        instance = self._consumed_booking(node)
        self._make_schedulable(node)
        self._set_instance_state(instance, 'deleted')

        self.assertTrue(self._reconcile()['success'])

        self.assertEqual(((0, 0, 0), (8, 8192, 80)), self._counters(node))

    def test_an_errored_consumer_still_nets_out(self):
        # Only 'deleted' is excluded, in both folds. An instance which
        # ended in error keeps its placement and its resources until the
        # hard delete, so it is still in used_* and must still be netted
        # out of the residue -- restoring the booking here would charge
        # the node its request twice.
        node = self._add_node()
        instance = self._consumed_booking(node)

        self._set_instance_state(instance, 'error')

        self.assertEqual((6, 6144, 60), self._reconciler_held(node))

    def test_an_unconsumed_booking_is_unaffected(self):
        # The reassembled uuid is the empty string -- CONCAT_WS() skips
        # NULL arguments -- which no object_states row carries, so the
        # state row cannot match and the residue is the whole size as it
        # always was.
        node = self._add_node()
        claim = self._create_claim()
        booked = self._book(claim, [self._shape(node, 4, 4096, 40)])
        self.assertTrue(booked['booked'], booked['error'])

        self.assertEqual((4, 4096, 40), self._reconciler_held(node))


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class HoldReleaseConcurrencyLiveTestCase(_LiveHoldFixture):
    """A release and a shrink under contention, against a real MariaDB.

    The shrink is the case worth the machinery. Which holds it has to
    give back is decided from a read taken *before* its transaction
    opens -- the hold rows cannot be read inside it before its first
    guarded UPDATE -- so a booking that commits in between would leave
    the claim over its new limit with nothing to show for it. What stops
    that is a subquery in the claim UPDATE's own WHERE, asserting
    against the committed state that the holds which will remain fit
    inside the new limit. That is a property of InnoDB re-evaluating a
    guarded UPDATE's WHERE against the rows as committed by whoever held
    the lock first, and no mock can say anything about it.

    Like the booking suite, this reports the server regime it ran under:
    the ER_CHECKREAD invariant is only observably necessary against a
    server with innodb_snapshot_isolation ON, the default from MariaDB
    11.6.2.
    """

    ENGINE_KWARGS = {'pool_size': RACE_THREADS + 8, 'max_overflow': 8,
                     'pool_timeout': 120}

    def setUp(self):
        super().setUp()
        self._prepare_database()
        self._set_cluster()
        self._report_regime()

    def _report_regime(self):
        with self.engine.connect() as conn:
            version = conn.execute(sa.text('SELECT VERSION()')).scalar()
            try:
                snapshot = conn.execute(sa.text(
                    'SELECT @@innodb_snapshot_isolation')).scalar()
            except sa.exc.OperationalError:
                snapshot = 'absent (server predates it)'
        self._report('server-regime', (
            f'MariaDB {version}, innodb_snapshot_isolation {snapshot}'))

    def _run_concurrently(self, calls):
        """Fire every call at once; return the replies.

        The barrier is load bearing: without it thread startup staggers
        the calls enough that the first transaction commits before the
        last begins, and the race never happens.
        """
        barrier = threading.Barrier(len(calls))
        outcomes = [None] * len(calls)
        failures = []

        def _worker(index, call):
            try:
                barrier.wait(timeout=120)
                outcomes[index] = call()
            except BaseException as e:
                failures.append(f'{type(e).__name__}: {e}')

        threads = [threading.Thread(target=_worker, args=(index, call))
                   for index, call in enumerate(calls)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=300)

        self.assertEqual([], failures, 'a call raised instead of replying')
        self.assertNotIn(None, outcomes, 'a worker did not complete')
        return outcomes

    def test_a_booking_during_a_shrink_cannot_leave_the_claim_over_it(self):
        shapes = []
        for round_number in range(RACE_ROUNDS):
            node = self._add_node(limit_cpus=1000,
                                  limit_memory_mb=1024000,
                                  limit_disk_gb=10000)
            claim = self._create_claim(
                namespace=f'ns-{round_number}', limit_cpus=8,
                limit_memory_mb=1024000, limit_disk_gb=10000)
            booked = self._book(claim, [self._shape(node, cpus=4,
                                                    memory_mb=1, disk_gb=1)])
            self.assertTrue(booked['booked'], booked['refused_reason'])

            shrink, booking = self._run_concurrently([
                functools.partial(self._shrink, claim, cpus=4),
                functools.partial(
                    self._book, claim,
                    [self._shape(node, cpus=4, memory_mb=1, disk_gb=1)])])

            self.assertTrue(shrink['success'], shrink['error'])
            self.assertTrue(booking['success'], booking['error'])
            self.assertTrue(shrink['updated'],
                            f'round {round_number}: '
                            f'{shrink["refused_reason"]}')

            # Whichever order they committed in, the claim is at four
            # cpus and the holds inside it sum to no more than four.
            rows = self._hold_rows(claim)
            self.assertEqual(4, self._claim_row(claim).limit_cpus)
            self.assertLessEqual(
                sum(row.cpus for row in rows), 4,
                f'round {round_number}: the claim is over its new limit')
            # And the node's counter agrees with the rows, which is what
            # says the releases and the limit change were one
            # transaction rather than two.
            self.assertEqual(sum(row.cpus for row in rows),
                             self._node_row(node).held_cpus,
                             f'round {round_number}')
            shapes.append(
                f'{len(rows)} hold(s) left, booking '
                f'{"landed" if booking["booked"] else "refused"}')

        self._report('shrink-race-shape', '; '.join(shapes))

    def test_concurrent_releases_of_one_hold_credit_its_node_once(self):
        # Both callers read the row, so both believe they have four cpus
        # to give back. Only one may actually credit the node: the
        # other's DELETE matches nothing and its whole transaction is
        # rolled back and re-probed.
        for round_number in range(RACE_ROUNDS):
            node = self._add_node(limit_cpus=1000,
                                  limit_memory_mb=1024000,
                                  limit_disk_gb=10000)
            claim = self._create_claim(
                namespace=f'ns-{round_number}', limit_cpus=8,
                limit_memory_mb=1024000, limit_disk_gb=10000)
            booked = self._book(claim, [self._shape(node, cpus=4,
                                                    memory_mb=1, disk_gb=1)])
            hold = booked['holds'][0]['uuid']

            replies = self._run_concurrently([
                functools.partial(self._release, claim, [hold])
                for _ in range(RACE_THREADS)])

            for reply in replies:
                self.assertTrue(reply['success'],
                                f'round {round_number}: {reply["error"]}')
            released = [r for r in replies if r['released']]
            self.assertEqual(1, len(released), f'round {round_number}')
            self.assertEqual([], self._hold_rows(claim))
            self.assertEqual(0, self._node_row(node).held_cpus,
                             f'round {round_number}')

        self._report('release-race-shape', (
            f'{RACE_ROUNDS} rounds x {RACE_THREADS} threads releasing one '
            f'hold: exactly one credited the node per round'))

    def test_a_release_during_a_booking_leaves_the_counters_consistent(self):
        # The two halves of the same ledger running at once: a release
        # of one hold and a booking of another, on one node, repeatedly.
        # held_* must always equal the sum of the rows afterwards.
        node = self._add_node(limit_cpus=1000, limit_memory_mb=1024000,
                              limit_disk_gb=10000)
        claim = self._create_claim(limit_cpus=1000,
                                   limit_memory_mb=1024000,
                                   limit_disk_gb=10000)
        for _ in range(RACE_ROUNDS):
            seeded = self._book(claim, [
                self._shape(node, cpus=4, memory_mb=1, disk_gb=1)
                for _ in range(RACE_THREADS)])
            self.assertTrue(seeded['booked'], seeded['refused_reason'])

            calls = []
            for hold in seeded['holds']:
                calls.append(functools.partial(
                    self._release, claim, [hold['uuid']]))
                calls.append(functools.partial(
                    self._book, claim,
                    [self._shape(node, cpus=1, memory_mb=1, disk_gb=1)]))
            self._run_concurrently(calls)

            rows = self._hold_rows(claim)
            self.assertEqual(sum(row.cpus for row in rows),
                             self._node_row(node).held_cpus)


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class HoldSchemaMigrationLiveTestCase(_LiveHoldFixture):
    """The v1 -> v2 upgrade that adds displaced_from.

    A schema step is exactly where a unit test says least. The sibling
    suite can assert the rendered DDL and nothing else: whether the
    ALTER runs, whether it keeps the rows it finds, whether a second run
    is a no-op and whether the result matches what a fresh create
    produces are all facts about a server. This phase's predecessor
    learned that the expensive way -- a column change which looked right
    as DDL and was a silent no-op against a real server -- so these go
    against both MariaDB versions.
    """

    def setUp(self):
        super().setUp()
        self._prepare_database()
        self._set_cluster()

    def _columns(self):
        """The holds table's columns as the server has them, in order."""
        with self.engine.connect() as conn:
            return [row[0] for row in conn.execute(sa.text(
                'SELECT COLUMN_NAME FROM information_schema.COLUMNS '
                'WHERE TABLE_SCHEMA = DATABASE() '
                "AND TABLE_NAME = 'namespace_claim_holds' "
                'ORDER BY ORDINAL_POSITION')).fetchall()]

    def _raw_hold_rows(self):
        """The hold rows as the server has them, whatever shape that is.

        Not _hold_rows(), which projects the current table definition
        and would ask a version 1 table for a column it does not have.
        """
        with self.engine.connect() as conn:
            return {row._mapping['uuid']: dict(row._mapping)
                    for row in conn.execute(sa.text(
                        'SELECT * FROM namespace_claim_holds')).fetchall()}

    def _regress_to_version_1(self):
        """Put the table back into its version 1 shape, rows and all.

        A cluster that has not taken this upgrade has the table without
        displaced_from and recorded at version 1. Dropping the column
        rather than rebuilding the table from an old definition keeps
        the rest of the shape -- indexes, the microsecond timestamps --
        exactly as the current definition makes it, so this test is
        about the one column and not about a hand-copied table.
        """
        with self.engine.connect() as conn:
            conn.execute(sa.text(
                'ALTER TABLE namespace_claim_holds '
                'DROP COLUMN displaced_from'))
            conn.commit()
        mariadb._set_table_version(self.engine, 'namespace_claim_holds', 1)

    def test_a_fresh_create_lands_at_the_current_version(self):
        # setUp already ran the ensure against an empty database, so
        # this is the install path rather than the upgrade one: it
        # creates from the definition and never passes through the
        # ALTER.
        self.assertEqual(
            mariadb.NAMESPACE_CLAIM_HOLDS_VERSION,
            mariadb._get_table_version(self.engine, 'namespace_claim_holds'))
        self.assertIn('displaced_from', self._columns())

    def test_the_upgrade_keeps_the_rows_it_finds(self):
        # The point of the test. A booking is real money to its holder,
        # and an ALTER that rebuilt the table would lose every one.
        node = self._add_node()
        claim = self._create_claim()
        booked = self._book(claim, [self._shape(node)])
        self.assertTrue(booked['booked'], booked['refused_reason'])

        # Read the rows *after* regressing, so "before" is the version 1
        # shape an upgrading cluster really has: read beforehand it
        # would already carry the new column and the comparison below
        # would be against the wrong thing.
        self._regress_to_version_1()
        self.assertNotIn('displaced_from', self._columns())
        before = self._raw_hold_rows()
        self.assertEqual(1, len(before))
        self.assertNotIn('displaced_from', next(iter(before.values())))

        result = mariadb._ensure_namespace_claim_holds_schema(self.engine)

        self.assertEqual({'start_version': 1, 'end_version': 2,
                          'target_version': 2, 'migrated': True},
                         {k: v for k, v in result.items() if k != 'table'})
        after = self._raw_hold_rows()
        self.assertEqual(set(before), set(after))
        for hold_uuid, row in after.items():
            # The new column is NULL, which is the truth: this booking
            # is on a node and has left none.
            self.assertIsNone(row.pop('displaced_from'), hold_uuid)
            self.assertEqual(before[hold_uuid], row, hold_uuid)

    def test_the_upgrade_is_idempotent(self):
        # A re-run, and a run from a version the ALTER has already been
        # applied to: ADD COLUMN IF NOT EXISTS means a crash between the
        # ALTER and the version write costs nothing on the next pass.
        self._regress_to_version_1()
        mariadb._ensure_namespace_claim_holds_schema(self.engine)
        columns = self._columns()

        second = mariadb._ensure_namespace_claim_holds_schema(self.engine)
        self.assertFalse(second['migrated'])
        self.assertEqual(2, second['end_version'])
        self.assertEqual(columns, self._columns())

        # And the stronger case: the column is there but the version
        # says it is not, which is what a crash in between leaves.
        mariadb._set_table_version(self.engine, 'namespace_claim_holds', 1)
        third = mariadb._ensure_namespace_claim_holds_schema(self.engine)
        self.assertTrue(third['migrated'])
        self.assertEqual(columns, self._columns())

    def test_a_migrated_table_matches_a_fresh_one(self):
        # Including column order, which the ALTER's AFTER clause is for.
        # Nothing reads these rows positionally, but an operator
        # comparing an upgraded cluster with a fresh one should get an
        # empty answer.
        fresh = self._columns()
        self._regress_to_version_1()
        mariadb._ensure_namespace_claim_holds_schema(self.engine)
        self.assertEqual(fresh, self._columns())

        # And the definition the code builds its statements from agrees
        # with what the server has, which is what _hold_select() needs:
        # a projection naming a column the table lacks is an error at
        # the first read rather than at the first displacement.
        table = mariadb._get_namespace_claim_holds_table()
        self.assertEqual({c.name for c in table.c}, set(self._columns()))
        self.assertEqual(
            {'missing_columns': [], 'extra_columns': [], 'type_mismatches': []},
            sf_sqlalchemy.compare_schemas(self.engine, table))


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class DisplacedFromLiveTestCase(_LiveHoldFixture):
    """What writes and clears displaced_from, against a real server.

    The column exists because clearing node_uuid is what loses the node
    a displaced booking was on, so the two have to move together in one
    statement. Whether they actually do is a fact about the row after
    the statement ran.
    """

    def setUp(self):
        super().setUp()
        self._prepare_database()
        self._set_cluster()

    def test_a_fresh_booking_has_left_no_node(self):
        node = self._add_node()
        claim = self._create_claim()
        booked = self._book(claim, [self._shape(node)])
        self.assertTrue(booked['booked'], booked['refused_reason'])

        [row] = self._hold_rows()
        self.assertEqual(node, row.node_uuid)
        self.assertIsNone(row.displaced_from)
        # And the reply says so in the wire spelling, which is empty
        # rather than None.
        self.assertEqual('', booked['holds'][0]['displaced_from'])

    def test_the_listing_publishes_it(self):
        # Published to the holder, not only on the admin resources
        # summary: the holder is the party that has to re-book, and the
        # summary is admin scoped.
        node = self._add_node()
        claim = self._create_claim()
        self._book(claim, [self._shape(node)])

        [hold] = mariadb._direct_get_namespace_claim_holds(claim)
        self.assertIn('displaced_from', hold)
        self.assertEqual('', hold['displaced_from'])
