# Copyright 2026 Michael Still and contributors
#
# Tests for ClusterLock's refresh thread, lost_event signalling, and
# LockNotHeld behaviour. The refresh thread is real and exercised
# end-to-end here -- mariadb.refresh_cluster_lock is mocked, but
# ClusterLock starts its actual threading.Thread on acquire().

import threading
from unittest import mock

from shakenfist import exceptions
from shakenfist import locks
from shakenfist.tests import base


def _wait_for(predicate, timeout=2.0):
    """Spin until ``predicate()`` is true or the timeout fires."""
    end = threading.Event()
    timer = threading.Timer(timeout, end.set)
    timer.daemon = True
    timer.start()
    try:
        while not end.is_set():
            if predicate():
                return True
            end.wait(0.01)
        return predicate()
    finally:
        timer.cancel()


class ClusterLockRefreshTestCase(base.ShakenFistTestCase):
    """ClusterLock starts a refresher on acquire and stops it on release."""

    def _make_lock(self):
        return locks.ClusterLock(
            'cluster', None, None, op='Test', log_ctx=mock.MagicMock())

    @mock.patch('shakenfist.locks.mariadb.acquire_cluster_lock',
                return_value=True)
    @mock.patch('shakenfist.locks.mariadb.release_cluster_lock',
                return_value=True)
    @mock.patch('shakenfist.locks.mariadb.refresh_cluster_lock',
                return_value=True)
    def test_release_stops_refresher(
            self, mock_refresh, mock_release, mock_acquire):
        lock = self._make_lock()
        self.assertTrue(lock.acquire())
        self.assertIsNotNone(lock._refresher)
        lock.release()
        # Thread has been joined -- the handle is cleared and the
        # daemon thread is no longer alive.
        self.assertIsNone(lock._refresher)

    @mock.patch('shakenfist.locks.mariadb.acquire_cluster_lock',
                return_value=True)
    @mock.patch('shakenfist.locks.mariadb.release_cluster_lock',
                return_value=False)
    @mock.patch('shakenfist.locks.mariadb.refresh_cluster_lock',
                return_value=True)
    @mock.patch('shakenfist.locks.mariadb.get_cluster_lock_holder',
                return_value={'holder': None})
    def test_release_raises_lock_not_held_when_row_absent(
            self, mock_get, mock_refresh, mock_release, mock_acquire):
        lock = self._make_lock()
        self.assertTrue(lock.acquire())
        # release_cluster_lock returning False means the row didn't
        # match our lock_id -- e.g. the lease expired and somebody
        # else now holds the row. ClusterLock should treat that as
        # exceptional rather than logging and moving on.
        self.assertRaises(exceptions.LockNotHeld, lock.release)

    @mock.patch('shakenfist.locks.mariadb.acquire_cluster_lock',
                return_value=True)
    @mock.patch('shakenfist.locks.mariadb.release_cluster_lock',
                return_value=True)
    def test_lost_event_set_when_refresh_returns_false(
            self, mock_release, mock_acquire):
        # First refresh returns False -> confirmed loss. Subsequent
        # ones never run (refresher exits).
        with mock.patch(
                'shakenfist.locks.mariadb.refresh_cluster_lock',
                return_value=False):
            with mock.patch.object(
                    locks, 'REFRESH_INTERVAL', new=0):
                lock = self._make_lock()
                self.assertTrue(lock.acquire())
                self.assertTrue(_wait_for(lock.lost_event.is_set))
        # Tidy up so the daemon thread joins cleanly.
        lock.release()

    @mock.patch('shakenfist.locks.mariadb.acquire_cluster_lock',
                return_value=True)
    @mock.patch('shakenfist.locks.mariadb.release_cluster_lock',
                return_value=True)
    def test_transient_refresh_error_does_not_set_lost(
            self, mock_release, mock_acquire):
        # Refresh raises a transient error twice, then succeeds -- the
        # refresher should retry rather than declare the lock lost.
        from sqlalchemy.exc import OperationalError
        call_count = {'n': 0}

        def flaky(*_args, **_kwargs):
            call_count['n'] += 1
            if call_count['n'] <= 2:
                raise OperationalError('stmt', {}, Exception('oops'))
            return True

        with mock.patch(
                'shakenfist.locks.mariadb.refresh_cluster_lock',
                side_effect=flaky):
            with mock.patch.object(locks, 'REFRESH_INTERVAL', new=0):
                with mock.patch.object(locks, 'REFRESH_RETRY', new=0):
                    lock = self._make_lock()
                    self.assertTrue(lock.acquire())
                    # Wait until we have observed at least three
                    # refresh attempts.
                    _wait_for(lambda: call_count['n'] >= 3)
                    self.assertFalse(lock.lost_event.is_set())
        lock.release()


class ClusterLockAbandonWaitTestCase(base.ShakenFistTestCase):
    """A waiter can be asked whether it still wants the lock.

    Issue 5286: a second image fetch of the same URL blocked on the
    artifact lock for the whole of MAX_IMAGE_TRANSFER_SECONDS, nine
    minutes into which its instance was deleted, and then raised a
    timeout which the fetch's error arm answered by deleting an
    instance.
    """

    def _make_lock(self, abandon_if, timeout=120):
        return locks.ClusterLock(
            'artifact', None, 'an-artifact', op='Test', timeout=timeout,
            log_ctx=mock.MagicMock(), abandon_if=abandon_if)

    @mock.patch('shakenfist.locks.mariadb.acquire_cluster_lock',
                return_value=False)
    def test_wait_is_abandoned_when_the_reason_has_gone(self, mock_acquire):
        with mock.patch.object(locks, 'ABANDON_CHECK_INTERVAL', new=0):
            lock = self._make_lock(lambda: 'instance 123 is deleted')
            e = self.assertRaises(
                exceptions.LockWaitAbandoned, lock.__enter__)

        # The reason is carried in the message, because it is the only
        # record an operator gets of why the wait stopped early.
        self.assertIn('instance 123 is deleted', str(e))
        # And it is abandonment rather than a timeout, even though
        # LockWaitAbandoned is a LockException: a caller which treats a
        # timeout as a failure of the work must be able to tell them
        # apart.
        self.assertIsInstance(e, exceptions.LockException)

    @mock.patch('shakenfist.locks.mariadb.acquire_cluster_lock',
                return_value=True)
    @mock.patch('shakenfist.locks.mariadb.release_cluster_lock',
                return_value=True)
    @mock.patch('shakenfist.locks.mariadb.refresh_cluster_lock',
                return_value=True)
    def test_an_uncontended_lock_never_asks(
            self, mock_refresh, mock_release, mock_acquire):
        # The common case is a lock which is free, and the callback
        # reads the database. A caller which has just decided it wants a
        # lock has just decided it wants it.
        asked = []

        with mock.patch.object(locks, 'ABANDON_CHECK_INTERVAL', new=0):
            lock = self._make_lock(lambda: asked.append(True) or 'gone')
            with lock:
                pass

        self.assertEqual([], asked)

    @mock.patch('shakenfist.locks.mariadb.get_cluster_lock_holder',
                return_value={'holder': None})
    @mock.patch('shakenfist.locks.mariadb.acquire_cluster_lock',
                return_value=False)
    def test_an_unreadable_check_keeps_waiting(self, mock_acquire, mock_get):
        # A database blip is not evidence that anything has gone, and
        # raising here would land in the caller's handler for a failed
        # acquisition -- which is the destructive one this exists to
        # avoid.
        def explode():
            raise exceptions.DatabaseUnavailable('no database today')

        with mock.patch.object(locks, 'ABANDON_CHECK_INTERVAL', new=0):
            lock = self._make_lock(explode, timeout=0.1)
            e = self.assertRaises(exceptions.LockException, lock.__enter__)

        self.assertNotIsInstance(e, exceptions.LockWaitAbandoned)
        self.assertIn('timed out', str(e))

    @mock.patch('shakenfist.locks.mariadb.get_cluster_lock_holder',
                return_value={'holder': None})
    @mock.patch('shakenfist.locks.mariadb.acquire_cluster_lock',
                return_value=False)
    def test_a_waiter_which_is_still_wanted_times_out(
            self, mock_acquire, mock_get):
        with mock.patch.object(locks, 'ABANDON_CHECK_INTERVAL', new=0):
            lock = self._make_lock(lambda: None, timeout=0.1)
            e = self.assertRaises(exceptions.LockException, lock.__enter__)

        self.assertNotIsInstance(e, exceptions.LockWaitAbandoned)
