# Copyright 2026 Michael Still and contributors

"""A BLOB_LOCATION row must not outlive the blob it names.

``remove_all_references_from()`` removes the references a deleted blob
*holds*. The locations point the other way -- a node references the
blob -- and a deleted blob keeps them on purpose, because that is how
each node's cleaner still finds the copy on its disk and removes it. So
nothing removed them once the blob's own row was gone: the hard delete
did not, and the cleaner pass which reads them did nothing for a blob it
could not hydrate. The row survived and was read again on every pass,
for ever (issue 5431).

Two halves are pinned here. The hard delete now collects the references
which name the blob, so no new row is orphaned, and the cleaner removes
one it finds, so the rows already orphaned are collected too.
"""

import os
from unittest import mock
from uuid import uuid4

from sqlalchemy.exc import OperationalError

from shakenfist import blob
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist import mariadb_hard_delete
from shakenfist.daemons.cleaner import main as cleaner_main
from shakenfist.schema.object_types import ObjectType
from shakenfist.schema.relationship_types import RelationshipType
from shakenfist.tests import base
from shakenfist.tests import dbfixture


BLOB_STORE = '/srv/shakenfist/blobs/'
THIS_NODE = 'sf-3'
_REAL_EXISTS = os.path.exists


class RemoveAllReferencesToTestCase(dbfixture.MariaDBTableFixture,
                                    base.ShakenFistTestCase):
    """The delete keys on the target end, against real rows.

    Keyed on the source end by mistake it would delete the references the
    blob holds a second time and leave every location in place, which is
    the bug it is here to fix and which looks identical in a diff.
    """

    def setUp(self):
        super().setUp()
        self.engine = self.build_engine(
            [mariadb._get_object_references_table])
        self.addCleanup(self.engine.dispose)

        patcher = mock.patch('shakenfist.mariadb._get_engine',
                             return_value=self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.blob_uuid = str(uuid4())
        self.other_blob_uuid = str(uuid4())

    def _add(self, source_type, source_uuid, relationship, target_type,
             target_uuid):
        table = mariadb._get_object_references_table()
        with self.engine.begin() as conn:
            conn.execute(table.insert().values(
                source_object_type=str(source_type),
                source_uuid=str(source_uuid),
                relationship=str(relationship),
                relationship_value=None,
                target_object_type=str(target_type),
                target_uuid=str(target_uuid),
                created=1.0,
                last_active=1.0))

    def _remaining(self):
        table = mariadb._get_object_references_table()
        with self.engine.begin() as conn:
            return sorted(
                (row.source_uuid, row.target_uuid)
                for row in conn.execute(table.select()))

    def test_every_location_of_the_blob_goes(self):
        self._add(ObjectType.NODE, 'sf-1', RelationshipType.BLOB_LOCATION,
                  ObjectType.BLOB, self.blob_uuid)
        self._add(ObjectType.NODE, 'sf-2', RelationshipType.BLOB_LOCATION,
                  ObjectType.BLOB, self.blob_uuid)

        self.assertEqual(
            2,
            mariadb._direct_remove_all_references_to(
                ObjectType.BLOB, self.blob_uuid))
        self.assertEqual([], self._remaining())

    def test_a_reference_the_blob_holds_is_not_touched(self):
        # Keyed on source_uuid this delete would take this row and miss
        # the location below it.
        self._add(ObjectType.BLOB, self.blob_uuid,
                  RelationshipType.DEPENDS_ON, ObjectType.BLOB,
                  self.other_blob_uuid)
        self._add(ObjectType.NODE, 'sf-1', RelationshipType.BLOB_LOCATION,
                  ObjectType.BLOB, self.blob_uuid)

        self.assertEqual(
            1,
            mariadb._direct_remove_all_references_to(
                ObjectType.BLOB, self.blob_uuid))
        self.assertEqual(
            [(self.blob_uuid, self.other_blob_uuid)], self._remaining())

    def test_another_blobs_locations_stay(self):
        self._add(ObjectType.NODE, 'sf-1', RelationshipType.BLOB_LOCATION,
                  ObjectType.BLOB, self.blob_uuid)
        self._add(ObjectType.NODE, 'sf-1', RelationshipType.BLOB_LOCATION,
                  ObjectType.BLOB, self.other_blob_uuid)

        self.assertEqual(
            1,
            mariadb._direct_remove_all_references_to(
                ObjectType.BLOB, self.blob_uuid))
        self.assertEqual(
            [('sf-1', self.other_blob_uuid)], self._remaining())

    def test_an_object_of_another_type_with_the_same_uuid_stays(self):
        # target_object_type is half the key, and a uuid naming an
        # instance is not this blob.
        self._add(ObjectType.INSTANCE, str(uuid4()), RelationshipType.DISK,
                  ObjectType.INSTANCE, self.blob_uuid)

        self.assertEqual(
            0,
            mariadb._direct_remove_all_references_to(
                ObjectType.BLOB, self.blob_uuid))
        self.assertEqual(1, len(self._remaining()))


class RemoveAllReferencesToFailureTestCase(base.ShakenFistTestCase):
    @mock.patch('shakenfist.mariadb._get_engine')
    def test_a_failed_delete_raises(self, mock_engine):
        # Not zero: a hard delete which read zero as "there was nothing
        # to remove" would delete the blob's own row next and orphan
        # every location, which is how the rows this fixes were made.
        mock_engine.return_value.connect.side_effect = OperationalError(
            'DELETE', {}, Exception('server has gone away'))

        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb._direct_remove_all_references_to,
            ObjectType.BLOB, str(uuid4()))

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_a_delete_which_found_nothing_answers_zero(self, mock_engine):
        # The negative control for the test above.
        conn = mock_engine.return_value.connect.return_value.__enter__
        conn.return_value.execute.return_value.rowcount = 0

        self.assertEqual(
            0,
            mariadb._direct_remove_all_references_to(
                ObjectType.BLOB, str(uuid4())))


class BlobLocationReferenceTestCase(base.ShakenFistTestCase):
    """The removal does not need a hydrated blob, as the record does not."""

    @mock.patch('shakenfist.mariadb.remove_relationship')
    def test_the_row_is_keyed_on_the_uuid_alone(self, mock_remove):
        blob_uuid = str(uuid4())

        blob.Blob.remove_location_reference(THIS_NODE, blob_uuid)

        mock_remove.assert_called_once_with(
            ObjectType.NODE, THIS_NODE,
            RelationshipType.BLOB_LOCATION, None,
            ObjectType.BLOB, blob_uuid)

    @mock.patch('shakenfist.blob.Blob.remove_location_reference')
    def test_remove_location_goes_through_it(self, mock_remove):
        # One row removal, so one place which knows how the row is keyed.
        b = blob.Blob(blob.BlobData(
            uuid='12345678-1234-4321-8234-123456789012',
            modified=1234567890.0,
            fetched_at=1234567891.0,
            version=blob.Blob.current_version))

        b.remove_location(THIS_NODE)

        mock_remove.assert_called_once_with(THIS_NODE, b.uuid)


class HardDeleteCollectsLocationsTestCase(base.ShakenFistTestCase):
    def test_the_blob_sequence_removes_both_directions(self):
        deletes = mariadb_hard_delete.HARD_DELETE_BATCH_FUNCTIONS[
            ObjectType.BLOB]

        self.assertIn('remove_all_references_to', deletes)
        # Before the blob's own row goes, so a failed removal aborts the
        # hard delete with the blob still readable rather than leaving
        # rows naming an object nothing can look up.
        self.assertLess(deletes.index('remove_all_references_to'),
                        deletes.index('delete_blob'))


class CleanerDanglingLocationTestCase(base.ShakenFistTestCase):
    """The cleaner collects a location whose blob has already gone.

    The file-absence test above the blob read is made locally and
    settles the question: the copy is not here, so this location is
    wrong whatever the database says. The read only decides which of the
    two things has happened, and so what to say about it, which is why
    both arms remove the row.
    """

    def _fake_exists(self, path):
        if path.startswith(BLOB_STORE):
            return self.blob_present
        return _REAL_EXISTS(path)

    def setUp(self):
        super().setUp()

        self.blob_present = False
        self.node = mock.MagicMock()
        self.node.fqdn = THIS_NODE
        self.node.blobs = []

        patches = [
            mock.patch.object(cleaner_main, 'node'),
            mock.patch.object(cleaner_main, 'instance'),
            mock.patch.object(cleaner_main, 'Blob'),
            mock.patch.object(cleaner_main, 'mariadb'),
            mock.patch.object(cleaner_main.os.path, 'exists',
                              side_effect=self._fake_exists),
        ]
        (self.mock_node, self.mock_instance, self.mock_blob,
         self.mock_mariadb, _) = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)

        self.mock_node.Node.from_db.return_value = self.node
        self.mock_blob.filepath.side_effect = (
            lambda blob_uuid: '%sac/%s' % (BLOB_STORE, blob_uuid))
        self.mock_instance.instance_blob_usage.return_value = {}

    def _run(self):
        m = cleaner_main.Monitor.__new__(cleaner_main.Monitor)
        m.pet_watchdog = mock.MagicMock()
        m._reported_unfetchable_blobs = {}
        m._requested_refetch_blobs = set()
        m._refetch_backoff = {}
        m._requested_cache_repairs = set()
        m._cache_repair_backoff = {}
        m._cache_repair_attempts = {}
        m._reported_unrepaired_cache = set()
        m._find_missing_blobs()
        return m

    def test_a_location_whose_blob_is_gone_is_removed(self):
        blob_uuid = str(uuid4())
        self.node.blobs = [blob_uuid]
        self.mock_blob.from_db.return_value = None

        self._run()

        self.mock_blob.remove_location_reference.assert_called_once_with(
            cleaner_main.config.NODE_NAME, blob_uuid)

    def test_a_location_whose_blob_remains_goes_through_the_object(self):
        # The arm which already worked, pinned as the floor: a blob with
        # a row still records the loss against itself.
        blob_uuid = str(uuid4())
        self.node.blobs = [blob_uuid]
        b = mock.MagicMock()
        self.mock_blob.from_db.return_value = b

        self._run()

        b.drop_node_location.assert_called_once_with(
            cleaner_main.config.NODE_NAME)
        self.mock_blob.remove_location_reference.assert_not_called()

    def test_a_location_with_its_file_present_is_left_alone(self):
        self.blob_present = True
        self.node.blobs = [str(uuid4())]

        self._run()

        self.mock_blob.from_db.assert_not_called()
        self.mock_blob.remove_location_reference.assert_not_called()

    def test_every_dangling_location_in_the_pass_is_collected(self):
        # One per pass would still take a pass per row, which on a
        # cluster with hundreds of them is the load the issue measured.
        blob_uuids = [str(uuid4()) for _ in range(3)]
        self.node.blobs = list(blob_uuids)
        self.mock_blob.from_db.return_value = None

        self._run()

        self.assertEqual(
            [mock.call(cleaner_main.config.NODE_NAME, blob_uuid)
             for blob_uuid in blob_uuids],
            self.mock_blob.remove_location_reference.call_args_list)
