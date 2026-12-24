# Copyright 2026 Michael Still and contributors
"""Live-MariaDB test for the entry, chunk and namespace deletes.

sqlite cannot show that the CHAR(32) uuid binds match real rows, nor
which index MariaDB reads for the namespace delete -- the one access
path in this table which leads with ``namespace``, and the reason the
third secondary index is there at all.

DESTRUCTIVE: tables in the target database are dropped during cleanup.
Never point SF_MARIADB_TEST_DSN at a real deployment. The
test_mariadb_*_live modules share one database, so they must be run
serially -- ``stestr run --serial``, as CI does.
"""

import os
import unittest
from unittest import mock
from uuid import uuid4

import sqlalchemy as sa

from shakenfist import mariadb
from shakenfist.tests import base


DSN_ENV = 'SF_MARIADB_TEST_DSN'

TEST_TABLES = [
    'blob_chunks',
    'blob_entries',
    'schema_versions',
]


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class BlobEntryDeleteLiveTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.engine = sa.create_engine(os.environ[DSN_ENV])
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self._drop_tables)
        self._drop_tables()

        mariadb._ensure_schema_versions_table(self.engine)
        mariadb._ensure_blob_entries_schema(self.engine)
        mariadb._ensure_blob_chunks_schema(self.engine)

        patcher = mock.patch('shakenfist.mariadb._get_engine',
                             return_value=self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _drop_tables(self):
        with self.engine.connect() as conn:
            for table in TEST_TABLES:
                conn.execute(sa.text(f'DROP TABLE IF EXISTS {table}'))
            conn.commit()

    def _add_entry(self, container, namespace, name, member):
        with self.engine.begin() as conn:
            conn.execute(mariadb._get_blob_entries_table().insert().values(
                container_blob_uuid=container, namespace=namespace,
                name=name, member_blob_uuid=member,
                offset=0, length=1024, created_at=1000.0))

    def _add_chunk(self, blob, offset, chunk):
        with self.engine.begin() as conn:
            conn.execute(mariadb._get_blob_chunks_table().insert().values(
                blob_uuid=blob, offset=offset, length=1024,
                chunk_blob_uuid=chunk))

    def _entry_count(self):
        table = mariadb._get_blob_entries_table()
        with self.engine.connect() as conn:
            return conn.execute(
                sa.select(sa.func.count()).select_from(table)).scalar_one()

    def _chunk_count(self):
        table = mariadb._get_blob_chunks_table()
        with self.engine.connect() as conn:
            return conn.execute(
                sa.select(sa.func.count()).select_from(table)).scalar_one()

    def _explain(self, call):
        """The EXPLAIN of the one statement ``call`` sends, as a plan."""
        statements = []

        @sa.event.listens_for(self.engine, 'before_cursor_execute')
        def _capture(conn, cursor, statement, parameters, context, many):
            statements.append((statement, parameters))

        try:
            result = call()
        finally:
            sa.event.remove(self.engine, 'before_cursor_execute', _capture)

        self.assertEqual(1, len(statements), statements)
        statement, parameters = statements[-1]
        with self.engine.connect() as conn:
            plan = conn.exec_driver_sql(
                f'EXPLAIN {statement}', parameters).mappings().all()
        return result, plan

    def test_the_binds_match_rows_on_both_sides_of_an_entry(self):
        # The uuid columns are CHAR(32) hex: a bind which reached them in
        # any other spelling would match no rows, and the delete would
        # report a success which removed nothing.
        container = uuid4()
        member = uuid4()
        self._add_entry(container, 'one', 'disk1.vmdk', member)
        self._add_entry(container, 'two', 'disk1.vmdk', member)
        self._add_entry(uuid4(), 'one', 'disk1.vmdk', member)
        self._add_entry(uuid4(), 'one', 'other', uuid4())

        self.assertEqual(
            2, mariadb._direct_delete_blob_entries_for_blob(container))
        self.assertEqual(2, self._entry_count())

        self.assertEqual(
            1, mariadb._direct_delete_blob_entries_for_blob(member))
        self.assertEqual(1, self._entry_count())

    def test_the_binds_match_rows_for_a_chunk_delete(self):
        composite = uuid4()
        self._add_chunk(composite, 0, uuid4())
        self._add_chunk(composite, 1024, uuid4())
        self._add_chunk(uuid4(), 0, uuid4())

        self.assertEqual(
            2, mariadb._direct_delete_blob_chunks_for_blob(composite))
        self.assertEqual(1, self._chunk_count())

    def test_a_namespace_delete_reads_its_own_index(self):
        # Neither the primary key nor either other index leads with
        # namespace, so without idx_blob_entries_namespace this delete is
        # a table scan inside the namespace delete's transaction. Enough
        # rows that a scan is not the cheaper plan anyway.
        container = uuid4()
        for i in range(200):
            self._add_entry(container, 'kept', f'kept{i}', uuid4())
        for i in range(10):
            self._add_entry(container, 'doomed', f'doomed{i}', uuid4())

        deleted, plan = self._explain(
            lambda: mariadb._direct_delete_blob_entries_for_namespace(
                'doomed'))

        self.assertEqual(10, deleted)
        self.assertEqual(200, self._entry_count())
        keys = {row['table']: row['key'] for row in plan}
        self.assertEqual('idx_blob_entries_namespace', keys['blob_entries'])

    def test_an_entry_delete_reads_indexes_on_both_sides(self):
        # The two halves of the OR are served by the primary key and by
        # the member index. A plan with no key at all is the table scan
        # this test exists to refuse: this statement runs on every blob
        # deletion in the cluster.
        blob = uuid4()
        for i in range(200):
            self._add_entry(uuid4(), 'ns', f'name{i}', uuid4())
        self._add_entry(blob, 'ns', 'as-container', uuid4())
        self._add_entry(uuid4(), 'ns', 'as-member', blob)

        deleted, plan = self._explain(
            lambda: mariadb._direct_delete_blob_entries_for_blob(blob))

        self.assertEqual(2, deleted)
        self.assertEqual(200, self._entry_count())
        for row in plan:
            self.assertIsNotNone(row['key'], plan)
