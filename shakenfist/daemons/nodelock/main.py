# Shaken Fist originally used local file locks using fnctl ala fasteners but...
# they suck. They leak lock files all over the place, and there isn't an easy
# way to tell who is holding the lock. Instead, this is a simple daemon which
# implements machine-local locking without using a huge number of files. The
# alernative would be to use etcd for distributed locks, but given these are
# just for operations within a single node that would be expensive.

import dataclasses
import json
import os
import signal
import socket
import threading
import time

from google.protobuf.message import DecodeError
import setproctitle
from shakenfist_utilities import logs

from shakenfist.daemons.daemon import apply_log_level
from shakenfist.daemons.daemon import force_clean_exit
from shakenfist.daemons.daemon import send_systemd_ready
from shakenfist.protos import nodelock_pb2
from shakenfist.util import exceptions as util_exceptions


LOG, _ = logs.setup(__name__)
SOCKET_PATH = '/srv/shakenfist/.nodelock'
EXIT = threading.Event()

# How long a lock may be held before this daemon starts saying so, and
# how often it repeats itself while the lock stays held. Node locks
# guard work measured in seconds, with one exception: a blob transfer
# of a large image over a slow link legitimately holds
# blob-{uuid}-transfer for many minutes, which is why this is generous
# and why it is a warning rather than an eviction. The repeat is what
# puts a lock stuck for a day into whatever log window an operator is
# looking at, and it is an interval rather than a per-sweep message
# because the accept loop below wakes five times a second.
HELD_WARNING_AGE = 900
HELD_WARNING_INTERVAL = 900


@dataclasses.dataclass
class HeldLock:
    """One entry in the lock table: who holds a key, and since when.

    The requester is opaque to this daemon -- it is matched for
    equality to decide ALREADY_HELD and to authorise an unlock -- but
    it is also the only record anywhere of who holds a node lock, so it
    is what a held-for-too-long warning names.
    """

    requester: str
    acquired_at: float
    warned_at: float = 0.0


def _requester_fields(requester):
    """Render a requester as log fields.

    NodeLock sends JSON, but this arrives off a socket, so anything
    which is not an object is logged as text rather than dropped.
    """
    try:
        fields = json.loads(requester)
    except (TypeError, ValueError):
        fields = None

    if not isinstance(fields, dict):
        return {'requester': requester}
    return fields


def handle_lock_request(locks, key, requester, now):
    """Record a new holder for key, and return the outcome to report.

    An existing holder re-requesting its own lock keeps its original
    acquisition time: a caller which re-enters must not be able to
    reset the clock the warning below reads, because that is exactly
    how a stuck lock would stay quiet.
    """
    held = locks.get(key)

    if held is None:
        locks[key] = HeldLock(requester=requester, acquired_at=now)
        return nodelock_pb2.LockReply.OK

    if held.requester == requester:
        return nodelock_pb2.LockReply.ALREADY_HELD

    return nodelock_pb2.LockReply.DENIED


def handle_unlock_request(locks, key, requester):
    """Release key if requester holds it, and return the outcome."""
    held = locks.get(key)

    if held is not None and held.requester == requester:
        del locks[key]
        return nodelock_pb2.UnlockReply.OK

    return nodelock_pb2.UnlockReply.NOT_HELD


def warn_about_held_locks(locks, now):
    """Warn about locks held for an unreasonable time, naming the holder.

    A waiter can say how long it has waited, but only this daemon knows
    who it is waiting for. Without this, attributing a wedged node to
    the process holding its lock is log archaeology across two streams,
    after the fact.
    """
    for key, held in locks.items():
        age = now - held.acquired_at
        if age < HELD_WARNING_AGE:
            continue
        if now - held.warned_at < HELD_WARNING_INTERVAL:
            continue

        held.warned_at = now
        LOG.with_fields(_requester_fields(held.requester)).with_fields({
            'lock': key,
            'age': round(age, 2)
        }).warning('Lock has been held for an unreasonable time')


def exit_gracefully(sig, _frame):
    # No logging: see tools/check-signal-handlers.py. The main loop logs as it
    # stops.
    if sig == signal.SIGTERM:
        EXIT.set()  # signal-safe: the main loop only calls EXIT.is_set(), which takes no lock


signal.signal(signal.SIGTERM, exit_gracefully)


def write_pid_file():
    with open('/run/sf/nodelock.pid', 'w') as f:
        f.write(f'{os.getpid()}')


def main():
    util_exceptions.install_exception_tracking()
    write_pid_file()
    # This daemon has its own minimal write_pid_file rather than the
    # universal hook in daemons.daemon, so the configured log level
    # must be applied explicitly.
    apply_log_level('nodelock')
    setproctitle.setproctitle('sf-nodelock')
    from shakenfist.util.caller_identity import set_caller_identity
    set_caller_identity('nodelock')

    if os.path.exists(SOCKET_PATH):
        os.unlink(SOCKET_PATH)

    locks = {}

    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(SOCKET_PATH)
    # Every daemon on the node health checks this socket about once a
    # second, as well as making real locking requests, and they arrive
    # in a herd after a deploy restarts everything. Connections are
    # serviced one at a time, so a full backlog on a Unix socket means
    # connect() fails immediately with ECONNREFUSED instead of queueing.
    # A deep backlog converts those refusals into short waits.
    s.listen(128)
    s.settimeout(0.2)
    LOG.info('Listening for incoming requests')
    send_systemd_ready()

    while not EXIT.is_set():
        try:
            conn, _ = s.accept()
        except socket.timeout:
            conn = None

        warn_about_held_locks(locks, time.time())

        if conn:
            buffered = bytearray()

            while True:
                input = conn.recv(102400)
                if not input:
                    break
                buffered += input

                try:
                    request = nodelock_pb2.NodeLockRequest()
                    consumed = request.ParseFromString(buffered)
                    if consumed == 0:
                        continue
                    buffered = buffered[consumed:]

                    if request.HasField('lock_request'):
                        lr = request.lock_request
                        outcome = handle_lock_request(
                            locks, lr.key, lr.requester, time.time())

                        reply = nodelock_pb2.NodeLockReply(
                            lock_reply=nodelock_pb2.LockReply(
                                outcome=outcome
                            )
                        )

                        conn.sendall(reply.SerializeToString())

                    elif request.HasField('unlock_request'):
                        lr = request.unlock_request
                        outcome = handle_unlock_request(
                            locks, lr.key, lr.requester)

                        reply = nodelock_pb2.NodeLockReply(
                            unlock_reply=nodelock_pb2.UnlockReply(
                                outcome=outcome
                            )
                        )
                        conn.sendall(reply.SerializeToString())

                    else:
                        LOG.error('Unknown nodelock request type')

                except DecodeError:
                    ...

            conn.close()

    LOG.info('Stopped')

    force_clean_exit()
