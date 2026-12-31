# Capacity refusals

When the scheduler cannot place an instance because the cluster is full, the
`POST /instances` request fails with an HTTP `507 Insufficient Storage` status.
A namespace which has used all of the capacity its own
[claim](scheduler.md#namespace-capacity-claims) declared is refused with an
HTTP `403` instead, described
[below](#the-403-for-a-namespace-over-its-claim). A `507` whose cause is
room that a claim has booked, rather than room which is in use, is described
[below](#the-507-for-booked-room). The requests which make claims and book
holds are refused with the same contract, described
[below](#refusals-of-a-claim-request). This document describes these responses and
what they mean.

## Which refusals are transient

Not every `507` is worth retrying, and not even every *scheduling* `507` is.
The server says which is which, so a client does not have to guess from the
message text.

**Transient refusals** (`transient: true`) -- a resource the cluster measures
and shares ran out, and an ordinary instance teardown returns it within
seconds:

1. **Resource filter stages** -- `sufficient_idle_cpu`, `sufficient_idle_memory`,
   `sufficient_free_disk`, `sufficient_idle_disk` and `queue_state`. One of the
   scheduler's pre-filter stages eliminated every candidate because the cluster
   does not have enough of that resource *right now*.

2. **The capacity guard** (`capacity_guard`) -- the capacity admission guard
   refused every candidate. The cluster's accounting shows no room for the
   placement, but a concurrent delete or a capacity reconciler pass can change
   that within seconds.

**Non-transient refusals** (`transient: false`, or no `transient` field at
all) -- the cluster would refuse the identical request just as firmly in
fifteen seconds, in an hour, or after every instance on it had been deleted:

- **Structural filter stages** -- `cpu_max_per_instance` means the request asks
  for more vCPUs than any single node in the cluster will host, whatever else
  is running. `is_hypervisor` and `pre_schedule` mean the candidate set was
  empty before any resource was measured: no node in the request's candidate
  list is a hypervisor, or there were no candidates to begin with. These are
  still `507` responses and still carry their `stage`, because the stage is
  what tells you what to fix -- but they carry no `Retry-After`, and a client
  that retried them would replay the same impossible request until its
  deadline.

- **Address-pool exhaustion** (`CongestedNetwork`) -- the virtual network's
  address pool is exhausted. This refusal carries no `stage` or `transient`
  field at all. No amount of waiting on the ten-second horizon will help; the
  pool recovers only after the deletion halo expires, which is much longer and
  differently-shaped than an instance teardown. Solve it by adding address
  space or freeing a network, not by retrying.

- **Hard affinity conflict** (`409`) -- an instance requested a hard placement
  constraint (`require_with_tag` or `require_without_tag`) which no node
  satisfies. The cluster is not full; the constraint simply cannot be met.

- **No suitable node** (`404`) -- not a capacity fact at all; a node named in
  the request is not in the active node list.

**A refusal by the namespace's own claim** (`capacity_claim`) is a third kind,
described [below](#the-403-for-a-namespace-over-its-claim). It is not
transient, because no wait returns capacity the namespace is itself holding.
It is not permanent in the sense of the list above either, because deleting
the namespace's instances or growing its claim does clear it.

**A refusal by booked room** (`capacity_held`) is a fourth kind, described
[below](#the-507-for-booked-room). Like `capacity_claim` it is not transient,
and for the same shape of reason: the room is not in use by anything, so no
instance teardown returns it, and it stays booked until its holder spends,
releases or loses it. It is not permanent either, because that does happen. It
is still a `507`, because the cluster really has no room for this caller.

## Is the refusal queued server-side?

No. When the scheduler cannot place an instance, the server refuses the
request; it does not hold the create until capacity appears. A client that
wants the create to survive a transient refusal retries it, either itself or
through the [opt-in client retry](#client-side-retry) described below.

That is a measured position rather than a design preference. It was decided
over two windows of merge-CI data against a numeric decision rule written down
before any of the data was read, and is recorded in full in
[PLAN-transient-capacity-refusals-phase-05-queue-decision.md](../plans/PLAN-transient-capacity-refusals-phase-05-queue-decision.md)
under *Outcome -- second reading*.

Two things about that result need stating precisely, because the short version
overstates it. First, the no-queue answer came from the rule's middle-ground
default rather than from any of its own clauses. That default is Abandon -- the
answer the rule prescribes when neither the clauses that would have it build a
queue nor the clauses that would have it abandon the idea outright are
satisfied -- so the outcome is no queue, not something between the two: two of
the second window's three capacity waits
ran past the 210 second line the rule treats as long, which is what stopped it
abandoning the idea outright, while none of the build clauses fired. How close
that was depends on the unit the waits are counted over -- per test bundle, per
run-and-topology, or per run: on the narrowest counting the margin is wide, and
on the broadest the reading sits one long-wait run short of building a queue
after all. Three waits were recorded across 95 instrumented units, the longest
290.83 s against a 420 s deadline.

Second, the evidence has three limits:

- **CI-only.** Every wait came from the functional suite's own creates against
  CI clusters. No production cloud contributed.

- **Post-reshape.** The window ran after the CI clusters were resized, so it
  describes the pressure they are under now.

- **Client retry off.** The suite ran with the opt-in retry disabled, so the
  waits are the server's refusals rather than a client's replays.

One question the evidence cannot answer either way: whether a create pinned to
a node fares worse than an unpinned one. Every refused create the suite issues
is pinned, so there is no unpinned comparison arm, and that stays untested
rather than settled.

## The response body

A scheduling `507` returns a JSON body with four fields. (The `403` for a
namespace over its claim carries two more, described
[below](#the-403-for-a-namespace-over-its-claim).)

```json
{
  "error": "message describing what was refused",
  "status": 507,
  "stage": "scheduler stage that refused the placement",
  "transient": true
}
```

### `stage` field

The `stage` field names where the refusal happened:

- **A scheduler filter name** -- `sufficient_idle_cpu`, `sufficient_idle_memory`,
  `sufficient_free_disk`, `sufficient_idle_disk`, `queue_state`,
  `cpu_max_per_instance`, `is_hypervisor` or `pre_schedule`. The filter name is
  the official stage name for this refusal, and is the same string the
  instance's `schedule has no candidates at stage ...` audit event records.

- **`capacity_guard`** -- the capacity admission guard refused every candidate.
  This stage name is used when the admission check itself, rather than a
  pre-filter, refused the placement. Admission happens only on a create, so
  this stage appears in a create's 507 and never in a placement query's
  answer; see [the placement query](scheduler.md).

- **`capacity_claim`** -- the namespace has used the capacity its own claim
  declared, and every candidate in the scheduler's walk was refused for that
  reason. On a create this is the one stage published with a `403` rather than
  a `507`; see [below](#the-403-for-a-namespace-over-its-claim). A shape hold
  booking refused by the claim's own limits publishes it as a `507`; see
  [claim refusals](#refusals-of-a-claim-request).

- **`capacity_held`** -- every candidate in the scheduler's walk was refused
  because of room a namespace capacity claim has booked as a
  [shape hold](scheduler.md#shape-holds), and none of them was genuinely short
  of room. Published as a `507`, not transient; see
  [below](#the-507-for-booked-room).

- **`unknown`** -- the refusal reached the API carrying no stage. This is a
  defensive value that should never appear in normal operation; if you see it,
  report it. It is never marked transient.

### `transient` field

The `transient` field is a boolean saying whether waiting and trying again can
plausibly succeed. It is `true` only for the stages listed as transient above.
Read this field rather than inferring retry-worthiness from the status code or
the `stage` name: the classification lives in one place in the server
(`TRANSIENT_CAPACITY_STAGES` in `shakenfist/constants.py`, re-exported by
`shakenfist/external_api/base.py`), and a client that reproduces the list will
drift from it.

## The 403 for a namespace over its claim

A [namespace capacity claim](scheduler.md#namespace-capacity-claims) is a
ceiling the namespace declared for itself, and it is enforced: an instance
which would take the namespace past it is refused. Every other capacity refusal
is a `507` because the cluster cannot serve the request. This one is an HTTP
`403 Forbidden`, because the cluster could have served it: what refused is the
namespace's own ceiling, so the remedy belongs to whoever owns the claim rather
than to whoever runs the cluster, and a client which read a `507` here would
wait for capacity that is already free.

```json
{
  "error": "namespace capacity claim <uuid> cannot admit this instance: it is over on cpus by 4. Grow the claim or delete instances in this namespace.",
  "status": 403,
  "stage": "capacity_claim",
  "transient": false,
  "claim": "uuid of the claim which refused",
  "dimensions": [
    {"dimension": "cpus", "limit": 16.0, "used": 14.0, "requested": 6.0,
     "shortfall": 4.0}
  ]
}
```

`error`, `status`, `stage` and `transient` mean what they mean in a `507`.
`stage` is always `capacity_claim` and `transient` is always `false`. The
response carries **no `Retry-After` header at all**, because there is no wait to
recommend: the capacity is not scarce on the cluster, it is held by the
namespace's own instances.

- **`claim`** is the uuid of the claim which refused.
- **`dimensions`** carries the entries every capacity refusal in this API
  carries, built in one place and described once under
  [refusals of a claim request](#refusals-of-a-claim-request): the
  dimensions which actually failed where the refusal says which, the whole set
  otherwise, each as `dimension` plus, where the refusal could report them,
  `limit`, `used`, `requested` and `shortfall`. `shortfall` is defined in
  [the subsystem internals](../developer_guide/subsystem_internals.md#scheduler-and-node-capacity-metrics).

**`dimensions` can be empty, and that is meaningful.** The claim's
uuid is taken from the row the refusing transaction named, but the figures are
read after that transaction rolled back. If the claim was deleted or replaced in
between, the response still says which claim refused but has no figures, and its
message deliberately recommends nothing: telling an operator to grow a claim by
four vCPUs is worse than saying nothing when the claim is already gone. Read
`dimensions` as detail if there is any, never as a required field. A read-back
which did return figures but shows nothing over its limit -- a sibling delete
between the refusal and the read is enough -- is that situation one step along:
the dimensions are named, because the figures are worth having, and no
`shortfall` is quoted for them.

The same claim, and the same figures, are on the refused instance's own
events as `claim` and `claim_dimensions`, so a client which did not keep the
response body can read back what refused it. That is deliberate and is the one
exception to the rule that the capacity figures behind a refusal are
admin-only: a claim's limits are the namespace's own data, unlike a node's or
the cluster's. See
[the scheduler guide](scheduler.md#admission-is-a-guarded-capacity-claim).

What to do about one:

- **Grow the claim** by the `shortfall` the body reports, per dimension, or
- **delete instances** in the namespace, which returns what they were using.

A `403` is published only when *every* candidate in the scheduler's walk was
refused at the claim stage. That is all of them or none, because the claim's
limits are namespace-denominated and do not depend on which node is asked. Any
other mixture of refusing stages keeps its `507`. As with the `507`, read
`transient` rather than the status code: `capacity_refusal_is_transient()`
(`shakenfist/constants.py`) answers `false` for `capacity_claim`, and the
stage is in neither `TRANSIENT_CAPACITY_STAGES` nor `PERMANENT_CAPACITY_STAGES`,
both beside it.

Only an admission which counts against the claim can be refused this way. A
placement recorded for an instance which is already running on a node is not
refusable, so a claim can still be found over its limits; the
`placement admitted over namespace capacity claim` event records that.

## The 507 for booked room

A [shape hold](scheduler.md#shape-holds) is room a claim has booked on a node
for instances it has not created yet. The node guard counts it as committed,
so it refuses every other namespace's creates on that node while the hold
stands, even though nothing is running in it. When a create is refused for that
reason on every candidate, the response is a `507` like any capacity refusal,
but its stage says the room is booked and not used:

```json
{
  "error": "no node had capacity for this instance, 3 candidates refused it because the room they have left is booked by a capacity claim",
  "status": 507,
  "stage": "capacity_held",
  "transient": false
}
```

The body is the ordinary four-field `507` body. `stage` is always
`capacity_held` and `transient` is always `false`, and the response carries **no
`Retry-After` header**: a hold is room nothing is using, so no teardown
elsewhere returns it and no wait shortens it. A client which read
`capacity_guard` here would retry a refusal that waiting cannot clear.

`capacity_held` is published only when *every* candidate refused the create,
every refusal was a node refusal, and on each node the booked room alone made
the difference: with the booked room taken back out, the create would have fit
on every dimension. Any other mixture stays `capacity_guard` and transient,
including a walk where one candidate was genuinely full, a walk where a
candidate was refused on the `demand` term, and a walk where a claim or the
cluster refused. That is the conservative direction on purpose: a cluster which
is really full must not be reported as one which is merely booked, because the
first is cleared by a teardown in seconds and the second sends an operator
hunting for a holder who is not the problem.

What to do about one, in the order which usually works:

- **Find the holds** on the nodes concerned. `GET /admin/resources` reports
  each node's `cpu_held`, `ram_held_mb` and `disk_held_gb`, which is what tells
  you a node carries booked room at all. Finding *whose* it is takes two steps,
  because there is no read from a node to the bookings on it: list the
  cluster's claims with `GET /admin/claims`, then read each claim's
  `GET /auth/namespaces/<namespace>/claims/<claim>/holds` and match on
  `node_uuid`. On a cluster with many claims that is laborious, and a
  node-scoped hold read is future work rather than a route you have missed.
- **Ask the holder to spend or release** them, or release them yourself with
  `DELETE` on the hold.
- **Add capacity**, or create the instance in the namespace which holds the room,
  where it consumes a hold instead of competing with one.

As with the claim refusal, read `transient` rather than the stage name:
`capacity_refusal_is_transient()` (`shakenfist/external_api/base.py`) answers
`false` for `capacity_held`, and the stage is in neither
`TRANSIENT_CAPACITY_STAGES` nor the permanent set in `shakenfist/constants.py`.
The stage is published on the instance's `error_stage` field too, for a create
which was refused after it was accepted.

A create which names a hold with the `hold` parameter and cannot use it is not
this refusal either. It gets one of three answers: a `404` if the uuid is not a
hold of the active claim of the instance's namespace, a `409` with a `reason`
key if the hold cannot be used, or -- when the node the hold is booked on was
dropped by a momentary shortage -- a transient `507` naming the stage which
dropped it. All three are set out under
[a create which names a hold](#a-create-which-names-a-hold) below, and under
[the hold parameter](scheduler.md#how-a-create-uses-a-hold).

## Refusals of a claim request

Everything above is about a create. The requests which make and change a
[claim](scheduler.md#namespace-capacity-claims) and its
[shape holds](scheduler.md#shape-holds) are refused with the same contract
where the refusal is a capacity refusal. A capacity refusal of a
claim request carries `error`, `status`, `stage`, `transient` and a
`dimensions` array, and a transient one carries a `Retry-After` header:

```json
{
  "error": "the cluster does not have the capacity to promise this claim: cpus (limit 4096, used 4090, requested 16)",
  "status": 507,
  "stage": "capacity_guard",
  "transient": true,
  "dimensions": [
    {"dimension": "cpus", "limit": 4096.0, "used": 4090.0, "requested": 16.0}
  ]
}
```

| Refusal | Status | `stage` | `transient` | `Retry-After` |
|---|---|---|---|---|
| The cluster cannot promise a claim being created or grown | `507` | `capacity_guard` | `true` | yes |
| The claim's own limits are too small to book a shape | `507` | `capacity_claim` | `false` | no |
| No node has the room left to book a shape, and booked room alone refused the node | `507` | `capacity_held` | `false` | no |
| No node has the room left to book a shape, otherwise | `507` | `capacity_guard` | `true` | yes |
| The cluster capacity accounting is not available yet | `503` | none | not published | yes |
| The claim was changed concurrently and the update gave up | `503` | none | not published | yes |
| The namespace already holds an active claim | `409` | none | not published | no |
| The claim cannot shrink below what it is using | `409` | none | not published | no |
| The claim is no longer active | `409` | none | not published | no |
| The claim was deleted before the request reached it | `404` | none | not published | no |

A refusal with no `stage` is not a capacity refusal, and its body is the
ordinary `error` and `status` and nothing else. The two `503`s say "please
retry" in their message and carry a `Retry-After` for the same reason, without
a stage: the first means the accounting is not built yet, which is normal for a
cluster's first few minutes, and the second means a concurrent update beat the
request, and neither refused anywhere in a capacity walk. Both belong to
creating and growing a claim: **booking shape holds cannot be refused for
either**, so a `503` from that request is the generic one every endpoint in
this API can answer -- the database tier or the lock service out of reach --
and it carries the same `Retry-After`. As everywhere in this
API, read `transient` rather than the status code or the stage name.

**Why the claim's own ceiling is a `507` here and a `403` for a create.** A
create refused by the namespace's own ceiling is a
[`403`](#the-403-for-a-namespace-over-its-claim), and the reasoning for that
status applies to a booking too: the cluster could have served the request, and
the ceiling the namespace set for itself is what said no. A booking which hits
the claim's ceiling is nevertheless still a `507`. That is deliberate and is
not an oversight. The status is the one part of this response which existing
callers already switch on, and the field which tells a caller what to do is
`transient`, which is now published and is `false` here, so a caller does not
wait for room that is not coming. A non-transient `507` is also not a novelty:
`capacity_held` is exactly that. If you are writing a client, do not infer
anything from the status beyond the class of the failure; read `stage` and
`transient`.

**`dimensions` and the sentence agree by construction.** Each entry in
`dimensions` carries `dimension` and, where the refusal could report them,
`limit`, `used`, `requested` and `shortfall`. Which dimensions are listed is
decided in one place for every capacity refusal in the API: only the
dimensions which actually failed, when the refusal says which, and all of them
otherwise. The sentence in `error` is rendered from that array, so it names
exactly the dimensions the array lists and no others. An empty array means no
detail was reported, never that nothing was over.

### A create which names a hold

A create which names a hold with the `hold` parameter is placed on the node
that hold is booked on, or not at all. If the placement walk dropped that node
before the create could use it, the answer depends on why, and it is one of two
responses:

- **A `507` naming the filter stage which dropped the node**, with
  `transient: true` and a `Retry-After`, when a wait would clear it: the
  stages `sufficient_idle_cpu`, `sufficient_idle_memory`,
  `sufficient_free_disk`, `sufficient_idle_disk` and `queue_state`. This is
  the same momentary shortage any other create would be refused with on that
  node, and it is classified by the same function, so a client which retries
  transient refusals retries this one without knowing a hold was involved.
- **A `409` with `reason: node_not_a_candidate`**, not transient and with no
  `Retry-After`, when no wait would clear it, because the node was dropped at
  `is_hypervisor`, `cpu_max_per_instance` or `affinity_constraints`; or when
  the walk recorded no stage against that node at all.

The second condition needs explaining, because absence is an answer here and
not a gap. Only the scheduler's filter stages record a node they drop. The
narrowing which keeps only the highest-scoring affinity group is not a filter
stage: it sets nodes aside because of the company they would keep, and records
nothing against them. So for a node set aside that way there is no stage which
could honestly be named, and publishing one would be a guess presented as a
fact. The `409` is the truthful answer, and it is why `node_not_a_candidate`
is wider than any one cause. Waiting does not help there either, because the
instance's own affinity is what excluded the node.

The hard constraint stage is the recorded half of that same story:
`affinity_constraints` drops the nodes a `require_with_tag` or
`require_without_tag` excludes, so a booked node excluded that way *is* named
in the map and still gets the `409`, because the exclusion is the instance's
own and no wait changes it. The two affinity tiers therefore reach the same
answer by different routes, one with a stage and one without.

`pre_schedule` is not in that list, and cannot be: it publishes the candidate
set before any node has been dropped, so it never records a node. A walk which
had nothing to start with raises there and is answered by the `507` for an
empty walk, not by this refusal.

### The retained hold fields

Some refusals of a create which named a hold also carry `hold`, the uuid it
named, and `hold_retained: true`, saying the room is still booked. Where the
pair is present it is always true: nothing on a refusal path releases or
consumes a hold, so a caller which was refused does not need a second request
to find out whether it still has its room. The rules below say which refusals
carry it.

The pair accompanies the capacity refusals (the `507`s above, including a `507`
from the walk emptying), the `409` with `reason: node_not_a_candidate`, and the
`409` for an unsatisfiable hard affinity, which carries no `reason` key because
the constraint is in its sentence. That last one is not about the booked node at
all -- the instance's own affinity emptied the walk -- but the room is booked
after it exactly as it is after the others, and a client is not asked to know
which refusals are the exceptions.

It is absent from every refusal carrying `consumed`, wherever on the path it is
answered, because a consumed hold did not survive for this caller. `displaced`
and `too_small` do not carry it today either, at either site that answers them
(before the instance exists, and late, after it does), although the booking is
untouched by them.

The one exception to "every `507`" is the pair of `507`s the admission guard
answers for a create pinned to a hold's node (`capacity_guard` and
`capacity_held`): they carry neither the pair nor a `reason` today.

**The fields appear only where the caller named a hold.** A create which
named nothing can still consume a hold: the placement walk resolves whichever
of the namespace's holds fits best, and the request handler is never told that
one was involved. So a refusal of such a create carries no `hold` field even
when a hold was in play. What a caller needs in order to decide whether to
come back is the `stage` and `transient`, and both paths publish those. Do not
read the absence of `hold` as meaning no hold was booked.

## The refusal on the instance

Not every refusal is a `507`. A create which the scheduler accepted can still
be refused later, when the chosen node runs preflight and finds it no longer
has room: there is no request left to answer by then, so the server errors the
instance and queues its delete instead. The instance carries the same two
fields in that case, beside the message:

```json
{
  "state": "error",
  "error_message": "Unable to find suitable node",
  "error_stage": "capacity_guard",
  "error_transient": true
}
```

`error_stage` and `error_transient` mean exactly what `stage` and `transient`
mean in a `507` body, and are computed by the same helper, so the two cannot
disagree about the same refusal. They describe the error the instance is
carrying now: an error which is not a placement refusal publishes
`error_stage: null` and `error_transient: false`, and a placement which is
later admitted clears them. A refused `POST /instances` leaves its instance
record behind in an error state too, and that record carries the same fields as
the `507` which refused it.

A client waiting out a refusal reads `error_transient` rather than matching
`error_message`, for the same reason it reads `transient` rather than the
status code. The Ansible collection's `sf_instance` `capacity_wait` does; it
falls back to matching the two historical abort messages only against a server
which does not publish the field.

## Retry-After header

A transient `507` includes an HTTP `Retry-After` header:

```
Retry-After: 15
```

The value is **always 15 seconds** for all transient capacity refusals. It is not
computed per-refusal.

The same header, with the same figure, is also sent on the `503` the API
answers when the database tier or a node's lock service cannot be reached, so
a `Retry-After` in a client's log is not by itself evidence of a capacity
refusal -- read the status code with it. The two `503`s a claim request can be
answered with carry it too, for the same reason. Those two conditions are retryable for
their own reasons, and share the figure rather than inventing a second one; see
[writing an endpoint](../developer_guide/writing_an_endpoint.md).

### Why 15 seconds

The `15` is the default delay that the server itself uses when it defers work
(`BaseClusterOperation.defer()`'s 15-second default). This makes the promise
honest: the number a client is told to wait and the number the server waits
before re-examining deferred work were chosen to match.

The server has no way to know which instances are being deleted at the moment a
refusal happens, so it cannot compute how long until freed capacity reappears.
A computed number would imply knowledge the server lacks. `15` is instead chosen
to clear the metrics path with good margin: measured across three CI topologies,
a node's `cpu_measured` drops 5.3-5.6 seconds after an instance is destroyed, so
15 seconds clears that lag by roughly three times.

The `Retry-After` header is **not** configurable per-cluster or per-request. If
your workload or network requires a different retry delay, it belongs in a client
library or operator tooling that wraps the API, not in the server.

## Client-side retry

!!! note "Needs client 0.8.4 or later"

    The `retry_transient_capacity` flag described below is carried by
    `shakenfist-client` 0.8.4 and later. Passing it to a `Client` from an
    older release raises `TypeError`.

    The server half of the contract described above is live regardless: the
    `Retry-After` header and the `stage` and `transient` body fields are
    readable by any HTTP client today, and implementing the retry yourself
    needs nothing from the library. The header is also published in the
    OpenAPI specification the cluster serves, so a generated client can
    discover it; the `stage` and `transient` body fields are published as
    an example rather than as a schema.

The `shakenfist-client` Python library includes an optional retry for
transient refusals. It is **off by default**.

### Enabling the retry

To enable automatic retry on transient refusals, pass the `retry_transient_capacity=True`
flag when constructing a `Client`:

```python
from shakenfist_client import Client

client = Client(..., retry_transient_capacity=True)
```

### Retry behavior

When enabled, the client will:

1. Catch a `507` response marked `transient: true`.
2. Sleep for the duration specified in the `Retry-After` header (with bounds
   `[1, 60]` seconds to protect against hostile or malformed headers).
3. Retry the **same request** (same instance name, same parameters).

Two separate bounds stop that loop, and whichever is reached first re-raises the
server's own refusal, so a caller sees exactly the exception it would have seen
with the flag off:

- **The caller's deadline**, if one was passed to the API call. This bounds the
  sleeping; the request issued after the last sleep is not itself cut short, so
  a call can return a round trip after its budget.
- **An attempt cap** of five, because the deadline alone is a poor bound on what
  replaying costs the *cluster*. Every refused create still costs an instance
  record, IPAM allocations, an event trail and a delete operation, at the moment
  the cluster is busiest. An `ASYNC_BLOCK` caller with no timeout of its own has
  an hour of budget, which at a fifteen second hint is around 240 replays.

Retries are not attempted for `507` responses that are not marked as transient
-- which includes every structural refusal listed above -- or for other HTTP
status codes.

### Why the retry is off by default

The retry is useful for operators, command-line tools, and workloads that can
tolerate variable latency. It is off by default because:

- Blind retries hide latency from callers and monitoring systems that want to
  understand how long an operation took. Some callers (like test suites) have
  their own higher-level retry logic that tracks this visibility and would be
  undermined by an inner retry loop.

- The retry replays the identical request body. If an instance was deleted due
  to the refusal (which can happen during cleanup of failed creates), the same
  name is still in use and the retry will fail again with the same error.

- A refused create holds its allocated addresses until its delete is processed,
  so a long wait against a small network can run out of address space before it
  runs out of budget. It does *not* hold capacity: the ledger is charged in the
  same database transaction that writes the placement, and a refusal rolls that
  transaction back.

The client library makes the feature available to every caller; operators and
tools that want it can turn it on. Test suites and other latency-aware workloads
should leave it off.
