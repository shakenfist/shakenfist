# Copyright 2026 Michael Still and contributors
"""Live-MariaDB test for the entry and chunk reference count terms.

sqlite cannot show that the CHAR(32) uuid binds match real rows, nor
which index MariaDB reads for a term taken on every blob deletion
decision.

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
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.relationship_types import RelationshipType
from shakenfist.tests import base


DSN_ENV = 'SF_MARIADB_TEST_DSN'

TEST_TABLES = [
    'blob_chunks',
    'blob_entries',
    'object_references',
    'schema_versions',
]


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class BlobReferenceCountLiveTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.engine = sa.create_engine(os.environ[DSN_ENV])
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self._drop_tables)
        self._drop_tables()

        mariadb._ensure_schema_versions_table(self.engine)
        mariadb._ensure_object_references_schema(self.engine)
        mariadb._ensure_blob_entries_schema(self.engine)
        mariadb._ensure_blob_chunks_schema(self.engine)

        patcher = mock.patch('shakenfist.mariadb._get_engine',
                             return_value=self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.container = uuid4()
        self.member = uuid4()

    def _drop_tables(self):
        with self.engine.connect() as conn:
            for table in TEST_TABLES:
                conn.execute(sa.text(f'DROP TABLE IF EXISTS {table}'))
            conn.commit()

    def _add_entry(self, name, container=None, member=None, namespace='ns'):
        with self.engine.begin() as conn:
            conn.execute(mariadb._get_blob_entries_table().insert().values(
                container_blob_uuid=container or self.container,
                namespace=namespace, name=name,
                member_blob_uuid=member or self.member,
                offset=0, length=1024, created_at=1000.0))

    def _add_chunk(self, offset, blob=None, chunk=None):
        with self.engine.begin() as conn:
            conn.execute(mariadb._get_blob_chunks_table().insert().values(
                blob_uuid=blob or self.container, offset=offset,
                length=1024, chunk_blob_uuid=chunk or self.member))

    def _count(self, target_uuid, exclude_relationships=None):
        return mariadb._direct_count_references_to(
            ObjectType.BLOB, target_uuid, exclude_relationships)

    def test_a_member_entry_counts_and_the_container_does_not(self):
        # The uuid binds are the point: these columns are CHAR(32) hex,
        # and a bind which reached them in any other spelling would match
        # no rows at all, which is a count of zero and a deleted blob.
        self._add_entry('disk1.vmdk')
        self._add_entry('disk2.vmdk')

        self.assertEqual(2, self._count(self.member))
        self.assertEqual(0, self._count(self.container))

    def test_a_chunk_counts_against_the_blob_it_names(self):
        self._add_chunk(0)

        self.assertEqual(1, self._count(self.member))
        self.assertEqual(0, self._count(self.container))

    def test_the_count_sums_references_entries_and_chunks(self):
        mariadb._direct_record_relationship(
            ObjectType.INSTANCE, uuid4(), RelationshipType.DISK, '0',
            ObjectType.BLOB, self.member)
        self._add_entry('one')
        self._add_chunk(0)

        self.assertEqual(3, self._count(self.member))

    def test_excluding_locations_leaves_an_entry_counting(self):
        mariadb._direct_record_relationship(
            ObjectType.NODE, 'node1.example.com',
            RelationshipType.BLOB_LOCATION, None,
            ObjectType.BLOB, self.member)
        self._add_entry('kept')

        self.assertEqual(2, self._count(self.member))
        self.assertEqual(
            1,
            self._count(self.member,
                        exclude_relationships=[RelationshipType.BLOB_LOCATION]))

    def test_the_terms_read_their_indexes(self):
        # This term is taken on every blob deletion decision, by both
        # reapers, for every blob. Served by a table scan it would be on
        # the hot path of the whole cluster's garbage collection.
        for _ in range(50):
            self._add_entry('one', container=uuid4())
            self._add_chunk(0, blob=uuid4())

        statements = []

        @sa.event.listens_for(self.engine, 'before_cursor_execute')
        def _capture(conn, cursor, statement, parameters, context, many):
            statements.append((statement, parameters))

        self.assertEqual(100, self._count(self.member))

        self.assertEqual(1, len(statements))
        statement, parameters = statements[-1]
        with self.engine.connect() as conn:
            plan = conn.exec_driver_sql(
                f'EXPLAIN {statement}', parameters).mappings().all()

        keys = {row['table']: row['key'] for row in plan}
        self.assertEqual('idx_blob_entries_member', keys['blob_entries'])
        self.assertEqual('idx_blob_chunks_chunk_blob_uuid',
                         keys['blob_chunks'])
