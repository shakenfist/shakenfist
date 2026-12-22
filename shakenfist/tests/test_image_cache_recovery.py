# Copyright 2026 Michael Still and contributors
#
# An instance's disks chain to the transcode of each backing blob in the
# image cache, not to the blob store copy. Fetching a lost blob back
# therefore does not make the instance startable again, and nothing
# rebuilt the transcode: the fetch path writes it only while creating an
# instance, and a restored instance does not re-run the block device
# configuration which would ask for it (issue 5279).
#
# These tests pin both halves of the fix: the node blob operation's new
# task only transcodes for a blob an instance on this node uses, and the
# decision ensure_image_cache() makes about how to write the entry is the
# one the fetch path made before it was lifted out.

from unittest import mock

from shakenfist import images
from shakenfist.config import config
from shakenfist.constants import TRANSCODE_DESCRIPTION
from shakenfist.operations.node_blob_op import NodeBlobOp
from shakenfist.schema.operations import node_blob_op as nbo_schema
from shakenfist.tests import base


BLOB_UUID = '11111111-2222-3333-4444-555555555555'
INSTANCE_UUID = '66666666-7777-8888-9999-000000000000'


class EnsureImageCacheTaskTestCase(base.ShakenFistTestCase):
    """The task is cheap when nothing needs it, and does the work when it does."""

    def _blob(self):
        b = mock.MagicMock()
        b.uuid = BLOB_UUID
        return b

    @mock.patch('shakenfist.operations.node_blob_op.os.path.exists')
    @mock.patch('shakenfist.images.ensure_image_cache')
    @mock.patch('shakenfist.instance.instance_usage_for_blob_uuid')
    def test_a_blob_no_instance_here_uses_is_left_alone(
            self, mock_usage, mock_ensure, mock_exists):
        # A blob this node holds only as a replica is not worth a
        # transcode of several gigabytes, and the operation which fetches
        # replicas enqueues this task too.
        mock_usage.return_value = []
        mock_exists.return_value = True

        NodeBlobOp._ensure_image_cache(mock.MagicMock(), self._blob())

        # The node identifier is the uuid, which is what placement holds:
        # asserting it rather than any value is what would have caught the
        # task returning early on every real node.
        mock_usage.assert_called_once_with(BLOB_UUID, node=config.NODE_UUID)
        mock_ensure.assert_not_called()

    @mock.patch('shakenfist.operations.node_blob_op.os.path.exists')
    @mock.patch('shakenfist.images.ensure_image_cache')
    @mock.patch('shakenfist.instance.instance_usage_for_blob_uuid')
    def test_a_blob_an_instance_here_uses_is_transcoded(
            self, mock_usage, mock_ensure, mock_exists):
        mock_usage.return_value = [INSTANCE_UUID]
        mock_exists.return_value = True

        b = self._blob()
        NodeBlobOp._ensure_image_cache(mock.MagicMock(), b)

        mock_ensure.assert_called_once_with(b)

    @mock.patch('shakenfist.operations.node_blob_op.os.path.exists')
    @mock.patch('shakenfist.images.ensure_image_cache')
    @mock.patch('shakenfist.instance.instance_usage_for_blob_uuid')
    def test_a_blob_which_did_not_arrive_is_not_transcoded(
            self, mock_usage, mock_ensure, mock_exists):
        # ensure_local returns quietly when it had no disk space, or when
        # another transfer held the blob for its whole retry budget, and
        # this task still runs. There is nothing to transcode, and raising
        # would error the operation out with a misleading FileNotFoundError
        # instead of leaving the cleaner to retry.
        mock_usage.return_value = [INSTANCE_UUID]
        mock_exists.return_value = False

        NodeBlobOp._ensure_image_cache(mock.MagicMock(), self._blob())

        mock_ensure.assert_not_called()


class EnsureImageCacheTestCase(base.ShakenFistTestCase):
    """How the image cache entry gets written, branch by branch."""

    def setUp(self):
        super().setUp()
        # These tests are about the decision, not about a storage tree.
        makedirs = mock.patch('shakenfist.images.os.makedirs')
        makedirs.start()
        self.addCleanup(makedirs.stop)

    def _blob(self, mimetype='application/x-qcow2', transcoded=None):
        b = mock.MagicMock()
        b.uuid = BLOB_UUID
        b.info = {'mime-type': mimetype}
        b.transcoded = transcoded or {}
        return b

    @mock.patch('shakenfist.images.pathlib.Path')
    @mock.patch('shakenfist.images.shutil.chown')
    @mock.patch('shakenfist.images.add_event_multi')
    @mock.patch('shakenfist.images.util_general.file_permutation_exists')
    def test_an_entry_already_there_is_only_touched(
            self, mock_exists, mock_event, mock_chown, mock_path):
        # The common case on every instance create from a cached image:
        # touch it so the cleaner knows when it was last used, and report
        # that nothing new was written.
        mock_exists.return_value = '/srv/sf/image_cache/%s.qcow2' % BLOB_UUID

        self.assertIsNone(images.ensure_image_cache(self._blob()))
        mock_path.return_value.touch.assert_called_once_with(exist_ok=True)
        mock_event.assert_not_called()
        mock_chown.assert_not_called()

    @mock.patch('shakenfist.images.util_general.stat_log_fields')
    @mock.patch('shakenfist.images.shutil.chown')
    @mock.patch('shakenfist.images.add_event_multi')
    @mock.patch('shakenfist.images.util_general.link')
    @mock.patch('shakenfist.images.util_general.file_permutation_exists')
    @mock.patch('shakenfist.images.blob.Blob')
    def test_an_iso_is_hard_linked(
            self, mock_blob, mock_exists, mock_link, mock_event,
            mock_chown, mock_stat):
        mock_exists.return_value = None
        mock_blob.filepath.return_value = '/srv/sf/blobs/%s' % BLOB_UUID

        path = images.ensure_image_cache(
            self._blob(mimetype='application/x-cd-image'))

        self.assertTrue(path.endswith('%s.iso' % BLOB_UUID))
        mock_link.assert_called_once_with(
            '/srv/sf/blobs/%s' % BLOB_UUID, path)

    @mock.patch('shakenfist.blob._local_node_uuid')
    @mock.patch('shakenfist.images.util_general.stat_log_fields')
    @mock.patch('shakenfist.images.shutil.chown')
    @mock.patch('shakenfist.images.add_event_multi')
    @mock.patch('shakenfist.images.util_general.link')
    @mock.patch('shakenfist.images.util_general.file_permutation_exists')
    @mock.patch('shakenfist.images.blob.Blob')
    def test_a_remote_transcode_is_brought_local_and_linked(
            self, mock_blob, mock_exists, mock_link, mock_event,
            mock_chown, mock_stat, mock_local_node):
        # A transcode another node already built is cheaper to fetch than
        # to rebuild, which is why the fetch path preferred it and the
        # recovery path must make the same choice.
        mock_exists.return_value = None
        remote = mock.MagicMock()
        remote.uuid = 'remote-transcode'
        mock_blob.from_db.return_value = remote
        mock_blob.filepath.return_value = '/srv/sf/blobs/remote-transcode'

        path = images.ensure_image_cache(
            self._blob(transcoded={TRANSCODE_DESCRIPTION: 'remote-transcode'}))

        remote.ensure_local.assert_called_once_with(instance_object=None)
        self.assertTrue(path.endswith('%s.qcow2' % BLOB_UUID))

    @mock.patch('shakenfist.images.os.replace')
    @mock.patch('shakenfist.blob._local_node_uuid')
    @mock.patch('shakenfist.images.util_general.stat_log_fields')
    @mock.patch('shakenfist.images.shutil.chown')
    @mock.patch('shakenfist.images.add_event_multi')
    @mock.patch('shakenfist.images.util_concurrency.execute')
    @mock.patch('shakenfist.images.util_image.identify')
    @mock.patch('shakenfist.images.util_general.link')
    @mock.patch('shakenfist.images.util_general.file_permutation_exists')
    @mock.patch('shakenfist.images.blob.Blob')
    def test_a_gzip_is_decompressed_before_the_format_is_examined(
            self, mock_blob, mock_exists, mock_link, mock_identify,
            mock_execute, mock_event, mock_chown, mock_stat,
            mock_local_node, mock_replace):
        mock_exists.return_value = None
        mock_blob.filepath.return_value = '/srv/sf/blobs/%s' % BLOB_UUID
        mock_identify.return_value = {
            'file format': 'qcow2', 'cluster_size': 196608}
        mock_local_node.return_value = None

        path = images.ensure_image_cache(
            self._blob(mimetype='application/gzip'))

        # gunzip writes the intermediate file, and the format decision is
        # then made against that rather than against the gzip.
        self.assertTrue(any(
            'gunzip' in call[0][0] for call in mock_execute.call_args_list))
        mock_identify.assert_called_once()
        self.assertIn('/image_cache/%s' % BLOB_UUID,
                      mock_identify.call_args[0][0])
        self.assertTrue(path.endswith('%s.qcow2' % BLOB_UUID))

    @mock.patch('shakenfist.images.util_general.stat_log_fields')
    @mock.patch('shakenfist.images.shutil.chown')
    @mock.patch('shakenfist.images.add_event_multi')
    @mock.patch('shakenfist.images.util_image.create_qcow2')
    @mock.patch('shakenfist.images.util_image.convert_numeric_qemu_value')
    @mock.patch('shakenfist.images.util_image.identify')
    @mock.patch('shakenfist.images.util_general.link')
    @mock.patch('shakenfist.images.util_general.file_permutation_exists')
    @mock.patch('shakenfist.images.blob.Blob')
    def test_a_qcow2_with_the_right_cluster_size_is_linked_not_converted(
            self, mock_blob, mock_exists, mock_link, mock_identify,
            mock_convert, mock_create, mock_event, mock_chown, mock_stat):
        mock_exists.return_value = None
        mock_blob.filepath.return_value = '/srv/sf/blobs/%s' % BLOB_UUID
        mock_identify.return_value = {
            'file format': 'qcow2', 'cluster_size': 196608}
        mock_convert.return_value = 196608

        images.ensure_image_cache(self._blob())

        mock_create.assert_not_called()
        mock_link.assert_called_once()

    @mock.patch('shakenfist.images.os.replace')
    @mock.patch('shakenfist.blob._local_node_uuid')
    @mock.patch('shakenfist.images.ic_create_and_enqueue')
    @mock.patch('shakenfist.images.util_general.get_request_id')
    @mock.patch('shakenfist.images.util_general.stat_log_fields')
    @mock.patch('shakenfist.images.shutil.chown')
    @mock.patch('shakenfist.images.add_event_multi')
    @mock.patch('shakenfist.images.util_image.create_qcow2')
    @mock.patch('shakenfist.images.util_image.convert_numeric_qemu_value')
    @mock.patch('shakenfist.images.util_image.identify')
    @mock.patch('shakenfist.images.util_general.file_permutation_exists')
    @mock.patch('shakenfist.images.blob.Blob')
    def test_anything_else_is_converted_and_its_transcode_archived(
            self, mock_blob, mock_exists, mock_identify, mock_convert,
            mock_create, mock_event, mock_chown, mock_stat, mock_request_id,
            mock_enqueue, mock_local_node, mock_replace):
        mock_exists.return_value = None
        mock_blob.filepath.return_value = '/srv/sf/blobs/%s' % BLOB_UUID
        mock_identify.return_value = {'file format': 'raw'}
        mock_convert.return_value = 196608
        mock_local_node.return_value = 'node-uuid'

        path = images.ensure_image_cache(self._blob())

        # The conversion writes to a .partial name and is renamed into place,
        # so an interrupted convert never leaves a truncated entry behind.
        partial = mock_create.call_args[0][1]
        self.assertEqual('/srv/sf/blobs/%s' % BLOB_UUID,
                         mock_create.call_args[0][0])
        self.assertTrue(partial.startswith(path + '.'))
        self.assertTrue(partial.endswith('.partial'))
        mock_replace.assert_called_once_with(partial, path)
        # The transcode is cached as a blob later, so the instance is not
        # waiting for that.
        mock_enqueue.assert_called_once()

    @mock.patch('shakenfist.images.os.unlink')
    @mock.patch('shakenfist.images.os.replace')
    @mock.patch('shakenfist.images.os.path.exists')
    @mock.patch('shakenfist.blob._local_node_uuid')
    @mock.patch('shakenfist.images.util_general.stat_log_fields')
    @mock.patch('shakenfist.images.shutil.chown')
    @mock.patch('shakenfist.images.add_event_multi')
    @mock.patch('shakenfist.images.util_image.create_qcow2')
    @mock.patch('shakenfist.images.util_image.convert_numeric_qemu_value')
    @mock.patch('shakenfist.images.util_image.identify')
    @mock.patch('shakenfist.images.util_general.file_permutation_exists')
    @mock.patch('shakenfist.images.blob.Blob')
    def test_each_conversion_gets_its_own_partial_name(
            self, mock_blob, mock_cache_exists, mock_identify, mock_convert,
            mock_create, mock_event, mock_chown, mock_stat, mock_local_node,
            mock_exists, mock_replace, mock_unlink):
        mock_cache_exists.return_value = None
        mock_exists.side_effect = lambda path: path.endswith('.partial')
        mock_blob.filepath.return_value = '/srv/sf/blobs/%s' % BLOB_UUID
        mock_identify.return_value = {'file format': 'raw'}
        mock_convert.return_value = 196608
        mock_local_node.return_value = None

        path = images.ensure_image_cache(self._blob())
        images.ensure_image_cache(self._blob())

        partials = [call[0][1] for call in mock_create.call_args_list]
        self.assertEqual(2, len(partials))
        self.assertNotEqual(partials[0], partials[1])
        for partial in partials:
            self.assertTrue(partial.startswith(path + '.'))
            self.assertTrue(partial.endswith('.partial'))

        # Two callers can be converting the same blob at once -- the
        # artifact lock does not serialise a repair against an instance
        # create -- so a partial another caller is writing, or one it left
        # behind, is not this call's to delete.
        mock_unlink.assert_not_called()

    @mock.patch('shakenfist.images.os.unlink')
    @mock.patch('shakenfist.images.os.replace')
    @mock.patch('shakenfist.images.os.path.exists')
    @mock.patch('shakenfist.blob._local_node_uuid')
    @mock.patch('shakenfist.images.util_general.stat_log_fields')
    @mock.patch('shakenfist.images.shutil.chown')
    @mock.patch('shakenfist.images.add_event_multi')
    @mock.patch('shakenfist.images.util_image.create_qcow2')
    @mock.patch('shakenfist.images.util_image.convert_numeric_qemu_value')
    @mock.patch('shakenfist.images.util_image.identify')
    @mock.patch('shakenfist.images.util_general.file_permutation_exists')
    @mock.patch('shakenfist.images.blob.Blob')
    def test_a_conversion_which_fails_removes_its_partial(
            self, mock_blob, mock_cache_exists, mock_identify, mock_convert,
            mock_create, mock_event, mock_chown, mock_stat, mock_local_node,
            mock_exists, mock_replace, mock_unlink):
        mock_cache_exists.return_value = None
        mock_exists.return_value = True
        mock_blob.filepath.return_value = '/srv/sf/blobs/%s' % BLOB_UUID
        mock_identify.return_value = {'file format': 'raw'}
        mock_convert.return_value = 196608
        mock_local_node.return_value = None
        mock_create.side_effect = RuntimeError('qemu-img exited 1')

        self.assertRaises(
            RuntimeError, images.ensure_image_cache, self._blob())

        # The partial is an image-sized file nothing will come back for, so
        # the failure path removes its own rather than leaving it to the
        # cleaner, and never renames it into the entry.
        partial = mock_create.call_args[0][1]
        mock_unlink.assert_called_once_with(partial)
        mock_replace.assert_not_called()

    def test_the_new_task_is_in_the_schema(self):
        self.assertEqual(
            3, nbo_schema.model_tasks.ensure_image_cache.value)
        self.assertEqual(2, nbo_schema.current_version)
