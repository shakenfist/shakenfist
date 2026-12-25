# Copyright 2026 Michael Still and contributors
#
# The entry and chunk terms of _direct_count_references_to, run against
# sqlite so the real statement matches real rows. What MariaDB does with
# the CHAR(32) binds and which index it reads is in
# test_mariadb_blob_entries_references_live.
#
# Two of these tests exist because of the ways this count goes wrong
# silently. A count which named container_blob_uuid would make every
# container hold a reference to itself, and a term which failed and
# contributed zero would be issue 5181 again at a new site. Neither looks
# wrong in a diff and both end in a deleted blob or an undeletable one.

from unittest import mock
from uuid import uuid4

import sqlalchemy as sa

from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.relationship_types import RelationshipType
from shakenfist.schema.sqlalchemy import uuid_column_type
from shakenfist.tests import base
from shakenfist.tests import dbfixture


def _unreadable_table(name: str, column: str) -> sa.Table:
    """A stand-in table the database does not have.

    Returned in place of a real table getter, it makes the term which
    reads that table fail while the object_references term would still
    have answered. That is the arrangement the issue 5181 regression
    needs: a function which swallowed the failure has a subtotal to
    return, so returning one rather than raising is a reachable
    behaviour and a test asserting the raise can tell the difference.
    """
    return sa.Table(name, sa.MetaData(),
                    sa.Column(column, uuid_column_type()))


class BlobReferenceCountTestBase(dbfixture.MariaDBTableFixture,
                                 base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.engine = self.build_engine([
            mariadb._get_object_references_table,
            mariadb._get_blob_entries_table,
            mariadb._get_blob_chunks_table])
        self.addCleanup(self.engine.dispose)

        patcher = mock.patch('shakenfist.mariadb._get_engine',
                             return_value=self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.container = uuid4()
        self.member = uuid4()

    def _add_reference(self, target_uuid, relationship=RelationshipType.DISK,
                       target_type=ObjectType.BLOB):
        table = mariadb._get_object_references_table()
        with self.engine.begin() as conn:
            conn.execute(table.insert().values(
                source_object_type=str(ObjectType.INSTANCE),
                source_uuid=str(uuid4()),
                relationship=str(relationship),
                relationship_value=str(uuid4()),
                target_object_type=str(target_type),
                target_uuid=str(target_uuid),
                created=1000.0, last_active=1000.0))

    def _add_entry(self, name, container=None, member=None, namespace='ns'):
        table = mariadb._get_blob_entries_table()
        with self.engine.begin() as conn:
            conn.execute(table.insert().values(
                container_blob_uuid=container or self.container,
                namespace=namespace, name=name,
                member_blob_uuid=member or self.member,
                offset=0, length=1024, created_at=1000.0))

    def _add_chunk(self, offset, blob=None, chunk=None):
        table = mariadb._get_blob_chunks_table()
        with self.engine.begin() as conn:
            conn.execute(table.insert().values(
                blob_uuid=blob or self.container, offset=offset,
                length=1024, chunk_blob_uuid=chunk or self.member))

    def _count(self, target_uuid, target_type=ObjectType.BLOB,
               exclude_relationships=None):
        return mariadb._direct_count_references_to(
            target_type, target_uuid, exclude_relationships)


class BlobEntryReferenceTermTestCase(BlobReferenceCountTestBase):
    def test_a_member_entry_is_a_reference_to_the_member(self):
        self._add_entry('disk1.vmdk')

        self.assertEqual(1, self._count(self.member))

    def test_a_container_holds_no_reference_to_itself(self):
        # An entry row names two blobs and only the member is a
        # reference. A container's rows say what it holds, not that
        # something holds it, so a container whose only rows are its own
        # entries is reapable. Matching container_blob_uuid here instead
        # would leak every container which was ever extracted.
        for name in ('a', 'b', 'c'):
            self._add_entry(name)

        self.assertEqual(0, self._count(self.container))

    def test_each_name_of_one_member_counts(self):
        # Reuse puts one member under several names, and every one of
        # them has to go before the member can.
        for name in ('first', 'second', 'third'):
            self._add_entry(name)

        self.assertEqual(3, self._count(self.member))

    def test_an_entry_in_another_namespace_still_counts(self):
        self._add_entry('shared', namespace='other')

        self.assertEqual(1, self._count(self.member))

    def test_an_unrelated_entry_does_not_count(self):
        self._add_entry('elsewhere', member=uuid4())

        self.assertEqual(0, self._count(self.member))


class BlobChunkReferenceTermTestCase(BlobReferenceCountTestBase):
    def test_a_chunk_is_a_reference_to_the_blob_it_names(self):
        self._add_chunk(0)

        self.assertEqual(1, self._count(self.member))

    def test_a_composite_blob_holds_no_reference_to_itself(self):
        self._add_chunk(0)
        self._add_chunk(1024)

        self.assertEqual(0, self._count(self.container))

    def test_an_unrelated_chunk_does_not_count(self):
        self._add_chunk(0, chunk=uuid4())

        self.assertEqual(0, self._count(self.member))


class BlobReferenceSumTestCase(BlobReferenceCountTestBase):
    def test_the_three_terms_add_up(self):
        self._add_reference(self.member)
        self._add_reference(self.member)
        self._add_entry('one')
        self._add_entry('two')
        self._add_chunk(0)

        self.assertEqual(5, self._count(self.member))

    def test_a_blob_with_nothing_naming_it_counts_zero(self):
        # The negative control: every assertion above would pass for a
        # count which answered a large number regardless.
        self.assertEqual(0, self._count(self.member))

    def test_excluding_a_relationship_excludes_only_references(self):
        # Blob.ref_count discounts a blob's own locations this way. An
        # entry has no relationship to exclude, so a blob kept alive by
        # an entry alone must not read as unreferenced to that caller.
        self._add_reference(self.member,
                            relationship=RelationshipType.BLOB_LOCATION)
        self._add_entry('kept')
        self._add_chunk(0)

        self.assertEqual(3, self._count(self.member))
        self.assertEqual(
            2,
            self._count(self.member,
                        exclude_relationships=[RelationshipType.BLOB_LOCATION]))

    def test_a_non_blob_target_counts_references_only(self):
        # The function is generic, and the uuid of an instance can be the
        # member uuid of an entry in a test as easily as a collision in
        # production could make it one. The two blob terms belong to
        # blobs.
        instance_uuid = uuid4()
        self._add_reference(instance_uuid, target_type=ObjectType.INSTANCE)
        self._add_entry('coincidence', member=instance_uuid)
        self._add_chunk(0, chunk=instance_uuid)

        self.assertEqual(
            1, self._count(instance_uuid, target_type=ObjectType.INSTANCE))


class BlobReferenceCountStatementTestCase(BlobReferenceCountTestBase):
    """The sum is one statement, so its three terms see one snapshot."""

    def _statements(self, *args, **kwargs):
        seen = []

        @sa.event.listens_for(self.engine, 'before_cursor_execute')
        def _capture(conn, cursor, statement, parameters, context, many):
            seen.append(statement)

        try:
            self._count(*args, **kwargs)
        finally:
            sa.event.remove(self.engine, 'before_cursor_execute', _capture)
        return seen

    def test_a_blob_count_reads_all_three_tables_in_one_statement(self):
        statements = self._statements(self.member)

        self.assertEqual(1, len(statements))
        for table in ('object_references', 'blob_entries', 'blob_chunks'):
            self.assertIn(table, statements[0])

    def test_a_non_blob_count_reads_only_object_references(self):
        # The generic path must not pay for the blob terms.
        statements = self._statements(uuid4(),
                                      target_type=ObjectType.INSTANCE)

        self.assertEqual(1, len(statements))
        self.assertIn('object_references', statements[0])
        self.assertNotIn('blob_entries', statements[0])
        self.assertNotIn('blob_chunks', statements[0])


class BlobReferenceCountFailureTestCase(BlobReferenceCountTestBase):
    """A term which cannot be read raises, and never contributes zero.

    Zero means "nothing uses this blob" to both blob reapers, which
    delete the blob and every replica of it on that basis (issue 5181).
    A subtotal is the same instruction wearing a smaller number: the
    blob the failed term would have named is the blob the caller is
    about to destroy.
    """

    def setUp(self):
        super().setUp()
        # A subtotal exists and is plausible, so answering one is a
        # behaviour these tests can distinguish from raising.
        self._add_reference(self.member)
        self._add_reference(self.member)
        self.assertEqual(2, self._count(self.member))

    def test_an_unreadable_entries_table_raises(self):
        with mock.patch('shakenfist.mariadb._get_blob_entries_table',
                        return_value=_unreadable_table(
                            'blob_entries_absent', 'member_blob_uuid')):
            self.assertRaises(exceptions.DatabaseUnavailable,
                              self._count, self.member)

    def test_an_unreadable_chunks_table_raises(self):
        with mock.patch('shakenfist.mariadb._get_blob_chunks_table',
                        return_value=_unreadable_table(
                            'blob_chunks_absent', 'chunk_blob_uuid')):
            self.assertRaises(exceptions.DatabaseUnavailable,
                              self._count, self.member)

    def test_an_entries_getter_which_raises_is_not_answered_with_a_count(self):
        # The table definitions are built lazily under a lock, so the
        # failure can arrive before there is a statement to run.
        with mock.patch('shakenfist.mariadb._get_blob_entries_table',
                        side_effect=sa.exc.OperationalError(
                            'SELECT', {}, Exception('lock wait timeout'))):
            self.assertRaises(exceptions.DatabaseUnavailable,
                              self._count, self.member)
