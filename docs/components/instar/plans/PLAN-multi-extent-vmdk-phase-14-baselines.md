# Multi-extent VMDK phase 14: baselines across the version matrix

## Status: In progress

## Prompt

Plan the next phase of the multi-extent VMDK plan, which is phase 14:
baselines for every new case across the pinned qemu versions, and the
distro matrix. Phase 13 landed `check` over every extent of a split
descriptor on 2026-12-17 as `b17bbcd9`, so every command the plan
touches now honours both split subformats, and what is left is whether
anything proves that across the versions and distributions instar
claims to match.

## Planning effort

**Medium.** The phase has no shipped behaviour in it and no
correctness standard to choose, which is what made phase 13 high. What
it needs instead is an honest accounting of what is already covered,
because the intent asks for work that three earlier phases largely
did, and a phase that re-does it would cost a week and prove nothing.
The judgement is about what to *stop* claiming is missing.

Review effort: medium.

## Scope

In:

- A guard that re-checks the whole 80-build pin matrix, which nothing
  does today.
- The `monolithicSparse` structure case the pin set lacks (#1081),
  which the master plan gates this phase on.
- A statement, in the docs that own it, of which versions the suite
  re-verifies, which the sweep covers, and what the distro legs run.
- Correcting at source the master plan's claim that qemu-img cannot
  measure VMDK, which is true of VMDK as a *target* and false of VMDK
  as a *source*.

Out, with the reason:

- **Generating baselines for the split subformats.** They exist, for
  all 80 builds. See the survey.
- **#1082**, the `monolithicSparse` flags/redundant-directory
  divergence. #1081 gives it an oracle; the fix changes shipped output
  and is its own change.
- **#1110**, `measure` refusing VMDK descriptor sources. A behaviour
  fix, and the issue already records that qemu-img reads these images.
- **#845**, the 81 fixtures with no measure baselines. Source-side,
  mostly non-VMDK, and owned by `PLAN-bat-population` phase 10.
- **#1051, #1101, #1102, #1103, #1104, #1115, #1116, #927.** Behaviour
  and documentation fixes, filed and left filed.
- **`compare` baselines for the split fixtures.** Decision 4.

## What the survey found

The intent is three sentences and two of them describe work that is
done. The survey verified every claim against the tree and the
management session re-measured the four that decide the phase's size.

### The baselines exist, for all 80 builds

`tests/golden/qemu-create-pins.json` holds 80 versions (6.0.0 to
10.2.0) and 55 cases. Twenty-four are VMDK; twenty are split-relevant
-- fourteen `vmdk-multi-{sparse,flat}-{1M,2G,2049M,4G,5G,21G,5G-existing-extent}`
and six `vmdk-convert-{sparse,flat}-{1G,4G,5G}`. Every one is pinned
in exactly two groups, four versions then seventy-six, which is the
`ddb.toolsVersion` boundary, and
`tests/test_qemu_create_pins.py:129` fails if a case ever grows a
third.

Source-fixture baselines exist too, in `instar-testdata` under
`expected-outputs/`, for `check` (human and json), `map`, `measure`
and `qemu-img` -- at all 80 versions, for `vmdk-split-sparse-2049m`,
`-5g`, `-5g-boundary`, `-33g`, `vmdk-multi-flat` and the 26-extent
`osboxes-vmdk-split-sparse`.

**So "generate baselines for every new case" is already done.** The
phase's first sentence describes finished work.

### The distro matrix already runs these tests

The merge-queue matrix selection is the whole suite less six named VHD
conversion tests (`Makefile:1012`), so `test_check_vmdk_split.py`, the
split create/convert/measure modules and `test_qemu_create_pins.py`
all run on every one of the seven distros -- debian 12 and 13, ubuntu
22.04 and 24.04, fedora, rocky 9 and rocky 10. The nightly
(`Makefile:1056`) runs only the six VHD tests.

`test_host_qemu_img_matches_nearest_pin`
(`tests/test_qemu_create_pins.py:94`) compares each distro's *own*
qemu-img against the nearest pinned build, on every leg. That is the
cross-distro check the intent asks for, and it ships.

RHEL's `qemu-kvm` omits `qed`, `qcow`, `parallels`, `dmg`, `bochs` and
`cloop` (`docs/testing.md:95`). **`vmdk` is not among them**, so this
phase gains no new RHEL concern, and the probe that would catch one
already exists as `skip_unless_qemu_supports` (`tests/base.py:456`),
which that test already calls for `vpc`, `vmdk` and `vhdx`.

**So the intent's second sentence is satisfied too**, other than
saying so in the docs.

### The real gap: nothing re-checks 76 of the 80 versions

Four versions are executed as tests -- 6.0.0, 6.2.0, 8.2.0 and 10.2.0,
chosen as the oldest, the `ddb.toolsVersion` boundary, one between and
the newest (`tests/test_qemu_create_pins.py:76-92`). The other
seventy-six exist in the pin only because a sweep once wrote them.

`tools/sweep-qemu-create.py --check` is the tool that would re-verify
them, and **it is invoked by nothing**: not by any workflow under
`.github/workflows/`, not by `tools/ci/`, not by the `Makefile`.
`docs/testing/qemu-versions.md:444` presents it as a way to replay one
suspected boundary by hand.

The management session ran it over the whole matrix. It passes, and it
costs **62.9 seconds** at `--jobs 4` (see Measurements). That is the
finding the phase turns on: the check nobody runs is a minute, so the
reason it is not wired up cannot be cost.

### The one pin case genuinely missing: #1081

`monolithicSparse` has no structure case, so nothing compares instar's
single-extent header, directory placement or overhead with qemu's. The
master plan gates this phase on it explicitly at
`PLAN-multi-extent-vmdk.md:1570` ("Phase 14 inherits the gap until
then"), and the issue says the same from the other side.

It is cheaper than it reads. Every field #1081 asks for -- `flags`,
`rgd_offset_sectors`, `gd_offset_sectors`, `overhead_sectors`, the
file length -- is already parsed and already serialised by
`tests/helpers/vmdk_structure.py:169-188`. The case needs a kind and a
runner beside `_run_vmdk_multi` (`tests/helpers/qemu_pins.py:865`), a
re-sweep, and a count in the guard.

### A false claim in the master plan, and where it leads

`PLAN-multi-extent-vmdk.md:1070` says, in bold, **"qemu-img cannot
measure VMDK at any version"**. Measured on the host's 10.0.13 and on
the 6.0.0 and 10.2.0 static builds:

- `measure --size 5G -O vmdk -o subformat=twoGbMaxExtentSparse` fails,
  `Block driver 'vmdk' does not support size measurement`, rc 1.
- `measure -f vmdk <split descriptor>` **succeeds**, rc 0,
  `required size: 5368709120`.

The claim is right about VMDK as a target and wrong about VMDK as a
source. Phase 12's conclusion is unaffected -- it was target-side work
and its oracle choice stands -- but the sentence as written would tell
a later phase that #1110 has no oracle, when qemu-img is exactly the
oracle #1110's own text names. Corrected at source in the planning
commit; the note in `plan-blockers` carried the same error and is
superseded.

### Corrections made at source in the planning commit

1. `PLAN-multi-extent-vmdk.md:1070`: the measure claim, scoped to
   targets.
2. `PLAN-multi-extent-vmdk.md:1114-1117`: the phase 14 intent, which
   asked for generation that is done; rewritten to the verification
   and the two gaps that remain.
3. `docs/plans/index.md:54`: the phase 14 description, same reason.

### Limits of the survey

The full-matrix check proves the pin reproduces on *this host*, with
these static builds. It says nothing about the baselines in
`instar-testdata`, which were generated by a generator older than
phase 12 and which the survey confirmed present but did not diff. Step
14c states that limit rather than closing it; diffing 162 baseline
files per command against a regenerated set is `PLAN-bat-population`
phase 10's work, with #845.

## Decisions

1. **The phase verifies; it does not generate.** The intent's
   generation half is finished work, and a phase that regenerates
   baselines to satisfy a stale sentence would churn 162 files per
   command for no new information. Recorded in the plan and corrected
   in the intent.

2. **Wire the full matrix check into CI on pull requests, as a step
   in a job that already has the testdata.** Not nightly-only: at 63
   seconds the usual argument for a nightly -- that a full sweep is too
   slow for the queue -- does not apply, and a nightly finds a writer
   regression a day after the pull request that caused it, when the
   author has moved on. Michael chose pull requests over the nightly in
   the back brief.

   The shape changed when the costs were measured, and the plan is
   corrected here rather than in the step alone. The 80 static builds
   are 1.1 GiB of git-LFS objects, so the check needs a testdata-bearing
   runner; the lint job the plan first pointed at, `ci-tooling`,
   deliberately has none, which is why the split VMDK guard already runs
   its fixture half elsewhere. A new job would therefore need the
   `instar` runner label and an `xl` leg, and adding `xl` demand is
   precisely what is on hold while conductor's provisioning order is
   measured. A step inside `integration-core`, which has already paid
   for the testdata, costs one more minute on a leg that runs for many
   and asks for no new provisioning.

   That also makes the `paths` filter unnecessary. A filter existed to
   stop a new job running on pull requests that cannot affect a pin; a
   step on a leg that was going to run anyway has nothing to save, and
   a filter whose list drifts out of step with the files that matter is
   a guard that silently stops guarding.

3. **Take #1081 into this phase.** It is `monolithicSparse`, not
   multi-extent, so it sits slightly outside the plan's subject. It
   comes in anyway: the master plan gates this phase on it by name,
   the pin set is one artifact and adding a case while the sweep is
   already being re-run is far cheaper than a sweep of its own later,
   and until it exists #1082's fix has nothing to be judged against.

4. **Do not generate `compare` baselines for the split fixtures.**
   `compare-human` has none for `vmdk-split-sparse-*` or
   `vmdk-multi-flat`, where `osboxes-vmdk-split-sparse` has a full
   set, so the corpus is genuinely uneven. The decision stands, but
   step 14c found its stated reason too broad and it is corrected
   here. `instar compare` on a split descriptor is tested against
   qemu's own conversion by `TestCompareSplitSparse`, for **one**
   fixture only, `vmdk-split-sparse-5g-boundary`; the other three
   split-sparse fixtures are covered for `convert` against qemu's read
   rather than for `compare`, and `vmdk-multi-flat` has no `compare`
   case at all. A baseline corpus is still the wrong fix, because a
   comparison against qemu's live output proves more than a recorded
   string does, so the gap is recorded in Future work as wanting a
   test rather than wanting baselines. Document the unevenness and its
   limit. The plan's earlier "~324 files" figure is dropped: neither
   step 14c nor this session could reproduce it.

5. **The guard fails on a difference; it does not re-pin.**
   `docs/testing/qemu-versions.md:449` already states the rule -- a
   new boundary is a finding needing a human decision, not a re-pin --
   and the CI leg must not be the thing that quietly normalises one.

### The contestable decision

Decision 2 is the one to argue with. Putting an 80-build sweep on
pull requests adds a job to a repository whose merge-queue fan-out is
already about 76 minutes and where bypasses are a deliberate cost
decision. The counter-argument is that a path-filtered job which runs
for a minute, and only when `src/crates/{vmdk,vhdx,vpc}`, the pin
helper or the pin file changes, is close to free, and that the
alternative on offer is what exists now: seventy-six pinned version
groups that no process re-reads. If that is wrong, the fallback is
decision 2b -- the same check on the nightly only -- which step 14a
should be able to switch to by moving one trigger block. The back
brief asks which.

A second, smaller one: decision 3 widens the phase past
multi-extent. Someone who wants the plan's phases to stay on their own
subject would file #1081 as independent test-infrastructure work. I
take it in because the master plan already assigned it here.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|---|---|---|---|---|
| 14a. Guard the whole pin matrix in CI | Medium | Sonnet 5.5 | Shared worktree | Add a step running `tools/sweep-qemu-create.py --check tests/golden/qemu-create-pins.json --jobs 4` over every build, **as a step in the existing `integration-core` job** of `.github/workflows/functional-tests.yml`, beside the split VMDK fixture guard at `:1347`. Not a new job and not a `paths` filter: see decision 2 for why the shape changed. It goes there because the sweep needs the 80 static qemu-img builds, which are 1.1 GiB of git-LFS objects, and `integration-core` is a testdata-bearing leg that has already run `tools/ci/prepare-testdata.sh` with its LFS canary guard -- a pin check against unmaterialised pointers would pass by measuring nothing. Use `${TESTDATA_PATH}` as that job's other testdata steps do, and `--jobs 4`. Measured cost on this host: 62.9 s at `--jobs 4`, 2.7-5.3 s a version, against a leg that already runs for many minutes. The step must fail, not re-pin, on a difference. Do not touch the four `test_pinned_*_reproduces` tests: they stay, because they run on every distro leg where this step runs once. Commit subject: "Re-check every pinned qemu build in CI." |
| 14b. The monolithicSparse structure case (#1081) | High | Opus 5 | Shared worktree | Add the case #1081 specifies: `monolithicSparse` at two sizes, one small and one 5 GiB so the grain directory spans more than one sector, recording `flags`, `rgd_offset_sectors`, `gd_offset_sectors`, `overhead_sectors` and the file length per version. `tests/helpers/vmdk_structure.py:169-188` already parses and serialises all five, so this is a case kind and a runner beside `_run_vmdk_multi` (`tests/helpers/qemu_pins.py:865`), not a new parser. Then re-sweep with `--write` and commit the pin. `tools/ci/check-vmdk-split-pins.py:49` has `EXPECTED_MULTI_CASES = 14`, which counts multi-extent cases: decide whether the new case joins that count or needs its own, and say which in the commit. **A case that comes back with more than one version group is a finding, not a re-pin** -- #1082 says instar and qemu already disagree here, so a boundary in qemu's own output across 80 builds is new information and stops for a decision. Commit subject: "Pin qemu's monolithicSparse structure." |
| 14c. State what the matrix covers | Medium | Sonnet 5.5 | Shared worktree | In `docs/testing/qemu-versions.md`, in the `qemu-img create pins` section at `:326`: which four versions the suite re-verifies and why those four, that the remaining seventy-six are re-checked by 14a's job and on what trigger, and the measured cost. Record that the merge-queue selection (`Makefile:1012`) runs the split VMDK tests on all seven distros and that `test_host_qemu_img_matches_nearest_pin` compares each distro's own qemu-img against the nearest pin, so the distro matrix is covered by the suite and not by a VMDK-specific job; and that `vmdk` is not among the drivers RHEL's `qemu-kvm` omits (`docs/testing.md:95`). Add decision 4's note on the uneven `compare` corpus where the baseline documentation lives (`:192` onwards), naming `tests/test_convert_split_sparse.py` as what covers it instead. State the survey's limit: the testdata baselines were confirmed present, not diffed against a current generator, and #845 owns that. No plan citations in the docs. Commit subject: "Document what the qemu pin matrix proves." |

All three run in sequence: every one writes to the shared worktree,
and 14c documents what 14a and 14b did.

## Gates

1. **After 14b's re-sweep, before the pin is committed.** If the new
   `monolithicSparse` case comes back with more than one version
   group, stop and report the boundary rather than committing a pin
   that encodes it. A boundary is a finding about qemu, and #1082
   turns on what qemu does here.
2. ~~Before 14a is written, if the back brief answers decision 2 with
   the nightly fallback.~~ Answered: pull requests, not the nightly. The
   gate is closed.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| The CI job passes by measuring nothing, because LFS pointers were not materialised | 14a reuses the canary guard `functional-tests.yml` already runs before `check-vmdk-split-pins.py`; definition of done 6 asserts the job's own summary line names 80 versions, which a pointer-only checkout cannot produce |
| 14b's new case encodes a qemu boundary as if it were one answer | Gate 1, and `test_vmdk_multi_cases_have_one_known_boundary` is the existing precedent for failing rather than accepting a second group |
| Host load makes a sweep case fail spuriously and it is read as drift | `docs/testing/qemu-versions.md:448` already warns of this; a difference is replayed with `--versions`/`--cases` before it is believed, and the management session re-runs any difference a sub-agent reports |
| The phase is read later as having skipped the baseline generation the intent asked for | The intent is corrected at source in the planning commit, and *What the survey found* records the evidence that it was already done |

## Definition of done

1. `tools/sweep-qemu-create.py --check tests/golden/qemu-create-pins.json --jobs 4`
   exits 0 and its summary names 80 versions and every case, on the
   branch head.
2. The check runs in CI, and `grep -rn 'sweep-qemu-create' .github/
   tools/ci/ Makefile` finds an invocation where before the phase it
   found none outside the tool's own docstring.
3. That invocation sits in a job that prepares the testdata, and reads
   it from the same variable the job's other testdata steps use.
   Checked by reading the step against its neighbours, and by
   confirming no new job and no new runner label were added.
4. A deliberately altered pin makes the check exit 1 and name the
   differing field. Verified by mutating one value in a copy of the
   pin, running `--check` against the copy, and restoring it.
5. The pin holds a `monolithicSparse` structure case at two sizes,
   with `flags`, `rgd_offset_sectors`, `gd_offset_sectors`,
   `overhead_sectors` and the file length recorded per version, for
   all 80 versions.
6. That case has exactly one version group, or the phase stopped at
   gate 1 and the boundary is recorded in Measurements.
7. `tools/ci/check-vmdk-split-pins.py` exits 0, and its expected-case
   count agrees with what the pin now holds.
8. `python3 -m json.tool tests/golden/qemu-create-pins.json > /dev/null`
   exits 0, and the file's `versions` list is still 80 entries.
9. `tests/test_qemu_create_pins.py` passes, all four `test_pinned_*`
   tests executed and none skipped, checked with
   `tools/ci/check-stestr-run.sh` and not the totals block.
10. `docs/testing/qemu-versions.md` states which four versions the
    suite re-verifies, that the other 76 are covered by 14a's job, and
    the measured cost; `grep -c` finds the four version numbers in
    that section.
11. No page claims the split subformats lack baselines, and no page
    claims qemu-img cannot measure a VMDK source. Checked by grepping
    `docs/` for `cannot measure` and for `no baseline`.
12. `PLAN-multi-extent-vmdk.md:1070`'s measure sentence distinguishes
    target from source, and `docs/plans/index.md`'s phase 14
    description matches what the phase did.
13. No added line in `git diff develop..HEAD`, outside `docs/plans/`,
    cites a plan file, a phase number or a decision number.
14. `pre-commit run --all-files` exits 0 with every hook Passed, after
    `git add` of any new file.
15. `make test-rust` passes with no new failures against phase 13's
    count.
16. #1081 is closed by the pull request body, and #1082's text is
    unchanged -- this phase gives it an oracle, it does not fix it.

## Measurements

### The full pin matrix re-checks clean, 2026-12-18

Host, `develop` at `17ee09e4`, against
`instar-testdata` at `eb5e4d63b8`:

```
tools/sweep-qemu-create.py --check tests/golden/qemu-create-pins.json \
    --testdata /home/mikal/src/shakenfist/instar-testdata --jobs 4
```

```
measured 80 versions x 55 cases in 62.9 s
80 versions x 55 cases match tests/golden/qemu-create-pins.json
```

Exit 0. Per version 2.7 s to 5.3 s; a single version on its own
(`--versions 6.0.0`) took 5.3 s for 55 cases. The scratch directory
held 4 KiB afterwards, so the cases clean up after themselves.

**This is the measurement the phase turns on.** Seventy-six of the
eighty pinned groups had never been re-read since the sweep wrote
them, and reading all eighty costs a minute.

Re-measured after step 14b, which added two cases:

```
measured 80 versions x 57 cases in 104.1 s
80 versions x 57 cases match tests/golden/qemu-create-pins.json
```

The 5 GiB `monolithicSparse` case creates a 5 GiB sparse image per
version, which is what lifted the matrix from 63 s to 104 s -- a 65%
rise. The conclusion is unchanged, because the step runs on a leg that
takes many minutes, but **104 s is the figure to document, not 63**.
The cheaper 64 MiB case alone would not do: only the 5 GiB size
produces a grain directory spanning more than one sector, which is the
shape the pin exists to witness.

### qemu-img measures a VMDK source and refuses a VMDK target, 2026-12-18

Host `qemu-img` 10.0.13 (Debian `1:10.0.13+ds-0+deb13u1`), against
`instar-testdata/custom/format-coverage/vmdk-split-sparse-5g.vmdk`:

| Command | Result |
|---|---|
| `measure -f vmdk vmdk-split-sparse-5g.vmdk` | rc 0, `required size: 5368709120`, `fully allocated size: 5368709120` |
| `measure --size 5G -O vmdk -o subformat=twoGbMaxExtentSparse` | rc 1, `Block driver 'vmdk' does not support size measurement` |

The survey reproduced both on the 6.0.0 and 10.2.0 static builds. So
the oracle gap is target-side only, which is what
`PLAN-multi-extent-vmdk.md:1070` is corrected to say.

### What the pin covers today, 2026-12-18

80 versions, 55 cases. Twenty-four VMDK cases, of which twenty are
split-relevant; each split case has exactly two version groups, of 4
and 76 versions, at the `ddb.toolsVersion` boundary. No
`monolithicSparse` structure case (#1081).

### What re-reads it today, 2026-12-18

Four versions, as tests, at about 13 s each
(`tests/stestr-timing.txt`). `sweep-qemu-create.py --check` appears in
no workflow, no `tools/ci` script and no `Makefile` target.

## Future work

- **The testdata baselines were not diffed against a current
  generator.** They exist at all 80 versions for the split fixtures,
  and were written by a generator older than phase 12. Whether a
  regeneration would reproduce them byte for byte is unmeasured. #845
  owns the regeneration work; this is a note that the split fixtures
  are inside its blast radius.
- **#1082 still ships a divergent `monolithicSparse`.** After 14b it
  has an oracle. The fix is not this phase's.
- **#1110, `measure` refuses VMDK descriptor sources.** This phase
  establishes that qemu-img measures them, so the issue has an oracle
  whenever it is picked up.
- **`vmdk-multi-flat` has no `compare` coverage at all**, and three of
  the four split-sparse fixtures are covered for `convert` rather than
  for `compare`. Found by step 14c while documenting decision 4, which
  had assumed the dedicated test covered all of them; it covers
  `vmdk-split-sparse-5g-boundary` alone. The fix wanted is a test, not
  a baseline: extend `TestCompareSplitSparse` past its one fixture.
  Not taken on here because this phase changes no behaviour and
  `compare` is untouched by it.

## Execution notes

To be filled in as the phase runs.

### The back brief, 2026-12-18

Answered before any step ran, in one call:

| Question | Answer |
|---|---|
| Where the full matrix check runs | **Pull requests**, not the nightly |
| #1081's monolithicSparse case | **Take it in**, so step 14b stands |
| Phase 13's two bookkeeping gaps | **Both**: file the extent-identity issue, and comment on #927 |
| May this session push and open the pull request | **Yes**, push and open it |

Phase 13's two gaps are not this phase's work and are not in its step
table; they were done alongside it, before step 14a ran, and the pull
request does not depend on them. The extent-identity finding is now
**#1119**, and #927 carries a comment recording the mechanism: that
phase 3 concatenated every extent behind one device, which falsified
the comment the guest's single-extent walk relied on, and that
`ChainExtent` already publishes what a per-extent walk needs. The
comment also carries the two cautions that cost phase 13 a review
round -- a later extent's flags must not be merged wholesale, and an
unwalked extent is unvalidated rather than clean.

### The CI shape changed before step 14a ran, 2026-12-18

The plan's step 14a named `ci-tooling` as the job to copy, on the
strength of its running `check-vmdk-split-pins.py`. Checking that
premise before briefing the step showed it is the wrong model: that
job deliberately carries no testdata, which is why the same guard's
fixture half already runs in `integration-core` instead, and the sweep
needs the 80 static qemu-img builds -- measured at 1.1 GiB of git-LFS
objects. A new job would have needed the `instar` label and an `xl`
leg, and new `xl` demand is on hold while conductor's provisioning
order is measured. Decision 2, gate 2, step 14a and done items 2 and 3
are corrected at source above: the check becomes a step in
`integration-core`, and the `paths` filter goes, since a step on a leg
that would have run anyway has nothing to save by filtering.

### Step 14b moved the matrix cost, 2026-12-18

Adding the two `monolithicSparse` cases took the whole-matrix check
from 62.9 s to 104.1 s, because the 5 GiB case creates a 5 GiB sparse
image for each of the eighty builds. Step 14a was committed with the
old figure in its commit message; Measurements above now carries both,
and step 14c documents 104 s. The 5 GiB size is kept despite being
most of the cost, since the one-sector grain directory of the 64 MiB
case cannot witness a directory-placement error that spans sectors.

### Planning, 2026-12-18

Phase 13 merged 2026-12-17 as `b17bbcd9` (PR #1114), at head
`25f78925` -- four commits past the head its own session last
measured, the last two being a review round that corrected a
`check_vmdk` doc comment and re-wrapped prose. The completion check
found checks 1, 2 and 4 clean and check 3 clean on the four
done-criteria that can be read from the tree; it also found two
record-keeping gaps in phase 13, carried to this phase's report
rather than fixed silently: the "an error report does not say which
extent was damaged" finding has no issue, and #927 never got the
comment phase 13's plan promised it.

## Back brief

Before any step runs:

1. **Decision 2: pull-request trigger or nightly?** The full matrix
   check costs 63 seconds. I propose a path-filtered job on pull
   requests, failing the pull request that breaks a pin. The fallback
   is the nightly, which finds the same regression a day later.
2. **Decision 3: is #1081 in or out?** It is `monolithicSparse`, so
   it widens this phase past multi-extent. The master plan assigns it
   here by name. I propose taking it; the alternative is to drop step
   14b and leave #1082 without an oracle.
3. **Phase 13's two record gaps.** Filing an issue for the
   extent-identity finding, and commenting on #927, are both actions
   on the issue tracker that need your say-so. Neither is this
   phase's work; both are phase 13's unfinished bookkeeping.
