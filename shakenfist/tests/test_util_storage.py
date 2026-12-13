# Copyright 2026 Michael Still and contributors

"""Tests for shakenfist/util/storage.py.

The module exists because os.makedirs(exist_ok=True) was being used as an
existence check on a per-pass daemon path, and its FileExistsError means
three different things -- a file in the way, a dangling symlink, or a
filesystem which has stopped answering stat(). Issue 5285 was the third, and
the daemons reported it as an undifferentiated traceback once a second for
an hour. These tests pin both halves of the answer: that the three cases are
told apart by name, and that each is said once per change.
"""

import errno
import os
import tempfile
from unittest import mock

from shakenfist.tests import base
from shakenfist.util import storage


class DescribePathTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        self.tempdir = tempdir.name

    def _path(self, name):
        return os.path.join(self.tempdir, name)

    def test_directory_is_usable(self):
        self.assertEqual(storage.USABLE, storage.describe_path(self.tempdir))

    def test_absent_path(self):
        self.assertEqual(
            storage.ABSENT, storage.describe_path(self._path('nope')))

    def test_regular_file_in_the_way(self):
        path = self._path('file')
        with open(path, 'w') as f:
            f.write('')
        self.assertEqual(
            'a regular file where a directory belongs',
            storage.describe_path(path))

    def test_dangling_symlink_names_its_target(self):
        path = self._path('dangling')
        os.symlink('/srv/shakenfist/gone', path)
        self.assertEqual(
            'a dangling symlink to /srv/shakenfist/gone',
            storage.describe_path(path))

    def test_symlink_to_a_file_is_reported_as_a_symlink(self):
        target = self._path('target')
        with open(target, 'w') as f:
            f.write('')
        path = self._path('link')
        os.symlink(target, path)
        self.assertEqual(
            'a regular file reached through a symlink where a directory '
            'belongs', storage.describe_path(path))

    def test_symlink_to_a_directory_is_usable(self):
        # os.stat() follows the link, and a directory reached through one is
        # a perfectly good place to keep blobs.
        path = self._path('dirlink')
        os.symlink(self.tempdir, path)
        self.assertEqual(storage.USABLE, storage.describe_path(path))

    def test_dead_filesystem_names_the_errno(self):
        # The sf-1 case: an XFS whose log has shut down EIOs even for stat.
        # The errno is in the message because that is what an operator
        # correlates against the kernel log.
        with base.unstatable_path(
                self.tempdir, errno.EIO, 'Input/output error'):
            description = storage.describe_path(self.tempdir)
        self.assertEqual(
            'unstatable (Input/output error, errno 5)', description)

    def test_departed_device_names_the_errno(self):
        with base.unstatable_path(
                self.tempdir, errno.ENODEV, 'No such device'):
            description = storage.describe_path(self.tempdir)
        self.assertEqual('unstatable (No such device, errno 19)', description)

    def test_a_dead_filesystem_is_not_reported_as_absent(self):
        # The distinction the whole module is for: ENOENT means "not
        # provisioned yet" and is repaired, anything else means "the storage
        # is not answering" and is reported. They must never be conflated.
        with base.unstatable_path(
                self.tempdir, errno.EIO, 'Input/output error'):
            self.assertNotEqual(
                storage.ABSENT, storage.describe_path(self.tempdir))


class StorageDirectoriesTestCase(base.ShakenFistTestCase):
    def setUp(self):
        super().setUp()
        tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        self.tempdir = tempdir.name
        self.sd = storage.StorageDirectories()

    def _path(self, name):
        return os.path.join(self.tempdir, name)

    def test_absent_directory_is_created_silently(self):
        path = self._path('made')
        with mock.patch.object(storage, 'LOG') as mock_log:
            self.assertTrue(self.sd.ensure(path))
        self.assertTrue(os.path.isdir(path))
        mock_log.with_fields.assert_not_called()

    def test_existing_directory_is_silent(self):
        with mock.patch.object(storage, 'LOG') as mock_log:
            self.assertTrue(self.sd.ensure(self.tempdir))
        mock_log.with_fields.assert_not_called()

    def test_a_file_in_the_way_is_refused_not_raised(self):
        path = self._path('file')
        with open(path, 'w') as f:
            f.write('')
        self.assertFalse(self.sd.ensure(path))

    def test_the_fault_is_logged_once_not_once_per_pass(self):
        # The whole point of issue 5285: ten passes over a broken path are
        # one log line, not ten tracebacks.
        path = self._path('file')
        with open(path, 'w') as f:
            f.write('')
        with mock.patch.object(storage, 'LOG') as mock_log:
            for _ in range(10):
                self.assertFalse(self.sd.ensure(path))
        self.assertEqual(
            1, mock_log.with_fields.return_value.error.call_count)
        self.assertIn(
            'a regular file where a directory belongs',
            mock_log.with_fields.return_value.error.call_args[0][0])
        # And the structured fields carry the state, so the fault is
        # queryable as well as greppable.
        self.assertEqual(
            {'path': path, 'state': 'a regular file where a directory '
                                    'belongs'},
            mock_log.with_fields.call_args[0][0])

    def test_recovery_is_logged_once(self):
        path = self._path('file')
        with open(path, 'w') as f:
            f.write('')
        with mock.patch.object(storage, 'LOG') as mock_log:
            self.assertFalse(self.sd.ensure(path))
            os.unlink(path)
            for _ in range(5):
                self.assertTrue(self.sd.ensure(path))
        self.assertEqual(
            1, mock_log.with_fields.return_value.error.call_count)
        self.assertEqual(
            1, mock_log.with_fields.return_value.info.call_count)
        self.assertIn(
            'usable again',
            mock_log.with_fields.return_value.info.call_args[0][0])

    def test_a_changed_fault_is_logged_again(self):
        # The memo holds which conclusion was reported, not merely that one
        # was, so a path which moves from one fault to another says so --
        # "somebody left a file here" and "the disk is gone" want different
        # responses.
        path = self._path('file')
        with open(path, 'w') as f:
            f.write('')
        with mock.patch.object(storage, 'LOG') as mock_log:
            self.assertFalse(self.sd.ensure(path))
            with base.unstatable_path(
                    self.tempdir, errno.EIO, 'Input/output error'):
                self.assertFalse(self.sd.ensure(path))
        self.assertEqual(
            2, mock_log.with_fields.return_value.error.call_count)
        self.assertIn(
            'errno 5',
            mock_log.with_fields.return_value.error.call_args[0][0])

    def test_an_uncreatable_path_is_reported_not_raised(self):
        # makedirs can fail after the stat said absent: another process
        # creating a file there, or a filesystem which stopped answering in
        # between. The guard sits where the exception is raised.
        path = self._path('made')
        with mock.patch.object(
                storage.os, 'makedirs',
                side_effect=OSError(errno.EROFS, 'Read-only file system')), \
                mock.patch.object(storage, 'LOG') as mock_log:
            self.assertFalse(self.sd.ensure(path))
        self.assertIn(
            'uncreatable (Read-only file system, errno 30)',
            mock_log.with_fields.return_value.error.call_args[0][0])

    def test_statvfs_answers_for_a_usable_directory(self):
        self.assertIsNotNone(self.sd.statvfs(self.tempdir))

    def test_statvfs_refuses_a_path_which_is_not_a_directory(self):
        path = self._path('file')
        with open(path, 'w') as f:
            f.write('')
        self.assertIsNone(self.sd.statvfs(path))

    def test_statvfs_failing_after_ensure_is_reported_not_raised(self):
        # A filesystem can stop answering between the stat ensure() made and
        # the statvfs the caller wanted, and a caller after a number has no
        # more use for an exception here than it had there.
        with mock.patch.object(
                storage.os, 'statvfs',
                side_effect=OSError(errno.EIO, 'Input/output error')), \
                mock.patch.object(storage, 'LOG') as mock_log:
            self.assertIsNone(self.sd.statvfs(self.tempdir))
        self.assertIn(
            'unstatable (Input/output error, errno 5)',
            mock_log.with_fields.return_value.error.call_args[0][0])

    def test_a_statvfs_which_fails_every_pass_is_reported_once(self):
        # stat answering while statvfs does not is the case which, reported
        # twice within one call, would flip the memo between "usable again"
        # and the fault and so log two lines every pass -- the flood again by
        # another route. A public method makes exactly one report per call.
        with mock.patch.object(
                storage.os, 'statvfs',
                side_effect=OSError(errno.EIO, 'Input/output error')), \
                mock.patch.object(storage, 'LOG') as mock_log:
            for _ in range(10):
                self.assertIsNone(self.sd.statvfs(self.tempdir))
        self.assertEqual(
            1, mock_log.with_fields.return_value.error.call_count)
        self.assertEqual(
            0, mock_log.with_fields.return_value.info.call_count)

    def test_each_path_is_remembered_separately(self):
        good = self._path('good')
        bad = self._path('bad')
        with open(bad, 'w') as f:
            f.write('')
        with mock.patch.object(storage, 'LOG') as mock_log:
            self.assertTrue(self.sd.ensure(good))
            self.assertFalse(self.sd.ensure(bad))
            self.assertTrue(self.sd.ensure(good))
            self.assertFalse(self.sd.ensure(bad))
        self.assertEqual(
            1, mock_log.with_fields.return_value.error.call_count)
