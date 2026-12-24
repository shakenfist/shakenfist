# Database Architecture

Shaken Fist uses MariaDB as its sole data store. This page describes the
bring-your-own MariaDB setup workflow, the compatibility requirements, the
configuration keys that control how cluster nodes reach the database tier,
the administrative commands, the table inventory, and the schema system.

## Bring-your-own MariaDB setup

Shaken Fist does not bundle or install MariaDB. The operator provisions the
database server before deploying the cluster.

That is a stronger position than "we install it for you with a flag to turn
it off", and it was chosen over two softer ones. Delegating the install to a
well-maintained community Ansible role would have moved the problem sideways
rather than solved it: operators would still inherit a Shaken Fist opinion
about how MariaDB is deployed, and the role would still have had to decide
between Galera, primary-replica and single-node on their behalf. A
provisioning checklist and a SQL snippet the operator applies is less code
than any role adoption, and it lets whatever MariaDB practice they already
have apply unmodified.

`sf-database` is a **tier of equal, stateless instances**, not a leader with
standbys. Electing one, as the earlier framing had it, would have introduced
a leader concept the daemon does not need and a client redirect that adds a
hop and a failure mode; the only state that would have justified election was
schema migration at startup, and that moved out to an operator-run
`sf-ctl ensure-mariadb-schema`. Clients reach the tier through gRPC's own
client-side round-robin over `MARIADB_GATEWAY_HOSTS` rather than through an
L4 load balancer or a VIP, which would be one more moving part for the
operator to run and misconfigure. Both rejected shapes also compose badly
with the mTLS direction: a TLS-terminating front and client-certificate
authentication fight each other, where client-side balancing over mTLS
channels does not.

### Provisioning checklist

1. **Provision a MariaDB server.** Any host reachable from every SF node
   works — it need not be an SF node itself. The server must meet the
   [compatibility requirements](#mariadb-compatibility-requirements) below
   (MariaDB 10.11.0+, InnoDB, utf8mb4).

2. **Apply the bootstrap snippet.** The repository ships
   `tools/bootstrap-mariadb.sql`, which creates the `shakenfist` database,
   the `shakenfist` user, and the required grants. Replace
   `__REPLACE_ME__` with the password you want:

    ```bash
    sed 's/__REPLACE_ME__/your-password/' tools/bootstrap-mariadb.sql | mysql -u root
    ```

    The snippet is idempotent and safe to re-run.

3. **(Optional) install the recommended tuning.** `examples/mariadb-tuning.cnf`
   ships a set of starting-point InnoDB and connection-pool settings tuned for
   a small-to-medium SF cluster. Copy it and restart MariaDB:

    ```bash
    sudo cp examples/mariadb-tuning.cnf /etc/mysql/mariadb.conf.d/
    sudo systemctl restart mariadb
    ```

    The values are starting points, not prescriptions — adjust them to match
    your hardware and workload.

4. **Deploy Shaken Fist.** Set the `mariadb_host`, `mariadb_port`,
   `mariadb_user`, `mariadb_password` and `mariadb_database` variables in your
   deployment's `group_vars/all.yml` to match what you provisioned, then run
   the deploy playbook (see [Installation](installation.md)). Only
   database-tier nodes render these values into `/etc/sf/config`.

5. **Schema initialisation.** The example playbooks run
   `sf-ctl ensure-mariadb-schema` themselves (once, delegated to a
   database-tier node) before any node registers, so no manual step is
   needed on first deploy. You can also run it manually at any time from a
   node that has `MARIADB_HOST` configured (see
   [Administrative Commands](#administrative-commands)).

### Single-box example

For a single-machine deployment, the complete workflow is:

```bash
sudo apt install mariadb-server
sed 's/__REPLACE_ME__/mypassword/' tools/bootstrap-mariadb.sql | sudo mysql -u root
sudo cp examples/mariadb-tuning.cnf /etc/mysql/mariadb.conf.d/   # optional
sudo systemctl restart mariadb
ansible-playbook -i examples/single-node/inventory.yaml examples/single-node/site.yml
```

(having first set the `mariadb_*` variables in
`examples/single-node/group_vars/all.yml` to match — see
[Installation](installation.md)).

## MariaDB compatibility requirements

Before `sf-database` starts, and before `sf-ctl ensure-mariadb-schema` applies
any schema work, the server is checked against these requirements:

- **MariaDB, not MySQL.** The `VERSION()` string must contain `MariaDB`.
  Shaken Fist uses MariaDB-specific column types (such as `INET4`) that are
  not available in MySQL.
- **Version 10.11.0 or later.** The `ipam_reservations` table uses the
  `INET4` column type, which only exists from MariaDB 10.10, and 10.11
  is the oldest in-support LTS above that. It ships with Debian 12 and
  Ubuntu 24.04, and is the version the cluster functional CI suite
  exercises. Debian 13 ships 11.8.
- **Default storage engine: InnoDB.** Shaken Fist relies on row-level
  locking and transactional semantics provided by InnoDB.
- **Default character set: utf8mb4.** Required for full Unicode support,
  including supplementary characters.
- **Default collation: any `utf8mb4_*` collation.** The exact collation
  within the `utf8mb4` family is not mandated.

`sf-ctl ensure-mariadb-schema` runs these checks before touching any schema
objects and refuses to proceed if the server does not meet them, printing a
multi-line error that lists every failing check. The same checks run at
`sf-database` startup; the daemon refuses to start on an incompatible server.

After an SF version bump that includes schema changes, you must run
`sf-ctl ensure-mariadb-schema` **before** starting `sf-database`. If you
skip this step, the daemon will refuse to start with a schema-version
mismatch error that names the command to run.

The unit is `Restart=on-failure`, so systemd keeps restarting a
`sf-database` which is refusing to start. Each refusal reports its reason
to systemd before it exits, so you do not have to read the journal to find
out which refusal it is:

```
$ systemctl status sf-database
...
   Status: "schema out of date; run sf-ctl ensure-mariadb-schema"
```

The other two refusals report `MariaDB is not configured; set
MARIADB_HOST` and `MariaDB server is incompatible with this release`. The
full detail -- every mismatched table, or every failing compatibility
check -- is only in the journal (`journalctl -u sf-database`), because a
systemd status line is a single line.

## Why MariaDB and what it stores

MariaDB is the sole data store for Shaken Fist. All object state, IPAM
reservations, cluster operations, work queues, locks, metrics, and cluster
configuration live there. The single-store shape gives the system efficient
indexed queries by object type and state value, atomic IP-address reservation
via database uniqueness constraints, and transactional operation enqueue (the
cluster-operation header, the state row, and the queue row are written
atomically in a single transaction).

Only the database service daemon (`sf-database`) has direct access to MariaDB.
All other daemons reach MariaDB through `sf-database`'s gRPC interface. This
keeps connection management in one place, gives consistent Prometheus metrics
for every database operation, and makes the tier independently scalable. The
`shakenfist.mariadb` module dispatches automatically: `sf-database` and
`sf-ctl` use direct SQLAlchemy access when `MARIADB_HOST` is set, and every
other process goes over gRPC to the `sf-database` tier listed in
`MARIADB_GATEWAY_HOSTS`. The dispatch is per-process, not per-node, because
`MARIADB_HOST` lives in `/etc/sf/config` — the shared systemd
`EnvironmentFile` for every daemon on the node — so on a database-tier node
all of them can see it and only those two may act on it.

There is one exception, and it is worth knowing about when reading the tier's
connection counts. Cluster configuration is bootstrapped by
`config.load_cluster_config()`, which runs at import time — before a process
has established its identity — and so reads the `cluster_config` table
directly whenever `MARIADB_HOST` is visible, whatever the process. On a
database-tier node every daemon therefore makes one direct MariaDB connection
as it starts. It is a single short-lived read per daemon start, it does not
appear in `database_requests_total`, and nothing after startup uses that path.

The driver layer uses the `mariadb://` SQLAlchemy dialect so MariaDB-specific
column types such as `INET4` (4-byte IPv4 storage with native comparison and
indexing) are available. The underlying client library (`mysqlclient`)
remains the same because MariaDB maintains MySQL protocol compatibility.

### SQL Filter Pushdown

Object iteration uses a single indexed SQL query per call rather than materialising all rows and filtering in Python.

The filter criteria shape is `ObjectFilterCriteria` in
[`shakenfist/schema/object_filter.py`](https://github.com/shakenfist/shakenfist/blob/develop/shakenfist/schema/object_filter.py):

```python
from shakenfist.schema.object_filter import ObjectFilterCriteria

criteria = ObjectFilterCriteria(
    states=['created'],          # None means no state filter; [] is a no-op at the SQL layer
    namespace='tenant-a',        # None means no namespace filter
    name=None,                   # None means no name filter
    network_uuid=None,           # FK filter — see NetworkInterface special case below
    instance_uuid=None,          # FK filter — see NetworkInterface special case below
)
```

`None` on any field is "do not filter on this field". An empty list on `states` behaves the same as `None` at
the MariaDB layer, but callers may pass `[]` to express "no matching states" explicitly for future use.

**The `find_*` primitives.**
Four public functions in `shakenfist.mariadb` follow the naming convention `find_<type>`:
`find_artifacts`, `find_instances`, `find_networks`, and `find_network_interfaces`. Each one JOINs the
per-type static-values table to `object_states` on `uuid` and `object_type`, then applies whichever of the
three optional WHERE clauses the criteria specifies. The JOIN is always covered by the composite index
`idx_object_states_type_state` on `(object_type, state_value)`. The per-type `name` and `namespace` columns
each have their own single-column index on the type table.

**When to use which entry point.**

Name lookups from REST handlers should call the per-type `from_db_by_ref(name, namespace=ns)` class method
(e.g. `Artifact.from_db_by_ref(ref, namespace=ns)`). The override pushes
the name equality predicate to SQL.

Each override is one call: it hands `DatabaseBackedObject._from_db_by_ref_pushdown` its type's `find_*` and a
callback which turns one returned row into an object of that type, which is the only thing the three
implementations differ in. The rest — the guard against a null ref, the UUID short-circuit, the namespace
collapse where `'system'` and `None` both mean "every namespace", and `MultipleObjects` on an ambiguous
name — lives in that one body. A fourth type supplies the two callbacks and does not restate it: a copy
which loses the collapse narrows an administrative lookup to the objects literally owned by `system` and
answers a plausible wrong object rather than raising, which is silent (issue 4948).

Bulk iteration scoped by state and/or namespace should use the iterator constructor directly:
`Artifacts(namespace=ns, prefilter='active')`, `Instances(namespace=ns)`, `Networks(namespace=ns)`.
The iterator's `_find` override builds an `ObjectFilterCriteria` from the constructor arguments and delegates
to the appropriate `find_*` primitive, so both state and namespace reach SQL without a second round-trip.

Arbitrary-predicate filtering — logic that has no simple SQL equivalent, such as
`namespace_or_shared_filter` which must JOIN the `artifact_attributes` table to check the `shared` flag —
should pass a callable to the `filters=` argument of the iterator, or call `.filter([predicate])` on the
class. These predicates execute in Python after the indexed SQL scan returns its rows.

**A criteria field a table cannot serve is refused.**
Every scalar field on `ObjectFilterCriteria` is a column on some per-type table and not on others:
`network_interfaces` has no `namespace` or `name` column, and `artifacts` has no `network_uuid`. Setting a
field the target table has no column for raises `exceptions.UnservableFilterCriteria`, in the `find_*`
helper and again in the query builder, rather than dropping the field. Dropping it answered a narrower
query with more rows than it asked for — a namespace-scoped interface query with every namespace's
interfaces — which is how a scoping mistake becomes a disclosure (issue 4947). The check is derived from
the table's own columns, so there is no second list of honoured fields to keep in step.

The same holds on the way through. The query builder applies every criteria field which is set by iterating
the model, the gRPC client and the `Find*` servicers carry every field by iterating the wire message, and a
test holds the wire message and the model to the same field set, so a field cannot be dropped at any of
those three places either. The database service answers a refused filter with `INVALID_ARGUMENT`, and the
REST API answers one with a 400 rather than a 500 or a 503: it is a caller bug, and no retry fixes it.

Only `states` is servable for every filterable type, because it is read from `object_states` rather than
from the per-type table. The two FK filter fields `network_uuid` and `instance_uuid` are servable for
`network_interfaces`, and they are how `Network.networkinterfaces` and `Instance.interfaces` resolve their
per-parent NI list (those properties return hydrated `NetworkInterface` objects rather than the cached UUID
list that used to live on the attribute table).

Adding a namespace to this type is deferred until a caller needs one, and no production call site filters
interfaces by namespace today — the dnsmasq DHCP path reaches an interface through its owning network, not
through a namespace-scoped query. When such a caller appears there are two ways to land it. A JOIN through
`networks.namespace` or `instances.namespace` needs no schema change and cannot drift, because the owning
object stays the single source of the answer; a `namespace` column on `network_interfaces` would read the
same way as the other three types and index as cheaply, but it denormalises an answer the owner already
holds and goes stale if a network is ever reassigned. The JOIN is the safer default. Either lands as a
one-line change: the criteria shape already carries the field, so enabling it is a matter of giving the
table the column (or the query the JOIN), after which the refusal above stops firing for it by
construction.

**Example.**

```python
from shakenfist import mariadb
from shakenfist.schema.object_filter import ObjectFilterCriteria

criteria = ObjectFilterCriteria(states=['created'], namespace='tenant-a')
for a in mariadb.find_artifacts(criteria):
    ...
```

**`namespace='system'` means no namespace clause, not `WHERE namespace = 'system'`.**
Both `from_db_by_ref` and the iterator collapse a namespace of `'system'` or `None` to "do not filter on
namespace", which is what `baseobject.namespace_filter` has always meant: the system namespace sees every
other namespace's objects. Pushing the literal string into the WHERE clause would silently narrow an
administrative lookup to the handful of objects actually owned by `system`. The collapse lives once in
`DatabaseBackedObject._from_db_by_ref_pushdown`, which all three `from_db_by_ref` overrides delegate to (see above);
`DatabaseBackedObjectIterator.get_iterator` carries its own copy for the `namespace=` kwarg.

**Why a criteria object rather than translating the predicates.**
The predicates these calls replaced are `functools.partial` objects — `partial(state_filter, states)`,
`partial(namespace_filter, ns)` — and the alternative design kept the predicate signatures and detected the
known ones at the `filter()` entry point, rewriting them to SQL. That was rejected: recognising a predicate
means reading `partial.func` and `partial.args`, which turns a refactor of a filter helper, or a caller
wrapping one in a lambda, into a silent fall back to the Python scan with no error anywhere. A caller that
asks for SQL in the type system either gets it or fails to compile. The predicate API survives as the
documented fallback for genuinely custom callables, which is the `filters=` argument above.

**Why there is one `find_*` per type rather than one generic `FindObjects`.**
The criteria are shared but the replies are not: each one carries that type's static-data message
(`ArtifactStaticData`, `InstanceStaticData` and so on), so a single RPC would need a union reply and a
cast at every call site. The split matches the `GetArtifact` / `GetInstance` / `GetNetwork` RPCs beside it.
The cost is that a new filterable type is four edits — proto, direct helper, gRPC handler and public
wrapper — rather than one.

**A failed find logs its criteria in full.**
`_direct_find_*` logs `states`, `namespace` and `name` with the exception, unlike the older
`_direct_get_all_*` helpers, so a failing query can be reproduced from the log without replaying traffic.
That is a deliberate choice about what may appear in a log: namespaces and object names are
administrator-visible identifiers in this codebase rather than tenant data, so none of the three fields is
sensitive. A criteria field that ever carries tenant content would have to change this.

## MARIADB_HOST vs MARIADB_GATEWAY_HOSTS

These two config keys are orthogonal and serve different purposes. Understanding
the distinction helps when troubleshooting or planning a deployment.

**`MARIADB_HOST`** is set only on nodes that have *direct* access to the MariaDB
server. In practice this means nodes running `sf-database`, and any node where
an operator runs `sf-ctl ensure-mariadb-schema`. It lets `sf-database` and
`sf-ctl` bypass the gRPC layer and talk to MariaDB directly using SQLAlchemy;
no other process does so for its ongoing work, even when it can see the key —
the sole exception being the import-time cluster-config bootstrap described
above. Ordinary cluster nodes
(running `sf-api`, `sf-queues`, etc.) do **not** have `MARIADB_HOST` set and
should never need it.

**`MARIADB_GATEWAY_HOSTS`** is set on every cluster node. It is the list of
`sf-database` gRPC endpoints that non-database daemons connect to. For a
single-replica deployment this list has one entry; for higher availability,
list multiple `sf-database` endpoints and the gRPC client library round-robins
requests across them.

A node running `sf-database` has **both** keys set: `MARIADB_HOST` for its own
direct MariaDB access, and `MARIADB_GATEWAY_HOSTS` so that any client library
running on the same node can still reach the database tier over gRPC (for
example, when `sf-api` and `sf-database` are co-located).

In summary:

| Who uses it | Config key | What it does |
|-------------|------------|--------------|
| `sf-database`, schema tool | `MARIADB_HOST` | Direct SQLAlchemy → MariaDB |
| All other daemons | `MARIADB_GATEWAY_HOSTS` | gRPC → `sf-database` tier |
| `sf-database` itself (gRPC listener) | `MARIADB_GATEWAY_PORT` | Port each `sf-database` binds on (default 13005) |
| Prometheus scraper | `MARIADB_GATEWAY_METRICS_PORT` | Metrics port on each `sf-database` replica (default 13006) |

**The tier's port must be reachable only from the mesh.** `sf-database`
binds an insecure gRPC port and authorises no caller: its only server
interceptor counts requests. Anything which can open a connection to
`MARIADB_GATEWAY_HOSTS` can read and write every object in the cluster,
including the batch hard delete, which removes up to a thousand objects
of one type in a single call. That is a deliberate posture rather than
an oversight — the mesh is treated as private, and mutual TLS between
daemons is a separate piece of work — but it means the port belongs on
the cluster's own network, firewalled from anything else, and that a
BYO deployment which routes it over a shared network is exposed.

**Multi-replica deployments**: More than one `sf-database` replica can run
against the same MariaDB server. List every replica's mesh IP in
`MARIADB_GATEWAY_HOSTS`, comma-separated — for example,
`MARIADB_GATEWAY_HOSTS="10.0.0.20,10.0.0.21,10.0.0.22"`. Every `sf-database`
replica must be able to reach the MariaDB server; in BYO deployments this
typically means the operator's MariaDB is bound to a routable interface rather
than `127.0.0.1`. This multi-replica shape is exercised by CI on every
merge-queue run, so operators can rely on it as a supported production
configuration.

**Load balancing**: When `MARIADB_GATEWAY_HOSTS` is a multi-element list, every
SF daemon connects to the tier with a gRPC channel that round-robins requests
across the listed endpoints. Dead endpoints are skipped automatically: the
round-robin policy avoids subchannels whose TCP connection is down, and
aggressive client keepalives (a ping every 10 seconds with a 5 second
timeout) detect a hung replica within about 15 seconds. There is no
external load balancer to configure -- the round-robin behaviour and
failure detection are inside the gRPC client library. `sf-database` also
publishes the standard `grpc.health.v1.Health` protocol against the
empty-string service name for external monitoring via unary `Check` calls.
Watch-based client-side health checking (`healthCheckConfig`) is
deliberately not enabled: the synchronous health servicer can deadlock the
gRPC server's event thread when Watch streams open and close concurrently.

### Static object value cache

Each SF process caches the immutable static values of objects (their
`get_<type>()` results — uuid, name, version and other create-time columns)
in memory, so repeatedly loading the same node, blob or instance does not hit
`sf-database` every time. Mutable data (object state, metadata, attributes,
IPAM, daemon states) is never cached. The cache invalidates itself when this
process updates or deletes an object; a change made by another process is
picked up when the entry's TTL expires. On a multi-gateway tier that means a
delete routed to one gateway leaves the others serving the row to their own
clients until the TTL runs out.

Three settings control it:

| Setting | Default | Applies to |
|---------|---------|-----------|
| `OBJECT_CACHE_TTL_IMMUTABLE` | 300 | instance, network, networkinterface, agentoperation, ipam (static row changes only on create, delete or a version upgrade) |
| `OBJECT_CACHE_TTL_MUTABLE` | 30 | node, blob, artifact, upload, dnsmasq, namespace (rewritten only by an online version upgrade) |
| `OBJECT_CACHE_MAX_ENTRIES` | 20000 | how many entries a process retains, across both tiers |

The first two are in seconds. The third is a count, and it exists because a
TTL bounds how *stale* an entry may be, not how many entries are kept: a
lookup only reclaims the entry it was for, so a process which reads many
distinct objects would otherwise keep all of them. If you see
`database_object_cache_capacity_evictions_total` climbing steadily, the
working set no longer fits and the hit rate is suffering;
`database_object_cache_entries` reports current occupancy.

How *long* an entry stays in memory is bounded separately. Once a minute
each process drops every entry whose TTL has passed, whether or not anything
reads it again, so the cache lets go of an object at most a minute after its
TTL runs out rather than when the process exits. That matters because an
instance's cached record carries its `ssh_key` and `user_data`, and
cloud-init user data often holds credentials. Letting go is not erasing:
Python does not zero freed memory, so the bytes can remain in the process
until reused, and a core dump of an API or daemon process should be treated
as able to contain any instance secret that process has read.

The interval is fixed in the code rather than a setting: the TTL is the
lever, and lowering
`OBJECT_CACHE_TTL_IMMUTABLE` shortens how long an instance's user data stays
resident by the same amount, down to a floor of about a minute. Lowering it
from 300 to 10 seconds takes the worst case from six minutes to seventy
seconds, not to ten. Entries reclaimed this way are counted in
`database_object_cache_expired_reaped_total`, which also counts the expired
entries a capacity trim clears first.

When the cap is reached the cache drops expired entries first and then, if
that is not enough, the live entries with the least of their own TTL left,
as a fraction of that TTL. A 30 second mutable entry with 10 seconds left
and a 300 second immutable entry with 100 seconds left are therefore equally
close to going, so sustained capacity pressure shares the space between the
two tiers rather than shedding one of them first.

Setting a TTL to `0` disables caching for that tier — a fast rollback to
pure read-through that needs only a config change and a restart, no code
change. The `database_object_cache_hits_total`,
`database_object_cache_misses_total` and `database_object_cache_evictions_total`
Prometheus counters (labelled by `object_type`) report cache behaviour, and a
working cache shows up as reduced `database_get_<type>_total` rates on the
`sf-database` tier. `database_object_cache_entries`,
`database_object_cache_capacity_evictions_total` and
`database_object_cache_expired_reaped_total` are unlabelled.

These counters only reach Prometheus from the daemons which serve a metrics
endpoint — `sf-cluster`, `sf-resources` and `sf-database`. Every process that
talks to the database has its own cache, so the numbers you can scrape are a
sample of the cluster's caching rather than a total; `sf-api` in particular
is invisible here.

Expect that rollback to set off database load alerts while it is in effect,
and plan for it rather than being surprised by it. The load budget was
derived with the cache on, so the pairs the cache suppresses now sit under
the budget's inclusion cut and are policed by the unbudgeted-polling ceiling
of 0.05/s per node instead of by an entry of their own. `GetIPAM` from
`sf-cluster` read 5.5/s before the cache and 0.02/s after it, and turning the
cache off puts it — and a good many pairs like it — two orders of magnitude
over that ceiling, firing `ShakenFistUnbudgetedDatabasePolling` for each.
The alert is not wrong: pure read-through really does cost that much, which
is the reason the cache exists. Silence the alert for the duration of the
rollback. Do not raise the budget to accommodate it, because the same file
also feeds `sf-ctl database-load` and the nightly report, and a level edited
to quiet an alert stops being a description of a healthy cluster. The alert
waits an hour before firing, so a short restart-and-observe will not trip it.

### Attributing database load to callers

Alongside the per-operation `database_<op>_total` counters, sf-database
publishes `database_requests_total{operation, caller_daemon}` — the same
request stream, but labelled with the daemon that issued each call. The
calling daemon is carried as gRPC metadata (`caller-daemon`) stamped by every
SF client and counted by a server-side interceptor, so the attribution is
complete even for daemons (sf-api, sf-net, sf-queues, …) that expose no
metrics endpoint of their own. A caller that never identified itself, or a
one-shot such as the config bootstrap, shows up as `caller_daemon="unknown"`.

Use it to answer "which daemon drives operation X", for example the hottest
callers overall:

```promql
topk(15, sum by (caller_daemon, operation) (rate(database_requests_total[5m])))
```

A daemon is not always a fine enough grain. The cleaner, for instance, runs
six separate maintenance passes, and knowing that its `GetObjectState` rate
had doubled said nothing about which pass had grown (issue 4399). Those
passes name themselves in a third label, `caller_task`, so one query
separates them:

```promql
sum by (caller_task) (
  rate(database_requests_total{caller_daemon="cleaner",
                               operation="GetObjectState"}[1h]))
```

Only the cleaner's passes are labelled today; every other caller sends no
task and reports an empty `caller_task`, which Prometheus treats exactly as
it treats an absent label. So a query which sums over `(operation,
caller_daemon)` — including the shipped recording rules, `sf-ctl
database-load` and the budget check — reads what it always did.

The existing `database_<op>_total` counters are unchanged — this metric is
additive — so summing `database_requests_total` by `operation` should track
the matching `database_<op>_total` rate (the `operation` label is the
PascalCase RPC name, e.g. `GetNode`, so it reads as the CamelCase form of the
counter suffix). The `caller-node` metadata is also sent but not yet a label;
it is reserved for the mTLS peer-identity cross-check.

### Sizing sf-database replies

`database_reply_bytes{operation}` is a histogram of the serialised size of each
reply sf-database sends, measured on the server so that a reply a client then
refused to receive is still counted. Its bucket boundaries are 256 B, 1 KiB,
4 KiB, 16 KiB, 64 KiB, 256 KiB, 1 MiB, 4 MiB, 8 MiB, 16 MiB and 32 MiB. Two are
the point: 4 MiB is the gRPC default receive cap, so replies above it are those
that would have failed before the cap was raised, and 32 MiB is the cap clients
run with now, so replies above it are failing today. The label is `operation`
alone, so the series count is at most the number of RPCs served times twelve
(eleven buckets and `+Inf`), plus a count and a sum for each.

Bucket boundaries are exported in Go float format, and the spelling changes at
1 MiB: the boundaries below it carry a trailing `.0` (`le="262144.0"`), and
those at and above it use exponent form (`le="1.048576e+06"`,
`le="4.194304e+06"`, `le="3.3554432e+07"`). A selector using any other spelling
matches nothing and returns an empty result.

Replies above the pre-stopgap 4 MiB default, per operation:

```promql
sum by (operation) (
  increase(database_reply_bytes_count[1h]))
- sum by (operation) (
  increase(database_reply_bytes_bucket{le="4.194304e+06"}[1h]))
```

Replies failing now, which should always be empty:

```promql
sum by (operation) (
  increase(database_reply_bytes_count[1h]))
- sum by (operation) (
  increase(database_reply_bytes_bucket{le="3.3554432e+07"}[1h]))
```

The histogram counts replies *sent*, not calls served. A handler that aborts or
raises produces no reply, so `database_reply_bytes_count` reads lower than
`database_requests_total` by the number of aborted calls. Do not read that
difference as lost samples.

### Understanding database load

"Is this much database load normal?" has no useful absolute answer,
because Shaken Fist's load is mostly polling and polling rates are set by
how many things exist rather than by how much work anybody is doing. A
number that is right for a six node cluster running eight instances is
wrong for everybody else. So what ships instead of a number is a model,
in `shakenfist/data/database_load_budget.yaml`:

```
expected_qps = per_node_base_qps x nodes
             + cluster_base_qps                (once for the whole cluster)
             + per_instance_qps x standing_instances
```

with one entry per `(operation, caller_daemon)` pair, each carrying a note
naming the loop that produces it. There are three terms because there are
three kinds of load. Most of it is a loop running on every node, so it
scales with cluster size. Some is the elected cluster daemon's maintenance
sweep, which runs once cluster-wide however many nodes you have. The rest
scales with standing instances, because it is work done per instance,
interface or blob.

What the model is for is telling apart the two reasons load goes up: you
grew, or something broke. An absolute ceiling cannot do that, and it is
why the first thing to check when the tier looks busy is the cluster's
shape rather than the queries per second.

#### Checking your cluster

```bash
sf-ctl database-load
```

Scrapes every gateway in `MARIADB_GATEWAY_HOSTS` twice over a minute and
prints what the tier is serving next to what the model predicts for your
cluster, sorted by how far over budget each pair is.

Most of the pairs a cluster serves have no budget entry at all, because
they are activity driven and near zero when nothing is happening -- around
three hundred of them on a cluster the size of ours. The table leaves
those out unless one is above its ceiling; `--all-pairs` prints them. The
`--json` output always carries every pair, so it is the one to attach to a
bug report.

Two flags in that output mean "expected, do not report":

* `provisional:#NNNN` -- the level is a known defect rather than a floor
  worth defending. Read the issue: it may already be fixed, in which case
  the entry over-predicts until the budget is next re-derived. Either way
  the pair is reported and never enforced.
* `activity` -- the level is set by how much work is flowing rather than
  by one of our loops, so only you can say whether it is reasonable. Most
  of these are the API serving your own requests, but a few are ours: a
  queue worker reads and writes object state once per work item, not once
  per tick, so its rate follows your workload however many nodes you run.
  Each such entry's note in the budget says which it is and why.

If a gateway does not answer, the command says which and reports on the
rest. It never quietly reports part of the tier as the whole of it,
because a total missing a gateway reads as load having fallen.

The footer distinguishes two things, because they carry different weights
of evidence. A *budgeted* pair above its ceiling is measured against a
model of your cluster and is worth reporting. A pair with *no* budget
entry above the unbudgeted ceiling has only been seen for one short
window, and a burst of ordinary work looks the same over sixty seconds as
a new polling loop does; the command asks you to re-run with a longer
`--window` first. The Prometheus alert for the same thing wants an hour
of it before it fires, for the same reason.

An absent entry means the pair was too quiet to model on the cluster the
budget was derived from, not that it ought to be near zero. A cluster
whose workload mix differs from that one -- fetching blobs harder, say --
can run such a pair well above the ceiling with nothing wrong, which is
why both this footer and the alert ask for more evidence before you act
on one.

The unbudgeted ceiling is itself a model rather than a number: the pairs
left out of the budget are mostly per-node loops, so the ceiling is
`unbudgeted_fixed_rate_per_node_qps` per node with
`unbudgeted_fixed_rate_qps` as a floor for small clusters. A flat
threshold would be one that ordinary traffic crosses on a large enough
cluster, permanently, with nothing wrong -- and an alert that always fires
gets silenced, while a silenced alert still reads as coverage.

#### Standing monitoring

[`examples/prometheus-database-load-rules.yaml`](https://github.com/shakenfist/shakenfist/blob/develop/examples/prometheus-database-load-rules.yaml)
is a drop-in Prometheus rule file, generated from the same budget, with
installation instructions in its comments. It records the model as
`sf_database:modelled_rate` and the measurement as
`sf_database:request_rate`, and carries three alerts: a budgeted pair
well above its model, a pair nobody budgeted for polling steadily, and
one for the model going blind because `instances_active` is not being
scraped.

The alerts compare a one day rate against a one day average of the model
(`sf_database:modelled_rate:1d`), rather than against the model evaluated
right now. Both halves have to cover the same window: a cluster that
halves its standing instance count overnight would otherwise have every
per-instance pair sitting above an immediately-shrunken ceiling until the
measurement caught up, for up to a day, which `for: 1h` does not cover and
which is not a regression. That last one matters: without `sf-resources` scraped the
modelled series are empty and neither of the other two can ever fire,
which looks exactly like a healthy cluster.

[`examples/grafana-dashboard.json`](https://github.com/shakenfist/shakenfist/blob/develop/examples/grafana-dashboard.json)
has matching panels for load by caller, measured against modelled, and
the count of pairs over budget.

On the measured-against-modelled panel, watch the enforced pair of lines
rather than the totals. The totals include every `activity` pair, and
those coefficients were fitted against the API traffic of the cluster the
budget was derived from -- which is ours, and is mostly CI. If your users
and tooling call the API differently, and they will, those two lines
diverge steadily and permanently without anything being wrong. The
`enforced` lines cover only the pairs whose rate one of our loops sets, so
they are comparable across deployments, and they are the ones which should
track each other as the cluster grows.

#### When a pair is over budget

Please report it, with the output of `sf-ctl database-load --json`
attached, at
[the issue tracker](https://github.com/shakenfist/shakenfist/issues). A
pair well above its model is usually one of two things: a loop of ours
that has stopped batching a read it used to batch, or a workload shape the
model does not describe. Both are worth knowing about, and the second is
how the shipped coefficients get better for clusters that are not ours.

Do not edit the budget to make an alert stop. A budget that tracks
whatever the code currently does is not a budget.

### Monitoring sf-database with grpc-health-probe

`sf-database` reports live MariaDB reachability through the standard
`grpc.health.v1/Check` RPC on the empty-string (`""`) service name.
Operators can probe this with `grpc-health-probe`:

```bash
grpc-health-probe -addr=<sf-database-host>:13005
```

The status reflects the outcome of the most recent ~10 s background poll:
`SERVING` means `sf-database` can reach MariaDB; `NOT_SERVING` means the
last poll failed. Schema currency (whether the schema is up to date) is
only checked at startup and is not a runtime signal — a running
`sf-database` replica always has an up-to-date schema.

`sf-api` consumes this signal through its per-worker readiness checker
(`shakenfist/external_api/health.py`). When `sf-database` reports
`NOT_SERVING`, the checker flips the cached flag after three consecutive
failures and `sf-api`'s `/readyz` endpoint begins returning `503`. A load
balancer probing `/readyz` will then drain the `sf-api` worker before
MariaDB connectivity is restored. Recovery is asymmetric: once
`sf-database` recovers and the checker sees a single `SERVING` response,
`/readyz` returns `200` and the worker is restored to rotation
automatically.

### Client behaviour during an outage

When a daemon cannot reach any `sf-database` instance, its gRPC calls
retry up to three times on UNAVAILABLE / DEADLINE_EXCEEDED and then raise
`shakenfist.exceptions.DatabaseUnavailable`. The gRPC channel is only
rebuilt between attempts on DEADLINE_EXCEEDED (the wedged-subchannel
signature); on UNAVAILABLE the warm round_robin channel is kept so a
surviving gateway can serve the retry while the failed one reconnects in
the background. This is deliberately distinct
from the "object not found" return values the client library uses for
genuinely missing objects, so code never mistakes an outage for a missing
object and, for example, cleans up something that still exists.

What an operator sees during an outage:

- Daemon work loops log the `DatabaseUnavailable` errors and retry; they
  do not exit. The queues daemon explicitly pauses queue processing and
  waits for its health checks to pass again.
- Held cluster locks survive short outages: the lock refresher retries
  every ~2s and the lease only lapses if the outage outlives it (see the
  [locks documentation](locks.md)). Lock *acquisition* keeps retrying
  inside the caller's timeout.
- `sf-api` returns 500s for requests that need the database, and its
  `/readyz` endpoint goes 503 (via the `sf-database` health signal above)
  so load balancers drain it until the database returns.

Recovery is automatic once an `sf-database` instance is reachable again;
no daemon restarts are required.

### Joining a failed call to the exception behind it

The cause of a failed database RPC — the statement, its parameters, the
exception — is logged on the database node, and the caller learns only that
its call failed. To tie the two together, every client stamps a short
reference on each call as gRPC metadata (`call-ref`), names it in whatever
it reports, and `sf-database` names the same reference on everything it logs
while serving that call. So a client-side error such as

```
gRPC GetNode failed (ref 1a2b3c4d): INTERNAL: ...
```

is answered by grepping the database node for that reference:

```bash
journalctl -u sf-database | grep 1a2b3c4d
```

which lands on the `[Exception]` line for that call, with its traceback and
its `call_ref` log field for a query in centralised logging. The reference is
minted randomly per call and names the call, not its content, so it carries
no namespace, object or schema detail and is safe to repeat in an event or an
API error. One reference covers a call's retries, so an exhausted call
produces one token across every attempt it made.

### Rolling restarts of the database tier

The deployer restarts database-tier nodes one at a time (`serial: 1`),
and three mechanisms cooperate so cluster clients ride through the roll
without a visible outage:

- **Graceful drain on stop.** When `sf-database` receives a stop it flips
  its health status to `NOT_SERVING`, stops accepting new RPCs, and then
  lets in-flight RPCs finish for up to `DATABASE_DRAIN_GRACE` seconds
  (default 10) before forcing the server down. The grace is a cap, not a
  fixed delay — shutdown proceeds as soon as the last in-flight call
  ends. If you raise it, keep it comfortably below the systemd unit's
  `TimeoutStopSec` (30s) or systemd will SIGKILL the daemon mid-drain.
- **A health gate before the next node restarts.** After (re)starting
  `sf-database` the deploy runs `sf-ctl gateway-health` (see
  [gateway-health](#gateway-health) below) and retries until the gateway
  reports `SERVING`, so the next node in the roll is never taken down
  while this one is only half-up (listening on its port but unable to
  reach MariaDB yet).
- **A settle pause so clients reconnect.** Once the gateway is healthy,
  the deploy pauses for `sf_database_roll_settle_seconds` (an Ansible
  variable, default 10) before moving to the next node. Cluster clients
  re-establish their round_robin subchannel to the recovered gateway on
  their own reconnect backoff; without the pause, the next restart could
  briefly leave a client with no READY backend at all. The pause is
  skipped on idempotent no-op deploys that did not restart anything.

## Administrative Commands

The `sf-ctl` command provides several database-related administrative functions.
These commands are typically used during cluster bootstrap and maintenance.

### ensure-mariadb-schema

Ensures the MariaDB schema exists and is up to date. This command must be run
on a node with direct database access (i.e. `MARIADB_HOST` configured):

```bash
sf-ctl ensure-mariadb-schema
```

The command first performs a compatibility check against the requirements
listed in [MariaDB compatibility requirements](#mariadb-compatibility-requirements)
above, then creates any missing tables and applies pending schema migrations.
Operators must run this command (or ensure their deployment automation runs
it) before starting `sf-database` whenever an SF upgrade includes schema
changes.

Daemon upgrade ordering matters too: **upgrade the `sf-database` tier before
`sf-api` and the queue daemons**. Instance placement is admitted by a
database-service RPC (`AdmitInstancePlacement`) which has no client-side
fallback -- a new `sf-api` calling an old `sf-database` receives gRPC
UNIMPLEMENTED, which is deliberately treated as a failed write rather than
as "the cluster is full", so every instance create returns HTTP 500 until
the database tier catches up. The error string names the condition
(`database service predates AdmitInstancePlacement`). A deployment that
rolls every node in one pass keeps this window to minutes at most, but a
staged rollout that upgrades API nodes and leaves the database tier on
the old release stays broken until the tier is upgraded -- do the
database tier first.

The deleted-object sweep is a milder case of the same rule. A new
`sf-cluster` asks for its work a page at a time, and an old `sf-database`
ignores the paging and returns every matching object of a type at once.
The sweep copes, but until the tier is upgraded it holds and re-reads
whole lists as it did before paging, which on a cluster with a large
backlog is the expensive read paging exists to avoid.

### initialise-node

Creates a node record in the database. By default, it uses the local node's
configuration:

```bash
sf-ctl initialise-node
```

From a database-tier node (one with `MARIADB_HOST` already in
`/etc/sf/config`), the command can initialise any node in the cluster without
any env-var prefix:

```bash
sf-ctl initialise-node --node-name sf-2 --node-mesh-ip 10.0.0.2
```

### gateway-health

Checks that an `sf-database` gateway reports `SERVING` via the standard
`grpc.health.v1/Check` RPC, exiting zero on `SERVING` and non-zero
otherwise. On `sf-database`, `SERVING` means MariaDB is reachable and the
schema was current at startup — a stronger signal than the port merely
accepting connections. By default it probes this node's own gateway
(`NODE_MESH_IP`):

```bash
sf-ctl gateway-health
sf-ctl gateway-health --host 10.0.0.2 --timeout 5
```

This is the health gate the deploy's serial rolling restart waits on
before moving to the next database-tier node (see
[Rolling restarts of the database tier](#rolling-restarts-of-the-database-tier)
above). It is equivalent to a `grpc-health-probe` against port 13005, but
needs no extra binary installed on the node.

### register-daemon

Registers one or more daemons on a node. By default, it registers on the local
node:

```bash
sf-ctl register-daemon sentinel-first privexec nodelock
```

From a database-tier node (one with `MARIADB_HOST` already in
`/etc/sf/config`), daemons can be registered against any node in the cluster:

```bash
sf-ctl register-daemon database --node-name sf-1
```

### operation

Lists, inspects and resolves cluster operations. A cluster operation is
described by rows in three tables -- its header in `cluster_operations`, one
row per target in `cluster_operation_targets`, and its state in
`object_states` -- and the three can disagree. Issue #5281 ended with a state
row still reading `queued` for an operation whose own row had been removed, so
`has_pending_cluster_operation()` gated the target network for ever while the
network itself reported `state: created` with no error. Nothing in the API or
the client reports that shape, and nothing repairs it: the reaper's orphan
pass drives from `cluster_operations`, so an operation with no header row is
invisible to it, and `from_db()` cannot hydrate one either. Before this
command the only way out was an `UPDATE` against `object_states` as MariaDB
root.

```bash
sf-ctl operation list
sf-ctl operation list --stuck
sf-ctl operation list --state executing --node sf-2 --json
sf-ctl operation show 9c8f... --json
sf-ctl operation abort 9c8f... --reason 'stranded by a node deletion'
```

`list` reports the in-flight operations -- `queued`, `preflight` and
`executing` -- with each one's age, the node which should be executing it, its
task list and the objects it targets. `--state` selects other states,
including the terminal ones; `--node` and `--target` narrow by executor node
and by target object uuid. The listing refuses rather than truncating when
more operations than it will read in one pass match, because each one costs
three reads, and narrowing is the operator's decision. A failed state read is
also a refusal: an empty listing read as "nothing is in flight" is the answer
which sends an operator looking somewhere else entirely.

`--stuck` is the one to reach for first. It reports an operation showing any
of three signs:

- it has no `cluster_operations` row, so nothing can run it and no reaper can
  see it;
- its state has not moved for longer than `CLUSTER_OP_UNCLAIMED_THRESHOLD`,
  which is the same threshold [Work nobody has claimed](#work-nobody-has-claimed)
  reports against (with the threshold set to `0` that pass is off, and so is
  this test; the command says so);
- the node it is assigned to is not in an active state, or has no node row at
  all.

`show` reports one operation's three rows and a consistency verdict over them,
which is the discrepancy that otherwise has to be found by hand. It only
claims what it actually read: `get_cluster_operation_targets()` answers an
empty list both for "no target rows" and for a failed read, so an absent
target is reported as not read rather than as deleted, and a failed state read
is reported instead of a verdict rather than underneath one.

`abort` is the verb which replaces the SQL. It moves an in-flight operation to
the terminal `abort` state through the object layer, so the state machine
validates the transition, the reason is stored on the state row where `show`
reads it back, and an audit event is recorded against the operation *and*
every object it targets -- which is where an operator looks, and where it
survives the operation being swept. An operation whose `cluster_operations`
row has gone is aborted too: that is the case which needed the SQL, and state
is keyed by object type and uuid, so the row which is doing the gating is
still reachable. A terminal operation is refused; so is an operation whose
state could not be read, which changes nothing.

There is no `reassign` verb. Handing a still-wanted operation to another node
means rewriting both the operation header and its work queue row, and there is
no write path for a cluster operation header in the database API today. Abort
it and let the caller re-enqueue.

## MariaDB Table Inventory

The MariaDB schema uses different table patterns depending on the data
characteristics. This section is a developer- and operator-facing reference
for the per-table layout.

### Table Architecture

#### Shared Tables (DatabaseBackedObject level)

Data that has the same schema across all object types is stored in shared
tables with `(object_type, object_uuid)` keys:

| Table | Purpose |
|-------|---------|
| `object_states` | State value, update time, message for all objects |
| `object_metadata` | User-defined metadata for all objects |

These tables are efficient for cross-type queries (e.g., "find all objects
in error state").

#### High-Churn Dedicated Tables

Some data has high write frequency or requires atomic operations with database
constraints. These get dedicated tables optimized for their access patterns:

| Table | Purpose |
|-------|---------|
| `ipam_reservations` | IP address allocations with uniqueness constraints |
| `cluster_operations` | Full cluster operation metadata with indexed `node_uuid`, `instance_uuid`, `network_uuid` and `priority` columns extracted from JSON for dispatch-time filtering |
| `work_queue` | Per-job queue row with `queue_name`, `scheduled_at`, `claimed_at`, `claimed_by`, `attempts` and `payload`. Dequeue uses `SELECT ... FOR UPDATE SKIP LOCKED`, and records the claiming node (its uuid, or its name if it has not resolved one -- never the database node's, except for a client from before issue 4652) in `claimed_by` |
| `cluster_operation_targets` | Operation-to-object targeting with AUTO_INCREMENT ordering, plus an `observational` flag per row (schema v3). Holds in-flight operations and finished ones until the [deleted-object sweep](#the-deleted-object-sweep) removes them, not a full history |
| `cluster_operation_errors` | One row per failed cluster operation, keyed by `op_uuid`. Stores the structured `ErrorReport` (code, message, details, origin_class, traceback) JSON. Cleaned up alongside the `cluster_operations` row by `BaseClusterOperation.hard_delete()` when the cluster cleaner reaps a terminal-state op |
| `node_metrics` | Ephemeral per-node resource metrics with semi-schemaless JSON payload, plus typed nullable columns projecting the capacity-relevant fields and the node's hypervisor role |
| `node_daemon_states` | Per-`(node, daemon)` state rows; atomic upsert per daemon, no Python-side coarse lock |
| `cluster_locks` | Leased distributed locks. `expires_at` lets candidates steal a dead holder's lock without external GC; holders refresh every ~20 s while alive |
| `scheduler_node_capacity` | One row per schedulable hypervisor: limits derived from the typed `node_metrics` columns, materialised usage counters, a decaying expected-demand signal, and the room booked by shape holds in the `held_cpus`, `held_memory_mb` and `held_disk_gb` columns |
| `namespace_claims` | One row per namespace capacity claim: limits, usage counters, coverage state and server-side expiry. Also the static-values table for the `NamespaceClaim` object |
| `cluster_capacity` | A singleton row (id always 1): cluster-wide totals, capacity claimed by active claims, and usage by namespaces without a claim |
| `namespace_claim_holds` | One row per shape a claim has booked on a node: the three dimensions, the claim and namespace, the node (`node_uuid`, null while the hold is displaced), the node a displaced hold left (`displaced_from`) and the consuming instance (`instance_uuid`, null while unconsumed). Schema version 2 added `displaced_from`; `sf-ctl ensure-mariadb-schema` upgrades an existing table with a metadata-only `ALTER`, and a hold displaced before the upgrade reads with no origin recorded. See [shape holds](scheduler.md#shape-holds) |

IPAM reservations are stored separately because:

- **Atomic allocation**: Database uniqueness constraints prevent race conditions
- **High churn**: Addresses are frequently reserved and released
- **Cross-object queries**: Need to find all addresses for an IPAM, not just
  one object

`node_metrics` additionally projects its capacity-relevant fields (CPU,
memory, disk counts and the disk-busy bandwidth rate), plus the node's
`is_hypervisor` role flag, from `metrics_json` into typed nullable columns
at upsert time, so SQL-side capacity arithmetic (the
scheduler-reservations work) can query them directly instead of
unpacking JSON per row. The role flag is projected because the resources
daemon runs on every node and publishes metrics whatever that node's
roles are, so a query that sums schedulable capacity has to exclude
network-only and database-only nodes the same way the scheduler does.
`metrics_json` remains the full payload and stays
authoritative for readers; the typed columns are only a projection of it,
extracted server-side in `_direct_upsert_node_metrics()` so rows written by
an older resources daemon during a rolling upgrade still get their columns
populated once `sf-database` is upgraded. After running `sf-ctl
ensure-mariadb-schema` to add the columns (run it before rolling the
daemons, as always), existing rows keep NULL columns until the next upsert
cycle repopulates every live node, which is within a minute and sooner
on a node whose instances are changing — no backfill needed for a
table whose rows are ephemeral by design.

The three capacity tables (`scheduler_node_capacity`, `namespace_claims` and
`cluster_capacity`, with the held counters of the first recomputed from
`namespace_claim_holds`) are recomputed wholesale from ground truth by a
reconciler that runs every five minutes on the elected cluster node, and —
as described below — are also drawn down and released incrementally by
the placement admission and release RPCs between those passes. The
reconciler is therefore the drift corrector rather than the only
writer. Each pass is a single `ReconcileSchedulerCapacity`
RPC which expires stale claims, re-derives each hypervisor's limits from
the typed `node_metrics` columns (deliberately mirroring the scheduler's
admission arithmetic), recomputes usage counters from placed instances,
recomputes the decaying expected-demand signal, re-places or displaces any
[shape holds](scheduler.md#when-a-node-with-holds-leaves) booked on a node
whose capacity row it removes, and rebuilds the
`cluster_capacity` singleton. Both halves of a node's
`used + held` figure count an instance only while its state is not
`deleted`: the usage half stops charging the instance at that moment, so
the booked half stops netting it out of its hold's remainder at the same
moment, and a node's total does not dip for the length of the delete
backlog. The tables are created by `sf-ctl
ensure-mariadb-schema` (run it before rolling the daemons after an
upgrade, as always).

The counters are consumed for admission, not just observed. Instance
placement goes through two `sf-database` RPCs, `AdmitInstancePlacement` and
`ReleaseInstancePlacement`, each performing its guarded counter update,
the `placement` attribute write and the `instance_location` reference
rewrite in a single transaction, so a placement can never be recorded
without the capacity it consumes and two concurrent creates racing one
remaining slot admit exactly once. A denial names the failing stage —
the cluster or claim row, or a specific node's row — and the dimension(s)
that would have been exceeded (`cpus`, `memory_mb`, `disk_gb`, or the
`demand` feedforward term); the scheduler-driven callers (first
placement, the preflight redirect) walk to the next candidate on a
denial and, once every candidate is exhausted, return the ordinary 507
"cluster full" response with the denial detail attached to the audit
event. The `demand` term alone can never produce that 507: if the walk
admits nowhere but some candidate was refused only on demand, the
caller walks again with the demand clause waived, since demand exists
to spread bursts across nodes rather than to bound capacity (see the
scheduler operator guide). Not every writer enforces the guard: the cleaner's placement
rewrites and the queues daemon's startup reconciliation pass
`enforce=False`, because they record where a libvirt domain already
*is* — a guard cannot refuse reality, and refusing to record it would
just leave the ledger wrong. A non-enforced write that pushes a node
over its limit still updates every counter and emits a loud audit
event (`placement recorded despite exceeding capacity guard`) so the
overage is visible rather than silently absorbed. One exception: the
queues daemon's startup reconciliation records placements without
probing for the overage first, so it does not emit that event — the
cleaner probes and events, the startup repair records, and the
reconciler's next pass surfaces any excess in the drift figures. A node or the
cluster singleton missing its capacity row — mid-upgrade, or a cluster
whose reconciler has never run — fails open: placement proceeds
unguarded, an `instance placed without capacity guard` event records
it, and the reconciler's next pass creates the missing row. That event
carries a `reason` naming which of the two it was, because they are
not the same condition. `node_not_sized` is one node the reconciler
declined to size and is corrected by the next pass;
`never_reconciled` means the `cluster_capacity` singleton is absent,
so no pass has ever completed and *every* node is failing open at
once. The second is a cluster's first moments and nothing else, and
it is counted separately as
`database_admit_instance_placement_never_reconciled_total` — a subset
of `database_admit_instance_placement_unguarded_total`, not a
replacement for it. A sustained rate on the subset is a defect; the
parent legitimately ticks over during an upgrade. In every
case — enforced denial, unenforced overage, or fail-open admission —
the reconciler is the drift healer: whatever the guard let through or
refused, the next five-minute pass recomputes every counter from
placed, non-deleted instances and corrects it.

The admission and release transactions are compatible with
`innodb_snapshot_isolation` ON, the default from MariaDB 11.6.2 (what
Debian 13 and every recent container tag ship; Ubuntu 24.04 is still on
10.11, where it defaults OFF). That took
moving every plain `SELECT` a transaction needs ahead of opening it, so
the transaction's first statement is always a guarded `UPDATE` — see
[the developer guide](../developer_guide/standards.md#a-guarded-update-must-be-the-transactions-first-statement)
for why a `SELECT` ahead of the `UPDATE` reintroduces ER_CHECKREAD
(1020) transaction aborts under that setting.

Operator-facing observability is the `scheduler_capacity_*` family of
prometheus metrics (per-node limit/used/expected-demand gauges, cluster-row
gauges, and reconcile pass/failure counters, last-success timestamp and
duration, plus `scheduler_capacity_reconcile_forced_total` counting
passes the elected node forced because a hypervisor had no capacity
row, `scheduler_capacity_holds_replaced_total` and
`scheduler_capacity_holds_displaced_total` counting the shape holds a
pass moved to another node or left booked on none, and
`scheduler_capacity_nodes_overbooked_total`, a counter of findings per
pass and not a gauge of the nodes currently over) exported from the
cluster daemon's metrics port
(`CLUSTER_METRICS_PORT`, default `13007`), plus one structured log line
per reconcile pass.

Disk capacity is claimed at virtual size, measured at 40-140x actual
usage (median ~65x for sparse qcow2 images; see
[PLAN-scheduler-reservations](../plans/PLAN-scheduler-reservations.md)),
so a within-period burst of virtual claims would be rejected against
last-observed actual free space.
`SCHEDULER_DISK_OVERCOMMIT` (default 5.0) multiplies the free-space
headroom term of each node's derived disk limit — `used + max(0,
floor(free/GiB) - reservation) x SCHEDULER_DISK_OVERCOMMIT` — never
the used (drawdown) term and never a physical-disk total, since no
such metric exists. A genuinely full disk still admits nothing:
headroom goes to zero with free space regardless of the ratio. A
value at or below zero (including an unset field from a mid-upgrade
caller) falls back to 1.0, the pre-ratio arithmetic.

A node only has a capacity row while it could actually be scheduled
onto, so expect rows to appear and disappear as nodes change state. A
node loses its row when it stops being a hypervisor, when it leaves the
active states (so anything the node-health cascade takes out of service
stops contributing to the cluster totals), when it has no row in the
`nodes` table at all, or when its `node_metrics` row goes stale — more
than fifteen minutes without an update, which means the resources daemon
has stopped publishing even though the node itself still looks alive.
Each of those mirrors a filter the scheduler already applies before
considering a node as a placement candidate.

Severe clock skew is a fifth way to lose the row. The
`node_metrics.timestamp` column is written by each node's resources
daemon from that node's clock, and the staleness check runs on the
database daemon's, so a node running more than fifteen minutes slow
looks permanently stale. Any working NTP setup is far inside that, but
it is worth knowing if a node drops out of the capacity tables while
otherwise looking healthy.

Three things to know when reading those numbers. The `used_*` counters
are allocation ledgers: they sum what every placed, non-deleted instance
was allocated, so an instance that is powered off but not deleted still
counts, and the numbers will not match the resources daemon's
`cpu_total_instance_vcpus` and `memory_total_instance_actual` (which
count only running libvirt domains) on a cluster with powered-off
instances. The `cluster_capacity` singleton is a closed accounting over
the nodes that hold capacity rows: an instance stranded on a node that
has lost its row (errored, demoted, stale metrics, deleted) contributes
to neither the total nor the unclaimed-used side, so a drained
hypervisor makes both numbers shrink together rather than showing usage
exceeding capacity. A namespace claim's `used_*` counters are the
deliberate exception — they stay namespace-wide, because a quota covers
the namespace's instances wherever they are stranded.
And the gauges are published only by the elected cluster node,
which drops them when it loses the lock, so during a leadership handoff
there is a window with no capacity gauges at all until the new leader's
first pass. Alert on the reconciler falling behind rather than on a
gauge disappearing, and make the alert cluster-scoped:

```
time() - max(scheduler_capacity_reconcile_last_success_timestamp) > 900
```

The `max()` matters. Unlike the capacity gauges, the last-success
timestamp is not cleared on demotion — it records when *that node* last
reconciled successfully, which is useful for debugging — so every node
that has ever held and lost the maintenance lock keeps publishing its
own frozen value. A per-instance staleness alert would fire permanently
on all of them. Aggregating asks the question you actually want
answered: has *anybody* reconciled recently.

The `namespace_claims` table has writers other than the reconciler.
Five `sf-database` RPCs — `CreateNamespaceClaim`, `GetNamespaceClaim`,
`GetNamespaceClaims`, `UpdateNamespaceClaim` and `DeleteNamespaceClaim`
— back the admin-only REST endpoints at
`/auth/namespaces/<namespace>/claims`, and the
`NamespaceClaim` object is persisted in this same table rather than a
separate static-values one.

Creating, growing and shrinking a claim are admission decisions in their
own right: a claim is a promise of capacity the cluster has to be able to
keep. Each therefore writes `cluster_capacity` and then
`namespace_claims` in one transaction, in the same canonical order and
with the same guarded-`UPDATE`-first discipline as instance admission, so
the new statements compose with placement rather than deadlocking against
it or dying of ER_CHECKREAD. A create or a grow is guarded, per
dimension, by

    claimed + limit + GREATEST(0, unclaimed_used - migrated) <= total

and a rowcount of zero is the refusal. `migrated` is the namespace's
existing drawdown being moved onto the claim; it is zero for a grow,
which moves nothing because the namespace's usage is already on the
claim's side of the ledger.

That migration is the reason for the term. A namespace's instances are
counted in `cluster_capacity.unclaimed_used_*` until it has a claim, so
creating one seeds the new row's `used_*` with the namespace's current
drawdown and subtracts the same amounts from `unclaimed_used_*` in the
same transaction that increments `claimed_*`. Deleting a claim migrates
it back, floored. Seeding zero instead would let a namespace with running
instances place its whole claim a second time until the next reconcile
pass. The drawdown is computed by the same aggregation the reconciler
recomputes with, so a new claim starts at the figure the next pass will
compute and that pass then moves nothing.

Two behaviours differ deliberately from instance admission:

- **A missing `cluster_capacity` singleton refuses rather than failing
  open.** Admitting an instance unguarded records where a machine already
  is; creating a claim unguarded writes a promise against totals nothing
  has computed, which the next pass folds into `claimed_*` whether it
  fits or not. An instance create cannot wait five minutes; a claim can.
  The REST layer reports this as a 503, not a 507 — the cluster is not
  full, the reconciler simply has not built the row yet. Only the
  statements that need a total are refused this way: a shrink or an
  expiry change, which claim nothing, go through.
- **Claim ceilings are enforced.** The instance admission transaction
  enforces the claim guard: a placement that would push a namespace past
  its claim matches no row and is refused, and the create answers 403
  (see [capacity refusals](capacity_refusals.md#the-403-for-a-namespace-over-its-claim)).
  An admission which cannot be refused, an unguarded ground-truth write,
  can still leave a claim over its limits; that is detected by reading the
  claim row back inside the same transaction and reported in the reply,
  which `Instance` turns into a `placement admitted over namespace
  capacity claim` audit event. See [the scheduler operator
  guide](scheduler.md#namespace-capacity-claims) for the operator view.
  What was a single fail-open flag is split into three for this: the node
  and cluster guards keep failing open on a node with no capacity row,
  because that reasoning is about *this node's* limits being absent from
  the totals, which says nothing about whether a namespace has exceeded
  what it claimed.

Cluster operation headers (`cluster_operations`) and work queue rows
(`work_queue`) live in MariaDB so the create-and-enqueue step can run in a
single transaction (header row + state row + queue row). The `work_queue`
table uses MariaDB row locking with `SELECT ... FOR UPDATE SKIP LOCKED` for
race-safe dequeue.

The cluster daemon runs
`reap_stuck_cluster_operation_jobs()` from
`shakenfist/daemons/cluster/scheduled_tasks.py` on a one-minute
schedule. It re-queues or rejects rows whose claim has gone stale:

- **`CLUSTER_OP_STUCK_THRESHOLD`** — seconds before a claimed row is
  considered stuck (default `1800`). Lower values detect crashed
  workers faster at the cost of possibly re-queuing merely slow jobs.
- **`CLUSTER_OP_MAX_ATTEMPTS`** — maximum claim attempts before the
  reaper stops re-queuing and transitions the underlying cluster
  operation to `STATE_ERROR` (default `5`). Protects the queue from
  a "job of death" that crashes every worker.
- **`CLUSTER_METRICS_PORT`** — Prometheus scrape port exposed by the
  cluster daemon (default `13007`). Metrics
  `cluster_op_reaper_requeued_total` and
  `cluster_op_reaper_rejected_total` record reaper activity.

#### Work nobody has claimed

The reaper above only sees rows whose *claim* has gone stale. A row no
worker has claimed at all has no claim to go stale, so nothing in the
reaper looks at it: an enqueued task which is never picked up used to
produce no event, no metric and no log line, and presented as a
client-side timeout against an object whose last event was the
operation's own creation (issue #3493).

`report_unclaimed_cluster_operation_jobs()`, on the same one-minute
schedule, reports those rows. It reports and does not repair: what to
do about a queue nothing is draining depends on why, and the reaper's
remedy -- clear the claim so another worker takes it -- has nothing to
act on here. `sf-ctl operation list --stuck` reads against the same
threshold and is how to see which operations those rows belong to; see
[operation](#operation) under Administrative Commands.

- **`CLUSTER_OP_UNCLAIMED_THRESHOLD`** — seconds a row may be eligible
  (its `scheduled_at` in the past) and unclaimed before it is reported
  (default `300`, `0` to disable the pass entirely). A deliberate
  deferral moves `scheduled_at` into the future, so a deferring
  operation is not reported for the time it spends waiting.
- **`cluster_op_unclaimed_oldest_age_seconds`** — a gauge of how long
  the oldest such row has been waiting, and zero when there are none.
  This is the number to alert on: a value which keeps climbing says
  some queue is not being drained at all, which is a different
  condition from a deep but moving backlog. The per-queue
  `processing`/`queued`/`deferred` counts the cluster daemon logs at
  debug every minute are what tell the two apart.

  Because zero is a claim that the queue is draining, the pass only
  ever writes it after a read which succeeded. A pass which could not
  read the list leaves the gauge holding what the last successful pass
  saw and counts itself into
  `cluster_sweep_work_list_failure_streak{sweep="unclaimed_work_items"}`,
  so an unreadable tier shows up as a rising streak rather than as a
  drained queue. Only the elected cluster node runs this pass, so
  alert on the maximum across nodes: every other node reports zero,
  and a node which loses the lock returns to zero rather than holding
  the last age it saw.
- **`cluster_op_unclaimed_total`** — a counter of rows as they cross
  the threshold. Read it as a floor and not as a census, and do not
  alert on its rate. A row is counted on the pass which first sees it
  cross, and the page that pass reads is bounded (20 rows) and
  oldest-first, so once there are more than a page of rows already
  older than the threshold plus the gap since the previous pass, no
  newly crossed row is inside the page to be counted. The counter then goes quiet during
  exactly the deep backlog it exists to report, which makes
  `rate(cluster_op_unclaimed_total[5m]) == 0` mean either "nothing is
  waiting" or "everything is". The gauge above tells those apart; this
  counter is useful for saying that rows have been crossing at all,
  and for the shallow case where the page keeps up.

Each row which crosses also gets one audit event, recorded against the
cluster operation *and* every object the operation targets -- so it is
readable on the artifact or instance a client is waiting for, which is
where someone looks first, and it survives the operation being swept.
The event is written on the pass which first sees a row cross rather
than on every pass, so a backlog does not re-event the same rows every
minute. "Since the previous pass" is measured rather than assumed to
be a minute, because a schedule fires at or after its period and the
maintenance batch adds its own latency, so a row whose age lands in
that drift would otherwise go unevented on every pass rather than
only on a slow one. That still makes the events a convenience and not
a census: during a large backlog the bounded page can crowd a newly
crossed row out, and a cluster daemon re-elected elsewhere measures
from its own last pass rather than the previous leader's. The gauge and the warning in the
cluster daemon's log (which names the queues, the count, and whether
there were more rows than the page held) are the complete statement.

#### The deleted-object sweep

The cluster daemon also runs a deleted-object sweep, every minute, which
hard deletes objects that have been in a final state (`deleted`,
`complete`, `abort`, `expired`, and `error` for cluster operations) for
longer than their grace period (`CLEANER_DELAY` for most objects,
`CLUSTER_OPERATION_RETENTION` for cluster operations).

A finished cluster operation is therefore eligible for hard delete
`CLUSTER_OPERATION_RETENTION` seconds after it reaches a final state, 15
minutes by default. The sweep then removes it, along with its
`cluster_operation_targets` rows. Because the sweep walks a type again
only five minutes after its last walk reached the end (see below),
removal normally comes within about six minutes of the operation becoming
eligible, and later while the sweep is working through a backlog (the
`cluster_deleted_object_backlog` metric, described under
[Watching for sweeps that silently do nothing](#watching-for-sweeps-that-silently-do-nothing),
shows how far behind it is). An operation which finished in `error` is
swept on the same window as one which completed: `error` is a final state
for cluster operations, because the failure reason is on the operation's
state row and the operation is a pure database record.

That window is what an operator has to read why an operation did what it
did: a hard delete takes the operation's events with it, so its audit
events, its queue-wait event and its execution duration are unreachable
afterwards. Operations are the highest volume object type in the cluster,
which is why they do not simply use `CLEANER_DELAY`, but the window costs
resident rows (arrival rate times retention) rather than sweep throughput,
so raise it on a cluster whose operations are being investigated. Before
the setting existed the window was a fixed thirty seconds; setting it to
30 restores that. Keep it above about a minute in production. What matters
is the gap between an operation erroring and the next look at it: a
dependent operation re-checks its dependencies at least every 15 seconds
while it waits, and a client polls on its own interval. An errored operation
removed inside that gap makes the dependent cancel for a missing dependency
rather than abort for a failed one, and gives the client a 404 rather than
the error. A minute covers both with margin; how long the dependent has
already been waiting does not matter.

`error` is **not** a final state for most types, and which types treat
it as one is a decision per type, recorded in `final_object_states()`
in `shakenfist/constants.py`. An errored `instance`, `network`,
`networkinterface` or `node` is an object an operator is expected to
look at and may recover -- `sf-ctl return-node-to-service` returns an errored
node to service -- and for a node or a network the object is still
holding real resources, so sweeping it would remove a live object and
not merely the evidence. An errored `blob` has partial files on disk
which only a move to `deleted` removes, so hard deleting its row would
turn a row leak into a disk leak. An errored `artifact` still resolves
by name, which is how a user sees why their fetch failed. And the
sidechannel daemon depends on an errored `agentoperation` persisting,
because it resolves an operation whose executor died as errored rather
than expired precisely so that case is still readable.

The consequence of those exclusions is that an object of those types
which reaches `error` and is never deleted keeps its `object_states`
row indefinitely. That is deliberate, and the way to reclaim one is to
delete the object.

- **`DELETED_OBJECT_SWEEP_SECONDS`** — the time budget of each pass
  (default `20`). Reading the sweep's work counts against it: no read
  starts once the budget is spent, and the next pass begins with the types
  this one did not reach. It caps the work rather than spending it, so a
  pass with nothing to delete finishes at once. It is a ceiling for a slow
  database tier rather than the way to set the drain rate.
- **`DELETED_OBJECT_SWEEP_MAX_OBJECTS`** — the most objects one pass takes
  (default `100`). With a pass every minute this is the drain rate knob:
  raise it to drain a large backlog faster, watching the load on the
  database tier as you do, and lower it to reduce that load. An object
  taken is either hard deleted or found no longer eligible.
- **`DELETED_OBJECT_BATCH_SIZE`** — how many objects of one type the sweep
  takes at a time (default `25`, at most `1000`). Larger batches mean fewer
  commits for the same number of objects, but longer transactions. The
  sweep moves on to the next type with work after each batch.

A pass is registered every 30 seconds but the cluster maintenance loop
runs due jobs once a minute, so in practice a pass runs on every
maintenance pass, once a minute.

Twenty-five object types are hard deleted in batches, many to a single
database transaction. The same RPC carries every other hard delete of
those types too, such as a namespace's keys going with it, one
transaction per object rather than one commit per table. Instances,
namespaces and namespace claims are hard deleted one at a time, because
their hard delete does more than remove rows keyed on the object (an
instance releases its placement, and a namespace cascades to what it
owns). Nodes are not swept at all: a decommissioned node keeps its rows
on purpose, so the sweep has nothing it could do with one, and it is
excluded from the sweep's object types and from the backlog gauge below.
An older `sf-database` which does not have the batch RPC still
works: each daemon notices, logs a warning, and hard deletes one object
at a time, asking again every five minutes. That is slower, which is why
`sf-database` should be upgraded before `sf-cluster`.

The sweep's work is a list of uuids per object type. Each list is a page
of up to 500 uuids, read in primary key order with the age filter applied
database-side, and a type is read again only when its own list runs out. A
type whose list has been read to the end, including one with nothing to
delete, is not read again for five minutes, so an object whose hard delete
fails every time is retried every five minutes rather than every pass.
Each failure is logged at ERROR and counted with the `failed` outcome
below. The sweep takes a turn from each type with work in turn, and a
turn is up to `DELETED_OBJECT_BATCH_SIZE` (25) of that type's entries:
one transaction for a type hard deleted in batches, and one object at a
time, each hydrated as it is reached, for a type which is not. It
remembers its place between passes, so neither a large backlog in one
type nor a single failing object can stop the others.

#### Draining a backlog

A cluster which has never run the sweep at this pace, or which was down
for a while, can have a large backlog. To tell whether you have one, set
the backlog gauge beside the rate at which objects are being hard
deleted. The first query is how many objects are waiting, by type (the
gauge is published by the elected maintainer only, so read it with `max`,
never `sum`); the second is how many the sweep removed over the last day:

```
max by (object_type) (cluster_deleted_object_backlog)
sum by (object_type) (increase(cluster_deleted_object_seconds_count{outcome="hard_deleted"}[1d]))
```

A backlog many times larger than a day's hard deletes, and not shrinking,
is one the default will not clear in useful time.

To size the cap, work in a day. The sweep runs one pass a minute, so its
capacity is `DELETED_OBJECT_SWEEP_MAX_OBJECTS` times the passes in a day,
about 1,400 (a little under, as a pass can be skipped) — or what
`DELETED_OBJECT_SWEEP_SECONDS` allows a pass to finish, whichever is
lower. The arithmetic below is the first of those, which holds while
passes finish inside their budget; past roughly 400 objects a pass they
do not, and [raising the budget with the
cap](#when-the-budget-and-not-the-cap-is-the-limit) is the rest of the
job. Objects keep arriving while it works, so what drains the backlog is
the capacity less the arrivals:

* arrivals a day are the hard deletes in the day plus the change in the
  backlog over the same day;
* net drain a day is capacity minus arrivals;
* days to drain is the backlog divided by the net drain.

As an example only, one busy cluster had a backlog of 1.59 million and
about 43,000 arrivals a day. At the default of 100, capacity was about
140,000 a day, a net drain of about 97,000 and so some 16 days to drain.
At 400 the capacity is 560,000 a day, a net drain of about 517,000, and
the drain takes about three days. If the arrivals are higher than the
capacity the backlog cannot shrink at all, whatever else you do.

`DELETED_OBJECT_SWEEP_SECONDS` starts out as a safety limit rather than
a knob. A pass that reaches it stops taking work, so if the database tier
slows down the drain slows itself rather than piling load on it. Raise
the cap in steps, for example doubling it, and hold each step for a day
before the next. Apply a new value with:

```
sf-ctl set-config DELETED_OBJECT_SWEEP_MAX_OBJECTS 400
```

followed by a restart of `sf-cluster` on every node, because cluster
configuration is read at start.

While a step runs, watch for the database tier paying for it. Compare
each reading with the same query before the change (add `offset 7d`, or
whichever delay reaches back to before it):

* Commits per second on MariaDB. A drain adds roughly one commit per
  batch, so this should rise by a few a second rather than doubling:

  ```
  sum(rate(mysql_global_status_commands_total{command="commit"}[1d]))
  ```

* The wall time of a batch hard delete, by type, which should stay close
  to its earlier value:

  ```
  sum by (object_type) (rate(cluster_deleted_object_batch_seconds_sum[1d]))
    / sum by (object_type) (rate(cluster_deleted_object_batch_seconds_count[1d]))
  ```

* The cost of a single object, by type, which matters for the types hard
  deleted one at a time (namespaces, instances and namespace claims) and
  is the mean seconds per hard delete query given under
  [Watching for sweeps that silently do nothing](#watching-for-sweeps-that-silently-do-nothing).
* InnoDB row lock waits, which should not climb with the cap:

  ```
  sum(rate(mysql_global_status_innodb_row_lock_waits[1d]))
  ```

* Restarts of the database processes outside a deploy, in the last day.
  Adjust the `job` label to however you scrape `sf-database`:

  ```
  changes(process_start_time_seconds{job="shakenfist-database"}[1d])
  ```

  A watchdog abort of a gateway in its log is the same signal.
* Which limit is ending a pass, from the `stopped_by` field of the
  per-pass log line described below. If passes regularly report
  `budget`, the time budget and not the cap is limiting the drain, and
  raising the cap further will not help: see [when the budget and not
  the cap is the limit](#when-the-budget-and-not-the-cap-is-the-limit).

Also watch whatever alerting you already have on workloads which depend
on the database tier. If any signal worsens, hold the cap where it is for
another day, or put it back to the previous value, rather than raising
it again.

#### When the budget and not the cap is the limit

A cap raised well above the default stops being what limits the drain.
Measured on a busy cluster at a cap of 400 and the default 20 second
budget, the median pass used 15.9 seconds of it, the ninetieth percentile
exceeded it, and 344 of 1,319 working passes — 26% — ended on the budget
rather than on the cap. That sweep managed 5.8 hard deletes a second
against the 6.67 the cap allowed.

Each pass says which limit ended it, in the `stopped_by` field of its log
line:

* `cap` — the pass took `DELETED_OBJECT_SWEEP_MAX_OBJECTS` entries, so
  raising the cap drains faster.
* `budget` — the pass ran out of time, so raising the cap alone changes
  nothing and `DELETED_OBJECT_SWEEP_SECONDS` is what to raise. The sweep
  runs once a minute, so a budget well under 60 seconds leaves room; a
  budget at or above the cadence means passes overlap their slot, which
  is not what this knob is for.
* `empty` — no type had work left, so the sweep is bound by arrivals and
  neither limit is doing anything.
* `unavailable` — the database tier failed part way through the pass.

Count them over a day to decide, rather than reading one pass:

```logql
sum by (stopped_by) (count_over_time(
  {job="shakenfist", daemon="sf-cluster"}
    |= "per-deleted-object queue" | json [1d]))
```

Do not try to answer this from the elapsed time instead. A pass's reads
are charged against the budget but are not included in its
`elapsed_seconds`, so a pass the budget ended logs a time below the
budget by the cost of its reads. The `fill_seconds` and `budget_seconds`
fields on the same line are the rest of that arithmetic.

Once the backlog is gone, put the cap back. At steady state the sweep is
bound by arrivals, not the cap, so a cap above the arrival rate changes
nothing except how large a burst one pass will take.

### Watching for sweeps that silently do nothing

Every sweep in the cluster daemon starts by reading a work list, and a
sweep that cannot read its work list does nothing at all — no error, no
backlog drained, and nothing else retries on its behalf. That is how a
`node_inst_op` backlog grew until its own reply became too large to read
(#3638). The daemon therefore counts consecutive failed work-list reads:

- **`cluster_sweep_work_list_failure_streak`** — a gauge on
  `CLUSTER_METRICS_PORT`, labelled by `sweep` (`per_blob`,
  `per_instance`, `per_deleted_object`, `reconcile_orphans`,
  `unclaimed_work_items`) and
  `object_type`. It is the count of consecutive passes that could not
  read that work list, and is reset to zero by the first successful
  read.

The gauge describes elected-leader work, so only the node currently
holding the cluster maintenance lock publishes it; a node that loses the
election drops the label sets entirely rather than freezing them at
their final value, so a stale non-zero reading cannot outlive the
leadership it describes.

A label set appears only once that sweep has failed a read at least
once, so a healthy cluster exports no samples for this gauge at all, and
a sweep that has since recovered reads zero. Do not build an `== 0` or
`absent()` check on it, and do not read an empty query result as a
broken metric — that is what a cluster with nothing wrong looks like.
The same applies immediately after a leadership change, which drops the
label sets. A sample alert:

```
max by (sweep, object_type) (cluster_sweep_work_list_failure_streak) > 2
```

Two consecutive failures is noise (a database gateway restart lands
inside a single pass); a streak that keeps climbing means that sweep has
stopped running, and its backlog is growing. Check the cluster daemon
log for `could not read its work list` to see which shape of failure it
is — an unreachable database tier, or a reply too large for the client's
receive cap.

Orphan reconciliation can stop for a second reason that the streak
above cannot see. Before repairing a zombie it reads whether that
object is still live, and a failed liveness read ends the pass for that
object type without writing anything. The work-list read is what found
those zombies, so it succeeded, and the streak above has just been
reset to zero by it — a reconciler that repairs nothing hour after hour
would otherwise be completely silent. Two further metrics cover it,
both published by the elected cluster maintainer only:

- **`cluster_zombie_liveness_failure_streak`** — a gauge on
  `CLUSTER_METRICS_PORT`, labelled by `object_type`: consecutive passes
  that stopped before repairing that type's zombies because a liveness
  read found the database tier unavailable. Reset to zero by the next
  pass that reads the type's work list and does not stop on it —
  including one which finds no zombies left, so a row an operator hard
  deleted clears the alert — and dropped on a leadership change, with
  the same consequences for alerting as the gauge above.
- **`cluster_zombie_liveness_errors_total`** — a counter on
  `CLUSTER_METRICS_PORT`, labelled by `object_type`: liveness reads
  that failed for any other reason, such as a row the object model
  cannot parse. One of these costs only its own object, and the pass
  carries on — but nothing resolves it on its own, the object stays a
  candidate, and it will fail the same way every hour for as long as
  the row is that shape. A rate that is flat and non-zero is a row
  somebody has to look at; the cluster daemon log names it.

Sample alerts, the first with the same threshold as the work-list
streak and for the same reason, the second firing on any increase over
a window longer than the hourly pass:

```
max by (object_type) (cluster_zombie_liveness_failure_streak) > 2
```

```
sum by (object_type) (increase(cluster_zombie_liveness_errors_total[3h])) > 0
```

A deleted-object sweep which reads its work list fine can still fall
behind, so three further metrics say how far behind it is and what each
object costs. All are published by the elected cluster maintainer only.

- **`cluster_deleted_object_backlog`** — a gauge on
  `CLUSTER_METRICS_PORT`, labelled by `object_type`: the number of
  objects in a final state. It is counted hourly, with no age filter, so
  it includes objects still inside their grace period and is a little
  higher than what the sweep could delete right now. Every type the sweep
  takes is published, zeros included, so an alert can rely on the series
  existing. There is no `node` series, because nodes are never hard
  deleted and so are not swept; a backlog nothing drains would read as a
  type permanently behind.
  A count that fails drops that type's series until the next hour's count
  succeeds, and these counts are not covered by the failure streak gauge
  above, so alert on
  `absent(cluster_deleted_object_backlog{object_type="..."})` for a type
  you need watched. Like the failure streak gauge it is dropped when the node loses the
  election, and a new maintainer publishes it within an hour of being
  elected, so do not read a gap in that window as a broken metric. A
  backlog which grows hour over hour means the sweep is not keeping up
  with arrivals.
- **`cluster_deleted_object_seconds`** — a histogram on the same port,
  labelled by `object_type` and `outcome`, observed once per dequeued
  entry. The outcomes are:
  - `gone`: the object row was already hard deleted by something else.
  - `not_final`: the object was no longer in a final state when the
    entry was reached, so it was left alone.
  - `too_young`: the object is in a final state but has not yet been
    there for its grace period.
  - `skipped`: an entry of a batch which was left alone. A batch checks
    eligibility in the same transaction as the delete and cannot say
    whether the object was gone, no longer in a final state or too young.
    `gone`, `not_final` and `too_young` are therefore seen only for types
    hard deleted one at a time.
  - `hard_deleted`: the object was hard deleted.
  - `failed`: an exception was raised, which costs only that one entry.
  An entry of a batch is observed with an equal share of the batch's wall
  time, so the counts and sums mean the same whichever way a type is
  deleted.
- **`cluster_deleted_object_batch_seconds`** — a histogram on the same
  port, labelled by `object_type`: the wall time of each batch hard
  delete call. Dividing the entries observed by the number of batches
  gives the mean batch size.
- **`database_client_rpc_seconds`** — a histogram from the shared
  database client, labelled by `sweep`, `object_type` and `operation`
  (the RPC name). It is observed only while a timing scope is active,
  which today is only the deleted-object sweep (`sweep` is
  `per_deleted_object` for processing an entry, `per_deleted_object_fill`
  for reading a page of work, or `deleted_object_backlog` for the
  hourly count), so most daemons export no samples for it. Each
  observation is the wall time of one call including its retries, and
  failed calls are observed too. `DeleteObjectEvents` is not retried,
  so each of its observations is a single attempt. Subtracting its
  `_sum` from `cluster_deleted_object_seconds`'s `_sum` gives the time
  spent outside the database.

The per-pass log line `Processed N items from per-deleted-object queue`
also carries structured fields: a count for each outcome, the number of
entries still held for later passes across all types (`remaining`), the
number added by this pass's reads (`filled`), the number processed
(`total`), which limit ended the pass (`stopped_by`: `cap`, `budget`,
`empty` or `unavailable`), the seconds the reads took (`fill_seconds`),
the pass's whole budget (`budget_seconds`) and the seconds spent
processing (`elapsed_seconds`). `elapsed_seconds` is the processing
alone: `fill_seconds` is also charged against `budget_seconds`, so the
two have to be added before comparing with the budget.

A pass whose reads cannot reach the database logs `Skipping
per-deleted-object drain, database unavailable during the fill` and then
drains nothing at all, so no `Processed` line follows it. A missing
`Processed` line is that, and not the sweep having died: the first read
of every entry would spend a whole retry budget against a tier which has
just failed one and fail anyway, so the pass gives up and whatever it
did read waits for the next one. A pass which reached the tier and then
lost it mid-drain does log a `Processed` line, with `stopped_by` reading
`unavailable`.


Mean seconds per hard delete, by object type:

```
sum by (object_type) (rate(cluster_deleted_object_seconds_sum{outcome="hard_deleted"}[24h]))
  / sum by (object_type) (rate(cluster_deleted_object_seconds_count{outcome="hard_deleted"}[24h]))
```

The backlog trend across all types, in objects per day. A positive
value means the sweep is falling further behind:

```
deriv(sum(cluster_deleted_object_backlog)[1d:1h]) * 86400
```

Days behind, by object type: the backlog divided by a day's arrivals,
where arrivals are the hard deletes over the day plus the change in the
backlog over the same day. A type over 1.0 is behind the bound of a day,
meaning it would take more than a day to clear what has built up even if
arrivals stopped. The backlog is counted hourly, so a ratio taken from a
type with very few arrivals a day means little, and a type missing from
the result had no sample a day ago, which happens for the hour after a
leadership change:

```
max by (object_type) (cluster_deleted_object_backlog)
  / (
      sum by (object_type) (increase(cluster_deleted_object_seconds_count{outcome="hard_deleted"}[1d]))
      + (
          max by (object_type) (cluster_deleted_object_backlog)
          - max by (object_type) (cluster_deleted_object_backlog offset 1d)
        )
    )
```

The RPCs which take the most total time, by object type:

```
topk(20, sum by (object_type, operation) (rate(database_client_rpc_seconds_sum[24h])))
```

Two related skips have no metric of their own and are visible only in
logs. The cleaner's blob maintenance pass skips reclaiming disk on that
node when either of its two reads fails — grep for `could not read the
active blob list` or `could not read this node's blob locations` — and
`sf-cleaner` exports no Prometheus endpoint today. The cluster daemon's
`_cluster_wide_cleanup()` logs when it degrades to skipping just its
blob section while continuing the rest of the pass.

An hourly orphan reconciliation sweep handles rows the state-driven
iterators cannot see:

- **Phantoms** — `object_states` rows whose static-values row is gone
  (for example after a partially failed hard delete). These are deleted
  database-side, guarded by a one hour minimum row age so objects
  mid-creation are never raced. Orphaned `artifact_attributes` rows are
  removed the same way.
- **Zombies** — static-values rows with no `object_states` row
  (for example after a crash between static-row creation and the first
  state write). Once a zombie has been observed on two consecutive
  sweeps it is repaired by writing a state row. By default that row is
  `deleted`, after which the regular deleted-object sweep hard deletes
  it. A namespace key, trusted issuer or mapping rule whose attributes
  row is present is instead repaired to `created`, because its
  authentication read path honours it without a state row and deleting
  it would silently revoke a working credential (issue 3836). If the
  liveness read fails because the database is unavailable, nothing is
  written, the pass stops, and the zombie is retried on the next pass
  — which begins at the zombie after the one that stopped this one, so
  a single unreadable row cannot hold up its whole object type. Such a
  stop is counted by `cluster_zombie_liveness_failure_streak`, above.
  Node and namespace objects are never auto-repaired.

Both sweeps log what they remove, and zombie repairs also emit an audit
event against the repaired object, which says which state it was
repaired to.

Cluster operation targets are stored separately because:

- **Per-target ordering of live operations**: Every operation enqueued against
  an object creates a row, giving the operations in flight (and those that
  finished in the last half minute) per target. The row is deleted when its
  operation is hard-deleted, so this is not a long-term history
- **Automatic ordering**: AUTO_INCREMENT sequence_number replaces the implicit
  dependency chain traversal
- **Indexed queries**: Efficient lookups for "latest operation on this instance"
  and "all operations on this object in order"

Target rows live only until their operation is hard-deleted. A finished
operation is eligible for removal `CLUSTER_OPERATION_RETENTION` seconds
after it goes terminal and is removed by the
[deleted-object sweep](#the-deleted-object-sweep), so the table holds
in-flight operations plus recently finished ones. As a backstop
for rows that outlive their operation, the table is also bounded by a
periodic prune in the cluster daemon (alongside the existing
`delete_stale_transfers` cleanup).
The cluster daemon runs cluster-wide cleanup under `ClusterLock` election,
so the prune naturally runs from a single node at a time. The prune
removes rows whose `created_at` is older than
`CLUSTER_OPERATION_TARGET_RETENTION` seconds **and** whose operation is not
currently in an active state (`queued`, `preflight`, or `executing`) in
`object_states`. Operations still in flight are never pruned regardless of
age. Set `CLUSTER_OPERATION_TARGET_RETENTION` to 0 to disable pruning
entirely (the default is 7 days).

#### Cluster Operation Target Tracking

The `cluster_operation_targets` table holds one row per (operation, target
object) pair. Each row carries the target's object type and UUID, plus the
`operation_uuid` and an `AUTO_INCREMENT` `sequence_number` that gives
total ordering per target. The table is at schema v3.

Since v3 each row also carries an `observational` column
(`BOOLEAN NOT NULL DEFAULT 0`). It is set when the operation is enqueued,
from the operation's tasks, and is true only when the operation merely
observes its targets (for example a periodic statistics or checksum sweep)
rather than changing them. Every row of an operation carries the same value.
Rows written without the column, including those from daemons that predate
v3, default to `0` (mutating). The table's lookup index `idx_cot_target`
covers `(target_object_type, target_uuid, observational)`; its first two
columns still serve readers that do not filter on the flag.

Two query shapes are exposed to the rest of the system:

- **`get_latest_cluster_operation_target`**: returns the highest-sequence
  mutating row for a given `(object_type, uuid)` pair, regardless of state. Used
  by the `last_cluster_operation` property and `external_view()`
  projections to provide the familiar "which op ran last?" answer.
  Observational rows are ignored, so a background sweep never becomes
  an object's last operation.
- **`has_pending_cluster_operation_target`**: returns `True` if any mutating
  row for the object references an operation whose state is `queued`,
  `preflight`, or `executing`. Used by `Network.is_okay()` and any other
  gate that must defer while work is in flight. Because it checks all
  rows rather than only the latest one, a later terminal operation cannot
  mask an earlier in-flight one. Observational rows are ignored here too,
  so a background sweep never makes an object look busy.

Rows are written automatically by `enqueue_cluster_operation`; operators
do not need to manage them. Normally a row is removed when its operation is
hard-deleted: a finished operation is eligible for removal
`CLUSTER_OPERATION_RETENTION` seconds after it goes terminal and is removed
by the
[deleted-object sweep](#the-deleted-object-sweep). The
cluster daemon's prune, performed under `ClusterLock` election via
`_direct_delete_stale_cluster_operation_targets`, is a backstop: rows older
than `CLUSTER_OPERATION_TARGET_RETENTION` (7 days by default) whose
operation has reached a terminal state are removed; in-flight operations are
never pruned. The by-target listing (`GET /clusteroperations?target_*`)
still reports observational operations, with an `observational` key per
operation.

#### Blob Container Tables

| Table | Purpose |
|-------|---------|
| `blob_entries` | Named members of a blob container: a name, in one namespace's view, for a byte range of one blob which is also held as another blob |
| `blob_chunks` | The ordered list of blobs which make up a composite blob's bytes |

**There is no way to create a row in either table yet**: no API call, client
command or background job writes one, so expect both to be empty.

A row naming a blob as a member or a chunk
[counts as a reference to it](../developer_guide/subsystem_internals.md#blob-containers),
so it keeps that blob from being reaped. Rows are removed as follows:

* An entry goes when either its container blob or its member blob is deleted.
* A chunk row goes only when the composite blob it describes is deleted.
* A namespace's entries go when the namespace is *hard* deleted. That is not
  when you delete the namespace through the API, but when the
  [deleted-object sweep](#the-deleted-object-sweep) later reaps it. Until
  then the entries remain, and so do the members they hold alive.

Two settings limit what one namespace may have extracted from one blob, and
`0` disables either:

| Setting | Default | Limits |
|---------|---------|--------|
| `BLOB_EXTRACT_BYTES_MULTIPLE` | 2 | The total size of the members, as a multiple of the container's size. A member with several names is counted once |
| `BLOB_EXTRACT_MAX_ENTRIES` | 500 | The number of names |

The byte budget is spent permanently for as long as the container lives: there
is no verb that deletes a single entry, and an entry keeps its member alive, so
raising the multiple is the only way to give a namespace more room in a
container short of deleting the container or hard deleting the namespace. A
blob with no recorded size, or a size of 0, refuses every extraction at the
`container` or `range` stage whatever the budget setting, so setting
`BLOB_EXTRACT_BYTES_MULTIPLE` to 0 does not unblock it.

#### Per-Type Static Value Tables

Each concrete object type that is migrated gets its own table for static
values (immutable data set at creation time):

| Table | Object Type | Fields |
|-------|-------------|--------|
| `uploads` | Upload | uuid, node, created_at, version |
| `dnsmasq` | DnsMasq | uuid, namespace, owner_type, owner_uuid, provide_dhcp, provide_dns, version |
| `blobs` | Blob | uuid, modified, fetched_at, version |
| `nodes` | Node | uuid, fqdn (unique index), ip, version |
| `namespaces` | Namespace | name (VARCHAR PK), version |
| `namespace_keys` | NamespaceKey | uuid, namespace, name, version. UNIQUE index on (namespace, name), which also serves the per-namespace listing |
| `trusted_issuers` | TrustedIssuer | uuid, name, version |
| `mapping_rules` | MappingRule | uuid, namespace, name, version |
| `artifacts` | Artifact | uuid, artifact_type, source_url, name, namespace, version |
| `network_interfaces` | NetworkInterface | uuid, network_uuid, instance_uuid, macaddr, ipv4, order, model, version. UNIQUE indexes on (macaddr, active, network_uuid) and (instance_uuid, order, active); see [Network interface uniqueness](#network-interface-uniqueness) |
| `ipams` | IPAM | uuid, namespace, network_uuid, ipblock, version |
| `networks` | Network | uuid, name, namespace, netblock, provide_dhcp, provide_nat, provide_dns, vxid (unique), egress_nic, mesh_nic, version |
| `agent_operations` | AgentOperation | uuid, namespace, instance_uuid (indexed), commands (JSON list), depends_on (JSON list), runs_after (JSON list), deadline (nullable), progress_timeout (nullable), version |
| `instances` | Instance | uuid, cpus, disk_spec (JSON), memory, name, namespace (indexed), requested_placement (JSON), ssh_key, user_data, video (JSON), uefi, configdrive, nvram_template, secure_boot, machine_type, side_channels (JSON), version |

These tables use the object's UUID as the primary key, except for
`namespaces` which uses the namespace name (a string) as its primary key.

##### Network interface uniqueness

`network_interfaces` carries two UNIQUE indexes: a MAC address is unique on
its network, and a device index (`order`) is unique on its instance. Both
include `active`, a server-managed flag which is TRUE on a live interface and
NULL once it is deleted. NULLs do not collide in a MariaDB UNIQUE index, so a
deleted interface releases its MAC and its device index immediately rather
than at the end of the cleaner delay, while its row stays for audit.

The MAC can be reused at once. A hot plug's automatically chosen device index
still steps over a deleted row's until the row is reaped, so the indexes of an
instance which has plugged and unplugged interfaces are sparse.

#### Per-Type Attribute Tables

Mutable attributes that are specific to an object type are stored in
dedicated attribute tables:

| Table | Object Type | Key Fields |
|-------|-------------|------------|
| `blob_attributes` | Blob | uuid, size, info, last_used, retention |
| `node_attributes` | Node | uuid, last_seen, installed_version, roles, versions, metrics. Daemon registration and per-daemon state both live in `node_daemon_states` since v19 -- a registration *is* a row there -- so the legacy `daemons` and `daemon_states` JSON columns on this table are no longer read or written. Instance placement lives in `object_references` as `instance_location` rows since `object_references` schema v3; the dual-write and the union into reads have been removed. All three legacy JSON columns (`daemons`, `daemon_states`, `instances`) remain in place (nullable, unread) as a rollback fallback, and are dropped together in a later release |
| `namespace_attributes` | Namespace | name, trust (JSON). Keys live in `namespace_keys` / `namespace_key_attributes` since the v2 `namespace_keys` migration; the legacy `keys` JSON column was dropped by this table's v3 migration |
| `namespace_key_attributes` | NamespaceKey | uuid, key (base64 encoded bcrypt hash), nonce, expiry (nullable epoch seconds), scopes (nullable JSON list), provenance (nullable JSON dict) |
| `trusted_issuer_attributes` | TrustedIssuer | uuid, issuer_url (VARCHAR(1024) since v3), jwks_uri (nullable since v2, VARCHAR(1024) since v3), audience (VARCHAR(1024) since v3), authorization_endpoint (nullable LONGTEXT), token_endpoint (nullable LONGTEXT), device_authorization_endpoint (nullable LONGTEXT), client_id (nullable), oidc_scopes (nullable, space separated), discovered_at (nullable epoch seconds) |
| `mapping_rule_attributes` | MappingRule | uuid, issuer, bound_claims (JSON dict), scopes (JSON list), key_ttl, key_name_prefix |
| `artifact_attributes` | Artifact | uuid, max_versions, shared, highest_index, fetch_progress (BIGINT, bytes received by the external fetch most recently in flight for this artifact; added in v3) |
| `artifact_indexes` | Artifact | artifact_uuid + index_number (composite PK), blob_uuid |
| `network_interface_attributes` | NetworkInterface | uuid, floating_address |
| `network_attributes` | Network | uuid, floating_gateway, hosteddns (JSON dict) |
| `agent_operation_attributes` | AgentOperation | uuid, results (JSON dict), last_progress (nullable), attempts, expiry_reason (nullable), dependency_failure (nullable JSON dict), dependency_wait_started (nullable) |
| `instance_attributes` | Instance | uuid, placement (JSON), power_state (JSON), ports (JSON), enforced_deletes (JSON), block_devices (JSON), agent_state (JSON), agent_attributes (JSON), agent_operations (JSON), kvm_pid, error_message, vsock_cids (JSON dict) |

Node attributes consolidate observed state, roles, daemons and versions
into a single row.

Namespace attributes hold trust (namespace trust relationships).
Authentication keys were on this row too until the v3 migration dropped
the column; they are their own objects.

Because these tables pack several logically independent attributes into
one row, every updater passes a field mask naming exactly the columns it
changed (see `update_*_attributes` in `shakenfist/mariadb.py`). Full-row
read-modify-write cycles are reserved for row creation and schema
upgrades: with concurrent writers on different nodes, an unmasked write
pushes a stale snapshot of the other columns over any update committed
since the writer read the row (a cross-attribute lost update).

An agent operation's `deadline` and `progress_timeout` are the caller's
timing intent, fixed at submission time. Three values are possible in
each column and they mean three different things:

- **NULL** — no client intent was recorded, so the server default
  applies. This is what a row written before deadlines existed looks
  like, and what a row written by a not-yet-upgraded API node during a
  rolling upgrade looks like. It does **not** mean "no deadline".
- **0** — the client explicitly asked for none: no wall-clock deadline,
  or the progress timeout disabled.
- **Anything else** — the client's request. `deadline` is an absolute
  unix timestamp, not a duration: the API server computes it at request
  receipt, so queue time and preflight time count against it.
  `progress_timeout` is a number of seconds.

A current API server always writes one of the last two, never NULL: the
caller's `deadline_seconds` and `progress_timeout_seconds` if they sent
them, and otherwise `AGENT_OPERATION_DEFAULT_DEADLINE` (600) and
`AGENT_OPERATION_DEFAULT_PROGRESS_TIMEOUT` (30) applied at request
receipt. The default is applied there rather than left to be resolved
later because a deadline runs from when the request arrived, and only
the API node knows when that was. So a NULL is now diagnostic: it says
the row came from a node which had not yet been upgraded.

An operation whose commands cannot report progress -- anything created
through `/instances/<ref>/agent/execute` -- records a `progress_timeout`
of 0 rather than the default, because a timeout there could never fire
and recording one would describe the operation as something it is not.

`last_progress` is the unix timestamp of the most recent observed
forward progress, NULL when none has been observed, and `attempts`
counts dispatches for the retry bound. `expiry_reason` is NULL until
the operation expires, and then records which budget ran out --
`deadline` or `progress` -- as an enumerated value the external view
surfaces for clients to branch on.

An agent operation may name other agent operations in its `depends_on` and
`runs_after` columns. Both are `LONGTEXT NOT NULL` with a server default of
`'[]'`, so they are never NULL, and an operation which names nothing holds an
empty list. An entry in either is stored as
`{"op_type": "agentoperation", "op_uuid": "...", "settle_seconds": N,
"require_success": true}`. All four keys are present in anything the API
writes, because it normalises every edge through its schema model before
storing it, and `settle_seconds` and `require_success` are `null` when the
caller asked for neither a settle delay nor the dependency's commands to have
succeeded. A reader should still treat either as `null` when absent, since a
row this API did not write -- a hand-edited one, or one written before the
key existed -- can lack it. The reverse does not hold: an edge is validated
against its schema model when the row is read as well as when it is written,
and that model refuses a key it does not know, so a node still running an
older release cannot read an edge carrying a key added after it. Finish a
rollout before a client starts sending a newly published edge field --
`require_success` is the first one this has applied to.
`dependency_failure` is NULL
unless a `depends_on` dependency failed and caused this operation to be
aborted, and it is the sidechannel dispatcher which writes it when the
operation reaches the head of its instance's queue. `dependency_wait_started`
is NULL for an operation which was never blocked on a dependency, and
otherwise the wall-clock time of the first dispatcher pass which found it
blocked. It is never moved forward while one attempt is being evaluated,
because it anchors the `AGENT_OPERATION_DEPENDENCY_WAIT` budget and a second
write would restart it, but it is cleared back to NULL when a retry requeues
the operation, so the next attempt is allowed the whole budget -- see
[retry and attempts](../developer_guide/agent_operations.md#retry-and-attempts).
It is not part of the API view.

The anchor is written with a single-field mask, and a database tier which has
not yet reached attributes version 6 does not know the field, so during an
upgrade in which the hypervisors are ahead of the database the write fails. A
dependency-blocked operation then holds at the head of its queue instead of
accruing budget towards an abort, which is the safe direction and clears
itself once the database tier catches up -- and it is one more reason the
database tier is upgraded first. See
[the API reference](../developer_guide/api_reference/instances.md#agentdependency)
for the shape a caller sends and for what the two columns mean, and
[the agent operations model](../developer_guide/agent_operations.md) for how
the stored edges are evaluated.

The edges are written to MariaDB by `sf-database`, while the capability
token which tells a client the parameters exist is advertised by `sf-api`.
Upgrade the database tier before the API tier. A new `sf-api` talking to an
older `sf-database` will accept an operation carrying edges, answer 200, and
store it with empty edge lists, because the fields the newer API sends are
unknown to the older service and are dropped: the record is lost rather than
merely unevaluated, and nothing on the wire reports it. The table version
check `sf-database` makes at startup guards the schema, not the vocabulary of
the service in front of it.

`deadline` and `progress_timeout` are enforced: an operation which
outlives either moves to the terminal `expired` state, checked at
dequeue, during preflight and in the sidechannel executor. A NULL
`deadline` has no request receipt time to anchor its default against,
so it is anchored on the current state's transition time instead, which
means a legacy row's budget restarts at each transition. `attempts`
counts dispatches against `AGENT_OPERATION_MAX_ATTEMPTS`, and is what
the retry decision reads. `last_progress` is diagnostic rather than
load bearing: the progress timeout is enforced against a value the
executor holds in memory and moves on every observed reply, and the
column is a throttled copy of it -- written at most once every ten
seconds so a fast chunk stream does not become one attributes write per
chunk -- which the external view publishes so a wedged transfer can be
told from a slow one through the API. Nothing enforces against the
column, the executor reaper does not read it at all, and anything which
started to would inherit the throttle's slack as a source of false
stalls. See
[Agent Operations](agent_operations.md) for what an operator sees as a
result of any of this.

Namespace keys used to be anonymous entries inside that row's `keys`
JSON dict. They are now objects in their own right, so that a key can
carry an expiry, be listed, reaped, and (in a later release) scoped.
The static row is one per key, and the hash and nonce live in the
attribute row because rotating a key replaces both.

Version 2 of `namespace_keys` is a one-shot data migration rather than
a schema change: `sf-ctl ensure-mariadb-schema` reads every
`namespace_attributes.keys` blob and fans each `nonced_keys` entry out
into a static row, an attribute row, and an `object_states` row in
state `created`. Hashes, nonces and expiries are copied verbatim, so
tokens issued before the upgrade keep working; scopes and provenance
are NULL. Expired keys are migrated too and removed by the reaper on
its next pass. The migration is idempotent — keys which already have a
row are skipped — so it is safe to re-run. It records version 2 only
once it has checked its own work: if any key with a hash and a nonce
still has no `namespace_keys` row, the table stays at version 1 and
the next run copies it.

Version 3 of `namespace_attributes` then drops that JSON column. It
had no reader but the migration above, and what it held was a second
copy of live bcrypt hashes and nonces sitting at rest — so the two
could disagree, and anybody reading the schema had to work out which
was authoritative. `sf-ctl ensure-mariadb-schema` runs the
`namespace_keys` fan-out before this drop, in that order, so a cluster
upgrading from before first-class keys copies them out of the column
before it goes. The drop trusts the `namespace_keys` version stamp
rather than the order: it refuses while that table is below version 2,
and it does not repeat the fan-out. Once keys are served from the new
tables, a key left only in the column has been revoked since, and
copying it back would revive a revoked credential. A drop which fails
leaves the table at version 2 and
the command exits non-zero rather than reporting a column gone which
is still there; re-run it.

The consequence to know before upgrading is about rolling *back*.
While the column survived, a rollback to a pre-first-class-keys
release revived it, so keys which predated that migration kept
working and only keys created or rotated since were lost. Once
version 3 has run there is no column to revive: a rollback to a
release that reads it finds **no keys at all** for every namespace,
and `POST /auth` refuses every credential until a key is created
again on the rolled-back release. Rolling back across this migration
is therefore a credential event, not an inconvenience. The blast
radius is the same shape as the `node_daemon_states` precedent, one
step further on.

#### Federation Abuse Resistance Tables

Two tables in the federated exchange and human login paths hold no
objects at all. They exist to make unauthenticated endpoints safe to
expose, so they are plain tables with no UUID, no state and no
attribute row:

| Table | Purpose | Fields |
|-------|---------|--------|
| `federation_replay` | One row per identity token and the thing it was spent on -- a mapping rule for an exchange, a trusted issuer for a human login -- so neither can be claimed twice | token_id + rule_uuid (composite PK, holding whichever of the two applies), expires_at (indexed) |
| `federation_rate_limits` | Attempts per source address per minute | source + window_start (composite PK), attempts, window_start (indexed) |

Both grow with traffic rather than with the size of the cluster, and
both are swept by the cluster daemon: `reap_federation_replay` removes
rows whose `expires_at` has passed (a token that can no longer be
validated cannot be replayed, so the record has no further use), and
`reap_federation_rate_limits` removes closed counting windows. Neither
needs operator attention; the reaper counters are visible on the
database daemon's metrics port.

#### Node Identity and UUID Persistence

Each node in the cluster is assigned a real UUID (UUID version 4) when it
first registers with the cluster. Previously, nodes used their FQDN as a
fake UUID, but all nodes now have proper UUIDs stored in the `nodes`
MariaDB table with the FQDN as a separate uniquely-indexed column.

To avoid an FQDN-to-UUID database lookup on every daemon startup, the
node UUID is persisted locally to `{STORAGE_PATH}/node_uuid` (typically
`/srv/shakenfist/node_uuid`). On subsequent daemon starts, the UUID is
read from this local file for a direct database lookup by primary key.

The node UUID can also be set explicitly via the `SHAKENFIST_NODE_UUID`
environment variable or the `NODE_UUID` configuration field, which takes
precedence over the local file. This is useful for disaster recovery
scenarios where local storage has been lost but the node's UUID is known.

The lookup precedence order is:

1. `NODE_UUID` configuration field / `SHAKENFIST_NODE_UUID` environment
   variable
2. Local file at `{STORAGE_PATH}/node_uuid`
3. FQDN-based lookup in the `nodes` table (fallback)

If the persisted UUID does not match the current node's FQDN, it is
ignored and the FQDN-based fallback is used. This guards against stale
UUID files left over from a previous node installation.

#### Attribute Table Pattern

Each attribute table follows the same pattern — typed scalar columns
for hot-path fields, JSON columns for complex structures, and one
indexed FK column per parent — for example:

```sql
CREATE TABLE node_attributes (
    uuid UUID PRIMARY KEY,
    last_seen DOUBLE,
    installed_version VARCHAR(64),
    -- Complex structures as JSON
    roles JSON,
    metrics JSON
);
```

This approach:

- **Avoids wide generic tables**: Each type has exactly the columns it needs
- **Enables proper typing**: Native SQL types instead of JSON everywhere
- **Supports efficient indexes**: Can index frequently-queried columns
- **Keeps queries simple**: No joins needed for common operations

#### Cached Child-UUID Lists Are Not Stored

Cached lists of *child* object UUIDs are deliberately not stored on
the parent attribute table — querying the child table by an indexed
FK column is the source of truth. The last two such caches
(`network_attributes.networkinterfaces` and
`instance_attributes.interfaces`) have been removed, along with
their `add_*` / `remove_*` mutators: the child row is what makes the
association, so writing the list as well was bookkeeping that could
disagree with it. `Network.networkinterfaces` and
`Instance.interfaces` are now properties over
`find_network_interfaces` with the FK filter set, which also removed
an N+1 hydration loop from every caller, and dropping the columns
needed no data migration because every UUID in them was derivable
from `network_interfaces`. `PUSH-AUDIT.md` carries a review bullet
so the pattern is not reintroduced.

`node_attributes.daemons` was the same shape without the foreign key:
a JSON list of the daemons registered on a node, maintained beside the
`node_daemon_states` row that each registration already created. A
registration is now simply the existence of that row, which
`Node.get_registered_daemons()` queries, so the two records can no
longer disagree — they are one record.

### Abstract Base Classes

Abstract base classes like `DatabaseBackedObject` and `ManagedExecutable` do
not get their own tables. Only concrete classes that are actually instantiated
have tables. For example:

- `ManagedExecutable` (abstract) - no table
- `DnsMasq` (concrete, inherits ManagedExecutable) - gets `dnsmasq` table

### Pydantic Models as Schema Source

Each table is defined by a Pydantic model that serves as the single source of
truth:

```python
from typing import Annotated
from pydantic import BaseModel, ConfigDict, UUID4
from shakenfist.schema.sqlalchemy import SQLIndex, SQLNativeUUID

class DnsMasqData(BaseModel):
    """Schema for DnsMasq static values in MariaDB."""
    model_config = ConfigDict(frozen=True)

    uuid: Annotated[UUID4, SQLNativeUUID()]
    namespace: Annotated[str, SQLIndex()]
    owner_type: Annotated[str, SQLIndex()]
    owner_uuid: Annotated[str, SQLIndex()]
    version: int
    provide_dhcp: bool
    provide_dns: bool
```

The table is then generated from this model:

```python
from shakenfist.schema.sqlalchemy import pydantic_to_sqlalchemy_table

table = pydantic_to_sqlalchemy_table(
    DnsMasqData, 'dnsmasq', metadata,
    primary_key_field='uuid', include_id_column=False
)
```

### Adding New Attributes

When adding a new attribute to an object type:

**For shared attributes (DatabaseBackedObject level):**

1. Consider if it belongs in an existing shared table (like `object_states`)
2. If it's a new shared concept, create a new shared table

**For type-specific attributes:**

1. Add the field to the Pydantic model
2. `ALTER TABLE` to add the column (with default if needed)
3. Bump the object's version number
4. Add an upgrade step (can be no-op if column has a DB default)

### Object Version Upgrades

Objects have version numbers that track schema changes. When an object is
read from the database with an older version:

1. **Lazy upgrade**: The `upgrade_pydantic_data()` method applies upgrade steps
2. **Persistence**: If the cluster minimum version equals current version, the
   upgraded data is written back to MariaDB
3. **Background migration**: A future background worker will upgrade objects
   that are never read

This allows rolling upgrades without requiring all objects to be migrated
immediately.

## Schema System

Shaken Fist uses Pydantic models for schema definition. These models serve
multiple purposes:

1. **Validation**: Ensuring data conforms to expected types and constraints
2. **Serialization**: Converting between Python objects and JSON payloads
3. **SQL Generation**: Automatically generating SQLAlchemy tables for MariaDB

### Pydantic Models

Schema definitions live in `shakenfist/schema/`. For example, cluster operations
have their schemas defined in `shakenfist/schema/operations/`.

A typical schema looks like:

```python
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field, UUID4

class model_tasks(Enum):
    verify_size_and_checksum = 1
    ensure_local = 2

class model(BaseModel):
    uuid: UUID4
    node_uuid: str
    blob_uuid: UUID4
    priority: PRIORITY
    request_id: Optional[str]
    tasks: List[model_tasks]
    version: int = Field(ge=1, le=1)
```

### SQLAlchemy Table Generation

The `shakenfist.schema.sqlalchemy` module provides utilities to automatically
convert Pydantic models to SQLAlchemy tables. This keeps the schema definition
in one place and avoids hand-writing SQL.

#### Basic Usage

```python
from shakenfist.schema.sqlalchemy import pydantic_to_sqlalchemy_table
import sqlalchemy as sa

metadata = sa.MetaData()
table = pydantic_to_sqlalchemy_table(
    MyModel,
    'my_table',
    metadata,
    primary_key_field='uuid'
)
```

#### Type Mapping

Python types are mapped to SQL column types:

| Python Type | SQL Type |
|-------------|----------|
| `str` | `VARCHAR(255)`, or `VARCHAR(N)` where the field declares `max_length=N` above 255 |
| `int` | `BIGINT` |
| `float` | `DOUBLE` |
| `bool` | `BOOLEAN` |
| `bytes` | `LARGEBINARY` |
| `UUID` | `CHAR(36)` |
| `Enum` | `VARCHAR(64)` |
| `IPv4Address` | `INET4` (MariaDB-specific) |
| `list`, `dict`, nested models | `LONGTEXT` (JSON) |
| `Optional[X]` | Nullable column of type X |

A Pydantic `Field(max_length=N)` constrains the model, and where `N` is
above the 255 character default it also widens the generated column to
`VARCHAR(N)`, so a field cannot accept a value its column will not store.
Declaring *less* than 255 leaves the column at 255 deliberately: the model
refuses the long value first, and narrowing the column would be a migration
on most tables in the tree to enforce a bound that is already enforced. Ask
`stored_max_length()` (`shakenfist/schema/sqlalchemy.py`) for the limit that
really applies to a field rather than reading either number on its own; it
answers from the same call that builds the column.

Three consequences worth knowing:

* A declaration above 16,383 characters is refused with
  `InvalidSchemaDeclaration` when the table definition is built, because
  that is the widest `VARCHAR` MariaDB's 65,535 byte row limit allows at
  utf8mb4. A field which genuinely needs more is marked `SQLLongText()`,
  which stores the value away from the row. The refusal is deliberate
  rather than a silent fall back to `LONGTEXT`: a `LONGTEXT` column cannot
  be indexed without a prefix length.
* The two limits that belong to a whole table are refused the same way.
  The 65,535 byte row limit is shared by every column, so two fields that
  each fit can together overflow it (16,383 is the widest a `VARCHAR` can
  be alone in its row, not beside an `id` column). And InnoDB's 3,072 byte
  index key limit is shared by every column of an index, the primary key
  included, so an indexed `str` field can be at most 768 characters, less
  in a compound index. Either would otherwise fail `CREATE TABLE` only on
  a fresh install, which is the hardest place to find it. Both refusals
  apply to tables built from a model by `pydantic_to_sqlalchemy_table()`.
  A table registered by hand as an `sa.Table` in `mariadb.py` is not
  checked, and is still left to `CREATE TABLE` to refuse. These are the
  server-level row limit and the index key limit, not a complete model
  of InnoDB: its on-page row size bound and the extra byte per nullable
  key column are not counted, so a table close to either limit may
  still be refused.
* Raising a `max_length` above 255 on an *existing* column changes the DDL
  a fresh install generates, so it needs a schema version bump and a
  migration like any other column change. `test_declared_limits.py` holds
  every model to its column, so a declaration the column cannot hold
  fails the unit suite rather than production writes, and
  `test_schema_fingerprints.py` records what every versioned table
  compiles to, so DDL that moves without its `EXPECTED_SCHEMA_VERSIONS`
  entry moving fails too. After a deliberate bump, re-record with
  `python -m shakenfist.tests.schema.test_schema_fingerprints`.

This was not always so. Until [issue
4901](https://github.com/shakenfist/shakenfist/issues/4901) the generated
column was `VARCHAR(255)` for every `str` field whatever it declared, and
only the `SQLLongText()` marker changed that, so four fields accepted
values MariaDB then refused or silently truncated. A write-time check was
how a field whose limit mattered defended itself, and
`relationship_value`'s is still there because its bound is below 255 rather
than above it.

### Index Annotations

Indexes can be defined directly in the Pydantic model using Python's
`Annotated` types. This keeps index definitions co-located with the schema.

#### Single-Column Indexes

Use `SQLIndex()` or `SQLUniqueIndex()` markers:

```python
from typing import Annotated
from pydantic import BaseModel
from shakenfist.schema.sqlalchemy import SQLIndex, SQLUniqueIndex

class User(BaseModel):
    uuid: Annotated[str, SQLIndex()]           # Creates idx_users_uuid
    email: Annotated[str, SQLUniqueIndex()]    # Creates uidx_users_email
    name: str                                   # No index
```

#### Compound Indexes

For indexes spanning multiple columns, use the model's configuration:

```python
from pydantic import BaseModel, ConfigDict

class Event(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            'sql_indexes': [
                ('object_type', 'object_uuid'),  # Compound index
                ('timestamp',),                   # Single column via config
            ]
        }
    )

    object_type: str
    object_uuid: str
    timestamp: float
    message: str
```

#### Generated Index Names

Index names follow a predictable pattern:

- Single-column: `idx_{table}_{column}` or `uidx_{table}_{column}` (unique)
- Compound: `idx_{table}_{col1}_{col2}_{...}`

#### Adding an index to a table that already exists

An `SQLIndex()` annotation only reaches a database where the table is being created. Each per-type
`_ensure_*_schema()` function in `shakenfist/mariadb.py` creates the table and its annotated indexes
together, guarded on the stored table version being 0 — that is, only on a fresh table. (The
`ensure_table_exists()` helper shown under *Table Lifecycle* does the same pair of steps, but nothing in
the tree calls it; the ensure functions inline the equivalent.) An existing deployment therefore keeps
whatever indexes it was created with, and adding the annotation alone changes nothing there.

A new index on an existing table needs its own version step in that table's `_ensure_*_schema()`, in the
same shape as a column addition: a bump guarded on the stored table version, issuing the `CREATE INDEX`
and catching `IntegrityError` / `OperationalError` so a re-run is a no-op. `_ensure_artifacts_schema()`'s
version 3 step (`idx_artifacts_name`) is the worked example, with `instances` and `networks` carrying the
same step. Because the ensure functions run at daemon start, an existing cluster picks the index up on its
next restart with no separate migration.

Where the index cannot be expressed as an annotation at all — a compound UNIQUE, which the per-field
`SQLUniqueIndex` marker and the `sql_indexes` config path both decline to emit — it is built by hand in the
same place; see `NAMESPACE_KEYS_UNIQUE_INDEX_SQL`.

#### Adding a column is not the same, and must not catch its ALTER

A column addition uses the same version-step shape, but the `try` / `except` the index step needs is
actively harmful there, and the two sit close enough together in the same function to be copied from one
to the other. `CREATE INDEX` has no `IF NOT EXISTS` form, so catching `IntegrityError` /
`OperationalError` is how its step is made re-runnable. `ADD COLUMN IF NOT EXISTS` is already a no-op when
the column is present, so the only thing a handler there could ever catch is a genuine failure — a
metadata lock timeout against a busy table, a privilege problem, a full disk. Swallowing one of those and
bumping the version anyway produces a schema which reports itself healthy to `verify_schema_versions()`,
which compares versions rather than columns, while every insert fails on an unknown column — and which
`ensure-mariadb-schema` can never repair, because the `current_ver < VERSION` guard is false from then on.
Let the `ALTER` propagate; failing loudly is what keeps the migration re-runnable.
`_ensure_agent_operations_schema()` carries this reasoning at the site, and
`test_failed_migration_does_not_advance_the_version` in the live MariaDB suite pins it.

### Table Lifecycle

The `ensure_table_exists()` function handles idempotent table creation:

```python
from shakenfist.schema.sqlalchemy import (
    pydantic_to_sqlalchemy_table,
    ensure_table_exists
)

# Create table definition
table = pydantic_to_sqlalchemy_table(MyModel, 'my_table', metadata)

# Create table and indexes in database (idempotent)
ensure_table_exists(engine, table)
```

### Schema Comparison

To detect schema drift between the Pydantic model and the database:

```python
from shakenfist.schema.sqlalchemy import compare_schemas

differences = compare_schemas(engine, table)
# Returns: {
#     'missing_columns': [...],  # In model but not in DB
#     'extra_columns': [...],    # In DB but not in model
#     'type_mismatches': [...]   # Different types
# }
```

## Object State Storage

Object state (e.g., "created", "deleted", "error") is stored in a dedicated
MariaDB table for improved query performance. Access is routed through the
database service's gRPC interface for all daemons except the database daemon
itself.

### The object_states Table

The `object_states` table stores state for all object types:

```python
from typing import Annotated, Optional
from pydantic import BaseModel, ConfigDict, Field
from shakenfist.schema.sqlalchemy import SQLIndex, SQLUniqueIndex

class ObjectState(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            'sql_indexes': [
                ['object_type', 'state_value'],  # Efficient queries by type+state
            ]
        }
    )

    object_uuid: Annotated[
        str, SQLUniqueIndex(),
        Field(max_length=constants.OBJECT_KEY_MAX_LENGTH)]
    object_type: Annotated[str, SQLIndex(), Field(max_length=32)]
    state_value: Annotated[str, SQLIndex(), Field(max_length=32)]
    update_time: float
    message: Optional[str] = None
```

### State Class

The `State` class is a Pydantic model that replaces the original `baseobject.State`
class. It provides the same interface for backwards compatibility:

```python
from shakenfist.schema.object_state import State

state = State(value='created', update_time=time.time(), message='optional msg')
print(state.value)        # 'created'
print(state.update_time)  # 1234567890.123
print(state.obj_dict())   # {'value': 'created', 'update_time': 1234567890.123}
```

Construct it with keyword arguments, and pass `update_time` as a float
(seconds since the epoch, as `time.time()` returns), not an int.

## IPAM Reservation Storage

IPAM (IP Address Manager) reservations are stored in MariaDB for atomic address
allocation. This provides:

- **Atomic reservation**: Uses database uniqueness constraints to prevent race
  conditions when multiple nodes try to allocate the same address
- **Efficient queries**: Indexes on ipam_uuid and address for fast lookups
- **Deletion halo**: Supports the deletion-halo pattern where recently released
  addresses are temporarily unavailable to prevent reuse conflicts. The halo
  only guards against *random* reallocation: a reservation explicitly
  requesting a haloed address (for example an instance create with a static
  `address=`) atomically takes the halo over
- **Expiry in the reserving statement**: once a halo is older than
  `IP_DELETION_HALO_DURATION` any reservation takes it over, done by the same
  statement which was going to do the reserving. An expired halo is therefore
  a free address which still has a row, and is reaped as a row by the
  allocation loop rather than before every reservation attempt
- **Idempotent for a re-sent request**: a database call whose reply is lost is
  re-sent, so a reserve whose commit landed can arrive a second time and be
  refused by its own row. That is answered as success rather than as "address
  in use", because a random allocation which believes an address is in use
  moves on to another one and leaves this one reserved with nothing holding
  it. The row has to match the request in every column, including the
  requesting caller's timestamp, so two genuine requests for one address are
  still told apart and the second is still refused

### The ipam_reservations Table

The `ipam_reservations` table uses a composite primary key on (ipam_uuid, address):

```python
from ipaddress import IPv4Address

class IPAMReservation(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            'sql_indexes': [
                ['ipam_uuid', 'address'],      # Composite unique key
                ['user_type', 'user_uuid'],    # Query by user
            ]
        }
    )

    ipam_uuid: Annotated[str, SQLIndex(), Field(max_length=36)]
    address: Annotated[IPv4Address, SQLIndex()]  # Maps to INET4 column
    reservation_type: ReservationType            # Enum stored as VARCHAR
    user_type: Optional[str] = Field(default=None, max_length=32)
    user_uuid: Optional[str] = Field(default=None, max_length=36)
    reserved_at: float
    comment: Optional[str] = None
```

The `address` field uses Python's `ipaddress.IPv4Address` type, which maps to
MariaDB's `INET4` column type. This provides efficient 4-byte storage and native
IP address comparison operations.

### Reservation Types

IPAM supports several reservation types:

| Type | Description |
|------|-------------|
| `network` | The network address (e.g., 10.0.0.0) |
| `broadcast` | The broadcast address (e.g., 10.0.0.255) |
| `gateway` | The gateway address for the network |
| `floating` | A floating IP that can be moved between instances |
| `routed` | A routed IP address for external connectivity |
| `instance` | An IP assigned to an instance interface |
| `deletion-halo` | A recently-released address in the deletion halo |
| `manual` | An address reserved through the API for something outside the cluster; released only by an explicit DELETE |

A `deletion-halo` entry is evicted by a request which names that specific
address, since the halo only exists to keep an address out of *random*
allocation for a while, and by any request at all once it is older than
`IP_DELETION_HALO_DURATION`. A `manual` reservation is not: it is held for
something Shaken Fist does not manage, so a request to reserve or allocate
that address is refused rather than granted, and only an explicit
`DELETE /networks/{network_ref}/addresses/{address}` releases it.

### Reservations a database outage leaves behind

Creating a network interface reserves its address as an `instance`
reservation and then writes the interface row. If that write fails because
the database tier is unavailable, the API answers `503` and the reservation
is deliberately *kept*: whether the row committed is unknown, and releasing
an address a committed row holds would hand the same address to a second
guest.

Nothing used to release those reservations afterwards, so each such `503`
permanently removed one address from the network's pool. The orphan
reconciliation sweep repairs an interface row with no state row by writing
`deleted` directly rather than through the interface delete path, which is
where the release lives, and the addresses API refuses to release anything
but a `manual` reservation.

The elected cluster node now reconciles this hourly
(`reconcile_instance_address_reservations()` in the cluster daemon). An
`instance` reservation older than an hour whose address no attached
interface on that network holds is released into the deletion halo, and the
release is recorded as an audit event on both the IPAM and the instance the
reservation named. `GET /networks/{network_ref}/addresses` shows what a
network currently holds.

Nothing an operator does is required, and nothing is released while an
attached interface still holds the address: every reader of an interface
filters on the active object states, so an address no such interface holds
can no longer reach a guest. An address is only reclaimed an hour after it
was reserved, so an in-flight create is never raced.

## Upload Object Storage

Upload objects (temporary objects that receive streamed data during artifact
creation) are stored in MariaDB. This provides:

- **Efficient iteration**: Fast queries for cleanup of stale uploads
- **Node-based lookups**: Indexed queries to find uploads by node for routing

### The uploads Table

The `uploads` table stores static values for upload objects:

| Column | Type | Description |
|--------|------|-------------|
| uuid | UUID | Primary key - the upload's unique identifier |
| node | VARCHAR(255) | The node where the upload data is stored |
| created_at | DOUBLE | Unix timestamp when the upload was created |
| version | INTEGER | Object version number |

Indexes:
- Primary key on `uuid`
- Index on `node` for efficient routing of upload requests
- Index on `created_at` for finding old uploads during cleanup

## Best Practices

### Schema Evolution

When adding new fields:

1. Add the field to the Pydantic model with a default value
2. Use `Optional[X]` for fields that may not exist in old data
3. Include a version field to track schema versions
4. Handle missing fields gracefully in code

### Rolling Deployments

During rolling upgrades where nodes may run different versions:

1. New fields should be optional until all nodes are upgraded
2. Old code should ignore unknown fields
3. Use version fields to detect and handle schema differences

### Performance Considerations

- Use indexes for fields that are frequently queried
- Prefer compound indexes for queries that filter on multiple columns
- Keep JSON/LONGTEXT fields for data that doesn't need indexing
- Use MariaDB for data requiring complex queries
