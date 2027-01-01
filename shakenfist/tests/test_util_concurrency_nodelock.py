import json
import os
from unittest import mock

import testtools

from shakenfist import exceptions
from shakenfist.baseobject import DatabaseBackedObject
from shakenfist.tests import base
from shakenfist.util import concurrency as util_concurrency


class NodeLockTimeoutTestCase(base.ShakenFistTestCase):
    """NodeLock(timeout=...) is a bounded wait. The default, unbounded
    wait, must keep retrying forever, and a timeout must only fire once
    it has genuinely elapsed."""

    @mock.patch('time.sleep')
    @mock.patch('shakenfist.util.concurrency._node_lock_request')
    def test_no_timeout_retries_until_granted(
            self, mock_request, mock_sleep):
        # Fails four times, then granted on the fifth request. The sixth
        # value answers __exit__'s unlock request.
        mock_request.side_effect = [False, False, False, False, True, True]

        with util_concurrency.NodeLock('some-lock'):
            pass

        # Four failed lock requests, then a fifth which is granted, then
        # the unlock request on the way out.
        self.assertEqual(6, mock_request.call_count)

    @mock.patch('time.time')
    @mock.patch('time.sleep')
    @mock.patch('shakenfist.util.concurrency._node_lock_request',
                return_value=False)
    def test_timeout_raises_when_never_granted(
            self, mock_request, mock_sleep, mock_time):
        # start_time reads 0.0, and every subsequent check advances the
        # clock well past a 1 second timeout without a real sleep.
        mock_time.side_effect = [0.0] + [i * 0.5 for i in range(1, 20)]

        with testtools.ExpectedException(exceptions.NodeLockTimeout):
            with util_concurrency.NodeLock('some-lock', timeout=1):
                pass

        # No unlock request is sent: __enter__ raised, so the context
        # body and __exit__ never run (Python does not call __exit__
        # when __enter__ itself raises).
        self.assertTrue(mock_request.called)

    @mock.patch('time.sleep')
    @mock.patch('shakenfist.util.concurrency._node_lock_request',
                return_value=True)
    def test_timeout_not_raised_when_granted_first_time(
            self, mock_request, mock_sleep):
        with util_concurrency.NodeLock('some-lock', timeout=5):
            pass

        # One lock request, one unlock request. Never timed out.
        self.assertEqual(2, mock_request.call_count)
        mock_sleep.assert_not_called()


class GetLockNodeTimeoutTestCase(base.ShakenFistTestCase):
    """get_lock(global_scope=False, ...) must hand node_timeout to
    NodeLock, and must never hand it the cluster-only timeout keyword."""

    def setUp(self):
        super().setUp()
        self.obj = DatabaseBackedObject(
            '12345678-1234-4321-8234-123456789012')

    @mock.patch('shakenfist.baseobject.util_concurrency.NodeLock')
    def test_node_timeout_passed_through(self, mock_nodelock):
        self.obj.get_lock(global_scope=False, node_timeout=2)
        mock_nodelock.assert_called_once_with(
            f'{self.obj.object_type}-{self.obj.uuid}', timeout=2)

    @mock.patch('shakenfist.baseobject.util_concurrency.NodeLock')
    def test_cluster_timeout_not_passed_to_node_lock(self, mock_nodelock):
        # timeout=120 is sf-queues restore's cluster-lock timeout
        # (see get_lock() in baseobject.py). It must not reach NodeLock,
        # which would start timing out a call that has never timed out
        # before.
        self.obj.get_lock(global_scope=False, timeout=120)
        mock_nodelock.assert_called_once_with(
            f'{self.obj.object_type}-{self.obj.uuid}', timeout=None)


class NodeLockUnlockFailureTestCase(base.ShakenFistTestCase):
    """A failed unlock must not fail an operation whose work is done.

    The nodelock daemon drops its whole lock table when it restarts, and
    deletes a key before it answers the unlock, so a transport error on
    the way out does not mean the lock is still held. Raising one failed
    completed operations and masked the body's own exception (issue
    4902)."""

    @mock.patch('time.sleep')
    @mock.patch('shakenfist.util.concurrency._node_lock_request')
    def test_connection_reset_on_unlock_is_swallowed(
            self, mock_request, mock_sleep):
        # The lock is granted, then every unlock attempt is reset by a
        # nodelock daemon which is going away.
        mock_request.side_effect = [
            True,
            ConnectionResetError(104, 'Connection reset by peer'),
            ConnectionResetError(104, 'Connection reset by peer'),
            ConnectionResetError(104, 'Connection reset by peer'),
        ]

        executed = []
        with util_concurrency.NodeLock('some-lock'):
            executed.append(True)

        self.assertEqual([True], executed)
        self.assertEqual(
            1 + util_concurrency.NODELOCK_UNLOCK_ATTEMPTS,
            mock_request.call_count)

    @mock.patch('time.sleep')
    @mock.patch('shakenfist.util.concurrency._node_lock_request')
    def test_unlock_is_retried_before_giving_up(
            self, mock_request, mock_sleep):
        # A refused connection is not proof the daemon is gone -- a full
        # listen backlog refuses too -- so the unlock is retried, and a
        # second attempt which succeeds really does release the lock.
        mock_request.side_effect = [
            True,
            ConnectionRefusedError(111, 'Connection refused'),
            True,
        ]

        with util_concurrency.NodeLock('some-lock'):
            pass

        self.assertEqual(3, mock_request.call_count)
        mock_sleep.assert_called_once_with(
            util_concurrency.NODELOCK_UNLOCK_RETRY_INTERVAL)

    @mock.patch('time.sleep')
    @mock.patch('shakenfist.util.concurrency._node_lock_request')
    def test_missing_socket_on_unlock_is_swallowed(
            self, mock_request, mock_sleep):
        mock_request.side_effect = [
            True,
            exceptions.MissingNodeLockSocket(),
            FileNotFoundError(2, 'No such file or directory'),
            exceptions.TruncatedNodeLockResponse(),
        ]

        with util_concurrency.NodeLock('some-lock'):
            pass

        self.assertEqual(
            1 + util_concurrency.NODELOCK_UNLOCK_ATTEMPTS,
            mock_request.call_count)

    @mock.patch('time.sleep')
    @mock.patch('shakenfist.util.concurrency._node_lock_request')
    def test_unknown_reply_on_unlock_still_raises(
            self, mock_request, mock_sleep):
        # A reply which parses but carries no known field is a bug in the
        # nodelock protocol rather than a daemon which is restarting, and
        # health_check_nodelock() pins the same decision.
        mock_request.side_effect = [
            True, exceptions.UnknownNodeLockReplyException()]

        with testtools.ExpectedException(
                exceptions.UnknownNodeLockReplyException):
            with util_concurrency.NodeLock('some-lock'):
                pass

    @mock.patch('time.sleep')
    @mock.patch('shakenfist.util.concurrency._node_lock_request')
    def test_body_exception_is_not_masked_by_unlock_failure(
            self, mock_request, mock_sleep):
        # __exit__ must not replace the body's exception with its own,
        # and must not suppress it either.
        mock_request.side_effect = [
            True,
            ConnectionResetError(104, 'Connection reset by peer'),
            ConnectionResetError(104, 'Connection reset by peer'),
            ConnectionResetError(104, 'Connection reset by peer'),
        ]

        with testtools.ExpectedException(exceptions.DeadNetwork):
            with util_concurrency.NodeLock('some-lock'):
                raise exceptions.DeadNetwork('the body failed')

    @mock.patch('time.sleep')
    @mock.patch('shakenfist.util.concurrency._node_lock_request')
    def test_programming_error_on_unlock_still_raises(
            self, mock_request, mock_sleep):
        # Only transport errors are swallowed. Anything else escaping the
        # unlock is a bug, and a bug is still loud.
        mock_request.side_effect = [True, AttributeError('not a transport')]

        with testtools.ExpectedException(AttributeError):
            with util_concurrency.NodeLock('some-lock'):
                pass


class NodeLockUnavailableTypeTestCase(base.ShakenFistTestCase):
    def test_it_is_a_lock_exception(self):
        # Like NodeLockTimeout: the caller did not get the lock. A
        # handler which skips an item it cannot lock (stray_nics
        # catches LockException) must skip this one too.
        self.assertTrue(issubclass(
            exceptions.NodeLockUnavailable, exceptions.LockException))

    def test_a_blob_transfer_retries_it(self):
        # Blob.ensure_local() retries a transfer whose lock could not
        # be taken. A refused nodelock connection used to reach it as a
        # ConnectionRefusedError, which it caught; it now arrives as
        # NodeLockUnavailable, and must still be retried rather than
        # fail the replication outright.
        from shakenfist.blob import Blob

        b = mock.MagicMock()
        b.STATE_CREATED = Blob.STATE_CREATED
        b.state.value = Blob.STATE_CREATED
        b.depends_on = None
        with mock.patch.object(Blob, 'filepath', return_value='/nonexistent'):
            with mock.patch('shakenfist.blob.os.path.exists',
                            return_value=False):
                with mock.patch('shakenfist.blob.add_event_multi'):
                    with mock.patch('shakenfist.blob.time.sleep'):
                        with mock.patch(
                                'shakenfist.blob.util_concurrency.NodeLock',
                                side_effect=[
                                    exceptions.NodeLockUnavailable('gone'),
                                    mock.MagicMock()]) as mock_lock:
                            Blob.ensure_local(b)

        self.assertEqual(2, mock_lock.call_count)
        b._attempt_transfer.assert_called_once()


class NodeLockRequesterTestCase(base.ShakenFistTestCase):
    """The requester describes the holder, for the daemon and for the log.

    It is the only description of a lock's holder the nodelock daemon
    ever sees, so it is what that daemon's held-for-too-long warning
    (issue 5494) can name.
    """

    def test_the_requester_names_the_process(self):
        lock = util_concurrency.NodeLock('some-lock')
        requester = json.loads(lock.requester)
        self.assertEqual(os.getpid(), requester['pid'])
        self.assertIn('caller', requester)
        self.assertIn('lock_id', requester)
        self.assertIn('request_id', requester)

    def test_the_waiter_log_carries_those_fields(self):
        # with_fields() silently ignores anything which is not a dict, so
        # handing it the requester JSON attached no fields at all.
        lock = util_concurrency.NodeLock('some-lock')
        fields = lock.log.extra['extra_fields']
        self.assertEqual(os.getpid(), fields['pid'])
        self.assertEqual('some-lock', fields['name'])
        self.assertIn('caller', fields)


class NodeLockSlowWaitLoggingTestCase(base.ShakenFistTestCase):
    """A waiter reports a slow wait periodically, not on every pass.

    The acquire loop spins five times a second, and the 'Waiting to
    acquire lock' line used to be emitted on every one of those passes
    once the wait passed five seconds -- 3,373,916 INFO lines in a day
    on one node (issue 5492)."""

    def _fake_clock(self):
        # Advancing the clock from sleep() rather than from a
        # side_effect list keeps the loop honest for as many passes as
        # the test needs, and leaves time.time() answerable by the
        # logging module, which calls it for every record on Python
        # 3.12 and earlier.
        clock = {'now': 0.0}

        def fake_time():
            return clock['now']

        def fake_sleep(seconds):
            clock['now'] += seconds

        return clock, fake_time, fake_sleep

    def _wait_for_lock(self, mock_request, timeout):
        """Wait out a lock which is never granted, with a fake clock.

        Returns the mocked log and the number of acquire attempts made.
        """
        clock, fake_time, fake_sleep = self._fake_clock()
        lock = util_concurrency.NodeLock('some-lock', timeout=timeout)
        lock.log = mock.MagicMock()

        with mock.patch('time.time', fake_time):
            with mock.patch('time.sleep', fake_sleep):
                with testtools.ExpectedException(exceptions.NodeLockTimeout):
                    lock.__enter__()

        return lock.log, mock_request.call_count

    @mock.patch('shakenfist.util.concurrency._node_lock_request',
                return_value=False)
    def test_slow_wait_is_logged_once_not_every_pass(self, mock_request):
        log, attempts = self._wait_for_lock(mock_request, timeout=10)

        # A ten second wait spins ~51 times and says so once.
        self.assertEqual(
            1, log.with_fields.return_value.info.call_count,
            'the slow wait line was emitted more than once')
        self.assertEqual(
            [mock.call('Waiting to acquire lock')],
            log.with_fields.return_value.info.call_args_list)
        self.assertTrue(attempts > 10)

        # The duration is carried as a field so a reader can see how
        # long the waiter has been there.
        self.assertEqual(
            [mock.call({'duration': float(
                util_concurrency.NODELOCK_SLOW_WAIT_SECONDS)})],
            log.with_fields.call_args_list)

    @mock.patch('shakenfist.util.concurrency._node_lock_request',
                return_value=False)
    def test_a_long_wait_reminds_on_the_reminder_cadence(self, mock_request):
        # Long enough for the first line plus two reminders, and more
        # than six hundred acquire attempts.
        log, attempts = self._wait_for_lock(mock_request, timeout=130)

        self.assertEqual(3, log.with_fields.return_value.info.call_count)
        self.assertEqual(
            [mock.call({'duration': 5.0}),
             mock.call({'duration': 65.0}),
             mock.call({'duration': 125.0})],
            log.with_fields.call_args_list)
        self.assertTrue(attempts > 600)

    @mock.patch('shakenfist.util.concurrency._node_lock_request')
    def test_a_short_wait_says_nothing(self, mock_request):
        # Granted on the eleventh attempt, two seconds in. The twelfth
        # value answers __exit__'s unlock request.
        mock_request.side_effect = [False] * 10 + [True, True]
        clock, fake_time, fake_sleep = self._fake_clock()

        lock = util_concurrency.NodeLock('some-lock')
        lock.log = mock.MagicMock()
        with mock.patch('time.time', fake_time):
            with mock.patch('time.sleep', fake_sleep):
                with lock:
                    pass

        self.assertEqual([], lock.log.mock_calls)


class NodeLockLogFieldsTestCase(base.ShakenFistTestCase):
    """Every line a NodeLock logs names the waiter.

    ``with_fields()`` normalises a dict and answers {} for anything
    else, so handing it the JSON requester string dropped caller,
    lock_id and request_id -- leaving a 'Waiting to acquire lock' line
    which said only which lock, and nothing about who wanted it."""

    def test_requester_fields_reach_the_log(self):
        lock = util_concurrency.NodeLock('some-lock')

        # _extra is the adapter's own field dict, and is what the
        # formatter renders into the JSON record. Asserted against the
        # real adapter rather than a mock, because the defect was the
        # library silently discarding a non-dict.
        fields = lock.log._extra
        self.assertEqual('some-lock', fields.get('name'))
        for field in ('caller', 'lock_id', 'request_id'):
            self.assertIn(field, fields)

    def test_the_wire_requester_is_still_json(self):
        # The nodelock daemon stores the requester verbatim and
        # compares it for equality when unlocking, so the string itself
        # must not change shape.
        lock = util_concurrency.NodeLock('some-lock')

        decoded = json.loads(lock.requester)
        self.assertEqual(
            sorted(['caller', 'lock_id', 'pid', 'request_id']), sorted(decoded))
        for field, value in decoded.items():
            self.assertEqual(value, lock.log._extra[field])
