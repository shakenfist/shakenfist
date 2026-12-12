# Copyright 2026 Michael Still and contributors
#
# A fetch from outside the cluster is an HTTP GET with no
# blob_transfers row, so the only progress it can show its dependants
# is the bytes it has received -- and the dependants run their
# dependency walk wherever their own work item was dequeued, so that
# figure has to be in the database rather than in the fetching
# worker's memory. Without it a mirror throughput collapse abandoned
# six instances at around 362 seconds each, every one of them waiting
# on a fetch which went on to complete normally (issue 5272).

from unittest import mock

from shakenfist.artifact import Artifact
from shakenfist.artifact import BLOB_URL
from shakenfist import images
from shakenfist.tests import base


ARTIFACT_UUID = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'


def _artifact():
    return Artifact({
        'uuid': ARTIFACT_UUID,
        'version': Artifact.current_version,
        'artifact_type': Artifact.TYPE_IMAGE,
        'source_url': 'https://images.shakenfist.com/rocky:8',
        'name': 'rocky:8',
        'namespace': 'system'
        })


class RecordFetchProgressTestCase(base.ShakenFistTestCase):
    @mock.patch('shakenfist.artifact.Artifact._update_attributes')
    def test_the_byte_count_is_written_under_a_field_mask(self, mock_update):
        """A whole-object write would push this writer's cached
        snapshot of max_versions and highest_index over whatever a
        concurrent writer of those had committed."""
        _artifact().record_fetch_progress(288768)
        mock_update.assert_called_once_with(fetch_progress=288768)

    @mock.patch('shakenfist.artifact.Artifact._update_attributes')
    def test_the_count_is_stored_as_an_integer(self, mock_update):
        """http_fetch() hands over a running byte count, but the column
        is an integer and a float would round trip as one."""
        _artifact().record_fetch_progress(288768.0)
        mock_update.assert_called_once_with(fetch_progress=288768)

    @mock.patch('shakenfist.artifact.Artifact._load_attributes')
    def test_the_count_reads_back(self, mock_load):
        mock_load.return_value = mock.MagicMock(fetch_progress=1992924160)
        self.assertEqual(1992924160, _artifact().fetch_progress)

    @mock.patch('shakenfist.artifact.Artifact._load_attributes',
                return_value=None)
    def test_an_artifact_with_no_attributes_row_shows_nothing(self, _mock):
        self.assertEqual(0, _artifact().fetch_progress)

    @mock.patch('shakenfist.mariadb.update_artifact_attributes')
    @mock.patch('shakenfist.mariadb.create_artifact_attributes')
    @mock.patch('shakenfist.mariadb.get_artifact_attributes')
    @mock.patch('shakenfist.mariadb.set_state')
    @mock.patch('shakenfist.mariadb.get_state')
    def test_an_in_memory_artifact_writes_no_row(
            self, _mock_get_state, _mock_set_state, mock_get_attrs,
            mock_create_attrs, mock_update_attrs):
        """In-memory only artifacts never touch the database; the row
        would be orphaned forever because hard_delete() early-returns
        for them (issue 3532). A blob-reference artifact has no mirror
        fetch to report anyway."""
        a = Artifact.new(
            Artifact.TYPE_IMAGE, BLOB_URL + 'abc123', namespace='system')
        a.record_fetch_progress(1024)

        self.assertEqual(0, a.fetch_progress)
        mock_get_attrs.assert_not_called()
        mock_create_attrs.assert_not_called()
        mock_update_attrs.assert_not_called()


class ImageFetchHelperProgressTestCase(base.ShakenFistTestCase):
    """The wiring, which is what makes the figure appear at all."""

    @mock.patch('shakenfist.blob.http_fetch')
    @mock.patch('shakenfist.blob.Blob.new')
    @mock.patch('shakenfist.images.ImageFetchHelper._open_connection')
    def test_the_fetch_reports_progress_to_its_artifact(
            self, mock_open, mock_blob_new, mock_http_fetch):
        a = _artifact()
        mock_open.return_value = mock.MagicMock(headers={})
        mock_blob_new.return_value = mock.MagicMock()

        with mock.patch('shakenfist.images.add_event_multi'):
            images.ImageFetchHelper(None, a)._http_get_inner(
                images.ResolvedImage(a.source_url))

        self.assertEqual(
            a.record_fetch_progress,
            mock_http_fetch.call_args.kwargs['progress_callback'])
