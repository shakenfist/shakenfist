# Copyright 2019 Michael Still and contributors
#
# Distributed locking backed by MariaDB via the database
# microservice. Locks are leased: every row in cluster_locks has an
# expires_at column managed server-side, holders extend their lease
# from a background refresher thread, and a candidate that finds an
# expired row may steal it. This means a node that dies hard never
# permanently strands a lock -- the row times out, another candidate
# acquires, and the cluster recovers without the dead holder ever
# rebooting.

import os
import threading
import time

from shakenfist_utilities import logs  # noreorder
from shakenfist_utilities import random as util_random  # noreorder

from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.config import config
from shakenfist.constants import CLUSTER_LOCK_LEASE_SECONDS
from shakenfist.util import callstack as util_callstack


LOG, _ = logs.setup(__name__)


# Lease length on the database side. Refreshes target one third of
# this so a holder can lose two consecutive refreshes (e.g. through a
# transient sf-database outage) and still keep the lock. The constant
# itself lives in ``shakenfist.constants`` so ``shakenfist.mariadb``
# can read the same value.
LEASE_SECONDS = CLUSTER_LOCK_LEASE_SECONDS
REFRESH_INTERVAL = LEASE_SECONDS // 3
# How long the refresher waits between attempts when it hits a
# transient failure. Tighter than REFRESH_INTERVAL so we recover
# quickly from short outages without blowing the lease.
REFRESH_RETRY = 2
# How long ``release()`` waits for the refresher thread to join
# before giving up. A sleeping refresher wakes from
# ``_stop_event.set()`` in microseconds, so this only matters when
# the refresher is mid-gRPC-call -- and gRPC retries on UNAVAILABLE
# can stretch that to a minute or more, which is well past systemd's
# 30s ``TimeoutStopSec``. Keep this short and accept that pathological
# cases will leave a daemon thread to die when the process exits.
REFRESH_JOIN_TIMEOUT = 2
# How often a waiter re-asks its ``abandon_if`` callback whether the
# reason it wants this lock still exists. The wait loop spins at half a
# second and the callback reads the database, so it is not asked every
# pass: a long wait costs one read a minute at this cadence, against a
# timeout which can be MAX_IMAGE_TRANSFER_SECONDS.
ABANDON_CHECK_INTERVAL = 30


class ClusterLock:
    def __init__(self, objecttype, subtype, name,
                 timeout=120, log_ctx=LOG, op=None, abandon_if=None):
        self.objecttype = objecttype
        self.subtype = subtype
        self.objectname = name
        self.name = name

        self.timeout = timeout
        self.operation = op
        self.lockid = util_random.random_id()
        # An optional callable answering why this caller no longer needs
        # the lock, or None if it still does. See __enter__.
        self.abandon_if = abandon_if

        self.node = config.NODE_NAME
        self.pid = os.getpid()
        caller = util_callstack.get_caller(offset=-3)

        self.lock_data = {
            'node': self.node,
            'pid': self.pid,
            'thread': threading.get_ident(),
            'line': caller,
            'operation': self.operation,
            'id': self.lockid
        }
        self.log_ctx = log_ctx.with_fields(self.lock_data)

        # Set when a refresh confirms the row no longer carries our
        # lock_id; long-held holders should poll this and abort the
        # critical section they were in.
        self.lost_event = threading.Event()
        # Drives the refresher. Set on release() to wake it up so it
        # can exit promptly rather than waiting out a sleep.
        self._stop_event = threading.Event()
        self._refresher = None

    def get_holder(self, key_prefix=''):
        value = mariadb.get_cluster_lock_holder(
            self.objecttype, self.subtype, self.name)

        if value == {'holder': None}:
            return {'holder': None}

        if key_prefix:
            new_holder = {}
            for key in value:
                new_holder[f'{key_prefix}-{key}'] = value[key]
            return new_holder

        return value

    def acquire(self):
        if mariadb.acquire_cluster_lock(
                self.objecttype, self.subtype, self.name, self.lock_data):
            self._start_refresher()
            return True
        return False

    def is_acquired(self):
        holder = self.get_holder()
        for field in self.lock_data.keys():
            if holder.get(field) != self.lock_data[field]:
                return False
        return True

    def __enter__(self):
        """Acquire the lock, waiting up to ``timeout`` seconds for it.

        A caller which passes ``abandon_if`` is asked, every
        ABANDON_CHECK_INTERVAL seconds of waiting, whether it still
        needs the lock: the callback answers with why it does not, and
        the wait ends in ``LockWaitAbandoned`` rather than running out
        the clock and failing as though the lock were at fault. An
        image fetch whose instance was deleted nine minutes into a
        thirty minute wait spent the remaining twenty one minutes
        waiting on behalf of an instance which no longer existed, and
        then took a failure path which deletes one (issue 5286).

        The callback is not asked before the first acquisition attempt,
        because the overwhelmingly common case is a lock which is free,
        and a caller which has only just decided to take a lock has only
        just decided it wants it.

        An exception from the callback is logged and the wait continues.
        The callback is an optimisation -- it ends a wait which has
        become pointless -- and a database blip must neither end a wait
        which is still doing something nor raise out of __enter__, where
        the caller's handler for a failed acquisition may be the
        destructive one this exists to avoid.
        """
        start_time = time.time()
        last_abandon_check = start_time
        while time.time() - start_time < self.timeout:
            try:
                if self.acquire():
                    return self
            except exceptions.DatabaseUnavailable:
                # An unreachable database is just another way of not
                # holding the lock yet; keep trying until our timeout.
                self.log_ctx.info(
                    'Database unavailable while acquiring lock, will retry')

            if (self.abandon_if is not None and
                    time.time() - last_abandon_check >= ABANDON_CHECK_INTERVAL):
                last_abandon_check = time.time()
                try:
                    reason = self.abandon_if()
                except Exception as e:
                    reason = None
                    self.log_ctx.info(
                        f'Could not check whether to keep waiting for lock: {e}')
                if reason:
                    waited = round(time.time() - start_time, 2)
                    self.log_ctx.with_fields({
                        'duration': waited,
                        'reason': reason
                        }).info('Abandoned wait for lock')
                    raise exceptions.LockWaitAbandoned(
                        'Abandoned wait for lock %s after %.02f seconds: %s'
                        % (self.name, waited, reason))

            time.sleep(0.5)

        try:
            current = self.get_holder(key_prefix='current')
        except exceptions.DatabaseUnavailable:
            current = {}
        self.log_ctx.with_fields(current).with_fields({
            'duration': round(time.time() - start_time, 2)
            }).info('Failed to acquire lock')

        raise exceptions.LockException(
            'Cannot acquire lock %s, timed out after %.02f seconds'
            % (self.name, self.timeout))

    def release(self):
        """Release the lock and stop refreshing.

        Raises ``LockNotHeld`` if the database has no record of us
        holding this lock -- that means the lease expired and somebody
        else stole it (or we never held it). Silent loss is worse than
        a noisy failure; callers can catch ``LockNotHeld`` if a release
        race is genuinely benign in their context.
        """
        self._stop_refresher()
        released = mariadb.release_cluster_lock(
            self.objecttype, self.subtype, self.name, self.lock_data)
        if not released:
            current = self.get_holder(key_prefix='current')
            self.log_ctx.with_fields(current).error(
                'Attempt to release a lock we were not holding')
            raise exceptions.LockNotHeld(
                f'Cannot release lock {self.name}: '
                f'no record of us holding it')
        return True

    def __exit__(self, _exception_type, _exception_value, _traceback):
        # release() raises LockNotHeld for the explicit-release path so a
        # silent lease loss is loud in CI. In the context-manager path the
        # body's exception is more interesting than ours, so catch and rely
        # on the log that release() already emitted.
        try:
            self.release()
        except exceptions.LockNotHeld:
            ...

    def __str__(self):
        return (f'ClusterLock({self.objecttype} {self.objectname}, '
                f'lock name "{self.name}", operation {self.operation}, '
                f'with timeout {self.timeout})')

    def _start_refresher(self):
        if self._refresher is not None:
            return
        self._stop_event.clear()
        self.lost_event.clear()
        self._refresher = threading.Thread(
            target=self._refresh_loop,
            name=f'lock-refresh-{self.name}',
            daemon=True)
        self._refresher.start()

    def _stop_refresher(self):
        if self._refresher is None:
            return
        self._stop_event.set()
        # Best-effort join. The refresher is a daemon thread so a
        # hung join during interpreter shutdown will not prevent
        # exit; but during normal release we want it stopped cleanly.
        # Keep this short -- a refresher mid-gRPC-call will not return
        # for tens of seconds, and that is fine: orphan it and let it
        # die when the process exits.
        self._refresher.join(timeout=REFRESH_JOIN_TIMEOUT)
        if self._refresher.is_alive():
            # The refresher is still inside a slow gRPC call. Leaving
            # the handle attached would let `_start_refresher` spawn a
            # second thread on a re-acquire of this same lock object
            # while the orphan finishes. Logging is the most we can
            # do; the orphan is a daemon and will exit when its call
            # returns or the process exits.
            self.log_ctx.warning(
                'Lock refresher did not join cleanly; orphan thread')
        self._refresher = None

    def _refresh_loop(self):
        while not self._stop_event.is_set():
            # Wake up early if release() signals stop.
            if self._stop_event.wait(REFRESH_INTERVAL):
                return
            try:
                ok = mariadb.refresh_cluster_lock(
                    self.objecttype, self.subtype, self.name, self.lockid)
            except Exception as e:
                # Transient: log and try again sooner than a full
                # interval so we have a fighting chance of recovery
                # before the lease expires.
                self.log_ctx.with_fields({'error': str(e)}).warning(
                    'Lock refresh hit transient error, will retry')
                if self._stop_event.wait(REFRESH_RETRY):
                    return
                continue

            if not ok:
                # The database confirmed the row no longer carries our
                # lock_id. The lease was stolen.
                self.log_ctx.error(
                    'Lock lease lost; another holder has stolen it')
                self.lost_event.set()
                return


def clear_stale_locks():
    """Clear locks held by dead processes on this node."""
    import psutil
    mariadb.clear_stale_cluster_locks(
        config.NODE_NAME, list(psutil.pids()))


def get_existing_locks():
    """Get all existing locks in the cluster."""
    return mariadb.get_all_cluster_locks()
