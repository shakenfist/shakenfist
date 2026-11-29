# Phase 7: Push audit

Phase 7 of [PLAN-app-split.md](/components/ryll/plans/PLAN-app-split/).

## Goal

Run `PUSH-AUDIT.md` over the accumulated diff of phases 1-6 of
this plan, triage every finding against current `develop`, and
either fix it or decline it in writing. In addition to the
standard waves, check the two things this plan's own section
asks for: that no file under `ryll/src/app/` has become a new
oversize file, and that every `#[expect(clippy::too_many_lines)]`
reason still holds.

This is the last row of the Execution table, so it closes itself
out in its own pull request and records no `Merged` cell (see the
`plan-phase-landing` shared block in the master plan).

## Planning effort

**High.** Not because the steps are hard — most are scripted —
but because the range is the whole judgement. Phases 1-6 landed
across seven weeks with 689 unrelated commits interleaved, so
every mechanical hit arrives as a superset that has to be
filtered against the real patch, and a finding from a six-week-old
diff may already be fixed. Getting the range wrong produces a
clean audit for the wrong reason, which is the single failure this
phase exists to prevent.

## What the survey found

### Phase 5 landed but was never closed out

`e2b1fd3` (#804, *Move panel state into per-panel sub-structs*)
merged on 2026-11-26. The master plan's Execution table still
reads `In progress` with an empty `Merged` cell, and
`docs/plans/index.md` agrees with it — so the two are consistent
and nothing half-finished needs unpicking. The close-out is this
phase's first commit, which is the normal arrangement.

Phase 5's own pull request carried `d1476c0`, which recorded
phase 6's merge commit. So the only cell outstanding is phase 5's.

### Phase 5's definition of done had one real miss

Six of phase 5's scripted criteria pass, checked against the tree
rather than read off the checklist: the 37 fields are gone from
`RyllApp`, nothing outside a panel's module assigns to its
fields, `connection.rs` names no `usb_`/`webdav_` field, nothing
wider than `pub(in crate::app)` escapes the three panel modules,
no function in `app/ui/` takes a `&mut bool` or `&mut Option<`
out-param, and no file under `app/` except `mod.rs` and
`reconnect.rs` exceeds 800 lines. The ten `observe_ui_state`
element names are intact and both panels carry their
`reset_for_session` doc comments.

One fails. `docs/device-redirection.md:253` says the status bar
label and the panel are "both driven by `usb_device_description`".
That field is now `UsbPanel::device_description`
(`ryll/src/app/ui/usb_panel.rs:54`), so the doc names a field that
does not exist — exactly what phase 5's own grep was written to
catch. It is corrected in this phase's close-out commit rather
than carried as an audit finding, because it is a one-word fix in
a commit that is already touching documentation. Decision 4.

### The audit range is exactly derivable, and the shortcut does not apply

All seven phase merge commits are recorded in the Execution
table, and all seven check out: each is a real two-parent merge
commit and an ancestor of `develop`.

| Phase | Merge | Merged | Diffstat |
|-------|-------|--------|----------|
| 1 | `acc7a12` (#483) | 2026-10-10 | 10 files, +1 686 / -288 |
| 2 | `b245380` (#501) | 2026-10-12 | 23 files, +1 884 / -1 543 |
| 3 | `79fc466` (#714) | 2026-11-12 | 11 files, +3 473 / -2 493 |
| 3 | `cdecf94` (#717) | 2026-11-12 | 8 files, +104 / -19 |
| 4 | `ecf54b5` (#726) | 2026-11-14 | 18 files, +3 236 / -2 038 |
| 6 | `debf8b1` (#746) | 2026-11-22 | 26 files, +881 / -29 |
| 5 | `e2b1fd3` (#804) | 2026-11-26 | 15 files, +1 591 / -339 |

Combined, that is **111 file entries, +12 855 / -6 749**, across
**72 distinct files** — a file touched by two phases appears once
per phase in a concatenated patch, which is why the entry count
exceeds the file count.

`PUSH-AUDIT.md` offers a shortcut: where a plan's phases landed
contiguously on one branch, `<first>^1..<last>` is exact and no
filtering is needed. **It does not apply here.** The phases span
2026-10-10 to 2026-11-26 and the outer range
`acc7a12^1..e2b1fd3` contains **689 commits and 425 files,
+70 294 / -75 757** — against the patch's 72 distinct files that
is almost six times the files, and five times the insertions.
Only the recorded `Merged` column will do, and the two scripts'
output must be read as a superset and filtered hit by hit.
Decision 1.

### Phase 6 landed in this repository, not the one that planned it

The Execution table's `Plan` cell for phase 6 reads
"shakenfist/development `PLAN-size-ratchet.md`, phase 3", which
reads as a phase that landed elsewhere — and the
`plan-push-audit-phase` shared block says such a phase is audited
against its own repository and merely cited here.

That is not this case. `debf8b1` is pull request **#746 in
shakenfist/ryll**, and it is an ancestor of ryll's `develop`: the
*plan* lived in the other repository, the *work* landed here. Its
26 files are in scope for this audit like any other phase's.
Decision 2.

### Two findings already in hand

**`reconnect.rs` breaches this plan's own 800-line rule.** It is
881 lines. Phase 4's definition of done requires that no file
under `ryll/src/app/` except `mod.rs` exceed 800, and phase 4
recorded the breach honestly rather than ticking it: the file was
533 lines at phase 3's merge and #718 added 350 lines to it on
`develop` itself, in a file phase 4 never touched. Phase 5's
finding 5 deferred it explicitly to this phase. Worth repeating
that the usual guard does not see it —
`tools/source-size-ratchet.py` has `THRESHOLD = 1500`, so 881 is
invisible to CI and only this plan's criterion notices.

**`docs/plans/index.md` overstates `mod.rs`.** The row says
"now `app/mod.rs`, 1,273 lines". It is 1,209 — phase 5 took 64
lines out of it and did not update the index. Corrected at source
in the registration commit.

### One trap in the tooling, which this survey walked into

Do not grep for `expect(clippy::too_many_lines` on one line. The
attribute is written multi-line:

```rust
#[expect(
    clippy::too_many_lines,
    reason = "..."
)]
```

so a single-line pattern returns **zero matches** and reads as
"the annotations are gone". Grep `too_many_lines` instead, which
finds all thirteen. Step 7f's brief says so, because the check it
performs is the one most likely to be silently inverted by this.

### What was checked and found correct

* The thirteen `#[expect(clippy::too_many_lines)]` annotations
  exist, matching phase 5's count, against
  `too-many-lines-threshold = 200` in `clippy.toml`. Exactly one
  is under `app/`: `RyllApp::new` at `mod.rs:467`. Its `reason`
  was rewritten by phase 5 and no longer contains the phrase
  "naming every field", which phase 5's definition of done
  required.
* No documentation file outside `docs/plans/` refers to the old
  single-file `ryll/src/app.rs`. The 51 references inside
  `docs/plans/` are historical phase prose and are correct as
  history.
* `PUSH-AUDIT.md` exists, and `tools/audit/` carries `wave1.sh`,
  `wave2-mechanical.sh`, `audit-range.sh`, the two range/style
  test scripts and `filter-println-hits.py`. The phase is
  runnable as written; nothing needs building first.
* `develop` is at `74e1682` and matches `origin/develop`.
* No leftover phase-5 branch or worktree.

## Decisions

1. **Audit the combined patch of the seven recorded merge
   commits, not a revision range.** Hand the judgement agents a
   patch file path. The scripts need a range, so give them
   `AUDIT_BASE=acc7a12^1 AUDIT_HEAD=e2b1fd3` and treat every hit
   as a candidate until it is found in the patch. The alternative
   — widening to the outer range — audits 689 commits of mostly
   unrelated work and is how a push audit comes to report
   findings that belong to another plan.

2. **Phase 6's 26 files are in scope.** It landed here as #746.
   Also correct the Execution table's `Plan` cell to say so, so
   the next reader does not skip it as another repository's work.

3. **`reconnect.rs` is a finding to record, not work to do.** It
   is reconnect logic, not panel state; no phase of this plan
   touched it, and the 350 lines that pushed it over came from
   #718. Recording it is the audit's job and fixing it is not —
   it goes into the fix-or-decline table at step 7g and, if it is
   to be fixed, lands as a separate change with its own plan.
   This is the decision most likely to be argued with, and the
   argument against it is real: the plan set an 800-line rule and
   is about to close with a file over it. The answer is that the
   rule was a check on *this plan's own output*, and declining in
   writing with a reason a reader can see is what the shared
   block asks for.

4. **The stale `usb_device_description` reference is fixed in the
   close-out, not audited.** Phase 5's criterion was meant to
   catch it; it did, late. Carrying a one-word doc fix through a
   four-agent audit and a findings pull request would cost more
   than the fix.

5. **Wave 1's build, lint and test steps confirm today's tree,
   not the audit range.** They run against the working tree by
   design. A failure there means `develop` regressed today and is
   not a finding about this plan. The range-scoped style checks
   are different: they read file content at `AUDIT_HEAD`, which
   is 2026-11-26, so their hits need the step 7e currency check.

6. **Findings land as their own pull request against `develop`.**
   This phase's pull request contains the close-out, this plan,
   the corrections at source, and the audit's recorded outcome.
   It does not contain fixes for what the audit finds.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 7a | low | haiku | none | Build the audit patch. Run `for m in acc7a12 b245380 79fc466 cdecf94 ecf54b5 debf8b1 e2b1fd3; do git diff "$m^1" "$m"; done > /tmp/plan-audit.patch`. Verify it with `git apply --numstat <patch>` and **not** `--numstat --summary`: the latter appends 31 `create mode` lines that a naive line count reads as file entries, which is exactly how this plan first recorded 142. It must report 111 file entries totalling +12 855 / -6 749, and the patch must contain `ryll/src/app/ui/usb_panel.rs` (phase 5) and `clippy.toml` (phase 6). Print each merge's diffstat separately so the seven parts are visible. Do not interpret anything; this step only assembles. Report the totals you actually measured, and stop and say so if they differ from the figures above — a mismatch means a merge commit was rewritten and the range needs rechecking before anything else runs. |
| 7b | low | sonnet | none | Run wave 1: `AUDIT_BASE=acc7a12^1 AUDIT_HEAD=e2b1fd3 tools/audit/wave1.sh`. Exit codes are tabulated in `PUSH-AUDIT.md`. Two things before you read the output. First, the build/lint/test steps run against the **current tree**, not the audit range, so a failure means `develop` regressed today — report it as such, not as an audit finding. Second, the range-scoped style checks read file content at `AUDIT_HEAD` (2026-11-26), so a long-line or unguarded-`log_message` hit may have been fixed since; report each, fix none, and mark each as needing the step 7e currency check. Exit 7 means the audit is broken, not the code — escalate rather than treating it as a pass. If wave 1 fails on codes 1-3, stop and report; do not proceed to wave 2. |
| 7c | low | sonnet | none | Run `AUDIT_BASE=acc7a12^1 AUDIT_HEAD=e2b1fd3 tools/audit/wave2-mechanical.sh` and report its output verbatim, then add the style-conformance judgement review from `PUSH-AUDIT.md`'s "Style conformance — judgment portion", run against `/tmp/plan-audit.patch` rather than a range. Critical: the script's range is the 689-commit outer range, so **every hit it reports must be checked against `/tmp/plan-audit.patch` before you report it**, and hits absent from the patch are dropped with a one-line note of how many you dropped. That filtering is the main work of this step. |
| 7d | medium-to-high | sonnet (2a/2b/2c), opus (2d) | none | The four wave 2 judgement agents from `PUSH-AUDIT.md`, run in parallel, each against `/tmp/plan-audit.patch` rather than a revision range: **2a code quality**, **2b test review**, **2c documentation review**, **2d security review** (opus, high effort). Use each brief in `PUSH-AUDIT.md` verbatim, with three additions. (i) The patch spans 2026-10-10 to 2026-11-26; report what the patch shows and do not check it against the current tree — that is step 7e's job and four agents doing it would be four times redundant. (ii) For 2a, the highest-value target is the seam the plan created: eleven files under `ryll/src/app/ui/` and three panel sub-structs, all `pub(in crate::app)`. Look for state that is now reachable two ways, draw-order assumptions moved between files, and the `UsbPanelOutcome` return type replacing two out-params. (iii) For 2c, `docs/device-redirection.md`'s stale `usb_device_description` reference is already known and fixed in this phase's close-out — do not re-report it. |
| 7e | high | opus | none | Triage. Take every surviving finding from 7b, 7c and 7d and classify each against **current `develop`** as `still-present`, `already-fixed` or `moved`, giving the current file and line for anything `still-present`. The patch is up to seven weeks old, so this step decides what the findings pull request actually contains: be conservative, and a finding you cannot locate is `already-fixed` only if you can point at the commit that fixed it, otherwise it stays `still-present` for a human look. Add the two findings already in hand from the survey — `reconnect.rs` at 881 lines, and the `index.md` line count — to the list before triaging. Output one table: finding, source agent, severity, status, current location. |
| 7f | low | sonnet | none | The two extra checks this plan's phase 7 section requires, beyond the standard waves. (i) No file under `ryll/src/app/` has become a new oversize file: run `find ryll/src/app -name '*.rs' ! -name mod.rs -exec wc -l {} + \| awk '$1 > 800 && $2 != "total"'` and confirm `reconnect.rs` (881) is the only hit. Any second hit is a finding. (ii) Every `#[expect(clippy::too_many_lines)]` reason still holds: grep **`too_many_lines`**, not `expect(clippy::too_many_lines` — the attribute is multi-line and the single-line pattern returns zero matches and looks like a clean result. Expect thirteen, against `too-many-lines-threshold = 200`. For each, measure the function's actual length and read its `reason`: a reason that describes a structure the function no longer has is a finding, and so is an annotation on a function now under 200 lines (`#[expect]` fails the build when unfulfilled, so this would already be red — confirm rather than assume). Only one is under `app/`: `RyllApp::new` at `mod.rs:467`. |
| 7g | medium | opus | none | Management step, not a sub-agent step: review the 7e table plus 7f's results, decide fix-or-decline for each finding, and record the outcome in the master plan under a new *Items deferred from the push audit* heading. Every finding is fixed or declined **in writing**, with the reason where it is declined. If the audit found nothing, record that in one sentence — it is a real result, and only then do phase 7's `Status` and the plan's index row both go to `Complete` in this pull request with no `Merged` cell. **Where the audit does raise findings, the `plan-phase-landing` shared block puts it the other way round:** the plan is not complete until each finding is resolved or declined, those land as their own pull request, and that pull request is the carrier for phase 7's `Merged` cell and for the index row. In that case set phase 7's `Status` to `Complete` here, leave its `Merged` cell for the carrier, and leave the plan's index row at `In progress`. |

Steps 7c and 7d may run in parallel once 7b has passed. Steps 7a,
7b and 7f are independent of the judgement work and 7f can run at
any point after 7a.

## Risks and mitigations

1. **The superset range produces findings from other plans.**
   689 commits, and 353 distinct files of unrelated work, sit inside
   `acc7a12^1..e2b1fd3`. Mitigation: steps 7c and 7d work from
   `/tmp/plan-audit.patch`, and 7c's brief makes filtering every
   script hit against that patch the step's main job, with a
   count of what it dropped. The management session checks that
   count is non-zero — a filter that dropped nothing probably did
   not run.

2. **A seven-week-old diff yields findings that are already
   fixed.** Mitigation: step 7e is a dedicated currency pass at
   high effort on opus, and it may only mark something
   `already-fixed` by naming what fixed it.

3. **The `too_many_lines` grep silently inverts.** A single-line
   pattern reports zero annotations, which reads as a clean
   result rather than a broken check — the same failure mode
   `PUSH-AUDIT.md` records for wave 1's style checks, where a
   scan pointed at a moved directory missed 46% of the workspace
   for months. Mitigation: step 7f's brief names the correct
   pattern and the expected count of thirteen, so a zero is a
   failure of the check rather than a finding.

4. **The phase closes the plan with a known rule breach.**
   `reconnect.rs` is over the 800-line limit the plan set itself.
   Mitigation: decision 3 declines it in writing with its cause
   (#718, on `develop`, in a file no phase touched), so the next
   reader finds a reasoned decline rather than an unticked box.
   The management session at 7g owns that call and may overturn
   it.

5. **Wave 1 fails on today's tree and is read as an audit
   finding.** Mitigation: decision 5 and step 7b's brief both say
   which parts of wave 1 measure the tree and which measure the
   range.

## Definition of done

* `/tmp/plan-audit.patch` was built from the seven recorded merge
  commits and measured 111 file entries over 72 distinct files,
  +12 855 / -6 749. The
  measured figures are recorded in the execution notes, whether
  or not they matched.

* Wave 1 was run with `AUDIT_BASE`/`AUDIT_HEAD` set, and its exit
  code is recorded. A non-zero code is recorded with its cause
  and whether the cause was the tree or the range.

* Wave 2 mechanical and all four judgement agents ran against the
  patch file, and step 7c's report states how many script hits it
  dropped as outside the patch.

* Every finding appears exactly once in the 7e triage table with
  a status of `still-present`, `already-fixed` or `moved`, and
  every `still-present` row names a current file and line.

* `find ryll/src/app -name '*.rs' ! -name mod.rs -exec wc -l {} +
  | awk '$1 > 800 && $2 != "total"'` reports `reconnect.rs` and
  nothing else.

* `grep -rc too_many_lines --include='*.rs' .` finds thirteen
  annotations, each with a `reason` that a reviewer has read
  against the function's current length, and the result for each
  is recorded as holds / does not hold.

* The master plan has an *Items deferred from the push audit*
  heading in which every finding is fixed or declined in writing,
  and `reconnect.rs` appears there by name.

* The master plan's Execution table has phase 5 at `Complete`
  with `e2b1fd3 (#804)` in its `Merged` cell, phase 6's `Plan`
  cell says the work landed in this repository as #746, and
  phase 7 is `Complete` with an empty `Merged` cell.

* `docs/plans/index.md`'s row for this plan reads `Complete` and
  states `mod.rs`'s real line count, not 1,273.

* `grep -n 'usb_device_description' docs/device-redirection.md`
  prints nothing.

* `pre-commit run --all-files` is clean.

## Back brief

**Gate before step 7d.** The four judgement agents are the
expensive part of this phase — four agents, one of them opus at
high effort, over a 21 872-line patch. They are also cheap to
propose and expensive to redo, because redoing them means
re-reading the same patch with a corrected brief. So the
management session reviews 7a's measured diffstat and 7c's
dropped-hit count *before* spawning them. If 7a's totals do not
match this plan's figures, or 7c dropped nothing, the range is
wrong and the agents would audit the wrong diff.

**No gate after that.** Steps 7e, 7f and 7g are triage and
recording in the management session, and the fixes they decide on
are a separate pull request with its own review.

**What the operator is asked for.** Nothing in this phase needs a
guest. Unlike phases 4 and 5, this one changes no code — if a
step proposes a code change, it has left its scope and should
stop and say so.

## Execution notes

### 2026-11-29 (UTC) — back brief

Mikal answered both back-brief questions before any step ran.
`reconnect.rs` is to be **declined in writing**, as decision 3
proposed, and this session may push the branch and open the pull
request itself when the definition of done is checked. Nothing in
the phase needed a guest or a live system, as the back brief
predicted.

### Departure: the patch lives in the scratchpad, not `/tmp`

Steps 7a, 7c and 7d name `/tmp/plan-audit.patch`. The patch was
written to this session's scratchpad instead, at
`…/scratchpad/audit/plan-audit.patch`, because that is where this
session is required to keep intermediate files. Nothing else about
those steps changed.

### Step 7a corrected this plan: 142 file entries was wrong

The patch is right and the range is right. The *count* in this
plan was not.

`git diff` over the seven recorded merge commits produces
**111 file entries** across **72 distinct files**, with
**+12 855 / -6 749**. The insertions and deletions are exactly as
planned; only the entry count was wrong, and this plan recorded
142.

The cause is worth recording, because it is a trap of the same
shape as the `too_many_lines` one in the survey. The figure came
from `git apply --numstat --summary`, counted with an `awk`
condition of `NF >= 3`. `--summary` appends a `create mode 100644
<path>` line per added file, and there are 31 of them in this
patch; each has four fields, so each was counted as a file entry.
111 + 31 = 142. Counting `git apply --numstat` alone, with no
`--summary`, gives 111.

Step 7a's sub-agent measured 111, reported the mismatch against
this plan's figure, and stopped without diagnosing it, which is
what its brief asked for and the reason the error was caught
before the judgement agents ran on a wrong premise. The figures
are corrected at source above — in the survey, in decision 1's
step, in risk 1 and in the definition of done — and step 7a's
brief now names the correct command and says why.

One downstream figure moved with it. Risk 1 said 283 files of
unrelated work sit inside the outer range, which was 425 minus
the bad 142. The comparison is only meaningful between distinct
file counts: 425 against 72, so **353** distinct files in that
range are not in the patch.

### 2026-11-29 (UTC) — the audit ran

Steps ran 7a and 7f in parallel, then 7b alone, then 7c, then the gate,
then 7d's four agents in parallel, then 7e and 7g in the management
session. 7b ran alone deliberately: it drives a Docker build, lint and
test cycle, and 7f was reading the same worktree.

| Step | Result |
|------|--------|
| 7a | Patch built. Disproved this plan's own file-entry count; see above. |
| 7b | Wave 1 exit 0. 1 845 tests over 23 targets. Five advisory long lines. |
| 7c | Wave 2 mechanical + style. 204 hits dropped as outside the patch. |
| 7d | 2a 0/2/7, 2b 0/3/3, 2c 0/6/4, 2d 0 high, 0 medium, 1 low, 3 informational. |
| 7f | Both extra checks clean. One finding on a `reason` text. |
| 7e | Triage. Two findings confirmed by two agents each; two agent claims rejected. |
| 7g | Record written to the master plan. |

**The gate before 7d held and passed**, on both its conditions: 7a's
measurement matched the plan once the plan was corrected, and 7c's
filter had demonstrably run. The second condition earned its place —
7c dropped 204 of its hits, and 209 documentation files in the script's
range reduced to the 23 actually in the patch.

**The first condition did not earn its place, and the criterion was
weak.** It compared a sub-agent's measurement against a figure this
plan had produced by the same wrong method, so a genuine range error
and an arithmetic slip in the plan were indistinguishable. What
actually caught the problem was 7a's brief telling its agent to stop
and report a mismatch rather than diagnose it. A better criterion would
name the command as well as the number, which step 7a's brief now does.

#### Two agent claims were rejected on verification

`egui::SidePanel::right` becoming `egui::Panel::right` in
`docs/device-redirection.md` was reported as a possibly-careless rename.
It is correct: four panel modules use `egui::Panel::right` because egui
0.35 unified the panel types, so the edit fixed a stale name.

`docs/design-decisions.md`'s "the mode is checked on every pointer
move" was reported as stale wording that the refactor had made vaguer.
The wording is accurate — `app/ui/surface.rs` passes the cached mode
into the pointer motion helper on each motion event, while
`app/events.rs` only refreshes that cache per frame. The vague pointer
is a finding; the accuracy complaint is not.

Both came from the agent that reported the most findings, which is
worth remembering when reading a long list: ten reported, two did not
survive checking.

#### What the agents declared they had not done

Every one of the five declared a gap, and in two cases the gap was
where the content turned out to be. 7f marked all thirteen `#[expect]`
reasons as holding and then said it had spot-checked rather than traced
them; sent back to trace six, it found the usbredir reason. 7b inferred
a clean result for the unguarded-`log_message` check from the script
printing nothing, without reading the script; that one held up, because
`tools/audit/wave1.sh` exits 7 when the check cannot find its subject,
so exit 0 means it genuinely had no hits. 2a could produce only
patch-file line numbers and said so, so its findings were mapped to
tree locations before being recorded.

The lesson for the next audit is to read the declared-gaps section
first. It is where an agent tells you which parts of its own report it
does not stand behind.
