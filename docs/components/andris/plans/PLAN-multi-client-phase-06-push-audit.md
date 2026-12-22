# Several clients at once, phase 6: the push audit

## Goal

Run `PUSH-AUDIT.md` over everything this plan landed, decide what to
do about each finding, and bring the plan to a close. This is the last
phase. It changes no behaviour: it reads the accumulated diff of
phases 1 to 5, records the range it read, and either resolves the
findings or declines them in writing.

## Planning effort

Medium. The master plan asks for high effort on phases 1 to 3 and
medium on 4 and 5, and says nothing about this one. An audit's
judgement is spent inside the sub-agents and in triage, not in the
planning: the shape is set by `PUSH-AUDIT.md` and by two phases of
precedent in this repository.

## Scope

In scope:

* Wave 1 and wave 2 of `PUSH-AUDIT.md` over the five merge commits
  the Execution table records, read against their first parents.
* The kerbside landing, `9ac30ad` (#872), reviewed here rather than
  cited, for the reason in decision 4.
* Recording the audit range in the master plan.
* A verdict on each of the nine success criteria and each of the five
  management review checklist items.
* Setting the master plan's status and its `docs/plans/index.md` row.

Out of scope, and stated here because each is a thing a reader will
expect:

* **Fixing the findings.** Findings land as their own pull request
  against `develop`, after this one merges, as the
  `plan-push-audit-phase` shared block requires. What this phase owes
  each finding is a decision in writing: fix in that pull request, or
  decline with a reason.
* **Re-auditing phase 5's documentation reversal.** Phase 5 was itself
  a documentation phase whose sweep is recorded and was independently
  re-run by the management session. Wave 2c reads its diff like any
  other, but it does not redo the eight-place sweep.
* **Re-proving success criterion 6.** It already reads **Met**, from
  phase 5 (`PLAN-multi-client.md:192`). Step 6g cites that rather than
  checking it again. Criterion 5 likewise reads **Met** from phase 4.
* **Phase 5's unticked checkboxes.** The Definition of done in
  `PLAN-multi-client-phase-05-docs.md` is still written with `[ ]`
  boxes. Every item was verified before that phase merged, in the
  management session and in this phase's completion check; the boxes
  were simply never struck through. This phase does not go back and
  tick them, and nobody should read them as outstanding work.

## What the survey found

The master plan's section for this phase is two lines
(`PLAN-multi-client.md:565-568`): "Run `PUSH-AUDIT.md` over the merge
commits recorded in the `Merged` column for every phase above." That
is accurate but incomplete, and the survey's job here was less to
check it than to establish what the phase actually runs against.

### Finding 1: the `Merged` column is two cells short

Phase 5's row (`PLAN-multi-client.md:364`) still reads `In progress`
with an empty `Merged` cell, and the kerbside landing is recorded
nowhere in the Execution table. Both are expected — a phase cannot
record its own merge commit, which is why the `plan-phase-landing`
block makes the close-out the *next* phase's first commit — but it
means this phase's first commit owes two cells, and that the audit
range is not simply readable off the table as the master plan's
section implies. Corrected at source in the registration commit.

### Finding 2: five landings, all merge commits, and the partition is exact

Verified, not assumed. All five have two parents, so
`git diff <m>^1 <m>` applies throughout and there is no
empty-tree or direct-landing case:

| Landing | PR | Phase |
|---|---|---|
| `dc460de` | #118 | 1, a registry of N sessions |
| `f2b9f34` | #123 | 2, liveness and eviction |
| `cd8fb72` | #129 | 3, arbitrating the unshareable |
| `ef0dced` | #165 | 4, the cost of a second client |
| `b8f76fd` | #216 | 5, the documentation reversal |

Together: **45 distinct paths, +8,957, −954.** The six-slice partition
in step 6a was measured and sums to exactly that.

### Finding 3: there is no platform slice

`andris/src/platform/` is **untouched** by all five landings: 0 paths,
0 insertions. Five phases of multi-client work changed the server, the
tests and the harness and never reached a platform backend. That is a
real result about where the seam fell, and it is why this phase runs
six slices where flow-control's phase 5 ran seven and X11 desktop's
phase 12 split code quality across two agents. One code-quality agent
reads all of it.

### Finding 4: the kerbside landing got no review of its own

`9ac30ad` (#872) merged with its `Automated reviewer` lane **SKIPPED**
and no human review — confirmed by the management session from
`gh pr view 872 --json statusCheckRollup` before it merged. The shared
block's citation route is therefore unavailable; see decision 4.

### Finding 5: `andris/src/server/agent.rs` is 2,284 lines

The largest file the audit range touches, and well past the point
where the `source-file-size` rule asks for a seam. Others the range
touches: `config.rs` 1,613, `server/channel.rs` 1,497,
`tests/agent.rs` 1,351, `tests/display.rs` 1,329, `server/stats.rs`
1,327, `tests/stream.rs` 1,283, `server/mod.rs` 1,107. Step 6d's code
agent reads the whole of each rather than only the diff, and says for
each whether the length has a seam to split along.

### Finding 6: two claims the completion check made that do not hold

Recorded because a later reader will otherwise re-derive them.

* The completion check reported phase 5's remote branches as leftover.
  They are gone: `git ls-remote --heads origin 'multi-client-phase-05*'`
  and kerbside's equivalent both return nothing, and both repositories
  set `deleteBranchOnMerge`.
* It reported phase 5's Definition of done as contradicting what
  landed, on the grounds that the phase had excluded code and then
  changed two comments. The exclusion was **amended at source** in
  `5287e9d`, the same commit that changed the comments:
  `PLAN-multi-client-phase-05-docs.md:75-81` now reads "Any change to
  `andris/src/` beyond two stale comments" and names both files. The
  plan and the branch agree. The one imprecision left is that the
  done-criterion names only `inputs.rs` under `andris/src/` and does
  not mention `andris/tests/multi_client.rs`, which the Scope
  paragraph three sections earlier does name. Not worth a commit.

### Finding 7: what is on `develop` beyond the five landings

`develop` is at `9c8cedc`, which carries the five landings plus
unrelated work — the review-mark prune bot and renovate among it. Wave
1 runs against that tree, not against the patch, so a wave 1 failure
may belong to `develop` today rather than to this plan. Step 6b must
say which. #215 in particular is a known-flaky stream timing
assertion that fails under CPU contention and passes alone.

## Decisions

1. **This phase gets its own plan file**, rather than being planned in
   the master plan as the Execution table's "This file, below" cell
   promises. Phase 5 of the flow-control plan and phase 12 of the X11
   desktop plan both did the same: a step table carrying patch paths
   and partition figures does not belong in a master plan's prose. The
   table's `Plan` cell is repointed at this file in the registration
   commit.

2. **The audit range is the five merge commits in finding 2**, each
   read against its first parent. All five are merge commits, so the
   simple form applies throughout.

3. **Six slices, and the partition is a gate.** The judgement agents
   get patch file paths, not revision ranges, because `develop...HEAD`
   on this branch holds only this phase's own edits. Step 6a proves
   the slices sum to the whole before anything else is spent; if they
   do not, it stops, and every step after it would have been wasted.

4. **Kerbside's landing is audited here, documentation-only.** The
   shared block wants a landing in another repository audited in its
   own pull request and cited by the plan's push-audit phase. That did
   not happen (finding 4), and the honest alternatives were to run it
   late or to declare the plan audited with a hole in it. #872 is one
   commit of pure documentation — four markdown files, +12/−12 — so a
   scoped documentation review is cheap and conclusive. It gets wave
   2c's brief and nothing else: no wave 1, because kerbside's test
   suite has nothing to say about four prose edits. The phase records
   that the citation route was missed rather than pretending it was
   followed.

   This is the decision a reviewer is most likely to argue with, and
   the argument against it is a fair one: the rule is the rule, and
   the remedy for missing it is a retrospective audit pull request in
   kerbside, not a borrowed brief in andris's phase. Two things decide
   it the other way. The change is twelve lines of prose whose whole
   purpose was to stop kerbside overclaiming about andris, so andris
   is where the knowledge to review it sits; and splitting the review
   across two repositories' phases would leave neither able to say the
   plan was audited. Precedent agrees — flow-control's phase 5 hit
   exactly this and took the same decision — but precedent is not the
   reason, and if the reviewer prefers the kerbside pull request, the
   cost of changing course is one step's brief.

5. **Four judgement agents, not five or six.** Finding 3 removes the
   platform slice, so one code-quality agent reads `server` and
   `core` together. Security stays its own agent at opus: these five
   phases put a second, third and Nth client on a path that had
   carried one, and every byte any of them sends is attacker
   controlled.

6. **A finding that restates an open issue is reported as such.** Open
   and touching this plan's files: #217 (no warning when the input
   method is advertised but dead), #215 (the flaky stream assertion),
   #211 and #210 (consistency audits, #210 being plan-phase references
   in particular), #202 and #187 (pre-alpha wording), #201
   (`running.md` says pacing counts messages, not bytes), #192 (a
   still desktop costs 3% of a core), #184 (`--version` carries no
   sha), #181 (`reading-guide.md` omissions), #169, #168, #160, #159
   and #15. An agent that rediscovers one cites it instead of filing a
   new one. #201 and #210 are the two most likely to be rediscovered,
   because wave 2c greps for exactly what they describe.

7. **Wave 1 runs against the current tree, and a failure there is not
   automatically a finding against this plan.** See finding 7. Step 6b
   says which of the two a failure belongs to, and re-runs a failing
   test alone on a quiet machine before calling it anything.

8. **The plan reaches `Complete` only when the findings are resolved
   or declined, so this phase probably does not set it.** The shared
   block is explicit that a plan is not complete until its audit's
   findings are closed out, and the findings pull request comes after
   this one. Step 6g sets `Complete` only if the audit found nothing
   or everything was declined in writing on the spot; otherwise it
   leaves `In progress` and names the findings pull request as what
   the plan waits on. The audit phase records no `Merged` cell of its
   own: it closes itself out in its own pull request.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 6a | low | haiku | none | Assemble the audit patches and prove the partition. Nothing here interprets anything. Scratch directory given as a full path. The five landings are the merge commits `dc460de f2b9f34 cd8fb72 ef0dced b8f76fd`, each contributing `git diff <m>^1 <m>`; concatenate all five into `whole.patch`. Then build six area patches over the same five landings, each with a `-- <pathspec>` filter: `server.patch` (`andris/src/server`), `core.patch` (`andris/src ':(exclude)andris/src/server' ':(exclude)andris/src/platform'`), `tests.patch` (`andris/tests`), `harness.patch` (`scripts tools '.pre-commit-config.yaml' Makefile .github`), `docs.patch` (`':(glob)*.md' ':(glob)docs/**/*.md' ':(exclude)docs/plans'`). Measure, but do not write, the `docs/plans` slice. **The gate:** the six slices must partition the whole diff exactly. Print each slice's distinct path count, insertions and deletions from `--numstat`, and check they sum to the whole. Expected: 45 distinct paths, 8,957 insertions, 954 deletions overall; server 9/+1630/−187; core 2/+249/−6; tests 9/+1748/−304; harness 7/+1189/−213; docs 10/+733/−150; plans 8/+3408/−94. Also confirm `andris/src/platform` contributes 0 paths, which is why there is no platform slice. If any number differs, stop and report: the range or a pathspec is broken. |
| 6b | low | sonnet | none | Wave 1 of `PUSH-AUDIT.md`, from the repository root: `pre-commit run --all-files`, then `make lint`, then `make test`. Cargo runs inside Docker via the `Makefile`; **never run cargo on the host**. These run against the **current tree** at `9c8cedc`, not the audit range, so a failure may be a regression on `develop` today rather than a finding against this plan — the report must say which it is, per decision 7. One specific trap: `a_frame_the_budget_holds_back_is_a_server_drop` in `andris/tests/stream.rs` is issue #215, which charges a wait to the message ceiling under CPU contention; it passes alone and has failed beside a Docker build. If it fails, re-run it alone on a quiet machine before reporting it, and cite #215. Report each command's exit status and the full output of any failure. Fix nothing. If anything other than #215 fails, stop and report rather than going on: wave 2 is only worth spending on if wave 1 passes. |
| 6c | low | sonnet | none | Wave 2's mechanical scan plus the *Style conformance — judgment portion* brief from `PUSH-AUDIT.md`, against `whole.patch` from step 6a rather than a revision range. Mechanical, over added lines only: TODO, FIXME, HACK and XXX; new `#[allow(dead_code)]`; new `unsafe` blocks and new `#[allow(unsafe_code)]`; new `.unwrap()` and `.expect()` outside `#[cfg(test)]`. Then the style-conformance judgment portion verbatim, with this repository's four invariants: every SPICE message type andris sends is named in ryll's `logging::message_names` (a type ryll does not model is **blocking** — kerbside terminates the session on it, and these five phases added `NOTIFY` and `DISCONNECTING` traffic on the eviction path, so check those first); nothing depends on `shakenfist-spice-renderer`; platform concerns sit behind their traits rather than being called from protocol code; and no field silently changed units without a rename or a doc comment. Also grep the whole patch for `phase <number>` and for `PLAN-` or `docs/plans` citations outside `docs/plans/` — issue #210 is open on exactly that, so cite it rather than filing a new one. Report, do not fix. |
| 6d | high | sonnet for 2a, 2b, 2c, 2c-kerbside; opus for 2d | none | Four judgement agents from `PUSH-AUDIT.md`'s wave 2, plus the kerbside one, run in parallel, each given a **patch file path** from step 6a and the runbook's brief verbatim plus the additions below. All of them: the patches are the accumulated diff of phases 1 to 5 as they landed between 2026-11-17 and 2026-12-22; report what the patch shows and do **not** check it against the current tree, which is step 6e's job. **2a** (code quality, `server.patch` + `core.patch`): five phases layered onto the same modules, so look for duplication across the session registry, the eviction path and the arbitration rules, and for wire handling that belongs in ryll's `shakenfist-spice-protocol` rather than here. Under the `source-file-size` rule read the whole of each file the patch touches, not only the diff: `andris/src/server/agent.rs` is 2,284 lines, `config.rs` 1,613, `server/channel.rs` 1,497, `server/stats.rs` 1,327, `server/mod.rs` 1,107. Say for each whether the length has a seam to split along, and check #15 (splitting the X11 clipboard thread's module) before filing anything similar. **2b** (test review, `tests.patch` with `whole.patch` for context): +1,748 lines of tests is the second largest slice, so the question is whether the multi-client behaviour is tested at its decision points rather than only end to end — a cap that refuses the N+1th client, a deadline that evicts, a resize refused while shared, a clipboard that does not loop, the eviction tie resolved to the client that arrived first. `andris/src/server/session.rs`'s `longest_quiet` resolves a tie by arrival order through a strict `>` in a `reduce`; say whether a test pins that. Distinguish "untested" from "untestable on CI". **2c** (documentation review, `docs.patch` plus `harness.patch` for build and CI facts): `docs/several-clients.md` is the page phase 5 created and the one most likely to drift from the code; check every rule on it against `andris/src/server/`, not against another page. Check that no figure in `docs/performance.md` contradicts another and that every cell named as run has a result. Issue #201 says `docs/running.md`'s JPEG section describes pacing as counting messages when it counts bytes — confirm and cite, do not re-file. `docs/plans/**` is deliberately not in your patch. **2c-kerbside** (documentation review, kerbside): read `shakenfist/kerbside` at `origin/develop` read-only, in its own clone beside this one; the patch is `git diff 9ac30ad^1 9ac30ad`, four files, +12/−12. Apply the same documentation brief, scoped: the change narrows claims that a SPICE server serves one client at a time so they name the hypervisor's or qemu's server rather than SPICE in general. Check that each narrowed sentence is now true of the thing it names, that the three places deliberately left alone (`docs/testing.md:1446`, `docs/direct-qemu-harness.md:294`, `docs/use-cases/proxmox.md:117`) are in fact already qemu-specific, and that no page kerbside still ships contradicts a narrowed one. Per decision 4 this review happens here because it did not happen in #872. **2d** (security, opus, high effort, `server.patch` + `core.patch`): this plan put N clients on a path that had carried one, and every byte each sends is attacker controlled. Check the session registry for what a client can do to another client's session — eviction it can trigger, state it can read or clobber, a slot it can hold; the `--max-clients` cap and the `--client-timeout` deadline for off-by-one and for a client that can refill a slot faster than it is freed; the eviction farewell (`NOTIFY` then `DISCONNECTING` with `SPICE_LINK_ERR_OK`) for whether a hostile client can make andris spin or leak descriptors mid-farewell, noting ryll#810 (each reconnect attempt opens two connections about a second apart) as a known client behaviour the server must survive; the clipboard mailbox and `last_crossed` loop-breaking for a client that can flood another; the resize rate limit (3 at once, +1 every 2s) for whether it bounds what it claims to; and any new `Arc`, `Mutex` or atomic pattern for deadlock and race under genuine concurrency rather than the two-client case the tests use. |
| 6e | high | management (planned: opus) | none | Triage, in the management session. Take every finding from 6b, 6c and 6d and classify each against **current `develop`** as `still-present`, `already-fixed` or `moved`. The newest landing is hours old, so assume a finding is live unless you can point at what fixed it: `already-fixed` **requires** naming the commit or the current code that resolves it, and a finding you cannot locate stays `still-present` for a human. Give each `still-present` finding its current file and line. Check each against the open issue list in decision 6 before reporting it as new. Output one table: finding, source agent, severity, status, current location, existing issue if any. |
| 6f | low | management (planned: sonnet) | none | Record the derivation in the master plan, in its own commit, subject "Record the push audit's range." Add to the phase 6 section: the five landings as the audit range with their pull request numbers, the fact that all five are merge commits read against their first parent, the six-slice partition with the figures step 6a proved, that `andris/src/platform` is untouched by the whole range, and that kerbside `9ac30ad` (#872) was audited in this phase rather than in its own pull request, with decision 4's reason. Commits and ranges go in that section, not in the `Status` column, which holds one vocabulary term. Do not restate findings here; they belong to step 6g. |
| 6g | medium | management | none | Management step, not a sub-agent step. Four parts. (i) Review 6e's table, decide fix-or-decline for every finding, and record the outcome in the master plan under a new *Items deferred from the push audit* heading, each declination with its reason in writing. If the audit found nothing, that is one sentence and a real result. (ii) Fill in the master plan's *Bugs fixed during this work* section, which currently names ryll#810 and the fact that `v0.1.0` predates the farewell; say what else five phases fixed, and if the answer is nothing beyond those, say that. (iii) Work through the nine success criteria and the five-item management review checklist one at a time, recording a verdict with evidence for each. Criteria 5 and 6 already read **Met** from phases 4 and 5 and are cited, not re-proved. (iv) Set the master plan's status and its `docs/plans/index.md` row, per decision 8: `Complete` only if every criterion is met and every finding is resolved or declined on the spot; otherwise `In progress`, naming the findings pull request as what it waits on, and recorded with `plan-blockers`. |

Steps run in order. 6a gates everything; 6b gates 6c and 6d; 6c and 6d
write reports only, and 6d's five agents are parallel within the step.
6e needs 6b, 6c and 6d. 6f may run beside 6e. 6g is last.

## Risks and mitigations

* **The partition is wrong and nobody notices.** A pathspec that
  misses a directory means an agent reads less than it thinks it does
  and reports a clean bill for code nobody looked at. Mitigation: step
  6a is a gate with pre-computed figures in its brief, and the
  management session re-runs the sum itself before accepting 6a's
  report. The figures in the brief were measured, not estimated.
* **Wave 1 fails for a reason that has nothing to do with this plan.**
  #215 is known to fail under contention. Mitigation: decision 7 and
  step 6b's brief name it explicitly, require a lone re-run on a quiet
  machine, and require the report to attribute every failure to either
  the plan or `develop`.
* **The kerbside review is treated as satisfying the shared block.**
  It does not: the block wants the audit in #872's own pull request.
  Mitigation: step 6f records that the citation route was missed, in
  those words, so the record says what happened rather than what the
  rule wanted.
* **The audit becomes a second code review and never ends.** Five
  phases is 8,957 insertions, and an agent asked to find problems will
  find some. Mitigation: 6e's triage requires a current file and line
  for every `still-present` finding, and decision 6 sends anything
  that restates an open issue to that issue. A finding nobody can
  locate in today's tree is not a finding.
* **The plan is marked `Complete` before its findings are closed.**
  Mitigation: decision 8, and step 6g's part (iv) defaults to
  `In progress` with the findings pull request named.

## Definition of done

* [ ] Step 6a's six slices sum to 45 distinct paths, +8,957, −954, and
      the management session has re-run the sum itself.
* [ ] `andris/src/platform` is confirmed to contribute 0 paths to the
      whole range.
* [ ] `pre-commit run --all-files` passes on this branch.
* [ ] `make lint` and `make test` have both been run and their results
      recorded, with any failure attributed to either this plan or to
      `develop` as it stands.
* [ ] Every wave 2 agent has reported, and every finding appears in
      6e's triage table with a status and, where `still-present`, a
      current file and line.
* [ ] No finding in the table restates an open issue without citing
      it.
* [ ] The master plan's phase 6 section records the five landings,
      that each is a merge commit read against its first parent, the
      six-slice partition with its figures, and the kerbside review
      with decision 4's reason.
* [ ] The master plan's phase 5 row carries
      `b8f76fd (#216), kerbside 9ac30ad (#872)` and reads `Complete`.
* [ ] Phase 6's own row carries no `Merged` cell.
* [ ] Each of the nine success criteria and each of the five checklist
      items has a verdict with evidence, criteria 5 and 6 citing
      phases 4 and 5 rather than being re-proved.
* [ ] The master plan's status and the `docs/plans/index.md` row agree
      with each other, and if either is not `Complete` the reason is
      named in the plan and recorded with `plan-blockers`.
* [ ] `git diff --stat develop -- andris/src/ andris/tests/` is empty
      on this branch: an audit changes no code.

## Execution notes

*Filled in as the phase runs.*

* 2026-12-22, AEDT: planned. Phase 5 closed out in the first commit of
  this phase, as `plan-phase-landing` requires, with
  `b8f76fd (#216), kerbside 9ac30ad (#872)` in its `Merged` cell —
  the merge commit on each side, not the branch commit `d018172` that
  this plan's `plan-blockers` notes carried before the kerbside PR
  merged.
* 2026-12-22, AEDT: back brief answered. Decision 4 kept as planned
  (kerbside reviewed here); decision 8 kept as planned (the plan stays
  `In progress`, pointing at the findings pull request); this session
  was given leave to push and open the pull request.
* Steps ran 6a, then 6b alone, then 6c and 6d's five agents in
  parallel, then 6e, 6f and 6g in the management session. 6b ran alone
  rather than beside anything because it builds in the worktree and
  `make test` must not share the tree. 6a's partition was re-run by the
  management session before its report was accepted, and the patch
  files themselves were checked rather than only its arithmetic: the
  five written slices hold 37 distinct paths, `whole.patch` holds 45,
  and the 8 missing are exactly the `docs/plans` slice that row 6a
  measures but does not write.
* **Corrections to this plan, made at source after the steps proved it
  wrong.** Finding 4 said kerbside#872 narrowed four claims; it
  narrowed **five sentences across four files**, `console-sources.md`
  carrying two. And `docs/testing.md:1446`, cited as one of three
  places deliberately left alone, holds nothing relevant today: the
  qemu-specific text is at `:1487`. Both were found by 6d's kerbside
  agent and verified in kerbside by the management session.
* Three agent claims were reproduced and **did not hold**, so they are
  not findings. 6c reported `session.rs:569`'s
  `.expect("the source of session ids ran dry")` as not provably safe:
  every caller passes an infinite iterator -- production
  `std::iter::repeat_with(rand::random)`, tests `.cycle()` -- so it is
  unreachable by construction. 6b reported that the clipboard-crossing
  commits were in none of the five merges; they are ancestors of two
  of them, but ancestors through the first parent, so its conclusion
  that the code is absent from the audit patch was right while its
  reasoning was not. The earlier completion check reported phase 5's
  remote branches as leftover; both repositories delete branches on
  merge and `git ls-remote` returns nothing for either.
* Wave 1: `pre-commit run --all-files`, `make lint` and `make test` all
  exit 0. 18 suites, 795 tests, no failures. #215's
  `a_frame_the_budget_holds_back_is_a_server_drop` passed by name --
  the step's own report had only grepped for failures, so the
  management session checked the name. Load average was 3.7 to 4.9
  during the run, so the box was busy and it passed anyway.

### Triage (step 6e), in the management session

Every finding classified against `develop` at `9c8cedc`. `confirmed`
means the management session reproduced it against the tree itself.

| # | Source | Severity | Status | Where |
|---|---|---|---|---|
| 1 | 2a | medium | confirmed, still-present | `andris/src/server/stats.rs:1321-1325`, with `process.rs:33-36` |
| 2 | 2c | medium | confirmed, still-present | `docs/reading-guide.md:242` |
| 3 | 2c | low | still-present | `docs/several-clients.md` clipboard and size sections; `docs/running.md:686` |
| 4 | 2c | low | still-present | `docs/performance.md:15, 17, 180, 208`, Method section |
| 5 | 2a | low-medium | confirmed, still-present | `agent.rs:1364` against the comment in three places |
| 6 | 2a | low | still-present | `server/channel.rs` at 1,497 lines |
| 7 | 2b | low | still-present | `andris/tests/liveness.rs`, `inputs.rs` unit test, `the_slot_a_timed_out_session_held_is_free` |
| 8 | 2d | medium, design | confirmed, still-present | `channel.rs:532-539`; no keepalive anywhere in `andris/src/` |
| 9 | 2b, 2d | scope | recorded | #135, #152, outside the range |

Cited rather than re-filed, per decision 6: #201 (`docs/running.md:622`
on what the pacing counts, which 2c confirmed and refined -- it counts
both messages and bytes), #181 (`reading-guide.md` omissions, which
finding 2 is adjacent to but not covered by), #215 (the sibling of
2b's timing-bound liveness tests). The citation grep reproduced #210
nowhere in this patch.

Declined as not findings: 6c's session-id `expect` and the two other
reproduced-and-withdrawn claims above; 2a's nits on test-function
placement and a discarded `.context()`; 2c's two cosmetic long lines.

## Back brief

My understanding of this phase: it reads the 8,957 added lines that
phases 1 to 5 landed across five merge commits, through
`PUSH-AUDIT.md`'s two waves — one gate step, one wave 1 step, one
mechanical step, five parallel judgement agents, then triage, the
record, and the close-out. It changes no code. It ends with every
finding either fixed in a follow-up pull request or declined in
writing, and with the plan's status set honestly rather than
optimistically.

Two gates need Mikal before the steps run:

1. **Decision 4, the kerbside review.** Reviewing #872's twelve lines
   of prose here, in andris's phase, rather than retrospectively in
   kerbside. Taking it the other way costs one step's brief and a
   second pull request in another repository; leaving it as planned
   means the record says the shared block's citation route was missed.
   This is the decision most likely to be argued with and it is cheap
   to change now, expensive after 6d has run.

2. **Decision 8, when the plan may be called `Complete`.** As planned,
   this phase almost certainly leaves the plan `In progress` and
   points at a findings pull request. If Mikal would rather the plan
   close here and the findings be filed as ordinary issues instead,
   step 6g changes and so does what the index row says.
