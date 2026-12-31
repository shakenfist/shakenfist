# Locks

Shaken Fist uses leased distributed locks backed by MariaDB. Each
held lock is a row in the `cluster_locks` table with an `expires_at`
timestamp. The holder's daemon refreshes the timestamp every ~20s
while it still wants the lock; if a holder dies (or is partitioned
from the database for too long), the row's lease lapses and another
candidate may steal it. There is no garbage-collection step or
external reaper -- a dead holder's lock recovers automatically the
next time anyone tries to acquire it.

The lease length is 60s and the refresh interval is one third of that
(20s), so a holder can lose two consecutive refreshes (e.g. through a
brief `sf-database` outage) and still keep the lock. These constants
are kept aligned in `shakenfist.locks.LEASE_SECONDS` and
`shakenfist.mariadb.CLUSTER_LOCK_LEASE_SECONDS`.

## Using ClusterLock in code

```python
from shakenfist.locks import ClusterLock

with ClusterLock('lock_name', timeout=30):
    ...  # critical section
```

`timeout` is how long `acquire()` keeps trying before giving up, and
defaults to 120 seconds. Pass one sized to the caller: a request handler
should not wait two minutes for a lock, and a caller that can retry later
should give up quickly. A body that holds the lock for more than a few
seconds polls `lost_event`, as described under
[Lease loss handling](#lease-loss-handling).

## Inspecting locks

The easiest way to see who is holding what is `sf-client admin lock
list`. For example, here's a relatively idle cluster:

```
$ sf-client admin lock list
+----------------+-------+------+---------------------+
|      lock      |  pid  | node |      operation      |
+----------------+-------+------+---------------------+
| cluster/       | 26407 | sf-7 | Cluster maintenance |
+----------------+-------+------+---------------------+
```

(Old lock keys carried a `/sflocks/` prefix when locks lived in etcd.
The MariaDB-backed table stores lock keys without that prefix.)

## Acquire semantics

`ClusterLock.acquire()` does up to two atomic writes:

1. `INSERT IGNORE` a fresh row -- claims an unheld key.
2. If (1) loses the duplicate-PK race, an `UPDATE ... WHERE
   expires_at < NOW()` to steal a row whose lease has lapsed.

`expires_at` is set server-side via `NOW() + INTERVAL 60 SECOND`, so
candidate clock skew across nodes does not affect lease ordering.

On successful `acquire()` the lock starts a daemon thread that
refreshes the row every 20s. The thread exits cleanly on `release()`
or when a refresh attempt finds the row no longer carries our
`lock_id` (i.e. another node stole the lease while we were absent).

## Lease loss handling

When the refresher confirms a lock has been stolen it sets
`ClusterLock.lost_event` (a `threading.Event`) and exits. Long-held
holders should poll this event between iterations of their critical
section and abort cleanly when it fires. The cluster maintainer's
inner loop already does this -- it sleeps on
`lock.lost_event.wait(ELECTED_LOOP_POLL_SECONDS)` (5 seconds, in
`shakenfist/daemons/cluster/main.py`), so it wakes promptly on loss and
stays inside the systemd stop and watchdog windows, and re-enters
election when the wait returns truthy.

`ClusterLock.release()` raises `shakenfist.exceptions.LockNotHeld` if
the database has no record of us holding the lock at release time;
the context-manager `__exit__` swallows it (the body's exception is
more interesting) but the noisy log is preserved.

## Transient database failures

A transient `sf-database` outage during a refresh round causes the
refresher to retry every ~2s rather than treat the failure as a
confirmed loss. As long as the database recovers within ~40s the
holder keeps the lock without a re-election. The `RefreshLock` gRPC
handler signals `UNAVAILABLE` on transient MariaDB errors so the
client side's standard retry path applies.

On the acquire side, an outage that outlives the gRPC client's own
retries raises `shakenfist.exceptions.DatabaseUnavailable` out of
`acquire()`. The context-manager entry path treats that the same as
"lock not acquired yet" and keeps retrying until the caller's
timeout, so a short outage during acquisition costs latency rather
than an error, and a long one surfaces as the usual
`LockException` timeout.

## Watchdog-assisted lock failover

The lease mechanism above handles the case where a lock holder **dies**:
the holder's refresher thread exits with the process, the lease lapses
after at most 60s, and a candidate steals it. Until the watchdog was
added there was a gap: a holder whose **main loop wedged** while the
process remained alive would keep refreshing the lease forever via its
still-running refresher thread, blocking any failover indefinitely.

The systemd watchdog now closes that gap for the eight armed daemons
(database, net, cleaner, cluster, queues, resources, transfers,
sidechannel). Each daemon's main loop calls `Daemon.pet_watchdog()`
from `idle()` and, for long maintenance passes, at explicit points
inside the pass. If the loop stops petting, systemd delivers SIGABRT
after `WatchdogSec` (60s for most daemons; 300s for `sf-cluster` and
`sf-cleaner`, whose maintenance passes legitimately run longer than a
minute). The refresher thread dies with the process, and the lease
expires normally. `sf-cleaner` is per-node and holds no elected cluster
lock, so its longer window only delays local maintenance on a wedge — the
failover chain below is specific to the elected `sf-cluster`.

For the elected `sf-cluster` the effect is the full lock failover
chain:

1. Wedged elected daemon stops petting the watchdog.
2. Systemd kills the process after its `WatchdogSec` (300s) and restarts
   it (`Restart=on-failure`).
3. The killed process's refresher thread exits; the `cluster/` lease
   (60s lifetime) lapses.
4. A standby `sf-cluster` steals the lock and takes over.

Worst-case failover is approximately **360s** (the 300s `sf-cluster`
watchdog timeout + 60s lease). No operator action is needed.

A tighter option — having the wedged daemon shed the lease before being
killed, via a signal handler that calls `ClusterLock.release()` — would
reduce the worst case to one lease lifetime (60s) regardless of the
watchdog timeout. That optimisation is intentionally deferred: it adds
process-signal complexity and the current window is acceptable for the
maintenance workload.

## Stale-lock cleanup on restart

When a daemon starts up, its `queues` startup task calls
`locks.clear_stale_locks()` which deletes any rows still attributed
to that node by a process ID that no longer exists. This is no longer
required for correctness (the lease will time them out anyway) but it
keeps the table tidy after fast restarts.

## Node locks

`sf-nodelock` is a second, unrelated lock service: a per-node daemon
holding a lock table in memory, reached over a Unix socket by
`shakenfist.util.concurrency.NodeLock`. It guards work which only
happens on one node -- a blob transfer, a health check, an object's
node-scoped operations -- and it is deliberately cheap, which means it
has no lease and no reaper. A lock is released when its holder asks for
it to be released. A holder which dies without asking (a worker
abandoned by its pool, a process killed by the watchdog) leaves the lock
held until `sf-nodelock` itself restarts.

### A lock held for too long

The daemon records when each lock was taken and warns about one still
held after 15 minutes, repeating every 15 minutes while it stays held:

```
Lock has been held for an unreasonable time
    lock: blob-42dfccea-3297-44a7-bd58-a7ecaf5f6371-transfer
    age: 83225.18
    pid: 3532350
    caller: blob.py:849:ensure_local()
    lock_id: 1f4c9e02
    request_id: None
```

`pid` is the holder's process on this node, `caller` the code which
took the lock, and `request_id` ties it to an API request where one
started the work. That is the whole answer to "who is holding this",
and the daemon is the only thing which has it: a waiter can only say
how long it has been waiting, which is the separate `Waiting to acquire
lock` line.

The thresholds are `HELD_WARNING_AGE` and `HELD_WARNING_INTERVAL` in
`shakenfist/daemons/nodelock/main.py`. They are generous because a
large blob transfer over a slow link legitimately holds
`blob-{uuid}-transfer` for many minutes, and such a transfer does
produce this warning -- the `caller` and the continued progress in the
transfer's own events are what tell it from a wedge. The warning
repeats on an interval rather than on every pass because the daemon's
accept loop wakes five times a second.

Nothing is evicted. Deciding that a lock is dead is a separate and
riskier question than noticing that it is old, and recovery is still an
operator's: restarting `sf-nodelock` drops *every* lock held on that
node, which has previously let two transfers race on one `.partial`
file.
