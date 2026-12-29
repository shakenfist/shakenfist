# PR #5359 follow-up, phase 3: push audit, and two small test gaps

## Prompt

Before responding to questions or discussion points in this document,
explore the shakenfist codebase thoroughly. Read relevant source files,
understand existing patterns (object lifecycle, state machines, MariaDB
storage via the three-layer direct/gRPC/public pattern, Pydantic schemas,
daemon architecture, operation queue system, event logging), and ground
your answers in what the code actually does today. Do not speculate about
the codebase when you could read it instead. Flag any uncertainty
explicitly rather than guessing.

The code in range is `Blob._attempt_transfer()` and
`Blob.request_replication()` in `shakenfist/blob.py`, `Node.in_service`
and `in_service_fqdn_by_mesh_ip()` in `shakenfist/node.py`,
`NODE_ACTIVE_STATES` in `shakenfist/constants.py`, and
`DatabaseBackedObjectIterator._find()` in `shakenfist/baseobject.py`. The
tests are `shakenfist/tests/test_blob_transfer_sources.py`,
`shakenfist/tests/test_blob_replication_accounting.py` and
`shakenfist/tests/test_node_in_service.py`. The pages are
`docs/developer_guide/state_machine.md` (the Nodes section),
`docs/operator_guide/artifacts.md`, `docs/user_guide/artifacts.md`,
`docs/developer_guide/coding_rules.md`,
`docs/developer_guide/standards.md` and the four
`docs/developer_guide/api_reference/` pages. The tooling in range is
`tools/check-bidi.sh`, `tools/wave0-scan.sh`,
`tools/source-size-baseline`, `tools/comment-block-baseline` and
`.pre-commit-config.yaml`. `PUSH-AUDIT.md` is the runbook this phase
executes and `MERGE-TEMPLATE.md` is in range as a document.

## Planning effort

Medium. The audit pattern is established -- sixteen push-audit phase
plans exist in this repository, and
[PLAN-pr5321-followup-phase-02-push-audit.md](PLAN-pr5321-followup-phase-02-push-audit.md)
is the direct precedent, being the same contributor through the same
review process. What this phase carries that the precedent did not is
real Python in range, which is why every lens is spawned here where three
were declined there, and two carried test gaps which have to be closed
without the audit grading its own homework. Decisions 1 and 2 are the
judgement in this plan and the parts worth arguing with.

## Why this phase exists

Two things, and they are not the same thing.

`PUSH-AUDIT.md` run over this plan's recorded merges, which is the last
thing every master plan owes. It has particular force here: the whole
plan is a follow-up to an external contributor's pull request, most of
its work landed *before* the plan file did, and a maintainer commit was
added to the contributor's own branch. None of that got a second reading
as a whole -- #5359 was reviewed revision by revision, and #5362 and
#5372 were reviewed as themselves. The audit is the first time the three
ranges are read together.

And the two gaps phase 2 carried forward: `random.shuffle` is patched out
of every test in the suite, and no test covers a `stopping` source, which
is one of the two states the original bug turned on. Both are small, both
are in the file the audit is about to read, and the master plan's own
definition of done for this phase requires them closed or filed.

## Scope

In:

- `PUSH-AUDIT.md` over `c0f06c3893^1..c0f06c3893`,
  `9f5abc31af^1..9f5abc31af` and `fa59e3dea4^1..fa59e3dea4`, one pass per
  range, every wave and lens given a verdict or a recorded reason for
  having none.
- Closing both carried test gaps in
  `shakenfist/tests/test_blob_transfer_sources.py` (decision 1), with the
  shuffle assertion mutation-tested (decision 5).
- The two claims in the master plan which are wrong at any sha,
  corrected at source in the planning commit (survey findings 1 and 2).
- A disposition for every finding, written into this file.

Out:

- Fixing what the audit finds. Findings land as their own pull request
  (decision 7), so this phase's pull request carries this plan, the two
  tests and the audit record.
- Refreshing the line numbers in the master plan's item table. The table
  states its own anchor -- "as found on `develop` at `e89bf72a4d`" -- so
  drift against today's tree is not an error (decision 9).
- Any change to `_attempt_transfer()`'s behaviour. The two gaps are
  tests, not fixes; if a test cannot be written without changing the
  production code, that is a finding rather than this phase's edit.
- The four Future work items in the master plan, including whether a dead
  node's daemon rows should be reconciled. The audit may raise evidence
  for them; it does not act on them.

## What the survey found

Phase 3's section is, unusually, almost entirely accurate -- it was
written on 2026-12-22 from a survey of the tree rather than months in
advance. Two claims are wrong at any sha, and both are corrected at
source in the planning commit so a later step does not redo them. The
rest is drift against a stated anchor, which is not an error.

1. **The test file path is wrong in three places.** The file is
   `shakenfist/tests/test_blob_transfer_sources.py`; `.stestr.conf` has
   `test_path=./shakenfist/tests` and `tests/test_blob_transfer_sources.py`
   has never existed. The master plan writes the short form in item 1's
   evidence cell, item 9's evidence cell and twice in the Phase 3 section.
   **Corrected at source.**

2. **`blob.py:470` is not a caller of `Node.in_service`.** Item 3's
   evidence cell says the predicate's callers are "`blob.py:470`, `:879`
   and `:1055`". The first is
   `in_service: dict[str, str] = in_service_fqdn_by_mesh_ip()` in
   `incomplete_healthy_locations` -- a module function at
   `node.py:1065` which reaches the same active-state predicate through
   `Nodes([], prefilter='active')`, not the property. A bare grep for
   `in_service` hits the local variable name, which is how the cell came
   to be written. The single-definition claim holds in substance; the
   mechanism does not, and the cell as written would mislead anyone
   checking it. **Corrected at source.**

3. **Line drift, against a stated anchor, left alone.** `Node.in_service`
   is at `node.py:861-871`; the real property callers are `blob.py:879`
   and `:1053`, not `:1055`; item 1's daemon test is at `:883-884`, not
   `:885`; item 5's loop is at `:1050-1055`. Three logging-field commits
   (`50f6ad1c69`, `048b83f927`, `490e189e3e`) and #5376 moved
   `blob.py` by 28 lines since the anchor. See decision 9.

4. **Four commits inside the audited ranges are not named anywhere in
   the plan**, and two of them are unrelated work. `fa59e3dea4` carries
   `7a74c7b17b` ("Correct the gRPC and bidi hook documentation claims")
   and `7fa8e85d21` ("Scan the whole tree for zero width codepoints"),
   which between them touch `tools/check-bidi.sh`, `tools/wave0-scan.sh`,
   `tools/comment-block-baseline`, `MERGE-TEMPLATE.md` and four
   `api_reference` pages. `c0f06c3893` carries the contributor's own
   `22288fc820` and `09196c2a55`. They are in the range, so they are
   audited (decision 4). The Phase 3 section is extended to name them, so
   the audit's scope is not a surprise.

5. **`09196c2a55` is an empty "ci: trigger checks" commit**, merged into
   `develop` inside `c0f06c3893`. `PUSH-AUDIT.md`'s management checklist
   asks whether the commit history is clean of WIP and accidental
   commits; for this range the answer is no, and it is unfixable now.
   Recorded here so the audit reports it as a fact rather than
   rediscovering it as a finding it cannot action.

6. **`request_replication()` calls `Node.from_db(node_name)` bare**, at
   `blob.py:1052`, without the `suppress_failure_audit=True` that item 4
   added to the fetch path at `:873`. The line itself predates the range
   (`ce72b01e23`), but `9866c5b97a` -- which is in range `9f5abc31af` --
   rewrote the loop around it and is the commit that made the two loops
   parallel. So the audit's 2a lens has a real question waiting for it:
   whether item 4's reasoning ("a node which no longer exists cannot hold
   a copy of anything") applies to the replicator too. Not fixed here;
   decision 7 sends it to the findings pull request if the lens agrees.

7. **The shuffle gap is exactly as described, and the mechanism matters.**
   `mock.patch('shakenfist.blob.random.shuffle')` is at
   `shakenfist/tests/test_blob_transfer_sources.py:80`, unnamed, inside
   `_run()`'s `with` block, so no test can reach the mock.
   `random.shuffle(locations)` is at `blob.py:907`, called on the module
   (`import random` at `:10`), in place, on the local filtered list,
   *inside* `with open(partial_path, 'wb')` and immediately before
   `source_node=locations[0]` is read. The comment at `:142-144` says the
   fixture shows "the only thing this fixture can show about the
   shuffle", which is slightly weaker than the master plan's "shows
   nothing" but true in substance.

8. **The `stopping` gap is exactly as described, and the premise holds.**
   The suite exercises `stopped` (`:92`, `:114`), `degraded` (`:107`),
   `created` (`:115`, `:147`, `:149`), `initial` (`:121`), `missing` with
   a stale running row (`:137`) and an absent node (`:126`). Never
   `stopping`. `Node.STATE_STOPPING` is at `node.py:235`,
   `INACTIVE_STATES` at `:243` is `{deleted, error, missing}`, and
   `ACTIVE_STATES` at `:242` derives from
   `constants.py:66`'s `frozenset({'initial', 'created', 'degraded'})`,
   so `stopping` is in neither set. `_node()` at `:45-56` derives
   `n.in_service` from the state rather than setting it, so the fake
   cannot disagree with the real predicate.

9. **The open question is still open and still accurately described.**
   `artifact_fetch_op.py:357` defers `BlobMissing` with backoff,
   `ensure_local()`'s retry tuple at `blob.py:836-837` omits it, and
   `instance.py:2814` raises it for a different condition -- as do
   `images.py` and `artifact.py`, which the plan does not mention.
   `docs/operator_guide/artifacts.md:175-218` documents the ambiguity and
   says the event text rather than the exception distinguishes the cases.
   Nothing to correct.

10. **No audit file existed for this plan.** This is it. Everything else
    in phase 3's section checked out.

## Decisions

1. **Both carried gaps are closed in this phase, not filed as issues.**
   The master plan leaves this open ("each small enough that an issue may
   serve better than a plan step"). Two issues would buy two round trips
   -- file, autofix, review, merge -- for two tests in one file, and the
   plan cannot reach `Complete` until they resolve, so the issues would
   also hold the plan open. Closing them here costs one step. The
   precedent cuts the other way, and this is the decision most likely to
   be argued with: `PLAN-pr5321-followup-phase-02-push-audit.md`'s
   decision 8 kept fixes out of the audit pull request entirely. The
   distinction I am drawing is between *audit findings*, which must land
   separately because the audit should not grade its own repairs, and
   *carried plan work*, which was known before the audit opened and which
   the master plan's definition of done names. Step 3b runs before the
   audit's wave 1 precisely so that the audit reads the tests as part of
   the tree it is checking rather than as its own output. What would
   change my mind: if the tests cannot be written without touching
   `blob.py`, decision 1 is void and both gaps become issues, because at
   that point they are a change to the code in range.

2. **One agent per lens, each reading all three ranges in sequence and
   reporting per range.** `PUSH-AUDIT.md:50-54` says to run the whole
   audit once per range, and the reason it gives is that git cannot
   express a union of three ranges. That reason is satisfied by three
   sequential `git diff` reads inside one agent, which is not a union
   diff; what it would not survive is one agent reading a squashed
   combined diff, which no step here does. Spawning four lenses per range
   would be twelve agents for roughly 860 changed lines, and would make
   each agent blind to the interaction between the ranges -- which is the
   defect class `PLAN-TEMPLATE.md`'s accumulated-diff argument exists to
   catch, and which matters here because `9f5abc31af` introduced
   `Node.in_service` and `c0f06c3893` is what needed it. Each lens brief
   names the three ranges explicitly and requires findings to be
   attributed to one of them. This departs from a written runbook rather
   than from a precedent, so if it is wrong the correction is cheap: run
   the remaining passes.

3. **Every lens is spawned; none is declined.** The precedent declined
   2a, 2b and 2d because its range was 52 lines of prose. These ranges
   are not: `blob.py` gains 65 lines and `node.py` 26, three new test
   files total 459 lines, and `baseobject.py`, `tools/check-bidi.sh` and
   `tools/wave0-scan.sh` are all in range. 2d's surface is narrow but
   real -- the filter sits immediately above the transfer token mint, and
   the whole change moves a predicate from fail-open to fail-closed -- so
   its brief is narrowed to that question rather than cast wide
   (step 3g).

4. **The unrelated tooling work inside `fa59e3dea4` is audited.** The
   audit audits the range, not the plan's claims about it, and
   `7a74c7b17b` and `7fa8e85d21` are in that range whether or not this
   plan asked for them. They are also the only shell scripts in the whole
   audit, which gives `PUSH-AUDIT.md`'s subprocess and
   unattended-execution questions their only surface. Findings against
   them are recorded as in range and attributed to the commit, so that
   nobody reads this plan as having commissioned them.

5. **The shuffle test captures the list rather than running the real
   shuffle, and the assertion is mutation-tested.** Running the real
   `random.shuffle` makes the test nondeterministic unless it is seeded,
   and a seeded shuffle asserts a Python implementation detail. Capturing
   `list(locations)` in the mock's `side_effect` at call time -- shuffle
   mutates in place, so the copy has to be taken then -- and asserting it
   equals the filtered set tests the invariant that actually matters:
   that the filter feeds the shuffle, rather than the shuffle running
   over `self.locations` and the filter being applied after. The capture
   goes on an instance attribute rather than into `_run()`'s return
   tuple, so the seven existing call sites do not change. Because this
   assertion claims to prove something, the mutation is named rather than
   left to judgement: change `blob.py:907` to
   `random.shuffle(self.locations)`. That leaves the real filtered list
   unshuffled and `locations[0]` unchanged, so every existing test still
   passes and only the new assertion fails -- which is what makes it a
   test of the filter-feeds-shuffle invariant and not of anything else.

6. **Wave 1 gains `tox -edocs`.** `tox.ini:2` is
   `envlist = py3,flake8,cover`, so bare `tox` never builds the pages,
   and these ranges change ten markdown files including the two guide
   pages the plan exists to have written. The precedent found this and
   recorded it as future work against `PUSH-AUDIT.md` itself; nothing has
   changed it since. Note that the docs env is
   `envdir = {toxworkdir}/shared` (`tox.ini:69`), so its mkdocs lives at
   `.tox/shared/bin/mkdocs`.

7. **Findings land as their own pull request.** This phase's pull request
   carries this plan, the two tests and the audit record. Survey finding 6
   -- the bare `Node.from_db()` in `request_replication()` -- goes to that
   pull request if 2a grades it, and is not fixed here even though it is
   a two-word change, because it is a change to production code in the
   range being audited.

8. **Phase 3 records no `Merged` cell and closes itself out.** It is the
   last row, so no later phase carries its close-out, and
   `PLAN-TEMPLATE.md`'s `plan-phase-landing` block names this as the
   ordering with no carrier. Step 3h sets phase 3 to `Complete` in the
   master plan and the index row to `Complete` / `3 of 3` in this
   phase's own pull request, with the `Merged` cell left empty -- the
   push-audit row is the only row permitted to omit it. Where the
   findings pull request lands after this one, it fills the cell instead.

9. **The item table's line numbers are not refreshed.** The table says
   "as found on `develop` at `e89bf72a4d`", which makes every number in
   it a pinned observation rather than a claim about today. Rewriting
   them would be churn, would invalidate the anchor, and would have to be
   done again on the next commit to `blob.py`. Only the two claims that
   are wrong at *any* sha are corrected (survey findings 1 and 2).

## Step plan

Step 3b writes source and step 3c invokes `pre-commit`, whose stash is
repository-wide; they run one at a time, in that order, and nothing else
runs in this worktree while they do. Steps 3d to 3g read merged history
only, write nothing, and are independent of each other, so they can be
spawned in parallel once 3c has finished -- or in the primary clone
alongside it, which is a different checkout and so outside that stash.

`$RANGE` throughout is one of `c0f06c3893^1..c0f06c3893` (#5359),
`9f5abc31af^1..9f5abc31af` (#5362) and `fa59e3dea4^1..fa59e3dea4`
(#5372).

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | medium | opus | none | **Done in the planning commit.** Write this plan, register it, and correct survey findings 1 and 2 at source. In `docs/plans/PLAN-pr5359-followup.md`: link this file in the phase 3 row of the Execution table (line 347) and set that row's `Status` to `In progress`; fix the test path to `shakenfist/tests/test_blob_transfer_sources.py` in item 1's evidence cell, item 9's evidence cell and both places in the Phase 3 section; rewrite item 3's evidence cell so it does not claim `blob.py:470` calls `Node.in_service`; and extend the Phase 3 section to name `7a74c7b17b`, `7fa8e85d21`, `22288fc820` and `09196c2a55` as also in range. In `docs/plans/index.md` (row 133) link this file and say what the survey found. Leave the index row `In progress` / `2 of 3`: phase 3 is planned, not run. Both phases 1 and 2 already carry their `Merged` cells, because the plan landed retrospectively, so there is no close-out commit. Do not touch `docs/plans/order.yml`, which registers master plans only. Commit subject: "Plan the PR #5359 follow-up push audit." |
| 3b | medium | sonnet | none | Close both carried test gaps in `shakenfist/tests/test_blob_transfer_sources.py`, **running alone in this worktree**. Change nothing in `shakenfist/`'s production code; if you believe you have to, stop and say so, because decision 1 is void if you do. (1) The shuffle. `_run()` patches `shakenfist.blob.random.shuffle` unnamed at line 80, so no test can reach it. Give the patch a `side_effect` which appends `list(arg)` to a list stored on the test case instance -- for example `self.shuffle_saw` -- and leaves the argument's order alone, so every existing test stays deterministic. Do not add a fifth element to `_run()`'s return tuple; seven call sites unpack four. Then add a test which gives the filter two online sources and one offline (mirror `test_two_online_sources_beside_an_offline_one_are_both_candidates` at line 141, whose nodes are `sf-3` created/daemon-running, `sf-4` stopped/None and `sf-8` created/daemon-running) and asserts that the list handed to `shuffle()` is exactly `['sf-3', 'sf-8']` -- the filtered list, with the offline node absent. `random.shuffle(locations)` is called at `blob.py:907` on the local filtered list, in place, inside `with open(partial_path, 'wb')`, so the capture must copy at call time. Rewrite the comment at lines 142-144, which says the fixture can show nothing about the shuffle, because after this it can. (2) The `stopping` case. Add a test beside `test_a_stopped_source_is_not_a_source` (line 90) for a node in state `stopping` whose `transfers` daemon still reports `daemon-running` -- which is the interesting shape, because such a node is refused on node state alone, and `stopping` is in neither `Node.ACTIVE_STATES` nor `Node.INACTIVE_STATES` (`node.py:242-243`, `constants.py:66`). Assert `BlobMissing`, that no transfer was written, and the `there are no online sources for this blob` audit event, following line 90's shape. Then verify: run `tox -e py3 -- shakenfist.tests.test_blob_transfer_sources` and report the literal output, and run the mutation named in decision 5 -- change `blob.py:907` to `random.shuffle(self.locations)`, re-run the module's tests with `python -B` so no stale `.pyc` survives, confirm that the new shuffle assertion is the only failure, then restore `blob.py` with the inverse edit and **never** with `git checkout`, which would discard uncommitted work in this worktree. No comment you add may cite a plan phase, decision or step number: `tools/check-plan-phase-references.py` is a pre-commit hook and it reads Python sources. Commit subject: "Test the filtered source list and a stopping source." |
| 3c | low | sonnet | none | `PUSH-AUDIT.md` wave 1 plus the wave 2 mechanical sweep, **running alone in this worktree after 3b and before anything else**. Whole-tree checks once: `pre-commit run --all-files`, then `tox`, then `tox -edocs` (decision 6 -- bare `tox` is `envlist = py3,flake8,cover` and never builds the pages; the docs env is `envdir = {toxworkdir}/shared`, so its mkdocs is `.tox/shared/bin/mkdocs`), then `tools/mermaid-lint.sh`, reading its exit status directly and never through a pipe (`PUSH-AUDIT.md:78-81`; it needs a docker daemon, which this host has). Do **not** run `tox -e genprotos`: no proto file is in any range -- say in the report that it was skipped and why. Then, **once per range**, the five wave 1 style greps (`PUSH-AUDIT.md:93-99`) and the five wave 2 mechanical sweep commands (`:166-180`), substituting each of the three ranges for `$RANGE` and labelling every result with the range it came from. Unlike the pr5321 precedent, every range here contains Python, so a clean grep is a real result rather than a vacuous one -- but say which files each grep actually read, so the distinction stays checkable. For the mkdocs build, compare its warnings against the known pre-existing set -- synced `components/kerbside/**` missing images, the `components/development/index.md` nav reference, and one [PLAN-api-input-validation-phase-00-decisions.md](https://github.com/shakenfist/shakenfist/blob/9a4e401c2095789057319ef3437b11778ce9bcab/docs/plans/PLAN-api-input-validation-phase-00-decisions.md)`#d4-...` anchor -- and report only warnings outside that set as new. Report every command with its literal output, or "no output". Edit nothing; if a hook rewrites a file, restore it from a copy taken beforehand, never with `git checkout`. Commit subject: "Record wave 1 of the PR #5359 follow-up audit." |
| 3d | medium | sonnet | none | `PUSH-AUDIT.md`'s 2a code-quality lens (lines 212-433), read-only, over all three ranges in sequence, attributing every finding to the range it is in (decision 2). Take 3c's mechanical sweep as input. Two questions are already waiting for you and should be answered explicitly rather than rediscovered. (1) `request_replication()` at `blob.py:1050-1055` calls `Node.from_db(node_name)` bare, while `_attempt_transfer()` at `:873` passes `suppress_failure_audit=True` with the comment "a node which no longer exists cannot hold a copy of anything". `9866c5b97a`, in range `9f5abc31af`, rewrote that loop. Does the same reasoning apply to the replicator, and if so how often does that path run with a location naming a node which is gone? Grade it; do not fix it. (2) `incomplete_healthy_locations` at `blob.py:470` answers the same question a third way, through `in_service_fqdn_by_mesh_ip()` (`node.py:1065`) and `Nodes([], prefilter='active')`, rather than through the `Node.in_service` property the other two use. The master plan claims the three spellings were collapsed into one predicate; say whether that is true in substance, and whether the iterator-based spelling reintroduces the complementing-read problem recorded at `PLAN-grpc-bounded-replies.md:317-335` -- read that audit before answering, and read `DatabaseBackedObjectIterator._find()` in `shakenfist/baseobject.py` rather than reasoning from the plan's description of it. Also apply the lens's SQL-pushdown discipline to anything new in range. Report findings with file, line, range and grade. Commit subject: "Record the PR #5359 follow-up code review." |
| 3e | medium | sonnet | none | `PUSH-AUDIT.md`'s 2b test-review lens (lines 434-508), read-only, over all three ranges in sequence, attributing findings to ranges (decision 2). The range adds three test files -- `shakenfist/tests/test_blob_transfer_sources.py` (151 lines), `test_blob_replication_accounting.py` (211) and `test_node_in_service.py` (97) -- so the question is not "is there coverage" but "does the coverage prove what it claims". Specifically: (1) every one of these tests mocks `Node.from_db`, so none of them exercises a real node row -- apply the `functional-test-coverage` shared block and say which test in `shakenfist/deploy/shakenfist_ci/cluster_ci_tests` would have failed before this change and passes after, and if the answer is none, say so plainly as a finding about this change. The master plan's Future work already concedes that a real "stopped node holds the only copy" scenario needs a multi-node cluster; your job is to say whether anything cheaper was available and skipped, not to demand the expensive one. (2) `_node()` at `test_blob_transfer_sources.py:45-56` derives `n.in_service` from the node state so the fake cannot disagree with the real predicate -- check whether the other two test files' fakes are equally pinned, or whether one of them sets a value a MagicMock would have answered truthily anyway. (3) The suite asserts audit event *text* in several places; say whether any assertion is testing an implementation detail that will break on a reword. Note that two tests were added to `test_blob_transfer_sources.py` in this phase's own step 3b; grade them as part of the tree but say that they are not in any audited range. Commit subject: "Record the PR #5359 follow-up test review." |
| 3f | high | opus | none | `PUSH-AUDIT.md`'s 2c documentation lens (lines 509-686), read-only, over all three ranges in sequence (decision 2). This is the biggest surface in the audit: ten markdown files change, including 72 added lines in `docs/developer_guide/state_machine.md` and 45 in `docs/operator_guide/artifacts.md`, and the plan's own mission statement says the undocumented node-state/daemon-state distinction is "a fair part of why" the original bug was written. **The falsifiable question is whether each claim the range added is true of the code**, so read the code rather than the plan or the pull requests. Give a verdict on each of: (1) the new `### In service, and able to serve` subsection of `state_machine.md` (from about line 578) -- that both state sets are named correctly against `node.py:242-243` and `constants.py:66`, that what it says about `stopping` and `stopped` falling in neither set is right, and that what it says about node state versus daemon state matches who actually writes `node_daemon_states` rows (check: is a node really the only writer of its own rows, and does the cluster daemon's missing-node branch in `shakenfist/daemons/cluster/main.py` really write only state and an event?); (2) its claim about registration order closing the `initial` window -- this is the master plan's third open question, answered in prose, and an inference about ordering is the kind of claim a documentation audit is worst at, so establish it from the startup path rather than from the page; (3) `docs/operator_guide/artifacts.md`'s "When no copy of the blob is online" section (about lines 175-218), including its retry budget of 15, 30 and 60 seconds and its statement that the event text rather than the exception distinguishes `BlobMissing`'s three meanings -- verify against `artifact_fetch_op.py:357`, `blob.py:836-837` and `:896`, `instance.py:2814`, `images.py` and `artifact.py`; (4) the `coding_rules.md`, `standards.md`, `docs/user_guide/artifacts.md` and four `api_reference` page changes, which came in with `9866c5b97a`, `7a74c7b17b` and `7fa8e85d21`; (5) `AGENTS.md`'s change in `9f5abc31af`, against the rule that `AGENTS.md` carries conventions and not reference material. Then apply the lens's own shared blocks: `plan-phase-references`, the plans-index rule (`PUSH-AUDIT.md:638-642`), and whether any fact is now stated differently on two pages -- which is the defect class this whole plan exists to close, so it is the one to look hardest for. Return findings with file, line, range and grade, or "no documentation gaps found" plus the pages and source files read. Commit subject: "Record the PR #5359 follow-up documentation review." |
| 3g | high | opus | none | `PUSH-AUDIT.md`'s 2d security lens (lines 687-764), read-only, over all three ranges, narrowed to where this change actually has security surface (decision 3). Three questions, each answered from the code. (1) **Direction of failure.** The change replaces a denylist (`INACTIVE_STATES`) with an allowlist (`Node.in_service` plus the `transfers` daemon state). Confirm the active set really is a strict subset of "not inactive" -- `node.py:242-243`, `constants.py:66` -- so that the inversion can only ever refuse more, and then find every way a *read failure* can now be read as a refusal. The known trap is `mariadb._direct_get_node_daemon_state()` returning `None` for both "no row" and `OperationalError`, which `Node.get_daemon_state()` turns into `State(value=None)`: establish whether the transfers daemon reaches that path, and whether a deployment with no `MARIADB_GATEWAY_HOSTS` configured does. `PLAN-grpc-bounded-replies.md:317-335` records this; verify it rather than citing it. (2) **The token mint.** `random.shuffle(locations)` at `blob.py:907` and the source selection sit immediately above the transfer credential being minted and wrapped as a `SecretStr`. Say whether anything in range widens what the transfer token authorises, lengthens its life, or puts plaintext anywhere new, and whether `random` being the stdlib Mersenne Twister matters for source selection (it selects, it does not authenticate -- say so explicitly if that is your conclusion, with the reason). (3) **Disclosure.** The refusal writes an `EVENT_TYPE_AUDIT` event, `there are no online sources for this blob`, and the debug logs name node fqdns and states. Say whether any of it discloses something to a caller who should not have it, bearing in mind that these are audit events on the blob and its affected objects rather than an API response. Also give a verdict on the two shell scripts in range, `tools/check-bidi.sh` and `tools/wave0-scan.sh` (`7a74c7b17b`, `7fa8e85d21`), which are the only shell in the audit: quoting, word splitting, and whether either runs unattended and swallows its own failure. Report severity, file, line and range for each finding, or a verdict of no finding with the evidence for it. Commit subject: "Record the PR #5359 follow-up security review." |
| 3h | high | opus | none | Management session, not a sub-agent: grading and disposition are decisions. Pool 3c to 3g's findings, attribute each to its range, and grade each blocking, advisory or predating. Write a `### Findings` section and a `### Disposition` table into this file, including survey findings 5 and 6 (the empty `ci: trigger checks` commit, which is unfixable and is recorded as a fact; and the bare `Node.from_db()` in `request_replication()`, which goes to the findings pull request if 3d graded it). Work `PUSH-AUDIT.md`'s management checklist (lines 765-781) item by item, saying which items are vacuous because the ranges have already merged -- "ready to push" and "branch is up to date" cannot mean here what they mean pre-push, and saying so is the honest result. Add an "Audit of phases 1 and 2" subsection to the master plan's Phase 3 section recording the outcome, in one sentence if the audit is empty. If nothing is blocking, set phase 3 to `Complete` in the master plan and the index row to `Complete` / `3 of 3`, with no `Merged` cell for this phase (decision 8). Otherwise leave both `In progress`, say what is outstanding, and let the findings pull request fill the cell. Run `python3 tools/check-plan-status.py` and `pre-commit run --all-files`. Commit subject: "Record the PR #5359 follow-up audit disposition." |

## Risks and mitigations

- **The audit confirms work this project already reviewed.** Every line
  in range has been read once, under `MERGE-TEMPLATE.md` at teachy mode
  full, and three of the lenses are being asked to read it again. An
  agent handed a conclusion returns it confirmed. Mitigated by briefing
  each lens with code locations rather than with the review's verdicts,
  by not telling any lens what the original security pass concluded, and
  by 3d and 3f each carrying a named question the first review did not
  ask. The operator checks this by looking for a verdict that disagrees
  with the master plan somewhere in the five reports; three ranges and
  860 lines returning unanimous agreement with a plan written by the
  same session is the shape to distrust.

- **The shuffle test proves nothing.** It is a new assertion written to
  close a gap, which is exactly the case where a test can pass for the
  wrong reason -- the capture could record the right list because the
  mock sees it after the filter regardless of whether the filter feeds
  it. Mitigated by decision 5 naming the mutation rather than leaving it
  to judgement, by step 3b being required to report the mutant run, and
  by `python -B` so a same-size restored file cannot leave live
  bytecode. The operator checks this by reading 3b's report for the
  mutant failing *only* the new assertion; if it fails others too, the
  mutation was not the targeted one.

- **A test step inside an audit phase breaks the audit.** Mitigated by
  ordering: 3b runs before 3c, so wave 1 grades the tree including the
  new tests, and 3e is told explicitly that they are part of the tree but
  not of any audited range.

- **`pre-commit` racing something else in one worktree.** The stash is
  repository-wide, and a killed or concurrent run has silently reverted
  work in this repository before. Mitigated by 3b and 3c running one at a
  time and alone, and by 3d to 3g writing nothing at all. If a commit is
  interrupted, the unstaged work is in `~/.cache/pre-commit/patch*` and
  nowhere else.

- **The audit reports clean over nothing.** The failure the range rule
  exists to prevent. Less likely here than in the precedent, because all
  three ranges contain Python and the greps are not vacuous, but still
  possible per-grep. Mitigated by 3c being required to name the files
  each grep read, not just its exit state.

- **Scope creep into the Future work items.** The audit will turn up
  evidence for "whether a dead node's daemon rows should be reconciled"
  and "whether location rows should survive a node stop", because they
  are the design questions under the code it is reading. Mitigated by the
  Scope section naming them as out, and by 3h grading such a finding as
  evidence for an existing Future work entry rather than as a new
  finding.

## Definition of done

- `shakenfist/tests/test_blob_transfer_sources.py` contains a test whose
  name names `stopping`, exercising a node in state `stopping` whose
  `transfers` daemon reports `daemon-running`, and
  `tox -e py3 -- shakenfist.tests.test_blob_transfer_sources` passes.
- One test asserts that the list handed to `random.shuffle()` is the
  filtered list, and `grep -n "the only thing this fixture can show"
  shakenfist/tests/test_blob_transfer_sources.py` returns nothing.
- That assertion is mutation-tested: with `blob.py:907` changed to
  `random.shuffle(self.locations)` and the module's tests re-run under
  `python -B`, the new assertion fails and no other test in the file
  does. `blob.py` is byte-identical to `develop` afterwards
  (`git diff --exit-code shakenfist/blob.py`).
- No production file under `shakenfist/` is modified by this phase:
  `git diff --stat develop..HEAD -- shakenfist/` lists only files under
  `shakenfist/tests/`.
- `grep -n 'tests/test_blob_transfer_sources' docs/plans/PLAN-pr5359-followup.md`
  returns only lines where the path is prefixed `shakenfist/`.
- `docs/plans/PLAN-pr5359-followup.md` no longer states that
  `blob.py:470` calls `Node.in_service`.
- `PUSH-AUDIT.md`'s wave 1 and its wave 2 mechanical sweep have each been
  run over all three ranges, with the range named against every result
  and literal output recorded.
- `tox -edocs` builds with no warning outside the known pre-existing set.
- Each of 2a, 2b, 2c and 2d has a report naming the files it read and
  attributing every finding to one of the three ranges. A lens with no
  findings says so in a sentence naming what it read; an unattributed
  finding is not done.
- The two questions named in 3d's brief and the three in 3g's each have
  an explicit verdict.
- Every finding has a disposition written into this file, including "no
  findings", which is one sentence rather than an omission.
- `PUSH-AUDIT.md`'s management checklist has a verdict per item,
  including a statement of which items a merged range makes vacuous.
- The master plan's Phase 3 section records the audit's outcome, phase 3
  reads `Complete` with no `Merged` cell, the index row reads `Complete`
  / `3 of 3`, and `python3 tools/check-plan-status.py` exits 0 -- unless
  finding 1 grades blocking, in which case decision 8's other branch
  applies and both stay `In progress` / `2 of 3` (it did; see the
  Disposition table).
- `pre-commit run --all-files` passes.

## Back brief

Before executing any step of this plan, please back brief the operator as
to your understanding of the plan and how the work you intend to do aligns
with that plan.

In particular, back brief decision 1 before step 3b. It puts two tests in
an audit phase's pull request, which the direct precedent deliberately
did not do, and if that is wrong it is cheaper to say so before the tests
are written than after. Decision 2 is the other one to raise now rather
than later: it spawns four lens agents instead of twelve, which departs
from `PUSH-AUDIT.md`'s literal instruction to run the whole audit once per
range.

## Execution notes

Run on 2026-12-24, AEDT (+1100), over `c0f06c3893^1..c0f06c3893`,
`9f5abc31af^1..9f5abc31af` and `fa59e3dea4^1..fa59e3dea4`.

- **Decisions 1 and 2 were put to Michael before step 3b, as the back
  brief requires, and both were upheld.** Both carried test gaps were
  closed in this phase, and four lens agents read three ranges each
  rather than twelve reading one.
- **The step ordering was followed as written**, against the option the
  step plan allows of running the read lenses in the primary clone
  alongside 3c. `PUSH-AUDIT.md`'s exit condition is that wave 2 is only
  worth spending on once wave 1 passes, and this phase had already taken
  one deliberate departure from that runbook in decision 2; a second,
  to save wall-clock on a tree whose `pre-commit` had already been run
  green during planning, was not worth the record it would need.
- Wave 1 took 512s for `pre-commit run --all-files`, 292s for `tox`
  (py3, flake8, cover; coverage 73%), 55s for `tox -edocs` and 45s for
  `tools/mermaid-lint.sh`. Every command exited 0 and the worktree was
  left clean. `tox -e genprotos` was skipped because
  `git diff --name-only <range> -- 'shakenfist/protos/*'` is empty for
  all three ranges.
- **Every range contains Python**, so unlike the pr5321 precedent no
  wave 1 style grep is vacuous: `c0f06c3893` reads three Python files,
  `9f5abc31af` four, and `fa59e3dea4` one (`baseobject.py`). All five
  greps are clean on all three ranges, and so is the whole wave 2
  mechanical sweep.
- **The mutation named in decision 5 was run twice**, once by step 3b and
  once in the management session. With `blob.py:907` changed to
  `random.shuffle(self.locations)` the new assertion is the only failure
  in the module, and it fails with
  `[['sf-3', 'sf-8']] != [['sf-3', 'sf-4', 'sf-8']]` -- the mutant hands
  `shuffle()` the stopped node back, which is the invariant the
  assertion exists to hold. `blob.py` was restored by the inverse edit
  and `cmp`'d against a copy taken beforehand.
- **The management session renamed step 3b's `stopping` fixture node**
  from `sf-4` to `sf-10`. `sf-4` is the stopped node in every other test
  in the file, and reusing it for a `stopping` node made the two states
  harder to tell apart in exactly the file whose subject is that
  distinction.
- **Item 2 of the master plan was corrected at source**, on finding 1
  below. It is the only correction this phase made to the master plan
  beyond the planning commit's two.
- **Wave 1's `tox -edocs` broke a later `pre-commit` run**, which is
  finding 15. The management session's own verification run failed the
  tree-scanning guard on the `site/` directory that wave 1 had left
  behind; `site/` was removed and the suite is green. Anybody repeating
  this audit should expect it, and the step order does not prevent it,
  because `pre-commit` is run again after the record is written.
- The lens reports named four claims this session re-derived rather than
  accepted; two of them did not survive. See "What the lenses got wrong"
  below. A report is evidence, not a verdict, and this audit's value
  turned out to sit as much in checking the reports as in commissioning
  them.

## Findings

Sixteen, pooled across the three ranges and the four lenses: finding 15
came from the audit's own procedure and finding 16 from re-deriving a lens
report. One is blocking. Each was re-derived in the management session
before being written here; where a lens's framing did not survive that, the entry
says so.

### In range, blocking

1. **A user-facing page states the defect this plan exists to close.**
   `docs/user_guide/artifacts.md:235-240`, range `9f5abc31af`
   (`9866c5b97a`). It says an arriving copy "stops counting the moment
   the node it was going to leaves the cluster -- is deleted, errored or
   goes missing", which enumerates `Node.INACTIVE_STATES`
   (`node.py:243`) exactly. The code filters positively:
   `incomplete_healthy_locations` (`blob.py:470`) builds its map from
   `in_service_fqdn_by_mesh_ip()` (`node.py:1065`), which is
   `Nodes([], prefilter='active')` resolving to `NODE_ACTIVE_STATES`
   (`constants.py:66`), so a destination in `stopping` or `stopped` also
   stops counting and the page says it does not. The same pull request
   series wrote `state_machine.md:596-602`: "Filter positively on the
   active set; never subtract the inactive one." The two pages now state
   one fact two ways, which is the drift shape the plan's mission
   statement names, reproduced by the commits that closed it.

### In range, advisory

2. **The reconcile mechanism is described wrongly, though the
   conclusion holds.** `state_machine.md:634-635`, range `fa59e3dea4`.
   It says the reconcile in `set_daemon_state()` "cannot do this on a
   fresh node: `get_degraded_daemons()` only sees rows which exist". On
   a deploy-managed node the reconcile is what moves it out of
   `initial`, before any daemon starts: `register_daemon()` calls
   `set_daemon_state(daemon, STOPPED)` (`node.py:674`), whose reconcile
   (`node.py:722-728`) sees `initial` in `RECONCILE_FROM_STATES` and a
   non-empty degraded set, and writes `degraded`.

3. **An absolute claim with a documented exception.**
   `state_machine.md:607-612`, range `fa59e3dea4`. Daemon rows are "only
   ever written by the node they describe", and "nothing cluster-side
   ever rewrites another node's daemon rows". `sf-ctl register-daemon
   --node-name <other>` writes another node's first row by design
   (`client/ctl.py:473-492`, "for bootstrapping from a database node").
   The deploy never passes the flag and the write only creates a row at
   `STOPPED`, so the operational conclusion stands and only the absolute
   wording does not.

4. **One of four sites is named for a shared meaning.**
   `docs/operator_guide/artifacts.md:208-213`, range `fa59e3dea4`. The
   three semantic classes of `BlobMissing` are right, but "an instance
   start raises it for 'this blob does not exist at all'" names
   `instance.py:2814` alone, where `images.py:454`, `images.py:789`,
   `artifact.py:711` and `artifact.py:723` raise the same class for the
   same meaning. An operator meeting that text is more often
   re-indexing an artifact than starting an instance.

5. **A fourth re-declaration of the active set.**
   `state_machine.md:588-590`, range `fa59e3dea4`. The three unconverted
   `ACTIVE_STATES` callers it names are right, and
   `deploy/noderesourcehealthtests.py:88-90` is a fourth, re-declaring
   the literal frozenset with a pointer comment. A nit.

6. **A comment that names one caller will go stale on the second.**
   `baseobject.py:1343-1353`, range `fa59e3dea4`. The rewritten `_find()`
   comment says `node.in_service_fqdn_by_mesh_ip()` "is the one which
   does" read absence as a fact. True today, verified; it needs an edit
   the next time a complementing caller appears, where a pointer to the
   caller audit would not.

7. **The daemon half of the predicate is only ever tested with
   `None`.** `shakenfist/tests/test_blob_transfer_sources.py`, range
   `c0f06c3893` and this phase's own 3b. Every fixture gives the
   transfers daemon either `None` or `daemon-running`, so the
   `!= DAEMON_STATE_RUNNING` branch (`blob.py:884`) is reached only by a
   node that never checked in. It is never reached with
   `daemon-stopped`, which is what `Daemon.record_exit()` writes on a
   graceful stop and so the commonest real value for an in-service node
   whose transfers daemon is down. One case with state `created` and
   daemon `daemon-stopped` closes it.

8. **`request_replication()` has no test for a location naming a node
   that is gone.** Range `9f5abc31af`. The `if n and n.in_service` guard
   (`blob.py:1053`) handles it; nothing exercises the `n is None` arm.

9. **A bare `Node.from_db()` writes an audit event per miss.**
   `blob.py:1052`, range `9f5abc31af`. The line predates the range
   (`ce72b01e23`) but `9866c5b97a` rewrote the loop around it, making it
   the twin of the fetch path's `:873`, which passes
   `suppress_failure_audit=True` with the comment "a node which no
   longer exists cannot hold a copy of anything". On a miss
   `Node.from_db()` writes one `EVENT_TYPE_AUDIT` event, 'attempt to
   lookup non-existent object', against an object that does not exist,
   carrying a captured caller frame. It should fire rarely -- the
   deleted-node cleanup removes the location before replicating
   (`daemons/cluster/main.py:990-996`) -- so it is noise, not data loss.

### Facts of record, not actionable

10. **An empty commit is in `develop`'s history.** `09196c2a55`, "ci:
    trigger checks", inside range `c0f06c3893`. `PUSH-AUDIT.md`'s
    management checklist asks whether the history is clean of WIP and
    accidental commits; for this range the answer is no, and it cannot
    be taken back now. Recorded rather than filed.

11. **The audit's own range is wider than the plan's claims.**
    `7a74c7b17b` and `7fa8e85d21` inside `fa59e3dea4` are unrelated bidi
    and wave 0 tooling work, audited under decision 4 because the audit
    reads the range. Both came back clean: `bash -n` passes on
    `tools/check-bidi.sh` and `tools/wave0-scan.sh`, quoting is correct
    throughout (`set -euo pipefail`, `mapfile -d ''` over
    `git ls-files -z`, `xargs -0`), and neither swallows its own
    failure -- `check-bidi.sh` distinguishes grep's 0/1/2 and exits 2 for
    anything unscanned, and `wave0-scan.sh` plants two credentials as a
    control and fails if gitleaks reports none.

### Predating the plan, to be filed as issues rather than fixed

12. **`request_replication()` adds in-flight transfers where it should
    subtract them.** `blob.py:1064`:
    `targets = BLOB_REPLICATION_FACTOR + current_transfers + allow_excess
    - replica_count`. `replica_count` counts complete copies only --
    `locations` is "where this blob is fully present" (`:388`) -- and
    `current_transfers` counts in-flight transfers that will become
    copies (`:1044`), so the copies still needed are
    `FACTOR + allow_excess - replica_count - current_transfers`. The sign
    is inverted, asking for two extra copies per transfer in flight; the
    comment four lines above states the intent as avoiding
    over-replication of very large blobs, and the log line at `:1072`
    reads "Desired replica count is 2, we have 1, and 1 inflight ...
    target is therefore 2 new copies". Dates to 2022 (`44531d468c`),
    touched by no range, covered by no test, and masked on clusters
    smaller than the replication factor by the
    `replica_count + current_transfers == present_nodes_len` guard --
    which is every CI lane.

13. **Blob events carry no authorisation check.**
    `external_api/blob.py:362-376`. `BlobEventsEndpoint` has
    `@log_token_use` and no `caller_is_admin` or ownership test, unlike
    `InstanceEventsEndpoint` (`instance.py:2244-2246`) and
    `NodeEventsEndpoint` (`node.py:202`), and `object_events_response`
    (`base.py:3658-3682`) filters by object alone, so any authenticated
    namespace reads any blob's events. The refusal event this plan added
    discloses one bit about a cluster-global object and is not itself a
    finding; the sibling `created transfer request` events
    (`blob.py:932-937`) put node fqdns, the requesting mesh IP and the
    transfer port into that same channel.

14. **The transfer token is minted from the non-CSPRNG global stream.**
    `blob.py:913` calls `sf_random.random_id()`, which is
    `''.join(random.choices(...))` over `random`'s global Mersenne
    Twister, and `transfer_name` (`blob.py:908`) is the draw immediately
    before it and is published in events. Out of range and gated behind
    mesh access to the source's transfer port, which
    `docs/operator_guide/database.md:340-344` already treats as trusted.
    `random.shuffle` at `:907` is not implicated: it chooses among
    candidates that passed the same filter and are equally authorised,
    so predicting it reveals nothing a caller cannot read from
    `locations`.

### Found by the audit's own procedure, in no range

15. **`tox -edocs` makes a tree-scanning guard fail.** Decision 6 adds
    `tox -edocs` to wave 1, which writes 223 MB of rendered HTML to
    `site/`. `shakenfist/tests/tools/test_network_node_not_elected.py`'s
    `test_nothing_in_the_tree_claims_an_election` then fails:
    `scan_tree(repository_root())` walks the filesystem rather than git,
    so it reads `site/developer_guide/gotchas/index.html` and flags
    `elected">The network node` -- mkdocs' own heading-anchor markup
    around the sentence on the page which *denies* that the role is
    elected, and which the same test file's
    `test_the_scanner_accepts_a_denial` exists to keep writable. `site/`
    is gitignored at `.gitignore:124`, and the guard does not honour
    that. So the repository has a unit test which passes only while
    nobody has built the documentation, and the two are wired into the
    same `pre-commit` run.

    Reproduced and cleared in the management session: with `site/`
    present the suite fails that one test; with it removed `tox -e py3`
    is `OK` in 120s. The pr5321 precedent ran `tox -edocs` too and did
    not hit this, because the guard is newer than that audit.

### Predating the ranges, live inside them

16. **A failed `node_daemon_states` read looks like "the blob has no
    sources".** Graded advisory, security severity medium. The swallow at
    `mariadb.py:13135-13138` predates every range; range `c0f06c3893`
    made it matter, because `_attempt_transfer()` now drops a location
    whose node's transfers daemon is not running. The exposure is live on
    every deployment shape (see "What the lenses got wrong"): a transient
    database read failure drops every location, raises `BlobMissing`,
    which `ensure_local()` does not retry, and writes a durable audit
    event asserting the blob has no sources anywhere. The three
    fail-closed read reports in the security lens (two medium, one low)
    are this one conflation seen from three angles. Filed as
    [#5419](https://github.com/shakenfist/shakenfist/issues/5419):
    `get_daemon_state()` must distinguish "no row" from "unreadable".

## What the lenses got wrong

Recorded because the correction is the interesting part, and because a
future reader should not take a lens report as a verdict.

- **The 2a lens reported the complementing read in
  `incomplete_healthy_locations` as its own finding.** It is real, and
  the code it was reading documents it: `baseobject.py:1343-1353` names
  that function as the one complementing caller and says it costs
  replication arithmetic rather than data. That comment is item 2's own
  work, in range `fa59e3dea4`. The audit confirms item 2 did what it
  promised; it did not discover it. What the lens did add is that a
  hydration miss (`_db_get` returning `None`) skips silently too, so a
  *partial* map is possible and not only an empty one, which the comment
  does not say.

- **The 2d lens reported the daemon-state trap as contradicting the
  recorded audit.** The opposite: `PLAN-grpc-bounded-replies.md:319-336`
  states it exactly, including that the servicer is itself a direct
  caller and flattens the failure to `found=False`. What is wrong is
  the *master plan's* item 2, which still summarised the exposure as
  latent on the reasoning that `_grpc_call()` would raise. Verified in
  the management session: `_direct_get_node_daemon_state`
  (`mariadb.py:13135-13138`) swallows `OperationalError` and returns
  `None`; the servicer turns that into
  `GetNodeDaemonStateReply(found=False)`
  (`daemons/database/main.py:2988-2990`), a successful reply the
  `except Exception` INTERNAL arm never sees; and the client maps
  `not reply.found` back to `None` (`mariadb.py:13677-13678`). So the
  exposure is live on every deployment shape. **Corrected at source** in
  the master plan's item 2 -- finding 1 of this list is a different
  page, and this one is the plan's own prose.

- The 2c lens's row in this plan said "four `api_reference` pages"; the
  range touches seven. The plan's row was wrong, not the lens.

## Disposition

| # | Grade | Range | Disposition |
|---|-------|-------|-------------|
| 1 | Blocking | `9f5abc31af` | Closed in place: it is one sentence of prose with no code, so decision 7's concern about grading the audit's own repairs does not apply. `docs/user_guide/artifacts.md` now says the copy stops counting once its destination is no longer in service. Phase 3 stays `In progress` until the findings pull request fills the `Merged` cell. |
| 2 | Advisory | `fa59e3dea4` | Findings pull request. |
| 3 | Advisory | `fa59e3dea4` | Findings pull request. |
| 4 | Advisory | `fa59e3dea4` | Findings pull request. |
| 5 | Nit | `fa59e3dea4` | Findings pull request, with 2-4. |
| 6 | Advisory | `fa59e3dea4` | Findings pull request, with 2-4. |
| 7 | Advisory | `c0f06c3893` | Closed in place: a three-line test, killed (run, not inferred) by changing the `!= DAEMON_STATE_RUNNING` predicate at `blob.py:884` to `is None`: only the new test fails. |
| 8 | Advisory | `9f5abc31af` | Findings pull request, with 7. |
| 9 | Advisory | `9f5abc31af` | Findings pull request: one keyword argument. |
| 10 | Fact | `c0f06c3893` | Recorded here. Nothing to do. |
| 11 | Fact | `fa59e3dea4` | Recorded here. Clean. |
| 12 | Predating | none | [#5416](https://github.com/shakenfist/shakenfist/issues/5416). Not this plan's to fix, and it needs a decision about the intended arithmetic. |
| 13 | Predating | none | [#5417](https://github.com/shakenfist/shakenfist/issues/5417). A multi-tenancy question, not a defect of this change. |
| 14 | Predating | none | Not filed: an issue, or a declined entry against the existing threat model, is Michael's call. |
| 15 | Advisory | none | [#5418](https://github.com/shakenfist/shakenfist/issues/5418), against the guard rather than against `tox -edocs`: a tree walk which ignores `.gitignore` will keep finding generated text. Worked around here by removing `site/`. |
| 16 | Advisory | `c0f06c3893` | [#5419](https://github.com/shakenfist/shakenfist/issues/5419). Needs a change to `get_daemon_state()`, not a patch to this phase. |

Findings 1 and 7 are closed in this pull request. Findings 2 to 6, 8 and 9 are
one pull request against `develop`, which also fills this phase's `Merged` cell
and sets the plan to `Complete`. Findings 12, 13, 15 and 16 are issues;
none is this phase's to fix, 12 and 14 each need a decision rather than a
patch, and 14 is not filed.

## `PUSH-AUDIT.md` management checklist

- **Wave 1 passed** -- `pre-commit`, `tox`, `tox -edocs`, the mermaid
  render, the five style greps per range. Proto stubs: not applicable,
  no proto in range.
- **Wave 2 findings reviewed** -- all sixteen above, each re-derived in
  the management session.
- **Blocking findings fixed and re-verified** -- finding 1 is closed in
  this pull request (prose only, nothing to self-grade). The phase does
  not close until the findings pull request for 2 to 9 lands.
- **Security findings assessed** -- no critical and no high. Three
  fail-closed read reports, two medium and one low, all of which are
  finding 16, the single `node_daemon_states` conflation seen from three
  angles, graded medium; two predating notes, 13 and 14.
- **Commit history clean** -- *no,* and unfixably so: finding 10.
- **Branch up to date with the target branch** -- vacuous. All three
  ranges merged into `develop` between 2026-12-20 and 2026-12-22; there
  is nothing to rebase.
- **Ready to push** -- vacuous for the same reason. The ranges are
  already on `develop`; what this phase pushes is its own record.
