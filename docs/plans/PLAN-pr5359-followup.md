# Follow-up to PR #5359: which nodes can serve a blob transfer

## Prompt

Before responding to questions or discussion points in this document,
explore the shakenfist codebase thoroughly. Read relevant source files,
understand existing patterns (object lifecycle, state machines, MariaDB
storage via the three-layer direct/gRPC/public pattern, Pydantic schemas,
daemon architecture, operation queue system, event logging), and ground
your answers in what the code actually does today. Do not speculate about
the codebase when you could read it instead. Flag any uncertainty
explicitly rather than guessing.

The code this plan is about is `Blob._attempt_transfer()`,
`Blob.request_replication()` and `Blob.incomplete_healthy_locations` in
`shakenfist/blob.py`; the node state sets in `shakenfist/node.py`,
`NODE_ACTIVE_STATES` in `shakenfist/constants.py`, and
`Node.get_daemon_state()` with the `node_daemon_states` rows beneath it;
the two iterator failure shapes this turns on,
`DatabaseBackedObjectIterator._find()` in `shakenfist/baseobject.py` with
`mariadb.get_objects_by_state()`, and
`mariadb._direct_get_node_daemon_state()`; and the replication arithmetic
in `shakenfist/daemons/cluster/main.py`. The pages are
`docs/developer_guide/state_machine.md` (the Nodes section) and
`docs/operator_guide/artifacts.md`.
[PLAN-grpc-bounded-replies.md](PLAN-grpc-bounded-replies.md) owns the
caller audit that one of these items belongs to, and
`docs/developer_guide/updating_docs.md` decides where a given fact goes.

## Situation

[PR #5359](https://github.com/shakenfist/shakenfist/pull/5359), from
external contributor FranprzDev, fixes a real bug in
`Blob._attempt_transfer()`. The method filtered its candidate sources by
removing locations on nodes in `Node.INACTIVE_STATES`, which is
`deleted`, `error` and `missing` only. `stopping` and `stopped` are in
neither that set nor `Node.ACTIVE_STATES`, and a stopped node keeps its
`BLOB_LOCATION` rows because nothing removes them while its daemons are
down. So a blob whose only copy was on a stopped node had a location
which could not answer on the transfer socket, and the fetch tried it
four times before reporting a transfer that would not work rather than
that there was no online source. The contributor's diagnosis of that is
correct, and so is his instinct to ask the positive question instead of
extending a denylist.

The change was reviewed under `MERGE-TEMPLATE.md` with teachy mode set
to **full**, which his history across the fleet earns: of nine pull
requests since 2026-12-16, six were closed by him with written reasoning,
and one of those came back reworked and landed. Wave 0's deterministic
scanners were clean on both revisions and both of its by-eye lists were
empty — the diff touches no control path and no packaging path. The
injection pass found nothing. The security pass found no vulnerability
and observed that the inversion is the safer direction, since the active
set is a strict subset of "not inactive", and that it matches the
fail-closed rule `mariadb.py` already records for node sets.

### Two revisions

**Revision 1** (`a47f7e8a61`) asked the question of the node table:
`online = {n.fqdn for n in Nodes([], prefilter='active')}`, used as an
allowlist. The correctness and security passes both found, independently,
that this makes `_attempt_transfer()` the first caller in the tree to
*complement* the result of `DatabaseBackedObjectIterator._find()` rather
than iterate it. `mariadb.get_objects_by_state()` returns `None` when the
query failed, deliberately distinct from `[]`, and `_find()` turns that
into an empty iteration with a warning. Its own comment says this is
tolerable "only because every iterator caller today iterates the result
rather than complementing it". So one transient database failure emptied
the source set, dropped every location, and raised `BlobMissing` — which
is not in `ensure_local()`'s retry tuple — while writing a durable audit
event asserting that the blob has no sources anywhere. The old denylist
failed the harmless way. That was posted to the pull request and the
rewrite offered to the contributor, because he found the bug and the
rewrite is the interesting half of the fix.

**Revision 2** (`50c7802ad0`, force-pushed) took the rewrite. It asks per
location via `Node.from_db()`, so a failed read of one named node is
distinguishable from an empty table; on the gRPC tier, which is what
every clustered deployment uses for this code path, an unreadable row
raises `DatabaseUnavailable` out of `_attempt_transfer()` instead of
reading as "no sources". It also hoists the filter and the empty check
above `ensure_filedir()` and the `open()`, which closes the zero-byte
`.partial` window, and it grew the tests from two to five. The central
claim was verified by experiment rather than read: with `blob.py`
reverted to `develop` and his tests kept, four of his five tests fail.

Revision 2 introduced one new defect of the same shape as the one it
fixes, which is item 1 below and which the contributor has been asked to
correct. Every finding in this plan was verified in the management
session rather than taken from a sub-agent's report.

This plan scopes what remains *after* whatever he lands: the
documentation, the consolidation his change makes overdue, and the test
coverage.

## Mission and problem statement

The question "may this node serve a copy of this blob?" is asked in three
places in `blob.py` and answered three different ways, and no page says
what the answer should be. That is the problem this plan closes.

`_attempt_transfer()` asks whichever way #5359 settles on.
`request_replication()` requires strictly `created`, per location, via
`Node.from_db()`. `incomplete_healthy_locations` denies `INACTIVE_STATES`
— and does it with a comparison that cannot ever be true, which is filed
separately as
[#5360](https://github.com/shakenfist/shakenfist/issues/5360).

Revision 2 settled part of this and sharpened the rest. The predicate
cannot be node state alone, because `stopping` and `stopped` fall outside
both sets; and it cannot be daemon state alone, because a node which dies
abruptly never retracts its own last claim to be running. **It has to be
both, and the reason is authorship**: the node state is what the cluster
concluded about the node and survives the node's death, while the daemon
state is what the node last said about itself and does not. That is the
finding that corrects this plan's first draft, which recommended the
daemon test on its own.

Meanwhile the Nodes section of `docs/developer_guide/state_machine.md`
never says which states count as active, never names `ACTIVE_STATES` or
`INACTIVE_STATES`, says nothing about whether an `initial`, `stopping` or
`stopped` node serves anything, and nowhere relates node state to daemon
state at all. The distinction this whole change turns on is undocumented,
which is a fair part of why it was got wrong in the first place, by us,
years before the contributor found it — and why the first draft of this
plan then recommended half of the answer.

## Fixed by the contributor before merge

Recorded so the follow-up does not go looking for work that is already
done. Each of these was a finding on revision 1 which revision 2 closed:

- **The complementing read.** Per-location `Node.from_db()` replaces the
  table scan, so the `_find()` claim in
  [PLAN-grpc-bounded-replies.md](PLAN-grpc-bounded-replies.md) survives
  intact. See item 2 for the one that did not.
- **The zero-byte `.partial`.** The filter and the empty check now run
  above `ensure_filedir()` and the `open()`, so a refused fetch leaves
  nothing for `ensure_local()` to read as a download in progress for the
  next five minutes. This was item 3 of the first draft.
- **Twenty-one round trips to answer a question about one to three
  rows**, all under the `blob-{uuid}-transfer` `NodeLock`. Now one to
  three reads.
- **The fixture did not pin the prefilter.** `fake_nodes()` now derives
  its answer from node states and raises `InvalidObjectPrefilter` for an
  unknown one, so the production code can no longer be changed to
  `prefilter='banana'` with the tests still passing. This was item 7.
- **`degraded` and `initial` were never exercised.** Revision 2 tests
  both, along with a mixed online/offline pair and a location naming a
  node which no longer exists. This was item 8.
- **`self.locations` was mutated in place.** Revision 2 builds a fresh
  list. Always safe, since the property rebuilds from a fresh query, but
  it is the loop `request_replication()` should be copying — see item 5.

## What was found, and what is being done about it

### Must fix

1. **A node which died abruptly is accepted as a source.** Revision 2
   tests only `Node.get_daemon_state('transfers')`. Every writer of a
   `node_daemon_states` row runs *on the node itself* — the daemons via
   `Daemon.record_exit()`, `sentinel_first`, `sentinel_last`, `queues`,
   `net`, `database`, and `sf-ctl` — and nothing cluster-side ever
   rewrites another node's daemon rows. The cluster daemon's missing-node
   branch writes `n.state = Node.STATE_MISSING` and an audit event and
   nothing else, and it drops blob locations only for *deleted* nodes and
   for errored nodes whose failure affected blobs. So a node which loses
   power, panics or is partitioned reads as `state == 'missing'`,
   `transfers == 'daemon-running'`, locations intact, and revision 2
   keeps it. `error` is affected the same way: a node marked error for an
   uploads-only storage fault keeps its locations and its running daemons
   by design. This is the contributor's own argument about `BLOB_LOCATION`
   rows outliving their daemons, applied to a second table.

   Demonstrated, not argued: a test written against his own fixture for a
   `missing` node with a stale `daemon-running` row **fails on revision 2**
   — a transfer is written naming the dead node — and **passes on
   `develop`**, because `missing` is in `INACTIVE_STATES`. Adding
   `if n.state.value not in Node.ACTIVE_STATES: continue` before the
   daemon read makes his five tests and that one all pass; every case then
   lands correctly, including a node degraded for an unrelated daemon
   (kept) and one degraded for transfers specifically (dropped).

   **Asked of the contributor** in
   [issuecomment-7878307972](https://github.com/shakenfist/shakenfist/pull/5359#issuecomment-7878307972).
   If it lands unfixed this becomes the first commit of phase 1, ahead of
   everything else here, because it is a regression against `develop` for
   the commonest node failure there is.

2. **A second conflation of "absent" with "unreadable", one layer down.**
   Revision 2 escapes `_find()`'s version of this problem but lands on
   another: `mariadb._direct_get_node_daemon_state()` catches
   `OperationalError` and returns `None`, which is also what it returns
   when the row does not exist. `Node.get_daemon_state()` turns `None`
   into `State(value=None, update_time=0)`, which reads as not-running, so
   on the direct path a failed read drops the location exactly as revision
   1 did. This paragraph originally called the exposure latent rather
   than live, on the reasoning that `_use_database_service()` sends every
   caller but `sf-database` and `sf-ctl` through the gRPC tier, where
   `_grpc_call()` raises `DatabaseUnavailable` instead. **The audit it
   commissioned found otherwise, and the claim is corrected here**: the
   `GetNodeDaemonState` servicer is itself a direct caller, so the
   `OperationalError` is swallowed inside `sf-database` and answered as a
   successful reply with `found=False`, which the client maps back to
   `None`. `_grpc_call()` never sees a failure to raise on, so the
   sentinel survives the tier and the exposure is live on every
   deployment shape rather than only on one with no
   `MARIADB_GATEWAY_HOSTS` configured. The caller audit recorded that
   correctly from the start; only this plan's summary of it was wrong.
   It is the same trap the next person will fall into. Record it where
   [PLAN-grpc-bounded-replies.md](PLAN-grpc-bounded-replies.md)'s caller
   audit records the `_find()` one, since it is the same family and that
   audit is the thing a future allowlist author will read.

3. **One predicate for "a node whose copy counts".** Collapse the three
   spellings into a single method on `Node`, and make the three callers
   use it. The honest form is **both** tests, for the authorship reason in
   the mission statement above:
   `n.state.value in Node.ACTIVE_STATES` *and*
   `n.get_daemon_state('transfers').value == Node.DAEMON_STATE_RUNNING`.
   Verified against all six cases rather than reasoned about. Note that
   the first draft of this plan recommended the daemon test alone and was
   wrong; revision 2 is what proved it, by implementing it. Tightening to
   `created` alone is the other wrong fix, because a node degraded for an
   unrelated daemon serves transfers perfectly well today. Sequenced after
   #5360, which fixes the broken comparison in two of the three callers
   and should not be rebased under.

### Should fix

4. **`Node.from_db()` without `suppress_failure_audit=True`.** Revision 2
   calls it bare, so a location naming a node which is gone writes an
   `attempt to lookup non-existent object` audit event, with a captured
   callstack from `util_callstack.get_caller()`, on every fetch attempt.
   The cluster daemon's `_node_name()` passes the flag for exactly this
   case, with the comment "a node which no longer exists cannot hold a
   copy of anything". Raised with the contributor; ours if he leaves it.

5. **`request_replication()`'s two-query mutation.** It iterates
   `self.locations` — a second, fresh query — while removing from
   `locations`, the first query's list. A location which appears between
   the two queries makes `locations.remove(node_name)` raise
   `ValueError`. Pre-existing and unrelated to #5359, except that
   revision 2's version of the same loop is the correct one and is what
   drew attention to it.

6. **The source size ratchet, and the hole it sits in.**
   `shakenfist/blob.py` is 1,636 lines on revision 2 against a baseline of
   1,618 in `tools/source-size-baseline`; it was 1,632 on revision 1, so
   this was true of both. `source_size_ratchet` is one of five jobs
   guarded against forks, so CI skips it and the pull request's green tick
   does not cover it — the check list reads `Source size ratchet
   skipping` in as many words. The contributor has been asked to raise the
   baseline entry with a reason in the description. **The review missed
   this on revision 1**: the fork-skipped lanes were reported as measuring
   nothing, and then not run locally either. The systemic half is in
   Future work.

### Should consider

7. **The operator-facing fact.** `docs/operator_guide/artifacts.md`
   already reasons about "every remaining copy is on a node which is
   down", next to its transient-fetch-failure material. After #5359 an
   operator who stops a node and then cannot launch an instance from an
   image whose only copy was there gets an immediate, differently-worded
   failure rather than four slow attempts. Three or four sentences,
   written once the retry classification in the open questions is
   settled, because the text depends on it.

8. **The Nodes section of `docs/developer_guide/state_machine.md`.**
   Say which states are active, name both sets, say what
   `stopping`/`stopped` falling in neither means — that code must filter
   positively on the active set rather than subtract the inactive one —
   and say how node state relates to daemon state, which is the part
   nothing anywhere records and the part item 1 turns on. This is the gap
   that made the original bug writable and the first draft of this plan
   wrong, and it is the page that should carry whatever item 3 settles
   on. A developer-guide fact, not an `AGENTS.md` convention and not an
   `ARCHITECTURE.md` shape change.

### Test coverage gaps

9. **No test gives the shuffle a real choice.** The multi-location case
   has one online source and one offline, so `random.shuffle()` cannot
   pick wrong, and revision 2 patches it out entirely. Two online plus one
   offline would show whether the filtered list is what gets shuffled.

10. **A stale comment in `test_daemon_cleaner_blob_recovery.py`** says the
    fetch path "filters its sources for inactive nodes", which both
    revisions make untrue. Harmless to behaviour — the self location is
    still not filtered — and a one-line fix, but it is the kind of comment
    that is read as documentation later.

11. **`fake_nodes()` is now unused scaffolding.** Nothing in
    `_attempt_transfer()` calls `Nodes()` any more, so the fake the
    contributor was asked to make faithful is no longer reached by
    anything. Delete it with the predicate work, not before: item 3 may
    want it back.

### Ignored

- `blob.py` passing 1,500 lines *as a design matter*. Trimming the
  comment block takes this diff's growth to roughly nil, and the file is
  not a split candidate. The baseline entry in item 6 is bookkeeping, not
  an admission that the file should be divided.
- The test's broad `except Exception`, and its sentinel-exception helper.
  Both are preferences; the tests work.
- The commit message's claim to ask "the way `request_replication()`
  does". It is still inaccurate on revision 2 — that function tests
  `n.state.value != Node.STATE_CREATED`, not daemon state — but item 3 is
  what makes the claim true, and the wording was raised with the
  contributor rather than tracked here.

## Open questions

- **Does item 3 belong to `Node` or to `Blob`?** A
  `Node.can_serve_transfers()` is the smaller change and reads where it
  is used. A `Blob.serving_locations` property is the one that actually
  removes the three-way duplication, because it owns the iteration too.
  Decide when writing it, with #5360's fix in front of you, since that
  changes what two of the three callers look like.
- **Is `BlobMissing` meant to be transient?** Items 7 and the retry
  classification both hang off the answer. `artifact_fetch_op.py` defers
  it with backoff, `instance.py` raises its own, and `ensure_local()` does
  not retry it. Those three cannot all be right, and the operator
  documentation cannot be written until it is known which is.
- **What should a node in `initial` with a running transfers daemon do?**
  Item 3's predicate admits it, because `initial` is in `ACTIVE_STATES`
  and the daemon test is what excludes a node which has not checked in. If
  a node can ever publish `daemon-running` before completing its first
  check-in, the predicate lets it serve. Nothing observed says it can;
  worth one look at the registration order rather than an assumption.

## Execution

**This plan was executed before it landed.** It was written on 2026-12-20
while reviewing #5359, and phases 1 and 2 were executed over the following
day inside #5359 itself, #5360 and #5372, none of which carried this file:
it sat on an unpushed branch and was never on `develop`. It is landed
after the fact, rebased onto `develop` as of 2026-12-22 and rewritten from
a survey of the tree, so that the record is true. The `Complete` cells
below are therefore evidence of what is in `develop`, not of this plan
having directed the work.

The phases did not land in the order they are numbered, and are not
renumbered, because the shas below are the link to the merged pull
requests. Phase 2's work landed first, inside #5359 (`3cfb14790b`, a
maintainer commit added to the contributor's branch) and #5360, and phase
1's documentation followed in #5372.

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. The regression, the audit and the documentation | - | Complete | fa59e3dea4 (#5372) |
| 2. One predicate, and the test gaps | - | Complete | c0f06c3893 (#5359), 9f5abc31af (#5362) |
| 3. Push audit, and two small test gaps | [PLAN-pr5359-followup-phase-03-push-audit.md](PLAN-pr5359-followup-phase-03-push-audit.md) | In progress | |

The `Merged` column records what put each phase on `develop`: the merge
commit of its pull request, or several where the phase landed over more
than one, and nothing where nothing has landed yet. Phase 1's regression
fix (item 1) landed with phase 2's work in #5359, not in #5372, which
carried its documentation and audit items.

### What landed, item by item

Each numbered item above, as found on `develop` at `e89bf72a4d`.

| Item | State | Evidence |
|------|-------|----------|
| 1. Dead node accepted as a source | Done | `3cfb14790b`; `blob.py:879` and `:885` test node state and the `transfers` daemon; pinned by `shakenfist/tests/test_blob_transfer_sources.py:130` |
| 2. Absent versus unreadable daemon-state read | Done, as an audit | `10d957824b`; `PLAN-grpc-bounded-replies.md:317-335`; the `baseobject.py` comment rewritten |
| 3. One predicate | Done | `Node.in_service` at `node.py:859-871` (#5360, `9866c5b97a`); the property is called at `blob.py:879` and `:1055`, and `incomplete_healthy_locations` at `:470` reaches the same active-state predicate through `in_service_fqdn_by_mesh_ip()` and `Nodes([], prefilter='active')` rather than through the property |
| 4. `suppress_failure_audit` | Done | `3cfb14790b`, `blob.py:873` |
| 5. `request_replication()` two-query mutation | Done | `blob.py:1051-1056` builds a fresh list from one read |
| 6. Source size baseline | Done | `269740f6d0`; `tools/source-size-baseline` agrees and the ratchet exits zero |
| 7. Operator documentation | Done | `59a4a35def`; `docs/operator_guide/artifacts.md`, "When no copy of the blob is online" |
| 8. Nodes section of `state_machine.md` | Done | `36e3eea796`, `b8b280f980`, `3d61a1f684`; `state_machine.md:584-640` |
| 9. Shuffle given a real choice | Partly done | Two online beside one offline exists at `test_blob_transfer_sources.py:141`, but `random.shuffle` is still patched out at `:80` |
| 10. Stale comment in `test_daemon_cleaner_blob_recovery.py` | Done | `3cfb14790b`; the comment at `:264` is accurate |
| 11. `fake_nodes()` | Done | `3cfb14790b` removed it; nothing under `shakenfist/tests` defines it |

Open questions: the first is answered, since the predicate is
`Node.in_service` on `Node`, with the daemon test composed at the one
caller which needs it. The third is answered in `state_machine.md`: an
`initial` node passes the first test and is refused by the second, and the
start order closes the window. The second is documented but not resolved:
`artifact_fetch_op.py` defers `BlobMissing`, `instance.py` raises its own
and `ensure_local()` does not retry it, and
`docs/operator_guide/artifacts.md` says the event text rather than the
exception distinguishes the cases.

### Phase 1: the regression, the audit and the documentation

Landed. Item 1 in #5359, items 2, 6, 7, 8 and 10 across #5359 and #5372.
Its definition of done was met: no node outside `ACTIVE_STATES` is accepted
as a source, with the missing-node test in the suite; the caller audit
records both conflations; the Nodes section names both sets and relates
node state to daemon state; the size baseline agrees with the tree.

### Phase 2: one predicate, and the test gaps

Landed, apart from the two gaps carried into phase 3. Items 3, 4, 5 and 11
in #5359 and #5360, with the tests moved to
`shakenfist/tests/test_blob_transfer_sources.py`.

### Phase 3: push audit, and two small test gaps

Not started, and the only remaining work in this plan.

The push audit runs `PUSH-AUDIT.md` over the `Merged` range of each phase
above, one pass per recorded merge rather than over a union of the ranges:
`c0f06c3893`, `9f5abc31af` and `fa59e3dea4`. The range comes from the
`Merged` column and not from `develop...HEAD`, which is empty once a phase
has merged.

Those ranges hold four commits this plan does not claim, and the audit
reads them because the audit reads the range rather than the plan's claims
about it. `fa59e3dea4` carries `7a74c7b17b` and `7fa8e85d21`, which are
unrelated bidi and wave 0 tooling work -- and which are the only shell
scripts anywhere in the audit. `c0f06c3893` carries the contributor's own
`22288fc820`, whose tests `3cfb14790b` then moved, and `09196c2a55`, an
empty `ci: trigger checks` commit which is now part of `develop`'s history
and cannot be taken back.

Two gaps from phase 2 are carried here, each small enough that an issue
may serve better than a plan step:

- **The shuffle is never exercised.** `random.shuffle` is patched out at
  `shakenfist/tests/test_blob_transfer_sources.py:80`, and the test at `:141`
  says in
  its own comment (`:142-144`) that it shows nothing about the shuffle.
  Closing it means letting one test run the real shuffle, or asserting
  that the list handed to `shuffle()` is the filtered one, with two online
  sources and one offline.
- **No `stopping` case.** The suite tests `stopped`, `missing`, `initial`
  and `degraded`, but never `stopping`, one of the two states the original
  bug turned on. Closing it means one more case beside `:90`.

Definition of done: the audit has run over each recorded range with
nothing blocking, its findings are fixed or recorded, and both gaps above
are closed or filed.

#### Audit of phases 1 and 2

Run on 2026-12-24 over all three ranges. Wave 1 passed on every range and
no style grep was vacuous, because every range contains Python. Fifteen
findings, pooled: one blocking, nine advisory, two facts of record and
three predating the plan. Both carried test gaps are closed, and the
shuffle assertion was mutation-tested twice.

The blocking one is the plan's own defect shape reproduced by the commits
which closed it: `docs/user_guide/artifacts.md:235-240` says an arriving
copy stops counting when its destination "is deleted, errored or goes
missing", enumerating `INACTIVE_STATES`, where the code filters
positively on the active set and `state_machine.md:596-602` -- from the
same series -- says never to subtract the inactive one.

Item 2's own summary was wrong and is corrected above: the gRPC tier does
not close the `node_daemon_states` conflation, because the servicer is
itself a direct caller and answers an unreadable read as a successful
`found=False`. The caller audit in
[PLAN-grpc-bounded-replies.md](PLAN-grpc-bounded-replies.md) had that
right; only this plan's paraphrase of it did not.

The findings are in
[PLAN-pr5359-followup-phase-03-push-audit.md](PLAN-pr5359-followup-phase-03-push-audit.md),
with a disposition for each. Findings 1 to 9 are one pull request, which
will also fill this phase's `Merged` cell and set the plan `Complete`;
findings 12 to 14 predate the plan and are issues.

## Future work

Not in scope, recorded so it is not rediscovered:

- **Fork-guarded quality gates measure nothing on exactly the pull
  requests least likely to have been checked.** Five jobs skip for a fork;
  `source_size_ratchet` is one, and item 6 is what it would have caught on
  both revisions. The approval click is deliberately the security
  boundary, and that is right, but a ratchet which only needs `wc -l` does
  not need to *run* the branch — `check_paths` and `code-formatters`
  already read a branch as data without executing it. Whether the
  read-only gates can move to that footing is a CI question worth asking
  once, not a change to make inside this plan.
- **Functional coverage for the original bug.** Everything here is
  mock-driven unit testing. A real "stopped node holds the only copy"
  scenario needs a multi-node cluster, a node stop and a fetch, which is
  expensive in CI. Worth wanting, not worth demanding.
- **Whether location rows should survive a node stop at all.** The whole
  defect rests on `BLOB_LOCATION` rows outliving the daemons that serve
  them. Sweeping them on a graceful stop would make every one of these
  filters unnecessary, and would also lose the information that the copy
  is still on that disk and will come back. A real design question,
  adjacent to
  [#5045](https://github.com/shakenfist/shakenfist/issues/5045).
- **Whether a dead node's daemon rows should be reconciled.** Item 1
  exists because nothing but a node itself ever writes its
  `node_daemon_states` rows, so a node which dies leaves a standing claim
  to be running. The cluster daemon already knows the node is missing.
  Having it mark the daemons of a missing node stopped would make the
  daemon state trustworthy on its own — and would also be a second writer
  of rows whose single-writer property is currently what makes them
  simple. Not required by item 3, which works without it.

## Administration and logistics

- **Original pull request**:
  [#5359](https://github.com/shakenfist/shakenfist/pull/5359), from
  FranprzDev, branch `fix/blob-transfer-online-source`. Revision 1 was
  `a47f7e8a61`; revision 2 is `50c7802ad0`, force-pushed over it. The
  review comments carrying the findings are
  [issuecomment-7874165631](https://github.com/shakenfist/shakenfist/pull/5359#issuecomment-7874165631)
  for revision 1 and
  [issuecomment-7878307972](https://github.com/shakenfist/shakenfist/pull/5359#issuecomment-7878307972)
  for revision 2.
- **Filed during the review**:
  [#5360](https://github.com/shakenfist/shakenfist/issues/5360), the
  always-true node comparisons in `incomplete_healthy_locations` and
  `request_replication`. It landed as #5362, and phase 2 followed it.
- **Predecessor**: [PLAN-pr5321-followup.md](PLAN-pr5321-followup.md),
  the same contributor's previous change through the same process.
- Nothing in this plan was fixed on the contributor's branch before
  merge; no pre-merge patch was applied. The suggested fix for item 1 was
  applied only in a disposable clone, to verify that it passes every case
  before it was recommended.
