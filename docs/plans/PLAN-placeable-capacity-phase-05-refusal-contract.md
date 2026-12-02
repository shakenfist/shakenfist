# Placeable capacity phase 5: the refusal contract

## Prompt

Before responding to questions or discussion points in this
document, explore the shakenfist codebase thoroughly and ground
your answers in what the code actually does today. Do not
speculate when you could read instead. Flag uncertainty
explicitly.

This is phase 5 of `PLAN-placeable-capacity.md`. Read that master
plan's "Phase 5: the refusal contract" section first, its `S1`,
`G5`, `G6` and `G7` requirements, and its *What a hold promises,
and what it does not* section. Read phase 4's plan
(`PLAN-placeable-capacity-phase-04-holds-lifecycle.md`) `D4`, `D5`
and `D7`: this phase changes a refusal contract phase 4 shipped on
2026-12-01, and `D5`'s reasoning about where a refusal reason rides
is the thing `D5` of *this* plan argues with. Read
`PLAN-transient-capacity-refusals-phase-04-retry-after.md` `D28` and
`D31`, which are why `capacity_error()` mutates a response rather
than passing fields into `sf_api.error()`, and why `Retry-After` is
a fixed 15 rather than a computed horizon.

**Several plans number their decisions `D`-something, and the
numbers collide.** In this file, a bare `D`*n* is a decision of
*this* phase plan. A decision of
`PLAN-placeable-capacity-phase-00-decisions.md` is written
"phase 0's `D7`". A decision of
`PLAN-placeable-capacity-phase-04-holds-lifecycle.md` is written
"phase 4's `D5`". A decision of shakenfist/private-ci's
`PLAN-placeable-claims` phase 0, which the master plan calls the
brief, is written "the brief's `D2`". A decision of
`PLAN-transient-capacity-refusals-phase-04-retry-after.md` is
written "transient-capacity-refusals `D28`".

Citations below are into `develop` at `1e4deca8aa` unless stated
otherwise.

## Planning effort

High, as the master plan specifies (`PLAN-placeable-capacity.md`,
"Phases 3, 4 and 5 change what the ledger and the admission guards
do, and are high effort"), and the review effort is high too. This
phase changes two published contracts — the claim 507 and the hold
409 — on the path every claim and every held create takes, and one
of those contracts is a day old. The correctness question is not
whether the fields appear but whether `transient` tells the truth,
because a client that reads `transient: false` on a refusal a wait
would clear will not retry something a retry fixes. That is the
harm the whole classification exists to prevent.

## Scope

In:

1. File the issue for the claim-refusal contract gap. The master
   plan makes this phase 5's first task and says why it was not
   filed earlier: so that it is written against the design this
   phase ships (`PLAN-placeable-capacity.md:925-929`).
2. Give claim refusals the `stage`/`transient`/`Retry-After`
   contract that instance creates already have (`G7`, `S1`):
   `_claim_refusal()` in `shakenfist/external_api/auth.py:2276`
   today returns a bare `sf_api.error()` with the per-dimension
   detail folded into prose.
3. Classify a booking refused by held room alone under
   `capacity_held` and a mixed one under `capacity_guard`, which is
   the booking-path counterpart of what phase 4's `D4` did for
   creates, with **one** classifier rather than a second copy.
4. Add the held-create refusal fields (`G7`): a create that named a
   hold and was refused says so, names the hold, and says the hold
   was retained.
5. Make the held create's refusal honest about `transient`, which
   requires plumbing the per-node dropping stage out of the
   scheduler rather than leaving it in events. `D5` argues this at
   length; it is the decision most likely to be disagreed with.
6. Give the two claim refusals whose own prose says "please retry"
   a `Retry-After`, and close the audit-test gap that let them be
   retryable with no header (`D7`).
7. The documentation and OpenAPI declarations those changes make
   wrong.

Out, with reasons:

- **Changing any existing refusal's status code.** `claim_capacity`
  stays a 507 even though the create path publishes the analogous
  `capacity_claim` as a 403. `D3` argues it.
- **Naming an implicit hold in a refusal body.** `D6`.
- **The preflight abort publishing `capacity_guard` for a
  claim-only or held-only walk.** It is the master plan's own
  Future work (`PLAN-placeable-capacity.md:818-828`) and it is a
  different gap: the stage recorded is wrong, not missing.
- **`summarize_resources()` netting holds out** (`G8`). Not a
  refusal.
- **shakenfist#5128**, instance events publishing per-node capacity
  figures outside the denial path. Adjacent — it is about the same
  figures — but it is an event-disclosure question with its own
  issue and its own work already in flight, and this phase changes
  no event.
- **shakenfist#5139**, the `book_claim_holds` InnoDB deadlock
  flake. Phase 4's output, recorded as Future work by this phase's
  close-out commit; a database-tier retry question, not a contract.
- **The deprecated weighted affinity form, and the client verbs.**
  Phase 6.

## What the survey found

Surveyed against `develop` at `1e4deca8aa`, with the brief read at
`/home/mikal/src/shakenfist/private-ci/docs/plans/PLAN-placeable-claims-phase-00-decisions.md:2868`.

**The central premise holds.** `_claim_refusal()`
(`shakenfist/external_api/auth.py:2276-2293`) still returns
`sf_api.error(status, message)` with no `stage`, no `transient` and
no `Retry-After`, and `_claim_dimension_detail()` (`:2254-2273`)
still folds the per-dimension figures into the message as
`"dim (limit L, used U, requested R)"`. The body today is
`{"error": "<msg>: <detail>", "status": <code>}` and nothing more.

**No open issue tracks it.** #4207 is closed (2026-10-29), and it
only ever addressed the instance side. A search of open issues for
the claim refusal contract returns nothing. The requirement is live
and untracked, exactly as `S1` says.

Findings that change this phase's scope:

- **`F1`. Two of the three tasks this section once carried are
  done.** The claim-denial split out of the transient stages
  shipped as `CAPACITY_CLAIM_STAGE` (`shakenfist/constants.py:335`)
  and `claim_capacity_error()`'s 403
  (`shakenfist/external_api/base.py:302-401`), used by instance
  create at `shakenfist/external_api/instance.py:1832-1839`. The
  master plan already records this (`:517-524`). Separately,
  "a preflight abort records its stage on the instance error" is
  shipped: `shakenfist/operations/node_inst_netdesc_op.py` raises
  `LowResourceException(..., stage=CAPACITY_GUARD_STAGE)` (issue
  4568). Both are dropped from this phase.
- **`F2`. `G7`'s first clause is already half shipped.** "A hold
  that cannot be booked is a 507 naming the shape and stage" is
  true for the scheduler-stage refusal:
  `_hold_placement_refusal()` (`auth.py:2850-2873`) publishes it
  through `capacity_error()` with the shape index appended, pinned
  by `shakenfist/tests/external_api/test_claims.py:1109-1116`. What
  remains is the two database-tier booking refusals,
  `claim_capacity` and `node_capacity`, which still go through
  `_claim_refusal()` as prose 507s (`auth.py:2208-2213`, `:2959`),
  and the plain `capacity` refusal on claim create and growth.
- **`F3`. `G7`'s held-create clause contradicts what phase 4
  shipped**, and the contradiction is load-bearing rather than
  cosmetic. `G7` says a held create refused on a live check gets
  that check's stage, `transient: true` and `Retry-After: 15`.
  Today, if the hold's node is dropped from the candidate list and
  others survive, the answer is a **non-transient 409** with
  `reason: node_not_a_candidate`
  (`shakenfist/external_api/instance.py:1699-1706`, token at
  `:851`, message at `:861-863`), pinned by
  `test_a_hold_on_a_node_the_filters_dropped_is_not_a_507`
  (`shakenfist/tests/test_external_api.py:1981`). Phase 4's comment
  at `instance.py:840-847` gives the reason, and it is a good one:
  *"a node is absent from that list for affinity, for a live check,
  for queue depth or because it left service -- a token saying
  'affinity' when it was idle memory would be a lie a caller would
  act on."* `D5` takes this up.
- **`F4`. The scheduler knows the per-node dropping stage and
  throws it away.** `_log_and_raise_on_error()`
  (`shakenfist/scheduler.py:1404-1440`) is handed a `dropped` dict
  of node to reason at every stage and publishes it as an event
  extra only; `find_candidates()` (`:1442-1468`) returns the
  ordered candidate list alone. So the handler genuinely cannot
  name the stage today — which is a fact about the plumbing, not
  about the information.
- **`F5`. `find_candidates()` has four production call sites**, two
  in `shakenfist/external_api/instance.py` (`:1645`, `:1647`) and
  two in `shakenfist/operations/node_inst_netdesc_op.py` (`:206`,
  `:273`). A signature change is tractable. **Corrected during `5b`:
  four is the count for `find_candidates()` alone, and a change to
  what the walk returns reaches six, because
  `find_candidates_for_shapes()` has two production callers of its own
  -- `shakenfist/namespace_claim.py:483` and
  `shakenfist/external_api/placement.py:388`. The survey counted the
  wrapper's callers and not the wrapped function's.**
- **`F6`. Two renderers, two vocabularies.**
  `_claim_dimension_detail()` renders
  `limit`/`used`/`requested`; `claim_capacity_error()` renders
  `shortfall` as "over on X by N" and publishes a `dimensions`
  array of `dimension`/`limit`/`used`/`shortfall`
  (`base.py:345-370`). `D2` decides what "one renderer" means
  here.
- **`F7`. Two retryable 503s carry no `Retry-After`.**
  `no_cluster_capacity` and `conflict` have messages ending "please
  retry" (`auth.py:2227-2229`) and are 503s with no header.
  `base.py:149-152` documents this as deliberate for claim
  refusals. `test_retryable_error.py:156` records that a status
  read from a mapping like `CLAIM_REFUSAL_STATUS` is invisible to
  its audit, which is why the inconsistency survived. `D7`.
- **`F8`. The capability token already exists.**
  `claim-shape-holds` is advertised at
  `shakenfist/external_api/app.py:520-530` and pinned by
  `shakenfist/tests/external_api/test_root.py:53,149-151`. `G5`
  allows one token for `A`, so this phase mints none (`D8`).
- **`F9`. No test asserts `stage`, `transient` or a header on any
  claim create, claim update or book-holds 507**, because none
  exists. `test_claims.py:582-610` asserts the message substring.
  `test_response_headers.py` will fail a new `Retry-After` site
  that is not declared in its table and in the operation's OpenAPI
  block.

**Corrections made at source.** The master plan's phase 4 Execution
row said `In progress` with `Merged` = `—` although #5154 merged as
`c9615ab0ad` on 2026-12-01, and `docs/plans/index.md:128` carried
the matching `4 of 8`. Both are corrected by this phase's close-out
commit, which is the commit before the one that adds this file.
Nothing else in the phase 5 section was false: the master plan had
already corrected itself about the third task and about #4207, and
`F1` through `F9` above are additions rather than contradictions. The
one real conflict, `F3`, is between the master plan's `G7` and
phase 4's shipped code, and `D5` resolves it in this plan rather
than by editing `G7` — a requirement the plan has consciously
decided to meet differently is not a stale claim to silently
rewrite.

## Decisions

### `D1`. The issue is filed first, and describes what this phase ships

The master plan makes filing it task one and says why
(`:925-929`). Written now, before the code, it would describe an
aspiration; written after, it would be a changelog. So it is filed
as step `5a`, after this plan is approved and before any code
moves, and it states the design `D2` to `D8` fix. It carries the
dimension table from the survey above — what a caller can and
cannot tell apart today — because that is the part a reader needs
and the part that took the work.

The issue is the tracker the master plan's `S1` asks for; it is
closed by the pull request that lands this phase. It was filed as
[#5173](https://github.com/shakenfist/shakenfist/issues/5173).

### `D2`. One `dimensions` shape, built once; two sentences

`F6` found two renderers with different vocabularies, and the
survey's reading was that one should be picked. That is half right.

The sentences should differ, and deliberately. A claim-create
refusal tells an operator that the *cluster* would not promise what
they asked for, and limit/used/requested is the triple that says
why. A create refused by its own claim tells a tenant they are over
their declared ceiling, and the shortfall is the number they act on.
Collapsing those into one sentence serves neither reader.

What must not differ is the machine-readable array. So:

- One function builds the published `dimensions` entries for every
  capacity refusal in the API, and it decides which entries are
  reportable (`exceeded` where the reply says, the whole set where
  it does not — `_claim_dimension_detail()`'s existing rule, which
  exists because a refusal with no exceeded dimension means the
  read-back after the rollback could not reconstruct it).
- Each response's sentence is derived **from that published array**,
  not from the raw reply. A sentence therefore cannot name a
  dimension the array omits, nor omit one it names.

That second clause is the invariant, and it is falsifiable: for
every refusal fixture, the set of dimension names in the message is
the set of `dimension` values in the body. A test asserts it.

### `D3`. Stages per claim refusal reason, and no status code moves

The claim refusal reasons and what this phase publishes for each:

| Reason | Status | Stage | `transient` | `Retry-After` |
|---|---|---|---|---|
| `capacity` (create or grow) | 507 (unchanged) | `capacity_guard` | true | 15 |
| `claim_capacity` | 507 (unchanged) | `capacity_claim` | false | none |
| `node_capacity` | 507 (unchanged) | `capacity_held` or `capacity_guard` per `D4` | per stage | per stage |
| `no_cluster_capacity` | 503 (unchanged) | none | — | 15 (`D7`) |
| `conflict` | 503 (unchanged) | none | — | 15 (`D7`) |
| `exists`, `below_usage`, `not_active`, `not_found` | unchanged | none | — | none |

Three things in that table are decisions rather than readings.

**`capacity` is `capacity_guard` and transient.** It is the
aggregate cluster guard on claim creation and growth: the cluster
does not have the room to promise this claim *right now*, and a
sibling namespace's delete returns it. That is what
`capacity_guard` already means on the create path, and it is
already in `TRANSIENT_CAPACITY_STAGES`
(`shakenfist/constants.py:376-398`). No new stage.

**`claim_capacity` keeps its 507 and is not moved to a 403.** The
create path answers the analogous refusal with a 403
(`claim_capacity_error()`), on the reasoning that the cluster could
have served it and the ceiling the namespace set for itself is what
refused. That reasoning holds here too, and it is still not worth a
status change: the status is the one part of this contract an
existing caller already switches on — the ansible collection module
reads `refusal={'status_code', 'text'}` and nothing else
(`shakenfist/deploy/collection/plugins/modules/sf_claim.py`) — and
the field that fixes the caller's actual problem is `transient`,
which this phase adds. A non-transient 507 is also not a novelty
here: phase 4 ships `capacity_held` as exactly that, pinned at
`shakenfist/tests/external_api/test_capacity_error.py:235`. The
asymmetry is recorded in the docstring and in
`docs/operator_guide/capacity_refusals.md` so that the next reader
does not take it for an oversight.

**`no_cluster_capacity` and `conflict` get no stage.** They are not
capacity refusals — the first says the accounting is not up yet, the
second says a concurrent update gave up. A stage would put them in a
vocabulary that describes where a capacity walk refused, and neither
refused anywhere. They get the header and nothing else (`D7`).

### `D4`. The held-only classifier has one home, and the booking path reuses it

`node_capacity` means no node had room to book a shape. The booking
node guard counts held room (`G6`), so a booking can be refused
because *other holds* defend the room — which is the same condition
phase 4 minted `capacity_held` for on the create path, and it
deserves the same answer: `capacity_held`, non-transient, when every
candidate node was refused by held room alone, and `capacity_guard`,
transient, for a mixed walk.

The risk is two publishers. Phase 4's classifier
(`_held_only_denial()`, `shakenfist/external_api/instance.py:773-826`)
reads an instance denial dict; the booking detail is produced by
`_hold_refusal_reason()` in `shakenfist/mariadb.py:34393-34410` and
has a different shape. Writing a second classifier against the
second shape is how the two come to disagree, and a disagreement
here is invisible until a client retries something it should not.

So: the database tier keeps producing its per-node detail and gains
no classification, and the **API tier owns the single classifier**,
generalised to accept either record shape by taking the fields it
needs rather than the dict it is handed. One function decides
"held-only" for the whole API, and a test asserts both call paths
reach the same verdict from equivalent inputs.

This follows phase 4's `D4` — the classification lives where the
refusal is published — rather than pushing it down to the database.

### `D5`. Plumb the dropping stage out of the scheduler, and let the held create tell the truth

This is the decision to argue with.

`G7` says a held create refused on a live check gets that check's
stage, `transient: true` and `Retry-After: 15`. Phase 4 instead
answers a non-transient 409, `reason: node_not_a_candidate`, and its
comment explains why (`instance.py:840-847`): the handler can only
ask whether the booked node is in the list it built, and a node is
missing from that list for affinity, for a live check, for queue
depth or because it left service — so naming a stage would be a lie.

That reasoning is correct about the information the handler has and
wrong about where the problem is. `F4` found that the scheduler
*does* know: `_log_and_raise_on_error()` receives a node-to-reason
`dropped` dict at every stage and publishes it to events, and
`find_candidates()` then returns the surviving list alone. The
handler is guessing because the information was discarded one frame
below it, not because it is unknowable. Adding a token that lies, or
leaving a refusal misclassified, are both treatments of a symptom
whose cause is a lossy return value.

So this phase accumulates the dropping stage per node across the
filter walk and returns it alongside the candidates, and then:

- A held create whose node was dropped by a **transient** stage
  (`sufficient_idle_cpu`, `sufficient_idle_memory`,
  `sufficient_free_disk`, `sufficient_idle_disk`, `queue_state`)
  answers a **507** carrying that stage, `transient: true`,
  `Retry-After: 15`, and the retained-hold fields. That is `G7`,
  met honestly.
- A held create whose node was dropped by a **permanent** stage
  (`pre_schedule`, `is_hypervisor`, `cpu_max_per_instance`) or by
  affinity keeps today's **409** and keeps
  `reason: node_not_a_candidate`. No wait clears those, and the
  token stays truthful for exactly the cases phase 4 wrote it for.

The classification is read through
`constants.capacity_refusal_is_transient()`, so this phase adds no
fourth place where transience is decided.

**The cost, stated plainly.** This changes a response phase 4
shipped on 2026-12-01 — one day before this plan was written — from
a 409 to a 507 for a subset of its cases, and
`test_a_hold_on_a_node_the_filters_dropped_is_not_a_507`
(`test_external_api.py:1981`) is rewritten to split along the same
line. A client switching on `reason` sees a case disappear.

**Why now rather than later.** The contract is one day old; the
`claim-shape-holds` capability it rides on has no consumer outside
this repository yet; and `G7` is a requirement of the brief that
commissioned the plan, which phase 4 could not satisfy for want of
this plumbing. Deferring it means shipping a contract we already
know we will break, and breaking it once there are callers.

**The alternative, and why it is rejected.** Add a `stage` field to
the existing 409 and leave status and `transient` alone. It is
smaller and it breaks nothing. It is rejected because `transient` is
derived from the stage and would then read `false` on a refusal a
15-second wait clears, so a caller doing the right thing with the
contract — retry when `transient`, give up otherwise — gives up on
a request that would have succeeded. That is the precise harm the
classification exists to prevent, and publishing a stage beside a
`transient` that contradicts it is worse than publishing neither.

### `D6`. Retained-hold fields appear only where the caller named a hold

`G7` asks for "fields naming the hold and saying it was retained".
The handler can do that when the request carried an explicit `hold`
reference: `hold` and `hold_node` are in scope in `post()` from
`shakenfist/external_api/instance.py:1571-1581`. For an **implicit**
hold it cannot, because best-fit resolution happens inside
`Instance.place_on_candidates()` and the handler never learns a hold
was involved.

Decision: the fields appear only on the explicit path, and nothing
is plumbed up to make the implicit path match. A caller that did not
name a hold did not ask about one, and the figure it needs —
whether to retry — is in `stage` and `transient`, which both paths
carry. Plumbing hold identity up from the placement walk to serve a
field nobody asked for would put a second consumer on a return value
`D5` is already changing.

Recorded as a known limit in the docstring and in
`docs/operator_guide/capacity_refusals.md`, not as future work:
there is no evidence anyone wants it.

### `D7`. A refusal whose own prose says "please retry" carries a `Retry-After`

`no_cluster_capacity` ("the cluster capacity accounting is not
available yet, please retry") and `conflict` ("this claim was being
changed concurrently and the update gave up, please retry") are 503s
with no header (`F7`). `base.py:149-152` documents claim refusals as
carrying none, and for the 507s that is right — a claim refusal is
not a database outage. For these two it is not: both are retryable,
both say so in words, and a client that honours headers and ignores
prose waits forever or hammers.

So both go through `retryable_error()`, which is the one
header-setting site (`base.py:193-213`), and the
`RETRY_AFTER_HEADER` description's "a refused claim carries no
Retry-After" is narrowed to the refusals where it is still true.

The audit gap goes with it. `test_retryable_error.py:156` records
that a status read from a mapping such as `CLAIM_REFUSAL_STATUS` is
invisible to its guard, and that invisibility is why this survived.
The test is extended to walk the mapping, so a future reason added
to `CLAIM_REFUSAL_STATUS` with retryable prose and no header fails
the suite rather than shipping.

### `D8`. No new capability token

`G5` allows one capability string for `A`, and `claim-shape-holds`
is it (`F8`). Every field this phase adds is additive to an existing
body, so an older client reading a newer server is unaffected, and a
newer client reading an older server detects the absence of `stage`
exactly as it detects every other additive field here. That is the
same degrade story `placement-query` and `claim-shape-holds` already
have.

`claim-shape-holds`'s comment is extended to say that it now also
means claim and booking refusals carry the stage contract, because
the token's comment is where a reader looks for what it promises.

## Step plan

Every step runs in this phase's worktree,
`../shakenfist-wt-pc-p05`, and they run **strictly in sequence**.
Two reasons, both learned in phases 3 and 4: `pre-commit`'s stash is
repository-wide, so two agents in one worktree silently revert each
other, and a mutation run that overlaps a check leaves a killed
mutant in place with its own test gone quiet. One step at a time,
one `tox`/`pre-commit` at a time.

`5b` must precede `5e`: `5e` consumes the return value `5b` adds.
`5c` must precede `5d`, which classifies the refusal `5c` publishes.
`5h` must be last of the functional steps.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 5a | medium | sonnet | none | **File the tracking issue.** Read `D1` and the *What the survey found* section above. File one GitHub issue on shakenfist/shakenfist with `gh issue create`, titled for the gap: claim refusals carry no machine-readable contract, so a caller cannot tell a transient cluster shortage from a claim's own ceiling without parsing prose. The body states: the three claim 507 reasons and what each means (`CLAIM_REFUSAL_STATUS`, `shakenfist/external_api/auth.py:2208-2219`); that `_claim_refusal()` (`:2276-2293`) returns a bare `sf_api.error()` and `_claim_dimension_detail()` (`:2254-2273`) folds the figures into prose; that the instance 507 has carried `stage`/`transient`/`Retry-After` since #4207 via `capacity_error()` (`shakenfist/external_api/base.py:238`); that #4207 was closed on 2026-10-29 having fixed only the instance side; and the table from `D3` as the proposed contract. Do **not** describe it as a plan phase — the `Check documentation cites no plan phase numbers` hook does not read issues, but the issue outlives the plan. Report the issue number; it goes into `D1` and into the pull request body. |
| 5b | high | opus | none | **Return the per-node dropping stage from the scheduler.** Read `D5` and `F4`. In `shakenfist/scheduler.py`, accumulate a node-to-stage map across the filter walk in `_find_candidates_for_shape()` (`:1606`) and return it with the candidates from `find_candidates_for_shapes()` (`:1470`) and `find_candidates()` (`:1442`). `_log_and_raise_on_error()` (`:1404-1440`) already receives the per-stage `dropped` dict; the map records, for each node that left the set, the stage it left at — first drop wins, since a node dropped at `sufficient_idle_memory` is never evaluated again. Prefer a small named return type over a bare tuple so the four production call sites read clearly: `shakenfist/external_api/instance.py:1645` and `:1647`, and `shakenfist/operations/node_inst_netdesc_op.py:206` and `:273` (`F5`). Do not change which nodes are returned, their order, or any event: this step is behaviour-preserving for every existing caller, and a unit test should assert the candidate list is identical before and after for a fixture with drops at several stages. Do not consume the new map yet — that is `5e`. |
| 5c | high | opus | none | **The claim refusal contract.** Read `D2`, `D3` and `F6`. In `shakenfist/external_api/auth.py`, give `_claim_refusal()` (`:2276`) the `stage`/`transient`/`Retry-After` body, following `capacity_error()`'s pattern in `shakenfist/external_api/base.py:238-299` — mutate the response `sf_api.error()` returns rather than passing fields into it (transient-capacity-refusals `D28`), and read `transient` through `constants.capacity_refusal_is_transient()` so the stage stays the sole discriminator. Add the stage mapping from `D3`'s table beside `CLAIM_REFUSAL_STATUS` (`:2208`). Extract the single published-`dimensions` builder `D2` requires — one function, used by both `_claim_refusal()` and `claim_capacity_error()` (`base.py:345-370`) — and derive each response's sentence from the published array, keeping the two existing sentences as they read today. `no_cluster_capacity` and `conflict` get no stage. The three callers are `:2455`, `:2548` and `:2959`. Tests: extend `shakenfist/tests/external_api/test_claims.py` (today's prose assertions are at `:497-509` and `:582-610`) with per-reason body assertions, and add the `D2` invariant test — for every refusal fixture, the dimension names in the message equal the `dimension` values in the body. |
| 5d | high | opus | none | **One held-only classifier, reused by the booking path.** Read `D4`. Generalise phase 4's `_held_only_denial()` (`shakenfist/external_api/instance.py:773-826`, with `_held_only_dimensions()` at `:728`) so it decides "held room alone refused every candidate" from the fields it needs rather than from the instance denial dict's shape, and have the hold-booking refusal in `shakenfist/external_api/auth.py:2959` use it to publish `node_capacity` as `capacity_held` or `capacity_guard` per `D3`. The booking detail comes from `_hold_refusal_reason()` (`shakenfist/mariadb.py:34393-34410`) and `:34612`; the database tier gains **no** classification — read `D4` on why a second publisher is the risk here. Add a test asserting both call paths reach the same verdict from equivalent inputs, which is the thing that would silently rot. |
| 5e | high | opus | none | **The held create's refusal: retained-hold fields, and the transient split.** Read `D5` and `D6`, and phase 4's `D5`. Consume `5b`'s map in `shakenfist/external_api/instance.py`'s create handler: where the hold's node is absent from the candidate list (`:1699-1706`), answer a 507 through `capacity_error()` carrying the stage that dropped it when that stage is transient, and keep today's 409 with `reason: node_not_a_candidate` (`:851`, `:861-863`) when it is permanent or affinity. Add the retained-hold fields to the refusal bodies on the explicit-hold path only (`hold`/`hold_node` are in scope from `:1571-1581`) — naming the hold and saying it was retained — at that site and at the `LowResourceException` handler (`:1638-1651`). Update `_hold_refusal()`'s docstring (`:895-916`), whose "no wait makes that booking usable" is now true of a subset. Rewrite `test_a_hold_on_a_node_the_filters_dropped_is_not_a_507` (`shakenfist/tests/test_external_api.py:1981`) as the two cases, and keep every other hold test at `:1894-2167` passing unchanged. |
| 5f | medium | sonnet | none | **`Retry-After` on the two retryable claim 503s, and close the audit gap.** Read `D7` and `F7`. Route `no_cluster_capacity` and `conflict` (`shakenfist/external_api/auth.py:2227-2229`) through `retryable_error()` (`shakenfist/external_api/base.py:193`). Narrow `RETRY_AFTER_HEADER`'s description (`base.py:154-163`) where it says a refused claim carries no `Retry-After`, so it names the refusals for which that is still true. Declare the header on the three claim operations' OpenAPI blocks (`auth.py:2420`, `:2504`, `:2932`) using `TRANSIENT_RETRY_AFTER_HEADER` (`base.py:164-169`) where the status is a 507 and `RETRY_AFTER_HEADER` for the 503s, or `shakenfist/tests/external_api/test_response_headers.py` will fail — it enforces that every response carrying a header declares it. Extend `shakenfist/tests/external_api/test_retryable_error.py` to walk `CLAIM_REFUSAL_STATUS`, closing the gap its own comment at `:156` records. |
| 5g | medium | sonnet | none | **Documentation and the capability comment.** Read `D3`, `D5`, `D6` and `D8`. Add a claim-refusal section to `docs/operator_guide/capacity_refusals.md` (290 lines; its claim section at `:174-245` covers only the instance 403 and the held 507) giving `D3`'s table, the `claim_capacity` 507-not-403 asymmetry and why, the held create's transient/permanent split from `D5`, and `D6`'s implicit-hold limit. Extend the `claim-shape-holds` comment in `shakenfist/external_api/app.py:520-530` per `D8`. Check `docs/operator_guide/scheduler.md` for statements this phase makes wrong. Cite no plan phase numbers anywhere in `docs/` — a pre-commit hook enforces it. Add a release note if the repository's convention requires one for a contract change. |
| 5h | high | opus | none | **Mutation sweep.** Use the `mutation-check` skill. The assertions that must be proved are: each claim reason publishes its stage from `D3`'s table and the `transient` derived from it; the `D2` message-equals-body-dimensions invariant; `D4`'s two call paths agreeing; `D5`'s transient-stage drop answering a 507 and permanent-stage drop a 409; and `D7`'s header on both 503s. Break each in turn and confirm the right test fails. Run tests with `-B` and never concurrently with `pre-commit` — a same-size mutant restored within a second leaves live bytecode, and a killed mutant that overlaps a check survives a skipped restore. Record the sweep under a Results heading in this plan. |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| `D5` breaks a contract phase 4 shipped on 2026-12-01, and a client switching on `reason: node_not_a_candidate` loses a case. | The management session checks, before `5e` runs, that `claim-shape-holds` still has no consumer outside this repository (`grep` the collection, client-python and private-ci for the token and for `node_not_a_candidate`). If one has appeared, `5e` stops and the question comes back to Michael. The split is documented in `capacity_refusals.md` by `5g`, and the pull request body states it as a behaviour change. |
| `5b` changes a return value on the instance create hot path, and a mistake there mis-places every instance rather than mis-reporting one refusal. | `5b` is behaviour-preserving by construction and asserts it: the candidate list and order are identical before and after for a fixture dropping nodes at several stages. The management session reads the diff for any change to which nodes survive, not just to what is returned. `5h` mutates the new map's consumers, not the walk. |
| Two publishers of the held-only classification drift, and the API retries something it should not. | `D4` keeps one classifier in the API tier and `5d` asserts both call paths agree from equivalent inputs. The management session rejects any second implementation in `mariadb.py`. |
| `transient` and the message disagree, so a human and a client read the refusal differently. | `D2`'s invariant test: the dimension names in the sentence equal the `dimension` values in the body, for every fixture. `5h` mutates it. |
| A new `Retry-After` site fails `test_response_headers.py`, or worse, passes while undeclared. | `5f` declares the header on all three claim operations and extends `test_retryable_error.py` to walk `CLAIM_REFUSAL_STATUS`, which is the gap that let `F7` survive. |
| The claim 507 keeping its status while the create path's analogue is a 403 reads as an oversight to the next person. | `D3` records the reasoning, `5c` puts it in the docstring and `5g` puts it in `capacity_refusals.md`. |

## Definition of done

Falsifiable, and each item is checkable by a command or a named test.

1. One GitHub issue exists describing the claim-refusal contract
   gap, and the pull request body closes it with `Fixes #NNNN`.
2. `_claim_refusal()` publishes `stage` and `transient` for every
   reason in `D3`'s table, and `grep -n "sf_api.error" shakenfist/external_api/auth.py`
   shows no capacity refusal built without the contract.
3. `python -c` on the built tree shows the stage published for
   `capacity` is in `TRANSIENT_CAPACITY_STAGES` and the one for
   `claim_capacity` is in neither set — the classification is read,
   never written.
4. No stage is added to `shakenfist/constants.py` by this phase, and
   neither `TRANSIENT_CAPACITY_STAGES` nor
   `PERMANENT_CAPACITY_STAGES` gains or loses a member. `git diff
   develop -- shakenfist/constants.py` shows no change to either
   frozenset.
5. Exactly one function builds the published `dimensions` entries
   for the whole API; both `_claim_refusal()` and
   `claim_capacity_error()` call it, and no third site constructs a
   `dimensions` list for a response.
6. A test asserts, for every refusal fixture, that the set of
   dimension names in the message equals the set of `dimension`
   values in the body.
7. `find_candidates()` returns the per-node dropping stage, and a
   test asserts the candidate list and its order are unchanged from
   `develop` for a fixture that drops nodes at three different
   stages.
8. A held create whose node was dropped by a transient stage
   answers 507 with that stage, `transient: true` and a
   `Retry-After` header; one dropped by a permanent stage or by
   affinity answers 409 with `reason: node_not_a_candidate`. Both
   are asserted, and
   `test_a_hold_on_a_node_the_filters_dropped_is_not_a_507` has
   become the pair.
9. A 507 refusing a create that named a hold explicitly carries
   fields naming the hold and saying it was retained; a create that
   named none carries no such fields, asserted both ways.
10. One held-only classifier serves both the create and the booking
    path, and a test asserts the two reach the same verdict from
    equivalent inputs. `shakenfist/mariadb.py` publishes no stage
    and no transience.
11. `no_cluster_capacity` and `conflict` carry
    `Retry-After: 15`, and `test_retryable_error.py` walks
    `CLAIM_REFUSAL_STATUS` so a future retryable reason without a
    header fails the suite.
12. `test_response_headers.py` passes with the three claim
    operations declaring their headers.
13. `docs/operator_guide/capacity_refusals.md` has a claim-refusal
    section carrying `D3`'s table, the 507-not-403 asymmetry, the
    transient/permanent split and `D6`'s implicit-hold limit, and no
    fact about a refusal's stage or transience is stated
    differently on two pages.
14. No file under `docs/` cites a plan phase number (the pre-commit
    hook passes).
15. No new capability token is advertised; `test_root.py` passes
    unchanged except for the `claim-shape-holds` comment.
16. The mutation sweep in `5h` killed every mutant of the
    assertions `5h` names, recorded in this plan's Results section
    with the mutant and the test that caught it.
17. `pre-commit run --all-files` passes.

## Back brief

Before executing any step, back brief the operator on the
understanding of this plan and how the intended work aligns with it.

**A gate before `5e`.** `D5` changes a 409 to a 507 for a subset of
held-create refusals, breaking a contract phase 4 shipped one day
before this plan was written. Michael was put the choice at planning
time, against the two alternatives of adding a `stage` to the
existing 409 and of deferring `G7`'s held-create clause altogether,
and chose the split as written on 2026-12-02. So half the gate is
closed; what remains is the factual half, which has to be rechecked
against the tree rather than agreed in advance. `5e` does not start
until the management session has confirmed that `claim-shape-holds`
and `node_not_a_candidate` still have no consumer outside this
repository -- `grep` the ansible collection, client-python and
private-ci for both tokens. If one has appeared since, `5e` stops
and the question goes back to him, because the decision he made was
about a contract with no callers.

**A gate before `5b`.** The return-type change touches the instance
create hot path. The management session agrees the shape of that
return value — a named type, and what it carries — before `5b`
writes code, because changing it afterwards means revisiting four
call sites and two test suites.

## Execution notes

**Back brief, 2026-12-02 (AEDT).** Michael answered all three points
before any step ran.

- **`5b`'s return shape** (the gate this plan set): a non-iterable
  dataclass carrying the candidate list and the node-to-stage map, with
  all four production call sites updated. The two alternatives offered
  were a second entry point leaving `find_candidates()` untouched, and
  an out-parameter dict. The dataclass was chosen for the reason it was
  recommended: a call site that is missed raises `TypeError` at once
  rather than silently iterating two fields, and a silently empty map is
  the failure mode this phase exists to remove.
- **`5a` files the issue** as the plan has it, rather than drafting it
  for Michael to file.
- **Push and pull request**: this session has permission for this phase
  to push the branch and open the pull request once the Definition of
  done passes. Merging is not granted.

**`D5`'s remaining gate is closed.** The judgement half was settled at
planning time; the factual half was checked before `5e` was briefed.
Neither `claim-shape-holds` nor `node_not_a_candidate` appears in
client-python, in private-ci or in the ansible collection under
`shakenfist/deploy/collection/`, so the contract `D5` changes still has
no consumer outside this repository and the premise Michael decided on
holds.

### `5a`: the tracking issue

Filed as
[#5173](https://github.com/shakenfist/shakenfist/issues/5173),
"Namespace claim refusals carry no machine-readable contract (stage,
transient, Retry-After)". #4207's closure was re-checked rather than
taken from this plan: `CLOSED`, 2026-10-29T18:49:37Z.

Two corrections came out of the step rather than out of the review of
its code, because it produced no code:

- This plan cited `_claim_dimension_detail()` as `auth.py:2250-2273`.
  The `def` is at `:2254`. Corrected at both places it appeared.
- The issue's own `node_capacity` row said the stage depends on
  "whether the room was missing from the claim's own booking or from
  the live cluster", which is not what `D4` says and conflates two
  different guards. The management session rewrote it to `D4`'s actual
  rule -- `capacity_held` where held room alone refused every candidate,
  `capacity_guard` for a mixed walk -- and added that the node guard
  counts room other holds have already booked, which is why such a
  refusal may be one no wait clears.

### `5b`: the dropping stage out of the scheduler

Six call sites moved, not the four `F5` counted: the two
`find_candidates_for_shapes()` callers in `namespace_claim.py` and
`external_api/placement.py` were missed when `F5` was written. `F5` is
corrected above.

Two properties of the returned map that the steps after this one have
to honour, both recorded in `PlacementCandidates`' own docstring:

- A node the affinity tier narrowing readmits after load shedding
  dropped it is being offered to the caller, so its entry is discarded
  on the way out. Without that, the map would contradict the list it
  travels with.
- A node that narrowing set aside carries **no** entry, because being
  refused by the company it would have kept is not a filter stage and
  has no stage label. So "absent from `dropped_at`" is its own answer
  and must not be read as "never considered" -- which is why `D5`'s
  permanent-stage case and its no-stage case both stay a 409.

Behaviour preservation was proved rather than asserted: the candidate
list is pinned in exact order over twenty seeds against a cluster
dropping a node at four stages, and the step additionally diffed every
`add_event_multi` call against a scratch worktree at `1e4deca8aa` and
found the dumps byte-identical.

Two test fakes in `test_auth.py` and `test_network.py` returned a bare
node name rather than a result object. Nothing reads them, but a fake
returning a type nothing matches is a trap for the test which
eventually does, so the management session corrected both.

### `5c`: the claim refusal contract

Two consequences of `D2`'s single reportability rule went further than
the step was briefed for, and both were kept deliberately:

- `claim_capacity_error()`'s 403 body gains a `requested` figure,
  because the published entry shape is the union of what the two
  sentences need. Additive.
- A read-back which returns figures but finds no dimension over its
  limit now names those dimensions rather than none, without quoting a
  shortfall of zero. The old behaviour reported nothing, which under
  `D2`'s rule would have been one response disagreeing with the other
  about what is reportable.

`claim_capacity_error()`'s docstring was updated to state the new rule;
it previously described the old one.

### `5d`: one held-only classifier

The verdict lives in `held_only_walk()` in `external_api/base.py` and
takes one `(stage, dimensions)` pair per candidate -- the fields the
question needs rather than either tier's record. The placement walk and
the booking reply each normalise at their own edge. The database tier
gained nothing at all: it already reported `held` and `exceeded` per
dimension, so no field had to be added and no verdict was pushed down.

A booking refusal describes exactly one node, which is what makes a
one-pair walk the equivalent input: `_HoldBookingDenied` carries a
single `node_uuid` and the dimensions are read back for that node
alone. Verified in `mariadb.py` rather than taken from the step's
report.

A mixed walk stays at the guard stage, and the asymmetry is
deliberate: reporting a genuinely full node as merely booked would send
an operator hunting a holder who is not the problem while telling the
client not to retry something a teardown would clear in seconds. Being
wrong in that direction is worse than the other.

**Two findings about when `node_capacity` can be refused at all**, both
read out of the code rather than demonstrated by a test, and both out
of scope here:

- A node with no `scheduler_node_capacity` row is deliberately not
  refused by the filters, but the booking's per-node UPDATE matches no
  row and denies it with no dimensions reported. That now publishes the
  guard stage and is transient, which is the right answer because the
  reconciler writing the row clears it.
- The booking guard tests `used_disk_gb + held_disk_gb + request`
  against `limit_disk_gb`, but no scheduler filter reads `used_disk_gb`
  at all -- the disk filters go on measured free space, which on sparse
  qcow2 disks is far more generous than the committed account. So the
  ledger can refuse disk where the filter passed, with no concurrency
  involved. This is a pre-existing gap between two guards rather than
  anything this phase introduced.

### `5e`: the held-create split

`D5`'s three cases collapse into one expression rather than three
branches, and deliberately: a stage in neither classified set is not
transient, and a node absent from `dropped_at` yields the empty string,
which the classifier also answers False for. So "no wait clears this"
and "no stage can honestly be named" reach the same 409 by
construction instead of by a second test that could drift apart from
the first. No stage list is written at the site and no transience is
decided there.

`capacity_error()` gained an `extra` parameter for the retained-hold
fields, merged **under** the four fields it owns, so a caller cannot
shadow the body's shape or contradict the classification with a key of
its own.

The retained-hold fields are `hold` and `hold_retained`. `hold_retained`
is always `true` where it appears, which is honest rather than
vacuous: the test asserts the hold row is genuinely untouched after
each of the three refusals, and the fields are left off the refusals
answered before the instance exists -- a hold another create has
already consumed is the one case where "retained" would be false.

No pre-existing hold test needed changing.

### `5f`: the retryable 503s, and why they stayed wrong

The two headers were the small half. The reason the gap survived is
that the response-header audit walks the places a header is *set*, and
a claim refusal's status is read from a mapping rather than written as
a literal, so the walk found one site and could say nothing about which
refusals reached it. The test recorded that as a known blind spot.

The audit now walks `CLAIM_REFUSAL_STATUS` itself, and finds the
operations to hold to the rule by AST -- any handler which can answer
`_claim_refusal()` -- rather than from a list someone has to remember
to extend. It was proved by breaking it three ways and watching the
right test fail each time: a new 503 reason whose prose says to retry,
a removed 507 declaration on the holds endpoint, and a reason dropped
from the retryable set.

Book holds had no 503 declared at all although a claim refusal can
answer one there, so that gained a declaration too.

### `5g`: documentation

The per-reason table in `docs/operator_guide/capacity_refusals.md` was
checked against the code by reading the three mappings and the
classifier rather than against this plan, and it matches row for row.

Three documentation statements elsewhere had to be reconciled rather
than left to disagree, which is Definition of done item 13 doing its
job:

- `capacity_refusals.md` said `capacity_claim` is "the one stage
  published with a 403". That holds for a create and not for a
  booking, which publishes it as a 507.
- `docs/operator_guide/scheduler.md` said none of the named-hold
  refusals is transient and that `node_not_a_candidate` does not say
  which cause applied. Both were made false by `5e`.
- `docs/developer_guide/subsystem_internals.md` named
  `_held_only_dimensions()` in its old home; `5d` moved the decision
  behind `held_only_walk()`.

The repository has no `releasenotes/` directory and no changelog, so
the contract change is recorded in `docs/` alone.

## Results

### `5h`: the mutation sweep

Seventeen mutants, one per claim this phase makes rather than one per
line, run one at a time through the `mutation-check` helper against
`shakenfist.tests` modules `test_claims`, `test_external_api`,
`test_scheduler`, `test_retryable_error`, `test_response_headers` and
`test_capacity_error` (the unmutated baseline passes in 26s). Every run
was bounded by the helper's own per-mutant `timeout`, bytecode writing
was off throughout, and nothing else touched the worktree while the
sweep ran.

Sixteen were killed on the first pass and every one of them by the test
whose name describes the thing the mutant broke -- the helper reports no
`WRONG-TESTS` and no `UNRECOGNISED` verdict. The seventeenth survived,
which is recorded below with the test that now kills it.

| Mutant | What it broke | Killed by | Verdict |
|---|---|---|---|
| `1a` | `capacity` publishes `capacity_claim` instead of `capacity_guard` | `test_a_cluster_capacity_refusal_is_transient_and_says_so` | killed |
| `1b` | `claim_capacity` publishes `capacity_guard` instead of `capacity_claim` | `test_the_claims_own_ceiling_is_not_a_refusal_to_wait_out` | killed |
| `1c` | `transient` written `True` at `_claim_refusal()` instead of read from the stage | `test_the_claims_own_ceiling_is_not_a_refusal_to_wait_out`, `test_a_node_refusing_to_book_publishes_its_dimensions` | killed |
| `1d` | `transient` written `False` at `_claim_refusal()` | `test_the_transient_flag_is_never_written_at_this_site`, `test_a_cluster_capacity_refusal_is_transient_and_says_so`, and two booking-path tests | killed |
| `2a` | the reportability rule reports every dimension, not only the exceeded ones | `test_a_capacity_refusal_names_the_dimension_that_did_not_fit` (and eight more) | killed |
| `2b` | the reportability rule drops the nothing-exceeded fallback | `test_a_capacity_refusal_with_nothing_exceeded_reports_them_all`, `test_a_refusal_with_nothing_exceeded_reports_the_whole_set` | killed |
| `2c` | the claim 507's sentence rendered from the raw reply, not the published array | `test_the_message_names_exactly_the_published_dimensions` | killed |
| `2d` | the claim-ceiling 403's sentence rendered from the raw reply | `test_the_message_names_exactly_the_published_dimensions`, `test_a_claim_refusal_is_a_403_naming_the_claim` | killed |
| `3a` | `held_only_walk()` stops asking whether booked room alone refused each candidate | booking path: `test_a_node_genuinely_short_of_room_is_the_cluster_guard`; create path: `test_a_booked_node_beside_a_short_one_is_not_held_only`, `test_a_booked_node_beside_a_full_one_is_still_the_guard_stage` (and eleven more) | killed |
| `3b` | `held_only_walk()` becomes "any candidate" instead of "every candidate" | `test_a_booked_node_beside_a_short_one_is_not_held_only`, `test_a_booked_node_beside_a_full_one_is_still_the_guard_stage` | killed |
| `4a` | the held-create split treats every drop as transient | `test_a_hold_dropped_at_a_permanent_stage_is_a_409`, `test_a_hold_dropped_with_no_stage_recorded_is_a_409` | killed |
| `4b` | the held-create split treats no drop as transient | `test_a_hold_dropped_at_a_transient_stage_is_a_507` | killed |
| `4c` | the held-create split treats an absent stage as transient | `test_a_hold_dropped_with_no_stage_recorded_is_a_409` | killed |
| `5a` | `no_cluster_capacity` removed from `CLAIM_REFUSAL_RETRYABLE` | `test_a_reason_which_says_retry_carries_the_header` | killed |
| `5b` | `conflict` removed from `CLAIM_REFUSAL_RETRYABLE` | `test_a_reason_which_says_retry_carries_the_header` | killed |
| `6a` | `setdefault` becomes a plain assignment, so the last stage to drop a node wins | nothing, until the test below was added; now `test_the_first_stage_to_drop_a_node_is_the_one_recorded` | survived, then killed |
| `6b` | the purge of nodes the affinity tier readmitted is dropped | `test_a_node_the_affinity_tier_kept_is_not_reported_dropped` | killed |

**The survivor, and what it means.** `6a` survived because no walk can
reach the behaviour it breaks: a stage removes a node from the candidate
set as it drops it and builds its own `dropped` dict from what is left,
so no stage is ever handed a node an earlier one already took, and
`setdefault` and `dropped_at[node] = stage` are observationally
identical through any end-to-end placement. `5b` wrote the rule at the
accumulator and said in a comment that the stages cannot collide today,
which is the honest reading -- but an unasserted rule is one a change to
the stage ordering can quietly invert, and it would invert into
publishing the *last* reason a node was refused for as the reason a
caller acts on. So the rule is now asserted where it lives, by calling
`_log_and_raise_on_error()` twice with the same node at two stages and
requiring the first stage to be the one recorded
(`test_the_first_stage_to_drop_a_node_is_the_one_recorded`, beside the
rest of `DroppedStageMapTestCase`, following the direct-call pattern
`test_the_affinity_subclass_is_given_its_stage_too` already uses). With
it, `6a` is killed by that test and nothing else.

**Two things the sweep showed about which test does the catching.**

- `test_the_transient_flag_is_never_written_at_this_site` catches
  `transient` hardcoded `False` (`1d`) and not hardcoded `True`
  (`1c`), because its fixture is the `capacity` refusal, which is
  transient either way. `1c` is caught instead by the two refusals
  which must *not* be transient, which is the right place for it to
  fail: the harm the classification exists to prevent is a client
  giving up on a refusal a wait clears, and its mirror is a client
  retrying one that stands until its holder releases it.
- `3b` -- "every candidate" weakened to "any candidate" -- is caught by
  the create path alone, and that is by construction rather than a gap.
  A booking refusal describes exactly one node, so the walk the booking
  path presents is one pair long and cannot tell "every" from "any";
  `HeldOnlyAgreementTestCase` says so, and
  `test_a_booked_node_beside_a_short_one_is_not_held_only` is asserted
  against the classifier directly for that reason. `3a`, which breaks
  the per-candidate question itself, *is* caught on both paths, which is
  the agreement `D4` asks for.

The one test this step added takes `shakenfist/tests/test_scheduler.py`
twenty-two lines past its `tools/source-size-baseline` entry, so that
entry is raised from 4,928 to 4,950. The file grows rather than splits
because the test belongs beside the rest of `DroppedStageMapTestCase`,
whose whole subject is the map the assertion is about, and the pull
request description has to say so.

The mutation script and its log are in this session's scratch
directory; the four production files mutated
(`external_api/auth.py`, `external_api/base.py`,
`external_api/instance.py`, `scheduler.py`) were restored and verified
byte-identical to `633c387904` after the sweep.

### The first review round

Three `fix` items, two `document` items and four `consider` items. All
five of the first two were taken, and three of the `consider` items;
the counts and the reasoning are in the pull request thread. Three of
them were one defect in different clothes -- **a refusal publishing
causes it cannot produce** -- and the sweep for that class is what the
round is worth recording for:

* the claim ceiling's `403` section of
  `docs/operator_guide/capacity_refusals.md` still described the
  pre-`published_capacity_dimensions()` entry, so the page stated the
  reportability rule two different ways (Definition of done item 13);
* `instance_post_403_example`, the published half of that contract,
  showed the same stale entry, and the spec test asserted only the
  top-level keys;
* `AuthNamespaceClaimHoldsEndpoint.post` declared a `503` describing
  the accounting not being up and a contended claim, neither of which
  a booking can be refused for.

The third was the audit's fault rather than an oversight:
`test_every_operation_which_refuses_a_claim_declares_the_header`
derived its expectations as every claim operation crossed with every
retryable status. `CLAIM_REFUSAL_REASONS` in
`shakenfist/tests/external_api/test_response_headers.py` now says which
reasons reach which operation -- each set taken from the mariadb
wrapper the operation calls -- and the derivation narrows to the
statuses those reasons produce. The other two endpoint declarations
were checked against the same reason sets and are accurate.

The class was swept in the other direction too: the `requested` figure
is published by every capacity refusal, so every sample body and every
field enumeration in `docs/` and in the API layer was checked, and the
spec test now holds the example's keys to
`api_base.PUBLISHED_DIMENSION_FIELDS` and its arithmetic to
`shortfall = used + requested - limit`, so the next field added to a
refusal fails there rather than reaching generated clients as a
documented absence.

Two refusals gained what the documentation already promised them. The
hard-affinity `409` carries `hold` and `hold_retained` -- the booking
is retained there as everywhere else, and the alternative was writing
an exception into the rule a client is given -- through a new
`_refusal_with_fields()` which `_hold_refusal()` now shares, so the
mutation of `sf_api.error()`'s body has one home rather than three.
And the permanent-stage `409` records the dropping stage on the
instance it tears down, which the walk has known since this phase and
was discarding (issue 4568's point); the response is unchanged,
because the stage classifies as not worth waiting out.

Declined: a cosmetic rewrap to 80 columns, on the ground that
`docs/developer_guide/standards.md` states the convention as 120.

Ten further mutants, run the same way as `5h`'s seventeen, for a
running total of 27. All ten were killed, each by a test whose name
describes what the mutant broke.

| Mutant | What it broke | Killed by |
|---|---|---|
| `7a` | the published `403` example loses its `requested` figure | `test_post_instances_403_describes_the_claim_refusal` |
| `7b` | that example's figures stop adding up | `test_post_instances_403_describes_the_claim_refusal` |
| `8a` | book-holds declares a `503` it cannot answer | `test_every_declared_header_is_set_somewhere` |
| `8b` | the reachable-reason table says a booking can be contended | `test_an_operation_which_cannot_be_refused_retryably_says_so` |
| `8c` | an operation goes missing from that table | `test_every_operation_which_refuses_a_claim_declares_the_header` |
| `9a` | the hard-affinity `409` stops saying the booking is retained | `test_an_unsatisfiable_affinity_retains_a_named_hold` |
| `9b` | the field assembler ignores the fields it is given | `test_a_refused_named_hold_is_reported_as_retained` |
| `10a` | the permanent-stage `409` discards the stage again | `test_a_hold_dropped_at_a_permanent_stage_is_a_409` |
| `10b` | an unrecorded stage is written through as an empty one | `test_a_hold_dropped_with_no_stage_recorded_is_a_409` |
| `11a` | a refused claim grow stops going through the refusal helper | `test_a_refused_grow_carries_the_whole_contract` |

Definition of done item 12 reads differently after this round, and
deliberately: the three claim operations declare the headers of the
retryable refusals *each of them can answer*, which for booking inside
a claim is the `507` alone, with the generic `503` covering the
database and lock-service outage it shares with every other endpoint.
