# Atomic scheduling via a reservations table

## Prompt

Before responding to questions or discussion points in this
document, explore the shakenfist codebase thoroughly. Read the
current scheduler (`shakenfist/scheduler.py`), its callers
(`shakenfist/external_api/instance.py`,
`shakenfist/external_api/admin.py`,
`shakenfist/operations/node_inst_netdesc_op.py`), the
`node_metrics` table and how it is populated (the resources
daemon under `shakenfist/daemons/resources/`), the existing
SQL-pushdown pattern delivered by
[`PLAN-sql-pushdown-filtering`](https://github.com/shakenfist/shakenfist/blob/7ef62db1f0f04bf2f9a9489376b785368917a8be/docs/plans/PLAN-sql-pushdown-filtering.md) (retired),
the cluster-lock leasing pattern in `shakenfist/locks.py`, and
the instance lifecycle states. Ground your answers in what the
code actually does today rather than guessing.

Where a question touches on external concepts (database
isolation levels, conditional-INSERT idioms, row-locking
behaviour under MariaDB / InnoDB, OpenStack's
scheduler-vs-placement-API split), research as needed to give a
confident answer. Flag any uncertainty explicitly rather than
guessing.

All planning documents go into `docs/plans/`.

Consult `ARCHITECTURE.md` for the system architecture overview
and the existing object / state subsystems. Consult `CLAUDE.md`
for build commands, project conventions, the existing "push
filtering down to the SQL layer" rule, and the lease /
`expires_at` pattern already used by `cluster_locks`.

This plan is a **placeholder**. It captures intent and the
known open questions and is intentionally light on detail.
Phase 0 will resolve the open questions into a decisions
section and the phase table below will be re-cut accordingly.

When we get to detailed planning, I prefer a separate plan
file per detailed phase, named for the master plan with
`-phase-NN-descriptive` appended before the `.md` extension.

I prefer one commit per logical change, and at minimum one
commit per phase. Do not batch unrelated changes into a single
commit.

## Situation

Today's scheduler (`shakenfist/scheduler.py`) is **in-process
and distributed**: every sf-api worker instantiates its own
`Scheduler` object and consults the shared `node_metrics`
table to decide where to place a new instance. The metrics
table is refreshed by the resources daemon every 60 seconds,
so the scheduler's view of cluster capacity is always somewhat
stale, and — more importantly — there is no coordination
between two scheduling decisions in flight on different sf-api
processes at the same instant.

This produces two concrete pain points:

1. **The "schedule N, fail on N-1" pattern.** A bulk create
   (most painfully, a CI job that wants 50 VMs) is issued as N
   sequential `POST /instances` calls. Each consults the
   scheduler against essentially the same metrics snapshot,
   the early creates pass, and somewhere around N-1 the actual
   capacity runs out — but only at instance-build time, after
   all the upstream work has been done. The cluster has wasted
   substantial effort and the operator sees a half-built job.
2. **Concurrent races on tight clusters.** Two scheduling
   decisions made simultaneously on different sf-api processes
   can both pick the same target node, since neither sees the
   other's choice. This races on capacity, but it also races
   on affinity / anti-affinity correctness — today's affinity
   logic (`scheduler.py:364-445`) scores nodes against the
   *currently placed* instances, not pending decisions.

The cleaner shape is to make "pick a node" and "claim capacity
on that node" a single atomic operation. The natural primitive
is a `node_reservations` table that the scheduler's effective
capacity view is computed against:

```
effective_capacity(node) = node_metrics(node) - SUM(active reservations on node)
```

A scheduling decision becomes a conditional INSERT into
`node_reservations` whose WHERE clause expresses every hard
constraint (fits the capacity? matches required affinity? not
on an anti-affinity-forbidden node?) in SQL — pushed down to
MariaDB exactly as the project's existing pushdown rule
prescribes. If the INSERT places a row, the reservation is
claimed atomically against every concurrent scheduler. If it
places zero rows, the candidate set was empty and the request
can be held, retried, or rejected.

The reservation is consumed when the instance is durably
placed (`Instance.place_instance()`) — note the instance
state machine is `initial → preflight → creating → created`;
there is no `building` state, and the 2026-07-30 phase 0
review decided against adding one (it would not improve
atomicity, which comes from doing the claim consumption in
the same database transaction as an existing transition).
Reservations are explicitly released on instance create
failure, with a leased `expires_at TIMESTAMP` modelled on
the `cluster_locks` pattern as a crash backstop only — not
the routine release mechanism — so stranded reservations
cannot leak capacity.

This design was chosen in preference to two alternatives:

- **Centralising scheduling in the cluster daemon
  post-election**, running serially in a single process so it
  can maintain an in-memory overlay of pending decisions.
  Rejected because it walks back the direction of
  [`PLAN-remove-primary`](https://github.com/shakenfist/shakenfist/blob/d77df881dc3ecfb2f98c6aa5aae662fc669c5716/docs/plans/PLAN-remove-primary.md) (reducing critical-path single-point-
  of-failure roles), introduces a throughput ceiling, and
  couples a hot user-request path to a daemon whose other
  duties are background-shaped.
- **Keeping the scheduler in-process and adding a separate
  reservation log that callers read before deciding.**
  Rejected because it's the worst of both worlds — adds the
  reservation-table complexity without the atomicity that
  makes it worth having.

## Mission and problem statement

Shaken Fist scheduling becomes atomic: capacity and constraint
checks are pushed down into a single conditional INSERT
against a `node_reservations` table, with reservations
consumed at instance-build time and auto-expired via a leased
TTL. The user-facing `POST /instances` flow gains a sibling
batch-create primitive that maps "I want N instances together
or not at all" to a single transaction.

Concretely, after this plan lands:

- A `node_reservations` table holds per-decision capacity
  claims (cpus, memory, disk) plus enough context for
  constraint queries (namespace, tags / affinity intent), with
  `expires_at` for lease semantics.
- The scheduler's effective capacity view subtracts active
  reservations from `node_metrics` in SQL.
- Scheduling decisions are conditional INSERTs that either
  place a reservation atomically or return "no candidate."
- The instance lifecycle gains a "reservation consumed" point
  (working position: at `place_instance()`, with
  allocation-denominated accounting from the database, so the
  reservation window is seconds in the normal case and only
  stretches for batch creates) and an explicit release on
  create failure.
- A reservation reaper handles abandoned reservations whose
  `expires_at` has passed without consumption.
- A new batch-create API accepts a list of N instance specs
  and either places all N reservations in one transaction or
  fails the batch atomically. The shape of the user-facing
  endpoint (`POST /instances/batch`? a multi-instance
  variant of the existing endpoint?) is decided in phase 0.
- The existing in-process `Scheduler` callers
  (`external_api/instance.py:792`, `external_api/admin.py:80`,
  `operations/node_inst_netdesc_op.py:144`) are ported to
  the new primitive.
- Per-rejection audit logging is preserved as a diagnostic
  mode that runs the verbose Python-side "why didn't this fit
  anywhere?" query *on demand* or *on failure*, not on every
  successful schedule. The day-to-day audit log records "node
  N won, reservation R" and nothing else.

The principle is: **atomicity through the database, not
through serialisation**. The DB already has the primitives;
the existing project rule already says to use them; this is an
overdue application of both.

## Open questions

This plan is light on detail because almost every concrete
decision depends on a phase 0 research pass. A design
discussion on 2026-07-30 added a further set of questions
(14-19, recorded in the phase 0 plan): the conductor and
manual-tenant use cases want a **namespace-scoped capacity
claim** -- created before any instance exists, drawn down as
instances are created, doubling as an enforceable quota
ceiling -- alongside or instead of the per-decision
reservation described here. A conductor-side capacity ledger
was considered as a stopgap and rejected because its claims
would be invisible to SF's scheduler, so any second scheduler
(most concretely the operator hand-building a test cloud)
races in-flight claims; that multi-scheduler condition is
what justifies the DB-atomic primitive. The questions below
include at least:

1. **Conditional INSERT vs SELECT FOR UPDATE.** Both shapes
   work for the atomicity guarantee. Conditional INSERT is the
   more honest expression of "filter and claim in one
   operation" and probably scales better. SELECT FOR UPDATE is
   easier to read. Phase 0 picks one with explicit reasoning
   and benchmarks the chosen shape under contention.
2. **Reservation row schema.** Minimum is `(node_uuid, cpus,
   memory, disk, expires_at, owner_uuid, reservation_uuid)`.
   For affinity correctness against pending reservations the
   row probably also needs `(namespace, tags JSON)` or
   equivalent. Phase 0 decides exactly what affinity-relevant
   fields the row carries and how they participate in the
   constraint query.
3. **Reservation lifecycle states.** When precisely is a
   reservation "consumed"? The instance state machine is
   `initial → preflight → creating → created` — the
   `building` state this plan originally named does not
   exist, and the 2026-07-30 review decided against adding
   one: consumption atomicity comes from doing the claim
   decrement in the same database transaction as an existing
   write, so a new state adds upgrade and test churn without
   improving the guarantee. Working position: consume at
   `place_instance()`, with allocation-denominated
   accounting from the database (placed, non-dead instances
   count as allocation). Alternatives phase 0 must still
   weigh: at `preflight` (target node re-admission) or
   `creating` (hypervisor build start). Whatever is chosen
   must tolerate placement changing without a scheduling
   decision — preflight can redirect to another node, and
   the cleaner rewrites placement for locally-found domains
   (`daemons/cleaner/scheduled_tasks.py`) — and each option
   has different failure modes around partial creates.
4. **Reservation TTL.** What's the right default lease? Long
   enough that a slow-starting instance doesn't lose its
   capacity claim mid-create; short enough that abandoned
   reservations don't strand capacity for long. Probably
   minutes, refreshable if needed, decided in phase 0.
5. **Reaper design.** Modelled on `cluster_locks`
   self-recovery (any candidate steals an expired row), or a
   dedicated background task in the cluster daemon, or a
   trigger from the resources daemon's metrics refresh? The
   `cluster_locks` model is simpler and SPOF-free, which
   argues for repeating it.
6. **Affinity model simplification.** Today's affinity is
   arbitrary signed integer weights summed per matching
   co-located instance. There is reason to believe nobody uses
   the weighted form in practice. Phase 0 decides between
   three options: keep arbitrary numeric weights; drop
   affinity entirely; or compromise on binary soft affinity
   (`prefer_with_tag=[...]` and `prefer_without_tag=[...]`
   contributing ±1 per match, plus optional hard
   `require_with_tag=[...]` / `require_without_tag=[...]`).
   Hard constraints become WHERE clauses; soft preferences
   become ORDER BY terms. The binary-soft option drops the
   "what does weight=7 mean operationally" cognitive load
   without losing the use case of "place near my web tier."
7. **Soft preference scoring in SQL vs Python.** Hard
   constraints push down. Soft preferences (CPU load
   ordering, affinity ranking under the binary model) can
   push down too, but as the heuristic surface grows it may
   be cleaner to ORDER BY in SQL for the simple cases and
   tie-break in Python over a small filtered set. Phase 0
   picks the split.
8. **Batch-create API shape and semantics.** All-or-nothing
   is the easy case. Partial-fill ("place as many as you
   can") and hold-until-fittable ("keep the request pending
   in a queue until capacity exists") are tempting but each
   add their own state surface. Phase 0 decides what the
   user-facing primitive offers, with the CI-job-fits-as-a-
   whole use case as the lead motivation.
9. **Per-rejection audit logging.** Today's scheduler logs
   per-node per-resource rejection reasons. The pushdown
   query produces "no candidate" with no per-node story.
   Proposed: on a failed batch, run the verbose Python-side
   diagnostic against the same snapshot to produce the audit
   detail. On a successful schedule, log only "node N won,
   reservation R." Phase 0 confirms this is the right
   tradeoff and identifies any audit consumers that would
   break.
10. **Generality of the reservations primitive.** A
    capacity-style reservation table could plausibly serve
    other "claim a finite resource atomically" use cases —
    floating IPs from a pool, VXLAN IDs, network IDs, even
    the per-session floating IP idea floated in the sticky-
    transfers discussion. Phase 0 decides whether the table
    is instance-scheduling-specific or designed as a generic
    primitive from the start. The cost of generic-from-day-1
    is real; the cost of retrofitting later is also real.
11. **Migration path for existing callers.** The three
    in-process `Scheduler()` call sites are not all on the
    instance-create hot path —
    `node_inst_netdesc_op.py` runs from the queue worker, not
    the API. Phase 0 confirms each caller's expectations and
    decides whether they all migrate together or whether the
    queue-worker callers keep the old shape for now.
12. **Interaction with content-aware placement.** Future
    blob-storage work may want placement decisions to prefer
    nodes that already hold a given blob. A reservation table
    that carries enough context to express "this instance
    wants blob X" composes; a capacity-only table doesn't.
    Worth deciding whether to lay the groundwork or
    explicitly defer.
13. **Demand-denominated capacity and a learned overcommit.**
    The static `CPU_OVERCOMMIT_RATIO` (default 16, inherited
    from OpenStack's `cpu_allocation_ratio` folklore) encodes
    an assumption of many mostly-idle, uncorrelated VMs. CI
    workloads are few, large and *correlated* — every VM in a
    job compiles at full tilt simultaneously — so the honest
    admission model is load-denominated: each hypervisor has
    a target sustained load per schedulable core, and
    admission asks whether *effective load* would exceed it.
    A purely reactive controller cannot deliver this: a CI
    burst places 50 VMs in seconds, each VM contributes zero
    load while booting and ramps over minutes, `cpu_load_1`
    is a one-minute average, and the metrics snapshot is up
    to 60 seconds stale — the actuation-to-observation lag
    exceeds the burst, so a reactive scheme admits everything
    and discovers the overload minutes later. The reservation
    row is the natural feedforward term: it carries an
    *expected demand* estimate (initially vCPUs × a
    demand-per-vCPU constant, later a per-namespace learned
    value) whose contribution to effective load decays as the
    instance ages and its real demand becomes visible in
    measured load — a demand claim consumed over time,
    analogous to the capacity claim consumed at placement.
    Phase 0 must decide whether the reservation schema
    carries an expected-demand field and a decay /
    consumption rule from day one (cheap now, painful to
    retrofit), even though the learning loop that tunes
    demand estimates is explicitly future work. Phase 00a
    delivers the static stopgap (load-per-core ordering,
    core-denominated system reservations, a measured
    overcommit default) and the tracking groundwork the
    learner will need. The 00a-1 sfcbr measurements (see the
    Measurements appendix in the phase 00a plan) chose
    `CPU_OVERCOMMIT_RATIO = 3.0` — observed viable packing on
    plain nodes was 2.3-3.0 vCPUs per thread, with RAM binding
    first — and confirmed `SCHEDULER_TARGET_LOAD = 0.75`; the
    observed demand-per-vCPU range is the seed constant for
    the learner. None of this is exotic: it is demand-based
    scheduling of the kind VMware DRS and Borg have run for
    years (2026-07-17 design discussion), arrived at from the
    CI failure mode rather than the literature, and the
    static ratio is the degenerate case of the learned model,
    so nothing phase 00a shipped is thrown away when the
    learner arrives.

## Execution

Re-cut 2026-07-30 from the phase 0 decisions
(PLAN-scheduler-reservations-phase-00-decisions.md, Decisions
section). The headline change from the original provisional
cut: there is no `node_reservations` row-per-decision table
and no conditional-INSERT primitive — phase 0's benchmark
disproved both — so the schema phases now build materialised
capacity counters, namespace claims, and a reconciler
instead, and the batch-create phase is deferred out of the
table entirely (decision D8).

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 00a. Load-aware ordering and system reservations (static quick wins) | [PLAN-scheduler-reservations-phase-00a-load-aware-ordering.md](PLAN-scheduler-reservations-phase-00a-load-aware-ordering.md) | Complete | `113e4efb5` (#3436), `c27ad9bf2` (#3930), `2fcfe8afc` (#3956) |
| 0. Research and decisions document | [PLAN-scheduler-reservations-phase-00-decisions.md](PLAN-scheduler-reservations-phase-00-decisions.md) | Complete | `87a58a81e` (#3566), `a16d32aec` (#3731), `b93539322` (#3783) |
| 1. Promote node capacity fields to typed columns | [PLAN-scheduler-reservations-phase-01-node-metrics-columns.md](PLAN-scheduler-reservations-phase-01-node-metrics-columns.md) | Complete | `80bffad56` (#3578) |
| 2. Capacity tables, reconciler and migration | [PLAN-scheduler-reservations-phase-02-capacity-tables.md](PLAN-scheduler-reservations-phase-02-capacity-tables.md) | Complete | `d3a91cdef` (#3614) |
| 3. Claim primitive and placement integration | [PLAN-scheduler-reservations-phase-03-primitive.md](PLAN-scheduler-reservations-phase-03-primitive.md) | Complete | `0144e36ed` (#3754), `921573c47` (#3888) |
| 4. Namespace claims object and API | [PLAN-scheduler-reservations-phase-04-claims-api.md](PLAN-scheduler-reservations-phase-04-claims-api.md) | Complete | `7bd7bbd03` (#3790), `921573c47` (#3888) |
| 4a. A satisfiable demand guard, and the phase 3/4 soaks | [PLAN-scheduler-reservations-phase-04a-demand-guard.md](PLAN-scheduler-reservations-phase-04a-demand-guard.md) | Complete | `b02ec6e5e` (#3843), `921573c47` (#3888) |
| 4b. Client support for claims | [PLAN-scheduler-reservations-phase-04b-client.md](PLAN-scheduler-reservations-phase-04b-client.md) | Complete | `c27ad9bf2` (#3930), `a5014b6ba` (#3949), client-python `135ab53042` (#375) |
| 4c. Conductor claim integration | [PLAN-scheduler-reservations-phase-04c-conductor-claims.md](PLAN-scheduler-reservations-phase-04c-conductor-claims.md) | Complete | `c273627a2` (#3952), `948055063` (#4008), `8fc8ba961` (#4139), `2b767a9b1` (#4154) |
| 5. Caller migration and hard ceiling | [PLAN-scheduler-reservations-phase-05-callers.md](PLAN-scheduler-reservations-phase-05-callers.md) | Complete | `660d4f65e7` (#4800) |
| 5a. The calibration re-run | [PLAN-scheduler-reservations-phase-05a-hard-ceiling.md](PLAN-scheduler-reservations-phase-05a-hard-ceiling.md) | Complete | `3797716023` (#4917) |
| 5b. The hard ceiling | [PLAN-scheduler-reservations-phase-05b-hard-ceiling.md](PLAN-scheduler-reservations-phase-05b-hard-ceiling.md) | Complete | `31f3350c1c` (#5087) |
| 6. Affinity model rework | [PLAN-scheduler-reservations-phase-06-affinity.md](PLAN-scheduler-reservations-phase-06-affinity.md) | Complete | `597312d2a` (#3957), `b54f126e5` (#3971), `c37012c89` (#3972), `96c78fd63` (#4006) |
| 7. Capacity diagnostics | [PLAN-scheduler-reservations-phase-07-diagnostics.md](PLAN-scheduler-reservations-phase-07-diagnostics.md) | Complete | `30a02a918` (#4052) |
| 7a. An operator-readable capacity surface | [PLAN-scheduler-reservations-phase-07a-capacity-surface.md](PLAN-scheduler-reservations-phase-07a-capacity-surface.md) | Complete | `e8585a874` (#4654), `3695f168a` (#4687) |
| 7b. Capacity and claim views in sf-client | [PLAN-scheduler-reservations-phase-07b-client-views.md](https://github.com/shakenfist/client-python/blob/develop/docs/plans/PLAN-scheduler-reservations-phase-07b-client-views.md) (in shakenfist/client-python, on its `develop`) | Complete | client-python `d484fdc` (#442) |
| 8. Documentation and operator guide, and the client release | [PLAN-scheduler-reservations-phase-08-docs.md](PLAN-scheduler-reservations-phase-08-docs.md) | Complete | `a005fba498` (#4737) |
| 9. Push audit | [PLAN-scheduler-reservations-phase-09-push-audit.md](PLAN-scheduler-reservations-phase-09-push-audit.md) | Complete | — |

The `Merged` column records what put each phase on `develop`.
These entries were reconstructed after the fact, because the
plan did not record them as its phases landed; they come from
the repository's merged pull request list cross-checked against
the first-parent history, and not from a path-filtered
`git log`, which cannot say which commits arrived inside a
pull request. Every SHA is the merge commit of the pull request named
beside it, so `<sha>^1..<sha>` is the whole of what that pull
request put on `develop`. A phase which has not landed reads
`—`.

Phase 5a was for a time the one row where `Complete` and `—` sat
together, which was not a contradiction of that rule but the
ordinary consequence of it: the pull request which lands a phase
cannot record the merge commit that lands it, so every phase here was
filled in afterwards. Its cell was written on 2026-11-18, out of the
usual order — a close-out of its own rather than the first commit of
the next phase — because both remaining phases are gated and neither
gate had opened. Phase 9's audit may therefore read `3797716023` for
5a from this table, rather than having to go to the pull request.

Several phases took more than one pull request, because the
plan's habit is to land the work and then close the phase out in
a later documentation change. Two pull requests therefore appear
in more than one row: #3888 closed out phases 3, 4 and 4a
together, so it appears in three, and #3930 closed out 00a while
landing 4b's server half, so it appears in two. Phase 4c took
four between its first landing and the measurement window
closing in #4154.

Three defect fixes on this plan's code landed outside its phase
branches and belong to no phase row: `49e98a67c` (#3722, ranking
affinity above transient load shedding, issue #3565),
`45332ff81` (#3918, the claims tests' unreserved-headroom
assumption, issue #3907) and `a5c621633` (#3937, RAM-aware
ranking and gating, issue #3636). Phase 9's audit reads them
alongside the phase merges.

### Phase status notes

Where a phase's status does not tell the whole story, the rest of it
is here.

- **Phase 00a** is implemented but has not yet soaked on sfcbr, which
  is what its status turns on.
- **Phase 0**'s decisions were approved on 2026-07-30, and the step 3
  data addendum landed on 2026-08-13: D4 unchanged, D14 upgraded to
  required, D18's sizing key sharpened, and the disk-overcommit
  constant flagged for phase 3.
- **Phase 1** merged as PR #3578 on 2026-07-31.
- **Phase 2** merged as PR #3614 on 2026-08-08. Its reconciler has
  been soaking cleanly on sfcbr since, on 5-minute passes which have
  reported no corrections. Read that as "nothing observed", not
  "nothing happened": until the phase 4a close-out the pass logged
  membership and timing only, so a corrected `used_*` counter left no
  trace. See the phase 3 note below.
- **Phase 3** merged as PR #3754 on 2026-08-16. Its D13 demand clause
  shipped the #3813 defect, fixed by phase 4a. Its step 9 sfcbr soak
  was discharged by phase 4a's step 5, one soak covering phases 3, 4
  and 4a (its decision E6); see that plan's *Soak observations*.
  One qualification on its exit criteria: **the "reconciler reports
  zero drift" criterion was accepted on healthy-pass evidence rather
  than on measured deltas**, because the reconcile pass did not log
  drift magnitudes at the time. Complete here does not mean that
  criterion was checked. The phase 4a close-out added the missing
  instrumentation, so the next soak can check it properly.
- **Phase 4** has landed in full, management and operator review
  included. Its claim soak was discharged by phase 4a's step 5, by
  deliberate exercise rather than by waiting: nothing on sfcbr creates
  claims on its own, so `tools/exercise-namespace-claims.py` walks the
  pathway end to end, drawdown and expiry included. `NamespaceClaim`
  is a first-class object with admin-only REST CRUD at
  `/auth/namespaces/<namespace>/claims`, and creation migrates the
  namespace's existing drawdown out of the cluster's unclaimed sums and
  onto the claim. Ceilings are **advisory** this release: an exceedance
  is admitted and recorded as an audit event, and phase 5 flips
  `CLAIM_ENFORCEMENT_HARD`. Client verbs moved out of scope (D7 in the
  phase plan).
- **Phase 4b** landed its client verbs (client-python#375,
  merged 2026-08-28) and its functional coverage (PR #3930,
  merged 2026-08-28), and completed on 2026-08-29. Its step 3 -- cut a
  `v0.8.4` release -- was **superseded on 2026-08-29 by its
  decision D7**: no consumer this plan depends on installs a
  release, so no release is cut for phases 4b to 7 and phase 8
  owns the one an operator needs. One caveat on #3930: its
  merge-queue run failed on twelve unrelated
  `507 ... sufficient_idle_cpu` refusals (issue #3772) and it was
  merged by hand. The three claims tests passed on all three
  cluster platforms inside that failed run, so the evidence is
  sound, but the gate was bypassed rather than met.
- **Phase 4a** was inserted on 2026-08-22, between phases 4 and 5,
  because #3813 was a live defect in phase 3's shipped admission code
  and phase 5 makes that code the sole gate on placement. It completed
  on 2026-08-24. The soak measured the fix: demand-only refusals fell
  from 100% of all refusals to a residue, and the P9 waiver rate from
  62% to 4.1%. Its survey found that the D13 seed constant was transcribed from the wrong row
  of its own measurements, which reclassifies the fix from a deferred
  tuning question to a correction; see the phase plan's *What the
  survey found*.

- **Phase 4c**'s steps 1 to 4 merged to private-ci `master` as
  its PR #22 on 2026-09-01, and the conductor was deployed on
  **2026-09-02 18:13:46** -- pinned by the first row of the
  conductor's `claim_events` table, not by the merge. Step 5's
  seven-day observation window therefore closed on 2026-09-09
  18:13. A first record was written on 2026-09-08 from a
  five-day-23-hour window; it was re-collected over the closed
  window on 2026-09-10 and the phase completed then.

  What it found, in one line: **the claims mechanism works and
  the numbers feeding it do not.** No claim leaked -- 2038
  created minus 2033 released is exactly the 5 claims live on the
  cluster -- `conductor_claims_failed_total` is zero, there were
  no transient refusals, and all 303 refusals were genuine
  capacity refusals on `cpus`, concentrated on the large
  nested-cluster jobs -- the median refused request asks for 52%
  of the cluster. But 234 placements were admitted over their namespace's
  claim, across 101 namespaces, because the peaks
  `get_claim_sizes()` reads under-state real use by 2.12x to 5x.
  The 1.2 headroom multiplier is applied exactly as designed and
  is not the problem.

  The full window revised four of the partial record's findings
  and withdrew one reading, all marked as such in the phase plan.
  Over-limit admissions are not "overwhelmingly `memory_mb`":
  memory leads at 223 of 234, but `disk_gb` is close behind at 208
  and `cpus` is involved in 109. The reconciler's drift was not
  one episode of matched pairs but two of different character, the
  second being three simultaneous all-negative corrections across
  three nodes.
  And the floor-only claims are a larger hole than they looked --
  **eight of ten** first runs exceeded their claim, including
  three new *cluster* jobs that each received the lint-sized 2 cpu
  / 4096 MB floor. The window also found a second failure mode
  invisible at five days: in 24 of the 101 namespaces a **single
  instance was larger than the entire claim**, so the recorded
  peak is smaller than the runner the conductor itself creates.

  **This answers phase 5's gate: do not flip
  `CLAIM_ENFORCEMENT_HARD` yet.** Hard enforcement over this
  window would have refused 234 placements for a measurement
  defect rather than for genuine over-consumption, hitting
  `shakenfist / Smoke tests (collection)` hardest of all -- 63 of
  the 101 affected namespaces. Phase 5 now waits on claim sizing
  that tracks real use -- `PLAN-claim-coverage-and-sizing.md`,
  opened in private-ci on 2026-09-08 -- and on a re-run of this
  measurement afterwards. One further gate emerged from the
  refusal bodies: the cluster's advertised capacity varied between
  46 and 99 cpus during the window and the median refusal happened
  at 70% fullness, so
  [PLAN-transient-capacity-refusals.md](PLAN-transient-capacity-refusals.md)
  should land before the re-run or it will not be able to separate
  a warm-up artefact from genuine contention either.

  A third gate, recorded here because the flip is where it is
  read: **a CI topology growth must land before hard enforcement,
  or carry a claim-size bump with it.** Claim sizes are a
  decaying maximum over previously measured peaks, so the first
  run of a job whose topology just grew is sized from the old
  peaks. Today that is admitted and audited; after the flip it is
  a refusal. `PLAN-ci-cloud-sizing.md` phase 4 is the live
  instance -- it takes `slim-tier` from 12 to 18 under-cloud
  vCPU -- and its *claim layer sitting above that budget* section
  carries the other direction of the same coupling.

  The back brief item that was outstanding at the deploy (the
  sizing formula never evaluated against real cost data, because
  `ssh` to `maui` was refused from the development host) was
  discharged on 2026-09-08 against the window's own data. It
  went the right way: the arithmetic is correct on three real
  `(repo, job_name)` pairs. One definition-of-done item was
  retired rather than met: it asked for consistency against the
  conductor's own documentation of claims, which does not exist.
  The phase is not blocked on it and the writing of that
  documentation passes to the successor plan.

- **Phase 5** landed three of its four steps as #4800 (merge
  `660d4f65e7`, 2026-11-05) and held the fourth deliberately. Steps
  1, 2 and 4 -- the shared `Instance.place_on_candidates()` walk,
  the de-Schedulered admin capacity view, and their documentation --
  are on `develop`. Step 3, the advisory->hard flip of
  `CLAIM_ENFORCEMENT_HARD`, was **not** implemented: plan-blocker
  b13 was still waiting at execution time. Its own plan says that
  step lands as a later commit on the phase branch, which is no
  longer possible because the branch merged and was deleted, so the
  flip moved to **phase 5a** rather than being dropped. Complete
  here means "what this phase put on `develop`", which is what the
  `Merged` column records; the flip's status is phase 5a's row.
  Two refinements its execution forced are in its Execution notes:
  D4's "reads no instance state" was imprecise about the metrics
  snapshot, and its DoD item 5 named a cluster-CI test which is not
  locally runnable.

- **Phase 5a** was inserted on 2026-11-07 to carry phase 5's step 3.
  Its survey found seven of that step's premises wrong or stale, two
  of them load-bearing: there is no claim stage to split out of
  `TRANSIENT_CAPACITY_STAGES`, because `CAPACITY_GUARD_STAGE` is the
  single stage every guard denial publishes, so one has to be
  created; and the create path refuses only after walking every
  candidate, holding a dict of per-candidate denials rather than one
  exception, so the 403 is well defined only because the claim guard
  runs before either node guard and is node-independent. It also
  found `claim_uuid` unpopulated on the denial path, which D16's
  refusal body needs. Phase 4c's three entry conditions are all met
  -- two by different mechanisms than it named -- the claim
  population is finally real, and `CLAIM_EXACT_MIN_RUNS = 5` means
  some dimensions are claimed at exactly their peak with no
  headroom, which the phase measures as its own gated arm. Its
  decision rule for the flip is pre-registered before the window is
  read.

  **The window was read on 2026-11-13 and the rule says Hold**, so
  the phase is Complete on its reading rather than on the flip, and
  `CLAIM_ENFORCEMENT_HARD` is still `False`. Five of D2's six rows
  pass and the aggregate over-limit rate fell 47x, from 33.4 a day to
  0.71, against the 10x it required. The row written as a structural
  0 reads 5: in five namespaces one instance was larger than the
  whole claim it was charged to. That is mis-assignment and not
  mis-measurement -- a combination claim is sized for the largest
  *pending* job and charged for whichever job GitHub dispatched, and
  five times the job that arrived was `kerbside / sf-e2e`, whose
  12-cpu nested VM cannot fit the 6- or 10-cpu claim made for a
  smaller lane however long it waits. Phase 5a's *Outcome* holds the
  reading; the defect is `shakenfist/private-ci#311`, against the
  plan which owns the sizing code.

- **Phase 5b** carries phase 5a's steps 4, 5 and 6 -- the
  `CLAIM_ENFORCEMENT_HARD` flip, the cluster CI assertion inversion
  and the eight documentation lines -- which did not start because
  the gate did not open. It had no plan file when this was written,
  and needs no new survey of the enforcement contract: those three
  step briefs are written in phase 5a, as are D5's discriminator and
  D6's classification, both confirmed by Michael on 2026-11-07. What it
  does need is a **fresh** seven-day window read against D2
  unchanged, which cannot begin until private-ci's per-job binding
  phase has landed and deployed on `maui`. Recorded as plan-blocker
  b21; nothing in this repository can clear it, and the flip is not
  to be read again against the window phase 5a already spent.
  (*Corrected 2026-11-26 by phase 5b's own survey:* "needs no new
  survey" held for the contract and not for the map to it. Every file
  reference in those three briefs has moved, `mariadb.py`'s by 1,342
  lines, and their scope was short by
  `docs/operator_guide/capacity_refusals.md`, the create endpoint's
  OpenAPI 403 declaration, and a release-notes line which is not the
  history it looked like. See phase 5b's F1 and F7 to F9.)

  **That binding has now landed**, traced on 2026-11-18 so a later
  session need not re-derive the chain. private-ci's phase 3g
  (`PLAN-claim-coverage-and-sizing-phase-03g-bind-oversized.md`)
  stopped after its gate, which passed with room — each of the three
  jobs' own claim exceeds its own largest single instance in every
  dimension — and its step 3 bound `sf-e2e`, `oVirt 4.5 on Rocky 8`
  and `OpenStack via Kolla-Ansible master on Debian 13` to their own
  runners as shakenfist/kerbside#727, merged 2026-11-14 19:48 UTC
  (2026-11-15 06:48 AEDT). The fresh window therefore runs from that
  merge and closes **2026-11-22 AEDT**. 3g's own step 5 reads that
  window for its effect and its step 6 hands the result to this
  plan; re-reading D2 is explicitly out of 3g's scope and remains
  5b's first step. Phase 5b may not be planned before 3g has handed
  over, because a Hold there changes 5b's shape rather than merely
  delaying it.

  **3g handed over on 2026-11-25 and the reading is clean**, so the
  gate is open and phase 5b is planned
  ([PLAN-scheduler-reservations-phase-05b-hard-ceiling.md](PLAN-scheduler-reservations-phase-05b-hard-ceiling.md)).
  Over 2026-11-14T19:48:13Z to 2026-11-21T19:48:13Z the
  mis-assignment class is gone: **zero** runs held an instance larger
  than the claim it was charged to, across 3,738 joined runs, against
  five in the seven days before, and all 118 claims for the three
  bound jobs record "max over 1 pending job". A pass rather than a
  Hold is what this bullet's own condition asked for, so 5b's shape
  is unchanged and 5a's step briefs are still what it carries.
  Recorded as private-ci#322 and on private-ci#311. Two facts 5b
  inherits with it. The live claims are **exact in all three
  dimensions with no `CLAIM_HEADROOM`** -- sf-e2e 18/28672/520, oVirt
  18/28672/760, Kolla 16/24576/660 -- and not the headroom-multiplied
  figures 3g's own step 2 recorded, so a reading which looks for
  those will not find them. And the window contains a fleet-wide
  contention episode on 2026-11-21, which 5b's D2 keeps rather than
  stepping around: those were claim-*creation* refusals, which
  appear in no D2 row, and contention can only raise the rows it
  touches, so the episode biases against the flip.

- **Phase 6** was executed out of order, ahead of phases 4c and 5,
  and completed on 2026-09-01. It merged as #3972 (the validator
  400s), #3971 (the binary model, the transition mapping and the
  documentation) and #3957 (this plan file).

  **#3565 closed on a test change, not a scheduler change.** The
  traced occurrence of 2026-08-26 had the candidate set collapsing
  to a single node before affinity was scored, so the anti-affinity
  instance placed on the node it had correctly scored `-100` simply
  because a scorer given one candidate has nothing to do -- and the
  half of the assertion that *passed* was the same forced choice.
  Affinity was never consulted in either direction. The test now
  asserts that the scheduler *scored* the affine node highest among
  the candidates it had, and skips when it had none to choose
  between. A later reader looking for the missing scheduler fix
  should stop here: there is not one, and D6's three positions are
  disposed of under F2 and F7 in the phase plan. The filter that
  did the damage was `sufficient_idle_memory`, not the
  `sufficient_idle_cpu` the issue title named for a year.

  Two things the phase found and did not fix, both recorded rather
  than dropped: **#3967** (closed) -- affinity metadata values
  returned 500 rather than 400 for lists, dicts, `null` and
  `Infinity` -- was fixed by step 3 on its own branch so a live
  public-API 500 did not wait on the model work. **#4001** (closed
  2026-09-01) -- the preflight redirect reverting to the whole
  cluster when its exclusion set comes out empty -- was filed on a
  reading of the code and explicitly *not* on the trace that
  prompted the search for it, and was fixed by the issue-fix
  workflow (`9d7fbc24c`) the same day; see the phase plan's
  close-out for the fix and for why the trace turned out to show
  designed behaviour.

  One caveat on its exit: the merge-queue run for #3971
  (`33452092452`) shows `failure` overall, because `Ubuntu 24.04
  cluster` (job `99684426208`) failed. All three affinity cluster
  tests passed on `Debian 12 cluster` and the tier platform passed
  too, so the affinity evidence is sound, but as with #3930 the
  gate was bypassed rather than met.

  That failure was triaged at close-out rather than left
  unattributed, since a phase adding a hard filter stage to the
  scheduler is exactly where an unexplained platform-specific
  cluster failure should not be waved through. The job ran one
  failing test, `test_imagefetch.TestHTTPFetch.`
  `test_disappearing_source_instance`, which refuses at instance
  create with `507 {"error": "No nodes remaining at scheduling
  stage sufficient_idle_cpu"}`. That is the **#3772** 507 family,
  and it cannot be this phase's doing: `test_imagefetch.py`
  contains no affinity metadata anywhere, and the refusing stage
  runs at `scheduler.py:653`, ahead of the new
  `affinity_constraints` stage at `:710`, so the create never
  reached the code this phase added. It is tracked by #3772
  rather than by anything new, and recorded there as a recurrence
  (comment `5507548920`) because `test_imagefetch` was not among
  that umbrella's existing signatures. What the triage rests on is
  the stage named in the refusal and a reading of the test and the
  pipeline, not on a rerun -- nobody re-ran the job. The same
  job's headroom census shows the refusal was the admission ledger
  ("would exceed hard max CPUs", 16 drops) while the committed-to-
  ledger p90 sat at 0.370, which is the reading
  `PLAN-ci-cloud-sizing.md` already argues.

  Its step 7 close-out ran a day after the code merged, and #3565
  was closed in the interval with no comment on it. The phase plan
  records both, because a phase whose bookkeeping trails its code
  by a day is a phase whose status columns lie for a day.

- **Phases 7a and 7b** were inserted on 2026-10-20, between phases
  7 and 8, after a reading of `sf-client` against this plan's API
  surface found that an operator can see almost none of what
  phases 2 to 7 built without `curl`. The operator guide phase 8
  owes cannot document commands that do not exist, and phase 9's
  audit is meant to review the final client surface, so both
  phases sit ahead of them. Neither depends on phase 5, and 7b
  needs nothing from 7a, so the two can run in parallel.

- **Phase 7a** merged as #4654 on 2026-10-26, with its client verb
  in client-python#438.
  - **What it adds:** a `GetClusterCapacity` read, `cluster_capacity`
    and `excluded` in `/admin/resources`, the `GET /admin/claims`
    listing with a SQL-side `coverage_state` filter, and three
    capability tokens.
  - **Client verb:** client-python#438, merged first, because
    cluster CI builds the client from `develop`.
  - **Moved to 7b:** step 8, the `sf-client` readers, needs 7b's
    `node capacity` command, so it became 7b's last step rather
    than holding 7a open (decided 2026-10-27). 7a's tokens and
    response shapes are what that step reads.
  - **Phase 5 has two keys to carry:** its rewrite of the admin view
    must keep `cluster_capacity` and `excluded` (see the phase 5
    stub). The Execution notes in the phase plan record the two
    gate decisions: an absolute `metrics_timestamp`, and the reason
    strings as a closed set.

- **Phase 7b** merged as client-python#442 on 2026-10-28. Its plan,
  its push audit and its outcome live in that repository, at
  `docs/plans/PLAN-scheduler-reservations-phase-07b-client-views.md`.
  - **What it adds:** `sf-client node capacity [NODE]` with the three
    ledgers side by side, the binding marker, the not-reported list
    (and, against a 7a server, each node's exclusion reason and the
    cluster claims ledger), `namespace events`, `namespace claim
    events`, `namespace claim list --all` with `--coverage`,
    `peak_used_*` on `claim show`, daemon states on `node show`, a
    working `node resources`, and `docs/cluster-capacity.md` and
    `docs/namespace-claims.md` in client-python.
  - **Carried 7a's deferred step 8** as its step 6, so the capacity
    surface 7a published has a reader. Nothing from either phase is
    left unread.
  - **Deferred, and recorded in its Future work:**
    `IncapableException` in `GroupCatchExceptions`, a per-node
    `/admin/resources` form, and an sfui capacity view. No release was
    cut (4b's D7); phase 8 cuts one.

### Phase scope stubs

Each stub is the seed for that phase's plan file; decisions
referenced as D-numbers are in the phase 0 decisions document.

**Phase 1 — typed capacity columns.** `node_metrics` stores
capacity in a schemaless `metrics_json` column; SQL-side
capacity arithmetic needs the ~11 capacity-relevant fields
(cpu counts, load, memory totals/available, disk
totals/available, per-host reservations, overcommit inputs)
promoted to typed columns maintained by the resources daemon.
Includes fixing the dead disk-bandwidth checks found in phase
0 (the `_per_sec` / `_per_second` / `_seconds` spelling
three-way) or removing them explicitly. Pure widening: no
behaviour change to scheduling.

**Phase 2 — capacity tables.** Create
`scheduler_node_capacity`, `namespace_claims` and
`cluster_capacity` per D2, the reconciler in the cluster
daemon's elected-leader loop per D5, and the
`ensure-mariadb-schema` migration. Counters are maintained
and reconciled but **nothing consumes them for admission
yet** — this phase is observable-but-inert, so it can soak on
sfcbr while phase 3 is built.

**Phase 3 — claim primitive and placement.** The guarded-
UPDATE admission RPC in `sf-database` (D1), consumption at
`place_instance()` in the same transaction as the placement
write (D3), release on `hard_delete()` and failed create,
preflight-redirect and cleaner placement-rewrite paths moved
onto the primitive, the demand feedforward term (D13), and
the scheduler's pick-then-claim loop (D7). The concurrent-
scheduling test from the review checklist lands here. Disk
admission is overcommitted by `SCHEDULER_DISK_OVERCOMMIT`
(provisional 5.0), applied to the free-space headroom term of
phase 2's `_derive_disk_limit_gb()` — there is no
total-physical-disk metric to multiply: the step 3 addendum
measured virtual disk claims at 40–140× actual usage, so
admitting a burst's summed virtual size against unscaled
free space would reject routine CI concurrency (see the
addendum and phase 3 decision P3).

Phase 3 also **inherits and removes** the CPU stopgap landed
for issue 3498 (PR 3724): `Scheduler._committed_vcpus()`
walks each candidate's `INSTANCE_LOCATION` rows in Python and
admits on `max(measured, committed)`, which is this plan's
allocation-denominated answer reached without this plan's
tables. It closed the burst window on sfcbr while phase 3 was
unwritten, and it must be deleted by the change which
introduces the guarded UPDATE, not left underneath it: two
ledgers over the same ground truth will eventually disagree,
and the Python one is the unmaintained one. Of its two
exclusions, only the first (skip deleted instances) matches
`_RECONCILE_USAGE_SQL`; the second (charge an instance only
to the node its own placement attribute names) has no
reconciler counterpart — the usage query charges every node
holding an `INSTANCE_LOCATION` row, and documents duplicate
counting as an open hazard. The phase 4 de-duplication
obligation is therefore answered by phase 3 making duplicate
placement rows unproducible (the atomic move deletes all
prior rows), not by the stopgap's filter, which dies with the
stopgap. Two smaller consequences to pick up: RAM and disk
admission were knowingly left measurement-denominated, so
phase 3 closes their burst window for the first time; and
`summarize_resources()` gained the same walk, unconditionally,
where admission pays for it only on a node it would otherwise
reject -- the counters remove both rather than optimise them.

That conditional shape is the concession this stopgap makes
to [database load reduction](https://github.com/shakenfist/shakenfist/blob/2705aaf97610de69f2a1cb7508c5ab7bb876ba36/docs/plans/PLAN-database-load-reduction.md)
(retired), whose phase 2 cache
deliberately excludes the states and attributes the
exclusions read. It is a workaround for not having the
counters, not a pattern to carry forward: phase 3 reads one
maintained row per node and needs no such trick.

**Phase 4 — namespace claims API.** The claim as a
first-class object with REST CRUD (D15), advisory-mode
ceiling enforcement with structured events (D16), opt-in
semantics and best-effort accounting for unclaimed
namespaces (D14/D17). The conductor-side integration (D18) is
phase 4c; this stub used to assert it would "land in
private-ci once this phase ships", which was an assumption
about work happening elsewhere rather than a tracked phase,
and nothing had implemented it ten days later. Superseded in
detail by the phase plan, which moved client verbs out of
scope (D7 there) and discharged this stub's prerequisite:
the admission transaction's P7 fail-open (`guarded = enforce
and node_present`) dropped *every* guard when the target
node had no capacity row, including the namespace-claim
branch, whose limits are namespace-denominated and
node-independent. It is now three flags, and the claim one
is gated on `CLAIM_ENFORCEMENT_HARD` rather than on the
node's row.

**Phase 4b — client support for claims.** Add `apiclient`
verbs for the claims API in `shakenfist/client-python`,
tracked as client-python#364, and then move this repository's
functional coverage onto them.

Phase 4's decision D7 put client verbs out of scope for a
real reason: CI installs the released client from PyPI, so a
test written against new `apiclient` methods cannot pass
until a client release exists, and no server pull request can
produce one. That reasoning was sound and is now spent --
the API has shipped, so the release can happen.

Two obligations fall out of it, and the phase is not done
until both are met. The first is the verbs themselves, in the
other repository; issue #364 already carries the full surface
including the field-mask semantics of `PUT`, the status codes
worth typed exceptions, and the `state` /
`coverage_state` distinction a client view must not collapse.
The second is here:
`shakenfist/deploy/shakenfist_ci/cluster_ci_tests/test_namespace_claims.py`
currently reaches past the public surface via
`apiclient.Client._request_url()`, with a docstring saying
not to "fix" it onto verbs until a release exists. Once one
does, the test moves onto the verbs, because the verbs are
then what an operator actually uses and so what is worth
defending.

The server-side prerequisite is met: the API advertises
`auth: namespace-claims` in its capability list as of the
phase 4a close-out, so a client can feature-detect claims and
an un-upgraded one degrades rather than failing. Phase 4
shipped without that string; it was found by a question at
close-out rather than by any review, and the miss is recorded
in phase 4's Future work.

*Correction (2026-08-27), from the phase 4b survey.* The
premise above -- that a test written against new `apiclient`
methods cannot pass in CI until a client release exists -- is
false, and has been since 2026-06-24. Cluster CI does not
install the released client: it builds a wheel from a
`client-python` checkout at `develop` and installs that, via
`sf_build_local_wheels` in `examples/_shared/site.yml`. A verb
merged to the client's `develop` is in this repository's
cluster CI on the next merge-queue run. D7's reasoning was
already stale when phase 4 wrote it down.

*Second correction (2026-08-29).* The paragraph above used to
continue: "A release is still needed, but by phase 4c rather
than by this phase's own functional coverage: the conductor
installs a released client from PyPI." That is false too. The
conductor's deployment playbook pip-installs
`git+https://github.com/shakenfist/client-python@develop` with
`state: latest`, and has since 2026-07-12 (`f4d0e48e`), for the
same reason cluster CI builds from a checkout -- `develop` moves
API contracts faster than releases do, and a released client
behind a server contract once wedged the conductor's main loop
overnight. **No consumer this plan depends on installs a
release.**

The strategy is now explicit rather than accidental: while
scheduling iterates through phases 5 to 7, the client's
`develop` is what CI and the conductor track, and no release is
cut per phase. Phase 8 owns the release, because an operator
guide documenting `sf-client namespace claim` cannot ship
against a PyPI version that lacks it. See decision D7 in the
phase 4b plan for the reasoning and the costs.

Twice now this stub has asserted where a consumer gets its
client from, and twice it has been wrong in the same direction
-- assuming a release where a branch was already being tracked.
Both assumptions were inherited by restatement rather than
checked. The general lesson is worth more than either
correction: check the install path, do not read it off another
plan.

The plan is
[PLAN-scheduler-reservations-phase-04b-client.md](PLAN-scheduler-reservations-phase-04b-client.md).

**Phase 4c — conductor claim integration.** Implement D18 in
the private CI conductor (the `shakenfist/private-ci`
repository): a claim per runner namespace, sized from the
workflow cost data the conductor already collects, created
before the runner is provisioned and deleted at teardown, with
a capacity refusal handled as back-pressure that leaves the
job queued rather than as a failure.

The phase exists for two reasons and the second is the more
important. The first is the integration itself. The second is
that D16 makes the ceiling advisory for one release *so that
exceedances are observed before they are refused*, and that
observation window is worthless without a consumer: between
phase 4 merging on 2026-08-17 and this phase being written on
2026-08-27, every claim that had ever existed on sfcbr was
created by a test and deleted by the same test. Phase 5 would
otherwise flip `CLAIM_ENFORCEMENT_HARD` on the strength of a
measurement period that measured nothing.

The plan is
[PLAN-scheduler-reservations-phase-04c-conductor-claims.md](PLAN-scheduler-reservations-phase-04c-conductor-claims.md),
and it deviates from the usual convention that a plan lives
with the code it plans: the plan is here, in the public
repository beside its master plan and its sibling phases, and
the implementation lands in private-ci. The reasoning is in
that plan's decision E1.

**Phase 5 — caller migration and hard ceiling.** Migrate the
three `Scheduler()` call sites per D11 (queue worker to the
claim-consuming path; API-side feasibility precheck;
admin capacity view), remove the legacy in-Python capacity
filtering, and flip the ceiling from advisory to hard one
release after phase 4 (D16).

*Correction (2026-11-04), from the phase 5 survey
([PLAN-scheduler-reservations-phase-05-callers.md](PLAN-scheduler-reservations-phase-05-callers.md),
What the survey found): two of this stub's three scope items are
stale and are discharged there.* First, there is no "API-side
feasibility precheck" to build and no "legacy in-Python capacity
filtering" to remove. `external_api/instance.py` is already a
claim-consuming admission point (it walks candidates calling
`place_instance()`, whose guarded UPDATE is the admission), so D11's
read-only-precheck caller never materialised; and the in-Python CPU,
RAM and disk filters in `scheduler.py` were rebuilt on 2026-08-14 into
ledger-aware pre-filters that read the same counters the guard draws
down — they are a cheap candidate prune, explicitly not the admission
decision, and removing them reintroduces the merge-CI guard-miss that
rebuild fixed. The real caller work is **de-duplicating** the one
placement walk now copied verbatim into `external_api/instance.py` and
`operations/node_inst_netdesc_op.py`, and removing the `Scheduler()`
construction from `admin.py` (whose capacity view phase 7a already
moved onto the typed columns). The hard-ceiling flip (`D16`,
`CLAIM_ENFORCEMENT_HARD`) stands, and is the phase's gated final step.

*Correction (2026-08-27):* "one release after phase 4" is the
wrong gate, and phase 4c replaces it. The advisory release
exists to collect calibration data, so what phase 5 waits on is
that data existing, not time elapsing. Phase 5 does not start
until phase 4c's observation record is written.

*Input from phase 00a's post-deploy observation (2026-08-27),
corrected 2026-08-29:* this paragraph used to say the load stage
"can discard nodes with far more room than the ones it keeps",
citing 8 of 60 observed decisions and 34 leaving a single
survivor. **That is withdrawn.** The load stage discards
nothing: `find_candidates()` extends its result with every
bucket's tier (`shakenfist/scheduler.py:741-756`), which is the
merge-CI single-candidate lockout fix `108a0cdbd` from
2026-08-15 -- twelve days before the observation. The counts came
from the `schedule have lowest cpu load` audit event, which
publishes the lowest bucket alone by construction; the full
ranking is in `schedule final candidates`. The finding also
quoted headroom weights for the nodes it called eliminated, and
a node only has a weight if it is in the returned list, so its
own evidence refutes it.

*Input from phase 7a (2026-10-25):* D11's rewrite of `admin.py`'s
capacity view onto the typed capacity columns has more to carry
than this stub assumed. Phase 7a adds two top-level keys to
`summarize_resources()`: `cluster_capacity` (the singleton's
counters and `unallocated_*`) and `excluded` (why each active
node is missing from `per_node`). The rewrite must keep both,
and 7a's functional tests in `test_nodes.py` fail if it does not.
7a deliberately left the endpoint's `Scheduler()` construction
alone so that the migration stays this phase's (7a's H7).

*Correction (2026-11-07), from the phase 5a survey:* this stub's
caller work landed as #4800 and the flip did not, so the flip is
now **phase 5a**
([PLAN-scheduler-reservations-phase-05a-hard-ceiling.md](PLAN-scheduler-reservations-phase-05a-hard-ceiling.md)),
and phase 5's own step 3 row is superseded rather than live. Three
of the things that row says are no longer true. There is no claim
stage to split out of `TRANSIENT_CAPACITY_STAGES`:
`CAPACITY_GUARD_STAGE` is the one stage every guard denial
publishes, node, cluster and claim alike, so the split means
introducing a stage rather than editing a frozenset. Those sets
have moved to `shakenfist/constants.py` and not
`external_api/base.py`, because a preflight abort records the same
classification on the instance (issue 4568) and `instance.py`
cannot import the API layer. And the create path refuses only
after the walk has tried every candidate, holding a dict of
per-candidate denials rather than one exception -- what makes a
403 well defined there is that the claim guard runs before either
node guard and is namespace-denominated, so it refuses on every
candidate or on none. Every line number in that row has also
drifted, because step 1 of the same phase moved the code.

*Correction (2026-11-14), from phase 5a's reading:* phase 5a spent
its window and **held** the flip, so the flip is now **phase 5b** and
5a owns the reading which gated it. Nothing above changes -- the
premises 5a corrected are still the corrected ones -- but 5b needs no
fresh survey of the enforcement contract, only a fresh measurement
window: its three step briefs are written in 5a's step plan and its
two contract decisions were confirmed before the gate was read.

What survives for phase 6 is real but weaker: `cpu_load_1`
measures activity rather than occupancy, so a node packed with
idle CI runners *ranks ahead of* a busier node with more room.
That is a mis-ordering, not a mis-elimination -- the emptier node
is still reachable, later in a list the caller walks only on
refusal. Phase 6 owns the ranking model and should decide
whether an activity metric belongs in it now that the capacity
counters supply an occupancy one. Detail and the withdrawn text
are in
[PLAN-scheduler-reservations-phase-00a-load-aware-ordering.md](PLAN-scheduler-reservations-phase-00a-load-aware-ordering.md).

*Not evidence for phase 6:* the recurring
`507 ... sufficient_idle_cpu` refusals in merge CI (#3772) come
from the admission stage, which runs before ranking and reads
the capacity counters. When it refuses every candidate no
ranking model would have helped, so that family belongs to
`PLAN-ci-cloud-sizing` and phase 6 should not adopt it.

**Phase 6 — affinity rework.** Binary soft affinity plus
hard require constraints, weighted-form deprecation mapping,
ranking precedence above load ordering (D6). Also takes the
decision D6 deferred: whether a soft affinity preference may
bid against a hard admission ceiling. Issue 3565 turns on
that decision and not on the ranking precedence, which
already landed as PR 3722 — see the D6 correction of
2026-08-16 in the phase 0 decisions document for the audit
trail and the three positions on offer. Phase 6 closes 3565
only if it picks one of them.

*Correction (2026-08-29), from the phase 6 survey: the
instruction below is discharged, and the mechanism is neither
of the two candidates it weighs.* A fully traced occurrence of
3565 was posted to the issue on 2026-08-26 -- after phase 4a
fixed #3813 on 2026-08-24, so from a cluster where the
spreader works. In it the candidate set had already collapsed
to **one node** before affinity was scored. The anti-affinity
instance scored that node -100, correctly, and placed there
anyway, because a scorer given one candidate has nothing to
do; and the half of the assertion that *passed* was the same
forced choice. So affinity was never consulted, in either
direction. It is not lost spreading and it is not affinity
losing a tiebreak. The phase 6 plan takes this as its finding
3 and closes 3565 on it. The superseded reasoning is kept
below because it is a fair account of what was known at the
time.

*Correction (2026-08-19, restated 2026-08-22):* there is now
a competing explanation for 3565, and phase 6 must rule it
out before claiming the flake. Issue #3813 (Bugs fixed,
below) showed the D13 demand clause refusing **every**
candidate on the CI hypervisors.

The 2026-08-19 wording of this correction said the create
then "places through a single forced candidate and the
affinity stage has nothing left to rank". Phase 4a's survey
established that this is not the mechanism: the P9 re-walk
iterates the same candidate list in the same order
(`external_api/instance.py:881-921`,
`operations/node_inst_netdesc_op.py:194-232`), so the
scheduler's ranking — affinity included — is preserved
exactly and the waived walk takes the top-ranked candidate.

What is actually lost is the **spreading**. Because the
clause can never pass, nothing makes the top-ranked
candidate less attractive to the next create in a burst, and
the ranking it competes against is `cpu_load_1 /
cpu_schedulable` from a metrics row up to 60 seconds stale.
A burst piles onto one node until a real allocation
dimension bites. That is a plausible contributor to 3565 —
soft affinity bidding against a candidate set skewed by
pile-up — but it is not "affinity is never reached", so
D6's three positions remain live rather than moot.
Establish which mechanism is operating **before** spending
phase 6's decision budget, now against the corrected
premise. Phase 4a fixes the clause, so phase 6 can measure
3565 on a cluster where the spreader actually spreads.

**Phase 7 — capacity diagnostics.** Failure-path verbose
diagnostic against the same snapshot, success-path drawdown
events, ceiling-rejection events (D9). Confirm CI triage
tooling reads the new events.

*Corrected by the phase 7 survey (2026-09-03):* the paragraph
above describes work which phases 3, 4, 4a and 6 had already
done, each shipping the diagnostics for its own behaviour
because a guard nobody can see the reasoning of is not
reviewable. The failure-path diagnostic exists at more depth
than D9 asked for (`scheduler.py:520-541` publishes a
structured per-node `dropped` map for every stage;
`instance.py:1253-1260` carries `failing_stage` and a
per-dimension detail below the guard). The drawdown event
exists (`instance.py:1284-1298`) though its release
counterpart carries only a node name. The ceiling-rejection
event exists (`instance.py:1145-1176`) though it lacks D9's
`shortfall` and is recorded on the instance. And the CI
triage tooling already reads the stage events -- built by
`PLAN-ci-cloud-sizing` phase 1, not by this plan -- but stops
above the guard, so a run in which every stage passed and the
guard refused everything reads as clean.

What the survey found actually missing is narrower and was
not visible from this stub: neither namespaces nor claims
have a REST events endpoint at all, so the claim accounting
D9 calls "the signal a workflow's declared footprint needs
revision" is written where nobody can read it -- including
phase 4c, whose observation record gates phase 5. The phase
is renamed accordingly; there is no diagnostic *mode* in the
tree and the phase plan's G1 decides there should not be one.
Detail in
[PLAN-scheduler-reservations-phase-07-diagnostics.md](PLAN-scheduler-reservations-phase-07-diagnostics.md).

*Phases 7a and 7b were added on 2026-10-20* from the operator's
question "have we completely missed implementing any form of
visibility for claims and node business in general in the
shakenfist command line UI?" A reading of `client-python` at
`d789e0b` against this repository at `ebc0f9772b` says yes,
with one exception. `sf-client namespace claim` covers the claim
CRUD surface in full, `used / limit` included. Nothing else this
plan publishes reaches the command line:

| What this plan publishes | Where an operator can read it today |
|---|---|
| Per-node ledger and measurements (`/admin/resources`: `cpu_committed`, `cpu_measured`, `cpu_hard_max`, `cpu_limit`, the `ram_*` and `disk_*` equivalents, the clamp flags, `cpu_committed_row_present`, `capacity_degraded`) | `curl` only. `apiclient.get_cluster_resources()` exists and has no CLI caller |
| The cluster claims ledger (`cluster_capacity`: `total_*`, `claimed_*`, `unclaimed_used_*`), which is what a claim create is refused against (`mariadb.py:28175`) | Nowhere. No endpoint reads the singleton |
| Every claim on the cluster | Nowhere. `mariadb.get_namespace_claims('')` lists them all and says this is "what a cluster-wide operator view wants" (`mariadb.py:29023`), but the only endpoint is per namespace, so an operator has to walk the namespaces |
| Namespace and claim events (phase 7, `namespace-events`, `namespace-claim-events`) | `curl` only. The client has neither verb |
| A claim's `peak_used_*`, the figure a caller sizing its next claim wants | `--output json` only |
| A hypervisor dropped from `/admin/resources` for an unreasonable queue length (`scheduler.py:1089`) | Nowhere. It is left out of `per_node` without a trace, so the busiest node in the cluster is the one a capacity view cannot show |

The only node-level command that tries, `sf-client node
resources`, reads the latest raw `resources` event rather than
the ledger, and is broken twice over: it indexes `[0]` before
checking for an empty result (`node.py:166`), and it reads
`event['extra']['resource']` with the literal key rather than the
loop variable (`node.py:174`, `:180`). That reading is from the
code alone; nobody ran it against a cluster.

Phase 4c's finding that "the claims mechanism works and the numbers
feeding it do not" is a sizing problem, and nobody can size what
they cannot see. Phase 5 makes claims binding. That makes the
blind spot worse, but it is not a dependency in either direction.

**Phase 7a — an operator-readable capacity surface.** The
server half: publish what the table above says nobody can read.

* The `cluster_capacity` singleton, published from the same read
  the claim guard makes. It goes in `/admin/resources` beside
  `per_node`, or on an endpoint of its own; the phase plan
  decides which, and why. Whichever it picks, the singleton's
  own counters are what gets published. They are not re-derived
  by summing claim rows. `summarize_resources()`'s comment at
  `scheduler.py:1053` already records why: a second ledger
  derived independently beside the real one is how the two
  come to disagree. A degraded read is flagged the way
  `capacity_degraded` is, so a zero can be told apart from a
  failure.
* An admin-only cross-namespace claim listing over the existing
  `get_namespace_claims('')`, filtered by `coverage_state` in SQL
  rather than in Python (the filter-pushdown rule).
* Hypervisors excluded from `per_node` are listed with the reason
  they were excluded, so they do not silently disappear.
* Capability tokens for each of the above. `cluster-resources`
  already covers the endpoint, but a client cannot tell "older
  server" from "nothing claimed" when a key is missing, and
  issue 4003 is the precedent for what happens when a client has
  to guess.
* A real `admin_resources_get_example` in place of the `{ ... }`
  at `external_api/admin.py:103`. 7b is the first client written
  against that body, and today the API reference documents
  nothing of it.
* Functional coverage asserting each new key's presence and
  type, on every cluster topology.
* The `sf-client` reader of each of the above, as a client-python
  step in this phase's own plan: the claims ledger on `node
  capacity`, a cross-namespace `claim list`, and the exclusion
  reasons in place of the "not reported" line 7b prints. 7a
  designs these response shapes, and the reader of a surface is
  its best test. A server surface that nobody can read is the
  gap these two phases exist to close (7b's D7).

*Corrected by the phase 7a survey (2026-10-25).* Three premises
above were wrong.

* Neither capacity guard *reads* the singleton. Both are guarded
  `UPDATE`s (`mariadb.py:27577-27586` for an unclaimed placement,
  `_claim_capacity_guard()` at `:28440` for a claim), and no RPC
  reads the row on demand, so 7a adds one. Both guards test
  against the same quantity, `total - claimed - unclaimed_used`,
  so 7a publishes that as the one headroom figure and pins it to
  both guards with a live-MariaDB test.
* The queue-length exclusion is one of five ways a hypervisor
  leaves `per_node`. The others are: not `active`, stale metrics,
  no metrics, and a failed metrics read. In the stale and empty
  cases the server reads `is_hypervisor` from the emptied metrics
  dict, so it cannot tell such a hypervisor from a network node.
* The `mariadb.py:28175` and `:29023` references above had
  drifted. They are now `:27577` / `:28440` and `:29296`.

The response shapes, the `/admin/claims` URL and the client pull
request order are decided in
[PLAN-scheduler-reservations-phase-07a-capacity-surface.md](PLAN-scheduler-reservations-phase-07a-capacity-surface.md),
H1 to H9.

**Phase 7b — capacity and claim views in sf-client.** This is the
client half. It lands entirely in `client-python`, so the phase
plan goes there too, following agent operation deadlines phase 6.
4b's plan lives here because half of 4b's work was this
repository's functional tests. Nothing in 7b needs 7a.

*Corrected by the phase 7b survey (2026-10-20):* this stub first
put 7a's client reader in 7b, gated on 7a's tokens. The phase
plan's D7 moves that work into 7a, whose plan designs the shapes
it reads.

*Corrected again on 2026-10-27:* 7a merged with that reader as its
deferred step 8, which needed 7b's `node capacity` to render
into. Rather than hold 7a open across a client phase, the reader
moved back to 7b as its last step, now that 7a's shapes are
fixed. The second bullet below is 7b's scope again.

* *Needs nothing from 7a:* a command that renders
  `/admin/resources` per node. The command name and its home
  (`admin` or `node`) are the phase plan's decision. Committed,
  measured, hard max and limit go side by side, because seeing
  which one binds is why the server publishes all four. The
  rule here is the same one `namespace claim` follows for
  `state` and `coverage_state`: they are never merged into one
  "used" column. The command must also show which nodes have no
  capacity row, which are clamped, and when the read was degraded.
  `node resources` is fixed or retired in favour of it. Add
  `namespace events` and `namespace claim events` verbs, gated on
  phase 7's tokens. Add `peak_used_*` to `namespace claim show`.
  Add daemon states, which `Node.external_view()` already
  returns, to `node show`.
* *Gated on 7a's tokens, and back in 7b:* the cluster claims ledger on
  the capacity view, showing total, claimed, unclaimed used and
  what remains claimable; a cross-namespace `claim list`; and the
  excluded hypervisors with their reasons.
* Unit tests per command, and a `docs/` page in `client-python`
  that phase 8's operator guide links rather than duplicates.

CI and the conductor track `client-python`'s `develop` (4b's D7),
so no release is cut here. Phase 8's single release covers 4b to
7b.

**Phase 8 — documentation.** Operator guide for claims and
capacity (including the two service classes and the
reconciler, read through phase 7b's commands rather than `curl`), developer-guide write-up of the guarded-UPDATE
idiom (D10), user-facing affinity migration notes.

This phase also owns **the client release**, added here on
2026-08-29 by phase 4b's D7. Phases 4b through 7 deliberately
cut none: CI and the conductor track client-python's `develop`,
so a release buys them nothing and would put a tag and a human
approval on each phase's critical path. An operator is a
different matter -- this phase's guide documents `sf-client
namespace claim`, which no released client has. So phase 8
cuts one release covering everything phases 4b to 7b accumulate,
and the guide must not merge claiming a command an operator
cannot install. That ordering is this phase's obligation and
nobody else's.

*Corrected by the phase 8 survey (2026-10-30).* The operator guide
this stub asks for already exists: `docs/operator_guide/scheduler.md`
carries the pipeline, the guarded admission, the claims with their
advisory status and two states, the cross-namespace listing, the
diagnosis path and the cluster ledger, and
`docs/operator_guide/database.md` carries the reconciler; phases 3 to
7a each wrote their part as they landed. The affinity migration notes
exist too, in `docs/user_guide/affinity.md`, written by phase 6. What
remains is narrower: the guide says in three places that `sf-client`
has no claim or events verbs, which has been false since 4b and 7b;
its diagnosis section is written against `/admin/resources` rather
than `node capacity`; the guarded-UPDATE idiom is documented only as
the scheduler's instance, never as a pattern (D10); the release notes
mention none of phases 3 to 7b; the glossary defines none of the
vocabulary; and the client release is overdue. The phase plan records
the survey and scopes the phase to those gaps.

**Phase 9 — push audit.** Run
the repository's pre-push audit over everything this plan
built, as a single body of work rather than one branch at a
time.

The audit template is written for a branch about to be
pushed, and this plan does not fit that shape: its phases
were pushed and merged one at a time over months, each
audited only against its own diff. Two classes of problem
survive that. The first is drift between phases -- a
convention followed in phase 2 and quietly abandoned by
phase 5, or documentation that was true when its phase
landed and was falsified by a later one. The second is
anything whose absence is only visible from the whole: the
capability string that phase 4 never advertised was found by
a passing question at close-out, not by any phase's own
review, and nothing in a per-phase audit would have caught
it. That defect is the reason this phase exists.

So the diff under audit is the plan's cumulative diff, not
`develop...HEAD`.

*Corrected 2026-11-28 by the phase 9 survey (F1).* This
section used to say that every wave-1 and wave-2 command in
`PUSH-AUDIT.md` naming `develop...HEAD` is rewritten to
`ea3c9bf63..develop` -- the commit immediately before phase 0
merged (`87a58a81e^1`, 2026-07-30) -- restricted to a path
list the phase plan pins. That instruction was written on
2026-08-25 and is superseded. On 2026-09-13 `PUSH-AUDIT.md`
gained a *What `$RANGE` means* section (`f445a9d31e`) which
rules the union out in terms: the range comes from the
`Merged` column, and "a plan with four merges gets four
passes, not one pass over a union that git cannot express".
The `plan-push-audit-phase` shared block agrees, and the
path list goes with it -- every range is a pull request from
this plan's own branches, so there is no unrelated work in
one to filter out. The audit therefore runs once per range
and pools the findings; phase 9's D1 is the range set, which
is thirty-one merge commits here plus two in `client-python`.
The audit also re-checks every code identifier
the developer guide's guarded-counter pattern section cites
(`docs/developer_guide/database_internals.md`, *Guarded counters for
finite resources*) against `shakenfist/mariadb.py`, because phase 5
changes the admission path those names describe and nothing else
keeps the prose in step with them.
Client-python has no `PUSH-AUDIT.md`. 4b's client range
predates the `plan-push-audit-phase` rule and is audited from
here, the way `PLAN-transient-capacity-refusals` phase 7 audited
its client retry. 7b applies the shared block's floor checklist
in its own pull request, and this phase cites that result
instead of re-running it.

Two adaptations follow from the range being months of merged
history rather than a pending branch:

* The management checklist's "commit history is clean" and
  "branch is up to date" items do not apply and are struck
  rather than ticked. Nothing here is rebaseable.
* Findings cannot block a push that already happened. They
  are triaged instead: anything security-critical or high is
  fixed in this phase, anything else is filed as an issue or
  recorded as Future work, and the phase records the triage
  rather than silently absorbing it.

Findings land as their own pull request, and the plan is not
complete until each is resolved or declined in writing here.
If the audit finds nothing, that is recorded in one sentence.

Run this last, after every other phase, so the documentation
the audit checks is the documentation the plan intended to ship
and the client surface it reviews is the final one.

### Audit of phases 00a to 8

Run 2026-11-28 over thirty-one in-repository merge ranges and one
in `client-python`, one pass per range and pooled. Twenty-one
ranges carry code, about 35,000 non-plan insertions; ten contain
nothing but plan files, because phase 0 was a decisions document
and phase 4c's code lives in `shakenfist/private-ci`. The record,
the per-lens reports and the disposition are in
[the phase plan](PLAN-scheduler-reservations-phase-09-push-audit.md).

**No blocking defect in production code.** The admission
transaction, its release mirror, the reconciler and the three claim
CRUD transactions are correct on every question put to them; the
guarded-`UPDATE`-first invariant holds on every path; the
authorisation is correct, including against a body-override attack
closed in three independent places; and all nineteen claims in the
developer guide's guarded-counter section are still true. The three
orphan defect fixes which belong to no phase row, and which no
phase review ever covered, are all still in place.

**Three places where one phase falsified another.** All three are
phase 5b's hard-ceiling flip, which was landed with a sweep for the
word "advisory". The sweep was thorough in
`tools/ci_headroom_report.py`, where it corrected six separate
sites. It could not see two paraphrases of the same fact that do
not contain the word: `docs/operator_guide/scheduler.md:1087` said
a claim exceedance was "a warning, not a refusal", four hundred
lines from its own heading "The ceiling is enforced", and
`docs/developer_guide/subsystem_internals.md:12` said hard claim
ceilings were "still to come", three hundred lines from "Claim
ceilings are enforced". Each page was correct when its own phase
edited it, so no per-phase review could have caught either. Graded
blocking and corrected in #5119, along with two `ARCHITECTURE.md`
sentences of the same kind that #5119's own review found.

**The defect this phase was created by is fixed; its mirror image
is not.** Phase 4 shipped the claims API without advertising
`auth: namespace-claims`. That string is now advertised and pinned
by a test — but nothing *reads* it: `client-python`'s five base
claim verbs gate on no capability, while two later claim methods in
the same file gate on their own tokens. The plan learned to publish
its contracts and not to consume them. Filed as client-python#464.

**Eight issues carry the advisory findings** — shakenfist#5110 to
#5116 and client-python#464 — covering unobserved cluster-CI skips,
a tenant disclosure asymmetry the plan's own later work draws the
opposite line on, `mariadb.py`'s size (this plan added 4,326 of its
34,127 lines, and the seam is self-labelled), published contracts
kept correct only by hand, the reconcile pass's missing retry,
duplicated helpers, and the ranking's missing held-room term.

**Two findings dissolved under a sweep**, which is the discipline
working rather than a null result: the triple-single-quote
convention was already broken eighteen times in the same file
before phase 0 merged, and the plan-citation-in-code backlog is 370
instances repository-wide across at least five plans, already
tracked by `tools/check-plan-phase-references.py` with a stated
remedy. Neither is this plan's defect.

**One lens contradicted another.** A reschedule publishing a claim
refusal as transient was reported blocking and withdrawn: a move
skips the claim guard entirely (`shakenfist/mariadb.py:30643`), so
no claim-stage denial can arise on that path, which two tests pin.
The site read as a defect, so the audit records why it is not, and
#5119 added a comment there saying so.

**Five corrections were made at their source**, the largest being
that this section's own range instruction had been superseded by
`PUSH-AUDIT.md`'s range rule a month after it was written. Also:
the guarded-counter re-check this section asked for was unnecessary
for the reason it gave, because that section documents the
primitive rather than the enforcement policy the flip changed; and
the ER_CHECKREAD invariant is not invisible to CI, being asserted
directly on mocks and exercised against a MariaDB 11.8 runner whose
script refuses to run without snapshot isolation on.

## Dependencies on other plans

- **[`PLAN-sql-pushdown-filtering`](https://github.com/shakenfist/shakenfist/blob/7ef62db1f0f04bf2f9a9489376b785368917a8be/docs/plans/PLAN-sql-pushdown-filtering.md) (retired) is the
  existing precedent**
  and pattern for SQL-side filtering. The reservations work
  applies that same rule to a new domain (scheduling decisions)
  rather than extending it. No hard ordering dependency, but
  phase 0 should read the pushdown plan's decisions document
  before deciding the conditional-INSERT shape so the two
  approaches stay coherent.
- **[`PLAN-per-host-resource-reservations`](https://github.com/shakenfist/shakenfist/blob/7ef62db1f0f04bf2f9a9489376b785368917a8be/docs/plans/PLAN-per-host-resource-reservations.md) (complete,
  retired) is landed
  groundwork.** It generalised phase 00a's cluster-global
  reservation knobs into per-host settings:
  `NODE_RAM_RESERVATION_GB`, `NODE_CPU_RESERVATION_THREADS`
  (thread-denominated — a semantics change from 00a's cores)
  and `NODE_DISK_RESERVATION_GB` (which took over
  `MINIMUM_FREE_DISK` and is published as a
  `disk_reservation_gb` node metric, so remote evaluators
  judge a node by that node's own reservation rather than
  their local config). The reservations table's
  effective-capacity query must subtract these published
  per-host reservations; conceptually this plan extends the
  same "capacity the scheduler may not use" idea from static
  per-host configuration to dynamic per-claim rows.
- **[`PLAN-remove-primary`](https://github.com/shakenfist/shakenfist/blob/d77df881dc3ecfb2f98c6aa5aae662fc669c5716/docs/plans/PLAN-remove-primary.md) does not block this plan** and this
  plan does not block [`PLAN-remove-primary`](https://github.com/shakenfist/shakenfist/blob/d77df881dc3ecfb2f98c6aa5aae662fc669c5716/docs/plans/PLAN-remove-primary.md). They are
  compatible by design — the reservations-via-DB-atomicity
  shape was chosen specifically to avoid adding a new
  critical-path role that [`PLAN-remove-primary`](https://github.com/shakenfist/shakenfist/blob/d77df881dc3ecfb2f98c6aa5aae662fc669c5716/docs/plans/PLAN-remove-primary.md) would then
  have to undo.
- **OpenTelemetry instrumentation (not yet drafted) would
  inform phase 0** by giving real numbers for current
  scheduling latency and contention. If OTel lands first, use
  it. If not, phase 0 includes a one-off benchmark of the
  current scheduler under contention as input to the
  conditional-INSERT vs SELECT-FOR-UPDATE choice.
- **The future content-aware placement work** in the
  blob-storage roadmap is a natural successor — reservations
  that carry workload context (blob affinity) are the
  substrate. Out of scope here; phase 0 should consider how
  the schema choice today would or wouldn't compose later.

## Agent guidance

### Execution model

All implementation work is done by sub-agents, never in the
management session. The workflow mirrors
[`PLAN-remove-primary.md`](https://github.com/shakenfist/shakenfist/blob/d77df881dc3ecfb2f98c6aa5aae662fc669c5716/docs/plans/PLAN-remove-primary.md) and `PLAN-sticky-transfers.md`: plan
in the management session, spawn a sub-agent per implementation
step, review in the management session, fix or retry, commit
when satisfied.

This work touches the instance-create hot path and a piece of
infrastructure (atomic capacity claim) that is hard to retrofit
once committed. Sub-agents working on phases 0-2 should be
skewed toward **opus at high effort** because the schema and
atomicity-model choices are costly to undo. Phases 4-8 are more
mechanical and can use lower-effort sub-agents.

### Planning effort

The master plan itself is **medium effort** — it's a
placeholder converging on a direction. Phase 0 (research and
decisions, including the affinity simplification decision and
the generic-vs-specific reservation table decision) is high
effort. Subsequent phases will be re-evaluated once phase 0
lands.

### Step-level guidance

Each phase plan should include a step table in the same format
as [`PLAN-remove-primary.md`](https://github.com/shakenfist/shakenfist/blob/d77df881dc3ecfb2f98c6aa5aae662fc669c5716/docs/plans/PLAN-remove-primary.md), with effort, model, isolation, and
brief columns.

### Management session review checklist

Standard checklist from [`PLAN-remove-primary.md`](https://github.com/shakenfist/shakenfist/blob/d77df881dc3ecfb2f98c6aa5aae662fc669c5716/docs/plans/PLAN-remove-primary.md), plus:

- [ ] The atomicity guarantee is exercised by a concurrent-
      scheduling test, not just asserted in docs. Two
      simultaneous batch reservations against a tight cluster
      must produce a consistent outcome.
- [ ] The reaper's behaviour against an abandoned reservation
      is exercised end-to-end, not stubbed.
- [ ] Per-rejection audit logging in diagnostic mode produces
      the same depth of detail as today's scheduler did by
      default. Operators must not lose the ability to debug a
      failed schedule, even if they have to ask for the detail
      explicitly.
- [ ] The affinity behaviour after the model rework is
      documented in terms a user can read, with a clear
      migration note if the existing weighted form is changing
      or being removed.
- [ ] Object cleanup (`hard_delete()`) accounts for
      reservation rows owned by a deleted instance.
- [ ] mypy coverage for the new scheduling primitive is at
      least as good as today's scheduler, ideally better.

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* Scheduling decisions are atomic with respect to capacity:
  two concurrent batch creates against a tight cluster cannot
  both succeed when only one batch fits.
* The "schedule N, fail on N-1" pattern is no longer
  reachable for batch creates. Either the whole batch is
  reserved up front or it fails up front.
* The three materialised capacity tables are the single source
  of truth for admission, and drift between them and ground
  truth is corrected by the reconciler without operator
  intervention. (Phase 0 replaced the per-decision reservations
  table with counters; see the Execution preamble.)
* The existing in-process `Scheduler()` callers are gone (phase
  5), or explicitly justified for staying on the old shape with
  a documented reason.
* A batch-create API was deferred out of this plan by D8. The
  "schedule N, fail on N-1" pattern is addressed instead by
  atomic per-create admission plus a namespace claim covering
  the batch, which is what the conductor does (phase 4c).
* The affinity model is either preserved as today, simplified
  to the binary-soft form, or removed — with a clear documented
  rationale and a migration note for the user-facing API.
* Per-rejection audit logging in diagnostic mode produces
  detail at least equivalent to today's default. The
  day-to-day audit log is shorter than today's by design.
* The D13 demand clause admits placements on a node that has
  real room for them, at every node size this project supports
  — or it has been deliberately retired. **Met by phase 4a**,
  which asserts admission on an idle node at every one of 16
  node sizes (clause-level) and at every one of five instance
  sizes on the smallest node size the CI fleet runs
  (behavioural); issue #3813 closes once that phase's soak has
  been observed.
* An operator can answer "how full is each node, which ledger is
  binding, and who has claimed what" from `sf-client` alone,
  without `curl` or `--output json` (phases 7a and 7b).
* `pre-commit run --all-files` passes.

### Future work

- **Generic resource-claim primitive.** If phase 0 chooses to
  keep the reservation table instance-scheduling-specific,
  later work may want to extend it to other finite resources
  (floating IPs, VXLAN IDs, network IDs). Out of scope here;
  the phase 0 generic-vs-specific decision should leave a
  comment about which way to extend.
- **Hold-until-fittable batch creates.** If the batch-create
  API ships as all-or-nothing, a later iteration could add a
  queue for batches that don't fit right now but might once
  other reservations expire or consume. Useful for CI burst
  smoothing.
- **Content-aware placement.** Reservations that carry blob
  affinity intent slot into the broader blob-storage roadmap.
- **Reservation-aware autoscaling signals.** A persistent
  reservation backlog (batches waiting on capacity) is a real
  scale-out signal an external system could consume.
- **Network bandwidth as a scheduling input.** Today's
  scheduler considers CPU, memory, and disk capacity but not
  ingress / egress bandwidth. With the smeared-carrier model
  from `PLAN-network-carrier-model`, network bandwidth on
  carrier nodes becomes a meaningful constraint — a carrier
  hosting many high-traffic networks can saturate its NIC
  while showing plenty of CPU / RAM / disk headroom. Worth
  *tracking* as a reservation dimension (so placement can
  avoid worsening hot spots) even if actively *limiting*
  network throughput is out of scope (rate-limiting at the
  hypervisor is operationally complicated and probably not
  worth the effort versus capacity-aware placement). Out of
  scope here pending the carrier model and OpenTelemetry
  measurements; revisit once those land.
- **Real host load and node-role awareness as scheduling
  inputs.** CPU admission today counts only allocated VM vCPUs
  (times `CPU_OVERCOMMIT_RATIO`, default 16), so it almost never
  rejects a node, and the only real-utilisation signal is a
  `math.floor(cpu_load_1)` tie-break. This ignores three things:
  (a) actual CPU utilisation; (b) the service load a combined
  network / database node carries — neither `is_network_node`
  nor `is_database_node` is consulted anywhere in
  `scheduler.py`, and there is no CPU analogue of
  `RAM_SYSTEM_RESERVATION`; and (c) heterogeneous core counts,
  because the `floor()` quantisation collapses every sub-1.0
  node into a single uniform-random bucket. Observed on sfcbr
  2026-07-17: a CI burst stacked three 16 GB VMs onto the
  12-core network+DB node (load ~15) while two idle 24-core
  nodes sat ~90% free. Cheapest high-value change is to rank by
  **load-per-core** instead of `floor(raw load)`, which fixes
  both the bucket collapse and the heterogeneity blindness in
  one move; the fuller fix de-weights infra-role nodes and/or
  adds a CPU service reservation. These are soft-preference
  ordering inputs, so they should compose with the reservation
  model's ORDER BY / tie-break surface (open questions 6-7)
  rather than being bolted on as a parallel heuristic. Diagnose
  with `tools/sfcbr-capacity.sh` in the 33fl repo (per-node
  load-per-core plus infra-role tags). **Status: delivered as
  phase 00a** (load-per-core ordering, coarse buckets to
  preserve burst spreading, core-denominated system
  reservations for the OS and infra-role daemons, headroom-
  weighted selection, CPU topology tracking, and a measured
  overcommit default); the reservation knobs were subsequently
  generalised per host by
  [`PLAN-per-host-resource-reservations`](https://github.com/shakenfist/shakenfist/blob/7ef62db1f0f04bf2f9a9489376b785368917a8be/docs/plans/PLAN-per-host-resource-reservations.md) (retired; see
Dependencies).
- **Demand-based adaptive overcommit (the learning loop).**
  The end-state sketched in open question 13: each node's
  expected demand-per-vCPU is *learned* from observed
  `cpu_load_1 / cpu_total_instance_vcpus` over time, probably
  tracked per namespace (a CI namespace learns ~0.8-1.0 per
  vCPU; a namespace of idle pet VMs learns ~0.05), with
  damping, floor / ceiling clamps, and a bias toward
  recent-window *max* rather than mean because correlated
  bursts are the failure mode that matters. The learned
  estimate replaces the static demand constant that phase 00a
  ships and feeds the expected-demand field on reservation
  rows (if phase 0 adopts it). Validate the model offline
  first — an analysis report over recorded sfcbr metrics —
  before anything trusts it in the placement path.
- **Nothing treats a capacity refusal as transient.** A create
  that finds no node with capacity fails immediately with a
  507, even though in CI the capacity it wanted frees within
  minutes as other tests delete their instances. This plan
  makes admission correct and race-free; it does not make a
  full cluster not-full, so a suite that bursts past cluster
  capacity still fails rather than waits. Where the retry
  belongs is undecided: the client SDK (`client-python`), the
  CI base class (`shakenfist_ci`), or server-side admission
  queueing — the hold-until-fittable bullet above is the
  server-side end of the same question, but scoped to batch
  creates only. Deliberately *not* bundled with phase 3: a
  retry would mask whether atomic admission actually reduced
  the failure rate, so this should wait until issue #3772 has
  soak data from a `develop` carrying that phase. **That soak
  data now exists** -- the ci-cloud-sizing phase 2 baseline and
  a 2026-09-08 journal reading of six post-#4106 failing runs --
  and it says atomic admission did what it promised: every
  refusal reconciled exactly with the ledger, and the ledger was
  genuinely full on the node the create was pinned to. The retry
  question is therefore answered and owned by
  [A capacity refusal is transient](PLAN-transient-capacity-refusals.md):
  suite first (informed by `/admin/resources`, and reported),
  client second, server-side queueing third. That plan's phase 5
  has since measured the waits, over two windows, and the answer
  is no -- **D8 is confirmed by measurement, not reversed.** The
  second window found three waits, the longest 290.83 s against
  the 420 s deadline, and the rule's middle-ground default
  selected Abandon rather than one of Abandon's own clauses, as
  [phase 5's *What phase 6 inherits, after the second reading*](PLAN-transient-capacity-refusals-phase-05-queue-decision.md)
  records. D8 rejected hold-until-fittable on state-surface
  grounds; the measurement agrees for a different reason -- there
  was not enough waiting in CI to pay for a queue.
- **CI tier topology and sizing as a capacity consumer.** On the
  `Debian 12 tier` -- the shape this reading was taken on -- the
  lane ran three "hypervisors", of which `primary` was also the
  network *and* database node and `sf1` also a database node. With
  `NODE_CPU_RESERVATION_THREADS=4` each had a `cpu_schedulable` of
  1-2, so at the default overcommit `limit_cpus` was 3 and three
  1-vCPU instances filled a node — while the suite runs at stestr
  concurrency 5 and several of the tests that fail this way use
  `force_placement`, which by construction cannot fall back to
  another node. That arithmetic no longer describes the live lane:
  the sizing plan's phase 4 reshaped the tier to three 6 vCPU
  nodes publishing 24 schedulable vCPU, and it is now named
  `Debian 13 tier`. See
  [the CI cloud sizing guide](../developer_guide/ci_cloud_sizing.md)
  for the current per-node figures rather than a copy of them
  here. The per-host
  reservations are arithmetically right; they just make an
  already small cluster genuinely small, which is why the
  role-awareness work landed in phase 00a made these failures
  *more* likely rather than less. Open questions, none of them
  scheduler code: whether infra-role nodes should host
  instances at all in CI, whether the tier needs a fourth
  node, and whether suite concurrency should be denominated in
  cluster capacity rather than runner cores. Tracked with the
  bullet above under issue #3772. The 2026-09-08 reading confirmed
  this paragraph in detail: all ten post-#4106 refusals were pinned
  creates onto `primary` or `sf1` at `committed == limit == 3`, with
  `sf2` and the cluster not full. The topology answer is
  ci-cloud-sizing phase 4's; the transient-refusal answer is the
  plan linked above.
- **The demand clause is pure overhead on small nodes.** In the
  same six runs, 114-140 `schedule candidate refused by capacity
  guard` events per run were **100% demand-only** -- the bound is
  `0.75 x cpu_schedulable`, which is 0.75 on a 1-thread node
  against a `cpu_load_1` near 3 -- and every one was waived on the
  second walk, so roughly 40% of creates paid two guarded
  transactions at the busiest moment of the run. Never a 507 (the
  waiver works), but it doubles admission load exactly when it
  hurts and it makes the guard-refusal census read as alarming.
  Waiving or rescaling the clause below some `cpu_schedulable` is a
  one-line change to phase 4a's clause; it belongs to this plan
  because the load it saves is this plan's to measure.
- **Node-scoped claims.** Considered on 2026-09-08 for the pinned
  CI creates and declined for that use (the transient-refusals
  plan's open question 5 has the reasoning: it closes only the
  small window between "the node has room" and "my create landed",
  at the cost of a second ledger dimension on every capacity row
  and a claim-reading pre-filter, before phase 5 has decided what
  enforcement means). The use that would justify it is an
  operator's: a lame-duck or evacuate lifecycle (#1364) needs to
  know there is room on the destinations before it starts moving
  instances, and so does a live migration. Design it then, against
  the claims as they stand after phase 5, not before.

### Bugs fixed during this work

This section should list any bugs we encounter during
development that we fixed.

* **The D13 demand clause was arithmetically unsatisfiable on
  small nodes** (issue #3813, found 2026-08-19 during merge CI
  triage of run 32227047799; fixed by phase 4a). The clause
  compared a per-request charge against a per-node budget --
  `cpu_load_1 + expected_demand + demand_add <=
  SCHEDULER_TARGET_LOAD × cpu_schedulable`, where the budget is
  denominated per schedulable thread and `demand_add` per
  requested vCPU. At the seed constants a node needed 3.34
  schedulable threads before it could admit a 1-vCPU instance at
  zero load, so the CI hypervisors (`cpu_schedulable: 2`)
  refused every candidate, every time, on demand alone. The P9
  waiver then admitted anyway, so the visible cost was two
  candidate sweeps per create and a spreader that never
  operated, rather than a failed create.

  Two causes, both fixed. The seed constant was transcribed from
  the wrong row of the 00a-1 measurements -- 2.5 is that
  appendix's allocated-vCPUs-per-thread packing figure, while its
  demand-per-vCPU row reads 0.12-0.35 steady with a ~0.6 burst
  peak -- so `SCHEDULER_DEMAND_PER_VCPU` is now 0.6. And the
  clause itself now compares only the node's existing state,
  leaving `demand_add` to accumulate in `expected_demand` for the
  next decision, which is the only form satisfiable at every
  combination of node size and instance size. Two live tests pin
  the property -- a clause-level sweep over 16 node sizes, and a
  real admission at each of five instance sizes on a two-thread
  node -- which between them fail 54 of those 80 combinations
  against the pre-fix code. They are deliberately not one
  80-cell grid: the clause no longer takes the placement's
  charge, so sweeping instance size against it would evaluate
  one expression five times and claim evidence it did not
  produce.
* **KSM metrics were never published** (pre-existing, found by
  the phase 00a code review): the resources daemon's KSM block
  skipped every sysfs file (trailing-newline filter), used a
  literal `'memory_ksm_{ent}'` key (missing f-prefix), and
  re-read an exhausted file handle so the swallowed ValueError
  hid it all. No `memory_ksm_*` field had ever reached
  `node_metrics`.
* **ZeroDivisionError on metrics rows lacking `memory_max`**
  (pre-existing, found by the same review): the KSM overcommit
  admission check divided by `memory_max` with no guard, so a
  partially-written hypervisor row crashed `find_candidates()`
  instead of excluding the node with a recorded reason.

### Documentation index maintenance

When creating a new master plan from this template, update the
following files in `docs/plans/`:

* **`index.md`** — add one row to the *Master plans* table.
* **`order.yml`** — add an entry for the new master plan.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work
you intend to do aligns with that plan.
