# Copyright 2026 Michael Still and contributors
#
# An instance references the blobs its disks actually use.
#
# A disk given as an image URL carries no blob uuid in disk_spec --
# create() resolves it from the artifact's most recent index, long after
# _populate_block_devices() has written its references -- so for the
# common case of an instance booted from an image, nothing referenced the
# backing blob. The blob lived on the artifact index alone, and
# delete_old_versions() drops that the moment a newer version of the
# image lands, leaving a running instance's backing image with a
# reference count of zero and only the reapers' 300 second last_used
# timer between it and deletion (issue 5326).

from unittest import mock

from shakenfist import instance
from shakenfist.tests import base


INSTANCE_UUID = '1e5f0f4e-37ac-4a2e-9f0c-4a2b1c3d4e5f'
BLOB_UUID_1 = '11111111-1111-4111-8111-111111111111'
BLOB_UUID_2 = '22222222-2222-4222-8222-222222222222'


class _Recorder:
    """A fake instance which only knows its own uuid.

    The method under test reads nothing else off self, and building a
    real Instance would mean a database.
    """

    uuid = INSTANCE_UUID

    _record_disk_blob_references = (
        instance.Instance._record_disk_blob_references)


class InstanceDiskBlobReferenceTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.blobs = {}
        self.mock_from_db = mock.patch.object(
            instance.blob.Blob, 'from_db',
            side_effect=lambda u, **kwargs: self.blobs.get(str(u))).start()
        self.addCleanup(mock.patch.stopall)

    def _blob(self, blob_uuid):
        b = mock.MagicMock()
        b.uuid = blob_uuid
        self.blobs[blob_uuid] = b
        return b

    def _record(self, devices):
        _Recorder()._record_disk_blob_references({'devices': devices})

    def test_a_resolved_root_disk_is_referenced(self):
        # The incident. The disk was specified as an image URL, so
        # disk_spec[0] has no blob_uuid and _populate_block_devices()
        # recorded nothing; create() resolved it and this is what makes
        # the reference exist.
        b = self._blob(BLOB_UUID_1)

        self._record([{'blob_uuid': BLOB_UUID_1}])

        b.add_disk_reference.assert_called_once_with(INSTANCE_UUID, 0)

    def test_a_disk_with_no_blob_references_nothing(self):
        # A blank data disk has the key with a None value, which is not a
        # blob uuid -- see "A key which is present is not a value which is
        # there" in coding_rules.md.
        self._record([{'blob_uuid': None}, {}])

        self.mock_from_db.assert_not_called()

    def test_a_config_drive_does_not_consume_a_disk_index(self):
        # The indexes have to be disk_spec indexes, because that is what
        # _populate_block_devices() writes. A config drive is not a
        # disk_spec entry, so counting it would reference the second real
        # disk as index 2 and leave the index 1 row the earlier pass wrote
        # pointing at the same blob -- two rows for one disk.
        first = self._blob(BLOB_UUID_1)
        second = self._blob(BLOB_UUID_2)

        self._record([
            {'blob_uuid': BLOB_UUID_1},
            {'is_configdrive': True},
            {'blob_uuid': BLOB_UUID_2},
        ])

        first.add_disk_reference.assert_called_once_with(INSTANCE_UUID, 0)
        second.add_disk_reference.assert_called_once_with(INSTANCE_UUID, 1)

    def test_a_blob_which_no_longer_exists_is_skipped(self):
        # Nothing here may raise: the caller has just finalized the
        # block devices and the instance is about to start.
        self._record([{'blob_uuid': BLOB_UUID_1}])
