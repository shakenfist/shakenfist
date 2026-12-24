# Copyright 2026 Michael Still and contributors
"""Live-MariaDB test for the blob entry listings.

sqlite cannot show what utf8mb4_nopad_bin does to the name cursor, nor
which index MariaDB picks for the containers listing.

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
    'blob_entries',
    'schema_versions',
]


@unittest.skipUnless(
    os.environ.get(DSN_ENV),
    f'{DSN_ENV} not set; requires a disposable MariaDB database')
class BlobEntryListingLiveTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.engine = sa.create_engine(os.environ[DSN_ENV])
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self._drop_tables)
        self._drop_tables()

        mariadb._ensure_schema_versions_table(self.engine)
        mariadb._ensure_blob_entries_schema(self.engine)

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

    def _add(self, name, container=None):
        with self.engine.begin() as conn:
            conn.execute(mariadb._get_blob_entries_table().insert().values(
                container_blob_uuid=container or self.container,
                namespace='ns', name=name, member_blob_uuid=self.member,
                offset=0, length=1, created_at=1000.0))

    def test_case_and_trailing_space_make_distinct_names(self):
        names = ['Disk1.vmdk', 'disk1.vmdk', 'disk1.vmdk ']
        for name in reversed(names):
            self._add(name)

        for page_size in (1, 2, 3):
            seen = []
            after = ''
            while True:
                page = mariadb._direct_get_blob_entries_page(
                    self.container, 'ns', page_size, after_name=after)
                seen.extend(e.name for e in page.entries)
                if not page.more_available:
                    break
                after = page.entries[-1].name
            self.assertEqual(names, seen)

    def test_containers_listing_uses_the_member_index(self):
        for _ in range(20):
            container = uuid4()
            self._add('one', container=container)
            self._add('two', container=container)

        statements = []

        @sa.event.listens_for(self.engine, 'before_cursor_execute')
        def _capture(conn, cursor, statement, parameters, context, many):
            statements.append((statement, parameters))

        page = mariadb._direct_get_blob_containers_page(self.member, 'ns', 100)
        self.assertEqual(20, len(page.container_blob_uuids))
        statement, parameters = statements[-1]

        with self.engine.connect() as conn:
            plan = conn.exec_driver_sql(
                f'EXPLAIN {statement}', parameters).mappings().all()

        self.assertEqual('idx_blob_entries_member', plan[0]['key'])
        self.assertNotIn('filesort', plan[0]['Extra'])
