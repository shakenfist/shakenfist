# Multi-extent VMDK phase 18: push audit

## Status: Complete

## Prompt

```
/next-phase multi-extent-vmdk
```

Phase 17 merged as `428af293` (#1152), which makes the push audit the
only row of the Execution table left. This plan is that phase: it runs
`PUSH-AUDIT.md` over the accumulated diff of phases 1 to 17 and triages
what it finds.

## Planning effort

High. The audit itself is mechanical in its first wave, but the phase
turns on two judgement calls that are not: how to scope an audit of a
cross-repository landing of 12,419 files, and how to partition 66,139
patch lines across judgment agents without reproducing the per-phase
audit the shared block forbids.

## Scope

**In scope.** `PUSH-AUDIT.md` run over the union of what put phases 1
to 17 on `develop`, the instar-testdata landing phase 2 made and the
Execution table does not record, and triage and disposition of every
finding.

The range on the `instar` side is seventeen merge commits, taken from
the master plan's `Merged` column plus phase 17's:

```
34832d47 2e8a3022 64e6fbc6 3aa85cc5 31e8391c 2709e7e7 b675416a
12ec80d5 05455088 05484d88 16abd783 455e2e3f b17bbcd9 3d74551a
d4dab571 81f2c81f 428af293
```

The range on the `instar-testdata` side is `9649f3333f^..cfa419d591`,
read as the two direct commits `9649f3333f` and `cfa419d591` on `main`.

Nothing else on this branch is in scope: the close-out commit and this
plan are bookkeeping.

**Out of scope.**

* Fixing anything the audit finds that is not a defect these phases
  introduced. Findings against pre-existing code are reported and
  filed, not fixed here.
* The 25 open issues cited across this plan's files. The audit may add
  to that list and must check that the ones this plan filed are
  recorded in Future work; it does not work them.
* Repairing `tools/audit/`. The scripts already take an explicit scope
  (see *What the survey found*), which is the repair the previous
  push-audit phase in this repository spent a step on.
* `REVIEWS.md`, per the `plan-phase-landing` shared block.

## What the survey found

Two sub-agents surveyed this phase: a completion check on phase 17 and
a survey of the push-audit premises. Both were read-only; every
correction below was made in the session.

**Phase 17 is genuinely complete.** Its five commits are ancestors of
`develop`, its branch had nothing `develop` lacked, and its definition
of done holds on all but one item. Item 10c asked for at least one
`issues/1125` link in `docs/measure.md` and there is now none: commit
`9f00a3e3` ("Stop map and measure refusals promising a fix") removed it
when #1125 was closed. That is a later fix overtaking a done-criterion,
not a gap, and it is recorded here rather than edited into phase 17's
results table, which records what was true when it ran.

**The seventeen landings are all well formed.** Every recorded sha is a
two-parent merge commit and an ancestor of `develop`, so every row can
be read as `<sha>^1..<sha>` with no reconstruction. There is no
mis-recorded direct landing on the `instar` side, which is the failure
mode the shared block warns about at
`PLAN-multi-extent-vmdk.md:620-660`.

**One cross-repository landing is not recorded.** Phase 2 pushed two
direct commits to `shakenfist/instar-testdata` `main` on 2026-11-18 --
`9649f3333f` ("Add four split-sparse VMDK fixtures") and `cfa419d591`
("Add baselines for the split-sparse fixtures") -- and row 2 of the
Execution table carries only the `instar` merge `2e8a3022`. Phase 2's
own plan said at `PLAN-multi-extent-vmdk-phase-02-fixtures.md:482-487`
that the record "must carry both repositories", and that the same
omission had been "found missing once" by a previous plan. The row is
corrected in this planning commit. Measured: `9649f3333f^..cfa419d591`
is 12,419 files, +138,225/-74: 12,389 added and 30 modified. Of the
added, 29 are hand-made fixtures under `custom/format-coverage/` and
12,360 are generated files under
`expected-outputs/`. `instar-testdata` has no `PUSH-AUDIT.md`, so there
is no audit to cite and this phase must do it.

**The audit instrument is already repaired.** The previous push-audit
phase in this repository, `PLAN-differencing-phase-18-push-audit.md`,
found every diff-scoped check computing from `git diff develop...HEAD`
-- which on a push-audit branch is the branch's own commits and not the
plan's -- and gave the scripts a `--range`/`--commits-file` option plus
a resolved-file-count report and an empty-set refusal. All of that is
in the tree: `tools/audit/` carries `audit-scope.sh`, `wave1.sh`,
`wave2-mechanical.sh`, `scope-patch.sh` and four `test-*.sh`. The
session ran `scope-patch.sh --commits-file` over this phase's list and
it resolved correctly, so no step of this phase repairs tooling.

**The scope is mid-sized and measured.** The seventeen merges resolve
to **130 unique files** and a **66,139-line** patch: 35 Rust files, 23
`docs/` pages outside `docs/plans`, 21 `docs/plans` files, 26 under
`tests/`, 9 under `tools/ci`, 5 under `src/fuzz`, 5 under
`src/operations`, 7 under `src/vmm`, 2 workflows, and single files
including `Makefile`, `README.md`, `ARCHITECTURE.md`,
`.pre-commit-config.yaml` and `.claude/skills/instar-add-test-image`.

**One file in the range no longer exists.** `CHANGELOG.md` was modified
by phases 2 and 3 and has since been deleted, which is why
`scope-patch.sh` reports "1 no longer on disk, so content checks read
130 minus 1". Phase 17's survey found why: the repository keeps no
changelog and a pre-commit hook refuses one. A documentation agent that
does not know this will report a missing changelog entry.

**A VMDK plan touched the VHDX crate.** Phase 6 (`2709e7e7`) added
seven lines to `src/crates/vhdx/src/lib.rs`, which is the only reason
`tools/verify-info-output-parity.sh` comes into wave 1 at all: the gate
is conditional on a vhd/vhdx scope. That gate's oracle skips silently
without `INSTAR_REQUIRE_LIBVHDI`, and wave 1 reports exit 11 when it
cannot run.

**Twenty of twenty-five open issues are absent from Future work.**
`PUSH-AUDIT.md:686-710` requires that every issue a phase filed and
left open appears in the master plan's Future work section. 57 issue
numbers are cited across this plan's files; 25 of them are open; and of
those, only #964, #965, #966, #986, #1026 and #1082 appear in the
master plan's `### Future work` (`PLAN-multi-extent-vmdk.md:1347`).
Several of the absent ones were filed by other plans or by the nightly
fuzzer and are not this plan's to record -- #566, #664, #838, #845,
#963, #996, #1023 among them -- so the finding is a candidate list and
not yet a defect. Separating the two is step 2c's, and the measured
list is in its brief so it starts from arithmetic rather than a grep.

**One instrument disagrees with its own runbook.** `wave1.sh:69` prints
"384KB cap" where `PUSH-AUDIT.md` describes the binary-size gate as a
768KB cap. One of the two is stale. It changes no verdict -- the gate
asserts whatever the Makefile asserts -- but it is the kind of drift
this phase exists to catch.

**Nothing else in the master plan's phase-18 text is wrong.** The
intent is one line, "Per the shared block above", and the block is
`plan-push-audit-phase v5` at `PLAN-multi-extent-vmdk.md:618-715`.
`docs/plans/index.md:54` reads `In progress` and agrees with the
Execution table.

## Decisions

1. **Phase 17's merge is in the audit range, so it is seventeen merges
   and not sixteen.** The table recorded sixteen when this phase was
   planned only because the close-out had not run. Auditing the plan
   minus its last phase would leave the documentation sweep -- the
   phase most likely to have made a claim the code does not support --
   outside the only review that reads the whole plan at once.

2. **The instar-testdata landing is audited here, by provenance and
   census rather than by reading, and the gap is stated.** This is the
   decision most open to argument: 138,225 added lines go unread, and
   an auditor is entitled to say that is not an audit. The argument for
   it is that the 12,360 generated files are not authored content.
   They are `generate-baselines.py` output, one file per
   (fixture, operation, format) triple, and a reviewer reading three of
   them learns everything reading 12,360 would. What is authored is the
   29 fixtures and the two commit messages, and those are read in full.
   So step 2e reads the 29, cross-references them against
   `tests/manifest.json`, censuses the generated set by prefix against
   the fixtures the same commits added, spot-checks three, greps the
   whole landing for the floor's secret and private-hostname patterns,
   and says in writing what it did not read. The precedent here is
   `PLAN-bat-population-phase-13-push-audit.md`, which audited a
   testdata landing itself for the same reason: `instar-testdata` has
   no runbook of its own to cite.

   A reviewer who disagrees should say so at the back brief, because
   the alternative -- treating the generated bulk as unauditable and
   recording the whole landing as out of scope -- is also defensible
   and is cheaper. What is not defensible is the current state, where
   the landing is neither recorded nor audited.

3. **Partition the judgment agents by dimension, not by phase.** At
   66,139 lines no agent reads the patch well, so it must be split, and
   splitting by phase is the obvious wrong cut: the shared block's
   stated reason for auditing the accumulated diff is to catch "what
   the phases did to each other", and seventeen per-phase agents
   reproduce exactly the per-phase audit it forbids. The dimensions map
   onto file areas that barely overlap -- 2a reads `src/` and `tools/`,
   2b reads `tests/` and `src/fuzz/`, 2c reads `docs/`, 2d reads the
   descriptor parser and the host path-derivation paths -- and each
   agent gets both the patch restricted to its paths and the current
   state of those files, because a patch says what changed and the tree
   says what it now means.

4. **Override the runbook's recommended models for 2a, 2b and 2d.**
   `PUSH-AUDIT.md` calibrates 2a at sonnet and medium effort for a
   single pull request's diff. Three dimensions here read a
   seventeen-phase accumulation where the findings worth having are
   structural, so they go to opus at high effort. 2c stays on sonnet at
   high effort because phase 17 swept the documentation two days ago,
   so its cross-page consistency is freshly established and this plan's
   survey has already done 2c's arithmetic. Stated explicitly because a
   sub-agent handed the runbook reads its model table as authoritative
   and the plan's as a suggestion.

5. **2d is briefed on paths, not on parsing.** The attacker-controlled
   bytes in this plan are descriptor text, and the dangerous thing the
   host does with them is derive filesystem paths it opens -- and, in
   `create` and `convert`, creates and truncates. Phase 5 built a
   refusal covering only the extents instar derives, and phase 8 made
   it reusable after finding it was a private function no guest-driven
   path reached. That history is the reason the dimension exists, so
   the brief names it rather than asking for a general parser review.

6. **Findings are triaged in the management session, not by the agent
   that found them.** Each agent reports; step 3 assigns every finding
   blocking, advisory-fix-now, or filed-as-issue. An agent that fixes
   what it finds produces a diff nobody planned, and the judgement
   about which findings matter is this phase's whole value.

7. **No step runs the integration suite.** `make test-ci` and
   `make test-integration` take this host down through sparse-image
   page-cache pressure (#996), so wave 1's coverage stops at
   `make test-rust`, which excludes the `no_main` guest binaries, and
   at `make fuzz-build`. That is a stated coverage gap rather than a
   silent one, and CI covers it on the pull request.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1 | low | sonnet | none | Materialise the audit scope and run both mechanical waves. Write the seventeen merge shas from this plan's *Scope* to `audit-scope.txt` in the scratchpad, one per line, then run `tools/audit/scope-patch.sh --commits-file audit-scope.txt > scope.patch`. **Check before going on: it must report 130 files and the patch must be about 66,139 lines. A materially smaller number means the list was mis-transcribed -- stop and say so rather than auditing a subset.** It will also report "1 no longer on disk"; that is `CHANGELOG.md`, which phases 2 and 3 modified and which the repository has since deleted, so it is expected. Then run `tools/audit/wave1.sh --commits-file audit-scope.txt` and `tools/audit/wave2-mechanical.sh --commits-file audit-scope.txt`, and report both verbatim with their exit codes. Fix nothing. Non-obvious constraints, all of which have bitten this repository: (a) wave 1 runs `pre-commit run --all-files` first, whose clippy hook runs as root and can leave `src/target` owned by root, after which `make test-rust` fails on ownership -- if that happens, point `CARGO_TARGET_DIR` at a directory you own and say in the report that you did; (b) wave 1 runs `make instar` before `make test-rust`, which is the required order on a cold target dir, so do not reorder; (c) `src/crates/vhdx/src/lib.rs` is in scope, so the conditional `tools/verify-info-output-parity.sh` gate will run -- export `INSTAR_REQUIRE_LIBVHDI=1` so a missing oracle fails rather than passing silently, and report exit 11 honestly if the gate cannot run; (d) `make test-rust` excludes the `no_main` guest binaries and `-p qcow2` skips its feature-gated `create` tests, so do not report the run as total coverage; (e) never run `make test-ci` or `make test-integration`. No commit: this step produces a report. |
| 2a | high | opus | none | Wave 2a, code quality, over the 35 Rust files and the `tools/` entries in `scope.patch`. Input: step 1's mechanical report, `scope.patch` restricted to those paths, and the current state of the files -- read both. The question is what seventeen phases did to each other. Front-loaded: the five-descriptor-builder duplication is already filed as #965 and #966, so do not re-file it; check instead whether these phases added a sixth. Phase 6 (`2709e7e7`) added seven lines to `src/crates/vhdx/src/lib.rs` inside a VMDK plan -- establish whether that was intentional and whether it is still reachable. Phase 10 moved a span-plus-metadata rule onto `shared::OutputExtent` after a surviving mutant showed it untested where it sat (#1036): look for the same shape elsewhere, a rule or helper that should have lifted into `src/shared` once a second caller appeared. Phase 13 fixed a guest walking device 0 from offset zero on the strength of a stale comment; look for other comments whose premise phase 3's concatenation invalidated. Triage every TODO, FIXME, `unwrap`, `expect`, `unsafe` and new `#[allow(dead_code)]` the mechanical script flagged, as blocking or advisory, skipping `#[cfg(test)]`. Report with `file:line`. Fix nothing. |
| 2b | high | opus | none | Wave 2b, tests, over the 26 files under `tests/`, the crate test modules in `scope.patch`, and the 5 files under `src/fuzz/`. Phase 16 added two libFuzzer targets (`fuzz_vmdk_extents`, `fuzz_vmdk_split_plan`): confirm each still builds into the `src/fuzz` target list, that `tools/ci/count-fuzz-targets.sh` agrees, and that the nightly `coverage-fuzz.yml` list names both -- that crate is outside the main workspace and drifts silently. Confirm every fixture the instar-testdata commits `9649f3333f` and `cfa419d591` added is still referenced from `tests/manifest.json` and none was orphaned by a later phase. Check whether #1134 ("no fuzz target reaches `plan_vmdk_sparse_extent`") is still true. Two hazards from this repository's history, neither visible in a passing run: a stestr worker killed by an oversized attachment exits 0 having run a fraction of the suite, so classify any suite output with `tools/ci/check-stestr-run.sh` and read the `Ran:` line rather than the exit code; and `make test-container-core` only passes `INSTAR_REQUIRE_LIBVHDI` through from the host, so a missing oracle is a green 0-failed run. Do not run the integration suite -- read the tests, and run at most a named test class if you must. Report; fix nothing. |
| 2c | high | sonnet | none | Wave 2c, documentation, over the 23 `docs/` pages outside `docs/plans`, plus `ARCHITECTURE.md` and `README.md`, plus the plan-file check of `PUSH-AUDIT.md:686-710`. Phase 17 (`428af293`) swept these pages on 2026-12-21, so cross-page consistency is fresh and your job is what it did not do. Three measured facts to start from, so you do not rediscover them: (a) `CHANGELOG.md` is in the audit range but has been deleted and a pre-commit hook refuses one, so a missing changelog entry is not a finding; (b) of the 57 issue numbers cited across this plan's files, 25 are open, and only #964, #965, #966, #986, #1026 and #1082 appear in the master plan's `### Future work` -- your task is to determine which of the other nineteen were *filed by this plan's phases* rather than inherited from another plan or the nightly fuzzer (#566, #664, #838, #845, #963, #996 and #1023 are the obvious inherited ones), and report the subset the runbook requires and the master plan omits; (c) `wave1.sh:69` says "384KB cap" where `PUSH-AUDIT.md` describes 768KB, so say which is stale. Then the four plan-file items in order, each reported separately: every completed phase reads `Complete` with a `Merged` cell, this push-audit row legitimately having none; the master plan's `## Status:` line, which the runbook calls "the part that gets missed"; `docs/plans/index.md` agreeing; and the Future-work issue check above. Respect the `plan-phase-references` rule: `docs/` outside `docs/plans` must cite no phase, step or decision number and no source line number, and a provenance quote of a measured byte layout is correct as history. A negative result is an explicit sentence. Report; fix nothing. |
| 2d | high | opus | none | Wave 2d, security, over the descriptor parse and host path-derivation paths: `parse_descriptor_extents` and `parse_extent_line` in `src/crates/vmdk/src/lib.rs`, the extent path derivation and its refusal in `src/vmm/`, and the output extent table in `src/shared` and `src/core`. The attacker-controlled bytes here are descriptor text, and what the host does with them is derive filesystem paths it opens -- and in `create` and `convert` creates and truncates. Phase 5 built a refusal covering only the extents instar derives, after deciding not to refuse a pre-existing target outright because `create` promises to overwrite the file it was given; phase 8 found that refusal was a private function no guest-driven path reached and made it reusable. So establish, by reading the code and running it rather than by trusting a test name: what happens to an extent line naming an absolute path, a `../` traversal, a symlink, a UNC or URL-shaped name, and an overlong name; whether anything between deriving a path and opening it is TOCTOU-exposed; whether the extent count or any length field can drive an unbounded allocation; and whether the 64-extent table bound or phase 8's sector rounding can overflow. Phase 8 filed and phase 10 closed #1066, the 512-byte ABI length against a 65536-byte default device sector that left a tail sector no write could reach while `extents_are_sound` approved the table -- confirm the gate still cannot approve an unreachable tail. `REPARSE_BUFFER_CAP` is a phase-16 Future-work item with no issue: say whether it bounds what it claims to. Report with a severity per finding. File nothing: per `docs/security-audits.md` a critical or high finding becomes a `security-audit` issue and is not described publicly before there is a fix, so hand severities back and let step 3 file them. |
| 2e | medium | sonnet | none | Wave 2e, the cross-repository landing, over `instar-testdata` `9649f3333f^..cfa419d591` in the clone at `../instar-testdata`. That repository has no `PUSH-AUDIT.md`, so there is no audit to cite and this step is the audit; `PLAN-bat-population-phase-13-push-audit.md` is the precedent for doing it from here. The landing is 12,419 files, +138,225/-74, of which 29 are hand-made fixtures under `custom/format-coverage/` and 12,390 are generated files under `expected-outputs/{measure,qemu-img,map,check}-{json,human}/`. Do all of this and state plainly what you did not read. (1) Read the two commit messages in full. (2) For each of the 29 fixtures: confirm it is a git-LFS pointer and not a real file committed by accident -- `git lfs ls-files` marks a materialised pointer with `-`, and a 131-byte file in a working tree is a pointer, not a truncated image -- and confirm it is registered in instar's `tests/manifest.json` and still referenced by a test. (3) Census the 12,390 generated files by prefix and confirm every one names a fixture these same commits added, with no orphan naming something else. (4) Spot-check three generated files against the fixture they name. (5) Floor item 3: grep the whole landing, generated set included, for secrets, tokens, private hostnames and RFC1918 addresses, and state the greps you ran. The generator is `generate-baselines.py` in `instar-testdata`, which must be run with `--no-commit`; confirm the commits look like its output rather than hand edits. Change nothing in either repository. Report; fix nothing. |
| 3 | high | -- | none | Management session. Triage every finding from 2a-2e into blocking, advisory-fix-now, or filed-as-issue, and record the disposition of each in this plan under an *Audit findings* heading, keeping the evidence rather than a summary -- the three precedent plans' findings sections are the model, including their *Negative results worth recording* and *Coverage this audit did not have* sections. Check each finding against the deciding phase's plan before calling it a defect: a disagreement with a recorded decision is filed, not fixed. File critical and high security findings as `security-audit` issues per `docs/security-audits.md`. Fix the blocking findings, file the rest, and write this plan's `## Status:` and the `docs/plans/index.md` row to `Complete`. Per the `plan-phase-landing` shared block this phase records no `Merged` cell. |

## Gates

* **After step 1, before any of 2a-2e.** The resolved scope must be 130
  files and about 66,139 patch lines. A materially different number
  means the commit list was mis-transcribed and every agent after it
  would audit a subset while reporting clean. Stop at a mismatch.
* **At the back brief, before step 2e.** Decision 2's treatment of the
  12,360 generated files -- census and spot-check rather than read --
  is the one shape worth agreeing before the work, because the
  alternative is cheaper and also defensible, and redoing it after the
  fact means re-running the step.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| The commit list is transcribed wrongly and the audit silently reads a subset | Step 1 checks the materialised patch against 130 files and 66,139 lines before anything reads it, and `audit-scope.sh` refuses an empty explicit scope rather than reporting clean. Both numbers are measured in this plan. |
| An agent reads the runbook's model and effort table as authoritative and under-reads its dimension | Decision 4 states the override and the reason, and each brief carries its own effort and model in the step table, which is what the implementer follows. |
| Wave 1's `make test-rust` passes while the integration suite would not | Decision 7 names the gap rather than hiding it, and step 1's brief says what `make test-rust` excludes. CI runs the full suite on the pull request, and step 3 records the gap in *Coverage this audit did not have*. |
| A suite run loses a worker and reports `Failed: 0` for a fraction of the tests | Step 2b is briefed to classify with `tools/ci/check-stestr-run.sh` and read `Ran:` rather than the exit code. |
| The info-parity gate's libvhdi oracle skips silently, so wave 1 passes a check it did not run | Step 1 exports `INSTAR_REQUIRE_LIBVHDI=1` and is told to report exit 11 honestly. |
| 2a-2e collectively miss a cross-dimension defect, since the partition is by concern | Step 3 reads all five reports together, and the question the partition cannot answer -- whether a documented claim matches the code -- was phase 17's definition of done two days ago, checked against the refusal sites rather than a sibling page. |
| An agent asserts a plausible-but-wrong qemu-img or format capability, which this repository's history says they do | The master plan's standing cite-or-measure rule applies to every such claim, and step 3 re-measures a sample before accepting one. |
| A finding is really a decision a phase recorded | Step 3 checks each finding against the deciding phase's plan. Seventeen phase plans record their decisions and their declines; a disagreement with one is filed, not fixed. |

## Definition of done

Falsifiable, in the order a reviewer can check them:

* `tools/audit/scope-patch.sh --commits-file <file>` over the seventeen
  merges reports 130 files, and the materialised patch is within a few
  hundred lines of 66,139.
* `tools/audit/wave1.sh --commits-file <file>` has been run and its
  exit code and full output are recorded in this plan, including a
  named reason for any non-zero exit.
* `tools/audit/wave2-mechanical.sh --commits-file <file>` has been run
  and every item it flagged has a disposition in *Audit findings*.
* Each of 2a, 2b, 2c, 2d and 2e has a report recorded in this plan,
  and each finding in it carries one of blocking, advisory-fix-now or
  filed-as-issue, with the evidence that decided it.
* Every issue filed by this phase is linked from *Audit findings*, and
  every issue this phase decided not to file has a sentence saying why.
* The Execution table's row 2 records the `instar-testdata` landing as
  well as the `instar` merge, and no row records a non-merge single
  sha.
* Every row of the Execution table except this one reads `Complete`
  with a `Merged` cell; this one reads `Complete` with none.
* `PLAN-multi-extent-vmdk.md`'s `## Status:` line reads `Complete`, and
  `docs/plans/index.md`'s row for the plan agrees.
* Every open issue this plan's phases filed appears in the master
  plan's `### Future work`, or has a sentence saying why it does not
  belong there.
* This plan contains a *Coverage this audit did not have* section
  naming at least the integration suite, the `no_main` guest binaries
  and the 12,360 generated files step 2e did not read.
* `pre-commit run --all-files` exits 0 on the branch.

## Back brief

Before executing any step of this plan, back brief the operator on the
understanding of it. These points need an answer first:

1. **How the instar-testdata landing is audited (decision 2).** Census,
   cross-reference and spot-check the 12,360 generated files, as
   planned, or record the whole landing as out of scope and say so?
   The first is what this plan does and is more work; the second is
   cheaper and also defensible.
2. **Whether the Execution table's row 2 correction belongs in the
   planning commit.** This plan puts it there, because it is a survey
   correction at source rather than an audit finding. The alternative
   is to leave it for step 3 to fix as the audit's own first finding,
   which keeps the planning commit purely additive.
3. **Whether this session may push and open the pull request** once the
   steps are done and verified.

## Audit findings

Run on 2026-12-22 (AEDT) against `develop` at `5089a282`. Step 1 ran
both mechanical waves; steps 2a to 2e ran in parallel as read-only
readers; this section is the management session's triage, and every
finding below was reproduced here before it was recorded.

### Blocking

**F1. A VMDK descriptor over 8192 bytes is silently truncated, so
instar and qemu-img read different disks.** Filed as
[#1158](https://github.com/shakenfist/instar/issues/1158). `src/vmm/src/chain.rs:1390`
does one `file.read` into a `[0u8; MAX_DESCRIPTOR_BYTES]` and never
checks whether the file ended. Reproduced in this session: a 15,257-byte
descriptor whose second extent line begins at offset 15,209 is read by
`instar info` as one 4 KiB extent, while `qemu-img info` reports 12 KiB
over three. `instar convert -O raw` then exits 0 having written 4,096
bytes where `qemu-img convert -O raw` writes 12,288. That is wrong
output with a zero exit code, which is the #822 class.

The 8192-byte cap predates this plan. What the plan changed is the
consequence: before multi-extent support a padded descriptor raised
`NoExtents`, and now it yields a silently partial image. The remedy is
to read to EOF with a cap of N+1 and refuse a descriptor longer than N,
rather than to raise the cap. Filed, and fixed in the follow-up pull
request rather than here, per the shared block.

**F2. `tools/verify-info-output-parity.sh` computes its own comparison
base, so wave 1's parity gate tested nothing on this branch.** Filed as
[#1159](https://github.com/shakenfist/instar/issues/1159). The
script takes `BASE="$(git merge-base origin/develop HEAD)"` at line 74,
which on a push-audit branch resolves to current `develop` — here
`5089a282`, which differs from `HEAD` only in four `docs/plans` files.
Wave 1 duly reported "byte-identical ... for all 222 compared images",
having built and compared two identical trees. The script guards the
degenerate case where the base *equals* `HEAD` and exits 2, but not the
case where the diff reaches no code, which is the one a push-audit
branch produces.

This is the same defect the differencing plan's push audit found and
repaired in `wave1.sh` and `wave2-mechanical.sh`; the repair did not
reach this script, which `wave1.sh` invokes. So this plan's claim that
"the audit instrument is already repaired" is true of the two scripts
it names and false of the gate they call, and the *What the survey
found* section above is corrected accordingly. Filed. Not repaired
here: this plan put tooling repair out of scope, and the honest
consequence is recorded in *Coverage this audit did not have* rather
than papered over.

### Advisory, filed as issues

**F3. `OutputConfig::extent_of` and `locate_virtual` have no caller
outside tests.** Filed as
[#1160](https://github.com/shakenfist/instar/issues/1160). Defined at `src/shared/src/lib.rs:6566` and `:6623`
with `OutputLocation` at `:6428`, built by phase 7. Phases 10 and 11
then wrote their guest writers to walk `output.extents()` directly, and
`src/operations/create/src/main.rs:1502` documents the bypass in so
many words: "`OutputConfig::locate_virtual` is no use here". Confirmed
here — every use outside the definitions is in the test module from
`:9950` on. A `pub` item in a library crate never trips `dead_code`,
which is why nothing flagged about 250 lines and 27 tests guarding a
path nothing takes. Phase 7's decision 1 should be read before any
deletion.

### Advisory, recorded here rather than filed

Recorded rather than filed because each is small, none changes
behaviour, and `retire-plans` files what survives this plan:

* **Comments whose premise a later phase falsified.**
  `src/operations/map/src/main.rs:263-266` and
  `src/crates/vmdk/src/lib.rs:1460-1466` both say a multi-extent source
  "fails init naturally", which `src/vmm/src/main.rs:23979-23990`
  contradicts in its own comment — the guest learned to read one, so
  only the host refusal stands between `map` and a first-extent-only
  answer. `src/operations/info/src/main.rs:366-395` still says one
  sector covers a descriptor's extent lines, which a 26-extent
  descriptor exceeds; the host overrides the figure, so the sum is dead
  in effect. `src/shared/src/lib.rs:9913` says "nothing reads this
  structure yet" where `verify_output_config` now has two callers.
  `tools/mutate-differencing.sh:1-6` still describes a
  differencing-only harness that now carries about 515 lines of VMDK
  split cases.
* **One fit rule in three places.** `metadata_len_bytes + grain_count x
  grain` is hand-computed at `src/crates/vmdk/src/sparse_writer.rs:476`
  and `src/vmm/src/vmdk_convert.rs:187`, with the `run_holds` form at
  `src/operations/create/src/main.rs:1641`. This is the shape of #1036,
  which phase 10 fixed once; a `SparseGeometry` method would hold it.
  The host's "cut, geometry per extent, request" loop and its
  "descriptor last, write_all, sync_all" tail are each written twice,
  in `vmdk_create.rs` and `vmdk_convert.rs`.
* **The default grain and its bound are copied.**
  `vmdk::DEFAULT_GRAIN_SIZE` documents itself as the one home, while
  literals remain at `src/crates/measure/src/lib.rs:478` and `:563` and
  a silent 65536 fallback sits at `src/shared/src/lib.rs:3006`.
* **Extent names are derived twice**, by
  `vmdk::build_split_descriptor` for the descriptor text and by
  `VmdkExtentNaming::suffix` for the files the host opens, tied
  together only by a two-extent example test.
* **Ten copies of the mock `CallTable`.** Phase 6's seven lines in
  `src/crates/vhdx/src/lib.rs` are one of them, inside `mod tests` and
  compiler-forced by the new field, so that change was intentional and
  is not a finding. A shared test mock would stop each ABI addition
  touching ten files.
* **#965 undercounts and #966 has a second site.** #965 says five
  descriptor builders and omits
  `src/crates/resize/src/vmdk.rs:363`, which predates this plan; #966
  names one `debug_assert_eq!(written, needed)` consumer where
  `src/vmm/src/vmdk_create.rs:445` and `:460` are now two. Neither is
  re-filed; both issues want a comment.
* **Measure's 128-byte-per-extent-line allowance**
  (`src/crates/measure/src/lib.rs:835`) under-reports once the output
  stem is about 90 characters longer, which its own comment states.
* **Three `unsafe fn`s without a `# Safety` section** at
  `src/operations/check/src/main.rs:697`, `:743` and `:827`.
* **Documentation.** `docs/create.md:892-894` still presents #1081 as
  pending ("without which nothing in CI can compare this subformat at
  all"); #1081 closed on 2026-12-18 and the pin exists at
  `tests/helpers/qemu_pins.py:218`. `docs/map.md` lists the commands
  that read a descriptor without `dd` or `bench`, which is incomplete
  rather than false. `docs/vmdk/vmdk-format.md:193` scopes a divergence
  to `monolithicSparse` and `streamOptimized` where `docs/create.md:857`
  and #1082 scope it to the former; the latter was not measured.
* **`tools/audit/wave1.sh:69` prints "384KB cap"** where
  `scripts/check-binary-sizes.sh:6-8` enforces 128KB for core and 768KB
  per operation. The label is stale, left from before the 2026-07-06
  budget lift; the gate asserts whatever the script asserts, so no
  verdict moved.
* **Security, below the filing bar.** 2d reported no critical and no
  high. Derived output extents are opened with `create(true)` and no
  `O_EXCL` or `O_NOFOLLOW`, so a planted symlink is followed for
  `monolithicFlat` create and for convert — documented behaviour
  matching qemu-img, with the attacker needing write access to the
  output directory. `convert -O raw a.raw a.raw` zeroes its own input,
  which predates the plan. A 4 KiB extent declaring a 1 TiB span makes
  `convert` spin without a ceiling. `REPARSE_BUFFER_CAP` bounds what it
  claims, but its comment overstates coverage: fixed VHD and VHDX plans
  override `minimum_file_size`, so the oracle is skipped above about
  16 MiB for those.

### Negative results worth recording

* **Every recorded landing is well formed.** All seventeen `Merged`
  shas are two-parent merge commits and ancestors of `develop`, so no
  row needed reconstruction and each is read as `<sha>^1..<sha>`.
* **No secret, token, private hostname or RFC1918 address entered
  either repository.** 2e extracted all 138,225 added lines of the
  testdata landing and ran seven pattern families over them — RFC1918,
  key and token shapes, credential keywords, private host suffixes,
  email addresses, absolute host paths, and base64-like runs — for zero
  hits. The only long base64 runs are the 29 LFS `oid sha256:` lines
  and the only URL is the LFS spec.
* **All 29 testdata fixtures are LFS pointers**, none a real image
  committed by accident, and the four descriptors are registered in
  `tests/manifest.json` with the 25 `-sNNN` extents reached through
  them, which is the convention. No later commit orphaned one, and the
  census of 12,360 generated files found zero naming a fixture the same
  commits did not add.
* **Nothing the plan added runs unattended that does not report.** The
  two workflow changes are a pull-request and merge-queue step set in
  `functional-tests.yml` and two target names added to the existing
  nightly `coverage-fuzz.yml`, which already carries `issues: write`
  and files on failure. No new cron, timer or self-updating script.
* **Nothing in the plan publishes.** No release, image or packaging
  manifest is in the 130 files, so the floor's fail-closed question
  does not arise.
* **No new `#[allow(dead_code)]` survives the work.** Wave 2 flagged
  nine; all nine were added and removed inside the range, and the sites
  left in `src/vmm` are from January 2026.
* **No production `unsafe` was introduced.** All six VMM `unsafe` sites
  wave 2 flagged are inside `#[cfg(test)]` — three `libc::mkfifo` and
  two `read_unaligned` in tests, and one doc-comment false positive.
* **#1066 stays closed.** `extents_are_sound` alone still approves any
  512-multiple run, but three device-aware gates surround it, and a
  2 GiB + 1536 byte image converted to both split subformats read back
  byte-identical under `qemu-img`, so the tail sector is reachable.
* **Descriptor path handling refuses the whole traversal class.**
  Absolute paths outside the image directory, `../` traversal,
  symlinks out, dangling symlinks, symlink loops, `C:\` and UNC names,
  `http://` and `file://`, 5000-character names, embedded NUL and
  embedded newline are each refused, and the refusal message does not
  distinguish "outside the allowlist" from "does not exist", so there
  is no existence oracle.
* **Fuzz registration agrees across all three sources**: 49 target
  files, 49 `[[bin]]` stanzas, and the nightly `TARGETS` array naming
  both of phase 16's additions. `tools/ci/check-fuzz-targets.sh` exits
  0.
* **No documentation page claims `convert` or `measure` refuses the
  split subformats as output targets.** Phase 17 corrected nine such
  statements two days ago and none regressed; the source-side refusal
  that remains is correctly attributed to #1110.
* **No phase, step or decision number and no source line number
  appears in `docs/` outside `docs/plans`.**

### Corrections this audit made to its own plan

The readers falsified four things this plan asserted, and each is
corrected at its source above rather than only noted here:

1. **The generated-file count.** The plan said 12,390 generated files.
   It is 12,389 added files — 29 fixtures and 12,360 generated — plus
   30 modified profile-metadata files, 12,419 in all. Verified here
   with `git diff --name-status`.
2. **The instrument was not fully repaired.** See F2.
3. **`tools/ci/count-fuzz-targets.sh` does not exist**; the script is
   `tools/ci/check-fuzz-targets.sh`, which replaced it in `65d3d3ad`
   and is both a pre-commit hook and a CI step. Step 2b's brief named
   the stale one, which is this session's error and not the agent's.
4. **The libvhdi premise was misapplied.** The plan said the
   info-parity gate's oracle skips silently without
   `INSTAR_REQUIRE_LIBVHDI`. That variable does matter to the VHD and
   VHDX tests, but the parity gate compares two instar builds and has no
   libvhdi oracle at all. Its real defect is F2.

### Coverage this audit did not have

* **Info-output parity across the seventeen merges was not
  established**, because of F2. Wave 1's other steps test the tree as
  it stands and so do cover the accumulation; only the diff-scoped
  parity gate is vacuous here.
* **No integration suite ran.** Decision 7 holds: `make test-ci` and
  `make test-integration` take this host down (#996). Wave 1's
  `make test-rust` excludes the `no_main` guest binaries, and
  `-p qcow2` skips its feature-gated `create` tests. CI covers this on
  the pull request.
* **About 138,000 of the testdata landing's 138,225 added lines were
  never read.** They were checked by census, by metadata shape, by a
  five-minute `generated_at` window consistent with one generator run,
  by per-fixture counts and by the greps above. Three generated files
  were opened and spot-checked against the fixture they name. Decision
  2 chose this deliberately and the gap is the price.
* **The fixtures' own contents were not read.** They are LFS pointers
  and were verified as pointers, not opened.
* **Mutation strength was judged by reading, not by mutating.** No
  mutant was run in this phase.
* **2d did not triage the 186 guest-side `unsafe` hits or the 549 new
  `unwrap`/`expect` hits individually**, nor measure whether qemu-img
  truncates extent names at 511 characters, so no overlong-name
  differential is claimed.
* **`scope.patch` is a concatenation of per-merge diffs, not a net
  diff.** Two readers found this independently: `tests/manifest.json`
  appears twice and the patch still carries a test a later phase
  removed. Every count derived from it is gross rather than net, which
  is why the `allow(dead_code)` and new-test figures needed checking
  against the tree. Worth knowing before the next push audit trusts a
  patch-derived number.

### Deferred work

* #1158's fix, in the follow-up pull request that this phase's merge
  commit will head. #1159 and #1160 are filed and not worked here.
* The advisory items above that no issue covers, which `retire-plans`
  files when this plan retires.
* Phase 16's five Future-work items without issues and phase 15's two
  test-helper parser defects, both carried in since before this phase.
* #936, "Four concatenated-read tests in vmm hang indefinitely instead
  of failing", opened during phase 3 and cited only from
  `docs/testing/differencing.md:463`. Whether a phase filed it could
  not be established, so it is recorded rather than added to Future
  work.

## Execution notes

Run on 2026-12-22 (AEDT), in one session, on `instar-wt-p18`.

* **Back brief answers.** All four as the plan recommended: the
  testdata landing is censused and spot-checked (decision 2); the row 2
  correction stays in the planning commit rather than being re-staged as
  the audit's first finding; a critical or high security finding would
  have come to the operator before anything was filed, and none arose;
  and this session may push and open the pull request.
* **Step order.** Step 1 ran alone, because `wave1.sh` builds and runs
  `pre-commit`, whose formatters rewrite files that a concurrent reader
  would be reading. Steps 2a to 2e then ran in parallel, which a
  push-audit phase can do because every reader is read-only. Step 3 is
  this record.
* **The host was busy.** Another session was running the full
  integration suite at concurrency 8 throughout steps 2a to 2e. Nothing
  in those steps runs a suite, so the only effect was wall-clock.
* **shellcheck.** This host has none on `PATH`, and the
  `workflow-shell-lint` hook fails closed rather than letting
  `actionlint` pass workflows it never checked. Step 1 ran with the
  pinned `shellcheck-py==0.11.0.1` from a scratch venv, per the standing
  note; 0.12 flags SC2337 in two workflows where CI's older build does
  not.
* **The master plan stays `In progress`.** `PUSH-AUDIT.md:699-701`
  wants the master plan's `## Status:` to read `Complete` once the last
  phase lands, and step 2c recommended flipping it here. The
  `plan-push-audit-phase` shared block overrides that where findings
  exist: "the plan is not complete until they are resolved or explicitly
  declined in writing". F1 is a real defect and is neither. So phase
  18's row, this plan's own status and the index tick go to `Complete`,
  while the master plan's status and the index row's status wait for
  the follow-up pull request that fixes F1. The two rules only look
  contradictory; the block is the more specific one.
* **This phase records no `Merged` cell**, per the same block. The
  follow-up pull request records this phase's merge commit.
* **Verification done in the management session, not taken on report.**
  F1 was reproduced here from a crafted 15,257-byte descriptor; F2 by
  resolving the gate's own base and diffing it against `HEAD`; F3 by
  grepping for callers outside the test module; the `allow(dead_code)`
  and binary-cap claims against the tree and
  `scripts/check-binary-sizes.sh`; the testdata counts with
  `git diff --name-status`. Where a reader's claim is recorded above
  without such a check, the *Coverage* section says so.
