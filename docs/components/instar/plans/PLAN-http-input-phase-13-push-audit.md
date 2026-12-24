# Phase 13: the push audit

## Status: Complete

Phase 13 of [PLAN-http-input.md](/components/instar/plans/PLAN-http-input/), the last row of
its Execution table. Read the `plan-push-audit-phase` shared block in
the master plan before anything else: it defines what this phase is for
and why its scope cannot be derived after the fact. Then read
`PUSH-AUDIT.md`, which is the runbook this phase executes, and
`docs/plans/PLAN-bat-population-phase-13-push-audit.md`, which is the
most recent push audit this repository has run and the place its traps
are already written down.

This phase audits the accumulated work of phases 1 to 12 and **changes
no code**. Its steps are readers. The management session writes the
record, which is the commit.

Planning effort: medium. The runbook, the scope tooling and a worked
precedent all exist, so the judgement here is in getting the commit
list right and in being honest about what the audit cannot cover --
not in inventing a method.

Review effort: high, concentrated on the commit list. An audit that
reports nothing is indistinguishable from an audit that ran over
nothing, and the scope is the one part of this plan that a later
reader cannot reconstruct. Review the fifteen shas in the Scope
section before reading anything else here.

## Scope

In: the union of the first-parent diffs of the fifteen merge commits
that put this plan's work on `develop`, which resolves to **127
files** (two of which no longer exist on disk, so content checks read
125).

Out: fixing what the audit finds. Findings land as their own pull
request after this one merges, per the shared block (decision 5, which
carries a gate -- this is the decision most likely to be argued with).
Also out: re-auditing the standing security properties the audit
*verifies* rather than rewrites, and any widening of the sandbox or
the protocol that a finding might suggest.

The commit list, which is the whole of this phase's scope and the one
thing a reader should check first:

```
a8387ffe  phase 1                        #929
49d6b9b9  phase 2                        #935
c43b08f1  phase 3                        #974
ea619ceb  phase 4                        #981
ebad6a89  phase 5                        #1037
4e579ebd  phase 6                        #1073
df33a60a  phase 6 doc follow-up          #1076
6f47a250  phase 7                        #1079
1159aa5a  phase 8                        #1095
57210d82  phase 9 plan                   #1098   (decision 2)
98c5a483  phase 9                        #1112
17ee09e4  phase 10                       #1118
669488f6  phase 11                       #1121
587227ab  phase 11 review follow-up      #1129   (decision 2)
7f9264da  phase 12                       #1131
```

Every one is a two-parent merge commit on `origin/develop`'s
first-parent line, so each is read as `<sha>^1..<sha>` and none needs
the `<first>^..<last>` reading the shared block warns about.

## What the survey found

The master plan's own phase-13 material is sound. Every mention of the
push audit -- at lines 42, 50, 58, 62, 604, 607, 1112, 1470, 1568,
1617, 1641, 1651, 1671, 1673 and 1716 -- agrees that it is phase 13,
despite the phase having been renumbered twice (phase 7's split moved
it from 11 to 12, phase 8's from 12 to 13). The references in the
phase 07 and phase 08 plan files that still say 12 and 13
respectively are narrative of that renumbering at the time it
happened, not errors. That is a real negative result and it is worth
the sentence: the thing most likely to be stale here was not.

What the survey did find:

### The `Merged` record is real, but it was not complete

All twelve recorded cells name commits that exist, are merge commits,
and are first-parent ancestors of `origin/develop`. But two landings
that are plainly this plan's work were outside the table:

- **#1098 (`57210d82`)** is phase 9's *plan*, which landed as its own
  pull request from the `http-input-phase-09-tests` branch before the
  implementation landed from the same branch as #1112. Phase 9 is the
  only phase whose plan did not land inside its implementation's pull
  request, so its cell named one of its two merges. Three files,
  +545/-9, all under `docs/plans`.
- **#1129 (`587227ab`)**, "Never hand on a finished fetch client", is
  the review response orphaned from phase 11's pull request: a
  responder took three items of the bot review on #1121, handed back
  when its configuration denied it `make test-rust`, and #1121 merged
  anyway with every relay event for it logged as unrouted, so no
  session was told. It landed on 2026-12-19 as a follow-up on
  `fix-probe-failed-read`. Five files, +145/-19, and the defect it
  fixes is in this plan's code: `execute_info_operation_on` never
  consulted `device_set.io_error_for(true)` on its success path, so a
  probe that parsed a header but whose read then failed handed the
  operation a store whose fetch client was already finished.

Both are corrected at source: phase 9's cell now names both its
merges, and #1129 is recorded in this phase's own section below,
because it belongs to no phase row. `PLAN-http-input.md:606-611`
already establishes that a cell may name more than one commit, so
phase 9's correction needs no new convention.

Four further merges touch a file in this plan's path set but are not
this plan's work: #1033 (`cd91d7bf`, +3/-1 in
`src/vmm/src/fetch/input.rs`), #1092 (`f4630efe`, +16 in
`tests/helpers/range_server.py`), #1107 (`c5cd3a5b`, +2/-1 in
`docs/crates/fetch-protocol.md`) and #1130 (`1b83a020`, +1/-1 in
`src/fetch/src/remote/link.rs`). They are incidental edits inside
unrelated pull requests -- a refusal sweep, a consistency fix, a doc
restructure and a toolchain bump -- and auditing them would audit
those changes rather than this plan's. They are named here so that the
exclusion is a decision rather than an oversight.

### Adding the two unrecorded landings changes no file count

Resolved over the thirteen recorded shas the scope is 127 files and
66,810 patch lines; over all fifteen it is 127 files and 67,639 lines.
Both of the added merges touch only files the other phases already
touched. That is worth knowing before step 1 runs, because a file
count is the check this phase leans on and here it cannot distinguish
the two lists -- the line count can, and is therefore also recorded in
the definition of done.

### The scope by area

Measured from the resolved patch:

| Area | Files |
|---|---|
| `src/vmm/` | 19 |
| `src/fetch/` | 17 |
| `src/crates/fetch-protocol/` | 8 |
| `src/crates/confine-probe/` | 3 |
| `src/fuzz/` | 4 |
| `src/core/`, `src/shared/`, `src/operations/convert/` | 3 |
| `tests/` | 15 |
| `docs/` outside `docs/plans/` | 24 |
| `docs/plans/` | 15 |
| `.github/` | 3 |
| `tools/` | 6 |
| repository root and build files | 10 |

Gross churn is about +54.8k/-3.4k lines, which is higher than the net
union because later phases rewrote earlier ones. The code to read is
roughly 52 Rust files at about 35k churn lines; the heaviest are
`src/vmm/src/main.rs` (+2736/-718),
`src/crates/fetch-protocol/src/wire.rs` (2471),
`src/fetch/src/remote/tests.rs` (1841) and
`src/crates/fetch-protocol/src/client.rs` (1778).

Guest-side work is almost nil: `src/core/src/virtio.rs`, +35/-21. Every
other line is host-side, so the blast radius is the privileged process,
which is the side `PUSH-AUDIT.md` weights most heavily.

Two files in the scope no longer exist: `CHANGELOG.md` and
`src/vmm/src/fetch.rs`, the latter having become the
`src/vmm/src/fetch/` directory. Content checks therefore read 125
files, which is what the tooling's banner says and what each step must
report.

### `PUSH-AUDIT.md` does not know this plan exists

The runbook is generic. It never mentions `instar-fetch`, the
host/fetcher partition, or a second process at all; its security brief
is written around the KVM sandbox and weights findings by whether they
are host-side or guest-side. For this plan that division is the wrong
one, because the whole plan adds a *third* position -- a confined,
network-facing, non-KVM process -- that the runbook's weighting does
not have a slot for. The phase adds its own blast-radius question
rather than reading a generic 2d as coverage of it (decision 4).

### The standing property exists and asks to be verified

Phase 10 landed "Host/fetcher partition" as item 2 of the Standing
Security Properties ledger in `docs/security-audits.md:245-253`, and
that list's preamble at `:218` says the properties are "verified
during every audit". This is the first audit since it was written, so
verifying it is this phase's job and not optional. Two of the claims
it rests on are, by the phase 10 survey's own account, documented
nowhere a test can reach: that a compromised fetcher degrades to the
attacker controlling the image, and that the privileged process never
parses a response header. The second is checkable by reading; the
first is an argument, and the audit's job is to say whether the
argument still follows from the code.

### Corrected at source

As part of this phase's planning commit:

- `PLAN-http-input.md:1105-1107`, in the phase 8 section, still said
  "The fetcher holds no `open` syscall and a deny-all Landlock
  ruleset, so it cannot write a spool file", and that spooling would
  therefore need "a new sequential-stream mode in the fetcher". Phase
  12 measured both halves false -- `write`, `writev`, `close` and
  `recvmsg` are all in the allowlist, the Landlock ruleset governs
  path-based access and never reaches a descriptor that arrived over a
  socket, so the body drains straight to a descriptor the privileged
  side passes and no sequential mode was needed. The paragraph is
  marked as superseded where it sits rather than rewritten, because it
  is the record of why the split was made.
- The same paragraph cited `client.rs:143` for the `--spool` promise;
  phase 12 found it is `client.rs:176`.
- `docs/plans/index.md:55` said phase 6 merged "with a comment-only
  review follow-up still open as #1076". #1076 merged as `df33a60a`.
- Phase 9's `Merged` cell named `98c5a483` alone; it now names
  `57210d82` as well.

### Landings outside the phase rows

Recorded here rather than in the Execution table, which the shared
block permits so that retrospective archaeology stays out of a table
tracking live status:

| Landing | Merge | Relation to the plan |
|---|---|---|
| #1129 | `587227ab` | Phase 11's orphaned review response, landed 2026-12-19 on `fix-probe-failed-read`. In the audit scope. |
| #1033, #1092, #1107, #1130 | `cd91d7bf`, `f4630efe`, `c5cd3a5b`, `1b83a020` | Incidental one-line edits to this plan's files inside unrelated pull requests. Not in the audit scope; named so the exclusion is deliberate. |

## Decisions

1. **The audit runs with `--commits-file`, never the default scope,
   and every reading step states the resolved count before it reports
   anything.** This is `PUSH-AUDIT.md`'s own instruction at `:46-60`.
   The failure it prevents is not hypothetical: the bat-population
   audit's survey found the default scope resolving to 47 files of
   unrelated work, which reads as a clean audit of this plan while
   being an audit of renovate bumps. Every step must print `audit
   scope: 127 files` and stop if it does not see it.

2. **#1098 and #1129 are in the scope, and the record is corrected to
   say so.** The alternative -- auditing the thirteen recorded shas
   and noting the other two as known gaps -- is cheaper to write and
   worse, because #1129 fixes a real defect in this plan's privileged
   code and an audit of the plan that does not read it is an audit
   with a hole in exactly the place the plan is most exposed. #1098
   adds only plan prose and costs three files; including it keeps the
   rule "every landing of every phase" true without an exception a
   reader has to re-derive.

3. **The shared block's five-item checklist runs as well as the
   runbook, not instead of it.** The block offers the checklist as a
   floor for repositories with no `PUSH-AUDIT.md`, and instar has one.
   But the runbook's two waves answer none of items 2 to 5, and this
   plan's diff is squarely where they bite: it changed
   `.github/workflows/functional-tests.yml`,
   `coverage-fuzz.yml` and `release.yml`, plus
   `tools/ci/check-test-partition.py` and `tools/ci/fuzz-tier.sh` --
   unattended work (item 2) and the publishing path (item 5) -- and it
   deleted `src/vmm/src/fetch.rs` and `CHANGELOG.md` (item 4). Running
   a floor on top of a runbook costs one cheap step and closes the gap
   between them.

4. **A judgement step is added for the host/fetcher partition, because
   the runbook has no slot for it.** `PUSH-AUDIT.md`'s 2d weights
   findings as host-side or guest-side; this plan's entire subject is a
   third process that is neither. The added step verifies standing
   security property 2 against the tree and asks the question the
   runbook cannot: whether the partition the documentation claims is
   still the partition the code implements. It is separated from 2d
   rather than folded into it because the two ask different questions
   -- 2d asks whether the new code is safe, 2e asks whether the
   documented boundary still describes it -- and folding them would let
   a clean 2d be read as coverage of a boundary nobody checked.

5. **Findings are recorded here and fixed in their own pull request.**
   This follows the shared block, which says findings "land as their
   own pull request against the default branch, and the plan is not
   complete until they are resolved or explicitly declined in
   writing". The reason is that an audit-plus-fixes diff stops being
   reviewable as an audit: a reviewer cannot see what the audit found
   separately from what somebody decided to do about it.

   This is the decision most likely to be argued with, and the
   argument against it is the precedent. The bat-population audit
   reversed exactly this decision at its back brief on Mikal's
   instruction, and fixing in place worked there. The cost it accepted
   was a definition-of-done item that had to be replaced mid-phase and
   a traceability rule invented to bound the diff. I am defaulting to
   the shared block because it is the canonical rule and I have no
   instruction here, not because the precedent was wrong -- so this is
   **gate 1 of the back brief**, and reversing it is a sentence from
   Mikal rather than a replan. If it is reversed, decision 5's
   consequences from the bat-population plan apply unchanged: the
   audit steps stay readers, fixes become later commits in this pull
   request, and every changed file outside `docs/plans/` must trace to
   a recorded finding.

6. **The six judgement steps run in parallel.** They are read-only, so
   they cannot collide in the worktree, and none consumes another's
   output. This is the one way a push-audit phase is cheaper than an
   implementation phase.

7. **The integration suite is coverage this audit will not have
   locally, and the plan says so rather than implying otherwise.**
   `wave1.sh` has no integration-test step, and `make test-integration`
   cannot be run on this machine -- it takes the host down through
   sparse-image page-cache pressure (instar#996). The plan's own tests
   are substantially Python integration tests: `tests/test_info_http.py`
   (1255 churn lines), `tests/test_http_spool.py` and
   `tests/helpers/range_server.py` among 15 files under `tests/`. The
   audit relies on CI running them on this branch, and step 3 records
   the CI result as part of the audit record rather than treating a
   green wave 1 as a statement about the integration suite.

## Step plan

Step 1 runs first and alone: the later steps consume its resolved scope
and its mechanical report. Steps 2a to 2f then run together. Step 3 is
the management session.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1 | medium | sonnet | none | Materialise the audit scope and run the mechanical waves. Write the fifteen merge commits from this plan's Scope section, one per line, to `audit-commits.txt` in the session scratch directory (NOT in the worktree, and not under `docs/`). Then run `tools/audit/wave1.sh --commits-file <that file>` and, if and only if wave 1 passes, `tools/audit/wave2-mechanical.sh --commits-file <that file>`. Note `tools/audit/audit-scope.sh` is *sourced* by those scripts, not executed -- do not run it directly, it prints nothing and exits quietly. Each script prints the resolved count: it must read `audit scope: 127 files`, with a note that 2 are no longer on disk so content checks read 125. If the count differs, stop and report rather than continuing, because a different count means the scope is wrong. `wave1.sh` runs `make instar` before `make test-rust`, which is the required order on a cold target directory -- they share one target dir with different container images and the reverse order dies with a glibc error. For test totals read the `Ran:` and `Failed:` lines, never the exit code; better still, classify the run with `tools/ci/check-stestr-run.sh`. Do NOT run `make test-integration` or `make test-ci` under any circumstances: they take this host down (instar#996). Also run `tools/audit/scope-patch.sh --commits-file <that file> > <scratch>/scope.patch` and report its path and line count (expect about 67,639) -- the judgement steps read that patch rather than recomputing it. Save every script's full output to the scratch directory, never piping through `head` or `tail`, and give the paths. Change no file in the worktree. |
| 2a | high | opus | none | Wave 2a, code quality, per `PUSH-AUDIT.md`'s 2a section, over the Rust in the audit scope: 19 files under `src/vmm/`, 17 under `src/fetch/`, 8 under `src/crates/fetch-protocol/`, 3 under `src/crates/confine-probe/`, 4 under `src/fuzz/` and three others (`src/core/src/virtio.rs`, `src/shared/src/lib.rs`, `src/operations/convert/src/main.rs`). Read the scope patch the management session gives you, NOT a `git diff develop...HEAD`, which on this branch covers only the plan file. State the resolved count you saw. The thing to look for across twelve phases is what the phases did to each other rather than what each did alone: a helper duplicated once two phases had both landed, a constant defined twice, an invariant one phase established and a later one quietly weakened. Three specific ones are worth starting from, because the phases themselves recorded them: the 60 s reply deadline is meant to be derivable as a 45 s read budget plus a 10 s connect timeout and asserted against one shared constant rather than a copy (phase 8); phase 11 removed the second open of a remote input so that one open is one HTTP validator pin, and that property is structural rather than tested-for, so check nothing since has reintroduced a second pin; and phase 6's readahead is deliberately synchronous and below the protocol, with no concurrency anywhere, so a stray thread, `clone` or queued second request is a finding. `src/vmm/src/main.rs` carries +2736/-718 and is where to spend the most time. Report findings with file, symbol, severity and evidence; report "nothing" explicitly if that is the answer. Change no file. |
| 2b | high | opus | none | Wave 2b, tests, per `PUSH-AUDIT.md`'s 2b section, over the 15 files under `tests/`, the Rust test modules inside the scope patch (notably `src/fetch/src/remote/tests.rs` at 1841 churn lines, `src/crates/fetch-protocol/src/wire/tests.rs` at 1511, `src/fetch/src/confine/tests.rs` at 1335, `src/fetch/tests/remote_source.rs` at 1032) and the 4 files under `src/fuzz/`. Read the scope patch; state the count you saw. Three fuzz targets are in scope (`fuzz_fetch_protocol.rs`, `fuzz_fetch_url.rs`, `fuzz_fetch_address.rs`): confirm each is registered everywhere it must be -- the `.rs` file, `src/fuzz/Cargo.toml`, `coverage-fuzz.yml`'s target list -- and that `tools/ci/check-fuzz-targets.sh` passes; the tree has 49 targets and three documents state that count. Two specific risks the phases recorded: `src/vmm/src/fetch/address.rs`'s module doc requires a newly denied range to be mirrored in `fuzz_fetch_address.rs`, so check the mirror is real and not merely asserted; and the fork-denial test silently SKIPs on a privileged harness unless `INSTAR_REQUIRE_UNPRIVILEGED` is set, which is the shape of a guard that cannot fail. The plan's central claim is that the confinement denies what it says it denies, so pick the three denial or refusal tests you trust least and say, for each, whether a regression would actually fail it. You may run `cargo`-level Rust tests via `make test-rust`; you must NOT run `make test-integration` or `make test-ci` (instar#996), so state plainly which Python tests you therefore did not run. Note `wave1.sh` has no integration-test step either: anything neither of you runs is unrun. Change no file. |
| 2c | high | sonnet | none | Wave 2c, documentation, per `PUSH-AUDIT.md`'s 2c section, over the 24 `docs/` files outside `docs/plans/` in the audit scope, plus `README.md`, `AGENTS.md` and `ARCHITECTURE.md`. Read the scope patch; state the count you saw. Do not audit the 15 files under `docs/plans/` as documentation -- they are the plan record, and `docs/plans/` is deliberately excluded from the docs-line-references hook. Twelve phases swept these pages repeatedly, so the question is not whether they were updated but whether any fact about remote input is now stated two different ways. The four that moved most and are where to look first: what `--spool` does and where it writes (phase 12 reversed what phases 5 and 8 said about it); the deadline values, which phase 8 changed and made derivable; which operations accept a URL and which refuse one, which phase 7 made per-argument and per-mode and phase 7's own execution then corrected for `bench -w` and `dd`; and whether the fetcher can write a file, which the tree said it could not until phase 12 measured that it can. Also check no file under `docs/` outside `docs/plans/` cites a source line number or a plan phase, step or decision number -- both are pre-commit-enforced, so a hit is a real escape -- and grep with `--exclude-dir=plans` when you check. Change no file. |
| 2d | high | opus | none | Wave 2d, security, per `PUSH-AUDIT.md`'s 2d section, over the privileged-side code in the audit scope. Read the scope patch; state the count you saw. Weighting: the runbook says VMM bugs bypass the KVM sandbox and guest bugs are contained, and for this plan almost everything is host-side -- the guest half is 35 added lines in `src/core/src/virtio.rs` -- so weight by whether a finding sits in the privileged process (`src/vmm/`, and the host half of `src/crates/fetch-protocol/`) or in the confined fetcher (`src/fetch/`), where the partition makes a bug cheap. The shapes that matter here: an unchecked length or offset from a protocol message the privileged client decodes, since the fetcher is treated as hostile and its replies are attacker-influenced; arithmetic that wraps on a `Content-Range` total near `u64::MAX`, which phase 8 already found once reporting a virtual size of 0 B; a cast narrowing u64 to u32 in block or sector arithmetic; unbounded allocation driven by an attacker-supplied length, against phase 6's 32 MiB cache bound; and the spool writer's size, disk-full and temp-file safety from phase 12. Apply the embedded path-traversal shared block to the spool path and to any path built from a URL -- the project note says the value that fits it is a backing path read from an image header, and `https://h/out.img` resolving to the relative path `https:/h/out.img` is the shape phase 7 found. List every new `unsafe` block and say for each whether its invariant is documented and sound. Report findings with severity, file, function and the input that would reach them. File any critical or high finding as a `security-audit` GitHub issue per `docs/security-audits.md`, and tell the management session you did. Change no file. |
| 2e | high | opus | none | Verify the host/fetcher partition against the tree. This step exists because `PUSH-AUDIT.md` is generic and never mentions `instar-fetch` or a second process; do not treat 2d's result as coverage of this. Read standing security property 2, "Host/fetcher partition", at `docs/security-audits.md:245-253`, and the section it links, `docs/security.md#the-hostfetcher-partition`. That ledger's preamble says the properties are verified during every audit, and this is the first audit since the property was written. For each claim the property makes, say whether the code still implements it and cite the file and line: that the host resolves, screens, pins and connects, so the fetcher holds neither `socket` nor `connect`; that the fetcher is started before `/dev/kvm` is opened and so holds no handle to it; that it reaches the host only through a length-checked `SOCK_SEQPACKET` protocol; and that the link-local and RFC1918 deny is a boundary rather than advice. Then the two claims the phase 10 survey recorded as documented but untestable: that a compromised fetcher degrades to the attacker controlling the image, and that the privileged process never parses a response header. The second is checkable by reading -- do that, and name any header field the privileged side touches. The first is an argument, not a test: say whether it still follows from the code as it now stands, given that phase 12 added a drain to a descriptor the privileged side creates and phase 5 has the privileged side resolving and connecting. Note explicitly that the partition is not total and was never claimed to be: the fetcher holds four descriptors across the exec and receives the connected socket afterwards. Change no file. |
| 2f | medium | sonnet | none | The shared block's five-item checklist, which the runbook's two waves do not answer (decision 3). Work from the scope patch and give each item a verdict with its evidence, or a sentence saying why it does not apply. Item 1: every recorded landing takes one of the block's forms -- confirm all fifteen shas in this plan's Scope section have exactly two parents (`git rev-list --parents -n1`) and are ancestors of `origin/develop` (`git merge-base --is-ancestor`), and report any that does not. Item 2: the diff changed `.github/workflows/functional-tests.yml`, `coverage-fuzz.yml` and `release.yml`, plus `tools/ci/check-test-partition.py` and `tools/ci/fuzz-tier.sh` -- for each thing that runs unattended, say where a human sees its failure, or name it as not reporting. Be specific about the coverage-fuzz path, because a gated workflow in this repository has previously reported success while skipping every working step. Item 3: no secret, token, private hostname or IP address entered the repository -- grep the scope patch's added lines, and note that this plan's test rig deliberately contains loopback and RFC1918 literals, so distinguish a test fixture from a leak rather than reporting every match. Item 4: the diff deleted `src/vmm/src/fetch.rs` (now the `src/vmm/src/fetch/` directory) and `CHANGELOG.md`, and renamed things across twelve phases -- grep for remaining consumers of each removed or renamed item across this repository and state the greps you ran, including the packaging manifests, which do not track `src/operations` and have been wrong before. Item 5: the repository publishes packages and a release -- say whether a broken change in this diff fails closed (publishes nothing) or open (publishes something wrong), reading `release.yml` and the packaging manifests. Change no file. |
| 3 | high | — | none | Management session. Check the resolved count in all seven reports before triaging a single finding. Triage every finding into blocking, filed-as-issue, or declined-in-writing; record the disposition of each in this plan under "Audit findings" with its issue number where one was filed; write the "Coverage this audit did not have" section, naming at least the integration suite, the mutation harnesses and whatever 2b reports it could not run; record the CI result for this branch, since that is where the integration suite actually runs; mark the master plan Complete; and commit the record. |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| A step resolves the default scope and audits one plan file, reporting a clean result | Every reading step is briefed to print the resolved count and to stop if it is not 127. Step 1 stops the phase rather than continuing. The management session checks the count in all seven reports before triaging anything. This is the risk the bat-population audit actually hit. |
| An agent runs `audit-scope.sh` directly, gets nothing, and proceeds against an empty set | Every brief states that the file is sourced, not executed, and that running it prints nothing. It is in the briefs because it happened during the previous audit's survey. |
| The file count cannot distinguish the fifteen-commit list from the thirteen-commit one, so a step audits the wrong list and reports the right count | The definition of done pins the patch line count (about 67,639) as well as the file count, and step 1 reports both. The commit list itself is in the plan for a reviewer to check against `audit-commits.txt`. |
| A judgement agent fixes what it finds | Every brief says to change no file. The steps are readers; step 3 writes. A step that returns a diff has its diff discarded and its finding triaged. |
| The audit reports nothing and that is taken as a pass | A negative result is recorded as a negative result, one sentence per step, and "Coverage this audit did not have" is a required section rather than an optional caveat. |
| The integration suite never runs, and a green wave 1 is read as though it had | Decision 7. The briefs for 1 and 2b both forbid running it locally and require saying what was therefore not run; step 3 records the branch's CI result as the evidence instead. |
| 2d returns clean and the partition is never checked, because the runbook has no question about it | Decision 4: 2e exists, runs in parallel, and is briefed against the standing property rather than against the runbook. |
| Findings grow into a fourteenth implementation phase | Decision 5: findings are recorded here and fixed in their own pull request, so this phase's diff stays bounded to the record. If gate 1 reverses that, the bat-population traceability rule applies -- every changed file outside `docs/plans/` must trace to a recorded finding or be reverted. |
| This phase's pull request is ejected from the merge queue by a neighbouring plan rewriting the index row | Known and expected; #1118 was ejected this way. The index rows are one enormous line each, so a close-out and a registration cannot be split by hunk: make the intermediate state, commit, then the full state and commit again. |

## Definition of done

* `audit-commits.txt` holds exactly the fifteen shas in this plan's
  Scope section, and for each, `git rev-list --parents -n1` shows two
  parents and `git merge-base --is-ancestor <sha> origin/develop`
  succeeds.
* Both mechanical scripts printed `audit scope: 127 files
  (--commits-file ...)`, and that count appears in step 1's report
  alongside the note that 2 files are no longer on disk.
* `scope.patch` exists, its line count is within a few lines of 67,639,
  and step 1 reports the path. A patch materially smaller than that is
  the truncation failure `PUSH-AUDIT.md:67-74` describes.
* Wave 1's result is recorded with its test totals read from the `Ran:`
  and `Failed:` lines or from `tools/ci/check-stestr-run.sh`, not from
  an exit code.
* Each of 2a, 2b, 2c, 2d, 2e and 2f produced a report stating the
  resolved file count it saw, and either findings or an explicit
  statement that it found nothing.
* 2f gave a verdict on all five shared-block checklist items, or a
  sentence per item saying why it does not apply.
* 2e gave a per-claim verdict on standing security property 2, with a
  file and line for each claim it confirmed.
* Every finding is recorded under "Audit findings" with a disposition
  of blocking, filed-as-issue, or declined-in-writing. Every one filed
  carries its issue number, and every one declined says why, in this
  plan, where the next reader will find it. A master-plan Future work
  entry alone does not satisfy this: Future work records what is worth
  doing, an issue is what somebody is handed.
* A "Coverage this audit did not have" section exists and names at
  least the Python integration suite, the mutation harnesses, and the
  four incidental landings excluded by decision 2.
* The master plan's phase 12 row reads `Complete` with `7f9264da`, its
  phase 9 row names both `98c5a483` and `57210d82`, and the plan's row
  in `docs/plans/index.md` reads `Complete`.
* `grep -rn "cannot write a spool file" docs/plans/PLAN-http-input.md`
  either returns nothing or returns a line that is marked as
  superseded.
* Phase 13's row leaves its `Merged` cell empty. A phase cannot know
  its own merge commit while it is being written; whoever next touches
  the plan fills it in, which is what happened to the filled cells on
  the other push-audit phases in this repository.
* `pre-commit run --all-files` passes, with any new file `git add`ed
  first -- the hook is blind to untracked files and reports all-Passed
  without them.

## Execution notes

Run on 2026-12-22 (AEDT). The back brief's three gates were answered
before step 1: findings land as their own pull request, per decision 5
and the shared block; #1098 stays in the commit list, so the scope is
fifteen merges; and a critical or high security finding becomes an
urgent follow-up rather than a blocker on this pull request, because
all twelve phases are already on `develop` and there is nothing to
hold back. No gate changed the plan.

Steps ran as planned: step 1 alone, then 2a to 2f in parallel, then
this record. Step 1 resolved the scope to **127 files** and a
**67,639-line** `scope.patch`, matching the plan's two predictions
exactly, which is what distinguishes the fifteen-commit list from the
thirteen-commit one. Wave 1 passed: `make instar`, the binary-size
cap, `make fuzz-build`, mermaid-lint, and `make test-rust` at **3950
passed, 0 failed, 3 ignored** across 85 `test result:` lines. There
were no `Ran:` or `Failed:` lines to read, because those belong to
stestr and wave 1 runs no integration tests -- decision 7's point.

Two departures worth recording. Wave 1 first failed at `pre-commit`
on `workflow-shell-lint`, which reports "shellcheck is not on PATH"
and otherwise passes whatever the workflows contain; the step re-ran
the whole script with the cached pre-commit copy of `shellcheck` on
PATH and it passed. And `tools/audit/wave2-mechanical.sh` reports line
numbers as they were when each commit landed, not as they are now: it
cites `#[allow(dead_code)]` at `src/vmm/src/fetch.rs:354`, a file that
no longer exists, and at `src/vmm/src/main.rs:9730`, which is a struct
field today. Both were checked by the management session, every
reading step was told to resolve symbols by name instead, and the
caveat is recorded here because a reader chasing those numbers lands
on the wrong line.

Two facts in this plan were wrong and are corrected at source above:
the address deny list is `src/vmm/src/fetch/address.rs`, not
`src/fetch/src/remote/address.rs`, and the tree carries **49** fuzz
targets, not 47 -- `tools/ci/check-fuzz-targets.sh` says so and passes.
Both errors came from a progress note this session inherited, which is
a reminder that a carried-forward note ages like any other claim.

## Audit findings

Every finding below was reproduced against the tree by the management
session before being recorded; a reader can check each at the cited
line. Per decision 5 the fixes land as their own pull request, which
records this phase's merge commit.

Five findings went to issues rather than to that pull request, because
each needs a decision before it needs a diff: finding 1 is **#1163**,
finding 3 is **#1164**, finding 6 is **#1165**, finding 8 is **#1166**
and finding 9 is **#1167**. The rest are documentation and comment
corrections and land in the follow-up pull request itself.

### Medium

1. **The I/O thread can exit without recording anything, and the
   guest's wait is now unbounded.** `src/vmm/src/io_thread.rs`'s
   `io_loop` has five exits; only the virtqueue-read error at `:398`
   calls `fatal.record(...)`, which is the single production call in
   the file. The other four -- no devices configured (`:308`),
   `setup_epoll` failure (`:322`), an `epoll_wait` error that `break`s
   (`:354`), and a failed `device.lock()` at `:369` that drops the
   request silently -- print to stderr or nothing. Phase 1 removed the
   guest's 100M-iteration spin budget, which previously turned this
   into a ~1.3 s failure, so the same event is now a hang with no
   diagnostic. `run_guest` never consults `is_finished()`, and the host
   build is not `panic=abort`, so a panic in `process_queue` has the
   same shape. This is the most consequential finding of the audit and
   it is a consequence of the plan's own first phase. Filed as
   **#1163**.

2. **`docs/info.md` documents a limitation the plan fixed.**
   `docs/info.md:366-391` states that a failure part-way through a
   read yields the generic `No info result received from guest` and
   that making the cause reach the default output "is tracked in the
   remote-input plan". It is no longer tracked: `info_without_a_result`
   and `input_read_failure_error` exist (`src/vmm/src/main.rs:1238`
   and `:1266`) and name the read that stopped the operation, which is
   what `docs/remote-input.md` says. The two pages contradict each
   other and the code supports `remote-input.md`. Fixed in the
   follow-up.

3. **`instar info` can print a result despite a failed read, which
   both pages promise it will not.** `run_info` consults
   `device_set.io_error_for(true)` only under `if !saw_info_result`
   (`src/vmm/src/main.rs:17913`), so a run whose parse produced a
   result returns `Ok(())` with the result printed. `docs/info.md:546`
   says "If a read fails while `instar info` parses an image, the
   command fails", and `docs/remote-input.md:303` says it ends the run
   "even when the parse still produced a result". #1129 added the
   refusal to `reclaim_probed_input` (`:1298`) and not to this path,
   so the class was fixed in one place of two. **What the audit could
   not determine** is whether the guest `info` operation can in fact
   send a result after a read failure: it has early `send_error` exits
   for the first input read (`src/operations/info/src/main.rs:140`,
   `:167`) but many later `send_info_result*` sites. If it cannot, the
   documents are true by an invariant neither states; if it can, this
   is a wrong result rather than a wrong sentence. Filed as **#1164**,
   naming that question as the first thing to settle.

### Low

4. **"Started before `/dev/kvm` is opened" does not hold for
   `compare`'s second input.** `resolve_image_input`'s doc comment
   (`src/vmm/src/main.rs:10871`) says the fetcher starts "before
   `/dev/kvm` is opened in every caller". `compare` calls it twice
   (`:19538` and `:19549`), and resolving the first input runs an info
   VM that opens `/dev/kvm` at `:4571`. The boundary still holds, by a
   second mechanism the documentation calls secondary: the handle is a
   local that is dropped, and `kvm-ioctls` opens it `O_CLOEXEC`. So
   the claim is wrong rather than the partition. It is repeated in
   standing security property 2 (`docs/security-audits.md:245-253`),
   `docs/security.md` and `docs/crates/fetch-protocol.md`. Fixed in the
   follow-up, by narrowing the claim to what the code proves.

5. **The descriptor high-water mark is six under `--spool`, not
   five.** A draining fetcher holds 0, 1, 2, 3, the connection and the
   spool file. `docs/crates/fetch-protocol.md:616` ("five either
   way"), `src/vmm/src/fetch/confine.rs:60` and
   `src/vmm/src/fetch/mod.rs:45` all say five. `RLIMIT_NOFILE` is 8,
   so nothing breaks. Fixed in the follow-up.

6. **`tools/test-package-install.sh` never checks `instar-fetch`.**
   `EXPECTED_BINS` is `core.bin` plus one `.bin` per directory under
   `src/operations/` (`:87-90`), and the fetcher is not an operation,
   so a package shipping without it, or with the wrong mode, passes
   the install smoke test. The package *build* would fail on a missing
   asset source, so the exposure is the installed file and its
   permissions. This is a gap the plan created: before phase 2 there
   was no non-operation binary to miss. Filed as **#1165**.

7. **A private address is in plan prose.**
   `docs/plans/PLAN-http-input-phase-05-http.md:1155` records an
   RFC1918 address of the author's own host, captured from an
   `ip -o addr` run while measuring which interfaces the deny list has
   to cover. This is checklist item 3's concern. The address is
   non-routable and among the most common in existence, so the
   severity is low, but the rule has no exception for that. The value
   is deliberately not repeated here. Fixed in the follow-up.

8. **No negative test for `fork`, `exec`, `ptrace` or signal-sending
   calls.** `the_syscall_layer_kills_a_call_on_neither_of_its_lists`
   (`src/crates/confine-probe/tests/denials.rs:244`) samples exactly
   one call, `getpid`. Widening either syscall margin to admit
   `execve`, `clone`, `ptrace` or `sendmsg` fails nothing: the sibling
   test that compares the filter to its own list is self-referential,
   and `EVERY_REACH` covers only socket, socketpair, connect, bind,
   openat and open. The plan's own premise is that the confinement
   denies what it says it denies, so this is the gap that matters
   most among the test findings. Filed as **#1166**.

9. **`create -o data_file=<URL>` is not classified.**
   `src/vmm/src/fetch/scope.rs` classifies `backing_file` only
   (`:249-252`), so other path-shaped option keys bypass
   `check_url_scope`. The operator types these, so it is not an
   attacker boundary, and what `create` then does with the value was
   not traced. Filed as **#1167**.

10. **Nine smaller contradictions and duplications**, eight fixed in
    the follow-up and the ninth deferred to **#1183**, because the four
    copies of the range responder span two crates and sharing them needs
    a new test-support workspace member: the `--chain` refusal is
    "permanent" in
    `docs/remote-input.md:92-97` but "yet" in `docs/info.md:358-363`
    and the code; `docs/remote-input.md:98-103` omits `compare` from
    the differencing-refusal list although it takes the same path
    (`src/vmm/src/main.rs:19538`); `docs/info.md:130` says "Nothing is
    written to disk" without qualifying it for `--spool`;
    `docs/crates/fetch-protocol.md` calls both the 15 s attempt and
    the 45 s read "one request"; `src/vmm/src/fetch/connect.rs:1096`
    asserts against a literal 60 rather than `DEFAULT_REPLY_TIMEOUT`,
    which is the copy-that-keeps-agreeing hazard phase 8 designed
    against; the `ChainDeviceInfo` entry layout is written by hand
    with literal offsets in three places (`main.rs:6020`, `:6085`,
    `:7059`) under a doc comment claiming the offsets come from the
    shared type; four test copies of a hand-rolled HTTP range
    responder; `pid()` is gated `#[allow(dead_code)]` where
    `#[cfg(test)]` is correct (`src/vmm/src/fetch/mod.rs:372`); and
    two different constants are both named `REQUEST_BUFFER` in
    `src/fetch/`.

### Informational, recorded and not filed

11. The fetcher runs with a layer missing on a kernel without Landlock
    or seccomp-kill, and only `--verbose` says so. `docs/security.md`
    already scopes its "cannot" claims to kernels that have the layer,
    but the paragraph arguing that a compromised fetcher degrades to
    image control does not repeat the condition.
12. The two new `unsafe { read_volatile }` sites in
    `src/core/src/virtio.rs:292` and `:332` carry no `// SAFETY:`
    comment. Neither does any other `unsafe` in that file -- the count
    is zero -- and `AGENTS.md` does not require one, so this is the
    file's existing practice rather than something the plan changed.
    `// SAFETY:` appears in 34 of the 74 files that contain `unsafe`.
13. The remote fetcher's descriptor set is still asserted nowhere;
    only the file fetcher's is read back from `/proc`
    (`src/vmm/src/fetch/mod.rs:946-969`). This is already a Future
    work entry, now confirmed by measurement.
14. `coverage-fuzz.yml` prints "skipped for lack of time" to the step
    summary without failing the run, and the plan's three new targets
    are fast-tier. Pre-existing behaviour, not a regression.
15. `::ffff:0:0:0/96` is absent from the v6 deny list; a reconnect
    interleaved with valid reads resets the unanswered count; the
    spool wait can reach about 4.5 h at a 16 GiB cap; and
    `SystemResolver`'s `getaddrinfo` has no timeout.

### Negative results

These are results, not silence. **No critical, high or medium security
finding**, and nothing to file as a `security-audit` issue. Checked and
clean: protocol decode, where every length is bounded against the
negotiated block and `read_at` uses `checked_add`; `Content-Range`
totals near `u64::MAX`, which the privileged side rejects above
`i64::MAX` and rounds with `checked_next_multiple_of`, the hole phase 8
found once and closed; the fetcher's 32 MiB cache bound, whose
arithmetic saturates and which evicts after every fetch; the spool
file's creation under `O_EXCL | O_NOFOLLOW` at mode 0600 with a
process-chosen name; path traversal, where nothing in the spool path
derives from a URL; and address pinning, which resolves once, screens
every answer and refuses the whole name if any answer is denied, so DNS
rebinding is structurally absent rather than defended against. The
`unsafe` inventory was read site by site and every production block has
a documented, sound invariant.

Standing security property 2, the host/fetcher partition, **holds as
written** apart from finding 4. The claim that the privileged process
never parses a response header holds on reading: it touches only
fixed-width protocol fields, `Status` is a closed enum mapped to fixed
sentences, and a redirect's `Location` never reaches the host. The
argument that a compromised fetcher degrades to the attacker
controlling the image still follows, including across phase 12's
drain, because the host reaps the fetcher before it measures the spool
file and then trusts only its own `fstat`, and the fetcher holds no
`lseek`, `pwrite`, `ftruncate` or `fcntl` against an `O_APPEND`
descriptor under `RLIMIT_FSIZE`.

Three of the plan's own properties were checked and are intact: one
open is one HTTP validator pin, with every non-test caller of
`open_info_input` opening once per input; there is no concurrency
anywhere in the fetcher, the protocol or the privileged fetch code,
with `link.rs`'s `Arc<Mutex>` present only because the HTTP client's
traits require `Sync` and documented as such; and the 60 s reply
deadline is derived rather than copied, asserted against the shared
constants in `remote/tests.rs:1609`.

The five shared-block checklist items all pass. The fifteen landings
take the required form; the unattended work reports its own failures
through a `always()`-gated step that exits non-zero on an unreported
crash; no secret, token or high-entropy string entered the repository,
and every IP literal in the diff is a deny-table entry, a boundary
case or a documentation example; nothing consumes the removed
`src/vmm/src/fetch.rs` or `CHANGELOG.md`, with the greps recorded in
the step's output; and the publishing path fails closed, since every
artefact step uses `if-no-files-found: error` or
`fail_on_unmatched_files`, so a break publishes nothing and the worst
case is a signed tag with no release.

## Coverage this audit did not have

* **The Python integration suite was not run, by anyone.** `wave1.sh`
  has no integration step, and `make test-integration` and
  `make test-ci` cannot be run on this host at all -- they take it
  down through sparse-image page-cache pressure (instar#996). Fifteen
  files under `tests/` are in the audit scope and the audit has no
  local evidence for any of them: `test_info_http.py`,
  `test_http_spool.py`, `test_http_faults.py`,
  `test_http_one_object.py`, `test_scope_http.py`,
  `test_remote_progress.py`, `test_remote_redaction.py`,
  `test_info_safe.py`, `test_differencing.py`,
  `test_luks_probe_read_failure.py`, `test_slow_host_read.py`,
  `base.py`, `strace_injection.py`, `helpers/range_server.py` and
  `helpers/confinement.py`. CI on this branch is the only evidence,
  and its result is recorded with this phase's pull request.
* **The mutation harnesses did not run.** `tools/mutate/address-policy.sh`
  and its siblings are manual; pre-commit runs only `--check-patterns`.
  No deterministic test ties the fuzz deny tables to the unit table.
* **The four incidental landings excluded by decision 2** -- #1033,
  #1092, #1107 and #1130 -- were not read. They are one-line edits to
  this plan's files inside unrelated pull requests.
* **`docs/plans/` was not audited as documentation**, by decision. It
  is the plan record.
* **Parts of `src/vmm/src/main.rs`.** It is 32,017 lines; the audit
  read the added functions and the paths tied to the named properties,
  not the whole file. `src/shared/src/lib.rs` and
  `src/vmm/src/chain.rs` were read only within their diffs.
* **`coverage-fuzz.yml`'s live run history** was not pulled; item 2's
  verdict rests on reading its gating conditions, not on a run.
* Whether the guest `info` operation can send a result after a failed
  read, which finding 3 turns on.

## Back brief

Three gates. The first is the one that changes the shape of the phase;
the other two are cheap to answer and expensive to get wrong after the
steps have run.

1. **Decision 5: do findings land in their own pull request, or are
   they fixed here?** The plan defaults to the shared block's answer --
   their own pull request -- and explains why the bat-population
   precedent went the other way on your instruction. Reversing it is a
   sentence, not a replan, but it has to be reversed before step 1
   rather than after step 3, because it changes what the definition of
   done asserts about this phase's diff.
2. **Is #1098 worth including?** It is phase 9's plan, three files of
   plan prose, and including it is the difference between "every
   landing of every phase" and a rule with one explained exception. It
   costs nothing to audit and it is the reason the commit list is
   fifteen rather than fourteen. Say if you would rather the list
   stayed at the code landings.
3. **Does a critical or high security finding block this pull
   request, or go to an issue and a follow-up?** `PUSH-AUDIT.md`'s
   management checklist says critical and high "must be fixed before
   push", which was written for an ordinary pre-push audit where the
   work has not shipped. Here it has: all twelve phases are on
   `develop` already, so there is nothing to hold back, and the honest
   reading is that a critical finding becomes an urgent follow-up
   rather than a blocker on a record-keeping pull request. I have
   written the plan that way. Confirm, because it is the one place the
   runbook's wording and this phase's situation genuinely disagree.

## Out of scope

* Fixing what the audit finds, unless gate 1 reverses decision 5.
* The four incidental landings in decision 2 and the "Landings outside
  the phase rows" table.
* Re-auditing `docs/plans/` as documentation; it is the plan record.
* Any change to the sandbox, the syscall allowlists, the Landlock
  ruleset or the protocol. A finding that argues for one is a finding,
  and it is recorded as such.
* The master plan's existing Future work entries, including the
  `RLIMIT_AS` and `RLIMIT_CPU` bound and the unread remote fetcher
  descriptor set. The close-out commit adds phase 12's deferrals to
  that list; resolving any of them is not this phase.
