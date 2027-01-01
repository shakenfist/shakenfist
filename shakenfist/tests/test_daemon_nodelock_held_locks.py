# Copyright 2026 Michael Still and contributors

import json
import logging

from shakenfist.daemons.nodelock import main as nodelock
from shakenfist.protos import nodelock_pb2
from shakenfist.tests import base


class _CaptureHandler(logging.Handler):
    """Collect emitted log records for assertion."""

    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


def _requester(caller, pid=1234, lock_id='abcd1234'):
    # The shape NodeLock.__init__ sends.
    return json.dumps({
        'caller': caller,
        'lock_id': lock_id,
        'pid': pid,
        'request_id': None
    }, indent=4, sort_keys=True)


class NodeLockTableTestCase(base.ShakenFistTestCase):
    """The lock table records who holds a key and since when.

    The acquisition time is what makes "held for 23 hours" answerable at
    all, so the request handlers are tested for it as well as for the
    outcomes they have always reported.
    """

    def test_an_unheld_key_is_granted_and_timed(self):
        locks = {}
        self.assertEqual(
            nodelock_pb2.LockReply.OK,
            nodelock.handle_lock_request(locks, 'a-lock', 'me', None, 100.0))
        self.assertEqual('me', locks['a-lock'].requester)
        self.assertEqual(100.0, locks['a-lock'].acquired_at)

    def test_the_holder_re_requesting_keeps_its_first_timestamp(self):
        # A re-entrant acquire which reset the clock would hide exactly
        # the lock this warning exists to find.
        locks = {}
        nodelock.handle_lock_request(locks, 'a-lock', 'me', None, 100.0)
        self.assertEqual(
            nodelock_pb2.LockReply.ALREADY_HELD,
            nodelock.handle_lock_request(locks, 'a-lock', 'me', None, 500.0))
        self.assertEqual(100.0, locks['a-lock'].acquired_at)

    def test_another_requester_is_denied_and_changes_nothing(self):
        locks = {}
        nodelock.handle_lock_request(locks, 'a-lock', 'me', None, 100.0)
        self.assertEqual(
            nodelock_pb2.LockReply.DENIED,
            nodelock.handle_lock_request(locks, 'a-lock', 'you', None, 500.0))
        self.assertEqual('me', locks['a-lock'].requester)
        self.assertEqual(100.0, locks['a-lock'].acquired_at)

    def test_the_holder_may_unlock(self):
        locks = {}
        nodelock.handle_lock_request(locks, 'a-lock', 'me', None, 100.0)
        self.assertEqual(
            nodelock_pb2.UnlockReply.OK,
            nodelock.handle_unlock_request(locks, 'a-lock', 'me'))
        self.assertEqual({}, locks)

    def test_a_non_holder_may_not_unlock(self):
        locks = {}
        nodelock.handle_lock_request(locks, 'a-lock', 'me', None, 100.0)
        self.assertEqual(
            nodelock_pb2.UnlockReply.NOT_HELD,
            nodelock.handle_unlock_request(locks, 'a-lock', 'you'))
        self.assertEqual('me', locks['a-lock'].requester)

    def test_unlocking_an_unheld_key_is_not_held(self):
        locks = {}
        self.assertEqual(
            nodelock_pb2.UnlockReply.NOT_HELD,
            nodelock.handle_unlock_request(locks, 'a-lock', 'me'))


class NodeLockHeldWarningTestCase(base.ShakenFistTestCase):
    """A lock held for an unreasonable time is reported, with its holder.

    Issue 5494: the daemon was the only thing which knew who held a
    wedged node lock, and it never said.
    """

    def setUp(self):
        super().setUp()

        self.capture = _CaptureHandler()
        logger = logging.getLogger('shakenfist.daemons.nodelock.main')
        logger.addHandler(self.capture)
        self.addCleanup(logger.removeHandler, self.capture)

    def _warnings(self):
        return [r for r in self.capture.records
                if r.levelno == logging.WARNING]

    def test_a_young_lock_is_quiet(self):
        locks = {}
        nodelock.handle_lock_request(
            locks, 'a-lock', _requester('blob.py:849:ensure_local()'), None, 100.0)
        nodelock.warn_about_held_locks(
            locks, 100.0 + nodelock.HELD_WARNING_AGE - 1)
        self.assertEqual([], self._warnings())

    def test_an_old_lock_names_its_key_age_and_holder(self):
        locks = {}
        nodelock.handle_lock_request(
            locks, 'blob-42dfccea-transfer',
            _requester('blob.py:849:ensure_local()', pid=3532350), None, 100.0)
        nodelock.warn_about_held_locks(locks, 100.0 + 83225.18)

        warnings = self._warnings()
        self.assertEqual(1, len(warnings))
        fields = warnings[0].extra_fields
        self.assertEqual('blob-42dfccea-transfer', fields['lock'])
        self.assertEqual(83225.18, fields['age'])
        self.assertEqual(3532350, fields['pid'])
        self.assertEqual('blob.py:849:ensure_local()', fields['caller'])

    def test_a_held_lock_is_reported_once_per_interval(self):
        # Not once per sweep: the accept loop wakes five times a second,
        # which is what issue 5492 cost on the waiting side.
        locks = {}
        nodelock.handle_lock_request(
            locks, 'a-lock', _requester('blob.py:849:ensure_local()'), None, 100.0)

        first = 100.0 + nodelock.HELD_WARNING_AGE
        for sweep in range(20):
            nodelock.warn_about_held_locks(locks, first + sweep * 0.2)
        self.assertEqual(1, len(self._warnings()))

        nodelock.warn_about_held_locks(
            locks, first + nodelock.HELD_WARNING_INTERVAL)
        self.assertEqual(2, len(self._warnings()))

    def test_a_released_key_stops_being_reported(self):
        locks = {}
        nodelock.handle_lock_request(
            locks, 'a-lock', _requester('blob.py:849:ensure_local()'), None, 100.0)
        nodelock.warn_about_held_locks(
            locks, 100.0 + nodelock.HELD_WARNING_AGE)
        nodelock.handle_unlock_request(
            locks, 'a-lock', _requester('blob.py:849:ensure_local()'))

        nodelock.warn_about_held_locks(
            locks, 100.0 + nodelock.HELD_WARNING_AGE * 10)
        self.assertEqual(1, len(self._warnings()))

    def test_a_re_acquired_key_starts_a_fresh_clock(self):
        locks = {}
        requester = _requester('blob.py:849:ensure_local()')
        nodelock.handle_lock_request(locks, 'a-lock', requester, None, 100.0)
        nodelock.handle_unlock_request(locks, 'a-lock', requester)
        nodelock.handle_lock_request(
            locks, 'a-lock', _requester('blob.py:849:ensure_local()', pid=99), None, 100000.0)

        nodelock.warn_about_held_locks(
            locks, 100000.0 + nodelock.HELD_WARNING_AGE - 1)
        self.assertEqual([], self._warnings())

    def test_a_requester_which_is_not_json_is_logged_as_text(self):
        # The requester arrives off a socket. A value this daemon cannot
        # parse is still the only clue there is, so it is reported rather
        # than dropped.
        locks = {}
        nodelock.handle_lock_request(locks, 'a-lock', 'not json at all', None, 100.0)
        nodelock.warn_about_held_locks(
            locks, 100.0 + nodelock.HELD_WARNING_AGE)

        warnings = self._warnings()
        self.assertEqual(1, len(warnings))
        self.assertEqual(
            'not json at all', warnings[0].extra_fields['requester'])
