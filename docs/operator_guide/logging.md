# Logging

Shaken Fist daemons emit **structured JSON logs** and can ship
them to an operator-provided [Loki](https://grafana.com/oss/loki/)
log store. Shaken Fist does not run a log store, and it no longer
aggregates logs onto a primary node: each node either ships its
own logs to your Loki, or — if you have not configured one —
writes them to the local systemd journal.

## What changed

Earlier releases forwarded every node's syslog to a primary node
over rsyslog, where logs landed in `/var/log/syslog`. That
central aggregator has been removed. In its place:

- Daemon logs are **structured JSON** (one JSON object per line),
  not plain text. This is the only daemon log format.
- If you tell Shaken Fist where your Loki is, each node ships its
  own logs there directly, buffered through a local on-disk spool.
- If you do not, each node logs to its local journal and ships
  nothing.

Local journald still captures each node's logs regardless, so
on-box debugging with `journalctl` always works.

## The two modes

Shaken Fist's logging has exactly two modes, keyed on whether
`LOKI_BASE_URL` is set. The log **format** (structured JSON) is
identical in both; only the **destination** differs.

### Loki configured (the preferred path)

With a Loki endpoint set, each daemon buffers its `INFO`-and-above
JSON log lines in a local on-disk spool and a background drainer
ships them to Loki, with retry and backpressure. The spool is the
local-durability buffer that covers transient Loki outages. All
levels (including `DEBUG`) continue to be written to the node's
local journal as well, so on-box `journalctl` debugging is
unaffected.

### Log levels: what ships to Loki

**Only `INFO` and above is shipped to Loki. `DEBUG` stays local
(journald only).** This matches the previous rsyslog deployment,
whose forwarder shipped `*.*;*.!=debug` — DEBUG was never
centrally aggregated, only kept on each node. It also keeps the
highest-volume log level (DEBUG; e.g. every privileged command is
logged at DEBUG) off the spool/push path, which matters for
performance on busy nodes. When you need DEBUG to diagnose a
problem, read it on the node with `journalctl`.

The performance cost is measured, not assumed: shipping every DEBUG
line through the per-daemon sqlite spool slowed the multi-node CI
cluster by about a factor of two. What it costs is that diagnosing a
past incident on a node which has since been recycled loses that
node's DEBUG detail.

A future iteration may revisit shipping deeper detail centrally once
Shaken Fist has OpenTelemetry-based tracing, which is a better-suited
transport for high-volume sampleable data than a durable spool. The cut
is one line -- `start()` in `shakenfist/logship.py` sets the Loki
handler to `INFO` -- so revisiting it means changing that level and
re-measuring the volume.

### Loki not configured (the fallback)

Leaving `LOKI_BASE_URL` empty means each daemon emits the same
JSON to the node's local journal (journald) and ships nothing. A
node-local agent such as [promtail](https://grafana.com/docs/loki/latest/send-data/promtail/),
[Grafana Alloy](https://grafana.com/docs/alloy/latest/), or
vector can then scrape that journal if you want central logs
collected on your own terms.

In both modes, systemd additionally captures each service's
stdout/stderr into journald (uncaught tracebacks and any output
emitted before logging is configured). That is free, local-only,
and not a deliberate shipping pipeline.

## Configuration

Set these via the deployer (the `loki_base_url`, `loki_tenant` and
`loki_auth_header` variables of the `shakenfist.shakenfist`
collection) or directly as `SHAKENFIST_*` config:

| Option | Default | Meaning |
|--------|---------|---------|
| `LOKI_BASE_URL` | `''` | Base URL of your Loki, e.g. `http://loki:3100`. Empty disables the shipper. |
| `LOKI_TENANT` | `''` | Value sent as the `X-Scope-OrgID` header for multi-tenant Loki. Empty omits the header. |
| `LOKI_AUTH_HEADER` | `''` | Opaque `Authorization` header value (e.g. `Bearer <token>`). Empty sends none. Treat as a secret. |
| `LOKI_MAX_LINE_AGE` | `518400` (6 days) | Maximum age in seconds of a spooled line the drainer will still ship; older rows are discarded at drain time. Keep below your Loki's `reject_old_samples_max_age` (default one week). |
| `LOG_EVENTS_TO_LOKI` | `True` | Whether the per-event `Added event` log line is emitted to the log stream. Never affects the authoritative MariaDB event write (see [Events vs logs](#events-vs-logs)). |

### Tenant

`LOKI_TENANT` is worth setting deliberately when you run Shaken
Fist against a shared Loki. Shaken Fist's logs can be high volume,
and a dedicated tenant keeps them out of your other tenants'
streams — both for query hygiene and so per-tenant volume limits
and retention can be set independently.

### TLS and mutual auth

This release supports a plain-HTTP or operator-terminated-HTTPS
Loki endpoint plus the optional opaque auth header above. mTLS to
the Loki endpoint (operator-provided CA, client certificates) is
tracked separately and is not yet available.

## Labels and the field contract

Shaken Fist tags every Loki stream with a small, bounded set of
labels:

```
{job="shakenfist", daemon="<sf-daemon>", host="<node>"}
```

Everything else — including high-cardinality identifiers such as
`instance_uuid`, `network_uuid`, and `request-id` — lives in the
JSON log line **body**, never in a label. This is deliberate:
promoting high-cardinality values to Loki labels causes a
label-cardinality explosion. Query them with LogQL's JSON parser
instead:

```logql
{job="shakenfist"} | json | instance_uuid="<uuid>"
{job="shakenfist", daemon="sf-net"} | json | level="ERROR"
```

The full set of JSON field names (the base fields plus the
`with_fields` conventions) is documented as a stable contract in
the `shakenfist_utilities` library, in
[`docs/log-record-fields.md`](https://github.com/shakenfist/library-utilities/blob/develop/docs/log-record-fields.md).
Object identifiers are named `<type>_uuid` (for example `instance_uuid`,
`network_uuid`, `blob_uuid`, `node_uuid`, `interface_uuid`, `artifact_uuid`,
`issuer_uuid`, `operation_uuid`, `claim_uuid`, `key_uuid`), and the value is
always the uuid itself. Field names contain no spaces. Some older records
still use bare keys (`blob`, `instance`, `node`, ...); the library document
above is the reference for the full set.

Records which name the object's type in an `object_type` field carry its
identifier in `uuid` (state transitions) or `object_uuid` (the zombie
reconciler) rather than in a typed key.

The names an operator is most likely to query on:

| Field | Meaning |
|---|---|
| `node_name` | A node identified only by its name (an FQDN) |
| `queue`, `job` | A work queue and a job |
| `issuer`, `issuer_url` | A trusted issuer looked up by name, or by URL |
| `key_name` | The name of a namespace key |
| `config_key` | The name of a cluster configuration key |
| `agentoperation_uuid` | An agent operation (`operation_uuid` is a cluster operation) |
| `original_state`, `new_state` | The two ends of a state transition |

Other fields (`rule_uuid`, `hold_uuid`, `upload_uuid`, `row_id`,
`lock_key`, `cache_entry` and the like) are diagnostic detail local to this
repository. They are not part of the stable contract and may change.

Event payloads are a separate channel from log fields and keep their own key names: the log field is
`queue`, but `add_event(..., extra={'queue_name': ...})` in the reaper and the unclaimed-job reporter still
records `queue_name`. See "Events and logs are different channels" in
[the gotchas](../developer_guide/gotchas.md).

Identifiers which used to be interpolated into the message text are fields
(for example the queue, blob or network a MariaDB failure concerned), so a
saved LogQL query which matched on message text should match on the field,
for example `| json | blob_uuid="<uuid>"`.

That document also covers how a field value that JSON cannot encode
natively (raw bytes, an enum member, a model object such as a
`State`) is rendered. Before shakenfist-utilities 0.8.9 such a value
lost the whole record to a `--- Logging error ---` traceback on
stderr, which accounted for about 650 missing records a day (issue
4509).

## Buffering, backpressure and durability

The shipper is modelled on Shaken Fist's eventlog spool/drainer
(see [Events](events.md)). Each daemon process holds its own
disk-backed sqlite spool at:

```
/srv/shakenfist/spool/logship/<daemon>-<pid>.db
```

- **Durability boundary.** A log call enqueues one cheap sqlite
  insert and returns; the line is on disk and survives a process
  crash. On startup the spool recovers orphan files left by
  previously-dead PIDs.
- **Backpressure.** A background drainer thread batches lines and
  POSTs them to Loki's `/loki/api/v1/push`. On a transient failure
  (timeout, connection error, 429, 5xx) the batch stays in the
  spool and is retried with exponential backoff; a brief Loki
  outage loses nothing. A permanent rejection (any other 4xx, for
  example Loki's `reject_old_samples`) drops the batch and moves
  on, so one unacceptable line can never wedge the queue behind
  it. Rows older than `LOKI_MAX_LINE_AGE` are discarded before
  pushing for the same reason.
- **Drop, don't block.** If the spool exceeds its high-water mark
  (a sustained outage), new lines are dropped — with a counter
  increment and a warning — rather than blocking the daemon. Only
  the Loki copy is ever lost; the node still has journald.
- **Clean shutdown.** On process exit the drainer flushes the
  spool synchronously, within a bounded timeout.

Each daemon exposes Prometheus metrics for this on its existing
metrics endpoint:

| Metric | Meaning |
|--------|---------|
| `logship_spool_depth` | Lines currently pending in the local spool. |
| `logship_spool_dropped_total` | Lines dropped at the high-water mark. |
| `logship_push_total{result=...}` | Loki push attempts by outcome (`success`, `failure`, `rejected`). |
| `logship_push_seconds` | Loki push request latency. |
| `logship_expired_lines_total` | Lines discarded at drain time for exceeding `LOKI_MAX_LINE_AGE`. |
| `logship_rejected_lines_total` | Lines dropped because Loki permanently rejected their batch. |

## What one API request logs

An external API request leaves **one line** in the shipped log
stream:

```
API request handled
```

It carries `request-id`, `identity` (the namespace uuid and key
name from the presented token, where there was one), `method`,
`path`, `route` (the endpoint template, so traffic aggregates by
endpoint rather than by concrete path), `status` and `duration` in
seconds. That is enough to answer who asked for what, what they got
and how long it took:

```logql
{job="shakenfist", daemon="sf-api"} | json
  | message="API request handled" | duration > 1
```

`identity` is the only field in the shipped stream which attributes
API load to a credential, so it is what answers "which key is
making all these requests":

```logql
sum by (identity) (
  count_over_time({job="shakenfist", daemon="sf-api"} | json
    | message="API request handled" [1h]))
```

A request which presented no token logs a null `identity`, which is
every unauthenticated route and every anonymous caller. A request
which presented a token `sf-api` could not read logs a null there
too, but also leaves a `Could not read an identity from the
presented token` line in the node's journal naming the reason — so
the two cases can be told apart, which they could not before
version 0.8.

The detail — full request headers, arguments and parsed body, the
response body, and the echoes of the three per-request audit events
— is logged at `DEBUG`, so it stays in the node's journal and is
not shipped. Read it on the node:

```bash
journalctl -u sf-api --no-pager | grep '<request-id>'
```

This is deliberate. Those four lines per request — three event
echoes and the parsed line — were about a third of one production
cluster's entire log volume, 1,247MB a day against an 800MB
budget, and almost all of that traffic is machine-to-machine:
clients polling instance state, the in-guest agents, and the
cluster daemon. They said nothing the events table did not already
hold.

The audit record is unaffected. Each request still writes
`<METHOD> api request received` and `<METHOD> api response sent`
events against its request-id, and `token used to authenticate
request` against the namespace which owns the credential, all in
MariaDB and all readable through the REST API — see
[Events](events.md). Only the daemon-log echo moved.

A request which dies in a way Flask cannot turn into a response
produces no summary line; the exception record and its `ERROR`
line are the trail in that case. Health probe paths (`/`,
`/livez`, `/readyz`, `/healthz`) produce neither a summary line nor
audit events, which they never did.

## API request validation findings

After upgrading you may see `API request validation finding` lines
from `sf-api` in your log stream. Each records a request which did not
match its endpoint's published parameter declarations.

`API_VALIDATION_MODE` is a cluster-wide setting, and the ansible
collection does not render it -- set it with
`sf-ctl set-config API_VALIDATION_MODE warn` and restart `sf-api` on
each API node, since the value is read into the process environment at
start. `sf-ctl unset-config API_VALIDATION_MODE` restores the default.

It decides what happens to such a request, and since v0.8.0 it
defaults to **`enforce`**: a finding refuses the request with a 400
in the usual
`{"error": "<parameter>: <reason>", "status": 400}` shape, and the
finding line records the refusal. A refusal names the first finding
only, so a request with several problems is fixed one round trip at a
time — but every finding is logged, so the log has the whole picture
even when the caller does not. A parameter declared required but not
supplied is refused the same way: omitting it, or sending it as an
explicit JSON `null`, answers
`400 <parameter>: declared required but not supplied`.

The other two modes are the rollback, in order of severity:

* `warn` records findings and leaves the response to the handler, so a
  request enforcement would refuse is answered the way it was before
  enforcement was turned on. Set this if a caller of yours breaks
  against enforcement while you fix it — the finding lines tell you
  which parameter to fix. It is a rollback of *enforcement*, not of
  everything v0.8.0 changed about request handling, and four classes of
  request do not roll back:
    * An **undeclared body key** answers `500 server error` rather
      than the 400 it answered before v0.8.0, because the handler is
      handed a keyword argument it does not accept. Each such request
      also writes an exception record and an ERROR line, so a chatty
      caller is expensive as well as broken.
    * The **handler guards** added in v0.8.0 refuse in every mode,
      deliberately. There are five: a network specification whose
      `network_uuid` is an explicit null, a video specification with a
      null `model` or `memory`, a disk specification asking for neither
      a size nor a base, a disk specification whose size reads as a
      negative number, and a custom DNS entry whose `value` is not an
      IP address. Each of those used to be accepted and to do something
      wrong — the last two deflated a node's used-capacity counters and
      injected extra lines into a hosts file respectively — so the
      rollback does not hand the defect back.
    * A **declared boolean sent as a string** is read the way the
      published schema reads it, in every mode. `"false"`, `"no"`,
      `"off"` and `"0"` are all non-empty strings, which ten handlers
      used to call true — `uefi` and `secure_boot` among them, and the
      `shared` flag on both artifact routes which accept one. A
      rollback to a reading which contradicts the published API would
      be a rollback to the bug, so this holds too.
    * An **object reference which is null or not a string** answers
      `404 not found` rather than faulting. That check is in the object
      lookup layer rather than in the validation layer, so no
      validation mode restores the 500 it used to be.

  The first three are described in full in the
  [v0.7 to v0.8 release notes](../release_notes/v07-v08.md). Each is
  also measured rather than asserted, which is where to look if you are
  planning a rollback and want to know exactly what it gives back:
  `test_nested_sweep.py`'s `NestedSweepWarnTestCase` and
  `NestedSweepOffTestCase` drive every specification value through the
  whole stack at `warn` and at `off`, `test_network.py`'s
  `NetworkDNSAddressValueGuard*TestCase` pair does the same for the DNS
  entry guard, and `test_boolean_sweep.py` covers every declared
  boolean.
* `off` disables the layer entirely, including the log lines. This is
  the valve for the lines themselves becoming a problem: a chatty
  caller sending an undeclared key on every request is an extra line
  per request. The same four exceptions apply as for `warn`, and the
  undeclared key is still a 500 — it is just no longer logged as a
  finding.

The caller-visible consequences of enforcement — including requests
which used to answer 404 or 403 and now answer 400 — are described in
the [v0.7 to v0.8 release notes](../release_notes/v07-v08.md), and the
contract itself in
[writing an API endpoint](../developer_guide/writing_an_endpoint.md),
which is where it is stated in full.

Each line carries:

| Field | Meaning |
|---|---|
| `validation-reason` | Which rule the request missed: `unknown-parameter` (a body key the endpoint does not declare), `type-mismatch` (a declared parameter with a value of the wrong type), `missing-required` (a declared-required parameter that was not supplied), or `body-path-collision` (a body key with the same name as a URL path parameter). |
| `validation-parameter` | The parameter concerned, truncated to 64 characters. When the wrong value is inside a container the offending element is named — `disk[0]` for the first entry of the disk array, `disk.size` for a sub-field. |
| `validation-detail` | The specific rule that was missed — for a `type-mismatch`, the validation message (for example `Not a valid integer.`). |
| `validation-value-type` | The Python type of the offending value — of the named element, where one was named. The value itself is never logged. |
| `route` | The route template (for example `/instances/<instance_ref>`), so findings aggregate by endpoint; `path` carries the concrete request path. |
| `validation-response-status` | The status the request returned. In `enforce` this is the 400 the finding itself produced; in `warn` it is what the request returned anyway, which is what separates a rejection enforcement would introduce from a status code it would merely change. |
| `validation-mode` | The active `API_VALIDATION_MODE`. |

The number of findings one request can produce is bounded, because a
request body is not: at most 20 `unknown-parameter` findings and 20
`type-mismatch` findings, each followed by a single `(overflow)`
finding carrying the count of the rest. A caller sending a thousand
malformed disk specifications therefore costs a bounded number of log
lines.

`enforce` is the default because the layer was measured warn-only
before it was turned on. A finding you see today is much more likely to
be a caller sending something the endpoint never accepted than this
layer refusing something that used to work. The exception is a
`type-mismatch` finding on a request which then *succeeded* (check the
access log for its status): that is a wrong declaration rather than a
wrong request, so report it as a bug and use `warn` as the rollback
until it is fixed.

A refused request never reaches its handler, so it does not produce
the `token used to authenticate request` audit event a well formed
request would. It writes a `request refused by input validation` audit
event against the caller's namespace instead, carrying the same key
name, method, path and remote address, plus the reason and parameter
the refusal named. As in the log line, the parameter name is replaced
with `*****` on the `/auth` routes: the name comes from the caller, so
a buggy one can put secret-bearing material in a key position, and a
namespace event is readable by anyone who can read the namespace.

## Secrets in the log stream

Shaken Fist treats a credential reaching the log stream as a bug.
The configuration options which carry secrets are typed so that
rendering one into a log line produces asterisks rather than the
value, and the two places which dump every configuration option
additionally redact by option name — so an option added later is
covered before anyone remembers to think about it.

That was not always true. Releases before v0.8.0 wrote
`AUTH_SECRET_SEED`, `MARIADB_PASSWORD` and `LOKI_AUTH_HEADER` into
the log stream in plaintext on every `sf-queues` start. If you are
upgrading an existing cluster, see
[Credential rotation](credential_rotation.md#credentials-disclosed-before-v080)
for how to confirm the exposure and what to do about it.

The standing consequence for how you run your log store: **treat
it as sensitive**. Even with no credentials in it, it carries
namespace names, instance metadata and request paths, and its
access controls should reflect that.

### Detecting a leaked credential

Prevention is not detection, and the interesting leak is the one
nobody predicted. Key secrets the cluster mints for itself are
therefore shaped to be found: they begin with `sfk_` and end with
a checksum, which is what makes them greppable in a way a random
string is not. The format is described in the
[user guide](../user_guide/authentication.md).

To check a cluster once, ask Loki for anything of that shape:

```logql
{job="shakenfist"} |~ `sfk_[A-Za-z0-9]{38}`
```

The pattern is in backticks, which LogQL treats as a raw string.
Double quotes also work for this particular pattern, but they
process escape sequences, so a widened pattern containing `\d` or
`\s` would be rejected outright rather than simply not matching.

Match on the shape rather than on `sfk_` alone. Log lines
legitimately mention the prefix — key creation refuses an
operator-supplied secret that carries it, and says so in the
error — and a check which fires on its own documentation is one
you learn to ignore.

To check continuously, install
[`examples/loki-secret-alert.yaml`](https://github.com/shakenfist/shakenfist/blob/develop/examples/loki-secret-alert.yaml)
into your Loki ruler. The file carries its own installation
instructions, including the tenant trap: a rule filed under a
tenant other than your `loki_tenant` loads without error and
never fires, which is indistinguishable from having nothing to
report.

On a cluster which is not shipping to Loki, the same check
against the local journal on each node is:

```bash
journalctl -u 'sf-*' --no-pager | grep -E 'sfk_[A-Za-z0-9]{38}'
```

That is per-node and only covers the journal's retention, which
is why it is the fallback rather than the recommendation.

If any of these finds something, the credential is disclosed to
everyone with read access to your log store — treat it that way
even if the match is old, and do not copy the matched line into a
ticket or a chat channel, which only spreads it further. Rotation
procedures and their blast radius are in
[Credential rotation](credential_rotation.md).

Shaken Fist's own functional CI runs this same query against a
live cluster on every run, and fails the build if it matches. It
is worth knowing how that test is built, because the shape
generalises: it emits a token of the credential shape first and
requires the query to find *that* before it will assert that
nothing else matched. A detector which has never been observed
firing is not evidence of anything.

## Conditions logged once per worker

A few warnings describe a condition of the process rather than of
a request, and those are logged at most once for the lifetime of
that process. `Failed to resolve node UUID in API worker` is the
one you are most likely to meet: an `sf-api` gunicorn worker
resolves this node's UUID lazily on its first non-probe request,
from the persisted UUID file or from the node's FQDN in the
database, and warns if neither answers.

Seeing that line once does **not** mean the condition has since
cleared. The worker keeps retrying on every subsequent request --
a node absent from the database now may be present later -- but
it does not repeat the warning, because a per-request copy of it
would bury every other line the worker emits. Confirm the
condition is resolved by looking for the matching
`Resolved node UUID in API worker` line (which carries the
`node_uuid` field), not by the absence of further warnings.

## A slow lock wait is reported on a cadence

`Waiting to acquire lock` says that a caller has wanted a node
lock for more than five seconds and does not have it yet. The
acquire loop retries five times a second, so the line is not
emitted per pass: the first one lands at five seconds, and after
that the waiter repeats it once a minute for as long as it is
still waiting. The `duration` field on each line is the total
wait so far, `name` is the lock, and `caller`, `lock_id`, `pid`
and `request_id` say which waiter is stuck and on whose behalf.
(Older lines carry `name` alone, because these fields were
silently discarded.)

The cadence is the diagnostic. Reminders which stop tell you a
holder was slow and then finished; reminders which continue
without end tell you the lock is orphaned -- held by something
nobody will release -- and that every waiter behind it is stuck.
Count them rather than reading them:

```logql
sum by (name) (count_over_time(
  {job="shakenfist"} |= "Waiting to acquire lock"
  | json [5m]))
```

That gives one series per contended lock, and a long flat series
is the orphan.

That is a deliberate trade against volume. A per-pass reminder
put 3,373,916 lines into one node's stream in a single day while
waiters sat on an orphaned blob transfer lock, which on its own
took that cluster past its whole Loki budget; a single line per
wait, on the other hand, says nothing at all about a lock still
held hours later. The thresholds are
`NODELOCK_SLOW_WAIT_SECONDS` and
`NODELOCK_SLOW_WAIT_REMINDER_SECONDS` in
`shakenfist/util/concurrency.py`, and they are not configurable.

Cluster locks do not report their waits this way at all: a
`ClusterLock` wait is bounded by the caller's timeout and logs
`Failed to acquire lock` once, when that timeout runs out. See
[Locks](locks.md).

## A requester which abandons a transfer is a log line

`sf-transfers` streams a blob over a TCP connection the
requesting node opened, and that node can go away while the
transfer is running -- most often because its `sf-queues`
restarted and abandoned the worker which asked for the blob. The
source node logs one INFO line naming the requester, the blob and
how many of its bytes had been sent, for example:

```
Requester 10.0.0.12 went away after 81920 of 1048576 bytes of blob 1d0c1a8c-...: [Errno 104] Connection reset by peer
```

That is not a fault on the sending node and needs nothing from
you. The transfer row is removed either way, and the requesting
node asks for the blob again when it next needs it; a run of
these lines from one requester says that node is restarting, not
that the blob or the source is damaged. On v0.8 and earlier the
same event was an unhandled exception, so those clusters show a
`Recorded new exception` line and a file under
`/srv/shakenfist/exceptions/` instead.

## Events vs logs

Shaken Fist has two structured-record streams, and they are not
the same thing:

- **Events** are the authoritative, per-object record (instance,
  network, blob, …), stored in MariaDB and read back through the
  REST API. They back billing, owner/admin audit, and per-object
  progress. See [Events](events.md).
- **Logs** are the operational, interleaved-with-everything view
  for debugging "what was this node doing at 14:03", shipped to
  Loki (or journald).

By convention every event also emits an `Added event` log line,
so events show up in your log stream too — giving a single
time-ordered pane of events and logs together. That echo is
controlled by `LOG_EVENTS_TO_LOKI` (default on); turning it off
keeps events authoritative in MariaDB while reducing Loki volume.
A few very high rate events echo at `DEBUG` instead, so they reach
the journal and not Loki — the per-request API lifecycle events are
the ones you are most likely to look for, and
[What one API request logs](#what-one-api-request-logs) says what
replaced them.

The echo carries one log field per object the event was recorded
against, named for the object type, so the usual way to find an
instance's lines is a query on `instance`. One fact is sometimes
recorded as two events against different objects, with the echo kept
on only one of them so the line is not duplicated — and then the
field names *that* object, with the other's uuid inside `extra`. The
capacity guard's three refusal messages are the ones to know about:
`schedule candidate refused by capacity guard`, `instance placement
denied` and `placement recorded despite exceeding capacity guard` all
echo from the node's copy, because that is the copy carrying the
figures, so they appear as `node=<uuid>` with the instance in
`extra.instance`. See the scheduler guide's
[Admission is a guarded capacity claim](scheduler.md#admission-is-a-guarded-capacity-claim)
for why the split is there.
Event **storage** always stays in MariaDB — it is never moved to
Loki. Consolidating the two by pointing the event REST APIs at Loki's
`query_range` is a recurring temptation and the answer is no, on four
counts. Events back billing and audit, so they may not be dropped,
while a log store is lossy under pressure by design. They are read as
unbounded-time per-object aggregations, which Loki's label model serves
either by a cardinality explosion on `instance_uuid` or by a full
time-window scan. They are kept for months or years, past any sensible
log retention. And they are namespace-scoped, which Loki has no
authorisation model for — so routing those reads through it would also
make the API unavailable whenever Loki was.

If you run with `LOG_EVENTS_TO_LOKI` off but still want a single
pane, put a Loki logs panel and a MariaDB events panel on one
time-aligned Grafana dashboard.

## Using your own log agent instead

If you already run a node-local log agent (promtail, Grafana
Alloy, vector, …), you can leave `LOKI_BASE_URL` unset and have
your agent scrape each node's journal. Shaken Fist's logs are
structured JSON there too, so your agent can parse and label them
however your pipeline prefers.

An agent is the prevailing industry pattern, and Shaken Fist
deliberately does not *install* one. Doing so would have meant
deleting rsyslog and installing Alloy or promtail in its place, which
leaves the deployer owning another daemon's configuration, version,
failure modes and upgrade story — the thing the bring-your-own turn
exists to stop. Shaken Fist already owned a crash-safe spool and
drainer for events, solving the identical problem, so reusing it was
less new code than shipping and configuring an agent, and it lets the
structured fields reach Loki as labels directly rather than being
re-parsed out of journald text. Each node pushes for itself, rather
than through one collector node, because a collector would rebuild the
single point of failure the primary node used to be.

## Log shipping internals

Daemons log structured JSON via `shakenfist_utilities.logs` (one JSON object
per line; this is the only daemon log format). Shaken Fist does not aggregate
logs onto a primary node. Instead, when a Loki endpoint is configured
(`LOKI_BASE_URL`), each daemon ships its own logs to that operator-provided
Loki through an in-process, on-disk-spooled, batched HTTP push modelled
directly on the eventlog spool/drainer:

- `shakenfist/logship_spool.py` — a per-daemon disk-backed sqlite spool under
  `/srv/shakenfist/spool/logship/<daemon>-<pid>.db` (the durability boundary;
  drop-and-count over a high-water mark; orphan recovery).
- `shakenfist/logship_drainer.py` — a background thread that batches spooled
  lines and POSTs them to Loki's `/loki/api/v1/push` with exponential backoff,
  retaining transiently-failed batches for retry and dropping
  permanently-rejected or over-age ones so they cannot wedge the queue.
- `shakenfist/logship.py` — a `logging.Handler` that JSON-formats each record
  into the spool, plus `start()`, which (in Loki mode) attaches the handler to
  the root logger and removes the library's per-module syslog handlers so logs
  go to Loki only.

The split between `shakenfist_utilities` and `shakenfist` is deliberate
and is a boundary rather than an accident of where someone started
typing. The **library** owns the *format*: JSON on by default, the
field-name contract, and the tests for it. **Shaken Fist** owns the
*transport*: the spool, the drainer, the HTTP push, the config and the
per-process lifecycle. The transport cannot move into the library
because it depends on things the library must not know about -- the
`/srv/shakenfist/spool` root, the Shaken Fist config system, the Shaken
Fist Prometheus registry, and a lifecycle started from both `daemon.py`
and gunicorn's `post_fork` -- and the library cannot depend on
`shakenfist`. Shaken Fist attaches its own handler after calling
`logs.setup()`, so the library never needs to know Loki exists.

When no Loki endpoint is configured the daemons log to the local systemd
journal instead. Loki stream labels are bounded to `{job, daemon, host}`; all
identifiers stay in the JSON body — see
[Labels and the field contract](#labels-and-the-field-contract) for the
full contract.
