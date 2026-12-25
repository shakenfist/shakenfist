# Copyright 2026 Michael Still and contributors

"""A failed uploads read must not read as "this node has no uploads".

``GetUploadsReply`` carries a single repeated field, so a handler which
answers it with an OK status has nowhere to say the read did not happen,
and ``_direct_get_uploads()`` used to end ``except OperationalError:
return []`` as well -- so on a node talking to MariaDB directly a lock
wait timeout, a deadlock or a dropped connection arrived as an
authoritative empty list.

``remove_stale_uploads_for_this_node()`` uses that list as a
*complement* set: it unlinks every UUID-named file in the upload spool
whose uuid is not in it. An empty answer is therefore an instruction to
delete the node's whole spool, which is the blob-store defect of #3638
on another object type (#5425).
"""

import os
import tempfile
from unittest import mock

import grpc
from sqlalchemy.exc import OperationalError

from shakenfist.config import BaseSettings
from shakenfist.daemons.database import main as daemons_database_main
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.protos import database_pb2
from shakenfist.schema.upload import UploadData
from shakenfist.tests import base
from shakenfist import upload


UPLOAD_UUID = '12345678-1234-4321-8234-123456789012'


class FakeConfig(BaseSettings):
    NODE_NAME: str = 'abigcomputer'
    STORAGE_PATH: str = '/srv/shakenfist'


class FakeRpcError(grpc.RpcError):
    def __init__(self, code, details=None):
        self._code = code
        self._details = details

    def code(self):
        return self._code

    def details(self):
        return self._details


class DirectUploadsReadTestCase(base.ShakenFistTestCase):
    """The direct accessor feeds both the servicer and the local node.

    Fixing the handler alone would not help, because the exception never
    reaches it while the accessor below flattens the failure on its way
    out -- and the direct path is also the one the cleaner uses on a node
    which reads MariaDB itself.
    """

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_operational_error_is_none_not_an_empty_list(self, mock_engine):
        mock_engine.return_value.connect.side_effect = OperationalError(
            'SELECT', {}, Exception('lock wait timeout exceeded'))
        self.assertIsNone(
            mariadb._direct_get_uploads(node='abigcomputer'))

    @mock.patch('shakenfist.mariadb._get_engine')
    def test_a_genuinely_empty_read_still_returns_a_list(self, mock_engine):
        # The negative control. Without it the test above passes just as
        # well against an accessor which fails unconditionally.
        conn = mock_engine.return_value.connect.return_value.__enter__
        conn.return_value.execute.return_value.fetchall.return_value = []
        self.assertEqual([], mariadb._direct_get_uploads(node='abigcomputer'))


class GetUploadsWrapperTestCase(base.ShakenFistTestCase):
    @mock.patch('shakenfist.mariadb._direct_get_uploads', return_value=None)
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_direct_failure_raises(self, mock_use, mock_get):
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_uploads, 'abigcomputer')

    @mock.patch('shakenfist.mariadb._direct_get_uploads', return_value=[])
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=False)
    def test_direct_empty_does_not_raise(self, mock_use, mock_get):
        self.assertEqual([], mariadb.get_uploads('abigcomputer'))

    @mock.patch('shakenfist.mariadb._get_database_stub')
    @mock.patch('shakenfist.mariadb._use_database_service',
                return_value=True)
    def test_grpc_failure_raises(self, mock_use, mock_stub):
        # The transport which already raised, pinned so the two paths
        # cannot drift apart again.
        mock_stub.return_value.GetUploads.side_effect = FakeRpcError(
            grpc.StatusCode.UNIMPLEMENTED)
        self.assertRaises(
            exceptions.DatabaseUnavailable,
            mariadb.get_uploads, 'abigcomputer')


class GetUploadsServicerTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        self.servicer = daemons_database_main.DatabaseService(
            mock.MagicMock())
        self.request = database_pb2.GetUploadsRequest(node='abigcomputer')

    @mock.patch('shakenfist.mariadb._direct_get_uploads', return_value=None)
    def test_failed_read_is_unavailable_not_an_empty_reply(self, mock_get):
        # UNAVAILABLE specifically: _grpc_call retries it and raises
        # DatabaseUnavailable once the budget is spent, which is what
        # the cleaner now handles.
        context = mock.MagicMock()

        reply = self.servicer.GetUploads(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.UNAVAILABLE)
        self.assertEqual([], list(reply.uploads))

    @mock.patch('shakenfist.mariadb._direct_get_uploads', return_value=[])
    def test_genuinely_empty_is_not_an_error(self, mock_get):
        context = mock.MagicMock()

        reply = self.servicer.GetUploads(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual([], list(reply.uploads))

    @mock.patch('shakenfist.mariadb._direct_get_uploads',
                side_effect=ValueError('boom'))
    def test_unexpected_exception_is_internal(self, mock_get):
        # INTERNAL rather than UNAVAILABLE: a bug in the handler is not a
        # transient outage, so retrying it wastes the caller's budget.
        context = mock.MagicMock()

        reply = self.servicer.GetUploads(self.request, context)

        context.set_code.assert_called_once_with(grpc.StatusCode.INTERNAL)
        self.assertEqual([], list(reply.uploads))

    @mock.patch('shakenfist.mariadb._direct_get_uploads')
    def test_a_real_row_still_arrives(self, mock_get):
        # The negative control for the handler: a reply which carried no
        # rows under any condition would satisfy every assertion above.
        mock_get.return_value = [
            UploadData(uuid=UPLOAD_UUID, node='abigcomputer',
                       created_at=1234567890.0, version=5)]
        context = mock.MagicMock()

        reply = self.servicer.GetUploads(self.request, context)

        context.set_code.assert_not_called()
        self.assertEqual([UPLOAD_UUID], [u.uuid for u in reply.uploads])


class StaleUploadSweepFailedReadTestCase(base.ShakenFistTestCase):
    """The caller which turned an unreadable list into a deleted spool."""

    def _spool(self):
        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        upload_dir = os.path.join(tempdir.name, 'uploads')
        os.makedirs(upload_dir)
        path = os.path.join(upload_dir, UPLOAD_UUID)
        with open(path, 'w') as f:
            f.write('...')
        return tempdir.name, path

    @mock.patch('shakenfist.upload.mariadb.get_uploads',
                side_effect=exceptions.DatabaseUnavailable('gone away'))
    def test_failed_read_deletes_nothing(self, mock_get_uploads):
        storage_path, upload_path = self._spool()

        with mock.patch('shakenfist.upload.config',
                        FakeConfig(STORAGE_PATH=storage_path)):
            upload.remove_stale_uploads_for_this_node()

        self.assertTrue(os.path.exists(upload_path))

    @mock.patch('shakenfist.upload.mariadb.get_uploads',
                side_effect=exceptions.DatabaseCallFailed('refused'))
    def test_a_refused_call_also_deletes_nothing(self, mock_get_uploads):
        # DatabaseCallFailed is the subclass an oversized reply arrives
        # as, and it is the one #3638 actually saw in production. The
        # except clause catches the parent, so this is the proof that it
        # covers both rather than only the retryable half.
        storage_path, upload_path = self._spool()

        with mock.patch('shakenfist.upload.config',
                        FakeConfig(STORAGE_PATH=storage_path)):
            upload.remove_stale_uploads_for_this_node()

        self.assertTrue(os.path.exists(upload_path))

    @mock.patch('shakenfist.upload.mariadb.get_uploads', return_value=[])
    def test_an_authoritative_empty_list_still_deletes(self, mock_get_uploads):
        # The floor this fix must not raise: a node with no upload rows
        # and a leftover file still gets the file collected.
        storage_path, upload_path = self._spool()

        with mock.patch('shakenfist.upload.config',
                        FakeConfig(STORAGE_PATH=storage_path)):
            upload.remove_stale_uploads_for_this_node()

        self.assertFalse(os.path.exists(upload_path))


class AbandonedUploadSweepFailedReadTestCase(base.ShakenFistTestCase):
    """The quieter half: a sweep must not report a healthy empty pass.

    This caller only iterates, so it cannot delete anything wrongly, but
    letting the exception out of here would abandon the rest of the
    cluster daemon's maintenance pass rather than just this sweep.
    """

    @mock.patch('shakenfist.upload.Upload')
    @mock.patch('shakenfist.upload.mariadb.get_uploads',
                side_effect=exceptions.DatabaseUnavailable('gone away'))
    def test_failed_read_deletes_nothing_and_does_not_propagate(
            self, mock_get_uploads, mock_upload):
        upload.remove_abandoned_uploads()

        mock_upload.assert_not_called()

    @mock.patch('shakenfist.upload.Upload')
    @mock.patch('shakenfist.upload.mariadb.get_uploads')
    def test_a_readable_list_is_still_cleaned_up(
            self, mock_get_uploads, mock_upload):
        # The negative control: without it the test above passes against
        # a sweep which has stopped deleting anything at all.
        mock_get_uploads.return_value = [
            UploadData(uuid=UPLOAD_UUID, node='abigcomputer',
                       created_at=1.0, version=5)]

        upload.remove_abandoned_uploads()

        mock_upload.return_value.hard_delete.assert_called_once_with()
