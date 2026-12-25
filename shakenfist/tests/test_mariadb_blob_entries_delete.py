# Copyright 2026 Michael Still and contributors
#
# The three paths which remove entry and chunk rows, run against sqlite
# so the real statements match real rows. What MariaDB does with the
# CHAR(32) binds, and which index it reads for the namespace delete, is
# in test_mariadb_blob_entries_delete_live.
#
# An entry names two blobs and the delete is keyed on both of them, so
# the way it goes wrong is to key on one: a statement naming only the
# container leaves a name pointing at bytes which are gone, and one
# naming only the member leaves a deleted container's names behind to
# hold their members alive. Neither looks wrong in a diff.

from unittest import mock
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.exc import OperationalError

from shakenfist import mariadb
from shakenfist.tests import base
from shakenfist.tests import dbfixture


class BlobEntryDeleteTestCase(dbfixture.MariaDBTableFixture,
                              base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.engine = self.build_engine([
            mariadb._get_blob_entries_table,
            mariadb._get_blob_chunks_table])
        self.addCleanup(self.engine.dispose)

        patcher = mock.patch('shakenfist.mariadb._get_engine',
                             return_value=self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)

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

    def _entries(self):
        table = mariadb._get_blob_entries_table()
        with self.engine.connect() as conn:
            return sorted(
                (str(row.container_blob_uuid), row.namespace, row.name,
                 str(row.member_blob_uuid))
                for row in conn.execute(sa.select(table)).fetchall())

    def _chunks(self):
        table = mariadb._get_blob_chunks_table()
        with self.engine.connect() as conn:
            return sorted(
                (str(row.blob_uuid), row.offset, str(row.chunk_blob_uuid))
                for row in conn.execute(sa.select(table)).fetchall())

    def test_a_deleted_container_loses_its_entries_in_every_namespace(self):
        container = uuid4()
        other = uuid4()
        member = uuid4()
        self._add_entry(container, 'one', 'disk1.vmdk', member)
        self._add_entry(container, 'two', 'disk1.vmdk', member)
        self._add_entry(other, 'one', 'disk1.vmdk', member)

        self.assertEqual(2, mariadb._direct_delete_blob_entries_for_blob(
            container))

        self.assertEqual(
            [(str(other), 'one', 'disk1.vmdk', str(member))], self._entries())

    def test_a_deleted_member_loses_its_entries_in_every_container(self):
        # The other column of the same statement. A member is named by
        # one entry per container it appears in, and a name left behind
        # points at bytes which are no longer there.
        member = uuid4()
        containers = [uuid4() for _ in range(3)]
        for container in containers:
            self._add_entry(container, 'one', 'disk1.vmdk', member)
        kept = uuid4()
        self._add_entry(containers[0], 'one', 'disk2.vmdk', kept)

        self.assertEqual(3, mariadb._direct_delete_blob_entries_for_blob(
            member))

        self.assertEqual(
            [(str(containers[0]), 'one', 'disk2.vmdk', str(kept))],
            self._entries())

    def test_one_statement_takes_both_sides_at_once(self):
        # A blob can be a container and a member of another container at
        # the same time: a nested archive extracted from an archive. Both
        # go in the one call.
        both = uuid4()
        outer = uuid4()
        inner_member = uuid4()
        self._add_entry(outer, 'one', 'nested.tar', both)
        self._add_entry(both, 'one', 'disk1.vmdk', inner_member)
        self._add_entry(uuid4(), 'one', 'elsewhere', uuid4())

        self.assertEqual(2, mariadb._direct_delete_blob_entries_for_blob(
            both))

        self.assertEqual(1, len(self._entries()))

    def test_a_namespace_delete_takes_only_that_namespace(self):
        container = uuid4()
        member = uuid4()
        self._add_entry(container, 'doomed', 'disk1.vmdk', member)
        self._add_entry(container, 'doomed', 'disk2.vmdk', member)
        self._add_entry(container, 'kept', 'disk1.vmdk', member)
        self._add_entry(uuid4(), 'doomed', 'disk1.vmdk', member)

        self.assertEqual(
            3, mariadb._direct_delete_blob_entries_for_namespace('doomed'))

        self.assertEqual(
            [(str(container), 'kept', 'disk1.vmdk', str(member))],
            self._entries())

    def test_a_chunk_delete_is_keyed_on_the_blob_it_composes(self):
        # Deliberately not symmetrical with the entries delete. A chunk
        # row is one run of a composite blob's bytes, so a row removed
        # because the blob holding that run has gone would leave a
        # composite whose remaining rows claim to describe it completely.
        composite = uuid4()
        chunk = uuid4()
        self._add_chunk(composite, 0, chunk)
        self._add_chunk(composite, 1024, uuid4())
        self._add_chunk(uuid4(), 0, chunk)

        self.assertEqual(
            2, mariadb._direct_delete_blob_chunks_for_blob(composite))

        remaining = self._chunks()
        self.assertEqual(1, len(remaining))
        self.assertEqual(str(chunk), remaining[0][2])

        # And deleting the blob a surviving row names as its chunk
        # removes nothing, which is the asymmetry stated.
        self.assertEqual(
            0, mariadb._direct_delete_blob_chunks_for_blob(chunk))
        self.assertEqual(remaining, self._chunks())

    def test_deleting_a_blob_with_no_rows_is_not_an_error(self):
        self.assertEqual(
            0, mariadb._direct_delete_blob_entries_for_blob(uuid4()))
        self.assertEqual(
            0, mariadb._direct_delete_blob_chunks_for_blob(uuid4()))
        self.assertEqual(
            0, mariadb._direct_delete_blob_entries_for_namespace('empty'))


class BlobEntryDeleteFailureTestCase(base.ShakenFistTestCase):
    """A failed delete answers -1, which is not a count of rows.

    Zero is the answer for a blob or a namespace which had no entries,
    and both are ordinary. A failure answered with zero would be
    indistinguishable from that, and the caller would record a removal
    that did not happen.
    """

    def _engine_that_fails(self):
        engine = mock.MagicMock()
        engine.connect.return_value.__enter__.return_value.execute.\
            side_effect = OperationalError('DELETE', {}, Exception('boom'))
        return engine

    def test_each_delete_reports_a_failure(self):
        calls = [
            (mariadb._direct_delete_blob_entries_for_blob, uuid4()),
            (mariadb._direct_delete_blob_chunks_for_blob, uuid4()),
            (mariadb._direct_delete_blob_entries_for_namespace, 'ns'),
        ]
        for function, argument in calls:
            with self.subTest(function=function.__name__):
                with mock.patch('shakenfist.mariadb._get_engine',
                                return_value=self._engine_that_fails()):
                    self.assertEqual(-1, function(argument))
