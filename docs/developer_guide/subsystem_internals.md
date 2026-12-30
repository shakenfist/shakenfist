# Subsystem internals

Developer-facing notes on how particular subsystems behave, complementing
the operator-facing pages they link to.

## Scheduler and node capacity metrics

Atomic reservation-table scheduling was built per
[PLAN-scheduler-reservations](../plans/PLAN-scheduler-reservations.md).
The capacity tables, their reconciler, the guarded-UPDATE admission
path that draws them down, the namespace claims API, the migration of
every caller onto it and the hard claim ceiling have all landed, so a
claim is a limit which binds rather than an advisory one. That plan is
complete: what it left for later is in its *Future work*, chiefly a
generic resource-claim primitive for the next finite resource and
demand-based adaptive overcommit, rather than anything missing from the
path described here. The general form of the idiom, for a new
finite-resource claim to copy, is
[Guarded counters for finite resources](database_internals.md#guarded-counters-for-finite-resources).

The scheduler ranks hypervisors by load per schedulable thread and
admits against reservation-adjusted capacity. The reservation
arithmetic lives in `shakenfist/daemons/resources/main.py`
(`_compute_reservations()`, `_get_hybrid_core_counts()`), which
publishes `cpu_cores`, `cpu_threads`, `cpu_cores_reserved`,
`cpu_schedulable`, `cpu_cores_schedulable`, `memory_reserved_mb`,
`disk_reservation_gb` (and `cpu_cores_performance` /
`cpu_cores_efficiency` on hybrid CPUs) into `node_metrics`. On the
consuming side, `_schedulable_threads()` and
`_memory_reserved_mb()` in `shakenfist/scheduler.py`
apply per-node fallbacks for metrics rows written by older
resources daemons (the CPU fallback subtracts this node's own
`NODE_CPU_RESERVATION_THREADS`, with no infra-role bump, so
un-upgraded nodes don't look artificially large; the deploy itself
*does* bump network and database nodes per host, so this is a
statement about the fallback and not about the system -- see
[the operator guide](../operator_guide/scheduler.md#system-reservations))
— admission, ordering and `summarize_cluster_resources()` all go
through these helpers, so keep them in sync if you touch capacity
arithmetic.
A third participant mirrors the same arithmetic: the scheduler
capacity reconciler's limit-derivation helpers in
`shakenfist/mariadb.py` (`_derive_cpu_memory_limits()`,
`_derive_disk_limit_gb()`) deliberately reproduce `scheduler.py`'s
admission *limits*, so a counter-based guard would bound capacity the
same way today's Python filter does — a change to one must change
both. The mirroring covers the arithmetic but not the inputs:
`_schedulable_threads()` and `_memory_reserved_mb()` substitute
per-node fallbacks for a metrics row that predates the typed capacity
columns, where the reconciler derives None and prefers to write no
capacity row at all rather than a guessed one. So mid-upgrade a node
can be schedulable while having no capacity row — the conservative
direction, but the two are not interchangeable while an upgrade is in
flight. The *usage* side is deliberately not a mirror: the reconciler's
`used_cpus` and `used_memory_mb` are allocation ledgers over every
placed, non-deleted instance, whereas the resources daemon's
`cpu_total_instance_vcpus` and `memory_total_instance_actual` count
only active libvirt domains. A powered-off instance holds its
reservation in the ledger and is absent from the measurement, so the
two legitimately disagree, and any counter-based admission has to
choose between them explicitly rather than assume parity. Placement
reads both, and when it places a set of shapes in one decision it
charges each shape to its chosen node in a `PlacementSnapshot` before
ranking the next — on both accounts, because a filter which read a
figure the snapshot did not debit would let the whole set spend the
same headroom. So a figure added to any capacity filter has to be
added to `PlacementSnapshot.charge()` in `shakenfist/scheduler.py` as
well, and so does an exemption: a shape assigned to the node it is
already on is charged nothing at all, because a reschedule which lands
an instance back where it started moves neither account. Admission
uses the ledger, and is the guarded UPDATE the
`AdmitInstancePlacement` RPC makes against `scheduler_node_capacity`,
in the same transaction that writes the `placement` attribute and
rewrites the instance's `INSTANCE_LOCATION` reference rows — so a
placement cannot be recorded without the capacity it consumes, two
concurrent creates racing one remaining slot admit exactly once, and
duplicate placement rows cannot be produced.
`Instance.place_instance()` is the sole caller. A refusal raises
`exceptions.CapacityAdmissionDenied`, and every scheduler-driven
caller answers it by walking to its next candidate (the create path in
`external_api/instance.py` and the preflight redirect in
`operations/node_inst_netdesc_op.py`); an exhausted candidate list is
the ordinary "cluster full" outcome (507 on create,
`LowResourceException` in preflight). Ground-truth writers — the
cleaner's placement rewrites and the queues daemon's reference
reconciliation — pass `enforce=False`: they record where a libvirt
domain already is, which a guard cannot refuse.

The node stage carries a fifth clause beside the three allocation
dimensions: D13's demand feedforward, `_demand_guard_clause()` in
`mariadb.py`. It compares the node's *existing* state — `cpu_load_1 +
expected_demand <= SCHEDULER_TARGET_LOAD × cpu_schedulable`, with both
measured inputs read from the typed `node_metrics` columns inside the
transaction — and deliberately does not include the incoming
placement's charge, though the same `UPDATE` adds that charge to
`expected_demand` so it counts against the next decision.

That asymmetry is the fix for issue #3813 and is load bearing. Adding a
per-request term to a per-node budget made the clause unsatisfiable
below a threshold set by the instance size: at the original constants a
1-vCPU instance needed 3.34 schedulable threads, so nodes below four
threads admitted nothing whatever their real headroom. Comparing node
state alone is the only form with no such threshold. Check-then-charge
is safe because the comparison and the increment are one guarded
`UPDATE` in one transaction, so concurrent admissions against a node
serialise and the second sees the first's charge.

Two consequences to keep in mind when touching this code. The clause is
a spreader and never a bound — the three allocation dimensions are what
stop a node taking work it has no room for — and callers may therefore
waive it (decision P9: `enforce_demand=False` sends `target_load` as
zero, and both walkers re-walk with it waived when every candidate was
refused on demand alone). And `_capacity_dimension()` must build the
demand dimension with `charged=False`, so the reported `exceeded` flag
is the test the guard actually made:
`CapacityAdmissionDenied.demand_only` is derived from the set of
exceeded dimensions, so a demand dimension that reports `used +
requested > limit` would make denials look waivable that the clause
never made. The demand dimension additionally carries `cpu_load_1` and
`expected_demand` keys whose sum is `used` (issue #3913): measured load
and the feedforward estimate mean different things, and which one made
the node exceed its target is what tells a correct refusal from an
estimator defect. The proto fields are `optional` so a reply from an
older `sf-database` reads as "no breakdown available" rather than a
breakdown of zeroes; the three allocation dimensions never carry the
keys.

Every dimension detail also carries `shortfall`
(`_capacity_dimension()`): `max(0.0, effective_used -
limit)`, where `effective_used` is `used + requested` on a charged
dimension and `used` alone on the uncharged demand dimension -- the
same `effective_used` the `exceeded` flag above compares against
`limit`, so the two fields never disagree about which dimensions are
over. Floored rather than signed, because a negative shortfall is
headroom the three reported numbers already let a reader derive, and
a field meaning "shortfall" in one row and "spare" in another is
worse than absent. It is reported, never tested against a guard
decision. Its proto field is `optional` for the same reason the
demand breakdown's are: zero is a value a shortfall cannot honestly
take on a dimension flagged `exceeded`, so a reply from an older
`sf-database` must read as "not reported" rather than as a refusal
which was not actually over. Absence, not zero, is what a consumer
checks.

There used to be a second ledger here: `Scheduler._committed_vcpus()`,
a Python walk over each candidate's `INSTANCE_LOCATION` rows added as
a stopgap for the CPU stage (issue 3498). It was deleted by the same
change that added the guard, because admission consulting two ledgers
is exactly how they come to disagree. The in-Python filters in
`Scheduler.find_candidates()` remain cheap pre-filters that prune and
order the candidate list so the guard misses less often — they are not
the decision, and they are allowed to be up to a minute stale — but
the CPU one is denominated in both ledgers, charging `max(measured,
used_cpus)` with `used_cpus` read from `scheduler_node_capacity`,
because a node whose ledger is full measures as idle for as long as
its instances spend fetching images. A node with no capacity row is
charged nothing, matching the admission transaction's own fail-open on
an unsized node. `summarize_cluster_resources()` charges the same way,
from the same counters, so `/admin/resources` is not a second,
independently derived ledger. The two differ on the limit they measure
that charge against: the pre-filter uses the capacity row's
`limit_cpus`, because that is what the guard behind it will use, while
`/admin/resources` derives the limit live from the node's metrics. The
arithmetic is the same (`mariadb._derive_cpu_memory_limits()`), but the
row refreshes only once a reconcile period, so the published headroom
can differ from what admission would grant for up to that long. The
capacity row's own `limit_cpus` is published too, as `cpu_limit` --
with no fallback to the live-derived `cpu_hard_max` when the row is
absent, so `cpu_limit` is `None` exactly when there is no row to
disagree with. Both inputs to the charge are published (`cpu_measured`,
`cpu_committed`, and `cpu_committed_row_present` to say whether a zero
means "unsized" or "idle"), so which of the two binds is answerable
from the response. The memory dimension publishes `ram_limit_mb`, `ram_committed` and
`ram_held_mb` under the same conventions, and the ceiling matters there
for a reason the CPU one does not have: `ram_available` is a `min()` of
the KSM headroom and the ledger headroom, so without the ledger's own
ceiling the response could establish that a node had no memory room but
never that it had some — and a reader deriving commitment from the
headroom instead recovered the node's reservation plus its bookings as
instance memory, because `limit_memory_mb` is `ram_max` less that
reservation (issue 5473). The row's disk counters are published under the
same conventions, as `disk_limit_gb` and `disk_committed_gb` (issue 4208):
`disk_available` alone is headroom, which moves under load, so without
the ledger's ceiling nothing in the response bounded what a node could
ever accept on disk -- the gap that kept the CI saturation suite's disk
case from being load-proof. The disk pre-filter still reads only live
metrics, so publishing the counters moved nothing about admission. The
reconciler maintains the
`scheduler_node_capacity`, `namespace_claims` and `cluster_capacity`
tables from the elected cluster node every five minutes. Rows exist
per *schedulable hypervisor*, not per node, because a row that
describes capacity the scheduler would never use is worse than no row
at all: it inflates the cluster totals. Four filters enforce that,
each mirroring something `scheduler.py` already does — the
`is_hypervisor` column projected into `node_metrics` (sf-resources
publishes metrics from every node whatever its roles), node state
against `constants.NODE_ACTIVE_STATES` (the scheduler builds its
candidates from `Nodes([], prefilter='active')`; the filter is
expressed positively, as membership in the active set, so a node with
no state row at all is excluded exactly as `get_objects_by_state`
would exclude it), metrics freshness against
`RECONCILE_METRICS_MAX_AGE_SECONDS` (the scheduler discards metrics
older than 120s; the reconciler's window is much wider because its
cadence is), and existence in the `nodes` table. The
`cluster_capacity` singleton is a closed accounting over the nodes
that pass those filters: usage on a node without a capacity row counts
toward neither the total nor the unclaimed-used side (a claim's
`used_*` stays namespace-wide — a quota covers a namespace's instances
wherever they are stranded). If you add a capacity consumer, it
inherits these filters by reading the tables — do not re-derive
capacity from `node_metrics` directly. The tables are consumed for
admission, and `namespace_claims` is writable — see [The claim
admission transaction](#the-claim-admission-transaction) below.

A capacity row is created only by a reconcile pass, so a hypervisor
with none is admitted against nothing at all (the placement fail-open
described above). Waiting out the five-minute cadence for that first
row was issue 4087; the elected cluster node's maintenance loop now
closes most of the gap itself. Each maintenance pass
(`_force_capacity_reconcile_if_unguarded()` and
`_unguarded_hypervisors()` in `shakenfist/daemons/cluster/main.py`)
mirrors three of the four filters above — fresh, `is_hypervisor`
metrics on a node in the active set — and, if it finds one with no
`scheduler_node_capacity` row, marks the reconcile due in the same
pass rather than waiting for the cadence. The `nodes`-table filter is
not restated, because `Nodes([], prefilter='active')` already drops
anything it cannot hydrate from that table; mirroring only three of
the four is deliberate, not an oversight — a check asking a *broader*
question than the reconciler can answer would find a permanently
qualifying phantom (a `node_metrics` row that outlived its node) and
force the five-minute job every maintenance pass forever. The
maintenance loop runs at most once every 60s, so this closes the
warm-up window to roughly a minute after a hypervisor's metrics
become visible, not immediately — the other term is the resources
daemon's own publication cadence, which used to be the larger of the
two. It no longer is: `sf-resources` republishes within about five
seconds of the active-domain set changing
(`_should_publish_metrics()` in
`shakenfist/daemons/resources/main.py`) rather than waiting out its
metrics period, and publishes once more on the poll after that. The
follow-up is there because libvirt lists a domain as active as soon
as its start begins, so the first publish can measure a domain part
way through starting; without it that measurement would stand for a
minute. There is one follow-up, so a start which is still running at
the poll after it still waits for the minute. At cluster start-up, where no domains are yet running
for the set to change, that publish still waits out the once-a-minute
floor.
The check also forces at most once per distinct unguarded set: a node
that qualifies here but which the reconciler declines to size anyway
costs one forced pass, not a permanent every-minute one, and
`scheduler_capacity_reconcile_forced_total` (`SCHEDULER_CAPACITY_FORCED`
in `shakenfist/daemons/cluster/scheduled_tasks.py`) counts forced
passes so that a disagreement is visible without grepping logs. Read
it with the once-per-set memory in mind: a *stable* disagreement
increments it once and then never again, so a climbing count means the
unguarded set itself keeps changing — nodes entering and leaving the
condition — rather than one persistent disagreement. Either is worth
reporting rather than tuning around, but only the churning case makes
the number move.

The SQL itself is covered by
`shakenfist/tests/test_mariadb_capacity_reconcile_live.py`, which runs
against a real MariaDB in the "Schema ENUM widening" CI job (whose
script runs every `test_mariadb_*_live` module behind one MariaDB
install); the mocked unit tests cannot catch a broken uuid join, a
JSON_TABLE change, or an enum binding that names the wrong storage
convention, because all of those fail as silently wrong numbers rather
than errors. The live suite runs under `utf8mb4_bin` for that last
reason: `object_states.object_type` is a native `sa.Enum` persisting
member *names* while the `object_references` type and relationship
columns store member *values* (written as `str(member)`), and only a
case-sensitive collation makes a binding that confuses the two fail.
Operator-facing documentation is
[`scheduler.md`](../operator_guide/scheduler.md).

### The claim admission transaction

`namespace_claims` is writable. A claim is a namespace's promise of
aggregate cluster capacity, so creating, growing or shrinking one is an
admission decision in its own right — against the
`cluster_capacity` singleton rather than against a node — and the five
CRUD RPCs (`CreateNamespaceClaim`, `GetNamespaceClaim`,
`GetNamespaceClaims`, `UpdateNamespaceClaim`, `DeleteNamespaceClaim`)
are built like `AdmitInstancePlacement` rather than like ordinary object
persistence. Everything the placement transaction has to obey applies
unchanged: probes on their own connection *outside* the transaction, a
guarded `UPDATE` as the transaction's first statement (the ER_CHECKREAD
invariant, [standards.md](standards.md#a-guarded-update-must-be-the-transactions-first-statement)),
the canonical write order `cluster_capacity` then `namespace_claims`
then `scheduler_node_capacity`, floored decrements, and a retry on
1213/1205/1020. A claim mutation touches the first two of those tables,
in that order, so it composes with instance admission without a new
deadlock class.

Creation and growth are guarded per dimension by

    claimed + limit + GREATEST(0, unclaimed_used - migrated) <= total

where `migrated` is the namespace's existing drawdown being moved onto
the claim, and rowcount zero is the refusal. The migration is the point
of the third term: a namespace's instances are counted in
`cluster_capacity.unclaimed_used_*` until it holds a claim, so
`_direct_create_namespace_claim()` seeds the new row's `used_*` with
that drawdown and takes the same amounts off `unclaimed_used_*` in the
statement the guard guards. Testing the state the statement *started*
from would count a namespace's usage against it on the unclaimed side
while the same statement is taking it off, and would refuse an operator
claiming capacity their namespace already holds — which is the primary
use case. A grow passes zero for `migrated` and must keep passing zero:
its usage is already on the claim's side of the ledger. `GREATEST(0,
...)` mirrors the flooring in the `SET`, because a guard that floored
differently from the write it guards would test a state that write
cannot reach.

The drawdown probe shares one SQL fragment with the reconciler's
per-claim usage recompute rather than being written twice. Two queries
that can disagree would make a new claim's counters flap on every
reconcile pass, forever; a create-then-reconcile test pins that they
cannot. The probe is time-of-check-to-time-of-use racy against a
concurrent create in the same namespace, by at most one instance's
allocation, in one direction, corrected by the next pass — the same
bargain the branch probe strikes.

Two decisions deliberately diverge from placement admission:

- **A missing `cluster_capacity` singleton refuses**, where placement
  fails open. Admitting an instance unguarded records where a machine
  already is and the reconciler agrees within about a minute of that
  hypervisor's metrics existing (see above), rather than waiting out
  its ordinary cadence; creating a claim unguarded writes a promise
  against totals nothing has computed, which the next pass folds into
  `claimed_*` whether it fits or not.
- **Claim ceilings are enforced.**
  `_direct_admit_instance_placement()` splits what was a single
  `guarded = enforce and node_present` into `node_guarded`,
  `cluster_guarded` (both unchanged) and `claim_guarded = enforce and
  CLAIM_ENFORCEMENT_HARD`, a module constant set `True`. The node and
  cluster fail-open is a statement about *this node's* limits being
  absent from the totals those guards test; a claim's limits are
  namespace-denominated and node-independent, so a missing node capacity
  row says nothing about whether a namespace has exceeded what it
  claimed. Over-limit is detected by re-reading the claim row inside the
  transaction that just wrote it — a read after our own write, on a row
  we hold the lock on, which the invariant permits — and returned in
  `claim_over_limit` / `claim_dimensions`, deliberately separate from
  `failing_stage` and `dimensions`, which both mean "this was refused".
  An admission which was *refused* at the claim stage is a different
  path: the guarded `UPDATE` matches no row, the transaction rolls back,
  and when every candidate in the walk was refused that way the create
  answers 403 rather than 507; see [capacity
  refusals](../operator_guide/capacity_refusals.md#the-403-for-a-namespace-over-its-claim).
  The read-back remains for the admissions which cannot be refused, the
  unguarded ground-truth writes.
  `Instance._event_claim_over_limit()` turns them into the audit
  events -- one on the instance and the same facts again on the
  namespace, because a claim's own events die with the claim and the
  namespace is where the calibration history needs to survive one.
  See [Namespace capacity
  claims](../operator_guide/scheduler.md#namespace-capacity-claims).
  Read-back rather than the probe-then-force idiom beside it because
  probe-then-force would make every create in a claimed namespace pay a
  probe round trip, and the namespaces that want claims are the ones
  creating instances hardest; it also made the flip to hard enforcement
  a matter of moving an existing predicate into a `WHERE` clause.
  That flip was `CLAIM_ENFORCEMENT_HARD` and nothing else, with no
  separate enforcement knob ahead of it, and the 403 path arrived with it.

`NamespaceClaim` (`shakenfist/namespace_claim.py`) is an ordinary
`DatabaseBackedObject` over these rows, with two states that are two
different facts: `state` is existence in `object_states`, like every
other object, and `coverage_state` (`active` or `expired`) lives in the
`namespace_claims` row and is owned by the reconciler's expiry sweep.
Coverage is not routed through `object_states` because
`_active_claim_for_namespace()` runs on every instance admission and
filters `state = 'active' AND expires_at > NOW()` against the claims
table's own index; moving that predicate would make the hot probe join
across the two uuid storage conventions (a dashed `String` object key in
`object_states`, undashed `sa.Uuid` here). There is no soft delete: the
transaction that removes the row is the one that returns its capacity,
so `Namespace.hard_delete()` cascades to claims for the same reason it
cascades to keys and rules — a claim outliving its namespace holds
cluster capacity nothing can release.

A new object type has to join more registries than is obvious. Both
`mariadb._STATIC_TABLE_GETTERS` and `constants.OBJECT_NAMES_TO_CLASSES`
are load bearing for the orphan reconciler: zombie repair writes the
state the type's `zombie_repair_state()` returns — `deleted` for every
type that does not override it — and then hydrates the row through
`get_object_class()` to collect it, so registering only the first
trades one leak for another.
`NAMESPACE_KEY` missing from the first is issue 3588. A new type must
also decide its `zombie_repair_state()`: the default repairs a stateless
row to `deleted`, which is wrong for anything that works without a
state row. `test_zombie_repair_state_overrides_are_pinned` in
`test_mariadb_orphans.py` pins both the types which override it and
the whole set of types the reconciler repairs, so registering a type
fails that test whether or not it overrides anything — which is what
makes the decision someone's rather than the default's.

### The peak high-water mark

`namespace_claims` also carries `peak_used_cpus`, `peak_used_memory_mb`
and `peak_used_disk_gb` (schema version 2; designed in decision `D2`
of `PLAN-claim-coverage-and-sizing-phase-02b-peak-measurement.md` in
the `shakenfist/private-ci` repository, and described in full here):
the largest `used_*` has ever been while the claim existed. It is
maintained in exactly three places, and nowhere else is allowed to
touch it:

- **The admission drawdown**, inside
  `_direct_admit_instance_placement()`'s guarded `UPDATE`, raises the
  mark to `GREATEST(peak_used_*, used_* + <this placement's share>)`
  in the same statement that increments `used_*`.
- **The reconciler**, inside `_RECONCILE_CLAIM_USAGE_SQL`, raises the
  mark to `GREATEST(peak_used_*, COALESCE(<recomputed used_*>, 0))`
  every five minutes, alongside rewriting `used_*` from ground truth.
  It rewrites `used_*` for an expired claim too, so the figure an
  operator reads is never frozen, but raises the mark only while the
  claim is active: a lapsed claim's namespace draws on the unclaimed
  side, and a mark raised towards that would credit the claim with
  room it never covered.
- **Claim creation**, inside `_direct_create_namespace_claim()`, seeds
  the mark from the same migrated drawdown that seeds `used_*` -- a
  namespace that already holds instances when its claim is created has
  already reached that peak, and seeding the mark at zero would make
  the next reconcile pass look like it had raised it from nothing.

The release path is deliberately absent from that list: a high-water
mark does not come down, and a release is exactly the event it exists
to survive.

Two lines in this are hazards a reviewer has to check by reading the
`UPDATE`, not by reading a summary of it:

- **The reconciler's `GREATEST` is the only thing stopping it discarding
  every real peak within five minutes.** Written as
  `peak_used_* = COALESCE(used_*, 0)` it passes every single-pass test
  -- a test with one instance and one reconcile pass cannot tell a
  `GREATEST` from a plain assignment -- and silently resets the mark to
  current usage on every pass thereafter. The live test that pins this
  reconciles *after* a drawdown-and-release cycle and asserts the peak
  survives it, mutation-checked by deleting the `GREATEST` and watching
  that test fail.
- **The drawdown's peak assignment must read `used_*` before it is
  incremented, and `values()` cannot express that.** MariaDB evaluates
  an `UPDATE`'s `SET` assignments left to right, and SQLAlchemy's
  `values()` renders the `SET` clause in table column order regardless
  of the order its keyword arguments are written in -- the peak columns
  are defined after `used_*` in the table, so a plain `values()` call
  always has the peak assignment read the *already-incremented*
  counter, recording a mark one whole allocation too high on every
  single admission. `ordered_values()`, with the peak assignments
  listed ahead of the counters they mark, is what makes the statement's
  evaluation order match the one a reader expects. This is the one
  genuine gotcha here: nothing about reading the code tells you
  `values()` reorders by column rather than by call order, so it is
  recorded in this repository's `AGENTS.md` as well as here.

### Shape holds and the held counters

A capacity claim can book room for instances it has not created yet. Each
booking is a **hold**: one row in `namespace_claim_holds` recording a shape
(`cpus`, `memory_mb`, `disk_gb`), the claim and namespace it belongs to,
and the node it was booked on. A hold is room *inside* the claim's own
limits, promised to one node, which no other placement may take. The
operator's view of the same feature, with what a hold promises and what it does
not, is [shape holds](../operator_guide/scheduler.md#shape-holds).

The hold rows are the ground truth. `scheduler_node_capacity.held_cpus`,
`held_memory_mb` and `held_disk_gb` are a per-node fold of them, in the
same relation as `used_*` is to the placement reference rows. Booking and
release keep the counters current on the hot path; the reconciler then
recomputes them from the rows wholesale on every pass and overwrites
whatever it finds, so a counter that drifted is corrected rather than
trusted. An admission which consumes no hold never touches `held_*`: it records an
instance arriving, which charges `used_*`. One which consumes a hold moves that
instance's request from `held_*` to `used_*`, as described below.

Four columns are worth knowing before reading the table's definition:

- **`instance_uuid` is the whole of the consumption state.** Null means
  the hold is unconsumed; set means an instance is using it. There is
  deliberately no boolean beside it, because a flag would be a second
  ledger that agrees with the uuid only until the next write. What a
  consumed hold still contributes cannot be computed without the
  instance anyway. A create which consumes a hold sets it in the same
  guarded statement that moves the hold's room from `held_*` to `used_*`,
  and the delete of that instance clears it again (see *Consuming a hold* below).
- **`node_uuid` is nullable** because a hold outlives its node. Null says
  the room is still owed to the claim but is currently unplaced -- the hold
  is **displaced** -- and such a hold contributes to no node's counters.
- **`displaced_from` records the node a displaced hold was on.** Clearing
  `node_uuid` is what loses that node, so the same statement writes it
  here, and the statement that re-books the hold onto a node clears it
  again. It is reporting only: nothing reads it to decide anything. It is
  null for a hold on a node and also for a hold displaced before the column
  existed, which is why a report can show a displaced hold with no origin.
  Adding it took `namespace_claim_holds` to **schema version 2**. The
  migration is `ALTER TABLE ... ADD COLUMN IF NOT EXISTS displaced_from ...
  NULL AFTER node_uuid`, with the type compiled from the table definition
  so the DDL cannot drift from it. The `IF NOT EXISTS` makes a re-run, or a
  crash between the `ALTER` and the version write, a no-op, and `AFTER
  node_uuid` makes an upgraded table match a fresh one column for column.
  There is no backfill and none is possible, since the fact was lost when
  the row was displaced.
- **`namespace` is a denormalisation** of what the claim row already
  says, carried so the per-node fold and the release paths do not join to
  `namespace_claims`. The reconciler is its authority.

There are no foreign keys, as with every table in the capacity family;
integrity between a hold, its claim, its node and its instance is the
reconciler's job. `created_at` and `updated_at` are server-side, and are
the only timestamps in the family stored as `DATETIME(6)`: shrinking a
claim releases the most recently booked holds first, and at whole-second
precision two bookings in the same second tied and fell back to uuid
order. Every statement that stamps a hold must use `NOW(6)`, because
`NOW()` inserted into a `DATETIME(6)` column stores `.000000` and the
column would advertise precision it never received.

**What a consumed hold contributes.** The reconciler computes each node's
`held_*` as the sum, over that node's holds, of the hold's size less the
consuming instance's own request, read from the `instances` row that the
usage recompute already joins. An unconsumed hold's residue is its full
size, which falls out of the same expression through a `LEFT JOIN`. The
instance's request is not copied onto the hold row, because that would be
a third ledger, and reading it from the instance means a residue and
`used_*` cannot disagree about one instance. Each hold's contribution is
clamped at zero *before* the sum (`GREATEST(0, ...)`), so an instance
resized larger than its hold cannot offset another hold's booking on the
same node. Only holds whose claim is in coverage state `active` count.
A hold whose node has no capacity row after the pass contributes to
nothing, for the reason an instance stranded on a drained hypervisor is
excluded from the unclaimed totals. If it is unconsumed, the same pass
re-places or displaces it (see *When a node leaves* below), so that
state does not survive the pass however the hold came to be in it. A
consumed one stays where it is: its room is in that node's `used_*` and
its instance's fate is what moves it.

Two statements say what a hold may and may not do:

- **A claim cannot book past its own limits**: the sum of its holds is at
  most `limit_*` in each dimension. It is tested inside the claim's own
  guarded `UPDATE`, as a correlated scalar subquery in its `WHERE` (see
  [the rules for guarded counters](database_internals.md#the-rules)),
  with `COALESCE` around the `SUM` because a claim with no holds would
  otherwise compare against `NULL` and fail its own guard.
- **A node cannot be booked past its room**: the node guard is
  `used_* + held_* + request <= limit_*`, for unheld admissions and bookings
  alike (a consuming admission drops the `+ request`, below), so a booking
  binds every other namespace's creates and not only the holder's. The claim
  branch and the cluster branch of an admission do not gain a hold term,
  because a hold is already inside the claim's limits and so inside
  `claimed_*`.

**The invariant: `used + held` does not move across a consumption or across a
held instance's delete.** A hold charges its node its whole size for its
whole life. An unconsumed hold contributes `size` to `held_*`; a consumed one
contributes `size - consumed_request`, and `used_*` carries the instance.
Both counters therefore move by the instance's **request**, never by the
hold's size, which appears in neither statement. Worked: a hold of 8 vCPUs,
8192 MB and 80 GB consumed by a 2/2048/20 instance leaves `held_*` at
6/6144/60 and `used_*` at 2/2048/20, and the delete restores `held_*` to
8/8192/80 by adding back the 2/2048/20 it lent. Adding the hold's full size
back would count the residue twice on every delete. A test of this has to use
a hold strictly larger than its instance on every dimension and assert `used`
and `held` separately, because the sum alone is the thing that does not move.
Every decrement uses the floored form of `_floored_node_decrement()`.

A hold's contribution to `held_*` is defined once in each dialect:
`_hold_residue()` in Python and `_RECONCILE_HELD_SQL` in SQL, and the release
paths all call the helper rather than restating it. Releasing a consumed hold
credits the node its residue, not its size, because the instance's request
already left `held_*` when it was admitted.

**Consuming a hold.** Consumption is one statement inside the admission transaction: `held_* -=
request`, `used_* += request`, and the hold row's `instance_uuid` set, taken
with a guarded `UPDATE` whose `WHERE` names the hold's identity, its claim and
its node, and `instance_uuid IS NULL`. A rowcount of zero aborts the
transaction and rolls back the node charge, and is denied at the database
tier's own `hold` stage, which is not an API stage: nothing was measured, a
retry can clear it, and the walk in `Instance.place_on_candidates()` retries
that candidate last without the booking. The hold take is the *last* statement,
so the canonical lock order (node row, then hold row) is kept; taking the hold
first would invert it against a concurrent booking and deadlock. `enforce=False`
does not relax the take, since every term in it is an identity or ownership
test and not a capacity guard.

The node guard for a consuming create is `used_* + held_* <= limit_*`: the
`+ request` term drops out because the room is already booked. It is the
allocation clauses only. The `demand` clause and the live pre-filters still
apply, which is what a hold does not promise. The scheduler's two ledger-reading
*filter* stages (idle CPU and idle memory) apply the same rule, so
`find_candidates(consuming_holds=True)` resolves the namespace's bookings
itself, before those stages: a node they dropped would never reach the walk,
and the holder would be refused on the node it had reserved. Only the create
handler and the preflight redirect pass it; the start preflight's self-check
consumes nothing and does not. The live memory check exempts only the room the
request will occupy, `min(booking, request)`. Affinity is not exempted. The
ranker's memory band is a third ledger reader and is deliberately not
exempted: it only orders, and the hold-first walk already puts the booked
node first. `_admission_denial_dimensions()` must apply the same rule when it recomputes which dimensions were exceeded, or
`CapacityAdmissionDenied.demand_only` reads false on a node booked exactly to
its limit and the pass which waives demand never runs.

**Which hold.** `best_fit_holds()` reads the namespace's consumable holds on
the candidate nodes in one query ordered best fit first: smallest by memory,
then vCPUs, then disk, then the **oldest** `created_at`, then uuid, among holds
the request fits inside on all three dimensions. The first row per node is that
node's best fit. `hold_ordered_candidates()` then brings the nodes carrying a
fitting hold to the front, each group in its existing rank order, because the
ranker deliberately spreads allocation away from the most committed nodes and a
hold the ranker routes the create past defends nothing. With no holds the
candidate list is returned unchanged, so a namespace using none sees no change.
The pre-filter reads the holds once and the walk reads them again, deliberately,
so a booking taken in between is seen by the walk's own stage: a create with an
active claim pays the hold read twice. A namespace with no active claim costs
one claim read and no hold read, and a failed read raises rather than answering
"no holds", which would silently turn a held create into an unheld one.

**A named hold** (the `hold` parameter on `POST /instances`) pins the walk to
the one node it is booked on: `place_on_candidates()` raises on more than one
candidate when `hold` is given, and a lost take is answered by resolving the
reference again and returning whichever token is now true, or `404`. Four
refusals (`consumed`, `displaced`, `too_small`, and not found) need only the
hold row and the requested shape and are answered before `Instance.new()`.
`node_not_a_candidate` needs the candidate list, which is computed from the
instance's own placement and affinity attributes, so it is answered after the
instance exists and tears it down. It is a `409` only where no wait would
clear the node's absence; a node the walk dropped at a stage a wait clears is
answered with that stage as a transient `507`. The shape is `Instance._capacity_claim`,
built by `requested_capacity()`, so a hold is matched against exactly the size
the admission will charge.

**Delete and move.** `_direct_release_instance_placement()` returns a consumed
hold to unconsumed rather than ending it: `used_* -= request`, `held_* +=
request`, `instance_uuid` cleared, on the node the instance was last on. The
held increment is not floored, since an increment cannot go negative and a
ceiling would hide an overbooked row. A move carries the booking: the hold's
`node_uuid` follows the instance and the `held_*` residue moves with it in the
same transaction as the `used_*` transfer, node rows locked in uuid order.
`hard_delete()`'s backstop also clears a booking still naming an instance with
no placement rows left; that clear moves no counter, since the reference rows
are the only authority for a charge, and the reconciler corrects `held_*`.

A move which is **also** a consumption carries nothing. The preflight redirect
(`operations/node_inst_netdesc_op.py`) resolves the namespace's bookings
against its own candidate list exactly as a create does, so a held instance
sent to a node which carries a fitting booking of its own arrives with both a
hold to take and a hold to carry. Exactly one may end up consumed: two hold
rows naming one instance leave the pair of nodes charged one request short for
the life of the instance, in a state the reconciler's fold agrees with, so no
reconcile-agreement test can see it. The take wins -- it is the booking the
placement attribute records and the one whose room the node guard has just
declined to charge -- and the booking on the node being left is returned to
unconsumed where it stands, as a delete returns one, and reported in the
admission reply's `unconsumed_holds`. Returning it rather than carrying it
keeps a booking on the node its holder booked it on, where the next create in
that namespace can draw on it.

**When a node leaves.** The trigger is the **standing** condition, not an
event: every pass asks for the unconsumed holds whose `node_uuid` has no
`scheduler_node_capacity` row, unioned with the rows this pass is about to
delete (the `removals` list, read before the delete so they are still there).
Asking the removal set alone would be an argument about who deletes a capacity
row rather than an invariant, and the argument does not hold: a guarded move
that loses its race leaves its booking on the departing node, the same
transaction deletes that node's row, and the node can never appear in a removal
set computed from existing rows -- so that booking would contribute to no
counter, bind nothing, and stay invisible to the displaced read, which asks for
bookings on *no* node. The standing question repairs it on the next pass. A
pass which sized no node at all and has no removals skips the question, because
it could only answer "displace everything" from a capacity view that found
nothing. In the same pass and transaction, `_reconcile_replace_holds()` takes
each **unconsumed** hold with no sized node, **largest first and oldest first
among equals**:

- **Re-places** it onto a node that still has a row and fits it on the ledger,
  `used + held + size <= limit` on all three dimensions, choosing the node with
  the most room free, and credits the destination.
- **Otherwise displaces** it: `node_uuid` is cleared and `displaced_from` is
  written by the same statement.

Largest first is first-fit-decreasing: it loses as few bookings as possible by
trying the hardest to fit while the room is least fragmented. The oldest among
equals is the mirror of the shrink, which releases the *newest* first, because
the holds a holder has had longest are the ones it is most likely relying on.
The free figures are a running tally built from the limits, usage and booked
figures the pass has just recomputed, decremented as each booking lands. The
transaction holds those rows' locks and is their only writer, so the tally
cannot go stale, and deciding every booking from one initial snapshot would
place several into the same room. A destination already over its limit has a
negative free figure and fits nothing.

This is a ledger fit and not a scheduling decision. The reconciler runs inside
sf-database and must not call the scheduler, so re-placement consults no live
check, no affinity and no ranking. Each move is guarded on the row still being
unconsumed and still on the node it was read from, so a hold consumed mid-pass
is not moved. A consumed hold is never re-placed or displaced: its room is in
`used_*` and its instance's fate belongs to the cleaner, a restore or a delete.
The server never retries a displaced hold. The reply carries each outcome as
identity, claim, namespace, size, the node left and the node landed on (empty
for a displaced hold), and the cluster daemon emits the claim events and the
`scheduler_capacity_holds_replaced_total` and
`scheduler_capacity_holds_displaced_total` counters from it, not sf-database.

**Held disk must never enter the disk limit.** The reconciler derives
`limit_disk_gb` from `used_disk_gb` plus the headroom the filesystem
reports. Adding held disk to that term raises the limit by exactly the
bookings, and the guard then admits them a second time. The call takes
`used[2]` alone and a named test asserts it, because the mistake is one
word on a line that already passes a `used_*` figure.

**Release.** A hold ends in exactly four ways: a caller releases it
(`DELETE` on the hold), its claim is deleted, the expiry sweep lapses the
claim, or a shrink leaves the sum of holds above the new limit. It does *not*
end when its instance is deleted: that returns it to unconsumed. Claim
delete and the expiry sweep release every hold the claim has; a shrink
names the holds it releases one by one, newest first, stopping as soon as
the claim fits, and considers only the dimensions actually being shrunk.
All four go through one helper, so the node counters come back by the same
arithmetic however a hold ended.
The shrink's floor is still `used_* <= new limit` and is not raised to
`used + held`. Releases decrement the node counters with a floored form
so a counter the reconciler has not yet corrected cannot go negative.
`release_claim_holds` refuses a request that names no holds and does not
set `all_holds`, rather than reading an empty list as "all of them": a
caller whose list went missing must not release everything.

**Where the arithmetic is mirrored.** `Scheduler._has_sufficient_cpu()` and
the ledger sub-check of `_has_sufficient_ram()` charge a node
`committed + held` against the limit, and the live memory sub-check treats
a node's held memory as resident, because a booked instance's memory will
be. There is no matching disk term in the pre-filter, which is the
existing asymmetry between its disk and cpu/memory checks and is not a
property of holds. `_summarize_resources()` publishes `cpu_held`,
`ram_held_mb` and `disk_held_gb` per node, nets held out of `cpu_available`
and `ram_available` (before the maximum against measured usage, so the
published figure agrees with the pre-filter), and does **not** net it out
of `disk_available`, which is a filesystem measurement with no ledger term
in it. A client modelling the ledger reads `disk_limit_gb`,
`disk_committed_gb` and `disk_held_gb`.

**Two cluster-level fields, with no per-node home.** `_summarize_resources()`
also publishes `displaced_holds` and `overbooked_nodes`, and changes no
per-node field to do it. Neither belongs under a node: a displaced hold is on
no node, and an overbooked node may be one the summary leaves out of
`per_node` for stale metrics or queue depth, because overbooking is a property
of the ledger and not of the measurements.

- **`displaced_holds`** is `{count, holds, degraded}`. `holds` is
  `mariadb.get_displaced_claim_holds()`, oldest first, each entry in the shape
  the reconcile pass reports a displacement in (`hold`, `claim`, `namespace`,
  the three dimensions, `left_node`, `node`) so one parser reads both. `node` is
  always empty and `left_node` is the hold's `displaced_from`. `degraded` is
  true when the read failed, in which case `count` is zero and `holds` empty:
  the flag is what tells that apart from "nothing is displaced", as
  `capacity_degraded` does for the counters, and the endpoint answers through a
  failed read rather than raising. The read needs no consumption filter,
  because a consuming take names `node_uuid`, which a null never matches.
- **`overbooked_nodes`** is a list of `{node_uuid, dimensions}`, read from the
  capacity rows by `_overbooked_nodes()` and empty in the ordinary case.
  `mariadb.overbooked_dimensions()` is the one definition, shared with the
  reconcile pass that records the same condition, so the two cannot disagree
  about the boundary. A dimension is over when `limit - used - held` is
  **negative**, so **a node exactly at its limit is not overbooked**: the guard
  admits `used + held + request <= limit`, and a node with nothing left refuses
  the next request without anything having been committed twice. **The
  condition is recorded and never corrected.** A ground-truth writer (the
  cleaner recording a libvirt domain that exists) is admitted with the guards
  off, so it can book past a holder's room, and refusing it would leave the
  ledger wrong. No hold is displaced for it. Every pass which finds it logs a
  warning and increments `scheduler_capacity_nodes_overbooked_total`, which
  counts findings and not nodes currently over; the **event** on the node is
  written on transition only -- the first pass which finds it, and again when
  the set of dimensions over changes -- because an event is a durable record
  and the condition is never corrected, so a per-pass event would bury the
  node's history under one finding. The memory behind that is process-local
  (`_OVERBOOKED_EVENTED`), so a restart or a change of elected node says it
  once more. There is no second
  `degraded` flag: the entries come from the rows `capacity_degraded` already
  describes.

Any test that says a pre-filter and the guard agree has to compare them
one dimension at a time. Memory is usually the binding dimension on these
nodes, so a whole-statement comparison passes with the cpu term deleted
from the guard, hidden behind the memory clause that refuses in all the
same cases.

**The REST surface.** `POST`, `GET` and `DELETE` under
`/auth/namespaces/<namespace>/claims/<claim_ref>/holds` call
`NamespaceClaim.book_holds()`, `.holds()` and `.release_holds()` and add no
database function. The body is the shape vocabulary of `POST /placement`
(`SHAPESPEC_SCHEMA`), not the object layer's dict, and the disk of a `disk_spec`
is summed by `mariadb.disk_spec_virtual_gb(..., strict=True)` exactly as
`PlacementShape.from_instance()` sums it, so a hold and the create that consumes
it cannot disagree about how large a request is. `affinity` is refused with a
`400`: a hold carries none, and the affinity a create is filtered against is its
own. The booking refusal reasons `claim_capacity` and `node_capacity` are in
`CLAIM_REFUSAL_STATUS` as `507`s, and a set no node can host raises the
scheduling stage's own exception, which the handler translates with
`capacity_error()` and the index of the refused shape. The `claim-shape-holds`
capability covers the routes, the create's `hold` parameter and the
`capacity_held` stage.

**The `capacity_held` stage.** When every candidate's denial was a node denial
and booked room alone caused each one, the create's `507` carries
`CAPACITY_HELD_STAGE`, classified in neither `TRANSIENT_CAPACITY_STAGES` nor
`PERMANENT_CAPACITY_STAGES`, so `capacity_refusal_is_transient()` answers
`False` by the absence of an entry, as it does for `capacity_claim`. The test
is made on the denial's numbers by `held_only_walk()` in `external_api/base.py`, which both the create path and the
booking refusal call: on every
dimension carrying a booked figure, `used - held + requested <= limit`, and on
at least one, `limit < used + requested`. A dimension with no `held` figure
that is exceeded (the `demand` clause, or a reply from an sf-database that
predates the field) answers no, because absent means not reported and never
nothing booked. Any mixture, including a `hold`, `claim` or `cluster` stage in
the walk, stays `capacity_guard`. The preflight redirect in
`operations/node_inst_netdesc_op.py` walks the same candidates and still
publishes the guard stage for a booked-only walk; the classifier lives in the
API layer, which nothing below it imports.

## Node resource health

Node storage health drives `node.state`, on a different axis from the
daemon-liveness watchdog below. `shakenfist/resource_health.py` is the
reusable, timeout-guarded path-check primitive (a hung `hard`-NFS mount
blocks rather than erroring, so the deadline is the unhealthy signal).
`shakenfist/node_health.py` maps a node's role to the object types it
hosts, runs each type's declared `health_dependencies` paths, and marks
the node `STATE_ERROR` via a `health` event (`EVENT_TYPE_HEALTH`, a
channel separate from the audit log) carrying the affected object
types. **A new object type that lives on disk must declare its
`health_dependencies`**, or a node whose storage for it has failed will
keep being scheduled onto.

The declarations today are `Instance` → `instances`, `image_cache`,
`blobs`; `Blob` → `blobs`; `Upload` → `uploads`. `sf-resources` probes
the union of the types this node hosts, on its own thread rather than
the metrics loop, so a blocking mount trips the probe's timeout instead
of stalling the daemon. A failure moves the node to `error`, which
stops scheduling onto it and discounts its blob replicas; `sf-cluster`
then reads the affected types back
(`node_health.errored_node_affected_types`) and cascades from a
surviving node — erroring the node's instances and re-replicating its
blobs, gated on which object type was affected. This mirrors the
deleted-node path but errors rather than deletes.

Node error never clears automatically; `sf-ctl return-node-to-service`
(historically `clear-node-error`, still accepted) is the operator recovery
path, documented in
[`node_health.md`](../operator_guide/node_health.md). The same command is the
only way back from `deleted`, for the same reason: both are states only a
person can say a node has left.

A daemon pass which merely *uses* one of those paths asks a cheaper
question, through `shakenfist/util/storage.py`:
`StorageDirectories.ensure()` creates a path which is simply not there
yet, reports anything else once per change — naming whether it found a
file in the way, a dangling symlink, or a `stat()` which refused, and with
what errno — and answers the caller with a bool rather than an exception.
sf-resources skips that path's `disk_free_*` metric and publishes the
rest; sf-cleaner abandons the blob sweep. That split, provisioning at
startup and detection afterwards, is the same one `PathCheck` makes
between `ensure_present()` and `check()`, and the reason for it is in
[`makedirs(exist_ok=True)` is not an existence
check](coding_rules.md#makedirsexist_oktrue-is-not-an-existence-check).

Two boundaries are worth knowing before extending this.

**The question is asked of a type, not of an object.** "Instance depends
on `blobs`" means the blob store on this node is usable, not that a
particular instance's particular backing chain reads correctly. Node
health needs only the former, and the latter is a per-object graph whose
cost scales with the number of objects rather than the number of types.
Nothing here should grow into the per-object question by accident.

**Which instances die is decided by dependency membership, not by a
flag.** An earlier shape gave each path an `implies_instance_death`
boolean; it was dropped because the declarations already carry the
answer. A node whose `uploads` path fails does not error its instances,
because `uploads` is not in `Instance.health_dependencies` — no separate
field has to agree with that list, and none can disagree with it.

For the same reason a type lists the paths it needs directly, rather than
declaring that it depends on another *type* and inheriting that type's
paths. `Instance` repeats `blobs` even though `Blob` also declares it.
With three types and one to three paths each that duplication is
trivial, de-duplication by check identity erases its runtime cost, and
the alternative buys a tidier declaration at the price of cycle
detection and an evaluation order. Revisit when the type or check set is
large enough for direct listing to actually hurt.

**Adding a non-path check is not a one-line change.** `HealthCheck` and
the evaluator are already check-type-agnostic, so neither needs
touching. But `node_health.build_checks()` reads each type's
`health_dependencies` as `STORAGE_PATH`-relative subdirectory strings
and constructs `PathCheck`s from them, so the first non-path check — a
libvirtd liveness probe on a hypervisor, MariaDB reachability on a
database node, or [issue 730](https://github.com/shakenfist/shakenfist/issues/730)'s
dnsmasq-serving probe on a network node — needs a richer dependency
descriptor than a bare string. The generalisation is local to
`build_checks`; the seam is in the right place, but the cost is not
nothing.

## Daemon start ordering

Each daemon is a systemd unit rendered from
`shakenfist/deploy/collection/roles/node/templates/sf.service`, grouped
under `sf.target`, and the ordering there is load bearing:

1. `sf-database` starts first, after `mariadb.service`. It is the gRPC
   path to MariaDB for every other daemon, and it records its own
   startup and shutdown state by going direct, since it cannot call
   itself.
2. `sf-sentinel-first` starts after it and marks the node as starting.
3. `sf-privexec` and `sf-nodelock` start after sentinel-first.
4. Every other daemon, and `sf-api` (its own `sf-api.service`), starts
   after privexec, nodelock and the database.
5. `sf-sentinel-last` starts after all of them.

Stop runs in reverse: sentinel-last stops first and marks the node as
stopping, the control plane stops, and sentinel-first stops last and
records a graceful stop. That is the whole-node path (`sf.target`, a
reboot). A deploy instead restarts each unit on its own, so sentinel-first
stops while sentinel-last is still running: it then records only its own
daemon state and leaves the node's lifecycle for sentinel-last's restart to
return to created, because the node was never stopping. A daemon started
ahead of `sf-database` hangs on its first database call -- `sf-api` in
particular -- so a new unit must keep the `After=sf-database.service`
ordering.

## Daemon liveness (systemd watchdog)

Liveness and readiness are **not** written into `node_daemon_states`,
and that separation is deliberate. That table is the orderly-transition
and kill-signal substrate — `check_daemon_state()`,
`get_degraded_daemons()`, `external_view()` and `sf-ctl` all read it,
and a daemon reads it to learn it has been asked to stop. Pulsing
health into it would do two bad things: a transient probe failure would
mark the node degraded, which is a cluster-state judgement nothing
should make from a routing signal, and a health write could overwrite a
`STOPPING` signal the daemon had not yet acted on. The two answer
different questions on different clocks — eventual cluster state, versus
real-time routing and liveness — so they share no storage. `/readyz`
serves from a per-worker in-memory flag and the watchdog writes to
systemd; neither writes health into a table. The readiness flag is
refreshed out of band by a background checker that asks sf-database,
not by anything on the request path.

A daemon reads that row on a timer, not on every pass.
`check_daemon_state()` runs on each 0.2s `idle()` tick but issues its
database read at most every `DAEMON_STATE_POLL_INTERVAL` (2s), and backs
that off geometrically to `DAEMON_STATE_POLL_MAX_INTERVAL` (60s) while
the database cannot answer it, snapping back on the first success. So
the worst-case delay between a `STOPPING` write and the daemon acting on
it is two seconds on a healthy cluster and a minute on a struggling one.
That is only the *externally written* stop path: a local SIGTERM never
touches the database at all, because `exit_gracefully()` writes the
abort file and `idle()` checks for it on every tick, so an ordinary
systemd stop is still noticed within 0.2s. The interval is safe to be
this long because nothing writes `STOPPING` across nodes — the cluster
and cleaner daemons only read their own rows, and the queues health
monitor writes `RUNNING`/`STOPPED` verdicts to rows whose daemons do not
poll — which leaves a manual `sf-ctl stop <daemon>` outside systemd as
the only actor depending on the poll, and it returns without waiting for
the daemon.

That interval is also what sets this read's floor in the database load
model: one read per daemon process per interval, which is the largest
single per-node term in
[`database_load_budget.yaml`](https://github.com/shakenfist/shakenfist/blob/develop/shakenfist/data/database_load_budget.yaml).
Lengthening it is the obvious lever if that term ever needs cutting, and
the cost is the stop latency above. The elected `sf-cluster` daemon is
the exception to the arithmetic: it polls from
`lock.lost_event.wait(ELECTED_LOOP_POLL_SECONDS)` rather than from
`idle()`, so it reads once per five seconds rather than once per two.

`Daemon.pet_watchdog()` in `shakenfist/daemons/daemon.py` is the
liveness seam for every non-trivial daemon. It writes
`sd_notify(WATCHDOG=1)` at most every ~10s, and `Daemon.idle()` (the
standard end-of-pass sleep) calls it automatically — so any daemon
whose main loop reaches `idle()` at the end of each pass pets the
watchdog with no extra instrumentation.

**Any daemon loop that performs a long pass without going through
`idle()` must call `pet_watchdog()` explicitly** — otherwise systemd
will kill the process once `WatchdogSec` elapses, even though the
daemon is working normally. The existing explicit callers are:

- the `sf-cluster` elected loop, which sleeps on
  `lock.lost_event.wait(ELECTED_LOOP_POLL_SECONDS)` rather than `idle()`
  and so pets at the top
  of each iteration;
- `sf-cluster`'s `_cluster_wide_cleanup`, and `sf-cleaner`'s
  `update_power_states`, `_maintain_blobs` and `_find_missing_blobs`,
  which pet around inner-loop iterations that may each take several
  seconds. `update_power_states` runs as a scheduled task outside the
  cleaner's `idle()` loop, so it is petted per libvirt domain. Before
  writing an instance's power state or state, or deleting it, it takes
  that instance's node lock with a two second bound, and re-reads the
  domain inside the lock; it skips the instance for that pass if the
  lock is busy. When libvirt and the database already agree on an
  instance's power state, no lock is taken at all.

A long pass has to notice a stop as well as stay alive. systemd allows
every Shaken Fist unit 30 seconds (`TimeoutStopSec`) between SIGTERM and
SIGKILL, and a deploy restarts every unit, so a pass that only checks its
abort path between passes is SIGKILLed whenever a deploy lands in the
middle of a slow one. `sf-cluster`'s maintenance pass therefore calls
`_maintenance_checkpoint()` rather than `pet_watchdog()` at its item
boundaries and between its scheduled jobs: it pets, and abandons the rest
of the pass when the abort path exists. Only use it where stopping before
the next item leaves nothing half done; a loop which has already claimed
its items, such as dequeued work, pets the watchdog directly.

A signal handler must not wait for anything. Python runs it on the main
thread between any two of that thread's bytecodes, so if it needs a lock
the main thread already holds, it waits for itself forever. Logging needs
one: the Loki handler enqueues every line under the logship spool's
non-reentrant lock, and the main thread logs constantly. So does any
database call, which can also simply be slow enough to outlast
`TimeoutStopSec` by itself. sf-api's drain handler deadlocked on the
first (#3495) and every daemon's `Daemon.exit_gracefully()` could do the
same on either, which is how `sf-database` came to be SIGKILLed on a stop
under a slow MariaDB (#4601). Handlers therefore only set flags and write
the abort file, with `daemon.write_abort_file()`, which uses raw system
calls; the main thread notices, and does the logging and any state
writes itself. `tools/check-signal-handlers.py`, run by pre-commit,
holds every `signal.signal()` handler to this: its docstring lists what
a handler may call, how to mark a helper `@signal_safe`
(`shakenfist/util/signals.py`), and how to exempt a single call with a
reason.

If you add a new long-running maintenance pass to any of the eight
armed daemons — `sf-database`, `sf-net`, `sf-cleaner`, `sf-cluster`,
`sf-queues`, `sf-resources`, `sf-transfers`, `sf-sidechannel` — add
`self.pet_watchdog()` calls inside its inner loop. Arming is configured
in `sf.service` at `WatchdogSec=60s`, except `sf-cluster` and
`sf-cleaner` at `300s`, whose maintenance passes legitimately run
longer. Four units are deliberately excluded: `sentinel-first`,
`sentinel-last`, `sf-privexec` and `sf-nodelock` are short-lived or
event-driven and never run the `idle()`-based keepalive loop, so arming
them would kill a healthy process that is simply waiting for its
trigger. `sf-api` is excluded too — gunicorn has its own `--timeout`
worker-liveness mechanism.

When a daemon stops petting, systemd delivers SIGABRT and restarts it
(`Restart=on-failure`). For the elected `sf-cluster` that doubles as
the cluster-lock failover trigger: the killed process takes its
in-process lease refresher with it, the `cluster/` lease lapses after
60s, and a standby steals the lock via `UPDATE ... WHERE expires_at <
NOW()`. Worst-case failover is about 360s (300s watchdog + 60s lease),
with no operator intervention. See
[`locks.md`](../operator_guide/locks.md) for the lease-expiry and
lock-steal protocol.

The watchdog tracks the **main (supervisor) loop only**. In the
`WorkerPoolDaemon`-style daemons (net, queues, resources, transfers,
sidechannel, database) the real work happens in spawned worker or gRPC
threads while the main loop dispatches and pets via `idle()`, so a
wedged *worker* under a healthy main loop keeps petting. `WATCHDOG`
detects a stuck supervisor loop, not a stuck worker; deeper per-worker
liveness (for example "is dnsmasq actually serving DHCP", issue #730)
is explicitly future work. Do not over-trust it as a signal that every
worker is healthy.

## sf-api health surface

`sf-api` exposes three unauthenticated HTTP endpoints on port 13000 for
load balancer probing. It is the only load-balancer-routable surface in
the cluster — every other daemon communicates internally over gRPC or
the MariaDB-backed work queue.

| Endpoint | Purpose |
|----------|---------|
| `GET /livez` | Liveness — always returns `200 ok`; the worker process is alive |
| `GET /readyz` | Readiness — `200 ready` when the worker can serve traffic, `503 not ready` when draining or when sf-database is unreachable |
| `GET /healthz` | Alias of `/readyz` |

`shakenfist/external_api/health.py` is the per-worker readiness
module. Each gunicorn worker runs a background checker thread (started
by the `post_fork` hook in `gunicorn_config.py`) that polls
sf-database's `grpc.health.v1.Health/Check` every 5 seconds and caches
the result, so `/readyz` and `/healthz` answer from `health.is_ready()`
in microseconds without an RPC on the request path. The cached flag
flips to False only after three consecutive failures
(`READINESS_FAIL_THRESHOLD`), debouncing transient blips, and a
staleness guard means a wedged checker is itself treated as not-ready.

The `post_worker_init` hook installs a SIGTERM handler that calls
`health.begin_drain()` — a one-way latch flipping `/readyz` to 503
immediately — and then keeps serving live requests for
`API_DRAIN_GRACE` seconds (default 25) before the normal worker
shutdown, giving the load balancer time to stop routing new
connections before the process exits.

The listening socket is not gunicorn's. The collection installs
`sf-api.socket`, systemd passes the bound socket to gunicorn on each
start (gunicorn reads `LISTEN_FDS` and ignores `--bind`; the unit's
`ExecStart` must `exec` gunicorn so that `LISTEN_PID` is gunicorn's pid),
and the socket outlives the restart. Connections that arrive between the
old workers exiting and the new ones accepting queue on it instead of
being reset with the backlog when gunicorn closed its own socket, which
nginx surfaced as 502s (#3664).

Operator-facing probe guidance is in
[`load_balancing.md`](../operator_guide/load_balancing.md).

## VDI console token mint path

Shaken Fist mints short lived Ed25519 JWTs for the Kerbside VDI console
proxy. `shakenfist/external_api/instance.py`
(`InstanceVDIProxyConsoleHelperEndpoint`, `GET
/instances/<ref>/vdiconsoleproxy`) mints a token and returns `{url,
expires_at}`, where `url` is `<KERBSIDE_URL>/sf-console.vv?token=<jwt>`. It
returns 404 when the Kerbside integration is unconfigured, 406 unless the
instance is `created`, 409 unless the console is SPICE, and 500 when no
signing key exists. `shakenfist/util/vdi_tokens.py` owns all key handling
(mint, ensure, rotate, public view); `shakenfist/external_api/admin.py`
(`AdminVDITokenPublicKeyEndpoint`, `GET /admin/vditokenpubkey`) publishes the
public verification keys. The signing key lives in a single `cluster_config`
row, `KERBSIDE_JWT_SIGNING_KEY` (two-key rotation window). The `sf-ctl`
`ensure-kerbside-signing-key` / `rotate-kerbside-signing-key` subcommands
bootstrap and rotate it. The trust model is in
[security_model.md](security_model.md); the operator runbook is the
[VDI console tokens operator guide](../operator_guide/vdi_console_tokens.md).

## Object References

The `object_references` table in MariaDB tracks relationships between objects.
This is used primarily for blob reference counting but is generic enough to
track any object-to-object relationship.

| Column | Type | Description |
|--------|------|-------------|
| source_object_type | ObjectType | Type of the referencing object |
| source_uuid | UUID | UUID of the referencing object |
| relationship | RelationshipType | Type of relationship |
| relationship_value | VARCHAR(255) | Optional relationship-specific value |
| target_object_type | ObjectType | Type of the referenced object |
| target_uuid | UUID | UUID of the referenced object |
| created | FLOAT | When the reference was created |
| last_active | FLOAT | Last time the reference was verified |

### Relationship Types

| Type | Source | Target | Value |
|------|--------|--------|-------|
| `disk` | Instance | Blob | Disk index ("0", "1", ...) |
| `nvram_template` | Instance | Blob | NULL |
| `artifact_index` | Artifact | Blob | Index number ("000000000001") |
| `depends_on` | Blob | Blob | NULL |
| `transcode` | Blob | Blob | Style ("qcow2", "raw") |
| `agent_output` | AgentOperation | Blob | Output type ("stdout", "stderr") |
| `blob_location` | Node | Blob | NULL (blob is present on this node) |
| `instance_location` | Node | Instance | NULL (instance is placed on this node) |

`relationship_value` is capped at 255 characters, which is the generated
column's width rather than a semantic limit — 255 is what a `str` field gets
when it declares nothing wider. The cap is one constant,
`RELATIONSHIP_VALUE_MAX_LENGTH` in `shakenfist/schema/object_reference.py`,
used both as the model's validation limit and as the write-time check in
`mariadb.record_relationship()` and
`_direct_record_relationship()`. Both ends are needed: the insert is raw SQL
and validates nothing, while every read builds an `ObjectReference` from the
row, so without the write-time check an over-long value is written once and
then breaks every later reference read for that object (#4559). Too long a
value raises `ValueError` rather than being stored.

This replaces the legacy `ref_count` and `locations` blob attributes with a
queryable, auditable reference system. Blob reference counts are computed
dynamically via `mariadb.count_references_to()`, from this table and the two
[blob container](#blob-containers) tables. Blob locations
are queried via `mariadb.get_references_to()` filtered by `BLOB_LOCATION`.

A `disk` reference is written twice, from two different structures, and
both are needed. `Instance._populate_block_devices()` writes one for every
disk whose *specification* already names a blob -- a snapshot restore, or
a disk given as `sf://blob/<uuid>` -- which pins that blob while the
instance is being built. `Instance._record_disk_blob_references()` writes
one for every disk the *finalized* block devices name, which is where a
disk given as an image URL gets its reference at all: `create()` resolves
that URL to the artifact's most recent index long after the first pass
ran, and without the second pass nothing referenced the image the instance
boots from ([#5326](https://github.com/shakenfist/shakenfist/issues/5326)).
Both index by position in `disk_spec`, so the second refreshes the first's
row rather than adding a second row for one disk; a config drive is not a
`disk_spec` entry and consumes no index. Neither pass runs again for an
instance whose block devices are already finalized, so an instance created
before the second pass existed has no such reference and is protected by
the reaper's instance-usage check instead.

Because a reference counts against its target for as long as the row exists,
a deleted object must not hold any. Each type removes the references it
holds when it is deleted: `Instance._delete_globally()`, `Artifact.delete()`
and the agent operation delete paths call
`mariadb.remove_all_references_from()`. A blob does it in its state
transition (`Blob._state_update()`), because several paths delete a blob by
assigning `STATE_DELETED` directly. A blob's hard delete repeats the removal
as a backstop for blobs deleted before that was the case: it is the first of
the blob's entries in `mariadb.HARD_DELETE_BATCH_FUNCTIONS`, so the batch,
its per-call fallback and the deleted-object sweep all make it. A blob's
[container entries and chunk rows](#blob-containers) are cleared in the same
two places, as anything else a blob comes to hold has to be:
`Blob._remove_references_held()` on the transition to deleted, and the
`ObjectType.BLOB` tuple in `mariadb.HARD_DELETE_BATCH_FUNCTIONS` as the
backstop. Member reuse crosses namespace boundaries by design.

The references which name a blob are the other direction, and they are not
removed on the transition to deleted: a deleted blob keeps its
`BLOB_LOCATION` rows, because that is how each node's cleaner still finds
the copy on its disk and removes it. That makes the hard delete the only
thing which can ever remove them, which is why `remove_all_references_to`
is in the same tuple, before the delete of the blob's own row.
`mariadb.remove_all_references_to()` raises rather than answering a count
on a failed delete, for the same reason `count_references_to()` does:
before [#5431](https://github.com/shakenfist/shakenfist/issues/5431) the
hard delete removed none of these rows, so every location of a hard
deleted blob survived and sf-cleaner's `_find_missing_blobs()` re-read the
missing blob on every pass for ever. That loop now removes such a location
itself, which collects the rows orphaned before the fix.

### What stops a reaper deleting work in flight

Two sweeps delete an unreferenced blob: `_cluster_wide_cleanup()` in the
cluster daemon and `_process_per_blob_queue()` in its scheduled tasks.
Both read `Blob.ref_count` and both delete the blob and every replica of
it 300 seconds after `last_used or fetched_at`. Four rules keep that
from destroying work which has not finished, or data which is in use:

* **A count which did not happen is not a count of zero.**
  `count_references_to()` raises `DatabaseUnavailable` rather than
  answering a number it could not read, and the servicer sets a gRPC
  status rather than replying `CountReply(count=0)` with an OK status.
  Each sweep catches `DatabaseUnavailable` per blob -- which covers
  `DatabaseCallFailed` too, since it is a subclass -- and leaves that
  blob for the next pass
  ([#5181](https://github.com/shakenfist/shakenfist/issues/5181)).

  Catching the base class, rather than only the non-retryable subclass,
  is deliberate: the canonical case in that issue is a lock wait timeout
  on one blob's count, and that arrives as plain `DatabaseUnavailable`.
  The servicer reports it as `UNAVAILABLE`, which `_grpc_call()` retries
  and then raises as the base class; the direct path raises the base
  class straight from `OperationalError`. A sweep which caught only
  `DatabaseCallFailed` would let the canonical case end the pass, and
  for `_cluster_wide_cleanup()` that abandons every cleanup phase after
  the blob loop -- on every pass, for as long as that one row stays
  contended.

  Ending the pass is nonetheless the right answer for a database tier
  which died mid-loop, where every remaining blob would spend a full
  `_grpc_call()` retry budget learning the same thing. A client cannot
  tell the two apart: `UNAVAILABLE` is what it sees both for a
  transient MariaDB error the servicer reported and for no reachable
  sf-database at all. So the sweeps bound the skipping instead of
  trying to classify it:

  * `_cluster_wide_cleanup()` counts consecutive failures and re-raises
    at `MAX_CONSECUTIVE_BLOB_COUNT_FAILURES`. A tier-wide outage trips
    that within a few blobs; contention on a handful of rows does not.
    The active blob list is read before the loop and raises first for a
    tier which is already down, so the budget only has to catch an
    outage which begins mid-loop.
  * `_process_per_blob_queue()` needs no budget. Its `execution_limit`
    already bounds the whole loop by wall clock, so a tier which died
    mid-sweep costs one limit's worth of retries rather than one budget
    per blob on the cluster.
* **An operation in flight against the blob holds it.** A blob gains its
  reference when the work completes, so every long-running writer spends
  this window unreferenced, and the 300-second grace period does not
  cover it: queue latency alone can exceed 300 seconds with nothing
  ticking `last_used` until the operation starts. Both sweeps therefore
  ask `mariadb.has_pending_cluster_operation_target()` before deleting
  ([#5182](https://github.com/shakenfist/shakenfist/issues/5182)). That
  query excludes observational operations, so the periodic checksum sweep
  cannot keep an unreferenced blob alive forever.

  `Blob` also derives from `DatabaseBackedObjectWithOperations`, so it can
  answer `has_pending_cluster_operation()` itself, rather than only through
  the mariadb primitive. The general rule: an `ObjectType` named in any
  operation's `target_fields` has `cluster_operation_targets` rows
  written about it, and a class with no reader cannot answer a question
  from them. `TargetsHaveAReaderTestCase` in
  `shakenfist/tests/schema/operations/test_target_fields.py` pins that
  for every declared target type, so adding a target declaration without
  a reader fails the build rather than raising `AttributeError` later.
  Every declared type has one now, so the test's allow-list is empty, and
  a new declaration must give its type a reader rather than join it.

  Joining that class has a second half, on the delete side.
  `DatabaseBackedObjectWithOperations.hard_delete()` deletes the
  object's `cluster_operation_targets` rows itself only for a type that
  is *not* batchable, because for a batchable type the batch is supposed
  to delete them -- so a class which gains the mixin has to gain
  `delete_cluster_operation_targets_for_object` in its
  `HARD_DELETE_BATCH_FUNCTIONS` sequence at the same time, as `Artifact`
  and `Network` already had. Missing it does not leak rows forever,
  since a cluster operation's own hard delete removes the target rows it
  wrote and blob uuids are not reused; it just retains them until that
  operation is swept. `test_batched_operation_targets_delete_their_targets`
  in `shakenfist/tests/test_hard_delete_batch_parity.py` asserts the
  pairing over the class rather than over the three types that have it
  today.
* **A blob a running instance is booted from is not unused.** Both
  sweeps consult `instance.instance_blob_usage()` and refuse to delete a
  blob any healthy instance's disk names, directly or through its
  dependency chain, whatever the reference count says
  ([#5326](https://github.com/shakenfist/shakenfist/issues/5326)). This
  is a corroborating check rather than a redundant one: the count really
  can be zero for a blob two instances are running on, because a disk
  given as an image URL resolves to a blob only during
  `Instance.create()` and the instance created before
  `_record_disk_blob_references()` wrote that reference never held one,
  while `Artifact.delete_old_versions()` drops the artifact's own
  reference as soon as a newer version of the image lands.

  The two sweeps pay for the answer differently.
  `_cluster_wide_cleanup()` already computes the map once per pass for
  its replication arithmetic, so the check is free and is asked first.
  `_process_per_blob_queue()` has no map, and the walk reads every
  healthy instance and each of its disks' dependency chains (#3502,
  #3876), so `_instance_usage_defers_reaping()` computes it lazily, at
  most once per call to the sweep, and is asked after the cheaper gates.
  A walk which fails answers "in use", because an answer which did not
  arrive is not "nothing needs this".
* **A writer may also heartbeat.** `http_fetch()` calls `record_usage()`
  on every progress tick, which keeps `last_used` moving while data
  flows (#4000). That is belt and braces now rather than the only thing
  standing between a fetch and the reaper, which is what it was when a
  forgotten heartbeat meant silent data loss.

The error-state deletion in `_process_per_blob_queue()` is deliberately
not guarded by the first two: it fires on
`BLOB_ERROR_RETENTION` rather than on a reference count, and an errored
blob has no data behind it for an operation to still be writing.

`INSTANCE_LOCATION` references similarly replace the legacy `instances`
JSON list on `node_attributes`: the list was maintained by read-modify-write
of the whole attributes row, so concurrent full-row writers (for example the
sentinels' 15-second `observe_this_node()` heartbeat) could silently revert
a placement. References are single-row inserts and deletes, needing no
cross-writer coordination. `Node.instances` queries them via
`mariadb.get_references_from()` filtered by `INSTANCE_LOCATION`.

Unlike `BLOB_LOCATION`, these rows key the node by UUID rather than by
FQDN. `BLOB_LOCATION`'s FQDN keying is a legacy of the pre-UUID era and
was deliberately not copied: an FQDN is renameable and is not the node's
identity anywhere else. That leaves the two relationship types keying the
same source object two different ways, which is tracked as
[#5045](https://github.com/shakenfist/shakenfist/issues/5045).

The dual-write and the
read-side union were removed once every placement writer had moved onto
the atomic admission primitive; the column itself remains declared in
the table (nullable, no longer read or written)
so upgraded databases keep a rollback fallback, and is dropped in a later
release — the same treatment as the legacy `daemons` and
`daemon_states` columns, which `node_daemon_states` replaced and which
go in the same drop.

Daemon registration took the same route for the same reason.
`node_attributes.daemons` was a JSON list maintained by
read-modify-write beside the `node_daemon_states` row that
`set_daemon_state()` wrote, so the two records could disagree:
`register_daemon()` needed a no-op guard precisely because resetting an
already-running daemon's state to `STOPPED` on a re-register left it
stuck stopped and reported the whole node degraded. A registration is
now exactly a `node_daemon_states` row — `register_daemon()` creates it,
`deregister_daemon()` deletes it, `Node.get_registered_daemons()`
queries it — so the no-op guard reads the very record it protects and
the `daemons` attribute lock is gone. `get_degraded_daemons()` reads
registration and state from that one query, and it and
`get_registered_daemons()` return `None` rather than an empty list when
the read fails, because an empty list is the positive claim that nothing
is degraded (or registered) and a database error must not get to make
it. `register_daemon()` raises `DatabaseUnavailable` on that `None`
rather than guessing: treating "could not read" as "not registered"
would write `STOPPED` over a running daemon, the fault the guard exists
to prevent.

Because the row is the registration and `set_daemon_state()` upserts it,
deregistration is order-dependent: any state write after
`deregister_daemon()` registers the daemon again, and a write of
`STOPPING` or `STOPPED` from a daemon on its way down then holds the node
degraded. A daemon must be stopped, and unable to write its state again,
before it is deregistered. The deploy's database-daemon teardown in
`roles/node/tasks/config.yml` stops the unit first for this reason.

Placement rows are written only by two `sf-database` RPCs,
`AdmitInstancePlacement` and `ReleaseInstancePlacement`, each performing its
guarded capacity-counter update, the `placement` attribute write and the
`INSTANCE_LOCATION` row rewrite in a single database transaction, so a
placement can never be recorded without the capacity it consumes.
`Instance.place_instance()` is the sole caller; `Node` carries no
placement-writing methods.

The `last_active` column is updated whenever a reference is observed to still
be valid (e.g., when a node's cleaner daemon calls `observe()` on local blobs).
This enables detection of stale references for cleanup.

## Blob containers

A blob can hold other blobs, recorded in two tables. Nothing a user or
operator can run creates a row in either yet.

An **entry** (`blob_entries`) says that a byte range of one blob, the
*container*, is available under a name as another blob, the *member*, in one
namespace's view. Its key is `(container_blob_uuid, namespace, name)`. A
**chunk** (`blob_chunks`) says that a run of a composite blob's bytes,
starting at an offset, is another blob. Its key is `(blob_uuid, offset)`.
Nothing writes a chunk row.

They are separate tables because they share only their arithmetic. Entries
*describe* bytes which already exist, so gaps and overlaps are ordinary, and
their identity is a name which belongs to a namespace. Chunks *define* what a
blob's bytes are, so they must tile it exactly, and they have no namespace or
name. One primary key cannot serve both.

`blob_chunks` is built from its model, `BlobChunk`. `blob_entries` is built by
hand in `mariadb.py`, and `BlobEntry` is only a DTO, because `name` needs a
collation which `pydantic_to_sqlalchemy_table()` cannot express: names are
compared as bytes, so case and trailing spaces are significant.
`_get_blob_entries_table()` explains the collations and indexes.

An entry's member and a chunk row's `chunk_blob_uuid` are references to a
blob. An entry's container is not, or no container with entries could ever be
reaped. `_direct_count_references_to()` is the only place the reference sum
may be computed: do not add a term in a reaper, daemon or API handler. A
gateway then answers with a complete count whatever version the caller runs,
and every term raises on failure rather than
[reading as zero](#what-stops-a-reaper-deleting-work-in-flight).

`sf-database` writes an entry in one transaction, the `CompleteBlobExtraction`
RPC, which also moves the member to `created` and enforces the per-namespace
limits. Its statement order matters; see
[the guarded `UPDATE` rules](standards.md#a-guarded-update-must-be-the-transactions-first-statement).
The listings of a container's entries, and of the containers holding a member,
are paged. An empty name in the entries cursor means "from the start", which is
why an entry cannot have an empty name.

For when rows are removed and the settings which bound them, see
[the operator's view](../operator_guide/database.md#blob-container-tables).

## The sidechannel executor and its reaper

The sidechannel daemon on an instance's placement node runs at most one
executor thread for that instance, and it is the only process which
dispatches one. What a caller sees of that is in
[agent operations](agent_operations.md); what follows is the set of
invariants a change to the dispatcher, the retry path or the reaper has to
keep, because each is load bearing and none is obvious from a single site.

**The queue entry lives at the head until the operation reaches a terminal
state.** `Instance.agent_operation_next()` pops only a terminal head; an
`executing` head is left where it is and nothing is dispatched behind it.
That is what makes dispatch crash safe -- a daemon which dies mid-operation
leaves the entry to be retried or retired -- and it is what makes retry
nothing more than the state transition `executing -> queued` applied to an
entry which never moved. There is no re-enqueue, so there is no reordering:
appending a retried operation to the tail of its queue would run it behind
operations submitted after it, which breaks the one promise the queue makes.
Having the executor re-execute in place instead would bypass dispatch,
losing both the throttle that is the retry's natural backoff and the
per-dispatch audit event.

**That rule and the reaper are one change, not two.** Before terminal-only
pop, a sidechannel killed mid-operation leaked the operation but the queue
drained, because the pop retired an `executing` head. After it, the same
event wedges that instance's queue permanently unless something outside the
queue can tell a live executor from a dead one. The node the instance is
placed on can, because the executor is a thread in its own process, and the
reaper is that observation. Shipping either half alone leaves the tree
strictly worse than it was.

**The reaper acts on evidence, never on suspicion.** For a live executor its
only evidence is `deadline_passed()`, an absolute timestamp which cannot be
wrong about a thread that is still working; for a missing or dead executor
it is the absence of the thread, which it observes directly. It never
second-guesses a live executor's progress timeout, because that is the
executor's own job and the executor holds state the reaper does not. The two
shapes it therefore cannot see are recorded in
`Monitor._resolve_stuck_queue_head()`'s docstring and in
[the operator guide](../operator_guide/agent_operations.md#retry-and-the-executor-reaper);
both would need a grace period measured from a state transition, which is
exactly the suspicion this rule rules out.

**It resolves the operation before it aborts the thread.** The executor's
`finally` block only rewrites an operation still in `executing`, so
resolving first means the exiting thread cannot overwrite the reaper's
verdict. Reversing the order would let a wedged executor's own teardown
replace an expiry with an error.

Three interleavings between the reaper, which runs in the dispatcher thread,
and an executor, which runs in its own, are closed by construction, and
naming them is what makes the remaining one safe to accept. The reaper never
returns an operation to `queued` while an executor thread lives: its
dead-executor case requires that there be no thread, and its
wedged-executor case always arrives with the deadline already passed, which
the retry decision turns into a terminal outcome rather than a requeue. A
requeued operation cannot be double dispatched, because the dispatch loop
skips any instance present in the executor dictionary and that entry is
removed only once the thread is no longer alive. And the abort-path writes
cannot stray onto a later executor, because the sweep's clear, the reaper's
set and the clear a new executor's constructor performs all run in the
dispatcher thread.

What remains is accepted deliberately. The executor's `finally` can requeue
an operation in the window between the reaper reading its state and testing
its deadline, so a deadline which lapses inside that window expires an
operation which has just been requeued. The transition is legal and the
outcome is right -- the deadline really did pass -- so the cost is one
wasted attempt and an audit trail which reads oddly, with results cleared
for a retry that never ran. Closing it would mean taking a lock on a path
deliberately designed not to need one, so it is left alone; if the event
sequence ever confuses a real triage, the fix is to order the `finally`
against the reaper rather than to change either one's outcome.

**Deadlines are scoped to agent operations on purpose.** `STATE_EXPIRED`,
the two timing columns and the budget helpers live on `AgentOperation`
rather than on `BaseOperation`, so the scoping is visible where the only
user is. Cluster operations carry their own bounds, and lifting the pattern
up is a thing to do if a second operation type turns out to want it, not
before.

## REST API surface

**Request body size is capped before anything reads it.** The
`limit_request_body_size` hook in `external_api/app.py` refuses a body
larger than `API_MAX_REQUEST_BODY_BYTES` (default 1 MiB) with a 413,
and a body with a `Transfer-Encoding` header but no `Content-Length`
with a 411, on every route before authentication, logging or parsing
run. This bounds the cost of the request validation pass, which walks
everything the body parser produces (issue 4249), and follows the
shape `limit_federated_body_size` established for `/auth/federated`
(which keeps its own much tighter bound). Routes declaring the raw
request body — the upload data endpoint, whose chunks are streamed to
disk rather than parsed — are exempt via `RAW_BODY_URL_RULES`; a unit
test derives that set from the published specification so a new
raw-body endpoint cannot silently gain or dodge the cap.

**Artifact version retention is reported, not only logged.** Each entry
of an artifact's `blobs` dict, and of its `/versions` listing, carries a
`retention` value saying why the artifact still holds that version:
`current`, `within_limit`, `in_use` (with `retained_by` naming the
healthy instances pinning it), `evictable`, or `undetermined`. The
values are the `RETENTION_*` constants in `shakenfist/artifact.py` and
the `artifact-version-retention` capability advertises them.

`Artifact.version_retention()` computes them, and
`Artifact.delete_old_versions()` evicts from the same answer rather than
reading the same evidence a second time, so what the API reports and
what the sweep does cannot disagree. Three consequences are deliberate:

- The classification is computed per request rather than recorded by the
  sweep. A recorded `in_use` outlives the instances which justified it,
  which is the same lie as the `reference_count` of zero it exists to
  correct.
- The instance walk is only paid for when the artifact is actually above
  its maximum, which is rare, and an endpoint which already holds the
  map passes it as `usage` so one walk serves a whole listing (#3876).
- An answer which could not be read is `undetermined`, never `in_use` or
  `evictable`. There are three ways to be above the maximum, not two,
  and "instances need this" and "we could not tell" call for different
  operator responses
  ([#5379](https://github.com/shakenfist/shakenfist/issues/5379)).

**202+poll contract for delete endpoints.** `DELETE /networks/<uuid>` and
`DELETE /networks` return HTTP 202 (Accepted). The response body carries
the cluster-operation handle so clients can poll for completion:

- Single delete: `{'op_type': 'net_op', 'op_uuid': '<uuid>'}`.
- Bulk delete: a list of `{'network_uuid': '...', 'op_type': 'net_op',
  'op_uuid': '...'}` entries, one per network.

**Cluster-operation discovery endpoints.** Two endpoints under
`/clusteroperations/` allow callers to inspect op history:

- `GET /clusteroperations/<op_uuid>/chain` — walks the `depends_on` graph
  from `<op_uuid>` and returns the full transitive ancestor closure as a
  list of op-summary dicts. Namespace-scoped: admin callers see everything;
  non-admin callers receive HTTP 403 if any chain member belongs to a
  foreign namespace. The op uuid is sufficient (no `<op_type>` segment)
  because op uuids are globally unique.
- `GET /clusteroperations?target_object_type=<type>&target_uuid=<uuid>` —
  returns all ops that targeted the given object. Namespace filtering is
  applied at the SQL layer (via a JOIN on `cluster_operation_targets`
  against namespace-carrying static-values tables) so large result sets
  are never materialised in Python.

**`redirect_to_network_node` status.** The `@redirect_to_network_node`
decorator (which proxies HTTP requests from the receiving API server to the
network node's gunicorn) has been removed from three of its four historical
call sites: `InterfaceEndpoint.get` (synchronous DB read — no proxy needed),
and the two network delete endpoints (now 202+poll, dispatched via the
queue). The decorator remains on `NetworkPingEndpoint.get` because the ping
handler runs `ping` inside the network's namespace and that namespace exists
only on the network node. The redirect names the node which holds the role
now, which is not necessarily a node which has finished plumbing the
namespace, so the handler answers a retryable 503 rather than a 500 when it
is absent -- see
[the network dispatcher](network_dispatcher.md#the-ping-endpoints-missing-namespace).
Migrating the
ping endpoint to be queue-based requires new op-output infrastructure
(today the queue carries only error reports, not command output) and is
deferred to future work. The decorator definition in
`shakenfist/external_api/base.py` is retained for this one remaining use.

**Client-python.** `delete_network` and `delete_all_networks` in
`apiclient.py` (sibling `client-python` repo) handle the 202 response
transparently by default: they detect 202, extract the op UUID, and poll
`GET /clusteroperations/<op_type>/<op_uuid>` until the op reaches a
terminal state, raising `ClusterOperationFailed` on error. Advanced callers
can opt out of polling with `wait=False` to receive the op handle directly.
Two client methods `get_cluster_operation_chain` and
`list_cluster_operations_for_target` expose the discovery endpoints.

**VDI console proxy endpoints.** `GET /instances/<ref>/vdiconsoleproxy` and
`GET /admin/vditokenpubkey` are described under
[VDI console token mint path](#vdi-console-token-mint-path) above.
