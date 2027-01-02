# Database internals

How Shaken Fist uses MariaDB beyond the deployment and schema concerns
covered in the [operator guide](../operator_guide/database.md): the
static object value cache, filter-pushdown discipline, gRPC reliability,
and the cluster operation tracking and work-queue machinery.

```
+----------------+     +----------------+     +----------------+
|   sf-api       |     |   sf-cleaner   |     |   sf-queues    |
|   sf-net       |     |   sf-cluster   |     |   sf-resources |
+-------+--------+     +-------+--------+     +-------+--------+
        |                      |                      |
        +----------------------+----------------------+
                               |
                         gRPC (13005)
                               |
                    +----------+----------+
                    |    sf-database      |
                    +----------+----------+
                               |
                        +------+------+
                        |   MariaDB   |
                        | (state,     |
                        |  IPAM,      |
                        |  uploads,   |
                        |  blobs,     |
                        |  nodes,     |
                        |  namespaces,|
                        |  artifacts, |
                        |  networks,  |
                        |  instances, |
                        |  dnsmasq,   |
                        |  references,|
                        |  metadata,  |
                        |  cluster_   |
                        |  operations,|
                        |  work_queue,|
                        |  locks,     |
                        |  cluster    |
                        |  config,    |
                        |  events,    |
                        |  event_     |
                        |  objects,   |
                        |  node_      |
                        |  daemon_    |
                        |  states)    |
                        +-------------+
```

The database microservice (`sf-database`) centralizes all database access:
- Only the database daemon has direct access to MariaDB
- All other daemons use the gRPC interface
- Provides Prometheus metrics for database operations

The `sf-database` box in the diagram represents a tier of N >= 1 replicas.
All replicas connect to the same MariaDB; none is elected. Every other SF
daemon reaches the tier through a client-side load-balanced gRPC channel
constructed over the `MARIADB_GATEWAY_HOSTS` list of endpoints. Dead
endpoints are skipped via subchannel connectivity state and client
keepalives (10 s ping / 5 s timeout). `sf-database` also publishes the
`grpc.health.v1.Health` protocol for external monitoring via unary `Check`
calls; Watch-based client-side health checking is deliberately not enabled
because the synchronous health servicer can deadlock the gRPC server's
event thread (see `shakenfist/util/grpc_channel.py`).
The overall (`''`) service status is dependency-aware: while `sf-database`
is running it reports `SERVING` only while it can reach MariaDB, and flips
to `NOT_SERVING` (on the ~10 s background loop) when MariaDB becomes
unreachable. Schema currency is a refuse-to-start precondition enforced at
startup, not a runtime health signal.
See [`database.md`](../operator_guide/database.md) —
"MARIADB_HOST vs MARIADB_GATEWAY_HOSTS" — for the operator-facing detail.

### Caller identity decides direct access

Going direct to MariaDB needs *both* `MARIADB_HOST` and a caller identity
in `mariadb.DIRECT_MARIADB_CALLERS` (`database` and `ctl`). `MARIADB_HOST`
alone is not enough, because it is rendered into `/etc/sf/config`, the
systemd `EnvironmentFile` every daemon on a database-tier node shares.
Only `sf-database` (which would otherwise call itself) and `sf-ctl` (which
runs `ensure-mariadb-schema` and `initialise-node` before `sf-database`
starts) act on it. Every other daemon uses the tier even when co-located
with MariaDB: going direct would hide its load from the tier's metrics
and connection accounting.

The identity is process-global, so an entry point calls
`set_caller_identity()` (`shakenfist/util/caller_identity.py`) before
anything that might dispatch. An unset identity reads as `unknown`, which
routes an ordinary daemon to the tier correctly but would make
`sf-database` call itself; `sf-database` therefore claims its identity as
the first statement of `main()`, before `write_pid_file()` starts the
eventlog drainer. The one exempt path is `config.load_cluster_config()`,
which runs at import time before any identity exists -- see its
docstring.

Schema management (`ensure_schema()` in `mariadb.py`, run via `sf-ctl
ensure-mariadb-schema`) is version-gated per table, plus one un-gated
pass: native MariaDB `ENUM` columns are reconciled against their Python
enums on every run, because a MariaDB `ENUM` freezes its value list at
`CREATE TABLE` time and a new Python enum member changes no table
version. Without this pass, an upgrade adding an enum member (e.g.
`ObjectType.NAMESPACE_KEY`) works on fresh installs but breaks existing
databases with "Data truncated for column" errors. Enum columns are
discovered from the SQLAlchemy metadata, so new `sa.Enum(...)` columns
are covered automatically; the live upgrade path is exercised by the
"Schema ENUM widening" CI job (`tools/ci-enum-widening-test.sh`).

## Static object value cache

The database client in `mariadb.py` carries a small read-through cache for
immutable static object values, restoring the etcd-era principle "objects are
cacheable, attributes are not". Each public `get_<type>()` returns a frozen
Pydantic model of static columns only (mutable fields — states, metadata,
attributes, IPAM, daemon states — come from separate `get_<type>_attributes()`
readers and are never cached). The cache sits above the direct/gRPC branch, so
it serves both compute nodes (avoiding a gRPC round trip) and the `sf-database`
daemon's own worker threads (avoiding a SQL query); it is a single
process-global dict keyed `(object_type, uuid)` under a lock.

Correctness rests on four rules: only present rows are cached (never a miss,
so a create-after-lookup or delete-then-lookup is never masked); every public
`update_<type>`/`delete_<type>` evicts, and because the lazy online-upgrade
persist routes through the public `update_<type>`, the cache self-heals after
an upgrade; every entry is TTL-bounded, which is the only bound on
staleness from a write made by another process; and a `_db_get()` copies any
list or dict field it hands out, because `frozen=True` on the cached model
stops attribute *assignment* rather than mutation of a container field's
*contents*, so one reader mutating an uncopied list would be mutating every
reader's — see "A frozen model is not a deep frozen model" in
[coding_rules.md](coding_rules.md). Two tiers set the TTL —
`OBJECT_CACHE_TTL_IMMUTABLE` (default 300 s) for types whose static row
changes only on create, delete, or a version-upgrade persist (instance,
network, networkinterface, agentoperation, ipam) and
`OBJECT_CACHE_TTL_MUTABLE` (default 30 s) for the upgradeable types (node,
blob, artifact, upload, dnsmasq, namespace). Setting either to 0 disables that
tier. Two of the immutable tier's members do have an `update_<type>`
(`update_ipam`, `update_network_interface`); both evict, which is what keeps
the tier correct, so an updater added to a type in this tier must evict too.

TTL bounds staleness. Residency has two separate bounds, because expiry is
lazy -- a read reclaims only its own key. `OBJECT_CACHE_MAX_ENTRIES` (default
20000) bounds how *much* a process retains, and a reap every
`OBJECT_CACHE_REAP_INTERVAL` (60 s, a module constant in `mariadb.py`) bounds
how *long*: one pass over the cache under its lock, dropping everything whose
TTL has passed, counted in `database_object_cache_expired_reaped_total`.
Residency is therefore the entry's TTL plus at most one interval -- about a
fifth more than the 300 s immutable default, but up to three times the 30 s
mutable default -- rather than the life of the process -- but only in a process which reaches a reap call
site, so the call sites are the bound:

* the cache's own accessors, for any process still reading or writing
  objects;
* `Daemon.idle()`, for every `sf-*` daemon, whose workers are threads in the
  daemon's own process;
* the readiness checker thread in `external_api/health.py`, for each `sf-api`
  gunicorn worker, which reads instances, is not a `Daemon` and has no idle
  loop of its own.

The remaining entry points (`sf-nodelock`, `sf-privexec` and the sentinels)
never read objects. A new kind of long-lived process which does needs a call
of its own, or a worker which read one instance and then went quiet keeps it
until it exits.

The interval is a constant rather than configuration on purpose. The TTL is
the lever an operator has: lowering `OBJECT_CACHE_TTL_IMMUTABLE` shortens an
instance's residency by the same amount, down to the floor the interval sets
(300 to 10 takes the worst case from 360 s to 70 s, not to 10 s). Lowering the
interval would lower that floor at the price of more frequent whole-cache
passes under the lock. The gate is read once without the lock
before it is checked under it, because the reap call is on every cached
read and is almost never due.

That bound is load-bearing rather than tidiness, because some cached static
values are secret-bearing: an `instance` carries `ssh_key` and `user_data`,
and cloud-init user data routinely contains credentials. This is not an
access-control question -- the cache is keyed by the object's own identity
and every caller still authorises the model it gets back -- but a
secret-lifetime one. The reap bounds how long the secret is reachable from
the cache, not how long its bytes are in memory: CPython does not zero a
freed string, so a core dump, `/proc/<pid>/mem` or swap can still find it
after the reap until the heap reuses that memory. Excluding those two fields from the cached model was the other
option and is worse: `Instance.external_view()` emits both, so every API
read of an instance needs them and excluding them would add a database read
to the hottest path in the API. See issue #3944.

`OBJECT_CACHE_MAX_ENTRIES` is the other half of the bound. Without it the
cache holds every object a process has ever read rather than its working set,
because an object read once and never read again is never revisited, and a
delete in another process evicts nothing here. On overflow expired entries
go first, counted as expiries rather than as capacity evictions, then the
entries with the least remaining *fraction* of their own TTL.

That fraction, rather than the absolute expiry stamp, is what lets the two
tiers share one pool. Expiry is `now + ttl`, so a freshly inserted 30 s
mutable entry always sorts ahead of a 300 s immutable entry inserted up to
270 s earlier: ordering on the stamp shed essentially the whole mutable tier
before touching one immutable entry, so the tier sized for blobs was the
first thing switched off under exactly the pressure it was sized for.

Effectiveness is visible in the `database_object_cache_{hits,misses,
evictions}_total` counters and in reduced `database_get_<type>_total` rates;
`database_object_cache_entries` reports occupancy and
`database_object_cache_capacity_evictions_total` reports pressure against the
bound. Note that only `sf-cluster`, `sf-resources` and `sf-database` serve a
metrics endpoint, so the client-side caches in `sf-api`, `sf-net`,
`sf-queues`, `sf-cleaner`, `sf-transfers` and `sf-sidechannel` -- where most
of the hit rate and most of the memory lives -- are not visible in Prometheus
today.

## SQL Filter-Pushdown Discipline

Object iteration uses one indexed SQL query per call rather than the older pattern of materialising all rows
and filtering them in Python. Every `find_artifacts`, `find_instances`, `find_networks`, and
`find_network_interfaces` call in `shakenfist/mariadb.py` JOINs the per-type static-values table to
`object_states` and applies the caller's state, namespace, name and FK predicates directly in the WHERE
clause. The two FK fields (`network_uuid`, `instance_uuid`) on `ObjectFilterCriteria` are servable only
by `find_network_interfaces`, which is what makes `Network.networkinterfaces` and `Instance.interfaces`
query-backed properties returning hydrated `NetworkInterface` objects rather than the cached UUID lists
they used to be. A criteria field the target table has no column for is refused rather than dropped --
see "SQL Filter Pushdown" in [`database.md`](../operator_guide/database.md) for why.

The composite index `idx_object_states_type_state` on `(object_type, state_value)` covers the JOIN condition
that is present in every query. Per-type `name` and `namespace` single-column indexes on the artifact,
instance, and network tables cover the optional equality predicates. This keeps the common REST-layer calls
— list-by-namespace, list-active, lookup-by-name — to an index scan with no full-table read.

Filter criteria are expressed as `ObjectFilterCriteria` in
`shakenfist/schema/object_filter.py`. The iterator base class
(`DatabaseBackedObjectIterator` in `baseobject.py`) builds criteria from its constructor arguments and
delegates to the appropriate `find_*` primitive, so callers such as `Artifacts(namespace=ns,
prefilter='active')` get SQL pushdown without any extra work at the call site. Filters that have no SQL
equivalent (e.g. predicates over lazily-loaded attribute columns) remain as Python callables passed through
the `filters=` argument and execute after the indexed scan.

See [`database.md`](../operator_guide/database.md) — "SQL Filter Pushdown" — for
per-API guidance and a code example.

## Guarded counters for finite resources

This is the pattern for a shared pool of a finite resource which many
concurrent writers draw down against an aggregate limit, written for a
developer about to add a second such claim (per-session floating IPs
are the obvious next one). The scheduler is the worked instance: its
[capacity notes](subsystem_internals.md#scheduler-and-node-capacity-metrics)
and [the claim admission transaction](subsystem_internals.md#the-claim-admission-transaction)
say how the pattern was built there. This section says what to copy.

### When it applies

Use it when the limit is on a *sum*: the units are interchangeable,
and the question is how many are left. If each unit is a distinct,
nameable thing which at most one owner may hold, a simpler tool fits.
VXLAN ids are a `UNIQUE` constraint (`uq_networks_vxid` on
`networks.vxid`), so a failed insert is the refusal. IPAM keeps one
`ipam_reservations` row per address, keyed by the IPAM and the address,
with its own reserve and release path. Neither needs a counter, and
neither should grow one.

### The three parts

- **A materialised counter row per pool**, carrying `used_*` beside
  `limit_*` for every dimension. The row is the ledger; nothing
  re-derives usage at decision time.
- **Admission as one guarded `UPDATE`**:
  `UPDATE pool SET used = used + :x WHERE key = :k AND used + :x <= limit`.
  A second writer blocks on the row lock and then re-evaluates the
  `WHERE` against the first writer's result, so the row count *is* the
  answer: one row matched is a grant, none is a refusal, and there is
  no window between checking and taking. The mysqldb dialect sets
  `CLIENT_FOUND_ROWS`, so the count is rows matched rather than changed,
  which is what lets a zero-sized request read as a grant. Release is
  the mirror, and is guarded too: a `used >= :x` decrement first, and
  only on a miss the unguarded `GREATEST(0, used - :x)` form, which is
  the case where a reconcile pass has already recomputed the counter
  from ground truth. The clamp is therefore the drift signal rather than
  the mechanism, so a release which had to clamp says which counter it
  was and by how much, as `_floored_node_counter_decrement()` and its
  namespace-side mirror `_floored_namespace_decrement()` both do.
- **A reconciler** which recomputes every counter from ground truth on
  a cadence, and is the only writer which *creates* a pool's row. An
  absent row therefore means "not reconciled yet", and the guard must
  choose, explicitly and per pool, whether that refuses or admits
  unguarded. It must never be read as a row of zeroes. The scheduler
  makes both choices: a placement onto a node with no row admits
  unguarded and records why (`node_not_sized` or `never_reconciled`),
  because a refusal would cite limits the node never contributed to
  the totals and the next pass sizes it; creating a namespace
  claim with no `cluster_capacity` row refuses, because it would be a
  promise against totals nothing has computed. (A claim row is not a
  pool row: the operator's request creates it, and that request is
  itself a guarded admission against the pool.)

### The rules

- **The guarded `UPDATE` is the transaction's first statement.** Any
  probe the decision needs runs on its own connection before the
  transaction opens. Why is in
  [standards.md](standards.md#a-guarded-update-must-be-the-transactions-first-statement).
- **No per-decision reservation rows.** The placed object is the record
  of the drawdown -- for the scheduler, the instance's `instance_location`
  reference rows, which are what release credits back and what the
  reconciler recomputes usage from. A row per decision is a second
  record that can disagree with the first, a release which dies leaks
  it, and something then has to reap it.
- **Several rows: one canonical order, one RPC, retried whole.** An
  admission touching more than one pool updates them in one
  transaction, in an order every writer of those tables shares, so
  concurrent writers queue rather than deadlock; two rows of one table
  go in key order. The transaction runs inside a single `sf-database`
  RPC rather than being composed from single-table calls, and is
  retried as a whole by `_retry_transaction()` on MariaDB 1213
  (deadlock), 1205 (lock wait timeout) and 1020 (ER_CHECKREAD), the
  set `_TRANSIENT_TRANSACTION_ERRNOS` names; anything else is a real
  error. Do not widen `_retry_on_deadlock()` instead: its cluster-lock
  callers treat a 1205 as a lease genuinely not taken.
- **Never guard with an aggregate.** A conditional `INSERT ... SELECT`,
  or a `SUM()` over rows locked `FOR UPDATE`, is the obvious first
  design and is wrong. The design benchmark
  ([`PLAN-scheduler-reservations-phase-00-findings.md`](../plans/PLAN-scheduler-reservations-phase-00-findings.md#step-2-benchmark-results-run-2026-07-30))
  found both silently overshoot under READ COMMITTED (`INSERT ...
  SELECT` committed twice the limit) and livelock under REPEATABLE
  READ (thousands of deadlocks for a handful of grants), while the
  guarded single-row `UPDATE` was correct, deadlock-free and fastest
  in every cell. A scalar subquery reading one row from inside the
  guarded `UPDATE` is not an aggregate guard.

  A third form is permitted, and the two designs above do not cover it: an
  aggregate subquery in the `WHERE` of a guarded single-row `UPDATE`, as in
  the namespace claim's `sum(holds) <= limit` invariant. What the two
  rejected designs share is that the guard and the write are separable, so
  two transactions can each satisfy the guard before either has written.
  Here they are one statement, so serialisation comes from the single
  row's own lock, and InnoDB re-evaluates the `WHERE`, subquery included,
  against the row as committed by whoever held the lock first. It must
  be inside the `UPDATE`: a `SELECT SUM(...)` ahead of it is a separable
  guard again, and under snapshot isolation it is also the statement the
  first-statement rule forbids. Guard the aggregate with `COALESCE`, since
  `SUM` over no rows is `NULL` and the comparison against `NULL` is never
  true.

  This was measured rather than argued. Replacing the subquery with a
  probe followed by a comparison let 8 of 8 concurrent bookings take one
  claim's entire allowance; the subquery form let exactly 1 land. That was
  on MariaDB 11.8 with `innodb_snapshot_isolation` on and on 10.11 with it
  off. The evidence is 8-way concurrency, which is representative of the
  known callers (a conductor books about ten shapes in a pass), and is
  well short of the scale of the original benchmark, so the rule has not
  been re-derived at that scale. One residual risk is accepted rather than
  argued away: the subquery scans the holds index while the same
  transaction later inserts into it, which can deadlock. That is retried
  (1213 is in `_TRANSIENT_TRANSACTION_ERRNOS`) and nothing livelocked
  across the concurrency tests, which is the distinction the benchmark
  drew between a deadlock and a livelock.
- **Counters are allocation ledgers, not measurements.** `used_*`
  counts what was granted, so a powered-off instance keeps its
  reservation though no measurement sees it. An admission which must
  also compare against a measurement reads it inside the same
  transaction, as a subquery in the guarded `UPDATE`'s `WHERE` (which
  is how `_demand_guard_clause()` reads `node_metrics`), and never
  substitutes one for the other.
- **Admission and release do the drawdown; the reconciler heals drift.**
  The hot path keeps the counters current; the reconciler recomputes
  them wholesale and overwrites what it finds. A difference between
  the two is drift, corrected on the next pass. Do not make the
  reconciler the only writer: a counter as stale as its cadence guards
  nothing. An admission committed during a pass may be overwritten by
  it and is reinstated by the next, which sees its placement.

### Reading the counters

A read returns the counters with two flags kept apart: whether the row
exists, and whether the read itself failed. "Not reconciled yet" and
"could not read" are different statements, and neither is a pool of
zeroes, which would report the pool as full. `SchedulerNodeCapacityRead`
and `ClusterCapacityRead` in `shakenfist/mariadb.py` are tuples carrying
`degraded` so a caller has to unpack it, the gRPC replies forward the
database daemon's own failure in their `degraded` field, and
`/admin/resources` publishes the singleton as `row_present` and
`degraded` with every figure `null` when either says so (see
[the cluster-wide ledger](../operator_guide/scheduler.md#the-cluster-wide-ledger-in-the-resources-response)).

### The scheduler's instance

Four tables: `scheduler_node_capacity` (a row per schedulable
hypervisor), `namespace_claims` (a row per claim), `cluster_capacity`
(a singleton of totals, claimed and unclaimed-used counters) and
`namespace_claim_holds` (a row per shape a claim has booked on a node,
schema version 2, which added `displaced_from`; see [shape
holds](subsystem_internals.md#shape-holds-and-the-held-counters)). The
canonical order of the first three is `cluster_capacity`, then
`namespace_claims`, then `scheduler_node_capacity`, and
`namespace_claim_holds` goes last, after all three. That position changes
no existing writer's order, so the deadlock-freedom argument for the other
three carries over unchanged, and it is the order a booking wants anyway:
test the claim, charge the nodes, then record what was booked. A
transaction that touches holds must not take a lock on any of the other
three after it has written a hold row.

Admission and release are the
`AdmitInstancePlacement` and `ReleaseInstancePlacement` RPCs
(`_direct_admit_instance_placement()`,
`_direct_release_instance_placement()`), the claim CRUD RPCs are a
third writer guarded by `_claim_capacity_guard()`, and the reconciler is
the `ReconcileSchedulerCapacity` RPC behind
`reconcile_scheduler_capacity()`, which the elected cluster node runs
every five minutes and which is described under
[Cluster Operation Storage and Work Queues](#cluster-operation-storage-and-work-queues).
Copy its tests too: the `test_mariadb_capacity_*_live` modules run the
transactions against a real MariaDB, the only place concurrency and
snapshot-isolation defects show.

## gRPC Reliability

All gRPC calls use `timeout=30` seconds. The `_grpc_call()` helper in
`mariadb.py` enforces this for all database service calls and retries up to
3 times on UNAVAILABLE/DEADLINE_EXCEEDED errors with channel reset between
attempts (`wait_for_ready` is deliberately left at the default of False so
a wedged subchannel fails fast into this retry path instead of parking the
caller). Once those retries are exhausted, `_grpc_call()` raises
`shakenfist.exceptions.DatabaseUnavailable` rather than the underlying
RpcError. A non-retryable status code fails on the first attempt and
raises `exceptions.DatabaseCallFailed`, a subclass of the same
exception, for the same reason: a `None`/`False`/`[]` from a client
wrapper means "object not found", and a failed call must not be
reportable as one. Until #5019 the client wrappers in `mariadb.py`
translated an `RpcError` into those return values, and what kept a
failed call out of them was that neither exception is an `RpcError`
subclass; since #5019 no wrapper catches a raw `RpcError` at all, and
the wrappers which still report a failed read distinguishably catch
`DatabaseCallFailed` by name. `UNIMPLEMENTED` is included
(issue 5019): it is how an sf-database older than an RPC answers, so a
wrapper with a mixed-version fallback has to be able to recognise it,
but it is still a call which did not happen and a wrapper without a
fallback must not report it as absence either. The wrappers which do
have one test `DatabaseCallFailed.code()`, which is a method for that
reason -- it is spelled as `grpc.RpcError.code()` is, so a handler reads
the status the same way whichever it was handed. No status a server can
answer now leaves `_grpc_call()` as a `grpc.RpcError`. The few hot paths
that
intentionally tolerate a database which cannot answer catch
`DatabaseUnavailable` explicitly, which covers both --
`Daemon.check_daemon_state()` skips the check, `ClusterLock.__enter__`
keeps retrying inside the caller's timeout, the queues daemon's health
loop treats it as unhealthy and waits, and (since #3638) the cleaner's
`_maintain_blobs()` and the cluster daemon's `_cluster_wide_cleanup()`
and sweep helpers skip the affected work for the pass.

Raising `DatabaseCallFailed` changed every wrapper at once: each
`except grpc.RpcError` clause which used to turn a refused call into a
sentinel could no longer see the refusal, which propagates to the
caller instead. A wrapper whose sentinel is distinguishable from an
answer catches `DatabaseCallFailed` by name to keep it (see
[coding rules](coding_rules.md)); the rest propagate. Count them with

```bash
grep -rn 'except exceptions\.DatabaseCallFailed' shakenfist/mariadb.py \
    shakenfist/mariadb_hard_delete.py
```

rather than trusting a number here: the last one written down said
eleven and was fourteen by the time anybody checked. The blast radius
is what the servicer can actually answer with, which today is:

* `INTERNAL`, from the handlers which catch an unexpected exception and
  set it -- the `Find*`, `Get*` and list readers chiefly, about eighty
  sites;
* `INVALID_ARGUMENT`, from about a dozen handlers which validate their
  request (an unknown object type, an empty state list, a filter its
  table cannot serve);
* `ABORTED`, from `HardDeleteObjects` alone;
* `UNKNOWN`, from any handler which lets an exception escape rather
  than setting a status; and
* `RESOURCE_EXHAUSTED`, from any RPC whose reply outgrows the 32 MiB
  client receive limit in `util/grpc_channel.py` -- a list reader or a
  Dequeue over a large backlog, as in issue 3638.

`UNIMPLEMENTED` has a separate blast radius, and it is an upgrade
ordering constraint rather than a failure mode: **sf-database must be
upgraded before the rest of the tier.** No handler sets that status --
it is what gRPC itself answers for an RPC the server does not have, so
it is reachable only in a rolling upgrade window, for any RPC newer than
the oldest running sf-database. Before #5019 each swept wrapper
degraded to its sentinel in that window; now only the wrappers with an
explicit fallback arm choose one, and the rest raise
`DatabaseCallFailed`. That is deliberate -- a degraded answer in a
mixed-version window is the same indistinguishable sentinel the issue
removed everywhere else -- but it means the window is visible to
callers, not silent. On a request-serving path it surfaces as a 503
(`_grpc_list_cluster_operations_for_target`, which backs the operation
views) and in the network maintain pass's cooldown and circuit-breaker
checks as a skipped repair
(`_grpc_get_recent_terminal_op_states_for_target`). Both recover when
the upgrade completes, and neither can now report "nothing is happening
to this object" about a server which was never asked.

Most write RPCs report failure in-band (`success=False` with an
`error`) rather than as a status code, so they are unaffected. Two
callers were written against the old sentinels and were checked:
`resolve_work_item()` used to log and continue, and now leaves the item
claimed for the stuck-row reaper, which both dispatchers' workers
already handle; `dequeue_work_items()` used to answer `[]`, and both of
its callers -- sf-queues' main loop and the network dispatcher -- now
back off on a refusal as for an empty queue, rather than treating it as
an outage and reissuing the same Dequeue forever.

Issue 5019 finished the job. Exempting `UNIMPLEMENTED` had left 226 of
`mariadb.py`'s 234 `except grpc.RpcError` clauses reachable for that
one code and nothing else, each still reading as a deliberate "log and
return a sentinel"; `_grpc_call()` now raises `DatabaseCallFailed` for
it too, so those clauses could not fire at all and are gone. What
remains in the file is `_grpc_call()`'s own clause and the three
handlers which invoke the stub directly rather than through it --
`_grpc_get_object_events()`, `_grpc_delete_object_events()` and the
`prune_events` future, each of which documents why. Those can still see
a real `grpc.RpcError` of any status, so a new `except grpc.RpcError`
clause anywhere else is a mistake: there is nothing for it to catch.

### Wrappers whose absent answer is authoritative

Deleting those clauses cost something that behaviour tests cannot
recover. About two dozen of them raised rather than returning a
sentinel, each for a reason recorded beside it, usually with the issue
number of the outage that taught it. Deleting the clause left the
wrapper a bare `reply = _grpc_call(...)`, textually identical to the
two hundred whose answer is not load bearing — so nothing at the call
site says that adding `except exceptions.DatabaseCallFailed: return
None` here would reintroduce a named defect. The reasons are recorded
here, and each wrapper's docstring says "absence is authoritative" and
points back:

| Wrappers | Why absence cannot be invented |
|---|---|
| `_grpc_get_namespace_attributes`, `_grpc_get_namespace_key_by_name`, `_grpc_find_namespace_keys`, `_grpc_get_namespace_key_attributes` | The auth path reads `None` or `[]` as an authoritative empty key set and answers 401. A `RESOURCE_EXHAUSTED` on an oversized keys blob became cluster-wide 401s this way (issue 3522; issue 3836 for the attributes row). |
| `_grpc_get_trusted_issuer`, `_grpc_get_trusted_issuer_by_name`, `_grpc_get_all_trusted_issuers`, `_grpc_get_trusted_issuer_attributes` | The same, on the federated exchange. An empty list reads as "this cluster trusts nobody", and a `None` attributes row presents an issuer whose `issuer_url`, `jwks_uri` and `audience` are all null — a valid-looking answer, which is the worst thing to invent during an outage. |
| `_grpc_get_mapping_rule`, `_grpc_get_mapping_rule_by_name`, `_grpc_get_mapping_rules_in_namespace`, `_grpc_get_all_mapping_rules`, `_grpc_find_mapping_rules`, `_grpc_get_mapping_rule_attributes` | The same again, one layer in: a missing rule is a refusal to mint, and an absent attributes row presents a rule whose issuer, claims and scopes all read as absent. An empty namespace listing reads as "this namespace federates with nobody". |
| `_grpc_record_federated_exchange`, `_grpc_count_federated_attempt` | Both guard the one unauthenticated endpoint in the API. `attempts=0` read as a count says "nobody has tried this minute, allow", which turns a database failure into an open door; these also refuse an in-band `ok=False`, because an exception raised with no args produces `attempts=0` with an empty `error`. |
| `_grpc_get_cluster_operation` | `None` means "no such operation" and the queue workers discard the work item on that basis (issue 3716). |
| `_grpc_create_network_interface` | Only `success=False` on an OK status means a UNIQUE constraint refused the row. A failed call says nothing about a collision, so it must not be returned as one. |
| `_grpc_work_queue_enqueue`, `_grpc_work_queue_length` | Only `success=False` on an OK status means the work item was not inserted, and the direct path raises `CannotEnqueueWork` for the same failure — logging it and returning left a work item lost on the gRPC path alone. A queue depth of zeros reads as an idle queue, which is what takes the network maintain pass's quiesce guard off (issue 5215). |
| `_grpc_get_namespace_claim`, `_grpc_get_namespace_claims`, `_grpc_get_namespace_claim_holds`, `_grpc_get_consumable_claim_holds`, `_grpc_get_displaced_claim_holds` | A claim which read as absent because the tier blinked would have the object layer conclude it had been deleted. These already carried the reasoning in their docstrings and keep it there. |

The enforcement is in CI, not in the comments:
`shakenfist/tests/test_mariadb_rpc_error_clauses.py` fails if any of
these wrappers grows an `except` clause which returns, and its
allow-list carries a negative control so a renamed or deleted wrapper
cannot silently drop off the list.

### Reply fields and their callers

Whether a list-shaped reply may be shortened — or may arrive empty because the
read failed — is a property of the caller and not of the accessor, which is
what the ["`or []` is a decision"](coding_rules.md) rule says. This table
records a verdict for every production call site of a `mariadb.py` wrapper
annotated to return a list, in that rule's three terms:

- **iterate** — the caller walks the list, and a short one costs a skipped pass
  and nothing else.
- **complement** — the list names what to keep, or what is live, so an entry
  missing from it is an instruction to act on something.
- **gate** — a decision branches on the list's contents, its length or its
  emptiness.

A wrapper all of whose callers iterate names no callers. Anything which
complements or gates names its caller and says what the absence decides.

The object iterators in `baseobject.py` are in the same table, named as
`Nodes()` and so on, because every one of them reads a list-shaped reply too --
either `get_objects_by_state()` through the base `_find()` or a `find_*`
accessor through an override -- and the verdict belongs to whoever iterates
them. The two routes do not fail the same way, which several rows below turn
on. The base `_find()` maps a per-reply failure to an empty iteration and a
warning log (`baseobject.py`), so a caller sees a complete answer
which is not one. `Instances`, `Artifacts`, `Networks` and `NetworkInterfaces`
override it with a `find_*` accessor which carries no `except` clause on the
gRPC path, and `NamespaceClaims` replaces the retrieval entirely with an
accessor which raises on both transports. Since only `sf-database` and `sf-ctl`
read MariaDB directly, every other daemon gets that raise rather than the `[]`
the direct halves of those accessors return. A tier-wide `DatabaseUnavailable`
propagates from all of them.

| Wrappers | Verdict | What an absent entry means at each call site |
|---|---|---|
| `AgentOperations()` | iterate | `Instance._delete_globally()` in `instance.py` deletes the agent operations of an instance which is going away. It inherits the base `_find()`, so a failed listing truncates to an empty iteration and those operations are left behind; the instance is set to `deleted` a few statements later and this branch never runs for it again, so the skipped pass is permanent and the rows wait for the orphan reconcile rather than for another delete. Nothing branches on the list, which is why this is iteration rather than a gate. |
| `Artifacts()` | gate, iterate | Six call sites, and the interesting one is not an API view. `Artifact._resolve_url()` in `artifact.py` gates on `len(artifacts) == 0` and then either mints a new artifact for a URL which already has one, or answers `None`, which the name resolution renders as a 404 -- so a short read is a duplicate artifact or a missing one. The listings in `ArtifactsEndpoint.get()` (`external_api/artifact.py`) and `InstanceSnapshotEndpoint.get()` (`external_api/snapshot.py`) publish emptiness as the answer ("this namespace has no artifacts", "this instance has no snapshots"), and `ArtifactsEndpoint.delete()` reports a delete-all which deleted nothing as a success with an empty list. `AuthNamespaceEndpoint.delete()` (`external_api/auth.py`, through `artifacts_in_namespace()` in `artifact.py`) deletes the artifacts of a namespace being deleted. That caller and the retention pass in `Monitor._cluster_wide_cleanup()` (`daemons/cluster/main.py`) both only iterate; the retention pass guards the usage map it decides against rather than this listing. The override's `find_artifacts()` raises on both transports, so these see a failure rather than an empty answer: `_direct_find_artifacts()` raises `DatabaseUnavailable` and `FindArtifacts` answers `UNAVAILABLE` (issue 5471). Until that landed it raised on the gRPC path *in theory only* -- the accessor the servicer calls had already answered `[]`, so every client got an OK empty listing. |
| `DatabaseBackedObjectIterator._find()` | iterate, the callers decide | The shared read behind every row below which does not override it (`baseobject.py`). Its own comment is the rule this table applies: a tier-wide `DatabaseUnavailable` propagates deliberately, because catching it would rebuild the issue 3638 hazard in the widest consumer of the database in the tree, but the per-reply failure shape still arrives as `None` from `get_objects_by_state()` and is turned into an empty iteration with a warning log. No caller can tell that iteration from an empty cluster, so each one below carries its own verdict. |
| `dequeue_work_items` | gate | `Monitor._cluster_wide_cleanup()` in `daemons/cluster/main.py` drains a deleted node's queues with `while items := ...`, so an empty page ends the drain. `Dequeue` caps its reply with `limit` and carries no more-available field, so emptiness is the only end-of-queue signal there is and a page which stops short cannot be told from a drained queue. The gRPC path raises; the direct path logs an `OperationalError` and answers `[]`, which ends the drain early and leaves work items on the queues of a node nothing else drains (issue 5281). `WorkerPoolDaemon.dequeue_job()` in `daemons/daemon.py` and `Job.execute()` in `daemons/network/workitem.py` gate the same way for a live node: an empty page is NOTHING_ELIGIBLE and the daemon backs off its poll, so there emptiness costs an idle interval rather than work left behind. |
| `find_artifacts` | gate | `Artifact.from_db_by_ref_visible_to()` in `artifact.py` is the second phase of the name lookup a tenant's artifact reference resolves through, and it answers `None` on an empty list, which the API renders as a 404. Both paths raise now: `_direct_find_artifacts()` raises `DatabaseUnavailable` and the REST layer answers 503. It used to end `except OperationalError: return []`, which told a tenant their artifact did not exist -- and because the servicer calls that accessor directly, it said so on the gRPC path too (issue 5471). |
| `find_mapping_rules` | gate | `rules_with_attributes()` in `mapping_rule.py` is the rule set the federated exchange evaluates, reached from `external_api/auth.py`. An empty list mints nothing, so the polarity is safe, but it refuses a login for a reason nothing in the response or the audit trail records -- which is why both transports raise (issue 5017). Its docstring also tells the caller to resolve rule states in one bulk read and to treat a `None` from that read as a refusal rather than an empty answer, which `AuthLoginEndpoint.post()` in `external_api/auth.py` does. |
| `find_namespace_keys` | gate | `keys_with_attributes()` in `namespace_key.py` is the authentication path's key set, and an empty answer is a cluster-wide 401 (issue 3522), so both transports raise. The accessor's docstring warns separately that the listing can include keys which have lapsed, so presence here is not proof a key is live either: the read is authoritative in both directions. |
| `find_network_interfaces` | iterate | Three call sites, all walking the rows. `Instance.interfaces` (`instance.py`) and `Network.networkinterfaces` (`network/network.py`) build the interface list of one instance or one network, and `networks_with_interfaces()` in `daemons/network/maintain.py` catches `DatabaseUnavailable` and degrades to an empty set because the answer only orders that pass's health checks. `_direct_find_network_interfaces()` raises `DatabaseUnavailable` rather than answering `[]`, which it did until issue 5471: a failed read silently shortened an instance's interface list -- which the config drive's default-route choice and the delete sweep both read, and both leave an unlisted interface alone -- on the gRPC path as well as the direct one, because the servicer calls the accessor. |
| `fold_coalescible_siblings` | iterate | `BaseClusterOperation.execute()` in `operations/baseoperation.py` records which siblings folded into this operation. An empty list is the ordinary answer and means nothing coalesced; a rolling upgrade against an older sf-database raises `CoalescingUnavailable` instead, which the caller catches and records as its own outcome rather than reporting a healthy fold of nothing. |
| `get_active_blob_uuids` | complement, iterate | `Monitor._maintain_blobs()` in `daemons/cleaner/main.py` is the complement set this rule was written for: every blob file on disk whose uuid is absent is unlinked, so an empty answer is an instruction to delete the node's entire blob store (issue 3638). Both raise now, and the cleaner skips the pass on either. `Monitor._cluster_wide_cleanup()` in `daemons/cluster/main.py` only iterates the same list — it catches `DatabaseUnavailable`, substitutes `[]` and carries a `blobs_readable` flag, because the loop it feeds is the only thing that refreshes `last_used` for a blob nothing reopens and the transcode reaper later in the same pass selects on exactly that column. `BlobsEndpoint.get()` in `external_api/blob.py` only iterates, rendering one view per listed blob; because the accessor raises, the 503 that endpoint documents is what an oversized reply produces there rather than a short list. |
| `get_all_artifact_indexes` | gate, iterate | `Artifact.most_recent_index` in `artifact.py` answers `{'index': 0}` for an empty list, and that is the index the next version is written at, so a failed read on an artifact which does have versions collides with an existing index rather than appending. `Artifact.get_all_indexes()` only iterates, but it is what the cluster daemon walks to record artifact-backed blobs in `in_use_blobs`, so a short list there drops a blob out of the in-use set. The direct path answers `[]` on an `OperationalError`. |
| `get_all_artifacts` | iterate | `Artifact.filter()` in `artifact.py` is a documented fallback with no in-tree caller -- the live name lookup pushes its predicates to SQL through `find_artifacts()`. It is recorded here because the fallback stays reachable through the predicate API on `DatabaseBackedObject.from_db_by_ref`, and because an unfiltered whole-table listing is exactly the reply shape this section is about. |
| `get_all_instance_uuids` | complement, iterate | `clear_old_libvirt_logs()` in `daemons/cleaner/scheduled_tasks.py` deletes every libvirt log whose uuid is not in the list, a running instance's included. The direct path answers `[]` on an `OperationalError`, so the sweep guards itself with `if not all_instances: return` — sound here, because a cluster with no instances has no logs to match either, and it is the only protection this complement has. `all_instances()` in `instance.py` walks the same list and nothing else. |
| `get_all_instances` | iterate | `Instance.filter()` in `instance.py` is the same documented fallback with no in-tree caller as `Artifact.filter()`; the live path is `find_instances()`. |
| `get_all_mapping_rules` | iterate | `MappingRules.get_iterator()` in `mapping_rule.py` is the unnamespaced arm of the rule listing -- the cluster admin view and the reaper's sweep, both of which do want every row. The namespaced arm is `get_mapping_rules_in_namespace()`. Both transports raise, so an empty listing here means the cluster really does hold no rules. |
| `get_all_namespace_names` | gate | `Monitor._cluster_wide_cleanup()` in `daemons/cluster/main.py` abandons the whole cluster maintenance pass on an empty answer. The system namespace always exists, so empty means the read failed, and this caller's reaction to "no namespaces" would be to delete every artifact in the cluster. The pass is abandoned rather than the section skipped: the artifact loop is what records artifact-backed blobs in `in_use_blobs`, and `record_usage()` below it is the only thing that refreshes `last_used` for a blob nothing reopens. `revoke_trusts_naming_missing_namespaces()` in `namespace.py` guards the stale-trust sweep the same way and for the same reason: it reads `or []` and then refuses to run on an empty answer, because a cluster this code is running inside has at least the system namespace, and revoking every trust in the cluster is not an acceptable response to a failed read. |
| `get_all_networks` | iterate | `Network.filter()` in `network/network.py` is the third documented fallback with no in-tree caller; `find_networks()` is the live name lookup. |
| `get_all_node_daemon_states` | gate | Three call sites in `node.py`, two of which are the shape to copy and one of which is the defect. `get_registered_daemons()` and `get_degraded_daemons()` both answer `None` for a failed read and say in their docstrings why: an empty list is the positive claim that nothing is registered, or that nothing is degraded, which a database error must not get to make. `register_daemon()` turns that `None` into `DatabaseUnavailable` rather than writing `STOPPED` over a daemon which may well be running, `set_daemon_state()` returns without reconciling rather than walking a degraded node back to created on a transient error, and `InstancesEndpoint.post()` in `external_api/instance.py` events the literal string `unreadable` rather than a null. `Node.external_view()` is the same read with `or []` on it, so every `VALID_DAEMONS` entry renders as `None`. That reaches `GET /nodes` and `sf-ctl node list`, where a node whose every daemon has no state is indistinguishable from a node which has been installed and never started -- so the readiness answer an operator or a deploy playbook takes from that output is the same one a database read failure produces. `Node.get_daemon_state()` collapses the per-daemon read the same way, into `State(value=None, update_time=0)`; `Blob._attempt_transfer()` in `blob.py` compares that against `DAEMON_STATE_RUNNING` to decide whether a node may serve a transfer, where the polarity is safe because an unreadable state excludes the source rather than trusting it. |
| `get_all_node_metrics` | gate, iterate | `Monitor._unguarded_hypervisors()` in `daemons/cluster/main.py` answers `None` for an empty list rather than the empty set, which leaves the capacity reconcile on its anchored cadence instead of forcing a pass. A running cluster does not produce that answer — sf-resources publishes from every node whatever its roles — and reading it as the empty set would clear the once-per-condition memory, so a genuine unguarded hypervisor plus a flapping read would re-force the five minute pass on every flap. `_cluster_shape()` in `client/ctl.py` keeps only metrics published within `NODE_METRICS_STALE_SECONDS` and raises a `ClickException` naming sf-resources when none are fresh, which is the shape to copy. `_maintain_version_cache()` in `baseobject.py` feeds the object version cache, where an empty read leaves every type's maximum at -1 and so `cluster_stable()` False: cleanup operations are suppressed rather than run against a cluster whose versions are unknown, which is the safe direction, but the answer is cached for up to five minutes. `Monitor._get_stats()` in `daemons/resources/main.py` only iterates, clearing this node's own stale metrics row at startup. |
| `get_all_trusted_issuers` | gate | `TrustedIssuers.get_iterator()` in `trusted_issuer.py` is the issuer listing an unauthenticated caller's token is resolved against. An empty list reads as "this cluster trusts nobody", so both transports raise. The accessor's own comment records the other half of the exposure: the listing is a whole-table scan reached by anonymous callers, and every such caller counts against the federation rate limiter before the scan begins, which is the only thing bounding how often the table can be asked for. |
| `get_blob_hashes` | complement, gate | `_process_per_blob_queue()` in `daemons/cluster/scheduled_tasks.py` builds "when did each node last verify this blob" out of the list, and a node absent from it reads as never verified, which schedules a verification. A failed read therefore schedules one per location rather than deleting anything: this complement's cost is duplicated checksum I/O, not lost data. `Blob.verify_size()` in `blob.py` is the same complement one layer down: the algorithms absent from the list are the ones rehashed, so a failed read rehashes everything. `BlobChecksumEndpoint.get()` in `external_api/blob.py` gates -- no valid hash for the requested algorithm means the endpoint requests a hashing and answers `None`, so a failed read schedules checksum work and tells the caller the hash is not known yet. |
| `get_blob_transfers_for_blob` | gate | `Blob.incomplete_locations` in `blob.py` is the in-flight replica count the cluster daemon adds to the completed copies before deciding whether a blob needs replicating, so an empty answer under-counts and schedules a transfer which is already running -- duplicated I/O rather than lost data. `ArtifactFetchOp._transfer_token()` in `operations/artifact_fetch_op.py` turns the same read into a progress token and answers `None` when it is empty, which the fetch operation reads as no progress this interval. The direct path answers `[]` on an `OperationalError` and neither caller can tell that from a blob with no transfers. |
| `get_blob_transfers_for_node` | iterate | `Monitor._run_inner()` in `daemons/transfers/main.py` starts a worker thread per listed transfer and backs off its poll when the list is empty, so a failed read costs one idle interval and the transfer is still claimed on the next pass. |
| `get_blob_uuids_with_info` | complement | `observe_local_blobs()` in `blob.py`, the local blob observation pass. A failed read is deliberately collapsed into "no blob has image info", which hydrates every local blob exactly as the pass did before the bulk read existed: the cost of the absent answer is reads, not a missed backfill. Both failure shapes are handled and the comment at the call site says which is which -- `None` for the one the wrapper reports, `DatabaseUnavailable` for the one it raises once its retry budget is spent. |
| `get_cluster_operation_targets` | gate, complement, iterate | `_why_hidden()` in `external_api/clusteroperation.py` is the visibility decision for the per-operation REST endpoint: an empty list is HIDDEN_UNRECORDED, so a failed read hides a running operation from the namespace which owns it, and both transports answer `[]` rather than raising. `_resolve_operation_type()` in `client/ctl_operations.py` identifies a half-deleted operation from its first target and falls through to a per-type state probe when the list is empty -- that probe refuses on a failed read, so the fallback is sound. `operation_abort()` builds the reference list of the audit event which records an abort, so a target missing from it leaves the abort unevented against the object it aborted. `_operation_detail()` only renders the targets into a diagnostic. |
| `get_cluster_operation_targets_for_object` | gate, complement | `_blob_op_pending_on_node()` in `daemons/cleaner/main.py` passes `raise_on_error=True` and answers "busy" when the read fails, because the function's whole return value is decided by the list's contents and being wrong the other way costs a second transfer of the same blob. `_process_per_blob_queue()` in `daemons/cluster/scheduled_tasks.py` takes the default and uses the same read as a complement — a node absent from `nodes_with_pending_ops` is sent a checksum request — so a failed read there schedules duplicates. One wrapper, one argument apart, opposite hardening. `targeted_cluster_operations()` in `baseobject.py` is the shared reader both of those sites go through, and where `raise_on_error` is threaded: its docstring says a listing which cannot be read is empty, which a reader cannot tell from an object with nothing outstanding, and that a caller which acts on that emptiness passes the flag. With `limit` only that many of the newest target rows are read at all, so the cap bounds the operation reads and not merely the reply. |
| `get_consumable_claim_holds` | gate | `best_fit_holds()` in `instance.py` picks which booking an instance create consumes on each candidate node. Its docstring records that the failed read is deliberately not caught: turning a held create into an unheld one would quietly discard the guarantee a holder paid for, so the create path answers an unreachable database as a retryable condition rather than as a full cluster. |
| `get_consumed_ports_for_node` | complement | `Instance.allocate_instance_ports()` in `instance.py` is an exclusion set -- the ports already drawn on this node, which the console and VDI draws must avoid. An empty answer reads as "nothing is consumed" and hands out a port libvirt then refuses to reserve twice (issue 3897). Its direct accessor catches `OperationalError` and returns the ports gathered so far, so a failed MariaDB read hands back a partial or empty exclusion set on both transports rather than propagating (a transport-level `DatabaseUnavailable` on the gRPC arm still raises, and the allocation fails rather than colliding). The bind probe in `_allocate_console_port` limits the damage, not the accessor, but it only sees a port currently bound on the host: a port reserved for a placed-but-not-running instance is still collidable on a failed read. Registered in `SILENT_FAILURE_ARMS` for that reason. |
| `get_displaced_claim_holds` | gate | `_displaced_holds()` in `scheduler.py` publishes a count and a `degraded` flag together, and catches `DatabaseUnavailable` to set the flag rather than answering a count of zero, because zero would mean either "nothing is displaced" or "nobody knows". It is the worked example in this table of answering *through* a failed read: the endpoint says which of its parts it could not fetch instead of 500ing the whole summary. |
| `get_expired_blob_uuids` | iterate | `Monitor._cluster_wide_cleanup()` in `daemons/cluster/main.py` moves each listed blob to `deleted`, so an entry missing from the list leaves a blob alive, which is the safe direction. The direct path still ends `except OperationalError: return []` (`_direct_get_expired_blob_uuids()` in `mariadb.py`), so a failed read is a silently skipped expiry pass — the quiet failure mode rather than the destructive one, and this sweep has no failure-streak metric behind it. |
| `get_mapping_rules_in_namespace` | iterate | `MappingRules.get_iterator()` in `mapping_rule.py` is the namespaced arm of the rule listing. `rules_in_namespace()` is `Namespace.hard_delete()`'s last chance to remove a namespace's rules, so a short list there is not a skipped pass but a permanently orphaned rule row; both transports raise, which is what keeps that from happening. |
| `get_namespace_claim_holds` | gate, iterate | `active_claim_hold()` in `namespace_claim.py` resolves a named booking, and a hold absent from the list is reported as the reference not resolving at all -- the docstring deliberately does not distinguish "no such booking" from "some other namespace's claim". `NamespaceClaim.holds` only lists them. The gRPC path raises while the direct path answers `[]` on an `OperationalError`, so the failed-read answer differs by transport. |
| `get_namespace_claims` | gate, iterate | `active_claim_hold()` in `namespace_claim.py` gates on emptiness and answers `None`, so an unreadable claim listing reads as a namespace holding no active claim. `claims_in_namespace()` is `Namespace.hard_delete()`'s last chance, and a row left behind is `cluster_capacity.claimed_*` which nothing can release. `NamespaceClaims._rows` holds both arms of the listing itself, and only iterates. Both transports raise. |
| `get_network_interfaces_by_instance` | gate | `NetworkInterface.next_order` in `network/interface.py` takes `max(order) + 1` as the next interface index and answers 0 for an empty list. Its docstring calls that "safe rather than right": on an instance which does have live interfaces the insert then loses the UNIQUE constraint and the caller's retry budget runs out, so a broken read fails the create rather than duplicating an index. The direct path answers `[]` on an `OperationalError`. |
| `get_node_blob_uuids` | complement | `Monitor._maintain_blobs()` in `daemons/cleaner/main.py` is the second operand of the same unlink decision as `get_active_blob_uuids`, and the test is an OR, so an empty answer from *either* list unlinks the node's whole blob store. Hardening one operand alone left the defect fully reachable through the other, and this is the likelier of the two to fail: a MariaDB `OperationalError` — a lock wait timeout, a deadlock, a dropped connection — while sf-database itself is healthy. Both raise now, and the cleaner skips the pass on either. `observe_local_blobs()` in `blob.py` is the third caller and the tolerant one: it catches `DatabaseUnavailable` and treats every local blob as newly located, which refreshes `last_used` for all of them and delays reaping by a pass. The opposite assumption could only make a blob look older than it is, so this is the one place the same list is read as a complement safely. |
| `get_object_events` | gate | `object_events_response()` in `external_api/base.py` serves every object's events endpoint. `_grpc_get_object_events()` is one of the three wrappers which call the stub directly and so can still see a real `grpc.RpcError` of any status, and it answers `[]` for all of them (`_grpc_get_object_events()` in `mariadb.py`) -- so an operator reading an object's event log during the very outage that made the reply too large is told the object has no history. `errored_node_affected_types()` in `node_health.py` reads the health channel's diagnosis events for the set of object types a node's fault affects, and answers `None` when it finds none; the cascade's only consumer then does nothing and retries next pass without recording the node as cascaded (`Monitor._cascade_errored_node()` in `daemons/cluster/main.py`, and the docstring of `_grpc_get_object_events()` in `mariadb.py`), so an empty read degrades to inaction and absence fails safe here. `GetObjectEvents` takes a `limit` and carries no more-available field, so neither caller can tell a full page from an exhausted one; the REST endpoint's limit defaults to 100 and is capped at 1000. |
| `get_objects_by_state` | gate, iterate | `reap_expired_namespace_keys()` in `daemons/cluster/scheduled_tasks.py` reads the active namespace keys as a membership set and skips any key not in it, so an empty set reaps nothing — the safe polarity of a complement — while `None` skips the expiry sweep with a warning. `_sweep_work_list()` is the shared work-list read behind the `per_blob` (`_fill_per_blob_queue()`) and `per_instance` (`_fill_per_instance_queue()`) sweeps, which only iterate; there it is `None` and not emptiness that increments `cluster_sweep_work_list_failure_streak`, so a genuinely empty queue still reports a healthy pass. Six more call sites sit outside the sweeps and all six distinguish `None` from empty. `AuthLoginEndpoint.post()` in `external_api/auth.py` refuses a federated login rather than guess: reading a failure as an empty answer mints nothing, but reading it as "do not filter by state" would mint from soft deleted rules, and a mapping rule's only delete is a soft one. `usable_key_counts()` in `namespace.py` answers `None` for the per-namespace active key counts, deliberately distinct from a count of zero. `Artifact._trusted_blob_usage()` in `artifact.py` tests `healthy is None or healthy` before deciding it cannot explain an artifact's retention. `observe_local_blobs()` in `blob.py` skips the local blob observation pass. `operation_list()` in `client/ctl_operations.py` refuses rather than understate what is in flight. `DatabaseService.GetObjectsByState()` in `daemons/database/main.py` is the servicer's own read, which sets `UNAVAILABLE` rather than answering an empty list -- the obligation described below. |
| `get_objects_by_state_page` | gate | Not annotated to return a list — it answers an `ObjectsByStatePage` — but it reads the same reply field and is the `per_deleted_object` sweep's work-list read. In `_sweep_work_page()` in `daemons/cluster/scheduled_tasks.py`, behind `_fill_deleted_object_work()`, `more_available` decides whether that object type's cursor advances to the last uuid returned or resets to the top with a recheck deadline, and a `None` whose failure was tier-wide stops the pass outright rather than spending another retry budget on each remaining object type (issue 3533). |
| `get_recent_terminal_op_states_for_target` | gate | `reconciliation_history()` in `daemons/network/maintain.py` answers `None` rather than an empty list and says why: an empty history is what lets a repair through, so emptiness is acted on. The read is wrapped because nothing between there and `execute()` catches a database error, and letting one escape would end the pass -- every later network, the mesh and route repairs and the stray vxlan handling with it -- after which the monitor would restart the daemon every 30 seconds for as long as the read kept failing. Like `GetObjectEvents` this RPC takes a `limit` with no more-available signal. |
| `get_references_from` | iterate, complement | Ten call sites, the most of any wrapper here; its docstring promises only that it treats a failed read as none (`get_references_from()` in `mariadb.py`). Seven only iterate: the `references_from` half of five `external_view()` renderers (`Artifact.external_view()`, `Blob.external_view()`, `Instance._build_external_view()`, `Node.external_view()` and `AgentOperation.external_view()`), `Blob.transcoded` (`blob.py`), where an empty answer costs a re-transcode and a duplicate transcode row, and `Node.blobs` (`node.py`), whose consumers walk the list -- `upgrade_blob_datastore()` in `daemons/queues/startup_tasks.py` relocates each listed blob to the sharded path and runs again on the next startup. Two do not. `Blob.depends_on` (`blob.py`) is read by `_blob_dependency_chain()` (`instance.py`), whose output is the in-use map `instance_blob_usage()` builds, and that map is the complement the cluster daemon's artifact version retention and blob accounting decide against: a chain truncated by a failed read drops a base image out of it. `Node.instances` (`node.py`) is the sole record of placement, so an empty answer tells the scheduler and the cleaner that the node holds nothing. Which of those happens is decided by the transport: `DatabaseUnavailable` raises through all ten, and `instance_blob_usage()`'s caller catches it and abandons the pass, while the in-band `None` the direct accessor produces on an `OperationalError` is what `or []` erases. |
| `get_references_to` | gate, iterate | `Blob.locations` in `blob.py` is the read, and `Monitor._cluster_wide_cleanup()` in `daemons/cluster/main.py` gates on `len(locations)` for the replication arithmetic -- a blob which reads as having no remaining locations is marked errored -- which is why this accessor raises on both transports rather than tolerating (issue 5186). The other six reads sit across the same five `external_view()` renderers named in the row above (`Node.external_view()` reads the `references_to` half twice), and only group the rows for display. The pair is the asymmetry worth noticing: those five views render one half of an object's references through a raising accessor and the other half through a tolerant one. |
| `get_reservations_for_ipam` | complement | Both call sites are in `ipam.py` and both build a protection set the floating IP reaper decides against. `get_all_reservations()` is the snapshot `reap_floating_ips()` in `daemons/network/floating_ip_reaper.py` draws its manual reservations from -- a manual reservation is held for something outside the cluster, so there is no object for the leak check to find and an empty map makes it look leaked -- and the same snapshot is where `Job.execute()` in `daemons/network/maintain.py` reads routed addresses. `get_haloed_addresses()` is the deletion halo, read by the same reaper pass, and an address absent from it has lost its grace period. The reaper's ten-consecutive-sweep leak confirmation is what keeps one failed read from releasing an address, and since the direct path answers `[]` on an `OperationalError` that window is the only protection on that transport. |
| `get_stale_transcoded_blob_uuids` | iterate | `Monitor._cluster_wide_cleanup()` in `daemons/cluster/main.py` removes each listed blob's transcodes, and runs only when `blobs_readable`. The direct path ends `except OperationalError: return []` (`_direct_get_stale_transcoded_blob_uuids()` in `mariadb.py`), so, like the expired-blob read it sits beside in the same pass, a failed read is an unreported skipped pass. |
| `get_stateless_object_uuids` | iterate, gate | `_stateless_work_list()` in `daemons/cluster/scheduled_tasks.py`, behind the `reconcile_orphans` sweep in `reconcile_orphaned_objects()`. The same shape as `get_objects_by_state`: `None` for a failed read, `[]` for no orphans, accounted against the same failure streak, and the list itself is only walked. `DatabaseService.GetStatelessObjectUuids()` in `daemons/database/main.py` is the servicer side of the same read and sets `UNAVAILABLE` for a `None` rather than answering an empty list. |
| `get_uploads` | complement, iterate | `remove_stale_uploads_for_this_node()` in `upload.py`, run by the cleaner's scheduled task of the same name in `daemons/cleaner/scheduled_tasks.py`, is a complement set of exactly the shape this rule was written for: every upload file on disk whose uuid is not in the list is unlinked. The wrapper raises on both transports: `_direct_get_uploads()` answers `None` and `GetUploads` turns that into `UNAVAILABLE` (issue 5425), so the sweep skips the pass instead of emptying the spool. A separate read, `remove_abandoned_uploads()` in `upload.py`, run by the cluster daemon, hard-deletes uploads older than seven days and only iterates; it also catches `DatabaseUnavailable`, so a failed read skips that sweep. |
| `Instances()` | complement, gate, iterate | Nine call sites and the widest blast radius of anything here, because an instance listing is what several passes use as their keep-set. `Job.execute()` in `daemons/network/maintain.py` builds `host_networks` from the healthy instances on this node, which becomes `seen_vxids`, and the `extra_vxids` it derives is every vxlan on the host which is *not* in it -- so an empty iteration proposes every bridge on a hypervisor for teardown. Three independent guards stop it short of acting: `find_network_vxids()` must agree the network is hard deleted, `Job._local_instance_vxids()` answers `None` rather than an empty set and the reaper reads that as "protect everything", and an `ip link` check refuses any bridge with a foreign device enslaved. `NodeInstOp._network_in_use_on_node()` in `operations/node_inst_op.py` asks the narrower form of the same question -- does another instance on this node use this network -- and an empty answer takes the network off the hypervisor, with the same host-side veto as the second opinion. `restore_instances()` in `daemons/queues/startup_tasks.py` collects what to restore at boot, so an empty answer restores no networks and starts nothing. `instance_blob_usage()` in `instance.py` is the in-use map eight callers decide blob and artifact retention from, and `AuthNamespaceEndpoint.delete()` in `external_api/auth.py` (through `instances_in_namespace()` in `instance.py`) is the guard which refuses to delete a namespace that still holds instances -- an empty answer there is permission. `InstancesEndpoint.get()` and `InstancesEndpoint.delete()` in `external_api/instance.py` are the listing and the delete-all. The two node-cascade callers, `Monitor._delete_instances_on_deleted_node()` and `Monitor._cascade_errored_node()` in `daemons/cluster/main.py` (through `undeleted_instances_on_node()` and `healthy_instances_on_node()`), only iterate, but both are one-shot: the node row is hard deleted, or the node is recorded in `_cascaded_error_nodes`, so an instance missed by a short read is missed for good (issues 4868 and 4847). What keeps all of this from being the live version of issue 3638 is that `find_instances()` raises on both transports. That is recent: the accessor answered `[]` on an `OperationalError`, and because `FindInstances` calls it directly, sf-database took that path on behalf of every client and the failure arrived everywhere as a successful RPC which found nothing. `_direct_find_instances()` raises `DatabaseUnavailable` now and the handler answers `UNAVAILABLE` (issue 5471). |
| `IPAMs()` | iterate | Two call sites, both sweeps over the whole set and both on the base `_find()`. `Monitor._cluster_wide_cleanup()` in `daemons/cluster/main.py` deletes an IPAM whose network has gone, and `reconcile_instance_address_reservations()` in `daemons/cluster/scheduled_tasks.py` releases instance reservations older than the minimum age. A short list leaves a leaked IPAM or a held address for the next pass, which is the safe direction; each decision inside the loop is made from a second read of that IPAM's own reservations rather than from this listing. |
| `list_orphaned_cluster_operations` | iterate | `reap_stuck_cluster_operation_jobs()` in `daemons/cluster/scheduled_tasks.py`. The `if orphans:` above the loop writes a log line and decides nothing. |
| `list_stuck_work_queue_rows` | iterate, complement | The same function, the same shape and the same log-only `if`. The reaper runs again a minute later, which is why the gRPC path logs a failed call and answers no rows for this caller, while `strict=True` exists for sf-queues' startup, which clears the claims it has listed. `recover_interrupted_operations()` in `daemons/queues/startup_tasks.py` is the `strict=True` caller: it clears the claims it has listed, so the listing raises rather than reading a gRPC error as "no claims". An item it cannot recover is logged and left for the reaper, so a partial failure cannot stop the rest of startup. |
| `list_unclaimed_work_queue_rows` | gate | `report_unclaimed_cluster_operation_jobs()` in `daemons/cluster/scheduled_tasks.py`: an empty page sets `cluster_op_unclaimed_oldest_age_seconds` to zero and returns, which is the one place in these sweeps where emptiness itself publishes a number. `None` leaves the gauge holding the last successful pass's value and deliberately does not advance the window stamp, so the next pass which does read covers the whole gap. A deep backlog is both what this pass exists to report and what makes its read large enough to fail. |
| `MappingRules()` | gate | `AuthNamespaceRulesEndpoint.get()` in `external_api/auth.py` lists a namespace's identity mapping rules, and the handler's own comment says a listing which misrepresented them would misrepresent who the namespace federates with. The iterator uses the base `_find()`, so a per-reply failure publishes "this namespace federates with nobody" with a 200 -- the same positive claim from a failed read that `_grpc_get_mapping_rules_in_namespace()` was hardened to refuse, reached by the other route. Minting is not decided here, so the consequence is a misleading answer rather than a refused login. |
| `NamespaceClaims()` | gate | `AuthNamespaceClaimsEndpoint.get()` in `external_api/auth.py` and `AdminClaimsEndpoint.get()` in `external_api/admin.py` publish the claims a namespace or the cluster holds, and both handlers say why emptiness is the answer: an expired claim is the only thing which explains why a namespace's placements stopped being charged to it, so hiding one hides the one thing an operator can act on. This iterator replaces `get_iterator()` rather than `_find()` and reads `get_namespace_claims()`, which raises on both transports, so the empty iteration cannot be produced by a failed read at all. |
| `NamespaceKeys()` | no production caller | The iterator exists and is tested, but nothing in production constructs it: the authentication path reads keys through `namespace_key.keys_with_attributes()` and the sweeps read `find_namespace_keys()` directly. Checked by name as well as by call, because handlers in this tree are dispatched by name -- there is no string `'NamespaceKeys'`, no `getattr()` on the module and no object-type-to-class map which reaches it. Recorded rather than left out, because its `_find()` is the only one which cannot invent an empty answer: a namespaced listing reads `find_namespace_keys()`, which raises on both transports (issue 3522), while an unnamespaced one falls back to the base `_find()` and truncates. A caller added for the second shape would get the hazard the first was hardened against. |
| `Namespaces()` | iterate, gate | Five call sites, all on the base `_find()`. `revoke_trusts_naming_missing_namespaces()` in `namespace.py` is the clearest statement of the problem and only half solves it: the stale-trust sweep refuses to act when `get_all_namespace_names()` answers empty, because "a cluster we are running inside has at least the system namespace", and then iterates this listing for the namespaces to examine without the same test -- so a failed read revokes nothing rather than everything, which is the safe half of the same question. `revoke_inbound_trust()` walks the active namespaces to revoke trust in one being deleted, so an empty iteration leaves the trust standing until the backstop sweep. `usable_key_counts()` guards its key listing with an explicit `None` test and then iterates this one unguarded, so a truncated read reports fewer namespaces rather than no answer. `AuthNamespacesEndpoint.get()` in `external_api/auth.py` publishes the namespace list, and `reap_expired_namespace_keys()` in `daemons/cluster/scheduled_tasks.py` is the key expiry sweep, which guards the key set and not the namespace set in the same way. |
| `NetworkInterfaces()` | complement | One call site: `reap_floating_ips()` in `daemons/network/floating_ip_reaper.py` builds `floating_addresses` from every active interface's floating address, and the reverse check later in the same pass releases any floating IP reservation which appears in none of the keep-sets. An interface missing from this listing therefore reads as an address nobody is using. Three things stand between that and a released address -- a 300 second minimum age, a recheck of the object holding the reservation, and `LEAK_CONFIRMATION_SECONDS` of continuous observation -- but none of them tests whether the listing was readable, and a failure which recurs every pass satisfies the confirmation window. The override's `find_network_interfaces()` raises on both transports, so the reaper aborts its pass instead. That was only true of the client wrapper's own error handling until issue 5471 -- the accessor the servicer calls answered `[]`, so the reaper got an OK empty listing from the tier. |
| `Networks()` | complement, gate, iterate | Seven call sites, two of them complement sets. The same reaper pass is the gateway half of the keep-set above, with the same consequence and the same protection. `Job.execute()` in `daemons/network/maintain.py` is the network node's `host_networks`, the counterpart of the instance walk on a hypervisor, so an empty iteration there proposes every network device on the network node as stray. `AuthNamespaceEndpoint.delete()` in `external_api/auth.py` (through `networks_in_namespace()` in `network/network.py`) is the second namespace-delete guard, where an empty answer is permission to delete a namespace which still holds networks, and `Namespace.hard_delete()` in `namespace.py` is its hard-delete backstop. `NetworksEndpoint.get()` and `NetworksEndpoint.delete()` in `external_api/network.py` are the listing and the delete-all. `Monitor._get_stats()` in `daemons/resources/main.py` emits per-network usage events and `Job.execute()` in `daemons/network/stray_nics.py` reaps interfaces whose instance has gone, both plain iteration over whatever the listing returned. As with instances, `find_networks()` raises on both transports, since issue 5471 made `_direct_find_networks()` raise `DatabaseUnavailable` instead of answering `[]`. |
| `Node.instances` | gate, complement | The wrapper read is `get_references_from()`'s row above; these are its two consumers, and they are why the master audit calls this the accessor to look at hardest. `Scheduler._placed_instances()` in `scheduler.py` is what the affinity pass scores against, so a node whose placements read as empty scores as an empty node -- which is the observed failure the property's own docstring records, arriving by a different route than the lost update it was rewritten to fix. `restore_instances()` in `daemons/queues/startup_tasks.py` diffs this set against the instances the node believes it is running, in both directions: the missing half re-admits every instance (ground-truth writes, so idempotent), and the surplus half releases placements -- so an empty read produces a reconciliation which re-places everything and releases nothing, leaving a stale placement row behind. The `or []` in `get_references_from()` (`mariadb.py`) is what makes both of these reachable from an `OperationalError`; a `DatabaseUnavailable` raises through. |
| `Nodes()` | gate, complement, iterate | Sixteen reads, the most of anything in this table, and all of them on the base `_find()` -- `Nodes` overrides only the state prefilter, which is why the node roster is the iterator layer's real exposure. The membership map `in_service_fqdn_by_mesh_ip()` in `node.py` is the documented exception: a missing key means a node which is not in service, so an empty map says every node has left. Its two consumers pull the same arithmetic in opposite directions. `Blob.incomplete_healthy_locations` in `blob.py` drops every in-flight transfer from the pending-replica count, so a blob looks less replicated than it is and more copies are asked for; `Blob.request_replication()`'s ceiling compares `replica_count + current_transfers` against the length of the same roster, so an empty one is the give-up condition's own premise. A zero replica count has already returned earlier in the same method, so the guard only ever sees a blob with at least one copy; it compares `>=` rather than `==`, so a truncated roster gives up for the pass instead of falling through to a candidate list the same failed pass has emptied anyway. `Monitor._cluster_wide_cleanup()` in `daemons/cluster/main.py` reads the map the same way and catches `DatabaseUnavailable` around it, which is the raising shape and not this one. The roster's third consumer takes the opposite view again: the same pass feeds `replication_target_available()` (`daemons/cluster/main.py`), which answers "nowhere to go" for an empty candidate list and so suppresses replication for every blob in the pass. In practice a single pass fails all of these reads together and enqueues nothing, because `nodes_by_free_disk_descending()` (`node.py`, consumed by `Blob.request_replication()` and the same cleanup pass) is empty too; the damage case is one read truncating while another does not. The remaining gates are `get_active_node_metrics()` in `scheduler.py`, whose map is the scheduler's candidate set in `Scheduler.__init__()` -- an empty one is a `LowResourceException` for every create and a zero-capacity cluster at `/admin/resources` (`summarize_cluster_resources()`), though `len(self.metrics) == 0` forces a refresh on the next placement so it does not latch -- `get_network_node()`, consumed by `Network.ensure_mesh()` in `network/network.py`, which raises `NoNetworkNode` rather than answering, and `Monitor._unguarded_hypervisors()` in `daemons/cluster/main.py`, which intersects the active set with the reconcile's candidates and so suppresses a forced pass. `NodesEndpoint.get()` in `external_api/node.py` publishes the roster as the answer to `GET /nodes`. Only the cleanup pass itself and `BridgedVXLanNetwork._apply_delete_on_network_node()` in `network/bridged_vxlan_network.py` are plain iteration, and the second leaves a stray vxlan on every node it did not reach. |
| `overbooked_dimensions` | reads no reply | `_overbooked_nodes()` in `scheduler.py` is here because the enumeration finds it -- it is public and annotated to return a list -- but it reads nothing. It is a pure function over `limit_* - used_* - held_*` which exists so the reconcile pass and the resources summary cannot come to disagree about where a node is overbooked. Recorded so that a later sweep does not read its absence from this table as an unclassified call site. |
| `TrustedIssuers()` | gate | Three call sites, none of them on the base `_find()`: the class overrides `get_iterator()` (`trusted_issuer.py`), so the read is `get_all_trusted_issuers()`, which raises on both transports, and the handler sets `INTERNAL` before its empty reply (`DatabaseService.GetAllTrustedIssuers()` in `daemons/database/main.py`). An empty iteration is therefore not reachable from a failed read, and this entry records a polarity rather than a present defect. `issuer_claiming_url()` in `federation.py` scans the issuers to find the one claiming a token's `iss`, and it is asked from two directions. On the exchange path (`issuer_for_token()`) an empty iteration refuses the token as `UntrustedIssuer`, which is the safe direction. On the create path (`_issuer_url_taken()` in `external_api/auth.py`) the same answer means no issuer claims this URL, which admits a second record for one `iss`; the function's own docstring says that makes verification depend on listing order. A partial listing is therefore unsafe in a way an unreadable one is not, which is the constraint a paginated `GetAllTrustedIssuers` would inherit. `AuthIssuersEndpoint.get()` publishes who the cluster trusts, and `AuthLoginEndpoint.get()` is the unauthenticated login metadata endpoint, where an empty iteration tells a client the cluster offers no way to log in. |

Two things the table's shape hides are worth saying in prose. The first is that
the cleaner's unlink test is an OR over two complement sets, so the pair
`get_active_blob_uuids()` and `get_node_blob_uuids()` has to be hardened
together or not at all; a caller reading only one of them as authoritative
still has the whole defect. The second is that the five sweep labels on
`cluster_sweep_work_list_failure_streak` — `per_blob`, `per_instance`,
`per_deleted_object`, `reconcile_orphans` and `unclaimed_work_items` — all
account the *failed read* rather than the empty one, which is correct and is
also why an empty work list is indistinguishable in that gauge from a drained
queue. Only the unclaimed pass branches on emptiness at all, and it does so to
publish a zero.

A third thing the table shows is that a safety claim resting on an enumeration
of callers is only as good as the enumeration. `get_references_from()`'s
docstring says its `or []` "is only safe because every caller of this function
iterates the result", and then names four: `hard_delete()` reference cleanup,
`Blob.depends_on`, `Blob.transcoded` and `Node.instances`. The enumeration is
wrong three times over. It is short by six -- `Node.blobs`, the
`external_view()` pair on a node, and one each in `operations/agentoperation.py`,
`instance.py`, `blob.py` and `artifact.py`. It names a caller which no longer
exists: nothing in the tree cleans up references through this accessor, and
the only caller inside `mariadb.py` itself is `get_node_blob_uuids()`, which
routes around the collapse through `_get_references_from()` precisely so it can
raise. And of the three it names which do exist, two do not iterate in the
sense the claim needs -- `Blob.depends_on` feeds a complement set and
`Node.instances` is the sole record of placement -- so the collapse is
load bearing for exactly the callers the docstring offers as proof that it is
not. `Blob.transcoded` is the only one of the four the claim holds for.

The pattern to take from that is in the accessors beside it. `get_references_to()`
and `get_node_blob_uuids()` raise, and say in their docstrings what absence
would otherwise be read as; `get_registered_daemons()` and
`get_degraded_daemons()` answer `None` and say that an empty list is a positive
claim a database error must not get to make. A docstring which instead lists
the callers it trusts has to be revisited every time one is added, and nothing
fails when it is not.

The iterator rows add one more pattern worth copying and one hazard worth
naming. The pattern is `Artifact._trusted_blob_usage()` (`artifact.py`),
the only caller in the tree which defends against an iterator's empty answer
rather than against its exception: it takes the instance walk, and if the map
comes back empty it asks `get_objects_by_state()` whether any healthy instance
exists which the walk should have found, returning an uncertainty string rather
than a retention decision when it cannot tell. Every other consumer of that
same map guards the raise and not the truncation. The hazard is that the
iterators which can still produce a truncated answer on the tier are exactly
the ones serving authentication and placement -- `TrustedIssuers`,
`MappingRules`, `Namespaces` and `Nodes` all inherit the base `_find()` -- while
the complement sets with the most destructive polarity, the stray vxlan keep-set
and the floating IP keep-set, happen to sit behind overrides which raise. That
is an accident of which accessor each iterator was given, not a decision anybody
made, and it is the reverse of the order in which the two halves would be
hardened on purpose.

### A rolling upgrade now fails these calls rather than answering

Raising on `UNIMPLEMENTED` is the one behaviour change issue 5019 made,
and the window where it shows is a rolling upgrade: an `sf-database`
older than the `sf-api`, `sf-queues` or `sf-net` calling it answers
`UNIMPLEMENTED` for an RPC it does not have, and a wrapper which used
to log that and return `False`, `None`, `[]` or `0` now raises
`DatabaseCallFailed`. That is the intended direction — the sentinel was
indistinguishable from "the object is not there" (issue 3373) — but it
means the call fails loudly instead of quietly answering wrong.

Upgrading the database tier before the API and queue tiers is already
required, for other reasons, by
[database](../operator_guide/database.md) and
[upgrades](../operator_guide/upgrades.md). In the wrong order, expect:

* an API read to answer 503 rather than an empty list.
  `handle_database_unavailable()` in `external_api/base.py` already
  maps `DatabaseUnavailable` and its subclass to one, with a
  `Retry-After`, and logs `code()` when it has it, so the shape of the
  answer is not new — only how often it is given. The wrapper whose RPC
  is newest, and so the likeliest to meet an `UNIMPLEMENTED`, is
  `_grpc_list_cluster_operations_for_target()`: it still carries a
  `HasField('observational')` back-compat branch for a server which
  does not set the field. It is reached only from the database
  servicer's own dispatch table and from the CI client today, not from
  an API route — the per-object `/clusteroperations` listing goes
  through `get_cluster_operation_targets_for_object()`, which takes
  `raise_on_error` and defaults to answering `[]`;
* a daemon pass to abandon that pass and retry on the next one.
  `record_event_batch()` and `upsert_node_metrics()` are the hot ones
  and used to answer `False`. Each is called from inside a loop body
  whose `except Exception` logs and goes round again —
  `EventlogDrainer.run()` backs off and leaves the batch in the spool,
  the resources daemon's statistics loop drops the publish via
  `ignore_exception()` — so the pass is lost, not the daemon. The
  exception to know about is `sf-queues` startup:
  `startup_tasks.startup_tasks()` is called unguarded from
  `daemons/queues/main.py`, and its own `upsert_node_metrics()` would
  abort startup and let systemd restart the daemon until the database
  tier catches up. That is not new — an unreachable tier already
  raises there, from an exhausted retry budget — but `UNIMPLEMENTED`
  now joins it;
* enqueue-side coalescing to report itself unavailable rather than
  silently stopping. The two V2 coalescing RPCs keep a genuine
  mixed-version fallback and raise `exceptions.CoalescingUnavailable`,
  so the window is visible in the operation table rather than only in
  daemon logs.

The wrappers with a real fallback test `DatabaseCallFailed.code()` for
`UNIMPLEMENTED` and are unaffected, so `RestartQueueClaimsBy` is still
safe to upgrade in either order. Find them with

```bash
grep -n 'StatusCode\.UNIMPLEMENTED' shakenfist/mariadb.py
```

rather than a count here, for the reason the count above is not written
down either.

The servicer has the matching obligation. A reply whose only payload is
a `repeated` field has nowhere to say "the read failed", so
`GetObjectsByState`, `GetStatelessObjectUuids` and `GetReferencesFrom`
must not answer a failed read with an empty list: when the direct
accessor returns `None`
(an `OperationalError` — MariaDB down, connection dropped, lock wait
timeout, deadlock) they set `UNAVAILABLE` on the status, which
`_grpc_call` retries and then surfaces as `DatabaseUnavailable`. An
unexpected exception in the handler sets `INTERNAL`, which is
non-retryable and so becomes a `DatabaseCallFailed` client-side. This
matters because it is the failure mode where sf-database itself is
healthy and answering, so nothing else in the stack notices.

That narrows what `mariadb.get_instance(uuid, strict=True)` buys. Over
gRPC a failed call now raises whether or not `strict` is passed, so a
non-strict caller which was written against "never raises, answers
`None` on any failure" needs a `DatabaseUnavailable` handler like every
other caller. `strict` still does two things. It skips the object
cache, which only ever holds hits, so the answer is a fresh read rather
than one which may predate a delete. And on the direct MariaDB path --
sf-database's own servicer, and any node which talks to MariaDB itself
-- it is still the only thing that turns an `OperationalError` into
`DatabaseUnavailable` rather than a miss. The `GetInstance` servicer
passes it for exactly that reason. So pass `strict=True` whenever the
caller acts on absence (the cleaner deleting an unknown domain's disks
is the case it was written for); a caller which only displays or
iterates the answer can leave it off and still never mistake a failed
call for a missing instance.

`get_active_blob_uuids()` and `get_node_blob_uuids()` are the exceptions
to the "wrappers translate to not found" rule: they *raise*
`DatabaseUnavailable` rather than returning
`[]`, because the cleaner uses both lists as complement sets and unlinks
every blob file named in neither. They are two accessors over reads that
also have tolerant forms — `get_objects_by_state()` and
`get_references_from()` — which keep collapsing a failed read for their
iterate-only callers. Which form a call site needs is a property of the
call site, so the pair exists rather than a flag on one accessor. See the
["`or []` is a decision"](coding_rules.md) rule for how to decide which
shape a new accessor should have, and
[`PLAN-grpc-bounded-replies.md`](../plans/PLAN-grpc-bounded-replies.md)
for the reply-size work this came out of.

`get_uploads()` is the third, and it is the same defect on another
object type (issue 5425). `remove_stale_uploads_for_this_node()` unlinks
every UUID-named file in a node's upload spool whose uuid is absent from
the node-filtered list, so that list is a complement set too. Here there
is no tolerant twin: `_direct_get_uploads()` answers `None` on an
`OperationalError`, `GetUploads` turns that into `UNAVAILABLE`, and the
wrapper raises on both transports, because neither of the two callers
wants a collapsed failure. The abandoned-upload sweep only iterates its
result, but a sweep which reports a healthy pass over a queue it could
not read is the quieter half of the same defect, so it catches and logs
a skipped pass rather than being handed an empty list.

The credential readers are the other exception, and there the reason
is authentication rather than deletion. A read which decides whether a
caller authenticates must not answer "no such issuer" when what
happened is "we could not look": once that is a login refused for a
reason nothing in the response or the audit trail records, and once it
is a licence for orphan reconciliation to repair a live credential to
`deleted`, because the liveness predicates cite these reads as their
authority. So they raise instead of returning `None` or `[]`:
`get_namespace_key_by_name()` and `find_namespace_keys()` (issue
3522), the three `*_attributes` readers for keys, issuers and rules
(issue 3836), and every read of a trusted issuer or mapping rule --
by uuid, by name, by namespace and the full listings (issue 5017,
which closed the last direct accessors in the family whose gRPC twin
already raised). The REST layer answers 503 for all of them via
`handle_database_unavailable`. `get_namespace_key()`, the point read
by uuid, is the one credential read still collapsing a failure into
`None` on both backends; it is part of issue 3373's remaining sweep.

The object iterators are the widest consumer of all this, and they
propagate. `DatabaseBackedObjectIterator._find()` catches nothing:
a `DatabaseUnavailable` raised part way through `Blobs()`, `IPAMs()`
or `AgentOperations()` unwinds into the caller mid-iteration rather
than ending the loop quietly, because a read that did not happen must
not present as an iteration that found nothing. Daemon loops which
tolerate that catch it at the top of the pass, as the cluster daemon's
cleanup does; a new caller which cannot tolerate a partially consumed
iterator has to say so. The `None` failure shape does still truncate
there, which is safe only while every iterator caller iterates the
result rather than complementing it — that is recorded, with the rest
of the audit, in the plan.

The database gRPC channel uses HTTP/2 keepalive (ping every 10s, 5s
timeout) to detect stale connections before they cause failures, and a
32MiB client receive cap (raised from grpcio's 4MiB default in `#3638`,
where `GetObjectEvents` and `GetObjectsByState` replies outgrew it and
failed as `RESOURCE_EXHAUSTED`). The cap is client-side only; the server
sets no send cap, so an oversized reply is still serialised before it
fails, which is why the durable fix is bounding replies rather than
raising the cap again -- see
[`PLAN-grpc-bounded-replies.md`](../plans/PLAN-grpc-bounded-replies.md).
The database gRPC server uses a 64-thread pool to handle concurrent
requests from all daemons. The database client in `mariadb.py`
(`_grpc_call`) retries `UNAVAILABLE` and `DEADLINE_EXCEEDED` failures,
rebuilding the channel on a wedged subchannel but keeping it on a
refused connection so `round_robin` can serve the retry from a surviving
gateway. All gRPC failures are logged at ERROR level.

`get_objects_by_state()` returns `None` on non-retryable errors (distinct
from `[]` for no matches). The base object iterator, `_find()` in
`baseobject.py`, turns that `None` into an empty iteration, so a caller which
reads absence as an instruction cannot tell a failed read from an empty
one; the iterators which override `_find()` mostly raise instead, and
[Reply fields and their callers](#reply-fields-and-their-callers) records which
is which. A database outage raises `DatabaseUnavailable` out of the iterator
either way.

Object iterators read from MariaDB via `get_all_*()` functions. All
object static values now live in MariaDB.

### A handler's reply must be able to say the call failed

A servicer handler has two ways to report a failure: a gRPC status
code, or a field in the reply. It must use one of them. A handler
which catches an exception and answers an OK status with a reply that
has nowhere to say so -- an empty list, a zero count, `found=False` --
is indistinguishable from a real answer, and the client wrapper
returns it as data.

That is not a tidiness point. `CountReferencesTo` answered
`CountReply(count=0)` for every exception, both blob reapers delete a
blob whose count is zero, and so a database error on one gateway
reached every node as a genuine-looking "nothing uses this blob"
(#5181). `GetReferencesTo` is the same defect on the list: `Blob
.locations` *is* that read, and the cluster daemon marks a created
blob errored, permanently, when it has no remaining locations and
therefore no possible replication source.

The shape to copy is `GetObjectsByState`, `ListUnclaimedWorkQueueRows`
and `GetReferencesTo`: `UNAVAILABLE` for a transient MariaDB failure,
which `_grpc_call` retries and then surfaces as `DatabaseUnavailable`;
`INVALID_ARGUMENT` for a request this build cannot decode;
`INTERNAL` for an unexpected exception. The direct accessor in
`mariadb.py` has to move in the same change, because otherwise the
exception never reaches the handler -- it has already been flattened
into the sentinel on the way out.

Where the value answered is deliberately the *fail-safe* one --
`IsVsockCidInUse(in_use=True)`, `GetClusterCapacityReply(degraded=
True)` -- that is a legitimate answer and stays. The difference is
recorded per handler in `SILENT_FAILURE_ARMS` in
`shakenfist/tests/test_database_servicer_silent_failures.py`, which
derives the set of silent handlers from the source: a new one fails
the build until it is either converted or registered with its
reasoning, and a converted one fails the build until its entry is
deleted. The registry is therefore the remaining worklist for #5186.

### A status which is honest is not thereby the right one

Saying that the call failed and saying *what kind* of failure it was are
two separate obligations, and the second one decides whether the caller
ever gets a second chance. `_grpc_call` retries `UNAVAILABLE`,
`DEADLINE_EXCEEDED` and `CANCELLED`; every other code fails the call on
its first attempt. So a handler which answers `INTERNAL` for a
transient MariaDB error has opted its callers out of the retry — and out
of the `round_robin` balancing which would have asked a gateway whose
own MariaDB connection still worked.

`GetInstance` is the worked example. It reads with `strict=True`
precisely so a MariaDB error cannot present as `found=False`, and that
guarantee was intact; the status beside it was not. During a two minute
loss of the database network on a six node cluster, 423 instance reads
failed outright where five surviving gateways could have served them
(#5452). `UNAVAILABLE` is as much "not a miss" as `INTERNAL` is, so the
fix keeps the guarantee and adds the retry.

`GetNetworkFloatingGateways` is the other half of that issue, and it is
the accessor shape again:
`_direct_get_network_floating_gateways()` let SQLAlchemy's
`OperationalError` out unwrapped, so an `exceptions.DatabaseUnavailable`
arm in the handler would have been dead code. It raises
`DatabaseUnavailable` now, which also makes the direct and gRPC
deployment shapes fail identically.

`TRANSIENT_AS_INTERNAL` in
`shakenfist/tests/test_database_servicer_transient_status.py` is the
inventory, derived the same way: the set of `mariadb.py` functions which
raise `DatabaseUnavailable` is read out of that file, every handler which
calls one is found in the servicer, and a handler with no arm naming the
exception is an offender which must be converted or registered. Some
registered entries are `deliberate` — `GetClusterConfig` reports a failed
read with `read_failed` in the reply body so that raising stays the
reader's choice (#4735), and the two federation handlers use `ok=False`
for the same reason. The rest are `unconverted`, and converting one is
per-RPC work: the client wrapper starts raising `DatabaseUnavailable`
where it raised `DatabaseCallFailed`, so any caller with a fallback arm
naming the narrower exception stops seeing it.

### Reply size

A reply that outgrows the client's receive limit fails the whole call with
`RESOURCE_EXHAUSTED`, and a sweep that cannot read its work list does nothing
(#3638). Raising the client limit to 32 MiB bought time and made no reply
smaller, so the contract is that every `repeated` field a `DatabaseService` reply
can carry is accounted for, and a new one cannot be added without saying how
large it can get.

The accounting is `REPLY_FIELD_BOUNDS` in
`shakenfist/tests/test_database_reply_bounds.py`, keyed `MessageName.field_name`.
Each entry's reason begins with one of four dispositions:

| Disposition | Means |
|---|---|
| `bounded` | A request field caps the reply *and* the reply carries a more-available signal, so a caller can tell a page from the end. |
| `capped` | A request field caps the reply but nothing says more is available, so a full page is indistinguishable from an exhausted list. That is a defect, not a bound. |
| `inherent` | A schema, an enumeration, a message's own field list or the request's own repeated field fixes the size, and the reason names which. "Small in practice" does not qualify. |
| `unbounded` | Known exposure, not yet addressed; the reason names the issue (#3638). Any set whose length is a row count is `unbounded`, including one row per node. |

The registry is completed by a test, not by discipline. It walks the generated
protobuf descriptors rather than the proto text, collecting every `repeated`
non-map field reachable from a reply message, including those nested inside a
submessage, repeated or not (`OverbookedNode.dimensions`, reached through the
repeated `overbooked_nodes`, is the worked example). A field that is not registered fails the build, as does
an entry whose field no longer exists, and a negative control fails if the walk
ever stops matching anything. Adding a `repeated` reply field therefore means
adding an entry and, for anything but `inherent`, owning the exposure it
records. Most of the reply surface is `unbounded` today.

The caller table above is an inventory and not a repair list. The defect it
records which no registry tracks is issue 5471: four of the six
`_direct_find_*` accessors answer an `OperationalError` with `[]`, and
because the servicer calls the accessor the handler's `INTERNAL` arm never
sees the error, so an unreadable database reaches every client as a
successful answer of none. `SILENT_FAILURE_ARMS` does not catch it: its
completeness is derived by walking the servicer, which cannot see an
accessor swallowing one frame below a handler whose `except` arm looks
correct. `get_uploads()` was the same defect on another object type and was
fixed under issue 5425, which is why its handler now sits in
`CONVERTED_HANDLERS` rather than in the registry.
Other live silent failures, such as `get_consumed_ports_for_node`'s
partial result, are carried in `SILENT_FAILURE_ARMS` on issue 5186's
worklist. That one is registered because its own handler answers an empty
list with no status, whereas the `Find*` handlers hide behind a
correct-looking `INTERNAL` arm.

`issuer_claiming_url()` (issue 5426) is a constraint rather than a defect. A
partial issuer listing would admit a second trusted issuer for one `iss`, but
every read behind it raises today, so pagination is what would make it
reachable.

`GetObjectsByState` is the worked pagination precedent
(`protos/database.proto`, the `page_size`, `after_uuid` and `more_available`
fields). A caller passes `page_size`, the reply is ordered, and
`more_available` says whether to ask again with `after_uuid` set to the last
UUID returned. The mixed-version rule is part of the design: an `sf-database`
older than those fields ignores them, because protobuf drops fields a reader
does not know, and answers with every match in no particular order. A reply
longer than `page_size` can only have come from such a server, so
`_grpc_get_objects_by_state_page()` returns it whole with `more_available`
False rather than trimming it. Trimming an unordered list would hand the
caller a cursor that skips arbitrary rows.

`database_reply_bytes` measures what is actually sent. It is a histogram on
`sf-database` labelled by `operation` alone, with the same values as
`database_requests_total`; there is deliberately no `caller_daemon`, because
the size of a reply belongs to the result set and not to who asked. Two of its
bucket boundaries are chosen rather than geometric: 4 MiB is grpcio's default
receive cap and so the line a reply crossed before the cap was raised, and
32 MiB is the cap clients run with now, so a count above it is a call failing
today. Because it is measured on the server, it records a reply the client then
refuses to receive.

It counts replies *sent*, not calls served. grpcio serialises the reply when a
handler sets a non-OK code and returns, but not when the handler aborts or
raises, because there is then no reply. The histogram's count therefore reads
lower than `database_requests_total` by the number of aborted calls, and the
difference is not lost samples.

## Cluster Operation Tracking

Every operation schema's `model` class declares its target objects via a
`target_fields: ClassVar[dict[str, ObjectType]]` class variable. When
`enqueue_cluster_operation` (in `schema/operations/util.py`) writes the
`cluster_operations` row, it reads that declaration and writes one
`cluster_operation_targets` row per non-None target field. Callers have
no per-target bookkeeping obligation — targets are recorded automatically.

The declaration is explicit rather than inferred from the field names, and
that is deliberate: no naming convention separates a target from an
execution context. `node_uuid` appears on most operation schemas and is
never a target — it says *where* the operation runs, and `Node` does not
even inherit `DatabaseBackedObjectWithOperations`, so there is nothing for
a target row to point at. `interface_uuid` is a target on the interface
operations and context elsewhere. Discovering targets by matching `*_uuid`
would therefore record every operation as targeting the node it runs on,
which would make `has_pending_cluster_operation()` true for a node for as
long as anything at all was happening on it.

The cost of the explicit form is that the obligation moved to the schema
author, who can also forget it: the declaration is read with a silent
default, so a schema without one enqueues with no target rows at all and
every by-target reader then answers that nothing is happening to the object
(`has_pending_cluster_operation()` is False, `Network.is_okay()` lets the
maintainer run its recreate path, the per-object `/clusteroperations`
listing is empty, the CI await helpers return immediately). The enqueue
does not raise, because that would turn a reporting gap into a runtime
failure on a path which creates work; instead
`shakenfist/tests/schema/operations/test_target_fields.py` enumerates
every operation model and fails the build if one does not declare
`target_fields`, declares it without the `ClassVar` annotation (pydantic
would make it a field, and the resolved value reads as empty — the same
trap as `observational_tasks` below), names a field the model does not
have, or maps one to `NODE`, which is where an operation runs rather than
what it targets. The same test sweeps the schemas with `ast` to confirm
every `enqueue_cluster_operation()` call passes its `model_class`, which
is the other half of the same default. An empty declaration reaching the
enqueue at runtime is logged at ERROR level.

Declaring a target also puts an obligation on the *target's* class, which
is the other half of the same mechanism: every by-target reader lives on
`DatabaseBackedObjectWithOperations`, so a declared target type whose
class derives from the plain `DatabaseBackedObject` has rows written
about it that it cannot be asked about, and the first caller to ask gets
`AttributeError` rather than an answer. That is how the blob reapers'
pending-operation guard failed (issue 5182), on a path reached only for a
blob already past its grace period. `NetworkInterface` and
`AgentOperation` were the same gap without a caller to expose it (issue
5190); `AgentOperation` reaches the readers by multiple inheritance
(`BaseOperation` plus the mixin) rather than by moving `BaseOperation`
onto the mixin, because no schema declares a *cluster* operation as a
target, so every cluster operation class would gain four readers which
could only ever answer "nothing targets me".
`TargetsHaveAReaderTestCase` in the same test file fails the build for a
declared target type whose class has no reader.

Each target row also carries an `observational` flag (schema v3), derived
at enqueue time by `is_observational()` in `schema/operations/util.py`. A
model may declare `observational_tasks: ClassVar[frozenset[...]]` beside
`target_fields`; an operation is observational only if it has tasks and every
one of them is in that set, so a single mutating task makes the whole
operation mutating. Three tasks on two models are declared today:
`collect_billing_statistics` and `health_check_kvm_process` on
`node_inst_op`, and `verify_size_and_checksum` on `node_blob_op`. The
instance sweep enqueues the first two together, and every caller enqueues
the third on its own. Every other task mutates. The rationale is in the
next section.

### When is a task observational?

A task is observational if its purpose is to measure or verify its target,
and its only writes are of one of two kinds:

- **Recording what it observed.** Events, usage records and computed hashes
  are the examples. No other operation is sequenced behind these writes. A
  user can wait for one: `GET /blobs/<uuid>/checksum/<algorithm>` enqueues
  `verify_size_and_checksum` when the hash is not yet known, and returns it
  once recorded. That caller polls for the value, though, not for the
  operation, so it does not need the operation to count as pending.
- **Correcting a cached observation that reality has already falsified.**
  `health_check_kvm_process` clears an instance's `kvm_pid` only when that
  process no longer exists, and `verify_size_and_checksum` drops a replica
  location only when the file is proven missing or corrupt. In both cases
  the task reveals a change, it does not make one.

Anything that changes desired state, guest-visible state, or something a
user action or another operation depends on is mutating. That includes
creating, starting, deleting and snapshotting, routing, DHCP and NAT
changes, and replicating a blob onto a node.

When in doubt, a task is mutating. The two mistakes are not equally costly.
Marking a mutating task observational hides it from `last_cluster_operation`
and `has_pending_cluster_operation()`, which are the gates that exist to wait
for it, and that is the very bug the flag was introduced to fix. Marking an
observational task mutating costs only a stale pointer, because a sweep
briefly becomes the object's latest operation.

Two practical traps:

- The declaration must be annotated `ClassVar`. Without it pydantic turns
  the attribute into a model field, and `is_observational()` silently sees an
  empty set, so every operation of the model is stored as mutating with no
  error anywhere.
- Marking a task observational also changes what a failing task does. When
  a `node_inst_op` task raises, `NodeInstOp.dispatch_task()` marks the
  operation errored, and for a mutating operation it moves the instance to
  an error state too. For an observational operation it leaves the instance
  alone, because a failure to measure a guest says nothing about the guest.
  The question is asked of the whole operation, with `is_observational()`,
  not of the task which failed: an operation which runs a probe ahead of a
  mutating task is mutating, and a failed probe ends it before the mutating
  task runs, so the instance is errored. So a mutating task marked
  observational would also stop erroring its instance when it fails.

The classification of every task is pinned by
`shakenfist/tests/schema/operations/test_observational_tasks.py`. It holds a
table of every task of every operation model, so adding a task or a model
fails the test until someone classifies it. Update the table in the same
change that adds the task, and add the task to `observational_tasks` only if
it is observational. The criteria above say why each existing task is
classified as it is.

`DatabaseBackedObjectWithOperations` exposes four read shapes over the
history:

- **`last_cluster_operation` (property)**: returns the most recent
  non-observational target row regardless of its state. Consumed by
  `external_view()` projections, which report the latest pointer
  independent of whether it has reached a terminal state. It is no
  longer an ordering primitive: `runs_after=[obj.last_cluster_operation]`
  is a wait for the newest operation only, which is a wait for the
  older ones only if the newest was itself chained behind them. Several
  enqueue sites carry no `runs_after` at all -- the disk fetches of
  instance create, the redirected start in `node_inst_netdesc_op`,
  `instance_create` -- so an older pending operation was silently
  skipped and the two ran together (issue 4673). Use
  `pending_cluster_operation_dependencies()` instead.
- **`has_pending_cluster_operation()` (method)**: returns `True` if any
  non-observational target row's operation is in
  `{queued, preflight, executing}`, the `ACTIVE_OPERATION_STATES` set in
  `schema/operations/baseclusteroperation.py` which every reader of the
  in-flight and terminal sets shares. Consumed by `Network.is_okay()` and
  any future history-aware gate. The query
  joins `cluster_operation_targets` against `object_states`, so a later
  terminal operation cannot mask an earlier in-flight one.
  `external_view()` on instances, networks and artifacts renders this as
  `has_pending_operations`. It is false for an in-memory object, and a read
  which did not happen answers true, because every caller which acts on false
  deletes or reconciles the object. That fail-safe is a fabrication for a
  caller which only reports the answer, so the three views pass
  `raise_on_error=True` and get `DatabaseUnavailable` -- a 503 to the client --
  rather than a confident "pending" nothing can distinguish from a real
  operation (issue 5214). `latest_cluster_operation()` carries the same
  parameter for the same reason.
- **`get_cluster_operations()` (method)**: returns the target rows for the
  object, newest first by sequence number, each hydrated into its operation and
  paired with the `observational` flag stored on its row. By default the rows
  are filtered in SQL to operations which are pending, using the same join as
  `has_pending_cluster_operation()`. The two do not always agree: the listing
  is not filtered on the `observational` flag, so it includes pending
  observational operations, each reported with `observational: true`, while
  `has_pending_cluster_operation()` ignores them.
  It does not follow `depends_on` or `runs_after`, so operations on other
  objects are not included. The per-object `/clusteroperations` endpoints
  render it, and `Instance.enqueue_delete()` walks it to decide what to abort.
  It aborts everything it finds except a snapshot, whose artifact outlives the
  instance, and a delete already in flight, which is doing the work the request
  asks for -- the delete it enqueues waits for both of those instead. An image
  fetch is spared as well, because the blob it is moving is cluster wide and
  an abort destroyed the record of the transfer rather than the transfer, but
  it is not waited for: it touches none of the instance's disks. See
  [deleting an instance does not cancel its image
  fetch](../operator_guide/artifacts.md#deleting-an-instance-does-not-cancel-its-image-fetch).
- **`pending_cluster_operation_dependencies()` (method)**: the
  `runs_after` list which serialises a new operation behind everything
  already happening to the object. It is `get_cluster_operations()`
  with the observational rows dropped, projected to
  `{'op_type': ..., 'op_uuid': ...}` pointers. The instance snapshot,
  the interface hot plug and the artifact fetch route use it.
  Observational rows are dropped for the same reason the pointer
  ignores them: a background checksum or health sweep does not change
  the object, so parking user-facing work behind one would reintroduce
  the shadowing the `observational` flag removed. It raises
  `DatabaseUnavailable` on a failed read rather than returning an empty
  list, because an empty list would enqueue the work with no ordering
  at all; the REST routes which call it answer 503. An enqueue site
  whose object was minted in the same request -- `Network.new()`, the
  start in instance create -- needs none of this and passes no
  `runs_after`: nothing else can have targeted a uuid nobody has seen.

As a backstop for rows that outlive their operation, the table is bounded by
a periodic prune in the cluster daemon, alongside the existing
`delete_stale_transfers` cleanup.
The prune removes rows older than `CLUSTER_OPERATION_TARGET_RETENTION`
seconds whose operation has already reached a terminal state. In-flight
operations (`queued`/`preflight`/`executing`) are never pruned regardless
of age. Because the cluster daemon already runs cluster-wide cleanup
under `ClusterLock` election, no additional locking or master-node
gating is required.

Only these two readers ignore observational rows. The other by-target
readers deliberately see everything:

* `get_cluster_operation_targets_for_object()`, which both the per-blob
  sweep (to avoid queueing a duplicate checksum op) and
  `get_cluster_operations()` (the per-object listings) use;
* the by-target listing;
* `get_recent_terminal_op_states_for_target()`, a circuit breaker which
  wants every failure of a network operation, none of which is
  observational.

Rows normally disappear when their operation is hard-deleted (eligible for
removal `CLUSTER_OPERATION_RETENTION` seconds after it goes terminal and
removed by the
[deleted-object sweep](../operator_guide/database.md#the-deleted-object-sweep)),
so the prune is a backstop.

### An operation whose target is gone

A cluster operation can be dequeued after the object it names has stopped
existing: the operation and its target are hard deleted independently, the
operation `CLUSTER_OPERATION_RETENTION` seconds after it goes terminal and
the target `CLEANER_DELAY` seconds after it does, and an operation which
waited behind a slow dependency can be dispatched well after its target's
row has been swept away. On sfcbr a delete op ran 66 minutes after its
instance was deleted.

`from_db()` answers None for that, and only for that -- a read which did
not happen raises `DatabaseUnavailable` instead (issue 3373) -- so the
target is known to have reached a final state and been removed. A missing
target is therefore an *outcome* and not a failure, and
`BaseClusterOperation.end_for_missing_target()` is the one place which
records it. Every `dispatch_task()` calls it rather than raising:

* A task in the operation class's `tasks_satisfied_by_missing_target` has
  the end state it asked for, or has nothing left to measure. The helper
  records an audit event on the operation and returns, and `execute()`
  completes the operation as it does for any task which did not fail.
* Any other task is work which did not happen, so the operation errors --
  naming what was missing, in the same final state the reaper would
  eventually have reached.

Each class declares its own set, because the decision is about the task
and not about the type. `node_inst_op` classifies `instance_delete` plus
its observational tasks; `net_op` classifies the five teardown tasks and
none of the creates; `node_blob_op` classifies the checksum verification,
which measures a replica that no longer exists; `node_net_op` classifies
`network_destroy`, whose host state is reaped directly by the network
maintainer once the network object is gone
(`maintain._reap_stray_vxlan`). An observational task is always
satisfied, which `test_operation_missing_target.py` holds every model to.

The thing to preserve here is that both arms reach a final state inside
`dispatch_task()`. Raising above the `try` -- which is what every one of
these types did until issues 5493 and 5507 -- leaves the operation
`executing` with no outcome recorded at all, and nothing but the
stuck-row reaper's `CLUSTER_OP_STUCK_THRESHOLD` timeout ever ends it; on
sfcbr that was 31 minutes of an operation which had already decided what
it was going to do, and a traceback apiece for 471 missing networks and
one missing blob on a single node draining a 19 hour backlog. A new task
on any of these models is a decision about that model's set as well as
about its `observational_tasks`, and `test_operation_missing_target.py`
pins every set and guards the raise tree-wide.

## Cluster Operation Storage and Work Queues

Cluster operation headers and the per-node work queues both live in
MariaDB. The `cluster_operations` table stores the full operation
metadata as JSON in `metadata_json`, with `node_uuid`,
`instance_uuid`, `network_uuid` and `priority` extracted into indexed
columns for dispatch-time filtering. The `work_queue` table stores
one row per queued job with claim fields (`claimed_at`, `claimed_by`,
`attempts`) on the same row -- MariaDB row locking replaces the
old etcd two-prefix (`/sf/queue/`, `/sf/processing/`) design. Dequeue
uses `SELECT ... FOR UPDATE SKIP LOCKED` so concurrent workers
either claim distinct rows or one gets nothing.

It carries two indexes, because dequeue and the reapers ask opposite
questions. `ix_work_queue_ready` on `(queue_name, claimed_at,
scheduled_at)` serves dequeue, which always names the queues it
drains. The reaper queries name no queue at all -- the unclaimed
report deliberately asks across every queue, because a queue nobody
enumerates is exactly the one nothing is draining -- so they cannot
seek on that index's leading column. `ix_work_queue_unclaimed` on
`(claimed_at, scheduled_at)` is theirs: NULLs are indexed, so
`claimed_at IS NULL` is a seekable range for the unclaimed report and
`claimed_at <= cutoff` is one for the stuck-row reaper, and
`scheduled_at` beneath it satisfies the unclaimed query's `ORDER BY`
so its `LIMIT` stops after a page of index entries instead of after
sorting the table. Without it both queries were `ALL` plans with a
filesort: measured on MariaDB 10.11, the unclaimed query took 17.5ms
at 125k rows and 2.5-4.3 **seconds** at 654k -- once the filesort
spills to disk the cost stops being linear in the depth -- against
0.3ms seeking at either size. That pass runs every minute and is
heaviest exactly when the backlog it reports on is deep. The write
side costs roughly 7.5us per claim, because the claim `UPDATE` moves
this index's entry. `test_mariadb_work_queue_schema_live.py` pins both
plans against a real server.

Creating a cluster operation is atomic: the `CreateAndEnqueueCluster`
gRPC RPC writes the `cluster_operations` row, the `object_states`
row, and the `work_queue` row in a single MariaDB transaction.
Audit events are written directly into MariaDB via the local
spool drainer's `mariadb.record_event_batch` call.

The cluster daemon runs
`reap_stuck_cluster_operation_jobs()` from
`daemons/cluster/scheduled_tasks.py` on a one-minute schedule.
For every row whose `claimed_at` is older than
`CLUSTER_OP_STUCK_THRESHOLD` seconds, the reaper either clears the
claim so a fresh worker picks the job up or -- if `attempts`
has reached `CLUSTER_OP_MAX_ATTEMPTS` -- deletes the row and
transitions the underlying cluster operation to `STATE_ERROR`.
A second pass in the same tick sweeps the inverse shape: cluster
operations sitting in `queued` or `executing` for longer than the
same threshold with no `work_queue` row referencing them at all
(failure debris -- the enqueue writes both in one transaction, so
the shape cannot occur in normal operation). Nothing can ever
dequeue such an operation, so the pass transitions it to
`STATE_ERROR` with an audit event; the enqueue-side coalescing
dedup independently refuses to return a rowless op, so a caller's
"ensure" enqueues fresh work rather than adopting a dead op
(issue 4303). Reaper activity is exported on
`cluster_op_reaper_requeued_total`,
`cluster_op_reaper_rejected_total` and
`cluster_op_reaper_orphaned_total`, scraped from
`CLUSTER_METRICS_PORT` on the cluster daemon.

The reaper is the slow path. A worker which is still running when its
sf-queues stops -- SIGKILLed at the end of `TimeoutStopSec`, abandoned
when the worker pool's 20 second stop grace (`WORKER_STOP_GRACE` in
`daemons/daemon.py`) runs out, or lost in a crash -- leaves its
operation `executing` and its row claimed. Clearing the claim alone
does not recover it: the next worker to dequeue the row finds the
operation `executing`, skips it and resolves the row, which produces
exactly the rowless shape the orphan pass sweeps, 30 minutes later
(issue 4543). So the restarted sf-queues, in `startup_tasks`, first
looks at the claimed rows on its own node's queues (named by node
uuid): nothing else consumes those queues and it has started no
workers yet, so an operation still `executing` behind one was being
run by the process it replaces. It moves the operation back to
`queued` -- the same transition a task's `defer_with_backoff()`
makes -- so the row re-runs it from the first task once the claims are
cleared, or, if the row has been claimed `CLUSTER_OP_MAX_ATTEMPTS`
times, deletes the row and errors the operation as the reaper would.
It then does the same for the rows this node claimed on the shared
`any-*` queues, and clears those claims too. A claim on an `any-*`
queue may be another node's worker running that item right now, so
both the recovery and the reset there are narrowed to rows whose
`claimed_by` is this node's **uuid**. That can be trusted because the
`Dequeue` RPC carries the caller's identity in `worker_id` (its node
uuid, or its name if it has not resolved one), which the server
records. Before issue 4652 the server recorded its own node name, so
every claim made over gRPC looked like the database node's.

The match is on the uuid rather than the name because of what is
still written under a name. An sf-database still records its own name
for a client from before `worker_id`, and every claim made over gRPC
before the upgrade carries it too. Matched by name, the database
node's own sf-queues would take all of those claims for its own,
including live claims of its peers. No name ever equals a uuid, so
such claims are left to the reaper, as every shared-queue claim was
before.

The narrowed reset is its own RPC, `RestartQueueClaimsBy`, not a
filter field on `RestartQueue`. An sf-database from before it would
ignore an unknown field and clear every claim on the queue, which is
the defect itself. An unknown RPC answers `UNIMPLEMENTED` instead, and
the client then clears nothing and leaves the claims to the reaper.
That makes a rolling upgrade safe in either order. The server also
refuses an empty `claimed_by` rather than treating it as "everyone".

The reset of this node's own queues is deliberately not narrowed:
nothing else drains them while the node is live, so every claim on one
is this node's, whatever `claimed_by` says. (The cluster daemon drains
a node's own queues once the node is deleted, so a deleted node which
came back under the same uuid could reset a claim that drain holds.)

Re-running is only correct for an operation whose tasks converge on a
desired state. `defer_with_backoff()` makes the same `executing` to
`queued` transition, but a task defers at a point it chose; this
interruption lands wherever the SIGKILL did, which may be part way
through a libvirt attach, between writing a blob and recording it, or
after enqueuing a follow-up operation but before the operation which
enqueued it completed. So a cluster operation class declares
`RESTARTABLE`, and startup recovery errors an operation declaring
`False` and drops its item instead of re-queuing it -- which is what
the orphan pass did with every interrupted operation before this
recovery existed (issue 4656).

Three types declare `False`, each because a task creates or appends
rather than converging: `node_inst_snap_op` (the blob uuid is allocated
before the operation is enqueued, so a second `Blob.new()` on it is
refused and the handler errors the instance, the artifact and the
blob), `node_inst_net_iface_op` (the hot plug enqueues the attach, and
the attach asks libvirt for a mac address the domain already has) and
`node_inst_netdesc_op` (`instance_create` writes state `creating`,
which is not a legal transition out of `created`, and the handler reads
the failed transition as a race and deletes the instance). Everything
else converges: the artifact fetch and blob replication paths already
re-queue themselves, the image cache transcode mints a fresh blob uuid
per run and refuses a duplicate description, the agent operation
preflight and all of the network apply tasks reapply current database
state, and the instance delete is the path the cleaner already
re-enqueues. The audit is pinned by `RestartabilityAuditTestCase` in
`shakenfist/tests/test_queues_startup_recovery.py`, so a new operation
type has to make the same decision.

Recovery is best effort, one item at a time. An item it cannot recover,
for example because its operation type no longer exists, is logged and
left for the reaper. If the claims cannot be listed at all, startup
clears none of them, because clearing a claim nobody has checked
strands its operation just as before.

Each reset is best effort too. One which fails, or which an
sf-database too old for `RestartQueueClaimsBy` cannot narrow, leaves
that queue's claims to the reaper and is logged; it does not stop the
rest of startup. An operation recovery has already moved back to
`queued` on a shared queue then waits behind its claim until the
reaper clears it, which is still better than before: the next worker
would have found it executing, skipped it and stranded it.

The cluster daemon also runs two other reaping sweeps from
`daemons/cluster/scheduled_tasks.py`. `per_deleted_object_checks()`
(every minute, within `DELETED_OBJECT_SWEEP_SECONDS`) hard deletes
objects that have been in a final state (`deleted`, `complete`,
`abort`) for longer than their grace period; it holds a list of
uuids per object type, filled a page at a time with the age filter
pushed down to SQL, and takes a turn from each type in turn, each
turn being up to `DELETED_OBJECT_BATCH_SIZE` of that type's entries.
Objects are hydrated one at a time at processing time inside a
per-item exception guard.
`reconcile_orphaned_objects()` (hourly) removes "phantom"
`object_states` rows whose static-values row is gone (with an age
guard so mid-creation objects are never raced) and repairs "zombie"
static rows that have no state row by writing a state row once the
zombie has been seen on two consecutive sweeps; node and namespace
objects are excluded from zombie repair. The state written comes from
`zombie_repair_state()`, which defaults to `deleted`; `NamespaceKey`,
`TrustedIssuer` and `MappingRule` override it to return `created` when
their attributes row exists, since their authentication read path
honours them without a state row. A failed liveness read
(`DatabaseUnavailable`) writes nothing and ends the pass; the zombie
stays a candidate and is retried on the next pass, which resumes at the
zombie after the one that stopped this pass and at the object type
after the type that stopped it, so neither one row nor one type can
starve the rest. That stop is counted by
`cluster_zombie_liveness_failure_streak` rather than by the work-list
streak, which says nothing about it: the work-list read for that type
succeeded, since that is how the zombies were found. Both kinds of
orphan are otherwise invisible to every state-driven iterator.

Writing that state directly is also why zombie repair of an interface
cannot release the interface's address: the release lives in
`NetworkInterface.delete()`, which the repair does not call.
`reconcile_instance_address_reservations()` (hourly, on the elected node)
is the companion sweep which does, releasing an `instance` IPAM
reservation older than `INSTANCE_RESERVATION_MINIMUM_AGE` whose address no
attached interface on that network holds. That covers both shapes of the
residue a failed interface write leaves behind -- a committed row with no
state, and a reservation whose row never committed at all (issue 4986) --
and is described for operators under
[reservations a database outage leaves behind](../operator_guide/database.md#reservations-a-database-outage-leaves-behind).

The elected cluster node also runs
`reconcile_scheduler_capacity()` every five minutes. That cadence is
anchored to a cluster-wide last-run stamp (the
`SCHEDULED_TASK_LAST_RUN_RECONCILE_SCHEDULER_CAPACITY` key in
`cluster_config`) rather than to process start, and the elected
maintainer's own maintenance pass forces a reconcile as soon as it
sees an active hypervisor with fresh metrics and no
`scheduler_node_capacity` row, instead of waiting out the cadence.
Both exist because
the reconciler is the only thing which *creates* capacity rows, and a
node without a row is admitted against nothing at all: a
process-local five minute timer left every placement in a new
cluster's first minutes unguarded, and the first pass then recorded
the resulting over-limit usage on the row it created (issue 4087).
The check used to be a one-shot on the election path, which is why it
missed a cold cluster entirely -- election happens seconds after
start-up, before any hypervisor has published, so the pass it forced
had nothing to size. See
[the subsystem internals](subsystem_internals.md) for the predicate
it applies now.
One pass is a single
`ReconcileSchedulerCapacity` RPC which expires stale namespace
claims, re-derives per-hypervisor limits from the typed
`node_metrics` columns, recomputes usage counters from placed
instances and the decaying expected-demand signal, re-places or
displaces the unconsumed shape holds booked on any node whose capacity
row it removes (`_reconcile_replace_holds()`, in the same transaction and
before the row is deleted; see
[shape holds](subsystem_internals.md#shape-holds-and-the-held-counters)),
and rebuilds the `cluster_capacity` singleton. The pass also reports any
node it has just recomputed as committed past a limit, and corrects
nothing. The reconciler recomputes the
three capacity tables (`scheduler_node_capacity`,
`namespace_claims`, `cluster_capacity`) wholesale; the atomic
admission and release RPCs also write them incrementally, and are
the sole *drawdown* path against them, so a divergence between
what the reconciler computes and what the counters hold is drift,
healed on the next pass rather than expected steady state. The
claim CRUD RPCs are a third writer: they move capacity between
`namespace_claims` and `cluster_capacity` (a claim's limits into
`claimed_*`, its namespace's existing drawdown out of
`unclaimed_used_*` and onto the claim, and the reverse on
deletion) but consume none, so the same drift-healing property
holds. See
[subsystem internals](subsystem_internals.md#the-claim-admission-transaction).
Observability is the
`scheduler_capacity_*` gauges and counters exported on
`CLUSTER_METRICS_PORT`, plus one structured log line per pass.

### The transient-failure retry budget rides on the work item

A task which fails on something outside its own control -- an
artifact fetch whose mirror is briefly unreachable, a blob
replication whose every source timed out awaiting our transfer
connection, a vxlan interface a sibling operation is still creating
-- calls `BaseClusterOperation.defer_with_backoff()` rather than
erroring the operation out. That re-queues the operation after 15,
then 30, then 60 seconds, a ceiling of one minute forty-five, and
returns `False` once the budget is spent so the caller can run
whatever final-error handling it has. The schedule is long enough to
cover a service restart during an OS patch run and short enough that
a genuinely broken URL still surfaces an error promptly; a caller
wanting a different one passes `delays`. `artifact_fetch_op`,
`node_blob_op` and `net_op` all use it.

The retry counter lives in the work-item payload rather than on the
operation. `cluster_operations` rows are insert-only -- the contract
stated on `_get_cluster_operations_table`, and the same reason the
structured failure record needs a `cluster_operation_errors` table
of its own -- so the count cannot be a column there. `defer()`
instead writes `defer_count = current_defer_count + 1` into the work
item it enqueues, and each dispatcher reads it back onto
`op.current_defer_count` before executing, so the depth survives
both re-enqueues and a worker restart with no schema change. The
dependency-wait back-off derives its own depth from the same field
(see [the exponential back-off
map](network_dispatcher.md#exponential-back-off-map)), and the
enqueue-side coalescing dedup refuses to adopt an operation whose
row is still waiting out a delay it asked for, below.

A retry is visible to anything watching the operation's events,
which is why the CI suite needed no change to tolerate one: each
defer records a `status` event, and `_await_objects_ready()` in
`shakenfist/deploy/shakenfist_ci/base.py` renews its
`OBJECTS_READY_PROGRESS_TIMEOUT` window on any `audit`, `mutate` or
`status` event. So retries do not trip the no-progress timer, but
they are not free either: the same wait has an absolute
`OBJECTS_READY_CEILING` which no amount of progress renews.

## Batched, Priority-Aware Dequeue

`sf-net` and the `sf-queues` worker pool both call a single
`mariadb.dequeue_work_items(queue_names, limit)` primitive. The
caller passes the queue names in priority order (index 0 = top
priority); MariaDB honours that order via
`ORDER BY FIELD(queue_name, ...), scheduled_at` so one SELECT
returns the most important eligible work first across an arbitrary
number of queues. The previous one-RPC-per-queue polling loop is
replaced by one RPC per iteration regardless of how many priority
lanes the worker drains.

The lanes, from `PRIORITY` in
`shakenfist/schema/operations/baseclusteroperation.py`, highest first:
`user_waiting` (a user is blocked on the result, so latency matters
most), `user_facing` (ordinary user-initiated work), `background`
(maintenance nobody is waiting for), and `user_facing_high_io` /
`background_high_io`, which carry the same meaning for disk-heavy work.
A worker skips the `high_io` lanes while its node's disk is more than
about 80% busy (see `shakenfist/daemons/daemon.py`), so that work waits
rather than piling onto a saturated disk. Each lane exists both per node
and globally.

Lower-priority rows only spill in when the higher-priority queues
yield fewer rows than `limit`, so sustained heavy load on
`user_facing` can still crowd `background` out -- explicit fairness
(bounded staleness or reserved-slot) is intentionally deferred to a
follow-up step. Worker crash recovery is unchanged: any claimed-
but-not-yet-executed rows that the worker doesn't run are picked up
by the stuck-row reaper described above.

To see what that costs an operation in practice, `tools/queue-wait-report.py`
reports the queue-wait distribution by queue class, priority lane and
operation type, and `tools/operation-timeline.py` splits one operation's
wait into the initial queue sit, the deferral the dispatcher asked for
and the sit after each redelivery -- which is what distinguishes a lane
that is genuinely backed up from one whose operations are waiting on a
dependency. Both are documented, with their caveats, under
[networking observability](../operator_guide/networking/overview.md),
where they sit next to the other queue tooling. Their parsers are
checked against the emitter by
`shakenfist/tests/tools/test_queue_tooling_round_trip.py`, which has a real
`NetOp` emit each event through the real event echo and the real JSON
formatter, so renaming a field in `execution_duration_extra()` or
`defer()` fails the suite rather than quietly emptying a report.

## Coalescible Operations

Some operation tasks are idempotent reconciliation work whose effect
depends only on current DB state, not on the count of pending ops
asking for it. The canonical example is
`network_apply_update_dnsmasq`: six instance starts on the same
network each enqueue one, but the resulting dnsmasq config covers
every lease no matter whether the worker ran it once or six times.

Op classes that have such tasks declare them on the class:

```python
class NetOp(BaseClusterOperation):
    coalescible_tasks = schema.COALESCIBLE_TASKS
    coalescible_key_columns = ('network_uuid', 'node_uuid')
```

`coalescible_key_columns` names a *tuple* of indexed columns on
`cluster_operations`, not a single one: a sibling has to match every
column before it counts as the same work, so the key can be narrower
than "the same network" without any query rewriting. A column with
no value on the operation binds `IS NULL` rather than being dropped
from the comparison -- that distinction matters here. `NetOp`'s two
cluster-wide tasks (`network_apply_update_dnsmasq`,
`network_apply_create_network_node`) carry `node_uuid = None`, so
they fold only each other; `network_ensure_mesh`, enqueued per
participating hypervisor, carries its own node's uuid and folds only
that node's own siblings. Both are strictly narrower than the
network-alone key this replaced, which is the property the whole
widening rests on. `None` is bound as `IS NULL` rather than
refused: refusing a `None` key value would have silently switched off
the only coalescing the cluster does the moment the key grew a second
column.

The fold runs at two layers, both controlled by this metadata:

* **Enqueue-side dedup**
  (`mariadb.find_existing_coalescible_op`): `create_and_enqueue`
  in the schema module checks for an existing pending single-task
  coalescible op matching every key column before inserting a new
  row. If found, the new caller's `op_uuid` is the existing op's
  `op_uuid`. All `raise_for_error` waiters then block on the same op
  and the worker runs it once.

* **Worker-side fold**
  (`mariadb.fold_coalescible_siblings`): inside
  `BaseClusterOperation.execute`, the survivor atomically moves
  every other pending coalescible op matching the same key from
  `queued` to `executing` in one SQL statement, with the state
  message `coalesced into <survivor uuid>`. Only once every one of
  the survivor's own tasks has succeeded does it move those siblings
  on to `complete`. A `'coalesced sibling ops'` event on the survivor
  records the folded uuids.

The order matters. A sibling is often an operation something else
waits on: an instance create names the per-node `network_ensure_mesh`
in `depends_on`, and an API caller blocks in `raise_for_error()`.
Until #4638 the fold set siblings `complete` before the survivor had
run anything, so those waiters were released as soon as the survivor
*started*, and went ahead even if it then failed or deferred. Now a
sibling reads as in progress until the work is actually done.

On every other survivor outcome -- an error, a defer back to
`queued`, an exception escaping `execute()`, an abort, or a crash --
the siblings are simply left `executing`. Nothing is propagated and
nothing has to be undone. The fold never touches `work_queue`, so
each sibling still has its own row, and when that row is dequeued the
`sf-net` dispatcher runs the sibling itself: it skips only terminal
states, and a transition to `executing` from `executing` is a no-op.
A sibling's final state is therefore always its own real outcome,
and a dependent aborts on its error exactly as it would on any other
dependency's. The same holds if completing a sibling fails (the
database is unavailable, say): the failure is logged rather than
raised, so the survivor's work item still resolves, and the sibling
runs itself.

Two things have to stay true for that to work, and the
`PARTITIONED-WORKER SAFETY INVARIANT` comment in
`shakenfist/daemons/network/workitem.py` states both. `sf-net` must
keep running an operation it dequeues in `executing`, and every
foldable operation must be drained by `sf-net` and never by
`sf-queues`, which drops anything it dequeues that is not `queued` --
a folded sibling which reached it would be stranded until the orphan
reaper errored it. The two guards described below are what keep
foldable work off `sf-queues`.

The enqueue-side dedup is the cheaper of the two -- the row never
gets inserted -- but the worker-side fold is the safety net for the
race where two concurrent callers both lose the lookup.

### The enqueue-side dedup will not adopt a slower lane

Reuse is one-sided. `create_and_enqueue` passes
`find_existing_coalescible_op` the list of priorities it is willing
to adopt, which is every `PRIORITY` at least as urgent as its own.
Adopting a *more* urgent pending op costs the caller nothing: the
work runs sooner than it asked for. Adopting a less urgent one means
adopting its queue -- the name is `{target}-{family}-{priority}` --
so the caller sitting in `raise_for_error()`, and any `runs_after`
dependency hanging off the returned op, wait out the slower lane's
queue-sit tail instead of their own.

That overlap is not hypothetical for either coalescible task with
more than one enqueue site. `Network.ensure_mesh` enqueues
`network_ensure_mesh` at `user_facing` while the network maintainer
enqueues the same task, for the same network and node, at
`background` -- and it does so precisely when `is_mesh_okay()`
reports drift, which is the state a network is in immediately after
an instance starts elsewhere on it. `create_on_network_node` and the
maintainer straddle `user_facing`/`background` for
`network_apply_create_network_node` in the same way, and have done
since before the mesh task became coalescible.

The worker-side fold needs no equivalent rule. It runs at dispatch,
on an operation which has already been dequeued, so a survivor at any
priority is about to do the work immediately; the queue a folded
sibling was sitting on no longer matters.

### The enqueue-side dedup will not adopt an op which is backing off

Nor will it adopt a queued op whose `work_queue` row is scheduled
more than `COALESCIBLE_ADOPT_SCHEDULE_MARGIN_SECONDS` into the
future. A queued op with a row due later than that is backing off
after a defer: it is still live, so the orphan guard above does not
exclude it, but adopting it hands the caller the 15, 30 or 60 second
delay the defer asked for, and the spent `defer_count` with it, when
a fresh op would have run at once (#4643). The margin is the
dispatcher's idle poll, `IDLE_POLL_MAX_SECONDS`, because a row due
within it runs no later than a fresh row would. Nothing is lost
either way: if the lookup declines, a new op is inserted, and the
worker-side fold catches the duplicate once both are dequeued. The
orphan reaper passes no bound, because a row scheduled for later is
still a row.

### Both guards are key-aware *and* family-aware

`cluster_operations` has no queue column, so the key is the only
thing either primitive's SQL can use to confine a fold to the
operations one dispatcher process actually drains. But naming
`node_uuid` in the key is necessary, not sufficient: which
dispatcher drains a per-node operation also depends on the *queue
family* the enqueue chose, because `enqueue_cluster_operation`
builds the queue name as `{target}-{family}-{priority}`. A node
target only reaches `sf-net`'s per-node `{node}-network-*` queue
when the caller also passes `family='network'`; the default
`clusteroperation` family routes the same target to `sf-queues`
instead, which fills spare worker slots from a single unpartitioned
dequeue call and has no per-target routing at all. `sf-net`, by
contrast, hashes every operation for a given target to one worker
thread (`_routing_key` in `shakenfist/daemons/network/workitem.py`),
so a fold there never claims an operation another thread is running,
and a survivor never completes one. That guarantee is the
load-bearing part of the safety argument for a per-node fold, and it
does not extend to `sf-queues` -- see the
`PARTITIONED-WORKER SAFETY INVARIANT` comment at the top of
`Job.__init__` in that file for the argument in full, including why
`NodeNetOp.network_apply_create_hypervisor` (whose model already
carries both columns) stays out of `COALESCIBLE_TASKS`.

Both guards therefore test the family as well as the key:

* The enqueue-time guard (`InvalidCoalescibleEnqueue` in
  `shakenfist/schema/operations/net_op.py`) refuses a coalescible
  task enqueued to a non-`networknode` target unless `node_uuid` is
  in `coalescible_key_columns`, the operation's derived `node_uuid`
  is set, *and* the enqueue is on the `network` family.
* The fold-time guard (`BaseClusterOperation.execute`) admits a
  per-node queue on the same condition, read off the queue name's
  `{target}-{family}-` prefix, and records the outcome
  `key_cannot_distinguish_queue` when it refuses. That name replaces
  `not_cluster_wide`; `tools/queue-wait-report.py` still maps the old
  name out of retained log history rather than dropping it, since it
  was the recorded outcome for every build before the key became
  multi-column.

Two further outcomes exist so that a fold which did not happen is
never reported as one which happened and matched nothing -- the
reading that let #3878 sit undetected for three months:

* `key_column_missing`: a key column which is not an attribute of the
  operation class at all. That is a mis-declaration, and it is a
  different thing from a column which is present and `None`. `None`
  binds `IS NULL`, which is how a cluster-wide NetOp folds only the
  other cluster-wide operations on its network. A column the class
  does not have is NULL on every row too, so binding `IS NULL` for it
  would quietly degenerate the key to whichever columns did resolve --
  for a NetOp, back to the network alone, which is the cross-node fold
  this design exists to prevent. The fold therefore tests `hasattr`
  and skips, rather than reading the value with a default.
* `coalescing_unavailable`: the database service answered
  `UNIMPLEMENTED`, meaning a rolling upgrade against an `sf-database`
  predating the RPC the client called -- `FoldCoalescibleSiblings` for
  the fold, `FindExistingCoalescibleOpV2` for the dedup. The wrappers
  raise `exceptions.CoalescingUnavailable` for this rather than the
  "nothing matched" they return on a query which ran and found no
  sibling, so an operator can watch the upgrade window open and close
  in the same table as everything else instead of grepping daemon
  logs. Every other failed call raises too, as
  `exceptions.DatabaseCallFailed`, so no failure of any kind reads as
  "no sibling is queued".

### The V2 gRPC methods

`ClaimCoalescibleSiblingsV2` and `FindExistingCoalescibleOpV2` take a
`repeated CoalescibleKeyPair keys`. They carry the suffix because they
replaced a single-column pair (`ClaimCoalescibleSiblings`,
`FindExistingCoalescibleOp`, with a scalar `target_column` and
`target_uuid`) as new RPC names rather than a new field on the
existing messages. A repeated field would be wire-compatible but
unsafe across a rolling upgrade: an old `sf-database` would silently
ignore the extra columns and fold on the network alone, which is
exactly the cross-node corruption the wider key exists to prevent. An
old server answers a V2 call with `UNIMPLEMENTED`, and the client
treats that as "coalescing unavailable" and skips the fold -- a loud,
temporary loss of an optimisation instead of a quiet correctness
failure. "Loud" means the `coalescing_unavailable` outcome above, not
merely a log line. The single-column pair was removed in #4639: no
release ever carried it (every tagged release predates `NetOp`), so
no client can still send it, and its handlers accepted any task name
with a single key column, which is the cross-node fold the V2 names
exist to refuse. There is nothing for a client to fall back to, and
`shakenfist/tests/test_mariadb_coalescing.py` checks that stays so.

`FindExistingCoalescibleOpV2` additionally carries `repeated string
priorities`, the priority filter described above. Unlike a key
column, an old V2 server ignoring that field is only a lost
optimisation -- it deduplicates the way the code did before the
field existed -- so it travels as a field rather than needing a V3.

`FoldCoalescibleSiblings` takes the same request and returns the same
reply as `ClaimCoalescibleSiblingsV2`, and runs the same statement,
but moves the siblings to `executing` rather than `complete`. It is a
new RPC rather than a flag on the request for the same reason the V2
pair is: an old server would ignore the flag and complete the
siblings up front. A client which gets `UNIMPLEMENTED` from it skips
the fold and never falls back to `ClaimCoalescibleSiblingsV2`, which
would bring back exactly the premature completion it replaces.
`ClaimCoalescibleSiblingsV2` keeps its old behaviour for clients
which predate the fold and has no caller in this tree. No release
carried it either, so it can be retired the way the single-column
pair was.

## Batched hard deletes

The deleted-object sweep hard deletes most object types through the
`HardDeleteObjects` RPC, which deletes up to 1000 objects of one type in a
single transaction. A call is either guarded, naming the states and the age
an object must still have, with the check made in the same transaction as
the delete, or unconditional, for a caller which has already decided (this
is what `DatabaseBackedObject.hard_delete()` sends for one object). The
rows a type loses are declared in one place, `HARD_DELETE_BATCH_FUNCTIONS`
in `mariadb.py`, which lists the public delete functions run for the type
before `delete_state`, `delete_object_metadata` and `delete_object_events`;
`HARD_DELETE_STATEMENTS` maps each name to its many-object statement and to
a call of the public function. Instances, namespaces and namespace claims
are absent because their hard delete does more than delete rows. Node is
absent because its hard delete deletes nothing at all, which is also why
the deleted-object sweep skips the type
(`DELETED_OBJECT_SWEEP_EXCLUDED_TYPES`). An
`sf-database` which predates the RPC makes `hard_delete_objects()` raise
`HardDeleteBatchUnavailable`, and callers fall back to
`hard_delete_objects_per_call()`, the same deletes as separate commits. The
client remembers that answer for `HARD_DELETE_BATCH_RECHECK_SECONDS` (five
minutes) and raises without asking again until then, so a rolling upgrade
does not cost every hard delete a refused round trip and a warning.
`shakenfist/tests/test_hard_delete_batch_parity.py` checks the mapping
against each class's own deletes, so its `EXPECTED_DELETES` literal must
change whenever the mapping does.
