# Copyright 2026 Michael Still and contributors

import os
import socket
import subprocess
from unittest import mock

import psutil

from shakenfist.daemons.nodelock import main as nodelock
from shakenfist.protos import nodelock_pb2
from shakenfist.tests import base


def held(requester, holder, acquired_at=100.0):
    """A lock table entry, defaulting the time these tests do not assert on."""
    return nodelock.HeldLock(
        requester=requester, holder=holder, acquired_at=acquired_at)


def dead_holder():
    """A (pid, create_time) pair naming a process which has exited.

    The start time is read while the child is still running, because it
    cannot be read afterwards -- which is the whole reason a lock records
    it at acquire time rather than deriving it on demand.
    """
    proc = subprocess.Popen(['/bin/sleep', '30'])
    create_time = psutil.Process(proc.pid).create_time()
    proc.kill()
    proc.wait()
    return (proc.pid, create_time)


class NodeLockHolderLivenessTestCase(base.ShakenFistTestCase):
    """A node lock has no lease, so the only thing which can end one is
    its holder saying so -- and an sf-queues worker abandoned at shutdown
    never does. Every later request for that key then waited without
    bound, which filled the worker pool and stopped the node dequeuing
    anything at all (issue 5491). A holder the kernel says has exited
    holds nothing, and its lock is granted to the next requester."""

    def setUp(self):
        super().setUp()
        self.live = (os.getpid(), psutil.Process(os.getpid()).create_time())
        self.dead = dead_holder()

    def test_unheld_key_is_granted_and_records_the_holder(self):
        locks = {}
        outcome = nodelock.handle_lock_request(
            locks, 'some-lock', 'requester-a', self.live, 100.0)

        self.assertEqual(nodelock_pb2.LockReply.OK, outcome)
        self.assertEqual(
            {'some-lock': held(requester='requester-a', holder=self.live,
                               acquired_at=100.0)},
            locks)

    def test_same_requester_is_already_held(self):
        locks = {'some-lock': held(requester='requester-a',
                                   holder=self.live)}
        self.assertEqual(
            nodelock_pb2.LockReply.ALREADY_HELD,
            nodelock.handle_lock_request(
                locks, 'some-lock', 'requester-a', self.live, 100.0))

    def test_live_holder_denies_another_requester(self):
        locks = {'some-lock': held(requester='requester-a',
                                   holder=self.live)}
        self.assertEqual(
            nodelock_pb2.LockReply.DENIED,
            nodelock.handle_lock_request(
                locks, 'some-lock', 'requester-b', self.live, 100.0))
        self.assertEqual('requester-a', locks['some-lock'].requester)

    def test_exited_holder_releases_the_lock(self):
        # The incident: an sf-queues worker took the transfer lock, the
        # daemon abandoned it at shutdown, and the replacement process
        # asked for the same key. The holder here is a process which has
        # genuinely exited, so the liveness test runs for real.
        locks = {'blob-abcd-transfer': held(requester='abandoned-worker',
                                            holder=self.dead)}

        outcome = nodelock.handle_lock_request(
            locks, 'blob-abcd-transfer', 'replacement', self.live, 9000.0)

        self.assertEqual(nodelock_pb2.LockReply.OK, outcome)
        self.assertEqual('replacement',
                         locks['blob-abcd-transfer'].requester)
        self.assertEqual(self.live, locks['blob-abcd-transfer'].holder)
        self.assertEqual(9000.0, locks['blob-abcd-transfer'].acquired_at)

    def test_unidentified_holder_keeps_its_lock(self):
        # A holder the kernel would not name must not be stolen from:
        # taking a lock away from a process which is still working is
        # worse than leaking it.
        locks = {'some-lock': held(requester='requester-a', holder=None)}
        self.assertEqual(
            nodelock_pb2.LockReply.DENIED,
            nodelock.handle_lock_request(
                locks, 'some-lock', 'requester-b', self.live, 100.0))
        self.assertEqual('requester-a', locks['some-lock'].requester)

    def test_health_check_key_recovers_from_a_dead_daemon(self):
        # _health_check is shared by every daemon on the node, so a
        # daemon killed between acquire and unlock used to wedge every
        # other daemon's nodelock probe as well.
        locks = {'_health_check': held(requester='dead-daemon',
                                       holder=self.dead)}

        outcome = nodelock.handle_lock_request(
            locks, '_health_check', 'live-daemon', self.live, 100.0)

        self.assertEqual(nodelock_pb2.LockReply.OK, outcome)


class HolderHasExitedTestCase(base.ShakenFistTestCase):
    def test_no_holder_recorded(self):
        self.assertFalse(nodelock.holder_has_exited(None))

    def test_live_process(self):
        pid = os.getpid()
        self.assertFalse(nodelock.holder_has_exited(
            (pid, psutil.Process(pid).create_time())))

    def test_genuinely_dead_process(self):
        self.assertTrue(nodelock.holder_has_exited(dead_holder()))

    def test_missing_process(self):
        with mock.patch.object(psutil, 'Process',
                               side_effect=psutil.NoSuchProcess(42)):
            self.assertTrue(nodelock.holder_has_exited((42, 1.0)))

    def test_recycled_pid_counts_as_exited(self):
        # Same pid, different process. Without the start time this daemon
        # would believe in a lock taken by a worker which died hours ago
        # for as long as the kernel keeps reissuing its pid.
        pid = os.getpid()
        self.assertTrue(nodelock.holder_has_exited((pid, 1.0)))

    def test_unreadable_process_keeps_the_lock(self):
        with mock.patch.object(psutil, 'Process',
                               side_effect=psutil.AccessDenied(42)):
            self.assertFalse(nodelock.holder_has_exited((42, 1.0)))


class PeerIdentityTestCase(base.ShakenFistTestCase):
    def test_unix_socketpair_names_this_process(self):
        left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(left.close)
        self.addCleanup(right.close)

        pid = os.getpid()
        self.assertEqual(
            (pid, psutil.Process(pid).create_time()),
            nodelock.peer_identity(left))

    def test_unnameable_peer_is_none(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(s.close)

        # An unconnected INET socket has no peer credentials to report.
        self.assertIsNone(nodelock.peer_identity(s))


class UnlockRequestTestCase(base.ShakenFistTestCase):
    def test_held_by_requester(self):
        locks = {'some-lock': held(requester='requester-a', holder=None)}
        self.assertEqual(
            nodelock_pb2.UnlockReply.OK,
            nodelock.handle_unlock_request(locks, 'some-lock', 'requester-a'))
        self.assertEqual({}, locks)

    def test_held_by_someone_else(self):
        locks = {'some-lock': held(requester='requester-a', holder=None)}
        self.assertEqual(
            nodelock_pb2.UnlockReply.NOT_HELD,
            nodelock.handle_unlock_request(locks, 'some-lock', 'requester-b'))
        self.assertEqual('requester-a', locks['some-lock'].requester)

    def test_not_held_at_all(self):
        locks = {}
        self.assertEqual(
            nodelock_pb2.UnlockReply.NOT_HELD,
            nodelock.handle_unlock_request(locks, 'some-lock', 'requester-a'))
        self.assertEqual({}, locks)
