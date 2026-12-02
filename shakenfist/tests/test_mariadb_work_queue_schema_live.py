# Copyright 2026 Michael Still and contributors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.

"""Live-MariaDB tests for the work_queue v3 migration.

These tests run only when SF_MARIADB_TEST_DSN points at a disposable
MariaDB database (CI provides one via tools/ci-enum-widening-test.sh,
which matches every test_mariadb_*_live.py module by regex; developers
can point at a local instance).

v3 adds ix_work_queue_unclaimed on (claimed_at, scheduled_at). The
table's only index led with queue_name, which neither reaper query
constrains -- the unclaimed report asks for every queue, because a
queue nobody enumerates is exactly the one nothing is draining -- so
both of them full scanned and the unclaimed query sorted the result as
well. Measured against this container at 125k rows that was 17.5ms
versus 0.3ms seeking, and at 654k rows 2.5-4.3 *seconds*: once the
filesort spills to disk the cost stops being linear in the depth, and
the pass runs every minute, heaviest exactly when the backlog it
exists to report is deep.

Only a real server can say any of that. The rest of the unit suite
runs against mocks, which cannot report which index the optimizer
picks, whether the ALTER is valid MariaDB, or that an existing
deployment is brought forward rather than left behind.

DESTRUCTIVE: tables in the target database are dropped during cleanup.
Never point SF_MARIADB_TEST_DSN at a real deployment.
"""

import os
import time
import unittest
from unittest import mock

import sqlalchemy as sa

from shakenfist import mariadb
from shakenfist.tests import base


DSN_ENV = 'SF_MARIADB_TEST_DSN'

TABLE = 'work_queue'

TEST_TABLES = [
    TABLE,
    'schema_versions',
]

INDEX = 'ix_work_queue_unclaimed'


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class WorkQueueSchemaMigrationLiveTestCase(base.ShakenFistTestCase):
    """Prove the v3 migration migrates, against a real MariaDB."""

    def setUp(self):
        super().setUp()
        self.engine = sa.create_engine(os.environ[DSN_ENV])
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self._drop_tables)

        self._drop_tables()

        mariadb._ensure_schema_versions_table(self.engine)
        mariadb._ensure_work_queue_schema(self.engine)

        # The direct accessors build their own engine from config,
        # which these tests have not set. Point them at ours, the way
        # the other live modules do.
        patcher = mock.patch('shakenfist.mariadb._get_engine',
                             return_value=self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _drop_tables(self):
        with self.engine.connect() as conn:
            for table in TEST_TABLES:
                conn.execute(sa.text(f'DROP TABLE IF EXISTS {table}'))
            conn.commit()

    def _index_columns(self, index_name):
        with self.engine.connect() as conn:
            rows = conn.execute(
                sa.text(
                    'SELECT COLUMN_NAME FROM information_schema.STATISTICS '
                    'WHERE TABLE_SCHEMA = DATABASE() '
                    'AND TABLE_NAME = :table_name '
                    'AND INDEX_NAME = :index_name '
                    'ORDER BY SEQ_IN_INDEX'),
                {'table_name': TABLE, 'index_name': index_name}).fetchall()
        return [r[0] for r in rows]

    def _rewind(self):
        """Make the database look like a v2 deployment."""
        with self.engine.connect() as conn:
            conn.execute(sa.text(
                f'ALTER TABLE {TABLE} DROP INDEX IF EXISTS {INDEX}'))
            conn.commit()
        mariadb._set_table_version(self.engine, TABLE, 2)

        self.assertEqual([], self._index_columns(INDEX))

    def _insert(self, queue_name, age, claimed):
        now = time.time()
        with self.engine.connect() as conn:
            conn.execute(
                sa.text(
                    f'INSERT INTO {TABLE} '
                    '(queue_name, scheduled_at, claimed_at, claimed_by, '
                    'attempts, payload, created_at) '
                    'VALUES (:q, :sched, :claimed_at, :claimed_by, 0, '
                    ':payload, :created)'),
                {'q': queue_name, 'sched': now - age,
                 'claimed_at': (now - 1.0) if claimed else None,
                 'claimed_by': 'worker-a' if claimed else None,
                 'payload': '{"operation_type": "artifact_op"}',
                 'created': now - age})
            conn.commit()

    def test_migration_from_v2_adds_the_index(self):
        self._rewind()
        self._insert('a-queue', age=900.0, claimed=False)

        result = mariadb._ensure_work_queue_schema(self.engine)

        self.assertTrue(result['migrated'])
        self.assertEqual(2, result['start_version'])
        # The constant has to have moved as well as the version row: a
        # gateway compares the two in verify_schema_versions().
        self.assertGreaterEqual(mariadb.WORK_QUEUE_VERSION, 3)
        self.assertEqual(mariadb.WORK_QUEUE_VERSION,
                         mariadb.EXPECTED_SCHEMA_VERSIONS[TABLE])
        self.assertEqual(mariadb.WORK_QUEUE_VERSION, result['end_version'])
        self.assertEqual(mariadb.WORK_QUEUE_VERSION,
                         mariadb._get_table_version(self.engine, TABLE))
        self.assertEqual(['claimed_at', 'scheduled_at'],
                         self._index_columns(INDEX))

        # And the pre-upgrade row is still there and still readable.
        rows, _more = mariadb._direct_work_queue_list_unclaimed(300.0, 20)
        self.assertEqual(['a-queue'], [r['queue_name'] for r in rows])

    def test_rerunning_the_migration_changes_nothing(self):
        result = mariadb._ensure_work_queue_schema(self.engine)

        self.assertFalse(result['migrated'])
        self.assertEqual(['claimed_at', 'scheduled_at'],
                         self._index_columns(INDEX))

    def test_a_fresh_install_has_the_index(self):
        # setUp already created the table from the Table definition
        # rather than through the migration, which is the path a new
        # deployment takes -- so the index has to be in the definition
        # too, not only in the ALTER.
        self.assertEqual(['claimed_at', 'scheduled_at'],
                         self._index_columns(INDEX))

    def test_the_unclaimed_query_seeks_rather_than_scans(self):
        # The point of the index. Without it the plan is ALL with a
        # filesort, whose cost grows with the whole table and stops
        # being linear once the sort spills to disk; with it the
        # ORDER BY is satisfied from the index so the LIMIT stops
        # after a page of entries.
        for i in range(200):
            self._insert(f'queue-{i % 12}', age=900.0 + i, claimed=i % 2 == 0)

        with self.engine.connect() as conn:
            plan = conn.execute(sa.text(
                'EXPLAIN SELECT id, queue_name, scheduled_at, payload, '
                'UNIX_TIMESTAMP(NOW(6)) - scheduled_at AS age_seconds '
                f'FROM {TABLE} WHERE claimed_at IS NULL '
                'AND scheduled_at <= UNIX_TIMESTAMP(NOW(6)) - 300 '
                'ORDER BY scheduled_at ASC LIMIT 21')).mappings().first()

        self.assertEqual(INDEX, plan['key'])
        self.assertNotIn('filesort', (plan['Extra'] or ''))

    def test_the_stuck_query_seeks_rather_than_scans(self):
        # The same index serves the stuck-row reaper, whose query is
        # the other half of the pair and names no queue either.
        for i in range(200):
            self._insert(f'queue-{i % 12}', age=900.0 + i, claimed=i % 2 == 0)

        with self.engine.connect() as conn:
            plan = conn.execute(sa.text(
                f'EXPLAIN SELECT id FROM {TABLE} '
                'WHERE claimed_at IS NOT NULL AND claimed_at <= 1 '
                'ORDER BY claimed_at ASC')).mappings().first()

        self.assertEqual(INDEX, plan['key'])
