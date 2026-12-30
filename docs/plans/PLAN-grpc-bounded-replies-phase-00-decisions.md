# Bound the size of DatabaseService gRPC replies phase 0: decisions

## Prompt

Read the master plan
([PLAN-grpc-bounded-replies.md](PLAN-grpc-bounded-replies.md)) first,
and in particular its open questions Q1 to Q4, which are this phase's
whole subject. Then read
[PLAN-grpc-bounded-replies-phase-01-audit.md](PLAN-grpc-bounded-replies-phase-01-audit.md)
in full -- its findings F1 to F11, its decisions D1 to D8, its
execution notes and its Results. Phase 1 ran *before* this phase by
design, so it is the evidence this phase decides against, and its
Results record six corrections to its own account of itself which the
master plan's prose does not yet carry.

This phase decides and writes; it changes no code. The decisions land
in the master plan's own Open questions section, which becomes a
Decisions section, and the contract they imply lands in
`docs/developer_guide/database_internals.md` beside the "Reply size"
section phase 1 added at `:909`.

The code to read before deciding, not to change: the worked
pagination precedent in `shakenfist/mariadb.py`
(`_direct_get_objects_by_state_page()` at `:5548`, `ObjectsByStatePage`
at `:5538`, the public
`get_objects_by_state_page()` at `:6111`, and the mixed-version rule
whose function begins at `:5773`); the newer blob-container
precedent, which is the only in-tree reply bounded by *bytes*
(`BLOB_ENTRY_PAGE_MAX_ROWS` and `BLOB_ENTRY_PAGE_NAME_BYTES` at
`mariadb.py:11527-11528`, applied around `:11580`); the four `Find*`
accessors behind issue #5471; and the two registries that enforce
anything today, `REPLY_FIELD_BOUNDS`
(`shakenfist/tests/test_database_reply_bounds.py:56-378`) and
`SILENT_FAILURE_ARMS`
(`shakenfist/tests/test_database_servicer_silent_failures.py:55-163`).

**Planning effort: high.** Nothing here is mechanical: the phase
exists to choose a protocol direction for 53 unbounded reply fields,
and the choice binds phases 2 through 5.

**Review effort: medium.** The output is prose and tables, reviewable
by reading them against the code and against phase 1's Results. There
is no code step whose correctness is expensive to establish.

## Scope

**In:**

- Answering Q1, Q2, Q3 and Q4 in the master plan, replacing its Open
  questions section with a Decisions section that states each answer
  and the reasoning a later phase would need to overturn it.
- Writing the resulting reply-size contract into
  `docs/developer_guide/database_internals.md`: which mechanism each
  class of reply gets, what a caller is promised, and what enforcement
  will check.
- Re-scoping the Execution rows for phases 2 to 5 against the
  decisions, and correcting the master plan's remaining stale facts,
  which the survey below enumerates.

**Out:**

- **All code.** No proto change, no accessor change, no new metric, no
  registry edit. D6 explains why the row-count instrument this phase
  specifies is built in phase 2 rather than here.
- **Fixing #5471.** Phase 1's audit recorded a false safety verdict on
  the `Instances()` row; the verdict is corrected and the defect filed,
  but the four `_direct_find_*` accessors are not touched here. The fix
  changes what several callers are promised, so it belongs with the
  caller conversions rather than ahead of them.
- **Setting a numeric bound.** D4 records the operator's decision that
  Q3 is answered as a policy and a derivation method, with no byte or
  row figure chosen in this phase.
- **Re-running phase 1's classification.** Its 60-row caller table is
  the input here. Where this phase disagrees with a row it says so and
  corrects that row, as it does for `Instances()`; it does not
  re-derive the table.

## What the survey found

Phase 1 corrected most of the master plan's Situation, so the survey
for this phase found fewer errors of substance and more drift. Two
findings are substantive and both change a decision below.

### S1 — There is already an in-tree reply bounded by bytes, and the plan does not know about it

`GetBlobEntries` and `GetBlobContainers` landed after the master plan
was written and are the only `bounded` entries besides the two phase 1
recorded. `GetBlobEntries` carries `page_size`
(`protos/database.proto:3774`) with `after_name`, and
`more_available` (`:3783`); `GetBlobContainers` the same at `:3789`
and `:3797`. Neither has an unbounded mode -- a `page_size` below one
is refused (`mariadb.py:12813`, `:12847`), which is a stricter
contract than `GetObjectsByState`'s `page_size` 0.

The part that matters to Q3 is that `GetBlobEntries` is bounded
**twice**: `BLOB_ENTRY_PAGE_MAX_ROWS = 1000` caps the rows and
`BLOB_ENTRY_PAGE_NAME_BYTES = 1 MiB` caps the bytes the names may
occupy (`mariadb.py:11527-11528`, applied around `:11580`). So the
question "rows or bytes" has already been answered once in this
repository, and answered as *both*. D4 follows it.

Neither RPC has a production caller outside `mariadb.py` yet, so the
precedent is a shape rather than a load-bearing dependency.

### S2 — A row bound does not bound bytes, and there is no row measurement at all

`FindInstances` carries `repeated InstanceStaticData instances`
(`protos/database.proto:2597-2599`), and each row contains
`user_data` (`:2561`), stored as LongText with no declared maximum
(`shakenfist/schema/instance_data.py:92`), plus `ssh_key` and
`disk_spec_json`. A cap of N rows therefore says nothing about the
reply's size, which is why S1's pairing is not belt and braces.

Separately, `database_reply_bytes` records bytes only
(`daemons/database/main.py:7340-7348`), and the survey found no
rows-per-reply metric anywhere. A per-RPC row bound derived from
measurement has no data source today. D6 names the instrument and
places it in phase 2.

### S3 — `FindInstances` is the measured top talker and the plan never names it

Phase 1's Results record the measurement. The survey adds the shape:
rpc at `protos/database.proto:361`, handler at
`daemons/database/main.py:6052-6085`, wrappers at `mariadb.py:24325`,
`:24051` and `:23551`, registered `unbounded: #3638`
(`tests/test_database_reply_bounds.py:115`), and **no limit or
pagination of any kind**. Two production routes reach it:
`Instances._find()` (`instance.py:4249-4250`), which is the
cluster-wide walk, and a name-filtered lookup through
`Instance.from_db_by_ref`, whose reply is small. Truncating it is
unsafe for several of its consumers -- `instance_blob_usage()`
(`instance.py:4339`) is effectively a complement set -- so it needs a
complete walk or a narrower query, not "next N". D2 classifies it
accordingly, but the class only sends the caller to a walk: phase 3 must
show for `instance_blob_usage()` which of D2's two conditions it meets
(a re-walk bracket or a generation guard), or choose the narrower query for
the cluster-wide route. If neither, `FindInstances` stays `unbounded` after
phase 3 and the definition of done below is not a guarantee otherwise.

`GetAllInstances`, `GetAllArtifacts` and `GetAllNetworks` share the
same row shape (`protos/database.proto:2589-2590` for the first) and the
`unbounded` disposition. They are quiet because their wrappers are
documented fallbacks with no in-tree caller of note, not because
anything bounds them, so a per-RPC pair for `FindInstances` applies to
them unchanged.

The `node=` argument is a client-side `placement_filter` rather than
SQL pushdown, so each per-node cleaner call still fetches the whole
cluster. That is a load defect rather than a bound defect and is
recorded in Future work, not fixed here.

### S4 — Q1 is settled by precedent, and the streaming argument's pointer is wrong

Verified unchanged: the keyset shape, the caller-side loop, the
`ValueError` on `page_size < 1`, and the mixed-version rule that
returns an over-long unordered reply whole with
`more_available=False`. Line numbers have all drifted and are
corrected by step 0c; the master plan at `:474-502` carries the old
ones throughout.

The streaming argument stands but its citation does not. The master
plan sends the reader to `daemons/database/main.py` for the
`grpc.health.v1` Watch deadlock. The short comment there is at
`:8050-8063`; the long account is in
`shakenfist/util/grpc_channel.py:82` onwards. F5's claim that no
DatabaseService handler is anything but unary-unary is verified -- the
proto declares no `stream` RPC at all.

### S5 — The counts have moved again

| Fact | Previously recorded | Actually |
|---|---|---|
| RPCs on `DatabaseService` | 245 | 252 |
| `repeated` declarations in the proto | 104 | 106 |
| Distinct reply message types | 116 | 119 |
| Registry entries | 74 | 76 |
| `SILENT_FAILURE_ARMS` entries | 46 | 45 |
| `database_load_budget.yaml` | 1,290 lines | 1,290 lines |
| `except OperationalError` handlers in `mariadb.py` | 244 | 251 (about 35 return `[]`, was 36) |

The registry's growth to 76 is S1's two blob RPCs. The drop to 45
silent-failure arms is #5425's entry correctly moving to
`CONVERTED_HANDLERS`. Neither is a defect; both make a figure quoted
in three places wrong. Step 0c fixes them at source and states that
the counts are a moving target, so the next reader does not treat a
stale number as a regression.

### S6 — The derivation precedent fits the shape but not the arithmetic

`shakenfist/data/database_load_budget.yaml` is 1,290 lines, generated
by `tools/derive-database-load-budget.py` (693 lines) and read through
one loader (`shakenfist/schema/database_load_budget.py:34`) by
`client/ctl.py:821`, `tools/generate-database-load-rules.py:147`,
`deploy/shakenfist_ci/load_budget.py:482` and four test modules. Its
`_doc` block records `derived_from: sfcbr`, the window, "181 points at
1800s", the cluster shape, the method and the caveats, and its header
carries the rule D4 adopts: "DO NOT hand-edit levels to make a check
pass. A budget that tracks whatever the code currently does is not a
budget."

The caveat is that the generator fits **mean rates** by least squares
against instance count, keeping a slope only where r² >= 0.30. A reply
bound needs a maximum or a high quantile, not a mean. So D4 copies the
file's shape -- shipped YAML, a `_doc` block recording derivation, a
generator, a refusal to hand-edit -- and not its statistics.

### Nothing else moved

Verified and unchanged: the 64-worker thread pool
(`daemons/database/main.py:8035`); `_grpc_call`'s retry codes; the
cap band test pinning `16MiB <= cap <= 64MiB`
(`tests/test_grpc_channel.py:99-119`) against a set value of 32MiB
(`util/grpc_channel.py:60`); the three `capped` RPCs having no
more-available field of any kind; `ListUnclaimedWorkQueueRows` being
already in phase 2's intended shape; and the iterate/complement/gate
rule at `coding_rules.md:441` onwards. The watchdog-petting citation
has drifted from `mariadb.py:920-934` to `:928-944`.

## Decisions

**D1. Keyset pagination is the general mechanism, and server
streaming is declined.** Q1 offered three options and phase 1 found
the answer already shipped: `GetObjectsByState` carries
`page_size`/`after_uuid`/`more_available`, keyset rather than
`OFFSET`, with the loop in the caller and a stated mixed-version rule.
Two more RPCs have since landed in the same shape (S1). A second
mechanism would have to justify itself against a working precedent
with a rolling-upgrade story, and streaming cannot: it holds one of 64
server threads for a client's whole read rather than for one query, it
leaves `_grpc_call`'s unary retry path -- which absorbed the
database-tier rolling restart of issue 3430 and is why a "not found"
can be trusted -- with no safe default, since a mid-stream failure has
already delivered rows, and this service's one encounter with
streaming was the health-Watch deadlock. None of those is fatal alone.
Together, against an alternative that already works, they settle it.

The decision that cost the most thought is **where the loop lives**,
and the answer is the caller, following the precedent rather than
convenience. A loop in the client wrapper would make N round trips
behind a caller that believes it made one call, which is the
watchdog-budget hazard the master plan names. Phase 1's F10 found that
hazard softened -- `_grpc_call` now pets the watchdog between attempts
-- but softened is not removed: a wrapper-side loop is still N timeout
budgets of wall time inside one apparently atomic call. Keeping the
loop in the caller also keeps "did I see everything?" in the one place
that can answer it.

The loop's location would be overturned by a measured case where a
caller-side loop cannot keep within one watchdog budget per page. The
decision to decline streaming would be overturned by a per-page cost
measurement showing keyset paging cannot serve the top talker inside one
timeout budget, since that is the case streaming exists for.

**D2. Four mechanism classes, assigned by what the caller needs, not
by how big the reply is.** The registry's four dispositions describe
what *is*; these describe what each becomes.

| Class | Mechanism | Which replies |
|---|---|---|
| Work list | Bounded by construction: `LIMIT N`, explicit ordering, plus a more-available signal. A complete and correct answer to "the next N to work on", not a truncation. | Sweep and queue reads whose caller drains a backlog. `ListUnclaimedWorkQueueRows` is the shipped example. |
| Complete walk | Keyset pagination in the `GetObjectsByState` shape, loop in the caller. | Any reply whose caller complements, gates or diffs against the whole set -- `FindInstances`, the `Get*Uuids` family. |
| Capped, needs a signal | Add `more_available` to the existing `limit`. No new query shape. | `GetObjectEvents`, `Dequeue`, `GetRecentTerminalOpStatesForTarget`. |
| Inherent | No change. The registry reason must name the structural cap. | The 16 `inherent` entries. |

The assignment rule is the one phase 1's table was built to support: a
caller that **iterates** can take a work list, a caller that
**complements, gates or diffs** needs a complete walk. Phase 1
classified 171 reads as 70 iterate, 25 complement and 76 gate, so
*gate* is the plurality. That is the finding this decision turns on: a
mechanism that protects only complement sets -- the `get_active_blob_uuids()`
shape everyone remembers from #3638 -- would leave the largest group
untouched. Where one wrapper serves both kinds of caller, the wrapper
gets the complete walk and the work-list caller passes a page size,
because the reverse makes the unsafe case the default.

`GetObjectEvents` is in the capped class alone: phase 2 adds
`more_available` to its existing `limit`. Neither of its callers needs a
complete walk, because absence fails safe at both. The rendering caller
(`external_api/base.py:3679`) only displays. The one reasoning caller,
`node_health.errored_node_affected_types()` (`node_health.py:197`),
returns `None` when its loop finds nothing, and the cascade's only
consumer then does nothing and retries next pass without recording the
node as cascaded (`daemons/cluster/main.py:960-964`); the wrapper's own
docstring says the same (`mariadb.py:8129-8135`). Events are newest-first
and the read is filtered to the health channel, so a short page yields the
current diagnosis or `None`, never a stale one. A future caller that gates
on the result would have to revisit this, and a third caller of
`GetObjectEvents` that gates on the result would overturn this
sub-decision.

The assignment rule and the snapshot rule below have their own reversal
conditions. The rule that a caller's need, not reply size, picks the class
would be overturned by a measured case where the two conditions admit no
site at all, since a class nothing can use is not a class. The snapshot
rule would be overturned by a converted complement caller observed missing
rows behind the cursor in a way its bracket or fail-safe did not catch.

**A looped walk is not a snapshot, and D2 does not claim it is.** The
shipped precedent says so twice: `get_objects_by_state_page()`'s
docstring (`mariadb.py:6119-6123`) records that "a page is never a
complete answer" for a caller treating the result as a complement set,
and that rows arriving behind the cursor are seen only on the next
walk; `protos/database.proto:926-928` repeats it. A row created or
transitioned behind the cursor is therefore absent from this walk, and
for a complement caller absence is the licence to delete, where one
unbounded `SELECT` at least gives a single consistent read. So "complete
walk" is the class a caller is *sent to*, and a site converts only
under one of two conditions, which phase 3 shows per site:

1. **Absence fails safe.** A row missed behind the cursor leads to
   "left alone until the next pass", never to a deletion or a
   "no fault" verdict acted on at once. The deleted-object sweep is
   this shape: it acts only on each uuid a page names.
2. **The walk is bracketed.** The caller re-walks until a pass sees no
   new rows, or checks a generation or version guard before acting.

A complement caller meeting neither stays on the unbounded read and stays
registered `unbounded`, with the issue named and a reason recording why the
caller cannot be paged; phase 3 does not page it. It is not `inherent`:
that disposition means the code owns the size, and a row count is not that
however hard it is to page. If a disposition distinguishing "unbounded and
known to be unconvertible" from "unbounded and not yet addressed" is wanted,
phase 4 adds it to `DISPOSITIONS` explicitly. Because converting any complement caller
contradicts the two comments quoted above, phase 3 rewrites
`mariadb.py:6119-6123` and `protos/database.proto:926-928` to state the
conditions rather than a blanket prohibition.

**D3. The three `capped` RPCs are phase 2's work, not phase 3's.**
They already have a `limit`; what they lack is any way for a caller to
tell a full page from an exhausted one, which the master plan's
mission statement says must be impossible. Adding `more_available` to
an existing `limit` is a reply-field addition with no query change and
no cursor, so it is the cheapest correctness win in the plan and sits
naturally beside phase 2's other bounded-by-construction work.
`GetObjectEvents` is the one to watch: it is the RPC that failed most
often in #3638, it is still registered in `SILENT_FAILURE_ARMS` as
answering a failed read with an empty list, and those are two
different defects on one RPC. Phase 2 adds the signal; the silent
failure stays phase 3's or #3638's. This would be overturned by
phase 2's `more_available` work proving to need the same query change
as the silent-failure fix, in which case the two ship together.

**D4. The bound is a pair -- a row cap and a byte budget -- and this
phase sets neither number.** Q3 asked whether the bound is global or
per-RPC. The answer is per-RPC, expressed as two numbers rather than
one, following `GetBlobEntries`, which is already bounded by
`BLOB_ENTRY_PAGE_MAX_ROWS = 1000` *and* `BLOB_ENTRY_PAGE_NAME_BYTES =
1 MiB` (S1). The reason the pair is necessary rather than tidy is S2:
a `FindInstances` row carries an unbounded LongText `user_data`
column, so no row cap bounds the reply's size, and conversely a byte
budget alone gives a caller no stable page size to iterate.

The pair bounds the page, not the row. `GetBlobEntries` always holds at
least one row so a walk can advance (`mariadb.py:11557-11559`, `:11583-11584`),
which is sound there because `name` is its one short variable-length field.
A single `FindInstances` row can exceed any budget through `user_data`
alone, so a page of one can still fail the receive cap. Phase 2 picks from:
a per-row size limit at write time; a narrower projection for the walking
callers that omits `user_data` and `ssh_key` (most need uuid and placement);
or stating that the residual is the row, with D7's server send cap as the
backstop. The projection is also a secret-lifetime reduction: `ssh_key`
and `user_data` are secret-bearing and were kept out of the cached model
for that reason (`docs/developer_guide/database_internals.md:173-181`),
so omitting them stops every cluster-wide walk shipping credentials into
client memory, and phase 2 weighs it on that basis as well as on bytes.
A write-time limit is prospective only and is a change to the instance
create contract, so it bounds nothing already stored; phase 2 reads it as
a complement to the send cap, not as a bound on the existing population.

The numbers are deliberately not chosen here, which is the operator's
decision of 2026-12-28 and the one a reviewer is most likely to argue
with. The argument against choosing now is that the measurement
available cannot support it. Phase 1's histogram is real -- 19.8
million replies, nothing above 1MiB -- but it measures exposure
*realised*, not exposure: both RPCs that actually failed in August
have since been paginated or capped, so the quiet tail is partly the
stopgaps' own doing, while 53 registry entries remain unbounded by
construction and are quiet because sfcbr is small. A bound set from
"the largest thing one small cluster sent in three and a half days"
would be the 4MiB default in new clothes, which is the mistake this
plan exists to stop repeating. The histogram's top occupied bucket
also spans 256KiB to 1MiB, so the true peak is not visible, and D2 of
phase 1 correctly forbids re-cutting the buckets.

What this phase fixes instead is the **derivation**, which is what
makes the eventual number defensible:

- The numbers live in shipped YAML with a `_doc` block recording the
  window, the cluster, the sample count and the method, generated by a
  tool and never hand-edited to make a check pass. That is
  `database_load_budget.yaml`'s shape and its header rule, adopted
  verbatim (S6).
- The statistics are *not* that file's. It fits mean rates by least
  squares; a bound needs a high quantile or a maximum. The byte figure
  comes from the histogram's upper quantiles per operation, and the
  row figure from the instrument D6 specifies.
- Each per-RPC pair carries the caller class from D2 that justifies
  it, so a later reader can tell a bound chosen for a work list from
  one chosen for a complete walk.

This would be overturned by a measurement window that exercises the
unbounded replies, which would make a derived figure defensible now.

**D5. Q2's enforcement needs a third check, because the two that
exist cannot see the defect this phase found.** `REPLY_FIELD_BOUNDS`
ratchets the *field* surface and `SILENT_FAILURE_ARMS` registers
*handlers* that answer a failed read with an OK status. Issue #5471 is
neither: four `_direct_find_*` accessors convert an `OperationalError`
into `[]` one frame below a handler whose `except` arm looks correct,
and because `SILENT_FAILURE_ARMS` derives its completeness by walking
the servicer, all four passed a check designed to find exactly this.
That is a structural blind spot, not four missing entries. A narrower
reason the four passed: `FindObjectsFailedReadTestCase`
(`tests/test_database_servicer_failed_reads.py:464`) already covers
these handlers but injects `ValueError`, which does reach the `INTERNAL`
arm. A parameterised case injecting `OperationalError` fails today for
all four and passes for the two that raise, so the change that fixes
#5471 has that cheap direct guard as well as the registry -- but only if
the error is raised *below* the accessor, by patching
`mariadb._get_engine` (or the connection's `execute`) so the accessor's own
`except OperationalError` arm runs. The existing case patches the accessor
itself (`mock.patch(f'shakenfist.mariadb.{helper}', ...)`, `:463-464`),
which also replaces that arm, so an injected `OperationalError` would reach
the handler's `except Exception` arm and the test would pass against the
defect. `HANDLERS` (`:448-454`) lists only the four defective handlers, so
"passes for the two that raise" also requires adding `FindNamespaceKeys`
and `FindMappingRules`.

So the taxonomy is enforced at the **accessor**, which is where the
decision about what a failed read means is actually taken: every
`_direct_*` function whose `except OperationalError` arm returns a
list-shaped value is registered with a disposition, exactly as the
handlers are. Phase 1 counted the population as 36 of 244 `except OperationalError`
handlers in `mariadb.py` returning `[]`; a crude re-count at this
phase finds about 35 of 251. The exact population is derived in phase 4
when the registry is written; this phase does not pin it.

Q2 also asked whether the distinction should be type-level. It should
not become a universal `PartialList`: 58 wrappers and 171 call sites
is a refactor with its own risk, and phase 1 found the table's
verdicts can be wrong, so a type derived from them would encode the
errors. The narrower form already in the tree is right --
`ObjectsByStatePage(uuids, more_available)` is a named tuple at the
public layer for the paginated accessors only, with the `_page`
suffix as the naming convention and `None` still meaning a failed
read. Paginated accessors get the type; the rest get the registry and
the table. This would be overturned by a parameterised `OperationalError`
case over the `Find*` handlers proving cheaper to keep complete than an
accessor registry.

**D6. The row-count instrument is specified here and built in phase
2.** D4's row figure needs a rows-per-reply measurement, and S2 found
none exists. The temptation is to add it here, since phase 1 left the
seam open: `_ReplySizeInterceptor` already wraps the response
serialiser, and the reply message is in hand at that point.

It is still phase 2's. This phase decides nothing that the row data
would change -- D4 sets no number by the operator's decision -- so
building the instrument here would be implementation in a decisions
phase for the benefit of a later one. Phase 2 is the first phase that
must choose a figure, so it owns the instrument that justifies it, and
owning it means it cannot quietly set a number without one. That also
sequences phase 2: it ships the instrument first, then reads it after a
stated minimum window on an operator cluster before choosing any pair,
because a pair chosen from reasoning rather than data is the failure D4
exists to prevent. Phase 2 therefore lands as two pull requests in
order, without adding a phase row: the `more_available` signals for the
three `capped` RPCs plus the instrument first, the derived pairs after
the window, so the cheapest correctness win is not held behind the
measurement.

The specification, so phase 2 does not redesign it: count the repeated
field's length for the registry's own fields, labelled by `operation`
as `database_reply_bytes` is, and observe it from the same interceptor
rather than a second one. A gauge of the maximum is not enough -- the
derivation wants a quantile -- so it is a histogram, and its
boundaries are a phase 2 decision taken under the same
cannot-be-re-cut constraint as D2 of phase 1. This would be overturned
by the reply-size histogram's per-operation quantiles bounding rows
closely enough that a row instrument adds nothing.

**D7. Q4's cap reduction keeps its phase 5 slot, and gains a
precondition.** The measurement makes the reduction attractive:
nothing in 19.8 million replies exceeded 1MiB, so a cap far below the
32MiB stopgap is defensible on evidence rather than on headroom. Two
things must be true first.

The cap must not be lowered while any reply is still unbounded by
construction, because a client-side cap on an unbounded reply converts
a correctness bug into an outage: the caller gets `RESOURCE_EXHAUSTED`
and no data, which is the failure mode #3638 *is*. So the reduction
follows phase 3, not merely phase 4's enforcement.

And the server should gain the `grpc.max_send_message_length` the
master plan's Future work describes, so an over-large reply fails as a
query naming the RPC and the size rather than as a transport error at
a client that did nothing wrong. Phase 0 promotes that from Future
work to a phase 5 precondition. `tests/test_grpc_channel.py:99-119`
pins the cap to the band `16MiB <= cap <= 64MiB`, so phase 5 moves the
band and states the new justification in that test, which is where
phase 1's F10 said it belongs.

D2 admits replies that stay unbounded (S3 expects `FindInstances` to be
one), so this precondition needs a rule for them. The residual set must
be empty: a complement caller that cannot be converted is a phase 5
blocker, escalated to the operator rather than waived, and the server
send cap is the backstop only for a reply that is merely large, never a
licence to lower the client cap under an unbounded one. Phase 5 starts
by listing the replies still registered `unbounded`; a non-empty list
means the cap stays where it is.

This would be overturned by evidence that a client-side cap reduction
can ship safely while some reply is still unbounded.

## Step plan

Steps run in sequence. 0a and 0c both edit the master plan and must
not run in parallel.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 0a | high | opus | none | **Replace the master plan's Open questions section with a Decisions section answering Q1 to Q4.** In `docs/plans/PLAN-grpc-bounded-replies.md`, the section currently at `## Open questions` (around `:192`) holds Q1 to Q4 at `:196`, `:254`, `:282` and `:289`. Rewrite it as `## Decisions`, carrying D1 to D7 from `docs/plans/PLAN-grpc-bounded-replies-phase-00-decisions.md` -- read that file in full first, including its "What the survey found". Each decision states the answer, the reasoning, and what a later phase would have to show to overturn it. Keep the three mechanism descriptions from Q1 as the *reasoning* behind D1 rather than deleting them, because the argument against streaming is the part a future reader will want; but they stop being open options. Do **not** preserve the "Current recommendation, to be confirmed or overturned in phase 0" paragraph -- it is now answered, and leaving it reads as though the decision is still open. State explicitly that Q3 sets no number and why, citing the operator's decision and the exposure-realised-versus-exposure argument in D4; a reviewer who skims will otherwise read the absence of a figure as an omission. Where the section's Q2 text quotes the `SILENT_FAILURE_ARMS` size, carry it into D5 as **45** entries at `:55`, not 46 at `:56`. Amend the Mission and problem statement (`:158-166`) so it no longer claims every reply is bounded: every list-shaped reply is bounded, or is registered as unconvertible with the caller condition that prevents it (D2). Change no other section. |
| 0b | high | opus | none | **Write the reply-size contract into the developer guide.** In `docs/developer_guide/database_internals.md`, phase 1 added a "Reply size" section at `:909` covering the four registry dispositions, the registry's location and ratchet, and the `database_reply_bytes` histogram. Extend it -- do not start a second section -- with what a *caller* and a *reply author* are promised, from D1, D2, D4 and D5 of the phase plan (carry the reasoning, not the D-labels: the `check-plan-phase-references` hook rejects them outside `docs/plans/`, so the guide states each rule and its reason and links the master plan): the four mechanism classes and which reply gets which, the rule that a caller which complements, gates or diffs needs a complete walk while one that iterates may take a work list (and the two conditions under which a looped walk is safe for a complement caller, since it is not a snapshot), the row-cap-and-byte-budget pairing and why a row cap alone does not bound bytes (name `user_data`'s LongText column, `shakenfist/schema/instance_data.py:92`), and the accessor-level registration D5 requires with the reason `SILENT_FAILURE_ARMS` cannot see issue #5471. Cross-reference the three worked precedents by `file:line`: `GetObjectsByState`'s keyset shape, `ListUnclaimedWorkQueueRows`' bounded-by-construction shape, and `GetBlobEntries`' row-plus-byte pairing (`mariadb.py:11527-11528`). Keep `ARCHITECTURE.md` and `AGENTS.md` untouched and say so in the commit message: this is subsystem detail and neither file says anything about reply bounds today. |
| 0c | medium | sonnet | none | **Re-scope phases 2 to 5 and correct the master plan's stale facts.** Two jobs in `docs/plans/PLAN-grpc-bounded-replies.md`. First, rewrite the Execution rows for phases 2 to 5 against the decisions: phase 2 gains the three `capped` RPCs (D3) and the row-count instrument (D6); phase 3 keeps the complete-walk conversions and inherits #5426's constraint that `GetAllTrustedIssuers` must not be paginated without deciding its duplicate-issuer call site; phase 4 is accessor-side enforcement (D5) as well as caller-side; phase 5 gains the server send cap as a precondition (D7). Do not renumber or add rows. Second, correct these facts at source, each verified by the phase 0 survey: 245 RPCs is now **252**; 104 `repeated` declarations is **106**; 116 reply message types is **119**; the 73 of them in reply messages is **75**, the one transitive entry remaining `OverbookedNode.dimensions`; the registry is **76** entries, not 74; `SILENT_FAILURE_ARMS` holds **45** entries, not 46 at `:56` -- it is at `:55` (if step 0a has already moved the sentence into D5, verify it there); the Dependencies section's pagination line numbers at `:474-502` are all stale (`page_size`/`after_uuid`/`more_available` are `protos/database.proto:929`/`:931`/`:937`; `ObjectsByStatePage` is `mariadb.py:5538`; `_direct_get_objects_by_state_page()` is `:5548`; `get_objects_by_state_page()` is `:6111`; the cursor is `scheduled_tasks.py:129` and `:1866-1887`); the watchdog-petting citation is `mariadb.py:928-944`, not `:920-934`; `replaced_holds`/`displaced_holds`/`overbooked_nodes` are `protos/database.proto:3089`/`:3090`/`:3094`; and the Watch-deadlock account is in `shakenfist/util/grpc_channel.py:82` onwards, not in `daemons/database/main.py` as `:213-214` says. Also rewrite the passage at `:113-117` which says whether anything has crossed the cap "is not recorded anywhere" and calls the framing latent exposure until the histogram answers: the histogram has answered, so say that nothing exceeded 1MiB across 19.8 million replies in a three and a half day window on one small cluster, and that the exposure is still latent but is now measured rather than unrecorded. Two more stale ranges in that Dependencies section need replacing: the keyset `LIMIT` arithmetic cited at `:5364-5370` is now `mariadb.py:5578-5585`, the keyset filter `object_uuid > after_uuid` cited at `mariadb.py:5335` is now `:5576-5577`, and the mixed-version rule cited at `mariadb.py:5566-5574` and `:5589-5593` is now about `:5783-5807`. In the phase 2 and phase 3 Execution rows, state that `GetObjectEvents` gets `more_available` in phase 2 only (D2: absence fails safe at both its callers, so it is not converted to a complete walk), and that phase 3 rewrites `mariadb.py:6119-6123` and `protos/database.proto:926-928` per D2. The phase 3 row's title also drops `GetObjectEvents` from its list of unbounded reads (editing a title is not adding a row). Fix three statements which still describe phase 2 as small and independent: the Dependencies sentence at `:444-446` ("Phase 2 is independent of the phase 0 decision") becomes a statement that phase 2 now depends on D3, D4 and D6; the "In this project" sentence at `:601-602` ("a small, well-understood change to three call sites") describes phase 2's new size -- three `capped` RPCs, a new histogram and the plan's first derived numbers -- and its effort and model are reconsidered accordingly. Rewrite the Dependencies paragraph at `:504-509` so the eventlog plan's deferred cursor pagination for `GetObjectEvents` is recorded as answered by D2 (a `more_available` signal, not a cursor) rather than as "coming due". Phase 2's row also says it ships the row instrument first and sets the per-RPC pairs only after a stated minimum measurement window (D6). Add one sentence where the counts appear saying they move with the proto and are correct as of this phase, so the next reader does not read drift as regression. Also reword the four remaining references to the removed questions: `:483` ("what Q1 was going to decide") gets the same past-tense treatment as `:440` -- a historical record of why phase 1 ran first, so reword it rather than deleting it; `:327` and `:368` ("the taxonomy in Q2", "the Q2") should point at D2, and `:440` ("the options are already drafted in Q1 to Q4 above") should be put in the past tense without the Q labels ("the options had already been drafted and every one of them deferred to phase 1's evidence") -- it is a deliberate historical record of why phase 1 ran first, so reword it rather than deleting it. Phase 2's row also says it lands as two pull requests in order (signals and instrument, then derived pairs), and phase 5's row says its first act is listing replies still registered `unbounded`, any of which blocks the cap reduction (D7). The phase 1 plan's `244`/`36` `except OperationalError` figures (`PLAN-grpc-bounded-replies-phase-01-audit.md:320`) are a closed historical record and are deliberately not amended. After the decisions land, update the paragraph in `docs/plans/index.md` that states phase 0's conclusions so it matches the Decisions section. Finally add to Future work: `FindInstances`' `node=` filter is applied client-side rather than pushed to SQL (`instance.py:4339` onwards), so each per-node cleaner call fetches the whole cluster. |

## Risks and mitigations

- **A decisions phase can look like progress while deciding nothing
  falsifiable.** The failure mode is a Decisions section that restates
  the options and picks the obvious one. *Mitigation:* every decision
  here names what would overturn it, and three of them (D3, D5, D6)
  move scope between phases, which is a change a reviewer can check
  against the Execution rows. The management session reads 0a's output
  against this file and rejects any decision that arrives without its
  reversal condition.
- **D4 sets no number, so phase 2 could set one with no better
  evidence.** *Mitigation:* D6 makes the row instrument phase 2's own
  deliverable, so phase 2 cannot choose a row figure without first
  building the thing that measures it, and D4's adopted header rule
  forbids hand-editing a level to make a check pass. The management
  session checks that 0c's phase 2 row names the instrument.
- **The byte figure is derived from a histogram whose top bucket spans
  two octaves**, so "the peak is under 1MiB" is the most precise
  statement available and a bound set just above it may be set against
  an invisible peak. *Mitigation:* D4 requires upper quantiles per
  operation rather than a single global peak, and the buckets cannot
  be re-cut without discarding the series, so the honest options are a
  second instrument or a conservative multiple. Named here so phase 2
  chooses knowingly rather than discovering it.
- **#5471 is out of scope but changes what several callers are
  promised.** A caller that today reads `[]` from a failed `Find*`
  will raise once it is fixed, and phase 1's table classified those
  callers against the truncating behaviour. *Mitigation:* D2's
  assignment rule is written against what the caller *needs*, not
  against what it currently tolerates, so the classification survives
  the fix. Phase 3's conversions re-check each affected verdict, which
  0c records in its row.
- **Correcting line numbers is the kind of work that goes stale
  between planning and review.** *Mitigation:* 0c states the figures
  it verified and the commit records the sha they were verified at, so
  a later mismatch is dated rather than mysterious.

## Definition of done

- [ ] The master plan has no `## Open questions` section and no
      sentence describing Q1 to Q4 as open. *Check:*
      `grep -n "Open questions\|to be confirmed or overturned" docs/plans/PLAN-grpc-bounded-replies.md`
      returns nothing.
- [ ] Each of D1 to D7 appears in the master plan's Decisions section
      with a stated reversal condition. *Check:* read the section;
      every decision contains a sentence beginning "This would be
      overturned by" or equivalent naming evidence, not merely a
      rationale.
- [ ] The master plan states that Q3 sets no numeric bound, and why.
      *Check:* the Decisions section contains both the phrase
      "exposure realised" (or the argument it names) and an explicit
      statement that no byte or row figure is chosen in this phase.
- [ ] The four mechanism classes of D2 each name which replies they
      cover, and `FindInstances` is assigned to the complete-walk
      class. *Check:* `grep -n "FindInstances" docs/plans/PLAN-grpc-bounded-replies.md`
      returns a hit in the Decisions section.
- [ ] `database_internals.md`'s "Reply size" section covers the
      mechanism classes, the row-plus-byte pairing and the
      accessor-level registration, and there is exactly one such
      section. *Check:*
      `grep -c "^## Reply size\|^### Reply size" docs/developer_guide/database_internals.md`
      returns 1.
- [ ] The row-cap-does-not-bound-bytes argument names a concrete
      unbounded column. *Check:*
      `awk '/^### Reply size/,0' docs/developer_guide/database_internals.md | grep -c user_data`
      returns at least 1. The bare file-wide grep is not the check:
      `user_data` already appears at `:174`, in the secret-bearing
      columns list, so a file-wide hit proves nothing.
- [ ] Every count corrected by 0c matches the tree. *Check:* run each
      and compare to the plan's figure --
      `grep -c '^  rpc ' protos/database.proto` (252),
      `grep -cE '^\s+repeated\s+[A-Za-z0-9_.]+\s+[a-z_0-9]+\s*=' protos/database.proto`
      (106 -- a bare `grep -c 'repeated '` returns 111, because five
      comments discuss repeated fields in prose),
      and the registry and silent-failure entry counts by reading the
      two test modules' dicts. The registry's `*Reply.field` keys number 75
      and the total 76.
- [ ] No stale line reference the survey listed survives. *Check:*
      the `grep -nE` for the stale numbers 5335, 5364, 5566, 5589, 5898,
      3052, 3053, 3057, 897, 899 and 905, each preceded by a character that
      is neither `#` nor a digit, over
      `docs/plans/PLAN-grpc-bounded-replies.md`, plus the `920-934` and
      `1879-1890` ranges as fixed strings, returns nothing; the leading
      class excludes issue numbers such as `#3052`, and any remaining hit
      is read by hand.
- [ ] No reference to the removed questions survives. *Check:*
      `grep -n 'Q[1-4]' docs/plans/PLAN-grpc-bounded-replies.md`, read by
      hand; a hit is acceptable only inside the Decisions section naming
      what a decision answers.
- [ ] The Execution rows for phases 2 to 5 reflect the scope moves,
      and the row count is unchanged at seven. *Check:* the table has
      seven phase rows; phase 2's names the `capped` RPCs and the row
      instrument, phase 5's names the server send cap.
- [ ] The master plan's only `SILENT_FAILURE_ARMS` count reads 45 at
      `:55`. *Check:* `grep -n 'SILENT_FAILURE_ARMS' docs/plans/PLAN-grpc-bounded-replies.md`,
      read by hand.
- [ ] No code file changed. *Check:*
      `git diff develop --stat -- shakenfist/ protos/ tools/` is
      empty.
- [ ] `pre-commit run --all-files` passes, or any failure is
      identified as unrelated to this change with the reason stated.
- [ ] `python3 tools/check-plan-status.py` reports agreement.

## Back brief

Before executing any step, back brief the operator on your
understanding of this phase and how the work aligns with it.

**Gates -- do not proceed past these without explicit agreement:**

- **D4's pairing of a row cap with a byte budget.** It makes every
  per-RPC bound two numbers instead of one, and phases 2 and 3 are
  written against it. The precedent is real (`GetBlobEntries`) but one
  RPC with no production caller is a thin precedent to bind a protocol
  to. Agree it before step 0a.
- **D2's rule that a looped walk is not a snapshot.** It forbids
  paging a complement caller unless absence fails safe or the walk is
  bracketed, so some sites stay unbounded. Phase 3 is written against
  it and rewrites two shipped comments; agree before step 0c.
- **D5's accessor-level registry.** It adds a third enforced register
  to a service that already has two, and the population is roughly 35
  entries, the exact figure derived in phase 4. The alternative -- extending `SILENT_FAILURE_ARMS` to walk
  accessors as well as handlers -- is cheaper and was not chosen
  because one register answering two different questions tends to
  answer neither; that trade is the operator's to confirm.
- **D3 and D6, which move scope into phase 2.** Phase 2 was the small,
  independently shippable phase. It gains the three `capped` RPCs and
  the row instrument, which makes it the phase that sets the plan's
  first real numbers. Agree before 0c rewrites its row.

**Surfaced as information, no decision needed:**

- S1, that a byte-bounded reply already exists in the tree, and S2,
  that no row measurement does.
- S3, that `FindInstances` is the measured top talker and carries no
  limit of any kind.
- That #5471 is filed and out of scope, and that phase 1's caller
  table has been corrected where it said the opposite.
- D7, that the cap reduction now waits on phase 3 rather than phase 4,
  and gains the server send cap as a precondition.

## Execution notes

(Added as the phase runs.)

## Results

(Added at close-out.)
