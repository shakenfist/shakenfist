# Flow control, phase 5: the push audit

## Goal

Run `PUSH-AUDIT.md` over the accumulated diff of all four phases of
the flow-control plan, triage what it finds, and bring the plan to
`Complete` or say in writing why it is not there yet.

This is the plan's last phase. It changes no behaviour: its output
is verdicts, a recorded audit range, and a decision on each finding.

## Planning effort

Medium. The audit itself turns on judgment, but planning it does
not: the runbook exists, the range is recorded, and phase 12 of the
X11 desktop plan established the shape. What needed thought here was
the slicing and two gaps the survey turned up, both settled below.

## Scope

In scope:

- the four recorded landings, read as `git diff <merge>^1 <merge>`;
- `PUSH-AUDIT.md` wave 1 and wave 2 in full, against those patches;
- the one landing this plan made in kerbside, which was never
  audited there;
- the eleven success criteria and the management review checklist,
  each given a verdict with evidence;
- the master plan's status, and its row in `docs/plans/index.md`.

Out of scope:

- fixing what the audit finds. Findings land as their own pull
  request against `develop` afterwards, per the runbook. This phase
  decides and records;
- anything that predates the plan. `andris/src/server/updates/stream.rs`
  at 1,681 lines and `andris/src/server/agent.rs` at 2,284 are in the
  ratchet baseline and were not touched by this plan;
- `docs/plans/**`. Measured in step 5a, not audited: the plan files
  are the audit's subject matter, not its target.

## What the survey found

The phase 5 section of the master plan is four sentences, and every
claim in it is correct: `PLAN-TEMPLATE.md` carries the
`plan-push-audit-phase v5` block, `PUSH-AUDIT.md` exists at the
repository root at 689 lines, and the audit is over the accumulated
diff rather than the last phase alone. The `source-file-size` block
inside the runbook is already at v2, so there is no repeat of phase
12's "the runbook is a version behind" step.

Three things were not right.

### The `Merged` column is incomplete, and phase 4 landed in two repositories

Phase 4's row in the Execution table still reads `In progress` with
an empty `Merged` cell, as does its entry in `docs/plans/index.md`.
That is the close-out this phase's first commit makes, and it is
expected.

What is not routine: phase 4 landed in **both** repositories, as
andris `7f30aa7` (#179) and kerbside `ea97a9f` (#830). The shared
block says a phase that landed in another repository records
`<repo> <sha> (#pr)` and **is audited against that repository's
default branch, as part of the pull request that lands it**, with
this phase citing that audit rather than re-running it. No such
audit was run when #830 landed. There is no citation to make, so
this phase runs a scoped one instead; see decision 4.

### The JPEG fringe is fixed, and two repositories still say it is open

The master plan's *Future work* entry for #157 says the fringe "is
never repaired" and that "nothing in this plan addresses it... the
fringe survives every change here untouched"
(`docs/plans/PLAN-flow-control.md`, the `#157` entry under *Future
work*). Issue #157 is CLOSED as completed, and the defect is fixed:
`1ef26c4`, "Choose an encoding one tile at a time.", replaced the
whole-rectangle judgment with a per-tile pass that cuts a rectangle
into photographic and non-photographic parts, with
`andris/src/server/updates/encode.rs` growing 482 lines in the
process. It landed in #167 on 2026-12-12, **four days before phase 4
ran**, so the claim was already false when phase 4 wrote it. The
successor work is #168, which is open and asks what the new
per-tile classifier costs.

Corrected at source in this phase's planning commit, as the skill
requires. The same claim reached kerbside and is **not** corrected
here, because that is a different repository's pull request:
`docs/performance/transcoding-spike.md` on kerbside's `develop`
still says andris "classifies merged rectangles of 64-pixel tiles"
and lists the fringe as "Stays open". Both statements were written
by phase 4. They are recorded as a pre-committed finding of this
audit, to be fixed in the findings pull request against kerbside.

### Four of the plan's own files now sit just under the ratchet

The ratchet's threshold is 1,500 lines
(`tools/source-size-ratchet.py`), and `tools/source-size-baseline`
lists the four files allowed over it. None belongs to this plan. But
the plan added 1,270 lines to `andris/src/server` alone and left:

| File | Lines | Headroom | This plan's change |
|---|---|---|---|
| `andris/src/platform/damage.rs` | 1,491 | 9 | +201 / -6 |
| `andris/src/server/channel.rs` | 1,480 | 20 | +547 / -58 |
| `andris/src/config.rs` | 1,411 | 89 | +31 / -25 |
| `andris/src/server/display.rs` | 1,382 | 118 | +295 / -109 |
| `andris/src/server/stats.rs` | 1,304 | 196 | +129 / -13 |

`damage.rs` is already named in *Future work*. `channel.rs` at 20
lines of headroom, after taking the single largest source change in
the plan, is not named anywhere. Wave 2a is briefed to say for each
whether there is a seam to split along.

## Decisions

1. **This phase gets its own plan file**, rather than being planned
   in the master plan as the Execution table's "This file, below"
   cell promises. Phase 12 of the X11 desktop plan did the same, and
   a step table with patch paths and partition figures in it does
   not belong in a master plan's prose. The table's `Plan` cell is
   repointed at this file in the registration commit.

2. **The audit range is the four merge commits**, each read against
   its first parent: `67e76d5` (#163), `14305a2` (#171), `545ace9`
   (#174), `7f30aa7` (#179). All four have two parents, so the
   simple form applies throughout and there is no empty-tree case.
   Verified: 31 distinct paths, +7,588 / -510.

3. **Six slices, and the partition is a gate.** The judgment agents
   get patch file paths, not revision ranges, because
   `develop...HEAD` on this branch holds only this phase's own
   edits. The slices and their verified figures are in step 5a; if
   they do not sum to the whole, step 5a stops and everything after
   it is wasted.

4. **Kerbside's landing is audited here, documentation-only.** The
   shared block wants it audited in its own pull request and cited;
   that did not happen, and the honest alternatives were to run it
   late or to declare the plan audited with a hole in it. #830 is
   two commits of pure documentation — `docs/performance/dbus-display-spike.md`
   (+141/-46) and `docs/performance/transcoding-spike.md` (+21/-6) —
   so a scoped documentation review is cheap and conclusive. It gets
   wave 2c's brief and nothing else: no wave 1, because kerbside's
   test suite has nothing to say about two markdown pages. The
   phase records that the citation route was missed rather than
   pretending it was followed.

   This is the decision most likely to be argued with. A reviewer
   could reasonably say the rule is the rule, and that the fix is a
   retrospective audit pull request in kerbside rather than a
   borrowed brief in andris's phase. The counter is that the finding
   this audit already knows about — the fringe claims — lives in
   those two pages, so the review has to happen somewhere, and
   splitting it across two repositories' phases would leave neither
   able to say the plan was audited.

5. **Five judgment agents, not six.** Phase 12 split code quality
   across two agents because its server and platform slices were
   13,012 and 12,120 insertions. Here they are 1,270 and 828, so one
   agent reads all three code slices. Security stays its own agent
   at opus, because the plan rewrote the ack and budget accounting on
   the path that every client byte reaches.

6. **A finding that restates an open issue is reported as such.**
   #172 (Prometheus metrics stats.rs promises), #168 (the per-tile
   classifier's cost), #169 (bounding the draws one frame carries),
   #181 (reading-guide omissions) and #184 (`--version` carries no
   sha) are open and touch this plan's files. An agent that
   rediscovers one cites it instead of filing a new one.

7. **Wave 1 runs against the current tree, and a failure there is
   not a finding against this plan.** `develop` is at `5d37a1c`,
   which carries the plan's four landings plus unrelated work
   (#183's consistency fixes among it). Step 5b must say which of
   the two a failure belongs to.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 5a | low | haiku | none | Assemble the audit patches and prove the partition. Nothing here interprets anything. Scratch directory given as a full path. The four landings are the merge commits `67e76d5 14305a2 545ace9 7f30aa7`, each contributing `git diff <m>^1 <m>`; concatenate all four into `whole.patch`. Then build six area patches over the same four landings, each with a `-- <pathspec>` filter: `server.patch` (`andris/src/server`), `platform.patch` (`andris/src/platform`), `core.patch` (`andris/src ':(exclude)andris/src/server' ':(exclude)andris/src/platform'`), `tests.patch` (`andris/tests`), `harness.patch` (`tools '.pre-commit-config.yaml'`), `docs.patch` (`':(glob)*.md' ':(glob)docs/**/*.md' ':(exclude)docs/plans'`). Measure, but do not write, the `docs/plans` slice. **The gate:** the seven slices must partition the whole diff exactly. Print each slice's distinct path count, insertions and deletions from `--numstat`, and check they sum to the whole. Expected: 31 distinct paths, 7,588 insertions, 510 deletions overall; server 4/+1270/-219; platform 4/+789/-48; core 2/+39/-29; tests 6/+722/-123; harness 3/+316/-10; docs 5/+1260/-30; plans 7/+3192/-51. If any number differs, stop and report: the range or a pathspec is broken. |
| 5b | low | sonnet | none | Wave 1 of `PUSH-AUDIT.md`, from the repository root: `pre-commit run --all-files`, then `make lint`, then `make test`, then `make test FEATURES=qemu` (plain `make test` does not compile the qemu platform, and this plan changed `andris/src/platform/qemu/framebuffer.rs` and `listener.rs`). Cargo runs inside Docker via the `Makefile`; never run cargo on the host. These run against the **current tree** at `5d37a1c`, not the audit range, so a failure is a regression on `develop` today rather than a finding against this plan — the report must say which it is, per decision 7. Report each command's exit status and the full output of any failure. Fix nothing. If any command fails, stop and report rather than going on: wave 2 is only worth spending on if wave 1 passes. |
| 5c | low | sonnet | none | Wave 2's mechanical scan plus the *Style conformance -- judgment portion* brief from `PUSH-AUDIT.md`, against `whole.patch` from step 5a rather than a revision range. Mechanical, over added lines only: TODO, FIXME, HACK and XXX; new `#[allow(dead_code)]`; new `unsafe` blocks and new `#[allow(unsafe_code)]`; new `.unwrap()` and `.expect()` outside `#[cfg(test)]`. The crate is `#![deny(unsafe_code)]` with three pre-existing allow sites, none in this plan's slices, so any new one is a finding. Then the style-conformance judgment portion verbatim, with this repository's four invariants: every SPICE message type andris sends is named in ryll's `logging::message_names` (a type ryll does not model is **blocking** — kerbside terminates the session on it); nothing depends on `shakenfist-spice-renderer`; platform concerns sit behind their traits rather than being called from protocol code; and no field silently changed units without a rename or a doc comment. That last one matters most here: phase 2 moved the pacing decision from messages to bytes and phase 4 removed `--display-byte-budget`, so check that no counter, field or doc kept a name that implies messages while holding bytes. Report, do not fix. |
| 5d | high | sonnet for 2a, 2b, 2c, 2c-kerbside; opus for 2d | none | Five judgment agents from `PUSH-AUDIT.md`'s wave 2, run in parallel, each given a **patch file path** from step 5a and the runbook's brief verbatim plus the additions below. All five: the patches are the accumulated diff of phases 1 to 4 as they landed between 2026-12-11 and 2026-12-16; report what the patch shows and do **not** check it against the current tree, which is step 5e's job. **2a** (code quality, `server.patch` + `platform.patch` + `core.patch`): four phases layered onto the same modules, so look for duplication across the ack, budget and heat accounting, and for wire handling that belongs in ryll's `shakenfist-spice-protocol` rather than here. Under the `source-file-size v2` rule read the whole of each file the patch touches, not only the diff: `andris/src/platform/damage.rs` is 1,491 lines with 9 of headroom under the 1,500 ratchet and `andris/src/server/channel.rs` is 1,480 with 20, after this plan added 201 and 547 lines to them; `config.rs` (1,411), `display.rs` (1,382) and `stats.rs` (1,304) follow. Say for each whether the length has a seam to split along. `damage.rs` is already in the master plan's *Future work*; confirm or correct that rather than re-filing it. **2b** (test review, `tests.patch`, with `whole.patch` for context): the question that matters here is whether the pacing and heat behaviour is tested at its decision points rather than only end to end — a budget that refuses a frame, an ack window that fills, a stream that starts from platform-rate changes while frames go at 4 Hz. Phase 4 deleted a 51-line test (`without_a_budget_the_window_is_twenty_and_no_frame_waits_for_bytes`) because it asserted removed behaviour; say whether anything it covered is now untested. Distinguish "untested" from "untestable on CI": the X11 and qemu paths differ there and they are different findings. **2c** (documentation review, `docs.patch` plus `harness.patch` for build and CI facts): `docs/performance/flow-control-baseline.md` is +1,170 lines of the 1,260 in this slice, so most of this brief is that one page. Check that no figure in it contradicts another, that every cell named as run has a result and every cell not run is named as such, and that `docs/running.md` describes the byte budget as it now is — unconditional, with no flag. Grep both this slice and the code slices for "phase <number>" and for `docs/plans` or `PLAN-` citations outside `docs/plans/`, and report each with its line. `docs/plans/**` is deliberately not in your patch. **2c-kerbside** (documentation review, kerbside): clone or read `shakenfist/kerbside` at `origin/develop` read-only; the patch is `git diff ea97a9f^1 ea97a9f`, two files, +162/-52. Apply the same documentation brief. One finding is pre-committed and you are confirming rather than discovering it: `docs/performance/transcoding-spike.md` says andris "classifies merged rectangles of 64-pixel tiles" and lists the JPEG fringe as "Stays open", both false since `1ef26c4` landed in #167 on 2026-12-12 — report its exact lines. Also check whether `docs/performance/dbus-helper-measurements.md`, which phase 4 deliberately left alone, is reachable from the pages #830 edited in a way that misleads: it gives andris's ack window as 20, true only at `440b782`. **2d** (security, opus, high effort, `server.patch` + `platform.patch` + `core.patch`): every byte a client sends is attacker-controlled, and this plan rewrote the accounting on that path. Check the ack and byte-budget arithmetic for overflow and for a client that acknowledges more than it was sent; the drop path for whether a hostile or very slow client can make andris spin, leak descriptors or grow memory without bound, given that `server_drops` exists precisely to bound it; the heat map for unbounded growth from client-driven or platform-driven tile churn; `andris/src/platform/qemu/listener.rs` (+223) and `framebuffer.rs` (+335) for the shared-memory and file-descriptor handling a malicious qemu could exercise; and any new `Arc`, `Mutex` or atomic pattern for deadlock and race. |
| 5e | high | management (planned: opus) | none | Triage, in the management session. Take every finding from 5b, 5c and 5d and classify each against **current `develop`** as `still-present`, `already-fixed` or `moved`. The newest landing is a day old and the only things on `develop` since are #183's consistency fixes and the prune bot, so assume a finding is live unless you can point at what fixed it: `already-fixed` **requires** naming the commit or the current code that resolves it, and a finding you cannot locate stays `still-present` for a human. Give each `still-present` finding its current file and line. Check each against the open issue list before reporting it as new — #15, #58, #159, #160, #168, #169, #172, #181 and #184 are open, and a finding that restates one says so, per decision 6. Output one table: finding, source agent, severity, status, current location, existing issue if any. |
| 5f | low | management (planned: sonnet) | none | Record the derivation in the master plan, in its own commit, subject "Record the push audit's range." Add to the phase 5 section: the four landings as the audit range with their pull request numbers, the fact that all four are merge commits read against their first parent, the six-slice partition with the figures step 5a proved, and that kerbside `ea97a9f` (#830) was audited in this phase rather than in its own pull request, with decision 4's reason. Commits and ranges go in that section, not in the `Status` column, which holds one vocabulary term. Do not restate findings here; they belong to step 5g. |
| 5g | medium | management | none | Management step, not a sub-agent step. Four parts. (i) Review 5e's table, decide fix-or-decline for every finding, and record the outcome in the master plan under a new *Items deferred from the push audit* heading, each declination with its reason in writing. If the audit found nothing, that is one sentence and a real result. (ii) Fill in the master plan's *Bugs fixed during this work* section, which currently says "None yet" and names only the three issues the plan was formed from. #155 and #156 are closed as completed; say what else four phases fixed, and if the answer is nothing beyond those, say that. (iii) Work through the eleven success criteria and the seven-item management review checklist one at a time, recording a verdict with evidence for each. Several are already answered by phase 4's work and should cite it rather than re-prove it. (iv) Set the master plan's status and its `docs/plans/index.md` row: `Complete` only if every criterion is met and every finding is resolved or declined; otherwise `In progress` with the reason named in the plan. Note the rider the plan already carries: a plan whose re-measurement did not turn the verdict is `Complete`, not `Abandoned` — and the verdict did turn, so that rider is not needed. |

Steps run in order. 5a gates everything; 5b gates 5c and 5d; 5c and 5d are
parallel within themselves but both write reports only. 5e needs 5b, 5c and
5d. 5f may run beside 5e. 5g is last.

## Risks and mitigations

- **The partition is wrong and the audit reads the wrong code.**
  Step 5a's figures are pre-computed in this plan and checked by the
  step itself; a mismatch stops the phase. The management session
  re-derives the totals before accepting 5a.
- **Wave 1 fails for reasons that have nothing to do with this
  plan.** Decision 7 makes the step say which it is. The management
  session confirms by checking whether the failing path is in any of
  the six slices.
- **An agent reports a finding that is really an open issue**, and
  the audit inflates. Decision 6 names the nine open issues and step
  5e re-checks every finding against `gh issue list` before it is
  reported as new.
- **The kerbside review finds something that needs a code change in
  kerbside.** Then it is a finding on kerbside and goes in that
  repository's findings pull request, not andris's. The management
  session splits the findings by repository in step 5g and says so.
- **The audit turns up a real defect in the pacing path.** It is
  still not fixed in this phase: findings land as their own pull
  request. The management session's job is to decide severity and,
  if something is serious enough that `develop` should not ship with
  it, to say so to Mikal rather than quietly fixing it here.

## Definition of done

- [ ] Step 5a's seven slices sum to 31 distinct paths, +7,588 and
      -510, and the figures are printed.
- [ ] `pre-commit run --all-files`, `make lint`, `make test` and
      `make test FEATURES=qemu` have each been run and their exit
      status recorded, with any failure attributed either to this
      plan or to `develop`.
- [ ] Every wave 2 brief in `PUSH-AUDIT.md` has been run, or the
      phase says which was not and why.
- [ ] Kerbside `ea97a9f` (#830) has a documentation verdict
      recorded, and the phase says the citation route was missed
      rather than followed.
- [ ] The fringe claims in kerbside's `transcoding-spike.md` are
      reported with their exact lines, as a finding.
- [ ] Every finding has a status in step 5e's table and a
      fix-or-decline decision in the master plan, each declination
      with a written reason.
- [ ] `channel.rs` at 1,480 lines and `damage.rs` at 1,491 each have
      a recorded verdict on whether they want splitting.
- [ ] Each of the eleven success criteria and each of the seven
      management-checklist items carries a verdict with evidence.
- [ ] The master plan's *Bugs fixed during this work* section is no
      longer "None yet", or says explicitly that nothing beyond
      #155 and #156 was fixed.
- [ ] The master plan's status and its `docs/plans/index.md` row
      agree with each other and with the findings.
- [ ] The phase 5 section of the master plan records the audit
      range, so it never has to be derived again.
- [ ] No source line numbers are cited in any document this phase
      writes; functions, constants and file names instead.

## Execution notes

**Run on 2026-12-17, AEDT (UTC+1100).** Back brief answered before any
step ran: decision 4 stands, the phase may push and open its own pull
request, and the findings pull request is in scope for the same
session. The plan was pulled into the release then being prepared with
`release-mode finish` before planning, which cleared the blocker holding it
for the release. That release was not published as 0.2.0 (see #196).

Steps ran in the planned order. 5a gated on the partition and passed
unchanged. 5b's wave 1 passed in full, so 5c and 5d were worth
spending on: `pre-commit run --all-files` 14 hooks, `make lint`
clean for both the default and the qemu feature, `make test` and
`make test FEATURES=qemu` at 18 `test result: ok` lines each and no
failures, 832 tests under the qemu feature. No `timeout` fired.
Nothing was attributed to `develop` rather than to the plan, because
nothing failed.

### Triage (step 5e), in the management session

Every finding below was re-checked against `develop` by the
management session rather than accepted from its agent's report, and
two did not survive that check. `already-fixed` names the commit that
fixed it, as the step required.

**Not sustained.** The mechanical scan reported that the baseline
page cites plan phase numbers, quoting three sentences. None of the
three exists in that file: the scan was reading the whole patch,
which carries the `docs/plans` files the convention exempts. The
underlying finding is real but belongs to the documentation agent,
which scoped it correctly, and it is already fixed; see below. The
same scan reported that the snapshot field's doc comment had been
rewritten to drop "zero where the budget is off". It had not. The
code-quality agent found the surviving copy, and it is a finding.

**Already fixed on `develop`.** The patch added plan phase citations
to `docs/performance/flow-control-baseline.md`, which `AGENTS.md`
forbids outside `docs/plans/`. They were reworded by the consistency
fixes in #182 -- `51444e7`, `bd09a9e` and `2019597` -- which landed
the morning this audit ran. A handful of plan-flavoured phrases
survive there (`this plan`, `this change`, a task-brief artefact and
the `step-4b` scratch paths), and they are folded into the
documentation findings rather than counted again here.

**Findings against the plan, still present.** Severity is this
session's judgement, not an agent's.

| # | Severity | Where | What |
|---|---|---|---|
| P1 | high | `ARCHITECTURE.md`, *The stream path* | Says each frame the display channel sends feeds the heat map, and that a stream needs change in enough recent frames. Phase 3 moved that counting to the rate the platform delivers damage; the frame now supplies only the verdict. The phase edited this file for the byte budget and left standing the one sentence it had just made false -- against a success criterion of its own plan. |
| P2 | high | `docs/reading-guide.md`, the heat map entry | The same send-rate framing, "the recent frames that changed it", and no mention of the platform-reported change set. |
| P3 | medium | `docs/running.md`, *Pacing a slow link* | The new subsection was added inside *Options* ahead of paragraphs that are not about pacing -- signal handling, the desktop going away, options being checked together -- and the exit-code table, all of which now read as part of it. `ARCHITECTURE.md` deep-links to the heading. |
| P4 | medium | `docs/performance/flow-control-baseline.md` | A reader cannot reproduce the figures: the phase 4 invocations use session scratch paths the page itself says were reaped, an undefined guest variable, and a build reference that predates the budget, so following the runbook does not measure current code. Several earlier-phase statements were left standing after a later phase measured against them. |
| P5 | medium | `docs/performance/flow-control-baseline.md` | Phase 4's prose contradicts its own tables: it calls the helper the only one of three displays that draws at all on the slowest heavy cell, where the table gives `streaming-video=all` a figure. Found independently by the andris and kerbside documentation agents. |
| P6 | low | `andris/src/server/stats.rs`, `StatsSnapshot::budget_wait` | "Zero where the budget is off" documents a state phase 4 abolished. The recorder's own doc beside it was rewritten correctly and the snapshot field's was missed. |
| P7 | low | `andris/src/platform/qemu/framebuffer.rs`, `from_source` | Says a whole screen is counted as change by its caller. The caller resizes the hub instead, which clears the queue, so a fresh scanout counts as no change. The listener's comment is right and this one contradicts it. |
| P8 | low | `andris/src/server/display.rs`, `refresh` | `last_frame_bytes` is only assigned on the frame path, and `refresh` sends its draws directly, so the budget's prediction is stale after a large lossless refresh. |
| P9 | low | `andris/src/server/channel.rs`, `AckWindow::ack` | An `ACK` retires a window without checking a window was sent, which is deliberate and documented. What is not intended is the consequence for the evidence: a client that over-acknowledges switches both gates off and makes `server_drops` read zero in precisely the case where the channel is outrunning it. The accounting itself is sound -- saturating throughout, nothing out of range -- so this is about the counter, not memory safety. |
| P10 | low | `andris/tests`, the budget gate | No test names `bytes_fit`, `ack_owed` or `wait_for_ack`; the gate is covered end to end and far from its boundary. "Dropped rather than queued" is asserted by counter only, and the drop test loops over several holds to hedge a metric race its own comment admits. |
| P11 | low | `andris/tests/stream.rs` | A test comment still distinguishes the budget's gate from the message ceiling's "without one", a branch the display channel no longer has. The window parameter of two helpers is now passed the same value by every caller, the deleted test having been its only other user. |
| P12 | low | `docs/development.md` | The pre-commit hook this plan added is not in the page that enumerates them. |

**Not findings.** Three surfaces the agents raised and this session
declined to count. The budget is not a hard bound on the backlog --
up to three messages of any size precede it, so the real bound is the
budget plus three draws -- which is deliberate, is what keeps a frame
larger than the budget sendable, and is already #169. A client can
inflate `window_wait`'s total by withholding acknowledgements and
then sending one; the figure is accurate and the behaviour is
documented. The display channel's gate reads are a snapshot that a
message sent between the read and the wait can stale, which
self-heals because the message re-earns the window.

**Predates the plan, so an issue rather than a finding.** A display
channel parked waiting for an acknowledgement is not reaped: a client
that answers main-channel pings while withholding display
acknowledgements freezes its own display and holds a session slot.
The reaping machinery is outside these slices and the behaviour is
unchanged from before phase 2.

**Findings in kerbside**, which land in that repository's pull
request rather than this one. The JPEG fringe is described as open in
**two** pages, not the one this phase pre-committed: the transcoding
spike says so twice, in its body and its forward list, and the
D-Bus display spike's forward list says it too. `docs/index.md` still
describes the helper as not productised yet, which the verdict
revision contradicts, and the spike's opening still says it argues
from two sources without re-measuring anything. The cost row still
reads "Passes" on October's figures while the verdict heading reads
"on the December re-measurement", and the JPEG warm-up figure is
cited to a page that does not contain it -- it exists only in andris's
plan files.

**`dbus-helper-measurements.md`: phase 4's judgement was wrong.**
Phase 4 left that page alone and recorded, as a definition-of-done
item passing on a stated judgement, that it records a measured
configuration rather than claiming current behaviour. The audit
refutes that. The page states its ack-window claim in the present
tense and as a cause, names the measured commit only in its procedure
while its opening gives the date alone, and is linked from the spike
as one of its two sources -- so a reader arriving from a "go" verdict
reaches what reads as a current finding that the helper loses. The
correction is one sentence and a table cell, and it goes in the
kerbside pull request. Recorded here because the phase that made the
judgement is the phase this audit is auditing.

### What the audit did not cover

Wave 2 read the patches, not the current tree, except where a
documentation claim had to be checked against code. Mutation testing
was not run, so step 5d's claims about which assertions would survive
a deleted clause are by reading. The qemu and X11 platform paths
cannot be exercised on CI as built, which is a lane rather than a
test and is reported as such.

## Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.

Two points need Mikal's answer before step 5d:

1. **Decision 4**, the kerbside review run inside andris's phase
   rather than as a retrospective kerbside pull request. If he
   wants it done the other way, 2c-kerbside comes out of step 5d and
   becomes a kerbside pull request of its own.
2. **Whether this phase may open its pull request**, and whether the
   findings pull request that follows it is in scope for this
   session or a later one.
