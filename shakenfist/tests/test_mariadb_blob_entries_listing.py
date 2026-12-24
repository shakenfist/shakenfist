# Copyright 2026 Michael Still and contributors
#
# The two keyset paged listings over blob_entries, run against sqlite, and
# their passage through the database servicer and back. What MariaDB does
# with the name column's collation and which index it picks are in
# test_mariadb_blob_entries_listing_live.

import inspect
from unittest import mock
from uuid import uuid4

import grpc
import sqlalchemy as sa
from sqlalchemy.exc import OperationalError

from shakenfist.config import config
from shakenfist import constants
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.daemons.database import main as daemons_database_main
from shakenfist.protos import database_pb2
from shakenfist.schema.blob_entry import BlobEntry
from shakenfist.tests import base
from shakenfist.tests import dbfixture


class BlobEntryListingTestBase(dbfixture.MariaDBTableFixture,
                               base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.engine = self.build_engine([mariadb._get_blob_entries_table])
        self.addCleanup(self.engine.dispose)

        patcher = mock.patch('shakenfist.mariadb._get_engine',
                             return_value=self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)
        mariadb.config.MARIADB_GATEWAY_HOSTS = None

        self.container = uuid4()
        self.member = uuid4()

    def _add(self, name, container=None, member=None, namespace='ns'):
        entry = BlobEntry(
            container_blob_uuid=container or self.container,
            namespace=namespace, name=name,
            member_blob_uuid=member or self.member,
            offset=512, length=1024, created_at=1000.5)
        with self.engine.begin() as conn:
            conn.execute(mariadb._get_blob_entries_table().insert().values(
                **entry.model_dump()))
        return entry

    def _walk_entries(self, page_size):
        pages = []
        after = ''
        while True:
            page = mariadb.get_blob_entries_page(
                self.container, 'ns', page_size, after_name=after)
            pages.append([e.name for e in page.entries])
            if not page.more_available:
                return pages
            after = page.entries[-1].name


class BlobEntriesPageTestCase(BlobEntryListingTestBase):
    def test_rows_come_back_whole_and_in_name_order(self):
        added = {name: self._add(name) for name in ['c', 'a', 'b']}

        page = mariadb.get_blob_entries_page(self.container, 'ns', 10)

        self.assertEqual([added['a'], added['b'], added['c']], page.entries)
        self.assertFalse(page.more_available)

    def test_cursor_resumes_without_skipping_or_repeating(self):
        names = ['A', 'a', 'a ', 'a  ', 'b', 'c', 'd']
        for name in reversed(names):
            self._add(name)

        for page_size in range(1, len(names) + 2):
            pages = self._walk_entries(page_size)
            self.assertEqual(names, [n for page in pages for n in page])
            self.assertTrue(all(len(page) <= page_size for page in pages))

    def test_an_exactly_full_last_page_has_no_more(self):
        self._add('a')
        self._add('b')

        page = mariadb.get_blob_entries_page(self.container, 'ns', 2)

        self.assertEqual(2, len(page.entries))
        self.assertFalse(page.more_available)

    def test_other_containers_and_namespaces_are_not_listed(self):
        self._add('mine')
        self._add('other-namespace', namespace='ns2')
        self._add('other-container', container=uuid4())

        page = mariadb.get_blob_entries_page(self.container, 'ns', 10)

        self.assertEqual(['mine'], [e.name for e in page.entries])

    def test_byte_budget_stops_the_page_and_the_walk_completes(self):
        # Two bytes per character, so a budget counted in characters
        # would let twice as many rows through.
        names = [f'{i}' + '\u00e9' * 10 for i in range(5)]
        for name in names:
            self._add(name)

        with mock.patch.object(mariadb, 'BLOB_ENTRY_PAGE_NAME_BYTES', 42):
            pages = self._walk_entries(100)

        self.assertEqual([names[0:2], names[2:4], names[4:]], pages)

    def test_a_name_over_the_whole_budget_is_still_returned(self):
        self._add('a' * 20)
        self._add('b' * 20)

        with mock.patch.object(mariadb, 'BLOB_ENTRY_PAGE_NAME_BYTES', 10):
            pages = self._walk_entries(100)

        self.assertEqual([['a' * 20], ['b' * 20]], pages)

    def test_the_budget_is_one_mebibyte(self):
        # 512 four byte characters is the widest name, and 512 of those
        # are exactly the budget.
        for i in range(513):
            self._add(chr(0x10000 + i) + '\U00010000' * 511)

        page = mariadb.get_blob_entries_page(self.container, 'ns', 1000)

        self.assertEqual(512, len(page.entries))
        self.assertTrue(page.more_available)

    def test_page_size_is_capped(self):
        for name in ['a', 'b', 'c']:
            self._add(name)

        with mock.patch.object(mariadb, 'BLOB_ENTRY_PAGE_MAX_ROWS', 2):
            page = mariadb.get_blob_entries_page(self.container, 'ns', 100)

        self.assertEqual(2, len(page.entries))
        self.assertTrue(page.more_available)

    def test_no_unbounded_read(self):
        self.assertRaises(
            ValueError, mariadb.get_blob_entries_page, self.container, 'ns', 0)


class BlobContainersPageTestCase(BlobEntryListingTestBase):
    def test_each_container_once_across_pages(self):
        containers = sorted(uuid4() for _ in range(4))
        for container in reversed(containers):
            # Two names for one member, which a row-wise cursor would
            # split across pages.
            self._add('one', container=container)
            self._add('two', container=container)
        self._add('elsewhere', container=uuid4(), namespace='ns2')
        self._add('another', container=uuid4(), member=uuid4())

        for page_size in range(1, 6):
            seen = []
            after = None
            while True:
                page = mariadb.get_blob_containers_page(
                    self.member, 'ns', page_size,
                    after_container_blob_uuid=after)
                seen.extend(page.container_blob_uuids)
                if not page.more_available:
                    break
                after = page.container_blob_uuids[-1]
            self.assertEqual(containers, seen)

    def test_served_by_the_member_index(self):
        statements = []

        @sa.event.listens_for(self.engine, 'before_cursor_execute')
        def _capture(conn, cursor, statement, parameters, context, many):
            statements.append((statement, parameters))

        mariadb.get_blob_containers_page(
            self.member, 'ns', 10, after_container_blob_uuid=uuid4())
        statement, parameters = statements[-1]

        with self.engine.connect() as conn:
            plan = ' '.join(
                row[-1] for row in conn.exec_driver_sql(
                    f'EXPLAIN QUERY PLAN {statement}', parameters))

        self.assertIn('idx_blob_entries_member', plan)
        self.assertNotIn('TEMP B-TREE', plan)

    def test_no_unbounded_read(self):
        self.assertRaises(
            ValueError, mariadb.get_blob_containers_page, self.member, 'ns', 0)


class BlobEntryListingOverGrpcTestCase(BlobEntryListingTestBase):
    """The client wrappers talking to the real servicer, without a socket."""

    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(mock.MagicMock())
        self.context = mock.MagicMock()

        for target, kwargs in [
                ('_use_database_service', {'return_value': True}),
                ('_get_database_stub', {'return_value': self.servicer}),
                ('_grpc_call', {'side_effect': lambda method, request:
                                method(request, self.context)})]:
            patcher = mock.patch(f'shakenfist.mariadb.{target}', **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_entries_round_trip(self):
        first = self._add('a')
        second = self._add('b')

        page = mariadb.get_blob_entries_page(self.container, 'ns', 1)
        self.assertEqual(mariadb.BlobEntriesPage([first], True), page)
        page = mariadb.get_blob_entries_page(
            self.container, 'ns', 1, after_name='a')
        self.assertEqual(mariadb.BlobEntriesPage([second], False), page)
        self.context.set_code.assert_not_called()

    def test_containers_round_trip(self):
        containers = sorted([uuid4(), uuid4()])
        for container in containers:
            self._add('a', container=container)

        page = mariadb.get_blob_containers_page(self.member, 'ns', 1)
        self.assertEqual(
            mariadb.BlobContainersPage(containers[:1], True), page)
        page = mariadb.get_blob_containers_page(
            self.member, 'ns', 1, after_container_blob_uuid=containers[0])
        self.assertEqual(
            mariadb.BlobContainersPage(containers[1:], False), page)
        self.context.set_code.assert_not_called()

    def test_each_rpc_has_a_registered_counter(self):
        # A MagicMock counters dict accepts any name, so read the list.
        source = inspect.getsource(daemons_database_main.Monitor.__init__)
        self.assertIn("'get_blob_entries'", source)
        self.assertIn("'get_blob_containers'", source)

    def test_failed_read_is_a_status_not_an_empty_page(self):
        error = OperationalError('SELECT', {}, Exception('gone'))
        with mock.patch.object(self.engine, 'connect', side_effect=error):
            self.servicer.GetBlobEntries(
                database_pb2.GetBlobEntriesRequest(
                    container_blob_uuid=str(self.container), namespace='ns',
                    page_size=1),
                self.context)
            self.servicer.GetBlobContainers(
                database_pb2.GetBlobContainersRequest(
                    member_blob_uuid=str(self.member), namespace='ns',
                    page_size=1),
                self.context)

        self.assertEqual(
            [mock.call(grpc.StatusCode.UNAVAILABLE)] * 2,
            self.context.set_code.call_args_list)

    def test_zero_page_size_is_refused(self):
        self.servicer.GetBlobEntries(
            database_pb2.GetBlobEntriesRequest(
                container_blob_uuid=str(self.container), namespace='ns'),
            self.context)
        self.servicer.GetBlobContainers(
            database_pb2.GetBlobContainersRequest(
                member_blob_uuid=str(self.member), namespace='ns'),
            self.context)

        self.assertEqual(
            [mock.call(grpc.StatusCode.INVALID_ARGUMENT)] * 2,
            self.context.set_code.call_args_list)

    def test_a_refused_call_is_a_failed_read(self):
        with mock.patch(
                'shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseCallFailed('nope')):
            self.assertIsNone(
                mariadb.get_blob_entries_page(self.container, 'ns', 1))
            self.assertIsNone(
                mariadb.get_blob_containers_page(self.member, 'ns', 1))

    def test_an_unreachable_tier_raises_rather_than_answering_none(self):
        with mock.patch(
                'shakenfist.mariadb._grpc_call',
                side_effect=exceptions.DatabaseUnavailable('down')):
            with self.assertRaises(exceptions.DatabaseUnavailable):
                mariadb.get_blob_entries_page(self.container, 'ns', 1)
            with self.assertRaises(exceptions.DatabaseUnavailable):
                mariadb.get_blob_containers_page(self.member, 'ns', 1)

    def test_the_entry_cap_default_fits_in_one_listing_page(self):
        # BLOB_EXTRACT_MAX_ENTRIES is documented as the largest round
        # number a page always shows, whatever the names cost. Four bytes
        # a character is the worst case of utf8mb4.
        cap = config.BLOB_EXTRACT_MAX_ENTRIES
        self.assertLessEqual(cap, mariadb.BLOB_ENTRY_PAGE_MAX_ROWS)
        self.assertLessEqual(
            cap * constants.BLOB_ENTRY_NAME_MAX_LENGTH * 4,
            mariadb.BLOB_ENTRY_PAGE_NAME_BYTES)
