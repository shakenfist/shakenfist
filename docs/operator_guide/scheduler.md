# Scheduler

The scheduler decides which hypervisor a new instance lands on. It
runs in-process in each `sf-api` worker (there is no scheduler
daemon), consulting the `node_metrics` table that the resources
daemon republishes within about five seconds of the active-domain set
changing and otherwise at least once a minute, and caching its view
for `SCHEDULER_CACHE_TIMEOUT` (default 5s). Placement is therefore
always made against a slightly stale snapshot; the ordering
behaviour described below is designed around that fact.

## The placement pipeline

A scheduling request walks an ordered set of stages. Hard filters
drop nodes that cannot host the instance; the survivors are then
ranked. Every stage emits an audit event against the instance, so
a placement decision can be reconstructed after the fact (see
[Diagnosing a placement decision](#diagnosing-a-placement-decision)).

1. **Hypervisor check** -- only nodes reporting
   `is_hypervisor` are candidates. Nodes that are not "active"
   (those in `error` or `missing`) are excluded before this stage,
   so a node whose storage has failed stops receiving instances
   (see [Node resource health](node_health.md)).
2. **Per-instance vCPU limit** -- the request must fit libvirt's
   per-domain vCPU maximum on that node.
3. **CPU admission** -- allocated vCPUs (including this request)
   must stay under `schedulable threads x CPU_OVERCOMMIT_RATIO`.
   The node is charged whichever is larger of its measured running
   vCPUs and the `used_cpus` its capacity counters already record.
   See [CPU overcommit](#cpu-overcommit).
4. **RAM admission** -- the node must retain its published memory
   reservation after placement, KSM overcommit must stay
   under `RAM_OVERCOMMIT_RATIO`, and -- because both of those are
   measurements which lag placement -- the memory the node's capacity
   counters already record must leave room under the counters' own
   limit. See [Guest memory returned to the
   host](#guest-memory-returned-to-the-host) for how much of a guest's
   memory a node is actually charged.
5. **Disk capacity** -- requested disk must fit while leaving the
   node's `NODE_DISK_RESERVATION_GB` free on the instances/blobs
   filesystems. The candidate node publishes its own reservation as
   the `disk_reservation_gb` metric, so admission honours that
   node's per-host value rather than the evaluator's own config.
6. **Hard affinity constraints** -- if the instance requested
   `require_with_tag` or `require_without_tag`, nodes which do not
   satisfy them are excluded. This is admission, not ranking: a node
   without a matching co-located instance cannot host this instance
   at all. If it empties the candidate set the create fails with a
   **409**, not a 507, because the cluster is not full -- it simply
   has nowhere that satisfies the constraint, and no amount of added
   capacity would change that. The stage is skipped entirely when no
   hard constraint was requested.
7. **Affinity** -- surviving nodes are scored against the
   instance's affinity tags and only the highest-scoring group
   continues. Skipped when the instance requested no affinity, since
   a scorer with nothing to score cannot change the ordering.
8. **Queue health** -- nodes with more than 20 waiting queue jobs
   are excluded; they are not keeping up.
9. **Disk bandwidth** -- nodes whose disks are saturated (busy
   more than 120% of wall time across spindles) are excluded.
10. **Load ordering and weighted selection** -- the survivors are
   ordered by CPU load and committed RAM, best first, and a
   weighted-random shuffle spreads work across similar nodes. No
   node is dropped here. See below.

Stages 1 to 5 are **pre-filters**: they answer, from a metrics
snapshot up to a minute stale, whether a node probably can host the
instance. The CPU, RAM and disk filters are ledger-aware -- they read
the same counters the admission guard draws down -- but they are a
cheap prune of the candidate list, not a second decider. They are not
the admission decision -- that is a separate, atomic capacity claim
made once a candidate is chosen (see [Admission is a guarded capacity
claim](#admission-is-a-guarded-capacity-claim) below), so a node that
survives every pre-filter here can still be refused there if another
concurrent create took the last slot first.
Stages 8 and 9 are **load shedding**: they answer whether a node is a
good idea right now. Affinity sits between the two deliberately. A
busy node is still a node the user asked for, so load shedding may
narrow the winning affinity group but never moves placement out of it
-- if queue health and disk bandwidth would eliminate every member of
that group, they are ignored and an audit event `schedule keeping
affinity despite transient load` is recorded. The pre-filters are
never overridden this way: a node that cannot fit the instance is not
scored for affinity in the first place. If load shedding eliminates
*all* candidates, the schedule still fails with a 507 as before.

Before this ordering, a momentary IO burst on the node an instance
was affine to silently placed it anywhere with headroom, and the
anti-affinity case could leave an instance on the one node it was
asked to avoid.

There is deliberately no network stage. A node publishes its interface
errors, drops and link state (see [Network link
health](node_health.md#network-link-health)), but nothing here reads
them: shedding work from a node because of its error rate is a less
safe inference than shedding it for disk busy time, and there is no
measured threshold to gate on yet. Alert on those metrics instead.

## Asking whether a set of instances would fit

`POST /placement` asks the placement pipeline above whether a set of
instances *would* be placed, before anything is created. The request is
a list of shapes -- `cpus`, `memory` in megabytes, optionally `disk` in
gigabytes (or a `disk_spec` list in the form an instance create takes),
an optional `affinity` document and an optional `count`. Each shape is
walked through the real stages in order, and is charged to the node it
would land on before the next shape is considered, so a set is never
told that two of its members fit in one node's worth of room. Any
authenticated caller may ask, and the question is evaluated in the
caller's own namespace, so affinity stages count only that namespace's
instances. A client learns the endpoint exists from the
`placement-query` capability.

* **It writes nothing and publishes nothing of its own.** No instance,
  no capacity counter and no claim is created or changed, and the
  placement walk publishes no audit events, so a speculative query
  leaves no trail against anybody's instance. The only event a query
  causes is the `token used to authenticate request` audit event that
  every authenticated request records on the caller's own namespace.
* **The answer is advisory and racy by construction.** Nothing is
  reserved. Room found by a query can be gone by the next request, and a
  create is still admitted or refused by the guarded capacity claim
  described below. Treat `fits: true` as data about the cluster a moment
  ago, not as a promise.
* **A set which does not fit is a 200, not a 507.** The question was
  answered successfully; the answer is `fits: false`. The response names
  the pipeline `stage` which emptied the candidate list (for example
  `sufficient_idle_memory`, in the same vocabulary the placement events
  use) and the index, `shape`, of the shape being walked, counted after
  `count` has been expanded. `shape` is null where the refusal did not
  come from walking a member of the set. A 507 remains what a create
  gets. A 503 means the database could not be reached and the question
  could not be answered; retry.
* **Admission-only stages are never a query's answer.** `capacity_guard`
  is the one of these. It is raised by the guarded capacity claim a
  create makes against the ledger, not by any filter in the walk, so it
  can reach a create's 507 and can never be a query's `stage`. A query
  answering `fits: true` followed by a create refused at
  `capacity_guard` is the ledger having moved in between, not the query
  and the create disagreeing about the pipeline. Anything scoring
  predictions against real refusals should expect that label on the
  refusal side only.
* **Per-node detail requires admin.** A cluster administrator also
  receives, for a set that fits, a `shapes` array in the order asked,
  giving each shape's chosen `node` and its `candidates` (the chosen
  node first, followed by fallbacks). Every other caller receives only
  the set-level verdict, including the refusing stage, because node
  identity is cluster topology that no other endpoint gives to a
  non-administrator.

  That boundary accepts a residual disclosure rather than closing it.
  The set-level verdict and the refusing stage are enough to bisect the
  largest single node's free memory, vCPUs or disk in a handful of
  requests: ask for a shape, halve or double it according to the answer,
  and read the stage to learn which dimension ran out. A tenant could
  already learn the same by attempting creates, but each attempt cost a
  507 and left an audit event on an instance, whereas a query is cheap
  and — by the first property above — writes nothing against any
  instance. It is not invisible: like every authenticated request, each
  query records a `token used to authenticate request` audit event on
  the caller's own namespace, naming the key, the method, the path and
  the remote address. That event does not carry the shapes asked about,
  so a namespace's events show how often it queried but not what it
  learned. Writing nothing against instances is listed here as a
  benefit, and for the consumers this endpoint was built for it is one;
  it is also what makes the content of this probing unrecoverable after
  the fact. Treat per-node figures as administrative, and cluster-wide
  extremes as information any authenticated caller can obtain.
* **The set is bounded.** A query may ask about at most 64 shapes,
  counted after each shape's `count` is expanded. More is a 400 naming
  the bound. A short request body can otherwise buy a long walk.

### Why `GET /admin/resources` does not answer this

The first instinct when asking "is there room?" is to read
`/admin/resources`. It cannot answer the question: whether a node has
room is a verdict about a *shape*, and that endpoint takes no shape. It
reports per-node figures, not whether a particular request would be
accepted by the filters, affinity stages and the capacity guard. Deriving
an answer from those figures by hand is a second, independent
implementation of the pipeline which will drift from the real one. To
get a per-node answer, ask `POST /placement` with the shape you care
about, as an administrator.

## System reservations

Some of a machine's capacity is never offered to instances. Each
node carries three **per-node** reservation values -- RAM, CPU and
disk -- set through that node's `/etc/sf/config`, which the deploy
templates per host. These are ordinary node-local config keys, not
cluster config: they are **never** set with `sf-ctl set-config`,
which only reaches cluster-wide values. The resources daemon reads
its own node's values, computes the *schedulable* remainder, and
publishes it in `node_metrics`; the scheduler consumes the
published values rather than recomputing them.

Keeping them out of cluster config is a hard requirement rather than a
convention, because of how the two configuration layers compose.
`/etc/sf/config` is read by systemd as an `EnvironmentFile`, and then
`load_cluster_config()` writes every `cluster_config` row which names
a declared configuration option into the environment *over the top of
it*. So a single
`sf-ctl set-config NODE_RAM_RESERVATION_GB ...` would not set one
node's reservation — it would override every node's, silently, and the
per-host values the deploy templated would stop having any effect while
still being visible in each node's `/etc/sf/config`. A key is per-node
only for as long as no `cluster_config` row shares its name. If one is
ever set by mistake, `sf-ctl unset-config` removes it.

- **CPU** -- `NODE_CPU_RESERVATION_THREADS` (default 2) is a count
  of hardware **threads**, not physical cores, reserved for the
  operating system and host-level services. It is subtracted
  directly from the node's thread count; there is no cores-to-threads
  conversion in the arithmetic that scheduling uses (an informational
  `cpu_cores_reserved` field derives a core-equivalent for display,
  but nothing in admission consumes it).
- **RAM** -- `NODE_RAM_RESERVATION_GB` (default 2.0) is the amount
  of RAM, in GB, held back for the operating system and host-level
  services.
- **Disk** -- `NODE_DISK_RESERVATION_GB` (default 20.0) is the free
  disk, in GB, kept on the instances and blobs filesystems. It is
  published as the `disk_reservation_gb` metric and applied at both
  allocation points.

There is no separate reservation added on nodes carrying a
cluster-wide role (network node, database node). Instead, the
Ansible deploy computes a per-host *default* for each of the three
values that already accounts for a node's roles -- each host's own
10% of RAM floored at 2 GB, plus a 4 GB bump on network/database
nodes, for RAM; `(1 + 1 if network/database else 0) * 2` threads for
CPU; and a flat 20 GB for disk -- and only fills that default in
when the operator hasn't already set the value. An operator can
override any of the three per host in inventory (`host_vars` or
`group_vars`), which is the supported way to give a specific node
(for example one also running an unrelated sensor workload) extra
headroom.

The CPU formula assumes two hardware threads per core, which is where
the `* 2` comes from. On a node without hyperthreading that
over-reserves by about one thread; the approximation was accepted
rather than reading CPU topology facts at deploy time, and a per-host
override is the answer where it matters. Note also that the RAM
default is each host's *own* 10%, where the cluster-wide key it
replaced collapsed to a single figure taken from one host — so on a
cluster of unequal machines the per-node defaults are a correction, and
will not match what was reserved before.

The published fields are `cpu_cores`, `cpu_threads`,
`cpu_cores_reserved`, `cpu_schedulable` (threads),
`cpu_cores_schedulable`, `memory_reserved_mb` and
`disk_reservation_gb`. On Intel hybrid CPUs the daemon also
publishes `cpu_cores_performance` and `cpu_cores_efficiency`; these
are informational and nothing in scheduling consumes them yet.

Two safety clamps bound an over-large reservation: `cpu_schedulable`
floors at one thread, and the memory reservation is capped at half
the machine, so a small node carrying every role can still schedule
something. When a clamp engages the node publishes
`cpu_reservation_clamped` or `memory_reservation_clamped` as true
(also reported per node by `/admin/resources`) and records an audit
event against the node on the transition -- so a node reserving all
of its CPU is distinguishable from one with a genuinely spare
thread. A clamped node is a configuration problem to fix (shrink the
reservation or grow the node), not an error: the clamped values are
what scheduling uses.

## Guest memory returned to the host

Instances are given a virtio balloon device with **free page
reporting** enabled. When a guest frees a page, its kernel tells the
balloon driver, and the host releases the backing memory
(`MADV_DONTNEED`) instead of holding it. Without this a guest's host
footprint is a high-water mark: memory a workload touched once stays
charged to the hypervisor for the life of the instance, and the only
way the host can reclaim it under pressure is to swap it out. On one
production node an idle CI runner was found holding 4.9 GB of its
pages in host swap while reporting 4.7 GB free inside the guest, on a
node that was 109% committed and still being placed on.

Things worth knowing about it:

- **This is not ballooning.** The balloon target is never moved, so
  nothing shrinks a guest against its will. Only pages the guest has
  already decided it does not want are returned.
- **Guest page cache is not returned**, only free pages. A guest that
  has read a lot of data keeps that cache, and keeps the host memory
  backing it.
- **It is negotiated.** A guest kernel older than 5.7 does not
  advertise `VIRTIO_BALLOON_F_REPORTING` and simply declines, behaving
  as it always has. The host needs QEMU 5.1 or newer and libvirt 6.9
  or newer, which every supported platform satisfies.
- **The guest can take the memory back at any time.** A returned page
  is re-faulted on next use. Freed memory is an opportunity, not a
  permanent reduction in the instance's demand.

### What this changes about scheduling

The two RAM admission checks are affected differently, and the
difference matters when you are debugging a memory pressure incident:

- The **measured** check -- the node must retain its published memory
  reservation after placement -- reads the `memory_available` metric,
  which the resources daemon takes from the host's own view of free
  memory. Returned pages show up there, so a node running
  reporting-capable guests will admit work it previously would not.
  That is the point of the feature, but remember the previous bullet:
  those guests can re-fault the pages afterwards.
- The **allocation** checks are unchanged. KSM overcommit is computed
  from `memory_total_instance_actual`, which is the balloon
  allocation, and the [capacity
  counters](#admission-is-a-guarded-capacity-claim) count requested
  memory. Neither moves because a guest behaved well, so nodes are not
  packed harder on that basis.

### Only new domains get it

A libvirt domain definition is persistent, and Shaken Fist renders the
domain template only when the hypervisor has no definition for the
instance. An instance that already exists therefore does **not** gain
free page reporting from a power off and power on, a hypervisor
reboot, or a redeploy that ships the new template -- it has to be
recreated. This is most visible on exactly the long-lived instances
that stand to gain the most. See
[Upgrades](upgrades.md#free-page-reporting-applies-to-new-instances).

Once an instance is recreated, the `rss kb` figure in its usage events
steps down, because the qemu process really is holding less memory.
It is not comparable with the same instance's historical values. The
`actual kb` figure in those events is the balloon allocation and does
not move, so anything billing on allocation is unaffected.

## Load-aware ordering

Candidate nodes that survive the hard filters are bucketed by
**load per schedulable thread** (`cpu_load_1 / cpu_schedulable`),
expressed as a fraction of `SCHEDULER_TARGET_LOAD` -- where that
pressure is full -- and banded in thirds of it. The list is ordered
lowest band first. At the default 0.75 target load a band is 0.25
load per thread wide, which is what the ordering was measured
against. Normalising by size is what lets a cluster of differently
sized machines compare fairly: an idle 24-thread node and a
struggling 12-thread node no longer look equivalent just because
both have a load average under 1.0.

RAM commitment participates in the same banding: each node's
charged memory (the larger of its capacity counters'
`used_memory_mb` plus `held_memory_mb` and its measured instance
allocation) as a fraction of its memory limit is banded in the same
thirds, and a node ranks by whichever of its two bands is worse.
Each pressure is banded as a fraction of its own full point rather
than as a raw figure, so a node at the target load and a node at
its memory limit land in the same band, and retuning
`SCHEDULER_TARGET_LOAD` moves where CPU is full without silently
reweighting CPU pressure against memory pressure (issue 5116).

Without the memory band, a node carrying RAM-heavy but CPU-idle
instances looks like the *best* candidate precisely because of the
workload that makes it dangerous, and attracts every large instance
in a burst until the capacity guard finally refuses it -- observed
on a production cluster as one node at 109% of physical RAM
sustaining swap and OOM kills while its peers sat a third full
(issue 3636). Because the charged fraction is read from the
counters that admission draws down, it moves with every placement
rather than with the metrics refresh, so even a burst against one
frozen metrics snapshot sees each placement land. It charges what
the [node guard](#admission-is-a-guarded-capacity-claim) charges,
holds included: a node whose limit is largely booked by a capacity
claim's unconsumed holds would otherwise rank in the idlest band
and then narrowly pass the guard, which is the same funnel one
dimension further on.

This stage **orders** the candidate list; it does not shorten it. A
band says a node looks busier right now, not that it cannot host the
instance -- every node reaching this stage has already passed every
pre-filter. Because admission is a guarded claim that can refuse the
node at the head of the list, a caller that runs out of candidates
fails a create the cluster had room for, so the busier nodes stay in
the list behind the preferred ones for the walk to fall through to.

The bands are deliberately coarse. The metrics snapshot can be up
to a minute stale, so a burst of instance creates is scheduled
against essentially frozen numbers; fine-grained ranking would
send the entire burst to whichever node looked best at the last
refresh. Coarse bands keep genuinely similar nodes interchangeable
so a burst spreads across them.

Within a band, ordering is a weighted shuffle rather than a uniform
one. A node's weight is its load headroom toward
`SCHEDULER_TARGET_LOAD` (default 0.75 per schedulable thread),
scaled by its uncommitted RAM fraction:

    weight = max(0.1, SCHEDULER_TARGET_LOAD x cpu_schedulable - cpu_load_1)
             x max(0.1, 1 - ram_committed_fraction)

`ram_committed_fraction` is the same charged fraction the band
reads, so held room costs weight as well as band. A machine with
twice the headroom draws roughly twice the share of a burst. Every
band is shuffled this way, not just the first choice from the best
one, because callers fall through to later candidates when a
placement fails.

### RAM overcommit

`RAM_OVERCOMMIT_RATIO` (default 3.0) bounds allocated guest memory
per unit of physical RAM, both in the RAM pre-filter and in the
capacity counters' memory limit. The default is **KSM-optimistic**:
it assumes most guest pages deduplicate, which holds for fleets of
many near-identical, mostly-idle guests and does not hold for
workloads that dirty most of their allocation with unique pages
(CI runs, databases, container hosts). On one production CI cluster
KSM recovered ~11.5 GB on a 64 GB node carrying ~96 GB of nominal
guest RAM -- nowhere near the deficit -- and the node took repeated
OOM kills of instance kvm processes. Low-dedup fleets should set
the ratio much closer to 1.0-1.25 via cluster config.

## CPU overcommit

`CPU_OVERCOMMIT_RATIO` is how many vCPUs may be admitted per
schedulable thread (logical CPU). The default is 3.0, measured on
a CI-dominated cluster where busy hypervisors sustained 2.3-3.0
allocated vCPUs per thread with RAM as the binding constraint.

The historic default of 16 dated back to assumptions about large
numbers of mostly-idle instances, and in practice never rejected a
node -- RAM always bound first. If your workload matches that older
assumption (many small, mostly-idle instances), the historic
behaviour can be restored with `CPU_OVERCOMMIT_RATIO=16` and
`NODE_CPU_RESERVATION_THREADS` / `NODE_RAM_RESERVATION_GB` set to
zero per node.

Note that on a cluster already packed beyond the new cap, existing
instances are untouched but new schedules to full nodes are
refused until they drain.

This is a pre-filter, not the admission decision, but it is sized
from both of the figures admission cares about. A node is charged
whichever is larger of `cpu_total_instance_vcpus` -- the resources
daemon's count of *running* libvirt domains, republished within about
five seconds of the active-domain set changing, and otherwise at least
once a minute -- and `used_cpus` from that node's capacity counters. The
measurement alone lags reality, because an instance still fetching
its image has no domain to measure yet, so a node whose capacity is
fully claimed can measure as completely idle for minutes. Reading the
counters here means such a node leaves the candidate list at this
stage instead of surviving to be refused by the guard. The RAM
pre-filter reads the counters the same way -- a just-placed instance
that has not yet faulted its allocation in is invisible to
`memory_available` for even longer than it is to the vCPU count --
so only the disk pre-filter remains sized from published
measurements alone.

An instance being rescheduled is not charged for itself on the node
it is already placed on, and a node with no capacity row -- one
mid-upgrade, or one the reconciler declined to size -- is charged
nothing, because admission will let it through unguarded too. That
is also true of a cluster whose reconciler has not completed a pass
yet, where *no* node has a row: the elected cluster node's
maintenance pass forces a reconcile as soon as it sees an active
hypervisor with fresh metrics and no capacity row, so that window
closes roughly a minute after the hypervisor's metrics become visible
rather than waiting out the reconciler's five-minute cadence (see
[the database internals
guide](../developer_guide/database_internals.md)). That minute is not
the dominant term -- most of the wait is for the resources daemon to
publish metrics at all, and a cluster which has just started has no
running domains whose set could change, so that publish waits out the
once-a-minute floor -- and an admission made inside either window says
so on the instance's `instance placed without capacity guard` event
with a `reason` of `never_reconciled`.

See [Admission is a guarded capacity
claim](#admission-is-a-guarded-capacity-claim) for the check that
actually admits or refuses a placement, and closes the burst window
a pre-filter cannot.

## Admission is a guarded capacity claim

The pipeline above orders and prunes candidates from a metrics
snapshot (and, for CPU, the counters below); it is not what admits
an instance. Once a candidate is
chosen, `Instance.place_instance()` makes one atomic claim against the
allocation-denominated counters in `scheduler_node_capacity` and, if the
instance's namespace holds a capacity claim, `namespace_claims` (see
[Namespace capacity claims](#namespace-capacity-claims)) -- the same database
transaction that writes the `placement` attribute and the node's
`instance_location` reference row. Two concurrent creates racing the
last slot on a node cannot therefore both be admitted, and RAM and
disk are protected the same way CPU is: all three dimensions are
checked against the allocation ledger, not just the pre-filters'
measurements above. See
[`docs/operator_guide/database.md`](database.md) for the RPCs and the
tables they draw down.

The node-side test in that claim is `used + held + request <= limit` for
each of cpus, memory and disk, where `held` is room a capacity claim has
booked on the node for instances it has not created yet. Booked room
therefore binds every namespace's creates on that node, not only the
claim holder's. The CPU and RAM pre-filters charge the same `held`
figure, and the live memory check treats a node's held memory as
resident, since a booked instance's memory will be. The claim and
cluster halves of the claim are unchanged: a hold sits inside its claim's
own limits, which the cluster already counts in full.

Each node's held room is published in `/admin/resources` as `cpu_held`,
`ram_held_mb` and `disk_held_gb`, beside the committed figures and with
the same convention that a node with no capacity row reports zero.
`cpu_available` and `ram_available` already have held room netted out of
them. `disk_available` does **not**: it is a filesystem measurement, and
the disk ledger is published beside it rather than folded into it. A
reader who wants the disk ledger reads `disk_limit_gb`,
`disk_committed_gb` and `disk_held_gb`. The disk pre-filter does not read
the ledger at all, so held disk becomes visible to a create only when the
guard refuses it, and the placement walk then moves to the next
candidate.

A claim holder books a hold with the REST API, described under
[shape holds](#shape-holds), and `held` is zero on any node nobody has booked
on. Until a cluster has holds on it, these terms change no refusal you will
see.

A refused candidate is not a failed create: there is a single shared
placement walk (`Instance.place_on_candidates()`) that both the create
path and the start-redirect operation use. It calls `place_instance()`
on each candidate in turn, and the guarded claim is the admission, so
one node being momentarily full only costs an extra round trip. Only
once every candidate has refused does the request fail, with a 507
reporting how many candidates refused it.
The per-candidate detail is in the audit events rather than in the
response body, so diagnosing a 507 means reading events -- but it is
split across two objects, because an instance's event log is readable
by the namespace which owns the instance and a node's is not. The
instance gets which node refused and at which stage (`cluster`,
`claim` or `node`), and then a set level summary on exhaustion:
`candidates_refused`, the `failing_stages` seen across the walk, and
the namespace's own claim where one refused. The figures the guard
compared -- the dimension(s) (`cpus`, `memory_mb`, `disk_gb`, or the
`demand` feedforward term described below) with their limits, usage
and held room, or the cluster's own totals for a cluster-stage
refusal -- are attached to **the refusing node's** events instead, so
read `sf-client node events <node>` for those. A node's event log is
busy (the resources daemon writes to it continuously), so narrow the
read rather than paging back through it:
`sf-client node events <node> --type audit --limit 500`. That split is
deliberate: those are the same per-node and cluster-wide capacity
figures `POST /placement` gates on administrator rights, and an
instance's events are gated on ownership alone (issue 5111). It is
the same audit detail the scheduler has always published, sourced
from the guard that actually admitted or refused the placement rather
than a snapshot of it.

One exception to the split, in the other direction: where the stage is
`claim`, the figures are the namespace's own claim limits, usage and
shortfall rather than anything about the cluster, and the 403 the
client receives already names them. Those stay on the instance, as
`claim_dimensions`, so the record and the refusal say the same thing.
The set level summary carries them too, but only where the claim
refused *every* candidate -- which is the same test that makes the
response a 403 rather than a 507, so the event never publishes a
figure the response withheld.

On the log stream (Loki) these refusal lines are now labelled with the
**node**, not the instance: the node's copy is the one that keeps the
echo, and the instance uuid travels inside `extra`. That applies to
`schedule candidate refused by capacity guard`, `instance placement
denied` and `placement recorded despite exceeding capacity guard`, so
a query or dashboard keyed on the `instance` field must read
`extra.instance` for these three.

The same split now covers the rest of the placement path. A
decision's per-node working -- each dropped candidate's `dropped`
reason, the affinity breakdown, the load detail and the selection
`weights` -- is recorded against the node the decision was *made* on,
and so are `instance placed`'s and `instance placement released`'s
`node_used_*` and `node_expected_demand`, and `capacity counter clamped
at zero`'s `clamps`. The instance keeps the shape of the decision
without its arithmetic: which candidates each stage left standing, the
node it landed on and what it drew down. See [Diagnosing a placement
decision](#diagnosing-a-placement-decision) for how to read the two
halves together (issue
[5128](https://github.com/shakenfist/shakenfist/issues/5128)).

The filter pipeline in front of that walk is evaluated for a requested
shape -- vCPUs, memory, disk, affinity and namespace -- rather than for
an instance, and it can evaluate several shapes at once, all or
nothing. Each shape is walked through every stage and charged to the
node it was given, on both the measured figures and the committed
counters, before the next is walked, so a set cannot spend the same
headroom twice; if any shape runs out of candidates, none are placed.
The only production caller today asks for one shape.

For details about the 507 response format, including the `Retry-After` header,
the `stage` field, and when a client should retry, see
[Capacity Refusals](capacity_refusals.md).

Ground-truth writers -- the cleaner's placement rewrites and the
queues daemon's startup reconciliation -- do not enforce the guard,
because they record where a libvirt domain already *is*: refusing to
record reality would just leave the counters wrong. A write that
pushes a node over its limit this way still updates every counter and
is recorded loudly in the instance's events, rather than silently
absorbed.

Of those two, only the startup reconciliation repairs a missing
`instance_location` row: the cleaner's per-domain rewrite early-outs
when the placement attribute already names the right node, so an
instance whose attribute is correct but whose reference row (and so
capacity charge) is missing stays under-counted until the node's
queues daemon next restarts. No current write path can produce that
divergence -- the attribute and the row are written by one transaction
-- so if you ever see a persistent under-count of a node's committed
resources, the remedy is a restart of that node's Shaken Fist
services, and the interesting question is what deleted the row.

`/admin/resources` (`summarize_cluster_resources()`) publishes `cpu_committed`
sourced from these same counters rather than a separate walk,
alongside `cpu_committed_row_present`: a node the reconciler has not
yet sized reports `cpu_committed` as zero *and*
`cpu_committed_row_present` as false, which distinguishes a genuinely
idle node from one that is admitting unguarded. It also publishes the
capacity row's own `limit_cpus` as `cpu_limit`, so a reader can compare
it against the live-derived `cpu_hard_max` and see the two ledgers
disagree; a node with no capacity row reports `cpu_limit` as `None`
rather than falling back to `cpu_hard_max`.

The disk dimension of the same row is published as `disk_limit_gb` and
`disk_committed_gb`, beside the measurement-derived `disk_available`.
The distinction matters because `disk_available` is headroom -- it moves
whenever a sibling creates or deletes an instance -- where the ledger's
ceiling is stable under load, so it is the figure to reason about "what
could this node ever accept?" against (issue 4208). The same
conventions apply: `cpu_committed_row_present` speaks for the whole row,
and an absent row reports `disk_limit_gb` as `None` with no fallback.

Those per-node fields cannot, on their own, tell you *why* a node is
uncounted. An empty read of the capacity table looks identical whether
the table is genuinely unpopulated -- a cluster the reconciler has not
reached yet -- or the read failed and the error was swallowed. The
response therefore also carries `capacity_degraded` in its `total`
block, forwarded from the same flag the scheduling path acts on. Read
it before reading anything else: when it is true, every node's
`cpu_committed` is zero and every `cpu_limit` is `None` for a reason
that has nothing to do with the cluster's actual load, and the CPU
pre-filter was equally blind for that moment. A sampler that treated
such a response as evidence of an idle cluster would conclude the
cluster is oversized precisely when its database is unwell.

## Namespace capacity claims

A **capacity claim** is a namespace's reservation of aggregate cluster
capacity: so many vCPUs, so much instance memory and so much instance
disk, held for the namespace against the rest of the cluster for as long
as the claim is active. It is a cluster-wide quantity, not a per-node
one -- a claim says nothing about *where* the namespace's instances land,
only how much of the cluster is set aside for them in total.

Claims are administered with `sf-client namespace claim` and its
`create`, `show`, `list`, `update` and `delete` verbs, which need
`shakenfist-client` 0.8.4 or later; the client's
[namespace claims page](https://github.com/shakenfist/client-python/blob/develop/docs/namespace-claims.md)
documents their options. Like the namespace's keys and mapping rules,
claims are admin-only. Scripts can use the REST API at
`/auth/namespaces/<namespace>/claims` instead, whose request and
response bodies are published in the
[OpenAPI specification](https://openapi.shakenfist.com). A namespace
holds at most one active claim.

### The ceiling is enforced

**A claim is a ceiling the namespace set for itself, and it binds.** A
placement that would push a namespace past the limits it claimed is
**refused**, with an HTTP 403 rather than the 507 every other capacity
refusal carries: the cluster could have served the request, and it is the
namespace's own ceiling which said no. The response names the claim and
each dimension that is over, and carries no `Retry-After`, because no
wait returns capacity the namespace is itself holding. Grow the claim or
delete instances in the namespace; the response format is described in
[capacity refusals](capacity_refusals.md#the-403-for-a-namespace-over-its-claim).

Two consequences worth being explicit about, because both surprise
people:

- A claim caps the claiming namespace only through that refusal. A
  placement which is not refusable -- one recorded for an instance
  already running on a node -- is still charged to the claim, so `used_*`
  on a claim can exceed `limit_*`, and the event below records it.
- What a claim *does* do immediately is reserve capacity **from everybody
  else**. The claim's limits are added to
  `cluster_capacity.claimed_*`, and the guard that admits instances in
  namespaces *without* a claim only lets them use what active claims have
  not spoken for. So an oversized claim starves unclaimed namespaces
  today, even though it does not bind its own. These are the cluster's
  two service classes: a namespace with an active claim is *claimed*,
  and what its claim holds is kept from every namespace without one and
  from every claim granted after it, while a namespace without one is
  *best-effort*, and competes for what the active claims have not
  spoken for.

The record of an exceedance which was admitted anyway is an audit event
on the *instance* whose placement crossed the line:

```
placement admitted over namespace capacity claim
```

It is emitted at warning level and carries `node`, `namespace`, `claim`
-- the uuid of the claim the placement was charged against -- and
`claim_dimensions`, one entry per dimension that is over, giving the
claim's limit, what the claim held before this placement, and this
placement's own allocation. `sf-client instance events <instance>` is
where to find it, and a search of the cluster's logs for that message is
how to answer "is anything over its claim".

The same facts are also recorded against the **namespace**, with the
placement's instance uuid added, because a claim's own events die with
the claim and growing a claim by delete-and-create is how many operators
do it. `claim` is what says which claim a namespace-trail event was
against once more than one has existed. It is deliberately distinct
from `placement recorded despite exceeding capacity guard`, which is a
different event about a different thing: that one says a ground-truth
writer was forced past a *node's* guard, this one says a placement was
charged to its *namespace's* claim and the claim is now over. That
other event is split across two objects like the refusals above --
the instance's copy names the node and the stage it was recorded past,
and the refusing node's copy carries the `dimensions` -- because the
limits a forced write exceeded are the node's own figures. This one is
not: a claim's limits are the namespace's own data, so
`claim_dimensions` stays on both copies. That is the same distinction
the refusals draw by stage, and it is made in one place for both:
`instance.tenant_claim_dimensions()`.

Both trails are admin-gated like the claim verbs themselves.
`sf-client namespace claim events <namespace> <claim-uuid>` reads the
claim's own events while it still exists, and
`sf-client namespace events <namespace>` reads the namespace's; over
REST they are
`GET /auth/namespaces/<namespace>/claims/<claim_ref>/events` and
`GET /auth/namespaces/<namespace>/events`. **An
operator calibrating a claim should read the namespace's events, not
the claim's** -- a claim's own events are removed by `hard_delete()`,
so the exceedance history that made the case for growing a claim
would vanish the moment an operator deletes and recreates it, which
is exactly how many operators grow a claim today.

Because a create that exceeds a claim looks exactly like a create in a
namespace with no claim at all, the event is the only observable
difference between a claim which was exceeded by an unrefusable placement
and no claim at all. If you are testing a claim's ceiling, assert the 403
instead; the event is the record of what the ceiling could not stop.

### What creating a claim does to existing usage

A namespace usually already has instances when its claim is created, and
that usage is already counted -- on the cluster's *unclaimed* side. So
creation is a migration as well as a reservation: in the same transaction
that adds the claim's limits to `cluster_capacity.claimed_*`, the
namespace's existing drawdown is seeded into the new claim's `used_*` and
subtracted from `cluster_capacity.unclaimed_used_*`. Deleting a claim
migrates it back, returning whatever the claim still held to the
unclaimed side.

Without that migration, a namespace with running instances could place
its whole claim a second time until the next reconcile pass -- five
minutes, starting from the moment an operator does the thing claims exist
for.

The same migration is why a claim is granted or refused against

    claimed + limit + GREATEST(0, unclaimed_used - migrated) <= total

per dimension, where `migrated` is the drawdown being moved onto the
claim. Reading it without that term -- "is there `total - claimed -
unclaimed_used` left?" -- makes claims look harder to get than they are:
a namespace is not counted against its own claim on the unclaimed side,
because the same statement is taking it off there.

### The peak a claim ever held

Alongside `used_cpus`, `used_memory_mb` and `used_disk_gb` -- what the
claim's namespace holds *right now* -- every claim also publishes
`peak_used_cpus`, `peak_used_memory_mb` and `peak_used_disk_gb`: the
largest each counter reached while the claim was covering placements.
The admission path raises the mark inside the same transaction that
draws the claim down, the five-minute reconciler raises it towards
whatever ground truth it recomputes `used_*` to, and nothing ever
lowers it -- releasing an instance drops `used_*` but leaves the mark
exactly where it was. An expired claim's marks stop where expiry left
them, while its `used_*` keeps tracking its namespace: once a claim
has lapsed its namespace's usage is charged to the cluster's unclaimed
side, so raising the mark towards it would credit the claim with room
it never covered. A claim created over a namespace that already
holds instances (above) starts its mark at the same migrated drawdown
that seeds `used_*`, for the same reason: a namespace already holding
ten vCPU has already reached a peak of ten, and seeding the mark at
zero would make the next reconcile pass look like it had found a bug
rather than finished the seeding.

This is what lets a caller answer "what did this namespace actually
hold" after the instances that held it are gone. `used_*` cannot: it
is drawn down to zero by the same deletes that would otherwise prove
the point. A namespace's own capacity planning -- sizing the *next*
claim from what the last one actually needed -- is exactly that
question, asked after the fact.

A database upgraded to this version adds the three columns at zero and
does not backfill them, so a claim that already holds instances
briefly reports a mark *below* its `used_*`. The next reconcile pass
raises the mark to that ground truth, so it converges within one
five-minute interval of the upgrade; a client that cannot wait can
read `max(peak, used)` as a floor.

### Growing, shrinking, expiring and deleting

Growing any dimension is a fresh admission decision against the same
guard, with the migration term at zero (a grow moves nothing -- the
namespace's usage is already on the claim's side of the ledger).
Shrinking is always allowed down to what the claim is currently using and
no further. One request may grow one dimension and shrink another.
Nothing ever grows a claim automatically.

Expiry is given as a duration in seconds, not as a timestamp, and is
applied against the cluster's clock. That is the only clock the expiry
sweep ever compares against, so accepting an absolute time would mean
evaluating it against a clock the client never saw. The sweep runs as
part of the capacity reconciler's five-minute pass.

Expiry is not cleanup. A claim stops covering placements the moment it
expires -- from then on its namespace's creates are charged to the
cluster's unclaimed side -- and the next reconcile pass drops its limits
out of `claimed_*` and folds its namespace's usage back into
`unclaimed_used_*`. The pass keeps recomputing an expired claim's
`used_*` from the same ground truth as an active one's, so the figure
an operator reads against a lapsed claim is still what its namespace
holds now rather than whatever it held when the claim was last
active. But the row stays, holding no capacity and covering
nothing, until somebody deletes it, and it cannot be grown back to life:
an expired claim must be deleted and replaced. Expired claims are
included in the namespace's claim listing precisely because their
existence is what explains a namespace whose placements stopped being
charged to its claim.

Deletion is immediate and has no soft-delete step: the same transaction
that removes the row returns what it held to the cluster. A claim sitting
in a `deleted` state while its row still held capacity would be an
accounting lie for a whole cleaner delay -- capacity promised to a
namespace that no longer wanted it and refused to everybody else.
Deleting a namespace does eventually clean up after itself: the
namespace's own hard delete, a `CLEANER_DELAY` after it is deleted,
cascades to its claims and returns their capacity, because a claim
outliving its namespace would hold capacity nothing can ever release.
Deleting a namespace's claim first is the way to get that capacity back
promptly.

### The two states a claim carries

A claim publishes two states, and they are two different facts:

| Field | Values | Meaning |
|-------|--------|---------|
| `state` | `created`, `deleted` | Object existence, where every other Shaken Fist object publishes it |
| `coverage_state` | `active`, `expired` | Whether the claim still covers placements |

An expired claim reads as `state: created, coverage_state: expired`. A
claim deleted through the API has no row at all: the delete returns its
capacity and removes the row in one transaction. A claim can still read
`state: deleted` while its row exists, when zombie repair has marked it
and the reaper has not yet removed it. That row still holds capacity,
which is why the listings below show it.

### Listing every namespace's claims

`sf-client namespace claim list --all` lists the claims of every
namespace, with a namespace column ahead of the usual ones, and
`--coverage active` or `--coverage expired` narrows it to the claims in
that coverage state. `--coverage` without `--all` is a usage error,
because a single namespace's listing cannot be filtered.

Behind it, `GET /admin/claims` lists the claims of every namespace in
one request, admin-only, where `/auth/namespaces/<namespace>/claims`
lists one namespace's. Each entry has the same shape as there. An
optional `coverage_state` of `active` or `expired` restricts the listing
to claims in that [coverage state](#the-two-states-a-claim-carries), and
the filter is applied by the database. Any other value is a 400.

The listing deliberately includes a claim whose object state is
`deleted`. A claim has no soft delete: such a row still holds
`claimed_*` in the cluster ledger, waiting for the reaper to remove it
and return the capacity. Hiding it would make the one operator view of
claims disagree with the capacity actually held. Looking one up by uuid
answers 404 instead, since there is nothing useful left to do to it.

To compare the claims with the ledger they draw on, read the same
cluster's [`cluster_capacity`](#the-cluster-wide-ledger-in-the-resources-response).

### When a claim cannot be made

A claim request that the cluster declines is not a failure, and the
status code says which kind of no it was:

- **507** -- the cluster does not have the capacity to promise this
  claim. The message names each dimension that did not fit, with its
  limit, its current use and what was asked for, and the body publishes the
  same figures as a `dimensions` array beside a `stage` and `transient`. This
  one is `capacity_guard` and transient, with a `Retry-After`, because a
  sibling namespace's delete returns the room.
- **503** -- retry, and the response carries a `Retry-After` and no stage. Either the reconciler has not built the
  `cluster_capacity` singleton yet (which is normal for the first few
  minutes of a cluster's life), or the claim was being changed
  concurrently and the optimistic retry gave up.
- **409** -- change the request. The namespace already holds an active
  claim, or the shrink was below what the claim is already using, or the
  claim has expired and must be replaced rather than updated.

A **503 from a read**, or from a delete, means the database could not be
reached, and is worth separating from the retryable 503 above: claim
reads deliberately fail rather than answering "no such claim", because
an operator (and the namespace delete cascade) would act on that absence
as though the capacity had already been returned. A delete which cannot
be completed answers **500** rather than a 200 saying capacity came
back, and leaves the claim in place for the next attempt. In both cases
the capacity is still held and the request can simply be repeated.

### Shape holds

A claim is aggregate room: so many vCPUs, so much memory and so much disk,
somewhere in the cluster. A **hold** is narrower. It is room for one shape
(vCPUs, memory and disk) booked on one named node, inside a claim's limits, so
that a later create of that shape has somewhere to go which no other placement
can take first. A claim with holds still answers to its aggregate limits as
described above, and a booking does not spend any of them: the aggregate
counts the instances the namespace has placed, and a hold is room on a node
waiting for one. The two ceilings are checked separately and a create
consuming a hold is still charged against both -- see *What a hold promises,
and what it does not* below, which is where that bites.

A client learns that a cluster has holds from the `claim-shape-holds`
capability. It covers all of this section: the holds routes, the `hold`
parameter on `POST /instances`, and the `capacity_held` refusal stage, and
it also means claim and booking refusals carry the same `stage`, `transient`
and `dimensions` contract a create's refusal does. A
client which does not see it has the aggregate claim and nothing else, which is
how a cluster that predates holds behaves.

#### Booking, listing and releasing

All three routes are admin-only and namespace-scoped, exactly as the claim
routes are, because room booked for one namespace on a node is room refused to
every other.

- `POST /auth/namespaces/<namespace>/claims/<claim_ref>/holds` books holds.
  The body is `shapes`, a list. Each shape gives `cpus`, `memory` in megabytes
  and its disk as either `disk` in gigabytes or `disk_spec` in the form an
  instance create takes, which the server sums; an optional `count` books that
  many identical holds. This is the same vocabulary `POST /placement` takes. A
  shape carrying `affinity` is refused with a `400`, because a hold records a
  node and three figures and has nowhere to keep one (see below). A request may
  expand to at most 64 holds once each `count` is applied. Each shape is placed
  on the node the scheduler would have chosen for it had it been a create, with
  the shapes before it already charged to the nodes they landed on, and the
  room is booked there. Booking is all or nothing: if any shape cannot be
  placed or booked, nothing is booked. The reply is the holds as booked, in the
  order the shapes were given.
- `GET .../holds` lists the claim's holds, oldest first. A claim which has
  booked nothing answers `[]`, not a `404`.
- `DELETE .../holds/<hold_ref>` releases one hold, returning its room to its
  node and to the claim, and answers with the hold as it was. A hold which is
  not this claim's, or which has already gone, is a `404`. Releasing a hold that
  an instance has consumed ends the booking and leaves the instance running: it
  keeps its room as ordinary usage.

A hold, as listed, carries `uuid`, `claim_uuid`, `namespace`, `cpus`,
`memory_mb`, `disk_gb`, `node_uuid`, `displaced_from`, `instance_uuid`,
`created_at` and `updated_at`. Note that a booking *asks* in `memory` and
`disk` and is *answered* in `memory_mb` and `disk_gb`. An empty `instance_uuid`
means nothing has consumed the hold. An empty `node_uuid` means it is booked on
no node (see [what happens when a node leaves](#when-a-node-with-holds-leaves)).

A booking is refused with:

- **`400`** for a body which does not describe a set of shapes: none at all, a
  shape without a vCPU or memory figure, both `disk` and `disk_spec`, an
  `affinity`, or more than the bound above.
- **`404`** for a namespace or claim which is not there.
- **`409`** if the claim is no longer active, because an expired claim cannot be
  booked against.
- **`507`**, in one of three forms. `this claim does not have the room to book
  these shapes` means the claim's own limits are too small for what it has
  already booked plus this, and the message names each dimension; its stage is
  `capacity_claim` and it is not transient. `no node has the room left to book
  one of these shapes` means the claim has the room but a node did not when the
  booking reached it; its stage is `capacity_held` where booked room alone
  refused the node and `capacity_guard` otherwise. And a shape which no node in
  the cluster can host at all is refused by the scheduling stage that emptied
  its candidate list, with that stage's `stage` and `transient` fields and the
  index of the shape which did not fit; see [capacity
  refusals](capacity_refusals.md#the-response-body).

A claim's holds always sum to at most its own limits. Shrinking a claim below
the sum of its holds releases holds, newest first, until it fits, and records
each in the claim's events; deleting or expiring a claim releases all of them.

#### Booking through the client and the module

A holder books through whichever of these suits it, and all of them need a
client which has the hold verbs (see
[Shaken Fist client versions](../user_guide/ansible.md#shaken-fist-client-versions))
and a cluster advertising `claim-shape-holds`:

- `sf-client namespace claim hold book <namespace> <claim-uuid> --shape
  'cpus=4,memory=8192,disk=100,count=2'` books one hold per instance the shapes
  describe, `hold list` shows them with the node each is on (blank when
  displaced) and the instance which consumed it (blank when unconsumed), and
  `hold release <namespace> <claim-uuid> <hold-uuid>` gives one back. A shape
  takes no `affinity`.
- `sf-client instance create --hold <hold-uuid>` consumes one. It is not
  `--placement`, which names a node to force: a hold is a booking the cluster
  made and placed.
- The `sf_claim` module's `shapes:` parameter reconciles a claim's holds
  against a list, and `sf_instance`'s `hold:` consumes one. Both are described
  in the [Ansible module guide](../user_guide/ansible.md#holds), including when
  a run reports a change.

#### What a hold promises, and what it does not

**A hold is a reservation in the capacity ledger.** It promises the ledger
charges: the room is counted against the node's vCPU, memory and disk
allocation limits, so no other namespace's create can be admitted into it. A
create which consumes a hold is not refused by the node guard's allocation
dimensions on the node the hold is on, because the room it needs was already
charged. The scheduler's cheap pre-filter drops the same term for the same
reason, so the booked node is still a candidate for its own holder: a node
booked exactly to its limit is the normal state for such a create, and
charging the request on top of the booking there would refuse the create on
the one node reserved for it. What both still assert is that the node's
existing commitments fit inside its limits, so a node the reconciler has
recomputed into an overbooked state refuses a consuming create too. Through
the memory ledger sitting below it, it also holds the KSM ceiling
while the overcommit ratio stands.

It does **not** promise any of these, and an operator or a holder who believes
it does will be surprised at the worst moment:

- **It is not a scheduling guarantee.** A create which consumes a hold still
  runs the scheduler's live checks, which are the only defence against the
  out-of-memory kills that set the RAM overcommit ratio to 1.0. A hold does not
  promise live idle memory, free filesystem disk, or the disk-bandwidth and
  queue-depth load-shedding stages, and a node can be dropped from a create's
  candidates by any of them. Nor does it override the `demand` clause of the
  guard, which can still refuse a create on a node it is booked on. Two
  narrowings reduce the gap without closing it: every other create's live check
  counts a node's unconsumed holds as if they were resident, and a hold's own
  booking counts memory placed but not yet running. The live memory check is
  the one place a booking enters a measured figure, and a consuming create is
  charged there for every booking on the node *except the room it is about to
  occupy* -- counting that as somebody else's future residency and charging the
  request on top would be the same memory twice. The rest of its own booking
  stays charged: admission moves only the request out of the booked figure, and
  what is left over is still room that will be resident when something takes it.
  Resident-set growth and the host's own use stay out of reach, which is why a
  holder keeps its own bounded wait.
- **It is not affinity.** A hold carries none. The affinity a create is
  filtered against is the create's own, applied to the create's own candidate
  list, so a hold on a node the create's affinity excludes is simply not used.
- **It is not room inside the claim's own aggregate limits.** A hold books
  room on a node; it reserves nothing against the claim's vCPU, memory and
  disk ceilings, and those are charged by the create that consumes it just as
  they are by any other create. So a claim whose aggregate is already spent by
  other instances cannot consume its own bookings: the create is refused at
  the claim stage with **403** and a `capacity_claim` stage, saying nothing
  about the hold, which still sits on its node booked and unconsumed. A holder
  that books shapes it means to create has to leave aggregate room for those
  creates as well: the full shape of each, because consuming a booking charges
  the claim exactly what an unheld create of the same size would.
- **It is not re-booked for you.** The server never re-books a displaced hold.
  The holder does (see below).
- **It does not outlive its claim**, and it does not end when an instance is
  deleted: that returns the hold to unconsumed, as described next.

#### How a create uses a hold

A create in a namespace with an active claim consumes a hold **implicitly**
when one fits; nothing needs to be named. The create is placed as it always is,
with one difference in the order of the walk. Candidates which carry a hold the
instance fits inside (on all three dimensions at once) are tried first, in the
scheduler's own rank order, and the remaining candidates follow in theirs. A
namespace with no unconsumed holds sees exactly the candidate list it always
did. Reordering is a preference only: every filter and the guarded admission run
unchanged, and a hold taken by another create in the meantime means that
candidate is retried last without it.

On one node, the hold chosen is the best fit: the smallest by memory, then by
vCPUs, then by disk, and among holds equal on all three the **oldest**, then by
uuid. That leaves the larger holds for the larger creates they were booked for.
The scheduler's rank order, not hold size, chooses between nodes. A create
larger than every hold on a node is an ordinary unheld create there.

A create may instead **name** its hold with the `hold` body parameter on
`POST /instances`, which takes a hold's uuid. It is placed on the node that
hold is booked on, or not at all: there is no fallback to another hold or
another node. A named hold which cannot be used is refused before anything else
happens, and none of these refusals is transient or carries a `Retry-After`
(the one refusal which can be, a hold's node dropped by a momentary shortage,
is described under `node_not_a_candidate` below):

- **`404`** if the uuid is not a hold of the active claim of the namespace the
  instance is created in. The body does not say whose hold it is or whether
  the uuid exists at all. A hold whose claim expired is also a `404`, because
  expiry releases its holds.
- **`409`** with a `reason` key beside `error`, one of `consumed` (an instance
  already uses it), `displaced` (it is booked on no node), `too_small` (the
  instance is larger than it on some dimension) or `node_not_a_candidate`. The
  last means the hold's node is not a candidate for the create and no wait
  will make it one: the scheduler dropped it at a stage no wait clears, or the
  affinity narrowing set it aside, which records no stage. A node dropped by a
  momentary shortage (idle CPU, idle memory, free or idle disk, queue depth) is
  not this refusal: it is a transient `507` naming that stage, with a
  `Retry-After`. Either way the body carries `hold` and `hold_retained`, because
  the hold still stands. It is the one refusal that
  cannot be answered before the instance record exists, so it leaves an errored
  instance queued for deletion, as other placement refusals do. See
  [capacity refusals](capacity_refusals.md#a-create-which-names-a-hold).

A named hold's node can still refuse the create for the reasons above. That
is an ordinary capacity refusal, not a hold refusal.

**Deleting a held instance returns its hold.** The instance's room goes back to
the hold on the node it was last on, so the node's committed-plus-booked figure
does not move and the hold keeps binding other namespaces without a gap. A
delete-and-recreate does not lose the slot. **Moving a held instance carries its
hold** to the new node in the same step.

It is returned on the hard delete as well, which is the backstop for the cases
the ordinary delete can miss -- the node's capacity row gone, the placement
record lost, or an earlier delete that only got part way. No counter moves
there, because the placement records are the only account of what a node was
charged and there are none left to read; what the hard delete does is take the
instance's name off the booking, so the holder can spend it again. The
reconciler's next pass restates the node's booked figure from the rows this
release corrected. Until then the row reads unconsumed while the node's held
figure carries only its residue, so a concurrent claim expiry can over-decrement
and clamp (logged); crediting the figure here without a matching used decrement
would inflate used plus held.

The memory band of the load-aware ranker still charges a consuming create's own
booking. It only orders candidates, and the hold-first walk already tries the
booked node first.

#### When every candidate is refused by booked room

If every candidate node refused a create because of room some claim has booked,
and no candidate was genuinely short of room on any dimension, the refusal is a
`507` with stage `capacity_held` and `transient: false`. The cluster does have
the room; it is booked, and no teardown elsewhere returns it, because nothing
is using it. It waits until a holder spends, releases or loses its booking. A
walk in which any candidate was genuinely full stays `capacity_guard` and
transient. See [capacity refusals](capacity_refusals.md).

#### When a node with holds leaves

A hold is charged to a node's capacity row, which a node has only while it is
an active hypervisor with fresh metrics. A node which stops qualifying -- it
left service, stopped being a hypervisor, was removed, or went quiet long enough
for its metrics to go stale -- loses the row, so a hold follows the row and not
the node's health in any wider sense. When a node loses that row in the
reconciler's five-minute pass, each **unconsumed** hold booked on it is
dealt with in the same pass, **largest booking first, and the oldest first
among equals**. Every pass also deals the same way with any unconsumed hold
already standing on a node with no capacity row, however it got there, so a
booking cannot be left charged to nothing by a pass which raced a create for
it:

- **Re-placed** onto a node which still has a row and has room for it in the
  ledger (`used + held + size <= limit` on all three dimensions), the node with
  the most room left being chosen so a batch spreads. This is a ledger test and
  nothing more. It runs inside the database service, which has capacity rows and
  nothing else, so it consults no live check, no affinity and no scheduler
  ranking. A re-placed hold promises exactly what it promised before. This costs
  the holder nothing, and is recorded as an event on the claim.
- **Displaced** if no node has room: the hold stays inside its claim's limits,
  booked on no node, and defends nothing. The server **never retries and never
  re-books it**. Its holder has to release it and book again, and may have to
  release it first to make room under the claim's limits.

A displaced hold is visible in the claim's holds listing (`node_uuid` empty,
`displaced_from` naming the node it left), in the claim's events, in
[`GET /admin/resources`](#displaced-holds-and-overbooked-nodes) and in the
`scheduler_capacity_holds_displaced_total` counter, with a warning in the
cluster daemon's log; re-placements are counted by
`scheduler_capacity_holds_replaced_total`. It cannot be consumed: naming one in
a create is a `409` with reason `displaced`, and an implicit create ignores it.
A hold which an instance has consumed is never re-placed or displaced: its room
is in the instance's usage, and what happens to the instance is the business of
the cleaner, a restore or a delete.

### Verifying claims on a cluster

The quick interactive check that the claim pathway works on a
particular cluster is to create a claim with
`sf-client namespace claim create` and then run
`sf-client node capacity`, whose cluster claims ledger should show the
claim's limits as claimed (the client's
[cluster capacity page](https://github.com/shakenfist/client-python/blob/develop/docs/cluster-capacity.md)
explains what the command prints). The thorough check is
`tools/exercise-namespace-claims.py` in the Shaken Fist source tree:
it walks the whole surface end to end -- request
validation, create, the duplicate and capacity refusals, reads and
cross-namespace non-disclosure, field-masked updates, drawdown against
a real instance, the below-usage shrink refusal, expiry and delete --
and reports a pass or fail count.

```bash
tools/exercise-namespace-claims.py                 # full run
tools/exercise-namespace-claims.py --no-instances  # API paths only
tools/exercise-namespace-claims.py --no-expiry     # skip the expiry wait
```

Three things to know before pointing it at a cluster:

- **It consumes real capacity.** The full run creates a network and an
  instance to draw a claim down against. Do not run it on a cluster
  that is already close to full, and prefer `--no-instances` if you
  only want to check the API.
- **It waits for the reconciler.** `coverage_state` is swept on the
  five-minute reconcile pass rather than computed when you read it, so
  the expiry checks sit for several minutes by design. `--no-expiry`
  skips them.
- **It cleans up after itself**, including after a failure or a
  Ctrl-C. It works only in a throwaway namespace it creates, and never
  touches anything it did not make. It needs cluster admin credentials.

## Configuration reference

Except for `CPU_OVERCOMMIT_RATIO`, `RAM_OVERCOMMIT_RATIO`,
`SCHEDULER_TARGET_LOAD`, `SCHEDULER_CACHE_TIMEOUT` and the two
`SCHEDULER_DEMAND_*` settings (cluster-wide, set with
`sf-ctl set-config`), the reservation variables below are **per-node**
and set through each node's `/etc/sf/config`:

| Variable | Default | Meaning |
|----------|---------|---------|
| `NODE_RAM_RESERVATION_GB` | 2.0 | GB of RAM reserved per node for the OS and host services |
| `NODE_CPU_RESERVATION_THREADS` | 2 | Hardware threads reserved per node |
| `NODE_DISK_RESERVATION_GB` | 20.0 | GB of free disk kept per node on the instances/blobs filesystems |
| `CPU_OVERCOMMIT_RATIO` | 3.0 | vCPUs admitted per schedulable thread |
| `SCHEDULER_TARGET_LOAD` | 0.75 | Target sustained load per schedulable thread, used for selection weighting |
| `SCHEDULER_CACHE_TIMEOUT` | 5 | Seconds an sf-api worker caches its metrics view |
| `SCHEDULER_DEMAND_PER_VCPU` | 0.6 | Anticipated load per vCPU of a freshly placed instance |
| `SCHEDULER_DEMAND_DECAY_SECONDS` | 600 | Seconds over which that anticipated load decays to zero (provisional) |

### Expected demand

The two `SCHEDULER_DEMAND_*` settings describe how much load a
*just-placed* instance is assumed to be about to generate, before that
load shows up in the node's measured `cpu_load_*` metrics. A placement
starts at `vcpus × SCHEDULER_DEMAND_PER_VCPU` of anticipated load and
decays linearly to zero over `SCHEDULER_DEMAND_DECAY_SECONDS` of
instance age. The purpose is to stop a burst of placements all choosing
the same node because none of them have started doing any work yet.

Expected demand affects placement directly: each successful
admission adds `vcpus × SCHEDULER_DEMAND_PER_VCPU` to the target
node's `expected_demand` counter in the same transaction, and the
admission guard refuses a node whose existing load is *already* above
its target:

```
cpu_load_1 + expected_demand <= SCHEDULER_TARGET_LOAD × cpu_schedulable
```

A denial on this clause is reported as the `demand` dimension. Because
its `used` is the sum of two terms that mean different things --
`cpu_load_1` is measured ground truth, while `expected_demand` is an
estimate that decays -- the refusal detail also reports each term under
its own key. When triaging a `schedule candidate refused by capacity
guard` event, a `used` dominated by `cpu_load_1` means the node really
was busy and the refusal was correct; one dominated by
`expected_demand` on an otherwise idle node means the estimator is
wrong (mis-tuned constants, or decay not keeping up) and should be
compared against the `scheduler_capacity_node_expected_demand`
prometheus gauge.

The placement asking is deliberately not part of that comparison. The
question the clause asks is whether the node is already over target,
not whether it would be afterwards, so a node with real allocation room
can never be refused however large the instance or however small the
node. The instance's own contribution is charged to `expected_demand`
by the same statement, so it counts against the *next* placement. That
is what makes this a spreader rather than a bound: what stops a node
accepting work it has no room for is the `cpus`, `memory_mb` and
`disk_gb` dimensions of the same guard, not this one.

It was not always so. Until a fix made under
[PLAN-scheduler-reservations](../plans/PLAN-scheduler-reservations.md)
the clause added the incoming placement's charge to the left-hand side while the
budget stayed denominated per schedulable thread, and
`SCHEDULER_DEMAND_PER_VCPU` was seeded at 2.5 -- a figure transcribed
from a measurement of allocated vCPUs per thread rather than of load
per vCPU. Together those meant a node needed at least 3.34 schedulable
threads before it could admit a 1-vCPU instance at zero load, and
fourteen before it could admit a 4-vCPU one, so on small nodes the
clause refused everything and the spreader never operated (issue
#3813). If you are running a version older than that fix and your
hypervisors have fewer than four schedulable threads, expect the
`waiving demand guard` events described below on every single create.

The capacity reconciler still owns the decay: it recomputes each node's
`expected_demand` from placement ages every five minutes, and also
publishes the matching `scheduler_capacity_node_expected_demand`
metric. A refusal on `demand` behaves like any other guard denial: the
caller walks to the next candidate. Setting `SCHEDULER_TARGET_LOAD` to
zero or below disables the demand clause entirely rather than refusing
every placement, which matters for a mid-upgrade caller whose request
carries an unset field.

`SCHEDULER_DEMAND_PER_VCPU`'s default of 0.6 is the burst-peak figure
measured on a CI-dominated cluster, where steady-state demand ran
0.12-0.35 load per allocated vCPU; the burst figure is the relevant one
because bursts are what the term exists to spread. In practice it sets
how many placements a quiet node absorbs before the scheduler starts
preferring its neighbours: at the defaults, a 12-thread node absorbs
about fifteen 1-vCPU instances' worth of anticipated load before it
reaches target. `SCHEDULER_DEMAND_DECAY_SECONDS` is still an unmeasured
provisional value.

Unlike the real dimensions, demand alone can never fail a create. The
term exists to spread correlated bursts across nodes, not to bound
capacity, so when a walk admits nowhere but at least one candidate was
refused *only* on `demand` (every real dimension had room), the caller
walks the candidates a second time with the demand clause waived and
the placement proceeds on real capacity. Both walks are visible in the
instance's audit events (`waiving demand guard`), and the waived
admission still accumulates its demand contribution so later enforced
admissions see it. Without this, a small or single-node cluster under
rapid create churn -- CI being the canonical case -- would refuse
creates indefinitely while sitting essentially idle.

Note the steady-state cost on a cluster that stays demand-saturated
(sustained churn against a small node count): because each waived
admission still adds demand, every create pays both walks -- twice the
admission RPCs and an extra pair of audit events -- until churn slows
enough for the reconciler's decay to catch up. That is the accepted
trade, since a second walk is cheaper than a failed create.

One more thing to know before reading those events: **`expected_demand`
is not credited back when an instance is deleted.** A placement's
contribution has usually decayed by then, so subtracting the original
figure would over-credit the node; the reconciler owns the decay
instead, and it runs every five minutes. Under rapid create/delete
churn a node therefore carries demand from instances that no longer
exist, and with the clause binding, that residue alone can put it over
target. Compare `scheduler_capacity_node_expected_demand` against the
node's live instance count to tell the two apart: demand well above
what the placed instances justify is residue waiting for the next
reconcile pass, not load.

Read `waiving demand guard` events accordingly.

* **Occasional ones** mean every candidate was over target. That is
  usually real saturation, but on a cluster doing rapid create/delete
  churn it can be the residue above rather than live load.
* **One on every create** means something is wrong with the sizing
  rather than with the cluster -- either the demand constants are
  mis-sized for this hardware, or you are running a version predating
  the #3813 fix, where they could not be satisfied at all.

## Diagnosing a placement decision

Every stage of the pipeline records an audit event, so `sf-client
instance events` tells the whole story -- but it tells it in two
halves, and a diagnosis usually needs both.

The instance's half is the shape of the decision: what was asked for,
which candidates each stage left standing, and the node it ended up
on. The other half is the arithmetic each stage did, and it is
recorded against **the node the decision was made on** -- the API or
daemon node which ran the scheduler, not the candidates being scored
-- because per-node capacity and load figures are administrator-only
and an instance's events are readable by the namespace which owns it
(issue 5128). Read it with `sf-client node events <node>`, matching on
`extra.instance`, which every one of those records carries. Addressing
it to the deciding node rather than to each candidate is what keeps
one decision in one event log, in the order its stages ran.

On the log stream (Loki) the admin half is the one which echoes, so a
query for these messages finds the line with the figures on it,
labelled with the deciding node and carrying `extra.instance`.

One caveat before reading an absent second copy as "nothing was
excluded". Publishing it needs the deciding process to know its own
node uuid, and a process whose `NODE_UUID` is unresolved has no
administrator-only event log to address the working to, so it drops it
rather than publishing it to the tenant. The symptom is a cluster
which appears never to exclude anything -- in these events, and in
`tools/ci_headroom_report.py`'s census, which reads the same stream.
A `Scheduler working ... discarded` line at debug level on the
scheduling node is what distinguishes the two; a cluster showing it
has a node configuration problem rather than infinite headroom.

The stages, in order:

- `schedule inputs` records what was asked for (vCPUs, memory,
  disk, affinity, namespace) and the freshness of the metrics the
  decision used. `metrics_age_seconds` is the age of the scheduler's
  metrics snapshot measured *after* any refresh: a decision whose
  cache had expired refreshes before deciding, so the pre-refresh age
  would describe data the decision never read (issue 4521).
  `metrics_refreshed` says whether this decision triggered that
  refresh, and `oldest_node_metrics_age_seconds` is the age of the
  oldest per-node metrics row offered to the decision -- the real
  staleness bound for the placement, since rows are written per node
  on the resources daemon's own cadence (null when no node carried a
  usable row).
- Each pre-filter stage emits `schedule at stage <name>` with the
  surviving candidates. The deciding node's copy adds a `dropped` map
  giving each excluded node's reason dict -- for the CPU pre-filter
  that includes the schedulable base used, whether it came from the
  `cpu_schedulable` field or the pre-reservation fallback, and the
  measured vCPU count compared against the hard maximum; for RAM it
  includes the reservation subtracted, or the committed memory
  compared against the counters' limit. A stage which dropped nothing
  has no second copy, so the absence of one usually means nothing was
  excluded there -- but read the unresolved-`NODE_UUID` caveat above,
  just before this list, before taking it that way.
- `schedule could not read the capacity counters` appears only when
  the read of `scheduler_node_capacity` itself failed, and says the
  CPU and RAM pre-filters ran on the live measurements alone for this
  decision. It covers both places the read can fail: this daemon's own
  gRPC call, when the database service is unreachable or the bounded
  gRPC budget expires, and the query `sf-database` runs against
  MariaDB, which the reply reports back on its `degraded` field. It is
  *not* emitted for an empty table: a cluster the reconciler has not
  reached yet has no rows at all, which is normal and admits
  unguarded -- and self-limiting, since the elected node forces a
  reconcile within about a minute of an active hypervisor's metrics
  becoming visible (see [Admission is a guarded capacity
  claim](#admission-is-a-guarded-capacity-claim) above). Admission is
  unchanged either way, so this marks a decision made with less
  information rather than a decision made differently. Seeing it
  repeatedly points at the database tier rather than at the
  scheduler.
- `schedule at stage affinity_constraints` is the hard constraint
  filter, and its deciding-node copy's `dropped` map names which of
  `require_with_tag` or `require_without_tag` ejected each node. The
  stage is absent entirely when no hard constraint was requested.
- `schedule have highest affinity` includes the winning score, and
  on the deciding node's copy a per-candidate `affinity_detail`
  breakdown of which neighbouring instances contributed what, plus
  `by_affinity`. That breakdown names co-located instances and, for a
  neighbour skipped as belonging to another namespace, that namespace
  -- which is why it is on the admin half. Its `candidates` field is
  the **winning tier after scoring**, not the set the scorer was
  given; the size of the set it considered is the number of entries
  in `affinity_detail`. The two are easy to confuse and answer
  different questions. `schedule keeping affinity despite
  transient load` follows it when load shedding was ignored to
  honour that group; its `load_shed_candidates` is what the two
  load-shedding stages had left, so it is the set the affinity tier
  was readmitted *over*. That event is not split and has no
  deciding-node copy: the list is the same one the
  `sufficient_idle_disk` stage already published to the instance, so
  there are no figures on it to address elsewhere. **The event has
  a second shape**: an instance which requested no soft affinity at
  all -- which is most of them -- gets `affinity_detail: {}` and
  `highest_affinity: 0`, with `candidates` and `by_affinity` still
  holding every candidate.
  The scorer is skipped outright when there is nothing to score,
  because walking every candidate's placed instances is not free,
  so an empty breakdown there means "nothing was asked for" and
  not "the events went missing".
- `schedule have lowest cpu load` names the surviving candidates, and
  its deciding-node copy carries the winning band as `lowest_load`
  and a per-node `load_detail`: raw `cpu_load_1`, the denominator
  used, the normalised load, that load as a fraction of
  `SCHEDULER_TARGET_LOAD` (`cpu_load_fraction`), the charged-RAM
  fraction, how much of it is room a capacity claim has booked
  (`ram_held_mb`) and the band.
- `schedule final candidates` records the weighted ordering, with each
  node's selection `weight` on the deciding node's copy.
- Once a candidate is walked for admission, `schedule candidate
  refused by capacity guard` records the failing stage (`cluster`,
  `claim` or `node`) from the guarded capacity claim itself --
  distinct from, and later than, the pre-filters' `dropped` reasons
  above. The same message is recorded against the refusing node
  carrying the `dimensions` the guard compared, which is where to
  read the figures; the instance's copy names the node and the stage,
  plus `claim_dimensions` where the stage was `claim`, because the
  node and cluster dimensions are capacity detail an instance's
  namespace may not read and a claim's are its own (issue 5111).
  `schedule failed, every candidate refused by capacity guard` follows
  if every candidate is refused, summarising the walk as
  `candidates_refused`, `failing_stages`, `claims` and
  `claim_dimensions` -- every key always present, empty where there is
  nothing to say.
- Underneath the walk, the admission itself records `instance
  placement denied` for each refusal, split across the same two
  objects for the same reason: the instance's copy names the node,
  the stage, the claim which refused (empty where none did), that
  claim's own `claim_dimensions` and whether the guard was enforced,
  and the refusing node's copy carries the `dimensions`. Every denial
  passes through this event, including those of a caller which does
  not walk a candidate list at all.
- `placement admitted over namespace capacity claim` records that the
  admission succeeded but drew the namespace past the claim it holds,
  with the exceeded dimensions in `claim_dimensions`. See [Namespace
  capacity claims](#namespace-capacity-claims). A create which would
  exceed the claim is refused, so this event records an admission the
  claim guard could not refuse: a ground-truth write recording an
  instance already running on a node, which counts against the claim
  without being refusable.
- A schedule with no surviving pre-filter candidates raises an error
  recorded as `schedule has no candidates at stage <name>, aborting`
  -- the stage name plus that event's own `dropped` map, on the
  deciding node's copy, identify exactly which constraint eliminated
  the last node.
- `instance placed` and `instance placement released` record what the
  instance drew down or gave back (`cpus`, `memory_mb`, `disk_gb`) on
  the instance, and where the node's counters stand afterwards
  (`node_used_*` and `node_expected_demand`) on that node. `capacity
  counter clamped at zero` splits the same way, with the per-dimension
  drift in `clamps` on the node's copy.

`sf-client node capacity` renders the admin resources API's response,
with each hypervisor's committed and measured ledgers side by side;
`sf-client node capacity <node>` cuts it to one node and, in table and
simple output, leaves out the cluster-wide parts described below (JSON
output keeps the whole response). The API itself
(`/admin/resources`, surfaced by `get_cluster_resources()` in the
client) reports per-node
`cpu_schedulable`, `memory_reserved_mb`, `cpu_available` and RAM
headroom using the same pre-filter arithmetic as the pipeline above.
It also breaks the CPU decision out into `cpu_hard_max`,
`cpu_measured`, `cpu_committed` and `cpu_limit`, and publishes the
capacity row's disk counters as `disk_limit_gb` and `disk_committed_gb`
beside the headroom-only `disk_available` -- see [Admission is a
guarded capacity claim](#admission-is-a-guarded-capacity-claim) for what
`cpu_committed` and its `cpu_committed_row_present` companion actually
mean. The memory decision is broken out the same way, into `ram_max`,
`ram_max`, `ram_measured`, `ram_limit_mb` and `ram_committed`.
`ram_measured` is the measurement, the memory `sf-resources` last summed
across the node's active libvirt domains, and is what the KSM overcommit
check tests against `ram_max`; `ram_committed` is the ledger, and
`ram_limit_mb` the capacity row's own ceiling that ledger is charged
against, with no fallback to `ram_max` when the row is absent exactly as
`cpu_limit` has none. The two ceilings are different quantities:
`ram_max` is the KSM ceiling and carries no reservation term, where
`ram_limit_mb` is that figure less the node's published memory
reservation. A node refusing work while measuring idle, or the reverse,
is the measurement and the ledger disagreeing.

`ram_available` is the smaller of the two headrooms -- the KSM ceiling
less the measurement, and the ledger ceiling less what is committed and
booked -- so it answers "will a create fit" but not which bound said so.
Publishing both ceilings is what makes the memory dimension answerable
in the other direction too: that *this* node has ledger room, and how
much. Deriving commitment as `ram_max - ram_available` instead, which
is all that was possible before `ram_limit_mb` was published (issue
5473), silently recovers the node's reservation plus its bookings as
though they were instance memory the moment a capacity row is the
binding term.

Each node also reports `domains_enumerated_at`: when, on that node's
own clock, `sf-resources` listed the libvirt domains behind
`cpu_measured`, `ram_measured` and `instances_active` -- one enumeration
produces all three (`null` from a node which predates the field). A node
publishes within a few seconds of any domain starting or stopping, so on
a busy node `cpu_measured` moves for reasons unrelated to any one
instance. To ask whether the published figure has caught up with a
particular instance, compare `domains_enumerated_at` with the timestamps
recorded in that instance's `poweron` or `poweroff` event (same node,
same clock). `libvirt_returned_at` is when libvirt's start or stop call
returned, by which point the domain is active or inactive respectively:
a measurement enumerated at or after it has seen the change.
`libvirt_requested_at` is when that call was made: a measurement
enumerated before it has not. Between the two the call was still
running, and a measurement may or may not reflect it. A `poweroff`
event carries these fields only when that call is the one which stopped
the domain; deleting an instance powers it off more than once.

### The cluster-wide ledger in the resources response

`/admin/resources` also carries a top-level `cluster_capacity` key. It
is the `cluster_capacity` singleton row itself, read once per request:
the one ledger that both cluster-wide guards test against (see
[Namespace capacity claims](#namespace-capacity-claims)). It is not a sum
of claims, and it is deliberately kept out of `total`: `total` adds up
per-node headroom bounded by measurement, whereas this ledger's totals
are sums of node *limits*, and the two should not be compared as if they
were the same quantity. It is the last table `sf-client node capacity`
prints, as its cluster claims ledger; table and simple output leave it
out when a node is named.

| Field | Meaning |
|-------|---------|
| `total_cpus`, `total_memory_mb`, `total_disk_gb` | The cluster's capacity, summed from the per-node limits |
| `claimed_cpus`, `claimed_memory_mb`, `claimed_disk_gb` | The limits of every active namespace claim |
| `unclaimed_used_cpus`, `unclaimed_used_memory_mb`, `unclaimed_used_disk_gb` | What instances in namespaces without a covering claim have drawn down |
| `unallocated_cpus`, `unallocated_memory_mb`, `unallocated_disk_gb` | `total - claimed - unclaimed_used`, per dimension |
| `updated_at` | Epoch seconds of the row's last write |
| `row_present`, `degraded` | Why the figures above are, or are not, there |

`unallocated_*` is the figure to read. An unclaimed placement is admitted
when it fits in what is neither claimed nor already used by unclaimed
namespaces, and a new claim must fit in the same space, so one number
per dimension answers both questions: a request of exactly
`unallocated_*` is admitted, and one more is refused. For a claim, that
is exact only when the namespace has no unclaimed instances of its own.
A namespace that already runs unclaimed instances can claim up to
`unallocated_*` plus that usage, because the claim takes the usage over:
it leaves `unclaimed_used_*` as the claim enters `claimed_*`, so it is
not counted twice. The server computes `unallocated_*` once, beside the
read, so a client does not have to repeat the arithmetic and risk
getting it slightly different.

`unallocated_*` can be negative, and is published as it is. Admission
cannot drive it below zero, but the reconciler rebuilds `claimed_*` from
the limits of every active claim whether or not they still fit, so a
cluster that shrank underneath its claims reads as over-promised. That is
the state you want to see, not one to clamp away.

`updated_at` is the row's last write by *either* admission or the
reconciler. Every placement draws the row down, so on a busy cluster it
moves constantly and says nothing about when the reconciler last ran.

`row_present` and `degraded` distinguish the two reasons there might be
no figures, and when either is the case every other figure is `null`,
never zero. A ledger of zeroes would claim the cluster is full, which
neither case means.

- `row_present: false, degraded: false` -- the reconciler has not yet
  written the row. This is normal for the first few minutes of a
  cluster's life, and until then unclaimed placements are not guarded
  against the cluster total at all.
- `degraded: true` -- the read failed or timed out (it is given a short,
  bounded budget, because CI polls this endpoint continuously), and the
  state of the row is unknown. Read it again.

Both flags are the same idea as `cpu_committed_row_present` and
`capacity_degraded`, which this response already publishes for the
per-node ledger.

### Displaced holds and overbooked nodes

`/admin/resources` carries two more top-level keys, both cluster level because
neither has a per-node home: a displaced hold is on no node, and an overbooked
node may be one the response leaves out of `per_node` for stale metrics. No
per-node field changes for either.

**`displaced_holds`** lists [shape holds](#shape-holds) which are booked on no
node:

| Field | Meaning |
|-------|---------|
| `count` | How many holds are displaced |
| `holds` | One entry each, oldest first: `hold`, `claim`, `namespace`, `cpus`, `memory_mb`, `disk_gb`, `left_node` and `node` |
| `degraded` | True if the read failed |

`left_node` is the node whose departure displaced the hold, and is empty for a
hold displaced before the server recorded it. `node` is always empty. When
`degraded` is true, `holds` is empty and `count` is zero, which says the read
failed and not that nothing is displaced.

**`overbooked_nodes`** lists nodes whose counters describe more than the node
has: `used + held` exceeds a limit on at least one dimension. Each entry is a
`node_uuid` and the `dimensions` over (`cpus`, `memory_mb`, `disk_gb`), one
entry per node however many dimensions are over. The usual answer is an empty
list.

- **The condition is recorded and never corrected.** A cleaner recording a
  libvirt domain that already exists writes without the guards, because refusing
  to record a running domain would leave the ledger wrong, and so can book past
  what a holder reserved. No hold is displaced for it, which would punish the
  holder for someone else's domain. It clears as the instances which caused it
  are deleted. Each pass which finds it logs a warning and increments
  `scheduler_capacity_nodes_overbooked_total`, a counter of findings and not a
  gauge of nodes. The **event** on the node is written when the condition
  starts and when the set of dimensions over it changes, not once per pass: a
  standing condition evented every five minutes would bury the rest of that
  node's history, and the counter above is how you read how often. A cluster
  daemon restart, or maintenance moving to another node, events the standing
  condition once more.
- **A node exactly at its limit is not overbooked.** The guard admits
  `used + held + request <= limit`, so a node with nothing left refuses the next
  request without anything having been committed twice. Only a counter over its
  limit is reported.

### Why a node is missing from the resources response

A hypervisor that is not in `per_node` is in the top-level `excluded`
mapping, keyed by node uuid, if the scheduler considered it.
`sf-client node capacity` lists these as hypervisors not reported by the
scheduler, with their reasons; table and simple output leave the list
out when a node is named. Each entry carries a `reason`, and there are
exactly four:

| `reason` | Meaning | Extra fields |
|----------|---------|--------------|
| `queue too long` | The node's `sf-resources` metrics are fresh, but its work queue exceeds the threshold, so it is not a placement candidate | `node_queue_waiting`, `unreasonable_threshold` |
| `stale metrics` | The node's metrics row is more than 120 seconds old | `metrics_timestamp`, the row's own epoch timestamp |
| `no metrics` | The node has no metrics row | none |
| `metrics unreadable` | Reading the node's metrics row failed | none |

`stale metrics` carries a timestamp rather than an age on purpose: a
summary can be served from a cache, and an age computed when the metrics
were loaded would be wrong by however long they had been held. Subtract
it from the current time to get the age.

Before this key existed a hypervisor whose daemon had stopped publishing
was indistinguishable, in this response, from a network node. A node
with a stale or missing metrics row has no `is_hypervisor` flag to read,
so it was skipped as though it were not a hypervisor. The three metrics
reasons are therefore reported for *every* active node whatever its role:
the server cannot know the role of a node whose metrics it could not
read. Filter on `is_hypervisor` from the node list to see only
hypervisors. The same causes are recorded as audit events on the node.

Two kinds of node never appear in `excluded`. A node that is not active
is left out, because the node list already publishes its state. And a
non-hypervisor with fresh metrics (a network node, say) is not a
candidate and was never going to be in `per_node`, so it has nothing to
explain.

### Was affinity ignored, or was there no choice?

This is the question almost every affinity report turns out to be,
and the events answer it directly. The scoring breakdown this recipe
reads is on the *deciding* node's copy of the event, so read that
node's events rather than the instance's. Narrow both reads to audit
events at the API's maximum limit, because the scheduling events are
the *oldest* an instance has and a default read of 100 returns the
newest -- and a node's log is busier still, since the resources daemon
writes to it continuously and every scheduling decision the node made
for anyone else is on it too:

```
sf-client instance events ...uuid... --type audit --limit 1000 | head -50
sf-client node events ...deciding-node... --type audit --limit 1000 \
    | grep ...uuid...
```

The deciding node is not recorded on the instance's half, so finding
it is a search rather than a lookup. It is whichever API or daemon
node ran the scheduler for this create -- the node which served the
`POST /instances` request, or, for a preflight re-run, the queue
daemon node which picked the work up. If that is not already known,
run the second command above against each node in turn and keep the
one which returns rows: the records carry `extra.instance`, so the
`grep` is the test.

Two events decide it, and they must come from the **create-path**
scheduling pass. `find_candidates()` runs more than once per
instance -- once unforced from the create path, and again forced
against a single node by preflight -- so pick the pass whose
`schedule inputs` event has `forced_candidates` false. The forced
passes each publish an affinity event with exactly one candidate,
which looks like a scorer that ignored you and is really a scorer
that was given no choice.

Then, in that pass's `schedule have highest affinity`:

- **Is `affinity_detail` empty?** Then this instance requested no
  soft affinity, the scorer was skipped, and there is nothing here
  to diagnose. Check the instance's `affinity` metadata before
  reading any further: a specification of nothing but `require_*`
  constraints also lands here, and its story is in the `schedule at
  stage affinity_constraints` event instead.
- **How many entries does `affinity_detail` have?** That is how many
  nodes the scorer actually considered. If it is 1, affinity was
  never consulted: the placement is neither honoured nor violated,
  and the answer lies in the earlier `schedule at stage ...` events,
  whose `dropped` maps say which filter removed everything else.
- **Is the node you expected present in `affinity_detail` at all?**
  If not, it was removed by an admission filter -- CPU, memory or
  disk -- *before* scoring. Again the `dropped` maps name the stage.
  This is the common case, and it is a capacity story rather than an
  affinity one.
- **If it is present, what did it score?** Now the scoring is the
  subject, and `affinity_detail`'s per-candidate `considered` list
  names each neighbouring instance and what it contributed.

Do not read `candidates` from that event as the size of the choice.
It is the winning tier after scoring, so it is frequently 1 exactly
when affinity worked.

### Finding instances that still use weighted affinity

The weighted form is deprecated and will be removed in a future
release. Setting one records a `deprecated weighted affinity
specification accepted` event on the instance -- but only at the
moment it is accepted, so instances which already carried a weighted
specification before the upgrade never emit one. Those have to be
found by inspection:

```bash
#!/bin/bash
BINARY='require_with_tag require_without_tag prefer_with_tag prefer_without_tag'
for uuid in $(sf-client --simple instance list | tail -n +2 | cut -d, -f1); do
    sf-client --simple instance show "$uuid" 2>/dev/null \
        | grep '^metadata,affinity,' | head -1 | cut -d, -f3- \
        | BINARY="$BINARY" UUID="$uuid" python3 -c '
import ast, os, sys
raw = sys.stdin.read().strip()
if not raw:
    sys.exit()
try:
    spec = ast.literal_eval(raw)
except (ValueError, SyntaxError):
    sys.exit()
binary = set(os.environ["BINARY"].split())
if isinstance(spec, dict) and spec and not (set(spec) & binary):
    print("%s %s" % (os.environ["UUID"], spec))
'
done
```

The test is the same one the server uses: a dictionary which uses none
of the four reserved names is the weighted form. Note that
`instance show` renders metadata values as Python literals rather than
JSON -- `{'static-runner': -10}`, with single quotes -- which is why
this parses with `ast.literal_eval` and not `json.loads`.

Run it before upgrading to the release that removes the weighted form,
and convert what it finds: a positive weight becomes
`prefer_with_tag`, a negative weight becomes `prefer_without_tag`, and
zero can be dropped. Output looks like this (from a real cluster, 2026-08-30):

```
27a969a1-189f-4161-a201-97149a4b7f48 {'static-runner': -10}
aae1c884-0878-4f36-b88a-dd32e95590e7 {'hypervisor': -50}
```

Check the magnitudes while you are there. Every weight in each of
those specifications shares a magnitude -- they are single-tag
specifications -- so the mapping preserves their ordering exactly and
converting them changes nothing. A specification mixing magnitudes,
such as `{"a": 100, "b": 1}`, is the one to look at twice: the mapping
already discards the difference, so its ordering changed at the
release which introduced the mapping rather than at the one which
removes the weighted form.

## Mixed-version clusters

Metrics rows written by a resources daemon older than the
reservation scheme lack the new fields. For exactly those rows the
scheduler falls back to subtracting the evaluating node's own
`NODE_CPU_RESERVATION_THREADS` (there is no infra-role bump in this
fallback -- it cannot know a remote node's per-host override) so
that a not-yet-upgraded node doesn't look artificially large and
absorb bursts during the roll. RAM and disk fall back the same way,
to `NODE_RAM_RESERVATION_GB` and `NODE_DISK_RESERVATION_GB`
respectively. Audit events mark these nodes with
`cpu_schedulable_from_fallback`. The window closes as each node's
resources daemon restarts and republishes.
