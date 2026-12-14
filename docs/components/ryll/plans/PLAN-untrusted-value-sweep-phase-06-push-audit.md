# Phase 6: Push audit

Parent plan: [PLAN-untrusted-value-sweep.md](/components/ryll/plans/PLAN-untrusted-value-sweep/)

## Goal

Run `PUSH-AUDIT.md` over the whole of the untrusted-value sweep --
five phases that landed as five separate pull requests -- and
resolve or decline every finding in writing. This is the plan's
closing phase.

## Planning effort

**Medium.** The runbook is written and three earlier closing audits
in this repository set the shape:
[`PLAN-decoder-hardening` phase 2](/components/ryll/plans/PLAN-decoder-hardening-phase-02-push-audit/),
[`PLAN-stream-caps-and-flap` phase 18](/components/ryll/plans/PLAN-stream-caps-and-flap-phase-18-push-audit/)
and [`PLAN-app-split` phase 7](/components/ryll/plans/PLAN-app-split-phase-07-push-audit/).
The judgment that is new here is the range: this is the first plan
in the repository whose phases landed as *five* merge commits with
unrelated work interleaved between them, and the runbook's
procedure for that case costs more than it needs to. The steps
carry their own effort levels.

## Scope

In:

- Wave 1 and wave 2 of `PUSH-AUDIT.md` over the five recorded
  phase merges.
- Triage of every finding against current `develop`.
- A fix-or-decline decision for each finding, recorded in the
  master plan.

Out:

- **Fixing the findings.** Under the `plan-push-audit-phase` shared
  block they land as their own pull request; this phase decides and
  records.
- **The two gaps phase 5 recorded as decision 5's shortfall.** The
  property gate does not catch phase 1's playback refusal, because
  `drive_one` scores a handler by `result.is_ok()` and that refusal
  returns `Ok(())`; and it does not catch the webdav backpressure
  drop. Both are stated in the phase 5 plan around line 692 and
  neither is a defect the audit discovers -- they are declined work
  with a written reason. Closing either is a change to the gate's
  design. The audit may still raise them as findings; if it does,
  step 6f records that they are already declined rather than
  deciding them twice.
- **Review-coverage staleness.** Thirty of the 59 audited files
  carry no `REVIEWS.md` mark. The `plan-phase-landing` shared block
  forbids pruning or regenerating `REVIEWS.md` in a pull request
  that changes code or documentation, and issue #841 ("Consistency:
  Human review coverage") already tracks the backlog.
- **ryll#499.** The issue asks for `openh264` to be made optional
  and commit `6c719a70` did it; the issue was never closed. It is
  not this plan's work and not a finding. It is named here so the
  next reader does not re-derive it.

## What the survey found

Two sub-agents ran: a completion check over phase 5 and a survey of
this phase's premises. **No claim in the master plan's phase 6
section was false.** That is a real result and it is unusual -- the
three-line section says only that `PUSH-AUDIT.md` runs over the
accumulated diff, which is exactly what is about to happen. The
section's claims that `Merged` is the table's last column and that
every phase here lands as one merge commit both hold.

What the survey found instead was in the *runbook*, not the plan,
and it is the reason this phase's steps depart from it. See
decision 1.

Line numbers cited into `PUSH-AUDIT.md` in this section and in the
steps below are as of `9988c4f0`, before step 6g rewrote those
regions; follow them by section name -- *Two ways this runbook is
invoked* -- rather than by line.

### Phase 5 is complete

| Check | Result |
|-------|--------|
| Master plan and `index.md` agree | Both `In progress`; set `Complete` in this branch's close-out commit |
| On `develop` | PR #922 merged 2026-12-13 as `dfd6d0dd`; all 11 commits under it are ancestors of `develop` |
| Leftover branch or worktree | None, local or remote; the remote branch is gone |
| Deferred work | kerbside#825 open and referenced at `PLAN-untrusted-value-sweep.md:998`; *Future work* gates the consistency audit at `:998-1004` |
| Decision 5 | Recorded as met in part, with the shortfall stated rather than rounded up, in the phase 5 plan around line 692 |

Definition-of-done spot checks against the merged tree: all seven
channels carry `async fn handle_message(&mut self, msg_type: u16,
payload: &[u8]) -> Result<()>`; `test_support.rs` is gated at
`channels/mod.rs:10-11` and `harness` is absent from the crate's
`default` list (`shakenfist-spice-renderer/Cargo.toml:23`, with
`harness = []` at `:76`); `channel_properties!` is instantiated
seven times in `properties.rs`; `tools/fuzz-targets.sh` lists
`fuzz_handler_dispatch` last of twelve; the fuzz `Cargo.lock` holds
no `mozjpeg`, `openh264`, `alsa` or `cpal`; `Makefile:684` carries
`-malloc_limit_mb=1024` with its reason at `:648-655`; and the
control-socket version reads `1.9` in all four places that state it.

One done-criterion failed as written and is recorded as failed: the
clause asking that step 5a edit no file under a `#[cfg(test)]`
module. Commit `98636b1e` renamed five call sites inside
`#[cfg(test)]` modules in `inputs.rs`. All five change only
`handle_server_message` to `handle_message`, with arguments and
asserted payloads untouched, and `git grep handle_server_message`
now finds nothing. The criterion's intent held; its wording did not.

### Two commits landed after the pull request was opened

PR #922 was opened at `ce7ce043` and merged at `0bdc0a52`. Two
commits were added in between, and neither is described anywhere in
the phase 5 plan's step table:

- `bc55375c` "Drain the test peer by reading, not polling." Merge CI
  failed on macOS: the webdav liveness property reported "accepted
  PING, never sent PONG" although the channel had sent it.
  `peer_drain` used tokio's `try_read`, which returns `WouldBlock`
  without a syscall until the IO driver has set its readiness flag,
  so the race reproduces on Linux too. The fix makes `peer_drain`
  async under a new `PEER_DRAIN_QUIET` of one second, and adds
  `peer_drain_sees_a_write_with_no_intervening_await`, which fails
  against the old helper deterministically. It raised
  `properties.rs`'s size baseline from 1,820 to 1,877 rather than
  splitting the file.
- `0bdc0a52` "Record the harness's readiness race." Documentation
  only: 33 lines of execution notes recording the above as the third
  instance of "a gate that does not run looks like a gate that
  passes".

**The mutation table predates that fix and was not re-run.** The
four kills stand on reasoning rather than on a second run: a
truncated drain can only under-count, and the two survivors are not
rate-based -- playback is an `Ok(())` refusal and webdav was caught
by its own tests. The audit does not re-run the mutation check, but
step 6d's test reviewer is told this so it can judge whether the
reasoning holds.

### The audit range: five merges, and a shortcut four times too wide

Every figure below was reproduced in the management session.

| Phase | Merge | PR | Files | Shortstat |
|---|---|---|---|---|
| 1 | `f4526760` | #815 | 20 | +1,518 / -29 |
| 2 | `74e1682d` | #826 | 3 | +2,059 / -14 |
| 3 | `320fd498` | #843 | 23 | +4,094 / -175 |
| 4 | `50283f61` | #900 | 22 | +1,697 / -216 |
| 5 | `dfd6d0dd` | #922 | 28 | +5,859 / -687 |
| **Union** | | | **59** | **+15,227 / -1,121** |

`PUSH-AUDIT.md:102-109` tells the auditor to give the scripts the
outer bounds, `AUDIT_BASE=<first merge>^1 AUDIT_HEAD=<last merge>`.
Here that is `f4526760^1..dfd6d0dd`: **240 files, +51,190 /
-12,384**. The runbook is not wrong about this and does not hide it
-- `:111-115` says in its own words to "read the scripts' output as
a superset and check each hit against the patch before acting on
it". But the superset is four times the real diff, and the 181
extra files are CI workflows, renovate bumps, `Cargo.toml` churn
and other plans' work. Decision 1 pays a different price instead.

**Every commit in all five merges belongs to this plan.** Checked
by listing `git log --no-merges <m>^1..<m>` for each: the only
commits that are not step work are this plan's own phase plans and
its close-out commits. Nothing foreign needs filtering out of the
patch, which is the failure
[`PLAN-stream-caps-and-flap` phase 18](/components/ryll/plans/PLAN-stream-caps-and-flap-phase-18-push-audit/)
hit with five foreign commits in its range.

Phase 1 is the one to look at twice, because it landed from a
branch named `content-validation` rather than after the plan, and
the master plan records it as "This file, steps below" rather than
as a phase file. Its seven commits are all this plan's: the
`PLAYBACK_START` refusal, the text sanitiser, the two review-round
follow-ups, the `starts_refused` counter and its control-socket
report, and the plan itself.

### The audited files by area

| Area | Files | Notes |
|---|---|---|
| Renderer | 21 | The bulk of the churn: `properties.rs` (1,877 lines, new), `webdav.rs` (+1,238), `playback.rs` (+889), `tests/handler_allocation.rs` (452, new) |
| Documentation | 12 | `AGENTS.md`, `STYLEGUIDE.md` and ten pages under `docs/` |
| Protocol | 9 | Including the whole `fuzz/` target and `text.rs` |
| Plan prose | 7 | About 5,600 lines; see decision 4 |
| Client | 3 | `ryll/src/main.rs`, `ryll/src/web/cursor.rs`, `shakenfist-spice-rdp/src/clipboard.rs` |
| Other | 7 | `Makefile`, `.github/workflows/fuzz.yml`, `Cargo.lock`, `tools/`, `glz.rs`, `shakenfist-spice-webrtc/src/bridge.rs` |

Files touched by the most phases are where the phases interacted,
which is the whole reason the shared block asks for the accumulated
diff rather than one phase at a time: `docs/plans/index.md` and the
master plan (five phases each), then `tools/source-size-baseline`,
`docs/spice-protocol.md` and `STYLEGUIDE.md` (four each), then
`snapshots.rs`, `usbredir.rs`, `playback.rs`,
`docs/troubleshooting.md` and `docs/channel-diagnostics-audit.md`
(three each).

### Wave 1 does not audit the range

`PUSH-AUDIT.md:156-158` says content-scanning checks read each file
at `AUDIT_HEAD`. In wave 1 that is true of exactly two checks, the
long-line check and the `log_message` snapshot, and **false of
everything else**: `pre-commit run --all-files` (`wave1.sh:65`),
`./scripts/check-rust.sh check` (`:73`), the Docker `cargo test
--workspace` (`:80-93`) and the raw-`println!` grep (`:123-133`)
all run against whatever is checked out. The TODO scan reads at
`AUDIT_HEAD` too, but it is `wave2-mechanical.sh:40-50` and not
wave 1's at all. The runbook does not say so. Decision 2 follows
from it.

### What the audit is likely to find

- **The source-size ratchet passes.** `python3 -I
  tools/source-size-ratchet.py` exits 0 on `develop`, all 25
  baseline entries equal the tree, and nothing is over threshold.
  Comment blocks are not enforced here -- there is no
  `tools/comment-block-baseline` -- and 118 blocks exceed fifteen
  lines, which the ratchet reports as a note.
- **No TODO, FIXME, HACK or XXX markers**, either in the audited
  files at `develop` or on any added line of the five diffs.
- **Review coverage is stale**, as set out under Scope. Out of scope.
- **No local consistency-audit entry point.** It runs in
  `shakenfist/development` and files issues; #841 is the only open
  one, and it is the review-coverage backlog.

## Decisions

1. **The scripts get five exact ranges, not the runbook's outer
   bounds.** `wave2-mechanical.sh` reads only git and costs nothing
   to run five times, once per merge with `AUDIT_BASE=<m>^1
   AUDIT_HEAD=<m>`. Five exact runs delete the filtering step that
   the outer range would make necessary -- 181 foreign files' worth
   of it -- and remove the risk that a hit from someone else's work
   is acted on as this plan's.

   **This is the decision most open to argument**, because the
   runbook is this repository's authority on the procedure and this
   phase exists to run it. A reviewer could fairly say that
   deviating from the runbook inside the audit phase is the wrong
   place to innovate, and that the documented superset-then-filter
   path is what the next auditor will expect to find. Three things
   answer that. The runbook's advice is for the scripts' convenience
   ("the two scripts want a range rather than a patch"), not a claim
   that the outer range is the right thing to audit. The exact runs
   produce a strict subset of the superset's hits, so nothing is
   lost. And the superset's cost is not evenly spread: at four times
   the diff it is the TODO and style scans that fill with other
   people's lines, which is exactly where a tired auditor stops
   checking. Step 6g writes the result back into `PUSH-AUDIT.md` so
   the next multi-merge plan inherits the cheaper path rather than
   rediscovering it.

2. **Wave 1 runs once, from this worktree at `develop` tip, and its
   verdict is about today's tree.** Running it five times would run
   the same `pre-commit`, clippy and `cargo test --workspace` five
   times over one checkout and call the results five different
   things. Its range-scoped parts -- the empty-range guard and the
   long-line check -- are the only pieces a per-phase run would
   change, and step 6a covers those from the patch instead. A wave 1
   failure is therefore a regression on `develop` today, not a
   defect in this plan, and step 6b must say which it is.

3. **The judgment agents review the patch as it was; one triage step
   maps findings onto today's code.** This is the split all three
   earlier closing audits used. Asking six reviewers to each also
   check current `develop` repeats that work six times and mixes two
   questions in every report.

4. **The judgment patch excludes `docs/plans/`, and the mechanical
   scans do not.** About 5,600 of the 15,227 added lines are this
   plan's own prose. Handing it to six judgment agents has them
   re-reading, as a diff, the plan they were briefed from. The
   mechanical scans still cover all 59 files, because the
   secret-and-private-hostname check is exactly the check that must
   not have a hole in it. Two plan files are read by a judgment
   agent for a specific reason rather than excluded blindly:
   `docs/plans/index.md` and `docs/plans/order.yml`, whose rows five
   phases rewrote, go to the documentation reviewer in step 6d.

5. **Six judgment agents, split by area.** At 59 files this is
   between decoder-hardening's 22 (one agent per area) and stream
   caps' 64 (five area patches). The renderer alone is 21 files and
   holds `properties.rs`, `webdav.rs` and `playback.rs`, so it gets
   its own code-quality and security agents.

6. **The security review is the one that matters, and gets opus at
   high effort, twice.** This plan is a security plan: its whole
   subject is values a hostile server chooses. The question is not
   "is this code safe" but "does each bound actually bound, and did
   any refusal open a new path" -- an off-by-one in a cap, a
   sanitiser that misses a class, a refusal a server can drive to
   flood the log, a queue bound that drops the wrong message.

7. **Findings land in a separate pull request, after this one.**
   This branch carries the close-out, the plan and the execution
   record. If nothing needs a code change, this branch sets the plan
   `Complete` itself and records no `Merged` cell for this phase,
   per `plan-phase-landing`. If the findings are one or two small
   edits, the management session raises folding them in at step 6f
   rather than settling it now.

## Steps

Steps 6a to 6e produce findings recorded in this file, not code.
`$PATCH` is `<scratchpad>/uvs-audit.patch` and `$AREA` is
`<scratchpad>/uvs-<area>.patch`, in the scratchpad directory of the
session running the phase; write their absolute paths into each
brief. The runbook's own example writes to `/tmp`, which this
machine's conventions replace with the session scratchpad.

The five merges, in order, are `f4526760` `74e1682d` `320fd498`
`50283f61` `dfd6d0dd`.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 6a | low | sonnet | none | Assemble the patches and run wave 2 mechanical five times. First `for m in f4526760 74e1682d 320fd498 50283f61 dfd6d0dd; do git diff "$m^1" "$m"; done > $PATCH`. **Gate:** `git diff --shortstat` per merge must read exactly 20 files/+1,518/-29, 3/+2,059/-14, 23/+4,094/-175, 22/+1,697/-216 and 28/+5,859/-687, and the union of `git diff --name-only` must be 59 files. If any figure differs, stop and report: every later step depends on the range. Then build five area patches from the same five ranges with `-- <paths>`: `renderer` (`shakenfist-spice-renderer/`), `protocol` (`shakenfist-spice-protocol/`), `client` (`ryll/ shakenfist-spice-rdp/ shakenfist-spice-webrtc/ shakenfist-spice-compression/`), `docs` (`AGENTS.md STYLEGUIDE.md docs/` excluding `docs/plans/`, plus `docs/plans/index.md` and `docs/plans/order.yml`), and `other` (`Makefile .github/ Cargo.lock tools/`). Print the set difference between the union of the area patches and the 59 files to prove the only files left out are the five phase-plan bodies and the master plan. Then run `AUDIT_BASE="$m^1" AUDIT_HEAD="$m" tools/audit/wave2-mechanical.sh` for each of the five and report each run's output verbatim with its exit code. Note that with `AUDIT_HEAD=<m>` the TODO scan reads files as of that merge, so a hit may have been fixed by a later phase -- report hits, do not fix any, and check each against `$PATCH`. Do not interpret anything else; this step assembles and runs. |
| 6b | low | sonnet | none | Run wave 1 once, from this worktree, as a **background task** under `timeout 3600` -- the Docker build and test cycle is long and `docker images ryll-dev` may print nothing, in which case the image is built on first use. Command: `AUDIT_BASE=f4526760^1 AUDIT_HEAD=dfd6d0dd timeout 3600 tools/audit/wave1.sh`. Exit codes are tabulated in `PUSH-AUDIT.md`. Three things to know before reading the output. (i) `pre-commit run --all-files`, `scripts/check-rust.sh check`, the Docker `cargo test --workspace` and the raw-`println!` grep all run against the **current checkout**, not the range, so a failure there is a regression on `develop` today -- say which it is. (ii) The range-scoped long-line and `log_message` checks read file content at `dfd6d0dd`, and because the explicit range here is the 240-file superset, those hits include other plans' files: report every hit with its file, and mark which fall inside the 59 audited files. (iii) On exit 1 to 3, stop and report; do not go on. Report the exit code and every non-pass line. |
| 6c | medium | sonnet | none | The runbook's *Style conformance -- judgment portion* against `$PATCH`. Four areas deserve particular attention in this plan. (i) Every refusal added across five phases should log with a channel-prefixed `warn_once!` key that names its channel and its failure, the way the existing keys do -- list any that use plain `warn!`, or whose key is too broad to tell two refusals apart. (ii) Counter names: five phases added snapshot counters (`starts_refused` and the webdav and usbredir counters among them); check each is named for what it counts and is published consistently. (iii) No plan phase or decision citations in code or documentation -- this repository forbids them, and five phases of prose is where one leaks. (iv) Any field that changed units without a rename. Report a short list, or "Style checks passed." |
| 6d | medium-to-high | sonnet (2a, 2b, 2c), opus (2d) | none | Six judgment agents from `PUSH-AUDIT.md`, run in parallel, each given an **area patch path** and the step 6c report. All six: the patches span 2026-09 to 2026-12; report what the patch shows and do **not** check it against the current tree, which is step 6e's job. Use the runbook's briefs with these additions. **2a-1 (code quality, renderer):** five phases added bounds to seven channels from the same template -- look for a guard written five times that should be one helper, and for comments longer than the guard they explain, per the `comment-proportion` rule. `properties.rs` is 1,877 new lines built from a `channel_properties!` macro instantiated seven times: judge whether the macro earns its complexity. **2a-2 (code quality, protocol + client + other):** `text.rs`'s sanitiser, `proxy.rs`, the RDP clipboard bound and the web cursor clamp were written by different phases to solve the same shape of problem; say whether they should share code. **2b (test review, whole code patch):** each bound and refusal these five phases added should have a regression test that fails on the old code; map test to bound and name any bound without one. Phase 5's mutation table claims four kills with the per-fix tests disabled, and the two survivors are recorded as declined work -- **the table was produced before `bc55375c` fixed a readiness race in the test harness and was not re-run**; judge whether the reasoning that the kills still stand (a truncated drain can only under-count, and neither survivor is rate-based) actually holds. **2c (documentation review, docs patch):** `docs/spice-protocol.md`, `STYLEGUIDE.md`, `AGENTS.md`, `docs/troubleshooting.md`, `docs/channel-diagnostics-audit.md`, `docs/development.md` and `docs/ci.md` must agree with each other and with the code, and none may quote a cap's value where the code is the authority. Check the control-socket version agrees everywhere it is stated. Also check `docs/plans/index.md`'s row for this plan and `docs/plans/order.yml`, which five phases rewrote. **2d-1 (security, opus, high, renderer):** the highest-value target. For each bound these phases added to the seven channels, say whether it actually bounds and whether the refusal opened anything new: the webdav closed-id hold and its write queue, the usbredir decompression refusal, the SCSI data-out overshoot check, the `STREAM_ACTIVATE_REPORT` window floor, the GLZ cross-reference budget, the `CHANNELS_LIST` length bound, and the playback `START` refusal. Check whether a hostile server can drive any new `warn_once!` site or counter to unbounded growth, and whether the `harness` feature can reach a build where it is not meant to be. **2d-2 (security, opus, high, protocol + client):** `text.rs`'s `sanitise_untrusted` -- does it cover every class it claims, including the bidi set and the two mandatory line separators, and can a server construct text that escapes it; `proxy.rs`; the Opus forward gated on ryll's own decode; the clipboard bound in the guest-to-client direction and whether the other direction is still unbounded; the web cursor clamp against the RDP one. Severity per the runbook. |
| 6e | high | opus | none | Triage. Take every finding from 6a, 6b, 6c and 6d and classify each against **current `develop`** as `still-present`, `already-fixed` or `moved`. All 59 audited files are still at the same paths. The drift is uneven: phase 1's files have had three months of other work over them, phase 5's barely any. A finding you cannot locate is `already-fixed` **only** if you can name the commit that fixed it; otherwise it stays `still-present` for a human look. Two findings are already decided and must be marked as such rather than re-opened: the property gate's blindness to an `Ok(())` refusal, and the webdav backpressure drop -- both are declined in writing in the phase 5 plan around line 692. Output one table: finding, source agent, severity, status, current file and line, and for `already-fixed` the fixing commit. |
| 6f | medium | opus | none | Management step, not a sub-agent step. Decide fix-or-decline for each `still-present` finding and record the outcome in the master plan under a new *Items deferred from the push audit* heading, in the shape `PLAN-decoder-hardening.md` uses. Every declination gives a reason. Record the wave exit codes, the wave 2 output summarised, and the 6e table in this file under an *Execution record* heading. Update the master plan's *Bugs fixed during this work* if the audit adds any. If nothing needs a code change, say so in one sentence and set the plan `Complete` in both the Execution table and `index.md` on this branch; otherwise leave it `In progress` and open the findings pull request after this one merges. Raise decision 7's fold-in question with the operator if the findings are one or two small edits. Commit subject: "Record the untrusted-value sweep push audit." |
| 6g | low | sonnet | none | Write decision 1's result back into `PUSH-AUDIT.md`, in its *Two ways this runbook is invoked* section near `:102-115`. Two corrections, both load-bearing for the next multi-merge plan. (i) Where a plan landed as several merges, `wave2-mechanical.sh` reads only git and is cheap, so it is run once per merge with the exact `<m>^1..<m>` range rather than once over the outer bounds; give this plan's numbers as the worked example -- five merges, 59 files and +15,227 against the outer range's 240 files and +51,190. Keep the superset-and-filter paragraph for `wave1.sh`, which cannot be run per merge for the reason in (ii). (ii) The claim at `:156-158` that content-scanning checks read at `AUDIT_HEAD` is true only of the TODO, long-line and `log_message` checks; say plainly that `pre-commit`, clippy, `cargo test --workspace` and the raw-`println!` grep run against the checkout, so wave 1's verdict is about the tree it runs in and not about the range. Also change the `/tmp/plan-audit.patch` example at `:99` to the session scratchpad. Do not touch the three shared blocks, whose canonical copies live in `shakenfist/development`. Own commit, subject "Correct the runbook on multi-merge ranges." |

## Risks and mitigations

- **A clean audit for the wrong reason.** An empty or wrong range
  reads as no findings, and this is the failure the whole phase
  exists to prevent. Step 6a gates on five exact shortstats and the
  59-file union before anything else runs; the management session
  checks the 6a report states those figures before starting 6d.
- **Wave 1 fails for reasons that have nothing to do with this
  plan.** It runs against today's tree. Step 6b must say which kind
  of failure it is; a `develop` regression is reported and handled
  outside this phase, and it does not block wave 2, which only
  reads git.
- **The superset's style hits are read as this plan's.** Step 6b
  runs wave 1 on the 240-file outer range, so its long-line and
  `log_message` hits include other plans' files. The brief requires
  each hit to be marked inside or outside the 59, and the management
  session spot-checks two before accepting the report.
- **Stale findings from phase 1.** Three months of unrelated work
  has gone over `playback.rs`, `main_channel.rs` and
  `docs/spice-protocol.md` since `f4526760`. Step 6e exists to stop
  a finding being acted on at old line numbers, and its "name the
  fixing commit" rule stops one being waved away as fixed. The
  management session spot-checks two `already-fixed` claims.
- **The two declined gaps are re-litigated.** The security agents
  are well placed to find exactly the two things phase 5 already
  declined, and an audit that re-opens a decided question burns the
  triage step's credibility. Step 6e marks both as decided; step 6f
  records rather than re-decides.
- **Six agents is more review than 59 files need.** The area split
  could be three agents. The case for six is that the renderer is a
  third of the files and carries all of the concurrency, and that
  the security question is the plan's whole subject. If 6d's reports
  overlap heavily, that is worth recording for the next audit.

## Definition of done

- The five per-merge shortstats and the 59-file union in this
  plan's survey section are reproduced by step 6a and recorded in
  the execution record. The two sets of numbers are equal.
- The execution record holds wave 1's exit code, the five wave 2
  runs' exit codes and output in summary, and the step 6e triage
  table.
- Every row of the 6e table except the withdrawn `CQ1-7` appears
  under *Items deferred from the push audit* in the master plan, as
  fixed in the findings pull request, declined with a reason, or to
  be filed as an issue. Grouped ids (`FUZZ-DRAIN`,
  `SEC1-9 / SEC2-12`, `CQ1-3 + TR9`, `CQ1-8 + ST7`, `CQ1-9 + ST8`)
  are one row in one table and several in the other, so this is a
  reconciliation rather than a row count; the triage table's closing
  paragraph states the totals it comes to.
- The two findings phase 5 already declined appear in the 6e table
  marked as decided, not as new findings, if the agents raise them.
- The master plan's Execution table reads phase 5 `Complete` with
  `Merged` `dfd6d0dd`, and phase 6 linked to this file.
- `PUSH-AUDIT.md` no longer tells a multi-merge plan to use only the
  outer bounds, and no longer claims that all of wave 1's
  content-scanning reads at `AUDIT_HEAD`. Checkable by grep: the
  section names `wave2-mechanical.sh` as runnable per merge, and
  names `pre-commit`, clippy and `cargo test` as running on the
  checkout.
- No shared block in `PUSH-AUDIT.md` or the master plan is modified.
  Checkable by `git diff` over the `shared-block:` markers.
- If the audit found nothing needing code, the master plan and
  `index.md` both read `Complete` and phase 6's `Merged` cell is
  empty. Otherwise both read `In progress`.
- `pre-commit run --all-files` passes on each commit.

## Back brief

Before executing any step, back brief the operator on:

- the range (five merges, 59 files, +15,227) and decision 1's
  departure from the runbook, which is the decision most likely to
  be argued with;
- the six judgment agents and their models;
- how findings will be landed, and decision 7's fold-in question;
- whether step 6g's edit to `PUSH-AUDIT.md` belongs in this phase at
  all, or in its own pull request. It is a runbook correction rather
  than an audit finding, and a reviewer may prefer it separated.

Gate the phase after step 6a: if the shortstats do not match, the
range is wrong and nothing after it is worth running.

## Execution record: 2026-12-14 (AEDT)

### Back brief answers

The operator confirmed decisions 1 and 2 (five exact per-merge ranges
for `wave2-mechanical.sh`, wave 1 once from this worktree) and
approved step 6g landing in this phase as its own commit. Two answers
departed from the plan as written:

- **Decision 7 was settled rather than deferred.** The plan said the
  fold-in question would be raised at step 6f once the findings were
  known. The operator settled it in the back brief instead: findings
  **always** land as their own pull request, whatever their size. Step
  6f therefore records and decides without asking, and this phase
  leaves the plan `In progress` for that pull request to close.
- This session may push the branch and open the pull request.

### Departures from the plan

- **Steps 6a and 6b ran in parallel**, and 6c started before wave 1
  finished. 6a only reads git and writes to the scratchpad; wave 1
  writes nothing tracked. The plan's risks section already says a wave
  1 failure on today's tree does not block wave 2. Wave 1 then passed,
  so nothing was discarded.
- **The management session wrote the consolidated findings file**
  (`findings.md`, 54 findings with unique ids) between 6d and 6e,
  because the six agents used colliding ids: both code-quality agents
  numbered from `Q10`, and both security agents used `S10`. 6e was
  briefed against that file rather than against six reports.
- **Step 6g's brief carried an invocation path it did not verify.** It
  reported this honestly; the path is correct, because step 6a had
  already run exactly `AUDIT_BASE=<m>^1 AUDIT_HEAD=<m>
  tools/audit/wave2-mechanical.sh` five times.

### Two errors the audit made about itself

Both are recorded because a push audit that hides its own mistakes is
worth less than one that does not.

- **A brief of the management session's carried a false premise.** The
  documentation agent reported that `ARCHITECTURE.md` "changed by 42
  lines across the five merges", said it had not read it, and left it
  for triage. The management session carried that into `findings.md` as
  an established premise instead of checking it. Step 6e checked: `git
  diff <m>^1 <m> -- ARCHITECTURE.md` is **empty for all five merges**.
  The 42 lines came from the date-window diff and belong to six
  unrelated commits. The file needed no review and is not this plan's.
  This is exactly the failure the skill warns of -- an agent builds on
  a wrong claim in its brief and hands it back looking like a finding.
- **Step 6a found a bug in its own brief.** The docs area patch was
  specified as `':(exclude)docs/plans/' docs/plans/index.md
  docs/plans/order.yml`. In git an exclude pathspec beats a later
  include, so both files were silently dropped -- the exact failure
  mode decision 4 is most exposed to. The agent noticed, regenerated
  with `':(exclude)docs/plans/PLAN-*'`, and said to use that instead.
  Verified: the union of the five area patches is then 54 files, and
  the difference from the 59-file union is exactly the five plan
  bodies.

### Step 6a: the gate, and wave 2

**Gate passed.** All five shortstats reproduced exactly, and the union
is 59 files.

| Phase | Merge | PR | Files | Shortstat |
|---|---|---|---|---|
| 1 | `f4526760` | #815 | 20 | +1,518 / -29 |
| 2 | `74e1682d` | #826 | 3 | +2,059 / -14 |
| 3 | `320fd498` | #843 | 23 | +4,094 / -175 |
| 4 | `50283f61` | #900 | 22 | +1,697 / -216 |
| 5 | `dfd6d0dd` | #922 | 28 | +5,859 / -687 |
| **Union** | | | **59** | **+15,227 / -1,121** |

Every commit in all five merges is this plan's: the step work, its own
phase plans, and its own close-out commits. Nothing foreign needed
filtering, which is the failure `PLAN-stream-caps-and-flap` phase 18
hit with five foreign commits in its range.

Area patches: renderer 21 files, docs 14, protocol 9, client 5, other
5 -- 54, plus the five plan bodies the judgment agents deliberately did
not see.

**Wave 2 mechanical, five runs, all exit 0.** Zero TODO/FIXME/HACK in
every run. No new `#[allow(dead_code)]`. One new `unsafe`: the
test-only counting allocator at `tests/handler_allocation.rs:65`, whose
three methods delegate to `System`. New `#[test]` functions by merge:
19, 0, 16, 11, 14 -- an undercount, because `channel_properties!`
expands to five tests across seven channels and `allocation_property!`
adds seven more, so roughly a hundred more tests run than were counted.

### Step 6b: wave 1, exit 0

`pre-commit` (no hook modified a file), rustfmt and clippy, and the
Docker `cargo test --workspace` all passed: 596 + 160 tests, 0 failed,
1 ignored. The raw-`println!` scan and the unguarded `log_message`
check reported no hits.

The long-line check is advisory and reported eight hits. **None is this
plan's.** Four are in files outside the 59. The other four --
`display.rs:1565`, `inputs.rs:415`, `usbredir.rs:223`,
`webdav.rs:429` -- were added on 2026-05-02 and 2026-08-27, three of
them by a previous push audit's own fix commit, against this plan's
first merge on 2026-11-27, and none appears as an added line in the
patch. Verified in the management session.

### Steps 6c and 6d: 54 findings

| Agent | Model | Blocking | Other |
|---|---|---|---|
| 6c style | sonnet, medium | 0 | 8 advisory |
| 2a-1 code quality, renderer | sonnet, medium | 0 | 10 advisory |
| 2a-2 code quality, protocol/client | sonnet, medium | 0 | 11 advisory |
| 2b tests | sonnet, medium | 0 | 9 advisory |
| 2c documentation | sonnet, medium | 1 | 2 advisory |
| 2d-1 security, renderer | opus, high | 0 | 1 medium, 5 low, 4 info |
| 2d-2 security, protocol/client | opus, high | 0 | 1 medium, 5 low, 3 info |

**The result this audit exists to establish came back clean.** The
renderer security agent's verdict was that every bound in its brief
bounds something real and all seven hold as written: the playback
`START` refusal (and the division it makes safe), the `CHANNELS_LIST`
cap, the activate-report clamps, the GLZ budget, the usbredir
decompression cap, the SCSI overshoot check and the webdav closed-id
hold. The protocol agent checked `sanitise_untrusted`'s refused set
against Unicode's `Bidi_Control` property and UAX #14's mandatory-break
class rather than against its own prose, and found nothing missing and
nothing extra, with the borrow fast path unable to return unsanitised
text. All 18 new `warn_once!` keys are static literals, so no server
can drive an interned-key leak.

### Step 6e: triage against `develop` at `9988c4f0`

The worktree's code is byte-identical to `origin/develop`, so every
citation is a direct read. **Nothing was `already-fixed`** -- no fixing
commit could be named for any finding, so nothing was downgraded on a
guess. One citation `moved` (the webdav half of the per-message
snapshot publish, now `webdav.rs:869`). Two are `decided`, from phase
5's own written declination. One was **withdrawn as invalid** and
replaced by its mirror image.

Severity changes made at triage, with the cross-view only that step
has:

- **`SEC2-10` medium to blocking.** It is the one live functional
  defect in the set; everything else is a residual, a comment or a test
  gap.
- **`CQ2-14` advisory to low**, as the same class as the blocking
  `DOC1`: a statement the code contradicts, introduced by this plan.
- **`SEC1-9` low/info to low-medium**, and **`FUZZ-DRAIN` low to
  low-medium**.

Findings that were one finding under several ids, so they are decided
once: `FUZZ-DRAIN` = `SEC2-11` + `CQ2-11` + `CQ2-12`; `SEC2-14` +
`CQ2-17` are one site, though `SEC2-14`'s half is since declined
(see the master plan); `CQ1-3` + `TR9` are the same
`$min_refusing` floors; `CQ1-8` + `ST7` and `CQ1-9` + `ST8` overlap.

### The three findings that matter

**`SEC2-10` (blocking) -- the web cursor hot spot is unclamped on the
path every cursor takes.** `ryll/src/web/cursor.rs:198` returns early
when `longest <= MAX_CURSOR_SIDE`, carrying `hot_spot_x` straight from
the wire; `place()`'s `.min(dst_side - 1)` at `:232` is reached only
after resampling. `app.js:596` computes `left = ... - cursorHotX`, so a
32x32 shape with a hot spot of 65535 draws the pointer 65,535 px
off-screen while input still lands at the true position: the user sees
no cursor, or one that is not where their clicks go. The RDP
equivalent has no early return and applies `place()` unconditionally.
Phase 4's stated goal was "the cursor geometry the RDP path clamps and
the web path does not"; the clamp landed on the branch almost no
cursor takes, so that goal is unmet on the common path. Verified in
the management session across all four links.

**`DOC1` (blocking) -- a counter preamble its own bullets contradict.**
`docs/troubleshooting.md:926-928` says "A real server leaves all of
them at zero, so a non-zero value means something upstream is malformed
or hostile, not that ryll is misconfigured." Two bullets below it
disagree. `glz_dictionary_cross_refs_abandoned` at `:942-948` names
`--glz-dictionary-cap-mib` -- a ryll option -- as "the benign cause",
contradicting the preamble's own last clause, so an operator is told
not to look at ryll's configuration exactly where ryll's
configuration is the cause. `activate_reports_clamped` at `:937-941`
is the same thing by inference: a window under 5 is raised to 5,
which `docs/channel-diagnostics-audit.md:135-136` notes "an honest
server asking for 2 also meets", so the counter fires on a bound
acting on an honest request -- which the preamble says cannot
happen.

**`SEC1-1` (medium) -- the image-cache cap multiplies by head count.**
`MAX_HEADS` caps displays at 16, but `session.rs:443` hands each the
full `image_cache_cap_bytes` undivided, while `shared_glz_dictionary`
is built once at `:391` and cloned. At the 256 MiB default that is up
to 4 GiB. The `MAX_HEADS` comment says each display costs "a share of
the image-cache and GLZ-dictionary budgets" -- true of GLZ, false of
the image cache -- and this plan added that comment in `695816e1`.
Kept in proportion: before this plan a server could list roughly
32,000 channels, so the plan cut the exposure to sixteen heads. This is
the residue of a large improvement.

### Two findings against this plan's own claims

Both were introduced by phase 5 and are this audit catching its own
author.

- **`CQ2-14`.** `shakenfist-spice-protocol/fuzz/Cargo.toml` claims the
  tree "compiles no C at all" and is "pure Rust". `ring` reaches it
  through `shakenfist-spice-protocol` -> `rustls` -> `rustls-webpki`
  and builds C and assembly via `cc`. The dependency is not new -- it
  was in the lock before phase 5 -- but the false claim is: the
  previous comment was narrow and correct, naming only `mozjpeg` and
  `openh264`. What makes the sentence read as verified is a true
  sub-clause appended to it, that `cargo tree` names neither
  `mozjpeg-sys` nor `openh264-sys2`.
- **`CQ1-7R`.** `warn_once!`'s own doc at
  `shakenfist-spice-protocol/src/logging.rs:237-239` claims "the
  message expression is only evaluated on the first call for each key,
  so `format!` overhead is paid at most once". The macro expands to
  `warn_once_impl($key, &format!($($arg)+))`: the `format!` is eager,
  and `warn_once_impl` takes the registry mutex on every call. A
  reviewer in this audit relied on that doc to call a correct guard
  redundant (`CQ1-7`, withdrawn), which is the clearest evidence the
  doc misleads. The hand-rolled flag at `playback.rs:1288` saves a
  `String` and a lock per unsupported DATA packet, on a per-frame
  server-driven path, and is load-bearing.

### Steps 6f and 6g

Step 6g made three corrections to `PUSH-AUDIT.md`: that
`wave2-mechanical.sh` is run once per merge with the exact range where
a plan landed as several merges, with this plan's numbers as the worked
example; that in wave 1 only the long-line check and the `log_message`
snapshot read at `AUDIT_HEAD` while `pre-commit`, clippy, `cargo test`
and the `println!` grep read the checkout, so wave 1's pass/fail
verdict is about the tree it runs in; and that the combined patch
belongs in the session scratchpad rather than `/tmp`. No shared block
was touched, checked by grepping the diff. As first written the second
correction also put the TODO scan in wave 1, where it does not live --
it is `wave2-mechanical.sh:40-50` -- and this branch corrects that
before it lands.

The disposition of every finding is in the master plan under *Items
deferred from the push audit*. The plan stays `In progress` for the
findings pull request to close, per the back brief.

### Appendix: step 6e's triage table

The table belonging to *Step 6e: triage against `develop` at
`9988c4f0`* above, carried to the end because it is 55 rows long.

| id | Finding | Sev | Status | Current location |
|----|---------|-----|--------|------------------|
| DOC1 | Counter preamble contradicted by its own bullets | blocking | still-present | troubleshooting.md:926-928 vs :937-948 |
| SEC2-10 | Web cursor hot spot unclamped on the unscaled path | blocking (was medium) | still-present | web/cursor.rs:198-204, :247; app.js:596 |
| SEC1-1 | 16 heads each get the full image-cache cap | medium | still-present | session.rs:443, :391, :1330-1333 |
| SEC1-2 | Activate-report floor re-fires per frame via server `mm_time` | low-med | still-present | display.rs:241-246, :1967; main_channel.rs:1132-1135 |
| FUZZ-DRAIN | `try_read` drain and no yield; = SEC2-11 + CQ2-11 + CQ2-12 | low-med (was low) | still-present | fuzz_handler_dispatch.rs:97-104, :124 |
| SEC1-9 / SEC2-12 | GLZ budget bounds one image, not the aggregate | low-med (was low/info) | still-present | glz.rs:21, :385-394, :550-590 |
| SEC1-3 | Webdav write off the channel task grew buffering ~32x | low | still-present | webdav.rs:60-75, :773 |
| SEC1-4 | `update_snapshot()` per hostile message | low | moved (webdav half) | usbredir.rs:415; webdav.rs:869 |
| SEC1-5 | ~10 server-driveable plain `warn!` left in usbredir | low | still-present | usbredir.rs:521,538,561,582,655,666,724,750,975,988 |
| SEC1-6 | `write_buf` appended before the overshoot check | low | still-present | virtual_msc.rs:486-488, :510 |
| SEC2-13 | Notify ~192 KiB x 500 entries; no caller caps the result | low | still-present | text.rs:93-96; notifications.rs:34 |
| SEC2-14 | `guest_text` converts to CRLF before measuring | low | still-present | rdp clipboard.rs:510-511 |
| CQ2-14 | "compiles no C at all" is false; `ring` builds C | low (was advisory) | still-present | fuzz/Cargo.toml:31-35, :44-46 |
| CQ1-7R | `warn_once!` doc falsely claims lazy evaluation | low | still-present | logging.rs:237-239, :247-254 |
| SEC1-7 | `harness` reachable via `--all-features` | info | still-present | renderer Cargo.toml:76; channels/mod.rs:10 |
| SEC1-8 | `cross_refs_abandoned` on wrapping `fetch_add` | info | still-present | glz.rs:225 |
| SEC1-10 | `MAX_HEADS` does not de-duplicate ids (deliberate) | info | still-present | session.rs:1337-1339 |
| SEC2-15 | `--verbose` control is level-based, not content-based | info | still-present | ryll/src/main.rs:1206, :1226, :1237-1245 |
| SEC2-16 | `"`, `=`, `,` survive, so `log_detail` fields are forgeable | info | still-present | common.rs:256-262; logging.rs:266 |
| SEC2-17 | `w * h * 4` overflows on a 32-bit target | info | still-present | web/cursor.rs:191; rdp cursor.rs:143 |
| TR4 | Gate scores `Ok(result.is_ok())`, blind to a soft refusal | advisory | **decided** | properties.rs:370 |
| DEC2 | Webdav backpressure drop unreachable from a sequence | advisory | **decided** | properties.rs; webdav.rs:75 |
| CQ1-7 | `unsupported_mode_warned` redundant | advisory | **withdrawn, invalid** | playback.rs:1288-1296 |
| ST1 | `playback:start:unplayable` covers two checks | advisory | still-present | playback.rs:1144 |
| ST2 | `webdav:mux:client_dropped` for two causes, counted for one | advisory | still-present | webdav.rs:643-660 |
| ST3 | `display:...:clamped` covers three bounds | advisory | still-present | display.rs:2271 |
| ST4 | `rdp-clipboard:guest-text-too-long` hyphenated | advisory | still-present | rdp clipboard.rs:397 |
| ST5 | Key under `usbredir`, message prefix `usb-disk:` | advisory | still-present | virtual_msc.rs:503 vs :283 |
| ST6 | 2 of 9 counters on the control socket, 7 snapshot-only | advisory | still-present | control/protocol.rs:424; snapshots.rs |
| ST7 / CQ1-8 | Uneven counter naming; five field docs 8-17 lines on a u64 | advisory | still-present | snapshots.rs:262, :780, :786, :976, :1055 |
| ST8 / CQ1-9 | Comment proportion: 22/22/21-line blocks, one 98-col line | advisory | still-present | playback.rs; glz.rs:385-394; webdav.rs:89-110, :60-75 |
| CQ1-1 | Refuse/count/warn guard inline ~11 times, no helper | advisory | still-present | 11 sites, 6 files |
| CQ1-2 | `handle_vmc_compressed_data` 66-line near-duplicate | advisory | still-present | usbredir.rs:390, :406; webdav.rs:844, :860 |
| CQ1-3 / TR9 | `$min_refusing` floors are magic numbers; count, not identity | advisory | still-present | properties.rs:439, :509; floors :648-704 |
| CQ1-4 | properties.rs is 1,877 lines | advisory | still-present | properties.rs:1877; baseline:31 |
| CQ1-5 | `harness_handle_message` same 8-line impl in 7 files | advisory | still-present | cursor:907, usbredir:1201, main:2405, display:3678, inputs:1736, webdav:1181, playback:1647 |
| CQ1-6 | inputs rename churned ~8 test sites | advisory | still-present | inputs.rs (`98636b1e`) |
| CQ1-10 | `guest_texts_refused` is RDP policy on `MemoryClipboard` | advisory | still-present | renderer clipboard.rs:86, :139-148 |
| CQ2-10 | Two callers hand-roll lossy-decode plus sanitise | advisory | still-present | common.rs:256-262; proxy.rs:481-482 |
| CQ2-13 | Seven identical arms; ~85-line header with throughput figures | advisory | still-present | fuzz_handler_dispatch.rs:10-76, :141-168 |
| CQ2-15 | Hard-coded counts in comments that say counts shouldn't change | advisory | still-present | Makefile:674; fuzz.yml:65-66, :166 |
| CQ2-16 | Baseline raises where a test-module split was the seam | advisory | still-present | tools/source-size-baseline:16, :31, :32 |
| CQ2-17 | `guest_text` comment misstates the unit (UTF-8 vs UTF-16) | advisory | still-present | rdp clipboard.rs:503 |
| CQ2-18 | RYLL_LOG_TARGETS overstates where ryll sanitises | advisory | still-present | ryll/src/main.rs:1215-1216 |
| CQ2-19 | text.rs appended paragraph; mid-sentence wrap | advisory | still-present | text.rs:41-42, :57-59 |
| CQ2-20 | 22-line doc over `MAX_CURSOR_SIDE`, staleable cross-reference | advisory | still-present | web/cursor.rs:48-69 |
| TR1 | Opus, CHANNELS_LIST, START refusal have no live-server test | advisory | still-present | n/a |
| TR2 | `RECENTLY_CLOSED_IDS` eviction untested | advisory | still-present | webdav.rs:991-992 |
| TR3 | 64 MiB cap tested at 0 and cap+1, never at the cap | advisory | still-present | usbredir.rs:1427; webdav tests |
| TR5 | Twelve `warn_once_keys().contains` against an uncleared set | advisory | still-present | cursor.rs:1053,1102,1130; webdav.rs:2319,2368; display.rs:4812,5081,5352,5364,6274,6291; web/cursor.rs:375 |
| TR6 | Clipboard tests use `set_host_text`, not a guest offer | advisory | still-present | rdp clipboard.rs:857, :877 |
| TR7 | Liveness PING arm is stateless; a sync spin only hangs | advisory | still-present | properties.rs:588-594 |
| TR8 | Rate bound loosens on a slow runner | advisory | still-present | properties.rs:1141-1157 |
| DOC2 | Four restated caps have no constant to point at | advisory | still-present | spice-protocol.md:1028; device-redirection.md:109 |
| DOC3 | Playback range in four places with no pointer | advisory | still-present | spice-protocol.md:964; troubleshooting.md:872; control-socket-protocol.md:929; STYLEGUIDE.md |

Fifty-five rows: the 54 findings plus `CQ1-7R`, which replaced the
withdrawn `CQ1-7`. Of them, 52 are `still-present` or `moved`, two are
`decided` and one is withdrawn. Every row but the withdrawn `CQ1-7` is
disposed of in the master plan under *Items deferred from the push
audit*, the two `decided` ones as phase 5's declinations rather than as
new ones.
