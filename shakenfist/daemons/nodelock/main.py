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
import struct
import threading
import time

from google.protobuf.message import DecodeError
import psutil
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
# and why passing it only warns: age alone never ends a lock, and
# handle_lock_request() releases one only where its holder has exited.
# The repeat is what puts a lock stuck for a day into whatever log
# window an operator is looking at, and it is an interval rather than a
# per-sweep message because the accept loop below wakes five times a
# second.
HELD_WARNING_AGE = 900
HELD_WARNING_INTERVAL = 900

# SO_PEERCRED carries the peer's pid, uid and gid as three native ints.
PEERCRED_FORMAT = '3i'


@dataclasses.dataclass
class HeldLock:
    """One entry in the lock table: who holds a key, and since when.

    The requester is opaque to this daemon -- it is matched for
    equality to decide ALREADY_HELD and to authorise an unlock -- but
    it is also the only record anywhere of who holds a node lock, so it
    is what a held-for-too-long warning names.

    The holder is the process the kernel named at acquisition, which is
    what makes a lock whose holder has exited recognisable. It is None
    when the kernel would not name it, and such a lock is never
    released early.
    """

    requester: str
    holder: tuple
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


def peer_identity(conn):
    """Identify the process on the other end of a connection.

    Returns a (pid, create_time) tuple, or None when the kernel will not
    name the peer or the peer is already gone. The start time travels
    with the pid because pids are recycled and this daemon outlives many
    generations of them -- without it, a lock left by a long dead worker
    looks alive again the moment the kernel reissues its pid.

    The kernel is asked rather than the client, because a lock is only
    ever stolen from a holder this says has exited, and a client which
    could name its own pid could name somebody else's.
    """
    try:
        creds = conn.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED,
            struct.calcsize(PEERCRED_FORMAT))
        pid = struct.unpack(PEERCRED_FORMAT, creds)[0]
        return (pid, psutil.Process(pid).create_time())
    except (OSError, psutil.Error):
        return None


def holder_has_exited(holder):
    """Has the process which took this lock gone away?

    Only a definite answer counts. A holder the kernel would not name,
    or one whose process table entry cannot be read right now, keeps its
    lock: taking a lock away from a holder which is still working is the
    one outcome worse than leaking it.
    """
    if holder is None:
        return False

    pid, create_time = holder
    try:
        return psutil.Process(pid).create_time() != create_time
    except psutil.NoSuchProcess:
        return True
    except psutil.Error:
        return False


def handle_lock_request(locks, key, requester, holder, now):
    """Decide a lock request, updating the lock table in place.

    A node lock has no lease, so until its holder says otherwise this
    daemon believes in it forever. A worker which sf-queues abandons at
    shutdown never says otherwise, and because the transfer lock in
    Blob.ensure_local() is taken with no timeout, every later fetch of
    that blob waited on it without bound -- filling the worker pool and
    stopping the node dequeuing anything at all (issue 5491). The
    _health_check key every daemon on the node shares has the same
    exposure. A process which has exited holds nothing, so its lock is
    released to the next requester rather than waited on.

    An existing holder re-requesting its own lock keeps its original
    acquisition time: a caller which re-enters must not be able to
    reset the clock warn_about_held_locks() reads, because that is
    exactly how a stuck lock would stay quiet. That check comes first,
    so a re-entrant acquire is never mistaken for a steal.
    """
    held = locks.get(key)

    if (held is not None and held.requester != requester
            and holder_has_exited(held.holder)):
        LOG.with_fields({
            'key': key,
            'holder': held.holder,
            'requester': held.requester
        }).warning('Releasing node lock whose holder has exited')
        del locks[key]
        held = None

    if held is None:
        locks[key] = HeldLock(
            requester=requester, holder=holder, acquired_at=now)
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
                            locks, lr.key, lr.requester,
                            peer_identity(conn), time.time())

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
