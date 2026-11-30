# Copyright 2026 Michael Still and contributors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Live-MariaDB test for the scheduler capacity reconciler.

These tests run only when SF_MARIADB_TEST_DSN points at a disposable
MariaDB database (CI provides one via tools/ci-enum-widening-test.sh,
which runs every test_mariadb_*_live module behind one MariaDB install;
developers can point at a local instance). They exist because the
reconciler's unit tests all run against a mocked connection and assert
on compiled statement text, which cannot exercise the parts most likely
to break:

* the JSON_TABLE derived table, including its DEFAULT ... ON EMPTY /
  ON ERROR clauses against genuinely malformed disk_spec payloads and
  its half-away-from-zero rounding of fractional sizes,
* the REPLACE(dashed, '-', '') joins landing on the instances CHAR(32)
  primary key (comparing the two uuid forms directly silently never
  matches, so a broken join returns zero rows rather than an error),
* the enum storage conventions -- object_states persists member names
  while object_references stores member values, so this suite runs
  under utf8mb4_bin, where a binding naming the wrong convention
  returns zero rows instead of being papered over by a
  case-insensitive collation,
* is_hypervisor and the node-state filter against real NULL-able
  columns and a real IN-the-active-set membership test,
* both ON DUPLICATE KEY UPDATE upserts,
* the per-claim usage recompute, whose whole job -- counting an
  instance with a duplicated placement row once, and zeroing a claim
  whose namespace has emptied -- lives in one UPDATE ... JOIN that a
  mocked connection can only be asked about as a string,
* the booked-room fold, whose joins to the claim and to the consuming
  instance compare undashed CHAR(32) uuids directly rather than
  through the REPLACE() the placement joins need: getting either of
  those the wrong way round matches nothing, and nothing matching is
  indistinguishable from nothing being booked, so a pass would quietly
  overwrite every booked counter with zero. A mock cannot show that at
  all -- it returns whatever rows the test handed it.

The fixture mirrors the one used for the plan's step 4 validation, so
the assertions here are the same hand-computed numbers recorded in
docs/plans/PLAN-scheduler-reservations-phase-02-capacity-tables.md.

DESTRUCTIVE: tables in the target database are dropped during cleanup.
Never point SF_MARIADB_TEST_DSN at a real deployment. The
test_mariadb_*_live modules share one database (and this one flips its
collation to utf8mb4_bin for the duration of each test), so they must
be run serially -- ``stestr run --serial``, as CI does.
"""

import json
import os
import time
import unittest
from unittest import mock
from uuid import UUID
from uuid import uuid4

import sqlalchemy as sa

from shakenfist.constants import GiB
from shakenfist import mariadb
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.relationship_types import RelationshipType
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
    'nodes',
    'schema_versions',
]

# Deliberately messy disk specs. The first is the ordinary case with a
# string size (the resources daemon and the API have both produced
# those); the second has a null size, a sizeless CD-ROM style disk, and
# two fractional sizes (no current write path produces those, but the
# JSON-number-to-BIGINT cast rounds half away from zero -- 2.5 -> 3,
# '1.5' -> 2 -- and disk_spec_virtual_gb must agree with the SQL on
# them or the oracle assertion below is not an oracle); the third is
# not a list at all.
DISK_SPEC_NORMAL = [{'size': 20}, {'size': '8'}]
DISK_SPEC_MESSY = [{'size': None}, {'base': 'x'}, {'size': 2.5},
                   {'size': '1.5'}]
DISK_SPEC_NOT_A_LIST = {'oops': 'not-a-list'}


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class CapacityReconcileLiveTestCase(base.ShakenFistTestCase):
    """Run real reconcile passes against a real MariaDB."""

    def setUp(self):
        super().setUp()
        self.engine = sa.create_engine(os.environ[DSN_ENV])
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self._drop_tables)
        self._drop_tables()

        # Run this suite against a case-sensitive collation.
        # verify_mariadb_compat() accepts any utf8mb4_* collation, and
        # the reconcile SQL spans two enum storage conventions --
        # object_states persists member names ('INSTANCE') while
        # object_references stores member values ('instance') -- so a
        # binding that names the wrong convention still matches under
        # the default case-insensitive collations and silently returns
        # zero rows under a _bin or _cs one. Creating this suite's
        # tables under utf8mb4_bin makes that class of mistake fail
        # loudly here instead of on the one deployment that pinned a
        # case-sensitive server. The database default is restored in
        # cleanup because the CI database is shared with the other live
        # test modules in the same stestr run.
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
                       mariadb._ensure_node_metrics_schema,
                       mariadb._ensure_scheduler_node_capacity_schema,
                       mariadb._ensure_namespace_claims_schema,
                       mariadb._ensure_namespace_claim_holds_schema,
                       mariadb._ensure_cluster_capacity_schema):
            ensure(self.engine)

        # The reconciler resolves its engine through _get_engine(), and
        # reads the overcommit ratios from this process's config.
        patcher = mock.patch('shakenfist.mariadb._get_engine',
                             return_value=self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name, value in (('CPU_OVERCOMMIT_RATIO', 3.0),
                            ('RAM_OVERCOMMIT_RATIO', 3.0)):
            ratio = mock.patch.object(mariadb.config, name, value)
            ratio.start()
            self.addCleanup(ratio.stop)

        self.now = time.time()
        self._seed()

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
        """Fill NOT NULL columns the reconciler does not care about."""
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

    def _place(self, conn, node_uuid, instance_uuid, placed_at):
        """Write an instance_location reference row.

        Note the dashed uuid strings: object_references stores the dashed
        form while instances.uuid is an undashed CHAR(32), which is the
        join this test exists to exercise.
        """
        self._insert(
            conn, mariadb._get_object_references_table(),
            source_object_type=ObjectType.NODE,
            source_uuid=str(node_uuid),
            relationship=RelationshipType.INSTANCE_LOCATION,
            target_object_type=ObjectType.INSTANCE,
            target_uuid=str(instance_uuid),
            created=placed_at, last_active=placed_at)

    def _seed(self):
        # node_a  active hypervisor, two instances
        # node_b  active hypervisor, a malformed disk_spec and a deleted
        #         instance which must not count
        # node_c  active hypervisor whose metrics lack cpu_schedulable
        # node_d  deleted node, full metrics
        # node_e  active node that is not a hypervisor
        # node_f  errored hypervisor with good, fresh metrics
        # node_g  active hypervisor whose metrics have gone stale
        (self.node_a, self.node_b, self.node_c, self.node_d, self.node_e,
         self.node_f, self.node_g) = (uuid4() for _ in range(7))
        self.instances = {k: uuid4() for k in ('i1', 'i2', 'i3', 'i4', 'i5')}

        nodes_t = mariadb._get_nodes_table()
        metrics_t = mariadb._get_node_metrics_table()
        states_t = mariadb._get_object_states_table()
        instances_t = mariadb._get_instances_table()
        claims_t = mariadb._get_namespace_claims_table()

        common = dict(memory_max=65536, memory_reserved_mb=2048,
                      disk_free_instances=500 * GiB, disk_reservation_gb=20)

        with self.engine.connect() as conn:
            for node, state in ((self.node_a, 'created'),
                                (self.node_b, 'created'),
                                (self.node_c, 'created'),
                                (self.node_d, 'deleted'),
                                (self.node_e, 'created'),
                                (self.node_f, 'error'),
                                (self.node_g, 'degraded')):
                self._insert(conn, nodes_t, uuid=node,
                             fqdn=f'node-{str(node)[:8]}')
                self._insert(conn, states_t, object_type=ObjectType.NODE,
                             object_uuid=str(node), state_value=state,
                             update_time=self.now)

            self._insert(conn, metrics_t, node_uuid=self.node_a,
                         cpu_schedulable=16, metrics_json={},
                         is_hypervisor=True, timestamp=self.now, **common)
            self._insert(conn, metrics_t, node_uuid=self.node_b,
                         cpu_schedulable=32, metrics_json={},
                         is_hypervisor=True, timestamp=self.now, **common)
            self._insert(conn, metrics_t, node_uuid=self.node_c,
                         cpu_schedulable=None, metrics_json={},
                         is_hypervisor=True, timestamp=self.now, **common)
            self._insert(conn, metrics_t, node_uuid=self.node_d,
                         cpu_schedulable=8, metrics_json={},
                         is_hypervisor=True, timestamp=self.now, **common)
            self._insert(conn, metrics_t, node_uuid=self.node_e,
                         cpu_schedulable=99, metrics_json={},
                         is_hypervisor=False, timestamp=self.now, **common)
            self._insert(conn, metrics_t, node_uuid=self.node_f,
                         cpu_schedulable=64, metrics_json={},
                         is_hypervisor=True, timestamp=self.now, **common)
            self._insert(
                conn, metrics_t, node_uuid=self.node_g, cpu_schedulable=48,
                metrics_json={}, is_hypervisor=True,
                timestamp=self.now - mariadb.RECONCILE_METRICS_MAX_AGE_SECONDS
                - 60, **common)

            spec = {
                'i1': dict(node=self.node_a, cpus=4, memory=4096,
                           namespace='ci-1', disk_spec=DISK_SPEC_NORMAL,
                           state='created', placed=self.now - 100),
                # Errored instances keep their placement and their
                # resources until hard delete, so this one counts.
                'i2': dict(node=self.node_a, cpus=2, memory=2048,
                           namespace='ci-1', disk_spec=DISK_SPEC_MESSY,
                           state='error', placed=self.now - 10000),
                # A stateless (zombie) instance counts until the orphan
                # reconciler removes it.
                'i3': dict(node=self.node_b, cpus=8, memory=8192,
                           namespace='manual',
                           disk_spec=DISK_SPEC_NOT_A_LIST,
                           state=None, placed=self.now - 10000),
                'i4': dict(node=self.node_b, cpus=64, memory=65536,
                           namespace='manual', disk_spec=[{'size': 100}],
                           state='deleted', placed=self.now - 10000),
                'i5': dict(node=self.node_d, cpus=2, memory=1024,
                           namespace='manual', disk_spec=[{'size': 10}],
                           state='created', placed=self.now - 10000),
            }
            for key, s in spec.items():
                self._insert(conn, instances_t, uuid=self.instances[key],
                             cpus=s['cpus'], memory=s['memory'],
                             disk_spec=json.dumps(s['disk_spec']),
                             namespace=s['namespace'], name=key)
                if s['state']:
                    self._insert(conn, states_t,
                                 object_type=ObjectType.INSTANCE,
                                 object_uuid=str(self.instances[key]),
                                 state_value=s['state'],
                                 update_time=self.now)
                self._place(conn, s['node'], self.instances[key], s['placed'])

            # Expiry must be written server-relative: a client-computed
            # datetime silently does nothing if the two clocks or
            # timezones differ (found during step 4 validation).
            self._insert(conn, claims_t, uuid=uuid4(), namespace='ci-1',
                         limit_cpus=16, limit_memory_mb=16384,
                         limit_disk_gb=100, state='active',
                         expires_at=sa.text('NOW() + INTERVAL 4 HOUR'),
                         updated_at=sa.func.now())
            self._insert(conn, claims_t, uuid=uuid4(), namespace='stale-ns',
                         limit_cpus=4, limit_memory_mb=4096,
                         limit_disk_gb=40, state='active',
                         expires_at=sa.text('NOW() - INTERVAL 1 HOUR'),
                         updated_at=sa.func.now())
            conn.commit()

    def _reconcile(self):
        result = mariadb._direct_reconcile_scheduler_capacity(2.5, 600, 1.0)
        self.assertIsNotNone(result, 'reconcile pass failed')
        return result

    def _by_node(self, result):
        return {n['node_uuid']: n for n in result['nodes']}

    def _claim_rows(self):
        claims_t = mariadb._get_namespace_claims_table()
        with self.engine.connect() as conn:
            return conn.execute(sa.select(claims_t)).fetchall()

    def _capacity_rows(self):
        capacity_t = mariadb._get_scheduler_node_capacity_table()
        with self.engine.connect() as conn:
            return {r.node_uuid: r for r in
                    conn.execute(sa.select(capacity_t)).fetchall()}

    def _add_hold(self, claim, node, cpus=4, memory_mb=4096, disk_gb=40,
                  instance=None, namespace='ci-1'):
        """Book a shape onto a node by writing the hold row directly.

        The booking path has its own suite; what this suite is about is
        what a pass computes from rows that are already there, so the
        row is written rather than booked. The timestamps go through
        the same NOW(6) helper the booking path uses, because the
        columns are DATETIME(6) and a plain NOW() would store whole
        seconds.
        """
        holds_t = mariadb._get_namespace_claim_holds_table()
        hold = uuid4()
        with self.engine.connect() as conn:
            self._insert(conn, holds_t, uuid=hold, claim_uuid=claim,
                         namespace=namespace, cpus=cpus,
                         memory_mb=memory_mb, disk_gb=disk_gb,
                         node_uuid=node, instance_uuid=instance,
                         created_at=mariadb._now_microseconds(),
                         updated_at=mariadb._now_microseconds())
            conn.commit()
        return hold

    def _hold_rows(self):
        holds_t = mariadb._get_namespace_claim_holds_table()
        with self.engine.connect() as conn:
            return {r.uuid: r for r in
                    conn.execute(sa.select(holds_t)).fetchall()}

    def _set_held(self, node, cpus, memory_mb, disk_gb):
        """Put wrong figures in a node's booked counters."""
        capacity_t = mariadb._get_scheduler_node_capacity_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(capacity_t).where(
                capacity_t.c.node_uuid == node).values(
                    held_cpus=cpus, held_memory_mb=memory_mb,
                    held_disk_gb=disk_gb))
            conn.commit()

    def _held(self, node):
        row = self._capacity_rows()[node]
        return (row.held_cpus, row.held_memory_mb, row.held_disk_gb)

    def _active_claim(self):
        return self._claims_by_namespace()['ci-1'].uuid

    def _claims_by_namespace(self):
        # Only safe where the test's claims are one per namespace; a
        # test with two claims on one namespace reads _claim_rows().
        return {r.namespace: r for r in self._claim_rows()}

    def _add_claim(self, namespace, state='active', used=(0, 0, 0),
                   peak=(0, 0, 0), expires='NOW() + INTERVAL 4 HOUR'):
        """Add a claim beyond the two the fixture seeds.

        The expiry is written server-relative for the reason recorded in
        _seed(): a client-computed datetime silently does nothing if the
        two clocks or timezones differ.
        """
        claims_t = mariadb._get_namespace_claims_table()
        with self.engine.connect() as conn:
            self._insert(conn, claims_t, uuid=uuid4(), namespace=namespace,
                         limit_cpus=32, limit_memory_mb=32768,
                         limit_disk_gb=200, used_cpus=used[0],
                         used_memory_mb=used[1], used_disk_gb=used[2],
                         peak_used_cpus=peak[0], peak_used_memory_mb=peak[1],
                         peak_used_disk_gb=peak[2],
                         state=state, expires_at=sa.text(expires),
                         updated_at=sa.func.now())
            conn.commit()

    def test_only_active_hypervisors_get_rows(self):
        result = self._reconcile()
        by_node = self._by_node(result)

        self.assertEqual({str(self.node_a), str(self.node_b)},
                         set(by_node.keys()))
        # node_c has no cpu_schedulable and no previous row, node_d is
        # deleted, node_e is not a hypervisor, node_f is errored, and
        # node_g's metrics are stale.
        for node in (self.node_c, self.node_d, self.node_e, self.node_f,
                     self.node_g):
            self.assertNotIn(str(node), by_node)

    def test_limits_match_the_scheduler_arithmetic(self):
        by_node = self._by_node(self._reconcile())
        node_a = by_node[str(self.node_a)]

        self.assertEqual(48, node_a['limit_cpus'])
        self.assertEqual(65536 * 3 - 2048, node_a['limit_memory_mb'])
        # 33 GB currently drawn down, plus 500 GiB free less the 20 GB
        # reservation.
        self.assertEqual(33 + 480, node_a['limit_disk_gb'])

    def test_usage_joins_across_both_uuid_forms(self):
        # If the REPLACE() transform were dropped, the dashed
        # object_references uuid would never match the undashed
        # instances primary key and every one of these would be zero.
        by_node = self._by_node(self._reconcile())
        node_a = by_node[str(self.node_a)]

        self.assertEqual(6, node_a['used_cpus'])
        self.assertEqual(6144, node_a['used_memory_mb'])

    def test_json_table_handles_malformed_disk_specs(self):
        by_node = self._by_node(self._reconcile())

        # 20 + '8' from i1; from i2, nothing for the null and sizeless
        # entries (without the ON EMPTY / ON ERROR defaults the sum
        # would be NULL) plus the rounded fractional sizes: 2.5 -> 3
        # and '1.5' -> 2, half away from zero.
        self.assertEqual(33, by_node[str(self.node_a)]['used_disk_gb'])
        # i3's disk_spec is not an array at all, so the JSON_TYPE guard
        # drops it; i4 is deleted and does not count despite its 100 GB.
        self.assertEqual(0, by_node[str(self.node_b)]['used_disk_gb'])

    def test_disk_spec_reference_agrees_with_the_sql(self):
        # disk_spec_virtual_gb documents the SQL's intended semantics.
        # Assert it really is an oracle rather than stale prose.
        by_node = self._by_node(self._reconcile())
        self.assertEqual(
            mariadb.disk_spec_virtual_gb(DISK_SPEC_NORMAL)
            + mariadb.disk_spec_virtual_gb(DISK_SPEC_MESSY),
            by_node[str(self.node_a)]['used_disk_gb'])
        self.assertEqual(
            mariadb.disk_spec_virtual_gb(DISK_SPEC_NOT_A_LIST),
            by_node[str(self.node_b)]['used_disk_gb'])

    def test_deleted_instance_does_not_count(self):
        by_node = self._by_node(self._reconcile())
        # i4 is deleted (64 cpus), i3 is stateless and does count.
        self.assertEqual(8, by_node[str(self.node_b)]['used_cpus'])

    def test_expected_demand_decays(self):
        by_node = self._by_node(self._reconcile())
        # i1: 4 vCPUs placed 100s ago -> 4 * 2.5 * (1 - 100/600).
        self.assertAlmostEqual(
            8.3333, by_node[str(self.node_a)]['expected_demand'], places=2)
        # i3 was placed well outside the decay window.
        self.assertEqual(0.0, by_node[str(self.node_b)]['expected_demand'])

    def test_claims_expire_and_recompute(self):
        result = self._reconcile()
        self.assertEqual(1, result['claims_expired'])

        claims_t = mariadb._get_namespace_claims_table()
        with self.engine.connect() as conn:
            rows = {r.namespace: r for r in
                    conn.execute(sa.select(claims_t)).fetchall()}
        self.assertEqual('expired', rows['stale-ns'].state)
        # The live claim's usage is recomputed from its namespace.
        self.assertEqual(6, rows['ci-1'].used_cpus)
        self.assertEqual(33, rows['ci-1'].used_disk_gb)

    def test_cluster_singleton_sums(self):
        result = self._reconcile()
        cluster = result['cluster']

        self.assertEqual(48 + 96, cluster['total_cpus'])
        # Only the live claim's limits.
        self.assertEqual(16, cluster['claimed_cpus'])
        # The manual namespace has no claim. i3 (8 cpus) counts; i5
        # (2 cpus) does not, because its placement row points at the
        # deleted node_d, which holds no capacity row. That exclusion is
        # a decision, not an accident: the singleton is a closed
        # accounting over the schedulable cluster, so an instance
        # stranded on a node whose limits are not in total_* may not
        # inflate unclaimed_used_* either. (The per-claim counters are
        # the deliberate exception -- see
        # test_claim_usage_is_namespace_wide.)
        self.assertEqual(8, cluster['unclaimed_used_cpus'])

        cluster_t = mariadb._get_cluster_capacity_table()
        with self.engine.connect() as conn:
            row = conn.execute(sa.select(cluster_t)).fetchone()
        self.assertEqual(1, row.id)
        self.assertEqual(cluster['total_cpus'], row.total_cpus)

    def test_claim_usage_is_namespace_wide(self):
        # The mirror image of the closed-accounting rule asserted in
        # test_cluster_singleton_sums: a claim's used_* counters are
        # namespace-wide, so i5 -- stranded on the deleted node_d and
        # invisible to the cluster singleton -- still counts against a
        # claim on its namespace. A quota covers the namespace's
        # instances wherever they are stranded.
        claims_t = mariadb._get_namespace_claims_table()
        with self.engine.connect() as conn:
            self._insert(conn, claims_t, uuid=uuid4(), namespace='manual',
                         limit_cpus=32, limit_memory_mb=32768,
                         limit_disk_gb=200, state='active',
                         expires_at=sa.text('NOW() + INTERVAL 4 HOUR'),
                         updated_at=sa.func.now())
            conn.commit()

        result = self._reconcile()
        with self.engine.connect() as conn:
            rows = {r.namespace: r for r in
                    conn.execute(sa.select(claims_t)).fetchall()}
        # i3 (8, on schedulable node_b) plus i5 (2, stranded on the
        # deleted node_d).
        self.assertEqual(10, rows['manual'].used_cpus)
        # With every namespace claimed, nothing is left unclaimed.
        self.assertEqual(0, result['cluster']['unclaimed_used_cpus'])

    def test_duplicated_placement_counts_once_against_a_claim(self):
        # place_instance()'s removal of an old INSTANCE_LOCATION row is
        # best-effort, so a lost node can leave a stale row behind and
        # one instance then appears on two nodes. A namespace quota must
        # charge that instance once -- the namespace is holding one
        # instance's worth of resources however many placement rows
        # point at it -- so the per-claim aggregation de-duplicates by
        # instance uuid before summing. Summing the node-grouped rows
        # instead (what the reconciler did before this was fixed) counts
        # it twice.
        with self.engine.connect() as conn:
            self._place(conn, self.node_b, self.instances['i1'],
                        self.now - 100)
            conn.commit()

        self._reconcile()
        claim = self._claims_by_namespace()['ci-1']
        # i1 (4, 4096, 28) counted once, plus i2 (2, 2048, 5) -- exactly
        # what the claim reads with no duplicate row present.
        self.assertEqual(6, claim.used_cpus)
        self.assertEqual(6144, claim.used_memory_mb)
        self.assertEqual(33, claim.used_disk_gb)

    def test_duplicated_placement_still_counts_on_both_nodes(self):
        # The other half of the asymmetry asserted above: the per-node
        # ledger is not de-duplicated, because an instance with a
        # placement row on a node really is drawing that node's capacity
        # down as far as anything scheduling onto it knows. Only the
        # namespace-wide claim recompute needs the instance counted
        # once, so if somebody ever "fixes" the node query to match, the
        # duplicate stops being visible where an operator can see it.
        with self.engine.connect() as conn:
            self._place(conn, self.node_b, self.instances['i1'],
                        self.now - 100)
            conn.commit()

        by_node = self._by_node(self._reconcile())
        self.assertEqual(6, by_node[str(self.node_a)]['used_cpus'])
        # node_b's own i3 (8 cpus) plus the duplicated i1 (4).
        self.assertEqual(12, by_node[str(self.node_b)]['used_cpus'])

    def test_claim_for_a_namespace_without_instances_is_zeroed(self):
        # The recompute joins the claims table to the usage aggregation
        # with a LEFT JOIN and COALESCEs the misses to zero. An inner
        # join would leave a claim whose namespace holds no instances at
        # whatever its counters last were -- which is the state every
        # namespace reaches by deleting its last instance -- so seed
        # stale non-zero counters and require them to be cleared.
        self._add_claim('empty-ns', used=(7, 7168, 70))

        self._reconcile()
        claim = self._claims_by_namespace()['empty-ns']
        self.assertEqual(0, claim.used_cpus)
        self.assertEqual(0, claim.used_memory_mb)
        self.assertEqual(0, claim.used_disk_gb)

    def test_every_active_claim_gets_its_own_namespace_figure(self):
        # One statement now updates every active claim, so the join
        # condition is what keeps a namespace's usage on its own claim.
        # A pass with three claims and two populated namespaces catches
        # a join that has become a cross product or that writes the
        # first group's figures to every row.
        self._add_claim('manual')
        self._add_claim('empty-ns')

        self._reconcile()
        rows = self._claims_by_namespace()

        # ci-1: i1 (4, 4096, 28) and i2 (2, 2048, 5).
        self.assertEqual((6, 6144, 33),
                         (rows['ci-1'].used_cpus, rows['ci-1'].used_memory_mb,
                          rows['ci-1'].used_disk_gb))
        # manual: i3 (8, 8192, 0 -- its disk_spec is not an array) and
        # i5 (2, 1024, 10), stranded on the deleted node_d but still the
        # namespace's. i4 is deleted and counts for nothing.
        self.assertEqual((10, 9216, 10),
                         (rows['manual'].used_cpus,
                          rows['manual'].used_memory_mb,
                          rows['manual'].used_disk_gb))
        self.assertEqual((0, 0, 0),
                         (rows['empty-ns'].used_cpus,
                          rows['empty-ns'].used_memory_mb,
                          rows['empty-ns'].used_disk_gb))

    def _expired_ci1_claim(self):
        expired = [r for r in self._claim_rows()
                   if r.state == 'expired' and r.namespace == 'ci-1']
        self.assertEqual(1, len(expired))
        return expired[0]

    def test_expired_claim_usage_is_recomputed_too(self):
        # used_* is published as what the claim's namespace holds right
        # now, for an expired claim as much as an active one, so a
        # stale figure here is what an operator reads on claim show.
        # This claim names a namespace which does hold instances, so a
        # recompute that skipped it would leave the sentinel in place.
        self._add_claim('ci-1', state='expired', used=(99, 9999, 999),
                        expires='NOW() - INTERVAL 1 HOUR')

        self._reconcile()
        expired = self._expired_ci1_claim()
        # ci-1 holds i1 (4, 4096, 28) and i2 (2, 2048, 5).
        self.assertEqual((6, 6144, 33),
                         (expired.used_cpus, expired.used_memory_mb,
                          expired.used_disk_gb))

    def test_an_expired_claims_peak_stops_where_expiry_left_it(self):
        # The other half of recomputing an expired claim: its
        # namespace's usage is charged to the cluster's unclaimed side
        # once the claim has lapsed, so raising the mark towards it
        # would credit the claim with room it never covered -- and the
        # mark is what the claim's replacement is sized from. The mark
        # starts below the namespace's real usage, which is exactly the
        # state a GREATEST with no state test would raise.
        self._add_claim('ci-1', state='expired', used=(99, 9999, 999),
                        peak=(1, 1024, 1),
                        expires='NOW() - INTERVAL 1 HOUR')

        self._reconcile()
        expired = self._expired_ci1_claim()
        self.assertEqual((1, 1024, 1),
                         (expired.peak_used_cpus,
                          expired.peak_used_memory_mb,
                          expired.peak_used_disk_gb))

    def test_a_claim_expiring_in_this_pass_lands_on_its_real_usage(self):
        # The pass expires the claim in step (1) and recomputes usage in
        # step (4), so the figure a lapsed claim is left holding is the
        # one computed in the pass that lapsed it -- not whatever it
        # held up to one whole interval earlier.
        self._add_claim('ci-1', used=(99, 9999, 999),
                        expires='NOW() - INTERVAL 1 MINUTE')

        result = self._reconcile()
        # This one and the fixture's stale-ns claim.
        self.assertEqual(2, result['claims_expired'])
        expired = self._expired_ci1_claim()
        self.assertEqual((6, 6144, 33),
                         (expired.used_cpus, expired.used_memory_mb,
                          expired.used_disk_gb))

    def test_rows_are_written_and_upserted(self):
        self._reconcile()
        capacity_t = mariadb._get_scheduler_node_capacity_table()
        with self.engine.connect() as conn:
            rows = {r.node_uuid: r for r in
                    conn.execute(sa.select(capacity_t)).fetchall()}
        self.assertEqual(2, len(rows))
        self.assertEqual(6, rows[self.node_a].used_cpus)

        # A second pass exercises the ON DUPLICATE KEY UPDATE half of
        # both upserts rather than the INSERT half.
        second = self._reconcile()
        self.assertEqual(0, second['nodes_added'])
        self.assertEqual(0, second['claims_expired'])
        for node in second['nodes']:
            self.assertEqual(0, node['delta_used_cpus'])
            self.assertEqual(0, node['delta_used_memory_mb'])
            self.assertEqual(0, node['delta_used_disk_gb'])

        with self.engine.connect() as conn:
            rows_again = {r.node_uuid: r for r in
                          conn.execute(sa.select(capacity_t)).fetchall()}
            cluster_rows = conn.execute(
                sa.select(mariadb._get_cluster_capacity_table())).fetchall()
        self.assertEqual(2, len(rows_again))
        self.assertEqual(1, len(cluster_rows), 'singleton was duplicated')

    # ------------------------------------------------------------------
    # The booked-room counters, recomputed from the hold rows
    # ------------------------------------------------------------------

    def test_unconsumed_holds_total_onto_their_own_node(self):
        claim = self._active_claim()
        self._add_hold(claim, self.node_a, cpus=4, memory_mb=4096,
                       disk_gb=40)
        self._add_hold(claim, self.node_a, cpus=2, memory_mb=2048,
                       disk_gb=20)
        self._add_hold(claim, self.node_b, cpus=1, memory_mb=1024,
                       disk_gb=10)

        self._reconcile()

        self.assertEqual((6, 6144, 60), self._held(self.node_a))
        self.assertEqual((1, 1024, 10), self._held(self.node_b))

    def test_a_consumed_hold_contributes_only_its_residue(self):
        # i2 is placed on node_a, asks for 2 cpus and 2048 MB, and its
        # disk_spec is the messy one -- so this also pins the residue's
        # disk arithmetic to the aggregation used_disk_gb comes from,
        # rounding and malformed entries included. A hold bigger than
        # the instance that consumed it keeps the difference booked:
        # the instance's own request is in used_* from here on.
        claim = self._active_claim()
        self._add_hold(claim, self.node_a, cpus=6, memory_mb=8192,
                       disk_gb=40, instance=self.instances['i2'])

        self._reconcile()

        messy_disk = mariadb.disk_spec_virtual_gb(DISK_SPEC_MESSY)
        self.assertEqual((4, 6144, 40 - messy_disk),
                         self._held(self.node_a))
        self.assertNotEqual(40, self._held(self.node_a)[2],
                            'a consumed hold was counted at its full size')

    def test_a_hold_consuming_more_than_it_booked_counts_as_nothing(self):
        # i1 asks for 4 cpus against a one cpu booking. The clamp is
        # per hold, so the overrun contributes zero rather than eating
        # the other booking on the same node -- and used_* already
        # counts that instance in full, so a negative residue would
        # subtract room that really is in use.
        claim = self._active_claim()
        self._add_hold(claim, self.node_a, cpus=1, memory_mb=1024,
                       disk_gb=1, instance=self.instances['i1'])
        self._add_hold(claim, self.node_a, cpus=2, memory_mb=2048,
                       disk_gb=20)

        self._reconcile()

        self.assertEqual((2, 2048, 20), self._held(self.node_a))

    def test_a_consumed_hold_on_a_node_without_a_capacity_row_is_left(self):
        # node_f is an errored hypervisor, so it ends the pass with no
        # capacity row. A booking an instance is drawing on is never
        # moved by a pass whatever its node's state -- the instance's
        # own fate is what moves it -- so this one stays where it is,
        # contributing to no node's counters, with the room still owed
        # to the claim: the fold may neither delete the row nor null its
        # node to make the accounting tidier.
        #
        # The unconsumed case is the opposite and is at the end of this
        # class: a booking nothing is drawing on may not be left naming
        # a node with no counter to charge.
        claim = self._active_claim()
        hold = self._add_hold(claim, self.node_f, cpus=8, memory_mb=8192,
                              disk_gb=80, instance=self.instances['i1'])
        self._add_hold(claim, self.node_a, cpus=2, memory_mb=2048,
                       disk_gb=20)

        self._reconcile()

        self.assertNotIn(self.node_f, self._capacity_rows())
        self.assertEqual((2, 2048, 20), self._held(self.node_a))
        row = self._hold_rows()[hold]
        self.assertEqual(self.node_f, row.node_uuid)
        self.assertEqual(8, row.cpus)
        self.assertEqual(str(self.instances['i1']), str(row.instance_uuid))

    def test_a_pass_does_not_zero_the_counters_of_a_node_with_holds(self):
        # The failure this suite exists for. A join that compares the
        # two uuid forms, or that transforms a form that needed no
        # transforming, matches nothing; the fold reads no rows as "no
        # node holds anything" and a pass which reports complete
        # success overwrites the bookings it was meant to total. Only a
        # real server can tell that apart from a working join.
        claim = self._active_claim()
        self._add_hold(claim, self.node_a, cpus=4, memory_mb=4096,
                       disk_gb=40)

        self._reconcile()

        held = self._held(self.node_a)
        self.assertNotEqual(
            (0, 0, 0), held,
            'the fold returned nothing for a node holding a booking')
        self.assertEqual((4, 4096, 40), held)

        # And a second pass, which takes the upsert's ON DUPLICATE KEY
        # UPDATE path rather than its INSERT path, must not undo it.
        self._reconcile()
        self.assertEqual((4, 4096, 40), self._held(self.node_a))

    def test_wrong_counters_are_corrected_by_a_pass(self):
        # Recompute rather than adjust is what makes these counters
        # trustworthy: whatever a crash between two writes, a double
        # count or a lost decrement left behind, the next pass states
        # the truth. A pass that adjusted instead would read 103 here.
        claim = self._active_claim()
        self._add_hold(claim, self.node_a, cpus=3, memory_mb=3072,
                       disk_gb=30)
        self._reconcile()
        self._set_held(self.node_a, 100, 100000, 1000)

        self._reconcile()

        self.assertEqual((3, 3072, 30), self._held(self.node_a))

        # The other direction too: counters that claim nothing is
        # booked when something is.
        self._set_held(self.node_a, 0, 0, 0)
        self._reconcile()
        self.assertEqual((3, 3072, 30), self._held(self.node_a))

    def test_limit_disk_gb_is_unchanged_by_booked_disk(self):
        # limit_disk_gb is the recomputed drawdown plus the headroom
        # the filesystem reports. If booked disk entered that drawdown
        # the limit would rise by exactly the bookings, and the guard
        # ``used + held + request <= limit`` would collapse into
        # ``request <= headroom`` -- handing every booked gigabyte out
        # a second time. The figure below is the same one
        # test_limits_match_the_scheduler_arithmetic asserts with
        # nothing booked at all.
        claim = self._active_claim()
        self._add_hold(claim, self.node_a, cpus=1, memory_mb=1024,
                       disk_gb=4000)

        by_node = self._by_node(self._reconcile())

        self.assertEqual(33 + 480, by_node[str(self.node_a)]['limit_disk_gb'])
        self.assertEqual(4000, self._held(self.node_a)[2])
        self.assertEqual(
            33 + 480, self._capacity_rows()[self.node_a].limit_disk_gb)

    def test_orphaned_metrics_row_never_gets_a_row(self):
        # A node_metrics row that has outlived its node's static and
        # state rows looks like a fresh hypervisor with good capacity
        # columns: there is nothing left to mark it inactive. If
        # existence in the nodes table gated only removal and not
        # creation, this would get a row on the first pass and then be
        # in both previous and metrics_rows forever, so no removal
        # condition would ever fire and its limits would sit in the
        # cluster totals permanently.
        orphan = uuid4()
        metrics_t = mariadb._get_node_metrics_table()
        with self.engine.connect() as conn:
            self._insert(conn, metrics_t, node_uuid=orphan,
                         cpu_schedulable=128, memory_max=65536,
                         memory_reserved_mb=2048,
                         disk_free_instances=500 * GiB,
                         disk_reservation_gb=20, metrics_json={},
                         is_hypervisor=True, timestamp=self.now)
            conn.commit()

        first = self._reconcile()
        self.assertNotIn(str(orphan),
                         [n['node_uuid'] for n in first['nodes']])
        self.assertEqual(48 + 96, first['cluster']['total_cpus'])

        # And it does not creep in on a later pass either.
        second = self._reconcile()
        self.assertNotIn(str(orphan),
                         [n['node_uuid'] for n in second['nodes']])

        capacity_t = mariadb._get_scheduler_node_capacity_table()
        with self.engine.connect() as conn:
            rows = conn.execute(sa.select(capacity_t)).fetchall()
        self.assertNotIn(orphan, [r.node_uuid for r in rows])

    def test_stateless_node_never_gets_a_row(self):
        # The orphaned-state sibling of the orphaned-metrics case above:
        # a node with a nodes row and fresh hypervisor metrics but no
        # object_states row at all. The scheduler cannot see it --
        # Nodes([], prefilter='active') resolves through
        # get_objects_by_state, which only returns objects that have a
        # state row -- and stateless zombies are a real condition (the
        # orphan reconciler exists for them). A subtractive
        # NOT-IN-the-active-set filter put this node in neither the
        # active nor the inactive set, so it slipped through and its
        # limits were summed into the cluster totals.
        stateless = uuid4()
        nodes_t = mariadb._get_nodes_table()
        metrics_t = mariadb._get_node_metrics_table()
        with self.engine.connect() as conn:
            self._insert(conn, nodes_t, uuid=stateless,
                         fqdn=f'node-{str(stateless)[:8]}')
            self._insert(conn, metrics_t, node_uuid=stateless,
                         cpu_schedulable=128, memory_max=65536,
                         memory_reserved_mb=2048,
                         disk_free_instances=500 * GiB,
                         disk_reservation_gb=20, metrics_json={},
                         is_hypervisor=True, timestamp=self.now)
            conn.commit()

        first = self._reconcile()
        self.assertNotIn(str(stateless),
                         [n['node_uuid'] for n in first['nodes']])
        self.assertEqual(48 + 96, first['cluster']['total_cpus'])

        # And it does not creep in on a later pass either.
        second = self._reconcile()
        self.assertNotIn(str(stateless),
                         [n['node_uuid'] for n in second['nodes']])

        capacity_t = mariadb._get_scheduler_node_capacity_table()
        with self.engine.connect() as conn:
            rows = conn.execute(sa.select(capacity_t)).fetchall()
        self.assertNotIn(stateless, [r.node_uuid for r in rows])

    def test_missing_metrics_row_loses_the_capacity_row(self):
        # sf-resources deletes its own node's node_metrics rows at
        # daemon startup, before the first upsert, so a resources
        # daemon that dies in that window leaves a live, active,
        # sentinel-reporting node with no metrics row at all. The
        # freshness filter must treat "no row" like "stale row": the
        # capacity row is removed rather than being rewritten with its
        # last-known limits forever. (An earlier draft subtracted a
        # stale set instead of intersecting with a fresh set, and a
        # node with no row was in neither.)
        first = self._reconcile()
        self.assertIn(str(self.node_a),
                      [n['node_uuid'] for n in first['nodes']])

        metrics_t = mariadb._get_node_metrics_table()
        with self.engine.connect() as conn:
            conn.execute(sa.delete(metrics_t).where(
                metrics_t.c.node_uuid == self.node_a))
            conn.commit()

        second = self._reconcile()
        self.assertNotIn(str(self.node_a),
                         [n['node_uuid'] for n in second['nodes']])
        self.assertEqual(1, second['nodes_removed'])
        self.assertEqual(96, second['cluster']['total_cpus'])

        capacity_t = mariadb._get_scheduler_node_capacity_table()
        with self.engine.connect() as conn:
            rows = conn.execute(sa.select(capacity_t)).fetchall()
        self.assertNotIn(self.node_a, [r.node_uuid for r in rows])

    def test_capacity_rows_are_removed_when_a_node_stops_qualifying(self):
        self._reconcile()
        capacity_t = mariadb._get_scheduler_node_capacity_table()
        states_t = mariadb._get_object_states_table()

        # node_a goes to error, exactly as the node-health cascade would
        # leave it.
        with self.engine.connect() as conn:
            conn.execute(sa.update(states_t).where(sa.and_(
                states_t.c.object_type == ObjectType.NODE,
                states_t.c.object_uuid == str(self.node_a)
            )).values(state_value='error', update_time=time.time()))
            conn.commit()

        result = self._reconcile()
        self.assertEqual([str(self.node_b)],
                         [n['node_uuid'] for n in result['nodes']])
        self.assertEqual(1, result['nodes_removed'])
        with self.engine.connect() as conn:
            rows = conn.execute(sa.select(capacity_t)).fetchall()
        self.assertEqual([self.node_b], [r.node_uuid for r in rows])
        # And its capacity is out of the cluster totals.
        self.assertEqual(96, result['cluster']['total_cpus'])

    # Bookings on a node which loses its capacity row.
    #
    # A booking on a node that has left service is charged to nothing,
    # because the fold only asks about the nodes the pass writes.
    # Either it moves to a node that can still keep the promise or it
    # is displaced -- booked on no node, still room inside its claim,
    # reported, and never re-tried by the server.
    #
    # A mocked connection cannot show the parts that matter here. It
    # answers the read with whatever rows the test handed it whatever
    # the predicate says, so it cannot show that the NULL instance_uuid
    # filter and the guarded move really do leave a consumed booking
    # alone; it reports whatever rowcount the fixture chose, so it
    # cannot show that the move matched a real row; and it cannot show
    # that the counters the pass writes and the counters the next pass
    # recomputes from the moved rows agree, which is the only thing
    # that makes the arithmetic trustworthy.

    def _leave_service(self, node):
        """Take a node out of service as the node-health cascade would."""
        states_t = mariadb._get_object_states_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(states_t).where(sa.and_(
                states_t.c.object_type == ObjectType.NODE,
                states_t.c.object_uuid == str(node)
            )).values(state_value='error', update_time=time.time()))
            conn.commit()

    def _age_metrics(self, node, seconds):
        """Make a node's metrics row this many seconds old."""
        metrics_t = mariadb._get_node_metrics_table()
        with self.engine.connect() as conn:
            conn.execute(sa.update(metrics_t).where(
                metrics_t.c.node_uuid == node).values(
                    timestamp=self.now - seconds))
            conn.commit()

    def _holds_on_nodes_without_a_capacity_row(self):
        """The invariant this step exists to create, as a set difference.

        A property of the result rather than of the algorithm: whatever
        route a booking took, no hold row may name a node that has no
        capacity row once a pass has finished.
        """
        booked = {row.node_uuid for row in self._hold_rows().values()
                  if row.node_uuid is not None}
        return booked - set(self._capacity_rows())

    def test_a_departing_nodes_booking_is_re_placed_and_credited(self):
        claim = self._active_claim()
        hold = self._add_hold(claim, self.node_a, cpus=4, memory_mb=4096,
                              disk_gb=40)
        self._reconcile()
        self.assertEqual((4, 4096, 40), self._held(self.node_a))
        self.assertEqual((0, 0, 0), self._held(self.node_b))

        self._leave_service(self.node_a)
        result = self._reconcile()

        self.assertEqual([], result['displaced_holds'])
        self.assertEqual([{
            'hold': str(hold), 'claim': str(claim), 'namespace': 'ci-1',
            'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
            'left_node': str(self.node_a), 'node': str(self.node_b),
        }], result['replaced_holds'])

        self.assertEqual(self.node_b, self._hold_rows()[hold].node_uuid)
        # The destination's counters rise by exactly the booking's
        # size, and the node that left has no row to carry it.
        self.assertEqual((4, 4096, 40), self._held(self.node_b))
        self.assertNotIn(self.node_a, self._capacity_rows())
        self.assertEqual(set(), self._holds_on_nodes_without_a_capacity_row())

    def test_a_re_placement_agrees_with_the_next_passs_own_fold(self):
        # The credit is an increment on a counter the same pass has
        # just stated from the fold, and the fold still groups the
        # booking under the node it is leaving. If the two disagree the
        # next pass silently corrects it, which is how a wrong credit
        # hides -- so the pass after is where the arithmetic is proved.
        claim = self._active_claim()
        self._add_hold(claim, self.node_a, cpus=4, memory_mb=4096,
                       disk_gb=40)
        self._reconcile()
        self._leave_service(self.node_a)
        self._reconcile()

        second = self._reconcile()
        self.assertEqual([], second['replaced_holds'])
        self.assertEqual([], second['displaced_holds'])
        self.assertEqual((4, 4096, 40), self._held(self.node_b))

    def test_a_booking_that_fits_nowhere_is_displaced(self):
        claim = self._active_claim()
        before = self._claims_by_namespace()['ci-1']
        hold = self._add_hold(claim, self.node_a, cpus=1000,
                              memory_mb=4096, disk_gb=40)
        self._reconcile()
        self._leave_service(self.node_a)
        result = self._reconcile()

        self.assertEqual([], result['replaced_holds'])
        self.assertEqual([str(hold)],
                         [h['hold'] for h in result['displaced_holds']])
        self.assertEqual('', result['displaced_holds'][0]['node'])
        self.assertEqual(str(self.node_a),
                         result['displaced_holds'][0]['left_node'])

        # Booked on no node, and still room inside its claim: the
        # holder is owed it until the holder gives it back.
        row = self._hold_rows()[hold]
        self.assertIsNone(row.node_uuid)
        self.assertEqual(1000, row.cpus)
        after = self._claims_by_namespace()['ci-1']
        self.assertEqual(
            (before.limit_cpus, before.limit_memory_mb, before.limit_disk_gb),
            (after.limit_cpus, after.limit_memory_mb, after.limit_disk_gb))
        self.assertEqual(set(), self._holds_on_nodes_without_a_capacity_row())

    def test_no_booking_names_a_node_without_a_capacity_row(self):
        # One pass that both re-places and displaces, which is the case
        # the invariant has to survive: it is a property of the result,
        # so it holds whichever route each booking took.
        claim = self._active_claim()
        fits = self._add_hold(claim, self.node_a, cpus=4, memory_mb=4096,
                              disk_gb=40)
        does_not = self._add_hold(claim, self.node_a, cpus=1000,
                                  memory_mb=4096, disk_gb=40)
        self._reconcile()
        self._leave_service(self.node_a)
        result = self._reconcile()

        self.assertEqual([str(fits)],
                         [h['hold'] for h in result['replaced_holds']])
        self.assertEqual([str(does_not)],
                         [h['hold'] for h in result['displaced_holds']])
        self.assertEqual(set(), self._holds_on_nodes_without_a_capacity_row())
        # And the pass that follows has nothing left to do.
        again = self._reconcile()
        self.assertEqual([], again['replaced_holds'])
        self.assertEqual([], again['displaced_holds'])

    def test_a_booking_stranded_on_an_unsized_node_is_re_placed(self):
        # The state a guarded move that loses its race leaves behind:
        # the booking stays on the departing node and the same
        # transaction deletes that node's capacity row, so a trigger
        # that only asked about this pass's removal set would never look
        # at it again -- the node cannot appear in a removal set
        # computed from rows that no longer exist. node_f is an errored
        # hypervisor and so never holds a capacity row, which is that
        # state exactly.
        claim = self._active_claim()
        hold = self._add_hold(claim, self.node_f, cpus=4, memory_mb=4096,
                              disk_gb=40)
        self.assertNotIn(self.node_f, self._capacity_rows())

        result = self._reconcile()

        [replaced] = result['replaced_holds']
        self.assertEqual(
            {'hold': str(hold), 'claim': str(claim), 'namespace': 'ci-1',
             'cpus': 4, 'memory_mb': 4096, 'disk_gb': 40,
             'left_node': str(self.node_f), 'node': replaced['node']},
            replaced)
        # The destination is whichever surviving node the ledger chose,
        # read out of the reply rather than predicted here: which node
        # has the most room is _hold_replacement_destination()'s own
        # arithmetic over limits this pass derived from the metrics, and
        # a test that named one would be asserting against its own copy
        # of that derivation. What this test is about is that the
        # booking moved at all, and onto a node that has a row.
        destination = UUID(replaced['node'])
        self.assertIn(destination, self._capacity_rows())
        self.assertEqual(destination, self._hold_rows()[hold].node_uuid)
        self.assertEqual((4, 4096, 40), self._held(destination))
        self.assertEqual(set(), self._holds_on_nodes_without_a_capacity_row())

    def test_a_stranded_booking_that_fits_nowhere_is_displaced(self):
        # And becomes visible: a booking on a node with no capacity row
        # is invisible to the standing displaced read, because that asks
        # for bookings on *no* node. Displacing it is what puts it in
        # front of the holder who has to act on it.
        claim = self._active_claim()
        hold = self._add_hold(claim, self.node_f, cpus=1000,
                              memory_mb=4096, disk_gb=40)

        result = self._reconcile()

        self.assertEqual([], result['replaced_holds'])
        self.assertEqual([str(hold)],
                         [h['hold'] for h in result['displaced_holds']])
        self.assertEqual(str(self.node_f),
                         result['displaced_holds'][0]['left_node'])
        row = self._hold_rows()[hold]
        self.assertIsNone(row.node_uuid)
        self.assertEqual(self.node_f, row.displaced_from)
        [standing] = mariadb._direct_get_displaced_claim_holds()
        self.assertEqual(str(hold), standing['hold'])
        self.assertEqual(str(self.node_f), standing['left_node'])

    def test_an_ordinary_pass_moves_nothing_and_repeats_nothing(self):
        # The repair asks a standing question on every pass rather than
        # only on one with removals, so the pass every cluster runs all
        # day has to answer it with silence: every booking is on a node
        # that has a capacity row, including one this pass has just
        # created the row for.
        claim = self._active_claim()
        self._add_hold(claim, self.node_a, cpus=4, memory_mb=4096,
                       disk_gb=40)

        first = self._reconcile()
        second = self._reconcile()

        for result in (first, second):
            self.assertEqual([], result['replaced_holds'])
            self.assertEqual([], result['displaced_holds'])
        self.assertEqual(set(), self._holds_on_nodes_without_a_capacity_row())

    def test_a_consumed_booking_on_a_departing_node_is_untouched(self):
        # Its request is in that node's used_* and its instance is
        # still on the node. Moving the booking out from under the
        # instance would decouple the two; the instance's own fate --
        # the cleaner, a restore, a delete -- is what moves it.
        claim = self._active_claim()
        hold = self._add_hold(claim, self.node_a, cpus=8, memory_mb=8192,
                              disk_gb=80, instance=self.instances['i1'])
        self._reconcile()
        before = dict(self._hold_rows()[hold]._mapping)

        self._leave_service(self.node_a)
        result = self._reconcile()

        self.assertEqual([], result['replaced_holds'])
        self.assertEqual([], result['displaced_holds'])
        self.assertEqual(before, dict(self._hold_rows()[hold]._mapping))

    def test_the_largest_booking_is_re_placed_first(self):
        # node_b has 88 vCPUs free (96 less i3's 8), so it has room for
        # one of these and not both. Largest first means the larger one
        # gets the room: a first-fit-decreasing walk loses the fewest
        # bookings. Any other order -- smallest first, newest first --
        # hands the last slot to the booking that needed it least and
        # displaces the one that is hardest to place again.
        claim = self._active_claim()
        smaller = self._add_hold(claim, self.node_a, cpus=50,
                                 memory_mb=4096, disk_gb=40)
        larger = self._add_hold(claim, self.node_a, cpus=60,
                                memory_mb=4096, disk_gb=40)
        self._reconcile()
        self._leave_service(self.node_a)
        result = self._reconcile()

        self.assertEqual([str(larger)],
                         [h['hold'] for h in result['replaced_holds']])
        self.assertEqual([str(smaller)],
                         [h['hold'] for h in result['displaced_holds']])
        self.assertEqual(self.node_b, self._hold_rows()[larger].node_uuid)
        self.assertIsNone(self._hold_rows()[smaller].node_uuid)

    def test_two_equal_bookings_are_re_placed_oldest_first(self):
        # The same single slot, contested by two bookings of one size.
        # It goes to the one held longest, which is the mirror of the
        # shrink rule: a shrink gives back the newest and a
        # re-placement saves the oldest.
        claim = self._active_claim()
        older = self._add_hold(claim, self.node_a, cpus=60,
                               memory_mb=4096, disk_gb=40)
        newer = self._add_hold(claim, self.node_a, cpus=60,
                               memory_mb=4096, disk_gb=40)
        self._reconcile()
        self.assertLess(self._hold_rows()[older].created_at,
                        self._hold_rows()[newer].created_at,
                        'the fixture did not produce two distinct '
                        'microsecond timestamps')

        self._leave_service(self.node_a)
        result = self._reconcile()

        self.assertEqual([str(older)],
                         [h['hold'] for h in result['replaced_holds']])
        self.assertEqual([str(newer)],
                         [h['hold'] for h in result['displaced_holds']])

    def test_metrics_stale_for_one_cadence_move_nothing(self):
        # The freshness window is fifteen minutes and the pass runs
        # every five, so a node that misses a metrics upsert or two has
        # not left service and its holder's bookings must not move. A
        # window tightened to one cadence would displace a holder's
        # bookings for a momentary gap.
        claim = self._active_claim()
        hold = self._add_hold(claim, self.node_a, cpus=4, memory_mb=4096,
                              disk_gb=40)
        self._reconcile()

        self._age_metrics(
            self.node_a, mariadb.RECONCILE_METRICS_MAX_AGE_SECONDS - 300)
        result = self._reconcile()

        self.assertEqual([], result['replaced_holds'])
        self.assertEqual([], result['displaced_holds'])
        self.assertIn(self.node_a, self._capacity_rows())
        self.assertEqual(self.node_a, self._hold_rows()[hold].node_uuid)
        self.assertEqual((4, 4096, 40), self._held(self.node_a))

    def test_metrics_stale_past_the_window_move_the_bookings(self):
        # The other side of the same threshold, so the pair says what
        # the window is for rather than only that it exists.
        claim = self._active_claim()
        hold = self._add_hold(claim, self.node_a, cpus=4, memory_mb=4096,
                              disk_gb=40)
        self._reconcile()

        self._age_metrics(
            self.node_a, mariadb.RECONCILE_METRICS_MAX_AGE_SECONDS + 300)
        result = self._reconcile()

        self.assertEqual([str(self.node_b)],
                         [h['node'] for h in result['replaced_holds']])
        self.assertEqual(self.node_b, self._hold_rows()[hold].node_uuid)
        self.assertEqual(set(), self._holds_on_nodes_without_a_capacity_row())

    def test_a_node_with_no_capacity_row_is_not_a_destination(self):
        # node_g is degraded -- which is an active state -- with stale
        # metrics, so it never holds a capacity row at all. On the
        # ledger it looks like the roomiest node in the cluster, and a
        # booking moved onto it would be charged to nothing: the very
        # condition this pass exists to end. So the booking goes to
        # node_b, which has a row and less room.
        claim = self._active_claim()
        hold = self._add_hold(claim, self.node_a, cpus=4, memory_mb=4096,
                              disk_gb=40)
        self._reconcile()
        self.assertNotIn(self.node_g, self._capacity_rows())

        self._leave_service(self.node_a)
        result = self._reconcile()

        self.assertEqual([str(self.node_b)],
                         [h['node'] for h in result['replaced_holds']])
        self.assertEqual(self.node_b, self._hold_rows()[hold].node_uuid)
        self.assertEqual(set(), self._holds_on_nodes_without_a_capacity_row())

    # Overbooking, and the standing report of what is displaced.
    #
    # Both are read off the counters a pass computes from ground truth,
    # so a mocked fixture can only show what the pass does with figures
    # a test chose. What has to be proved against a real server is that
    # the fold and the limit arithmetic really do produce the condition
    # these report -- in particular where the boundary falls, since a
    # node exactly at its limit is not overbooked and the difference is
    # one character in the comparison.

    def _room_for_one_more_vcpu(self):
        """What is free in node_a's vCPU dimension, after a pass.

        Derived from the row the pass has just written rather than from
        the fixture's own arithmetic: the limits come from the metrics
        through the overcommit ratios, so a test that hardcoded them
        would be asserting against its own copy of that derivation.
        """
        self._reconcile()
        row = self._capacity_rows()[self.node_a]
        return row.limit_cpus - row.used_cpus - row.held_cpus

    def test_a_node_exactly_at_its_vcpu_limit_is_not_overbooked(self):
        # The guard admits used + held + request <= limit, so a node
        # with nothing free refuses the next create without anything
        # having been committed twice.
        claim = self._active_claim()
        self._add_hold(claim, self.node_a, cpus=self._room_for_one_more_vcpu(),
                       memory_mb=0, disk_gb=0)
        result = self._reconcile()

        row = self._capacity_rows()[self.node_a]
        self.assertEqual(row.limit_cpus, row.used_cpus + row.held_cpus)
        self.assertEqual([], result['overbooked_nodes'])

    def test_one_vcpu_past_the_limit_is_reported(self):
        # The other side of the same threshold, so the pair says where
        # the boundary is rather than only that a figure over it is
        # reported.
        claim = self._active_claim()
        self._add_hold(
            claim, self.node_a, cpus=self._room_for_one_more_vcpu() + 1,
            memory_mb=0, disk_gb=0)
        result = self._reconcile()

        self.assertEqual(
            [{'node_uuid': str(self.node_a), 'dimensions': ['cpus']}],
            result['overbooked_nodes'])

    def test_an_overbooking_is_recorded_and_not_corrected(self):
        # Ground truth wins: the counters say what the fold says, so
        # the next read sees the overbooking rather than a figure
        # clamped to make the ledger look consistent -- and no booking
        # is displaced for it, because that would punish a holder for
        # somebody else's domain.
        claim = self._active_claim()
        over = self._room_for_one_more_vcpu() + 10
        hold = self._add_hold(claim, self.node_a, cpus=over, memory_mb=0,
                              disk_gb=0)
        result = self._reconcile()

        self.assertEqual(1, len(result['overbooked_nodes']))
        self.assertEqual([], result['displaced_holds'])
        self.assertEqual([], result['replaced_holds'])
        row = self._capacity_rows()[self.node_a]
        self.assertEqual(over, row.held_cpus)
        self.assertLess(row.limit_cpus, row.used_cpus + row.held_cpus)
        self.assertEqual(self.node_a, self._hold_rows()[hold].node_uuid)
        # And it is still reported on the pass after, because nothing
        # has changed to clear it.
        self.assertEqual(1, len(self._reconcile()['overbooked_nodes']))

    def test_a_displaced_booking_is_reported_by_the_standing_read(self):
        # The report GET /admin/resources publishes, held against the
        # pass that produced the state: a displacement is standing
        # state until its holder books again, so it is asked of the
        # table rather than read out of one pass's reply, and the two
        # are deliberately one shape.
        claim = self._active_claim()
        hold = self._add_hold(claim, self.node_a, cpus=1000,
                              memory_mb=4096, disk_gb=40)
        self._reconcile()
        self._leave_service(self.node_a)
        result = self._reconcile()

        [displaced] = result['displaced_holds']
        standing = mariadb._direct_get_displaced_claim_holds()
        self.assertEqual(1, len(standing))
        # Identical, field for field, including the node the booking
        # left: the pass names it from what it is doing, the standing
        # read from the displaced_from that same statement wrote, and a
        # report an operator acts on must not depend on which of the
        # two they happened to read.
        self.assertEqual(str(self.node_a), displaced['left_node'])
        self.assertEqual(displaced, standing[0])
        self.assertEqual(str(hold), standing[0]['hold'])
        self.assertEqual(self.node_a, self._hold_rows()[hold].displaced_from)

    def test_a_re_placement_leaves_no_node_it_had_left(self):
        # The other half of the pair. A booking re-booked onto a node
        # with room must not go on naming a node it left: the same
        # statement that sets node_uuid clears displaced_from, so a
        # booking displaced, re-booked onto a returning node and
        # displaced again names the node it left most recently.
        claim = self._active_claim()
        hold = self._add_hold(claim, self.node_a, cpus=4, memory_mb=4096,
                              disk_gb=40)
        self._reconcile()
        self._leave_service(self.node_a)
        result = self._reconcile()

        self.assertEqual([str(hold)],
                         [h['hold'] for h in result['replaced_holds']])
        row = self._hold_rows()[hold]
        self.assertEqual(self.node_b, row.node_uuid)
        self.assertIsNone(row.displaced_from)
        self.assertEqual([], mariadb._direct_get_displaced_claim_holds())

    def test_a_booking_still_on_a_node_is_not_displaced(self):
        # The read's whole predicate, asserted negatively: a booking
        # with a node is defending a slot and is nobody's problem.
        claim = self._active_claim()
        self._add_hold(claim, self.node_a, cpus=4, memory_mb=4096,
                       disk_gb=40)
        self._reconcile()
        self.assertEqual([], mariadb._direct_get_displaced_claim_holds())
