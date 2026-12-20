# Multi-extent VMDK phase 16: fuzzing

## Status: In progress

## Prompt

Before responding to questions or discussion points in this document,
explore the instar codebase thoroughly. Read relevant source files,
understand existing patterns (VMM structure, guest operation layout,
shared crate conventions, call table ABI, format parsing, test
infrastructure), and ground your answers in what the code actually does
today. Do not speculate about the codebase when you could read it
instead. Where a question touches on external concepts (QCOW2, VMDK,
VHD/VHDX, LUKS, KVM, virtio, disk image formats), research as needed to
give a confident answer. Flag any uncertainty explicitly rather than
guessing.

## Planning effort

Medium, with step 16c at high. The master plan asks for this phase at
medium, and the survey has already resolved the design questions that
would have pushed it higher: the VHDX structural arm is a worked
precedent to follow rather than a shape to invent, and the pins this
phase compares against were populated by phase 14. Step 16c is the one
that earns high effort, because `scripts/differential-fuzz.py` is 6,273
lines and its structural oracle, its outcome counters and its option
picker are three separate places a vmdk arm has to reach without
disturbing the VHDX one.

## Scope

In:

- Two new libFuzzer targets, over the split VMDK **emitter**
  (`vmdk::split_layout` and `vmdk::build_split_descriptor`) and the
  multi-extent **descriptor parser**
  (`vmdk::parse_descriptor_extents` and `vmdk::parse_extent_line`).
  Neither surface is reachable from any of the 47 targets today.
- The three dead VMDK subformat draws in `fuzz_create_emitters`, which
  reach nothing because `plan_vmdk` refuses all three.
- A split VMDK structural arm in `scripts/differential-fuzz.py`: the
  comparator, the import of `helpers.vmdk_structure` that phase 15
  deferred to here, the picker draws for both split subformats, and the
  outcome counters the comparison reports through.
- A guard that the new draws are actually drawn, in the file that
  already guards the VHDX ones.
- The documentation each of those touches, including the three prose
  target counts a pre-commit hook checks.

Out:

- **A `convert` arm.** `op_convert` draws no vmdk target at all today
  (`scripts/differential-fuzz.py:1497-1509`), so no vmdk target is
  reachable through convert. Recorded in Future work. The normalisation
  half of that gap turned out to block the create arm as well and is
  closed here instead; see decision 12.
- **Fixing any divergence the new arm finds.** This phase builds the
  oracle. A divergence it reports is an issue, and the known ones are
  already filed (see decision 6).
- **The two VMDK parser defects phase 15 reported** (a
  `flat_offset_sectors` carried through for a non-flat extent kind, and
  a `ZERO` extent carrying a filename being opened). They are in the
  master plan's Future work and are test-helper behaviour, not writer
  behaviour.
- **Making `plan_vmdk` plan split output.** It refuses the split
  subformats by design: split create is a host-plus-guest path, not a
  `MetadataPlan`. See decision 1.
- **The host's extent filename rule.** `build_split_descriptor` copies
  `prefix` and `postfix` verbatim and documents the caller's obligation
  to refuse a name that is not UTF-8 or that holds `"`, CR or LF
  (`src/crates/vmdk/src/lib.rs:502-508`). Fuzzing the host-side
  refusal is not this phase's, and asserting it against the emitter
  would assert the opposite of the contract.

## What the survey found

The intent's claims hold, but one of them is true in a way that makes
the phase's shape different from the one it implies. Corrected at
source in the master plan's phase 16 section and in the `index.md` row
as part of this phase's planning commit; a later step should not redo
that.

**The emitter already has a coverage target, and three fifths of its
VMDK draws reach nothing.** `fuzz_create_emitters.rs:134-139` draws all
five subformats, `TwoGbMaxExtentSparse` and `TwoGbMaxExtentFlat`
included. But `plan_vmdk` returns `Err(CreateError::InvalidSubformat)`
for `MonolithicFlat`, `TwoGbMaxExtentSparse` and `TwoGbMaxExtentFlat`
on its first match arm (`src/crates/create/src/lib.rs:899-905`), and
the target silently ignores every error by design
(`fuzz_create_emitters.rs:26`). So the selector reads as covering split
create and covers none of it. This is #664's shape -- a drawn option
that cannot reach the arm it names -- in a target nobody had reason to
doubt.

**The real split emitter is in the `vmdk` crate, not in `crates/create`.**
`split_layout` (`src/crates/vmdk/src/lib.rs:417`) and
`build_split_descriptor` (`:526`) are pure functions, reachable from no
fuzz target: `grep -rn 'split_layout\|build_split_descriptor' src/fuzz/`
is empty.

**The descriptor parser is reachable from no fuzz target either.**
`fuzz_vmdk_header.rs` covers `Vmdk4Header::parse`,
`Vmdk4HeaderFull::parse`, the old `parse_descriptor` and
`parse_hex_value`. It does not reach `parse_descriptor_extents`
(`src/crates/vmdk/src/lib.rs:2032`) or `parse_extent_line` (`:2073`),
which have inline unit tests only (`:2568+`).

**`scripts/differential-fuzz.py` does not import
`helpers.vmdk_structure` at all**, which is the claim the phase 15
intent makes and it is true. It imports `helpers.vhdx_structure` at
`:61` and `helpers.qemu_pins` at `:59-60`. Eleven test modules import
`vmdk_structure`; no fuzz path does.

**The vmdk draw cannot produce a split image even by accident.**
`_create_option_picker` (`:2050`) draws the target at `:2087`, and its
vmdk arm (`:2132-2143`) draws
`['monolithicSparse', 'streamOptimized', 'monolithicFlat']` at sizes
`['1M', '16M', '64M', '256M']`. `grep twoGb scripts/differential-fuzz.py`
finds nothing, and 256 MiB is under the 2 GiB boundary in any case.

**The VHDX precedent compares against the pin, not against live qemu.**
`compare_vhdx_structure` (`:1361`) is keyed on the geometry that was
*requested*, restricted to pinned geometries by `_vhdx_pin_geometries`
(`:1273`); the picker returns a fourth value, the structural shape,
built by `_create_vhdx_structural_shape` (`:2220`), and half the vhdx
size draws come from pinned geometries (`_create_vhdx_pinned_geometry`,
`:2190`).

**The split pin is richer than the VHDX one, and covers both
subformats.** `_describe_split_image` (`tests/helpers/qemu_pins.py:854`)
records `descriptor`, `extent_names` and `extent_lengths` for every
split image, and fills `structure` only when an extent is sparse
(`:872-875`). So twoGbMaxExtentFlat has a real pinned oracle with a
null `structure`, which the phase 1 plan's "flat cases pin a null
structure" describes but which is easy to read as "flat is unpinned".
The pinned create sizes are **1M, 2G, 2049M, 4G, 5G and 21G** in both
subformats (`qemu_pins.py:324-329`), bracketing the boundary: below it,
on it, one MiB past it, an exact multiple, a multiple with a short last
extent, and the largest extent count pinned.

**A drawn-option guard exists, for VHDX only, and CI runs it.**
`test_every_vhdx_draw_carries_a_shape_or_a_reason`
(`tools/ci/test_differential_fuzz_oracles.py:316`) enumerates the whole
vhdx draw space, and `test_a_non_vhdx_target_gets_no_structural_shape`
(`:334`) draws 400 times and asserts every non-vhdx target returns no
shape. They run in the `ci-tooling` job via
`python3 -m unittest discover -s tools/ci -t tools/ci`
(`.github/workflows/functional-tests.yml:532`), which no filename grep
finds. **The second of those two tests fails the moment a vmdk draw
starts carrying a shape**, which makes it step 16d's business and not
an optional tidy-up.

**The structural reporting is hard-labelled VHDX.** `STRUCTURAL_OUTCOMES`
(`:1154`), `structural_oracle_problems` (`:1162`) and
`report_structural_problems` (`:1223`) fail a run under
`INSTAR_REQUIRE_STRUCTURAL` (`:575`) when an operation reached its
structural comparison and compared none of it -- but the failure text
at `:1243` and the summary line at `:6207` both say "VHDX", and the
counters are keyed `operation:outcome`, so a vmdk create arm would
share the `create` key with the vhdx one unless it is keyed apart.

**Step 1b of phase 1 is not quite the story the phase 15 intent
tells.** `PLAN-multi-extent-vmdk-phase-01-pin.md:189` specified the
parser and its tests, with the commit subject
`Add a structural VMDK parser for tests and the fuzzer.`; what landed
was the parser and its tests under the shorter subject, and phase 1's
own out-of-scope list (`:45-56`) already said the fuzz comparison arm
was phase 16's. So the arm was always this phase's, and only the
subject ever claimed otherwise. Softened at source.

**Registration surface for a new target**, all checked by
`tools/ci/check-fuzz-targets.sh` as a pre-commit hook: the `.rs` file,
a `[[bin]]` stanza in `src/fuzz/Cargo.toml`, the `TARGETS=(...)` array
in `.github/workflows/coverage-fuzz.yml`, optionally `FAST_TIER` in
`tools/ci/fuzz-tier.sh`, and three prose counts that must each appear
exactly once -- `docs/testing/coverage-fuzzing.md:16`,
`docs/security-audits.md:577` and `docs/development/ci.md:527`. All
three read 47 today.

## Decisions

1. **The emitter target goes at `vmdk::split_layout` and
   `vmdk::build_split_descriptor`, not at `create::plan_vmdk`.**
   `plan_vmdk` refuses every split subformat on its first match arm and
   that is correct: split create is a host-plus-guest path that writes
   several files, not a single `MetadataPlan` of metadata writes. The
   emitter the intent asks to cover is the one in the `vmdk` crate.

2. **The parser target covers `parse_descriptor_extents` and
   `parse_extent_line`.** They take `&str` and return
   `Result<_, ExtentParseError>`, with eight error variants and no I/O,
   which is as cheap as a fuzz target gets, and they are the read side
   of every multi-extent descriptor instar opens.

3. **The emitter target's oracle is the round trip, not a pin.** Emit a
   descriptor with `build_split_descriptor`, read it back with
   `parse_descriptor_extents`, and assert the extent count and every
   per-extent sector count agree with the `SplitLayout` that produced
   it. That needs no qemu, no pin and no file, and it ties the two
   halves of this plan's own work together: a writer and a reader that
   disagree is exactly the defect neither one's unit tests can see.

4. **The emitter target bounds the virtual size to about 70 extents.**
   `MAX_EXTENTS` is 64 (`src/shared/src/lib.rs:5435`), and
   `build_split_descriptor`'s documentation warns that both of its
   passes cost one iteration per extent and that a `u64::MAX` virtual
   size yields 2^33 extents and hours of work in the measuring pass
   alone (`src/crates/vmdk/src/lib.rs:510-515`). Seventy reaches
   `TooManyExtents` on the way back through the parser without the
   target ever hanging. An unbounded draw would be reported as a
   libFuzzer timeout and filed as a crash, which is the stale-oracle
   failure mode the coverage-fuzz triage notes already warn about.

5. **The three caller obligations the emitter documents are not
   asserted against the emitter.** A name that is not UTF-8 or that
   carries `"`, CR or LF produces a descriptor that names the wrong
   file by design, because refusing it is the caller's job
   (`vmdk_flat_extent_path` is the named precedent). The target feeds
   only well-formed names, and the host-side refusal stays out of
   scope.

6. **The differential arm compares against the phase 14 pin, following
   `compare_vhdx_structure`, and draws only pinned geometries.**
   Comparing against live qemu would re-run qemu every iteration, and
   would rediscover every open VMDK divergence nightly -- #823, #904,
   #927, #964, #1051, #1082, #1115, #1116 and #1119 are all open, and
   #838 is the standing complaint that the fuzzer refiles a persisting
   shape every night. The pin says what qemu actually wrote at each of
   the six pinned sizes across 80 builds, which is a stronger oracle
   and a free one.

7. **The three dead draws in `fuzz_create_emitters` are fixed here, not
   filed.** #664 filed rather than fixed because *adding* fuzz coverage
   changes what CI runs and needs its own verification. Removing draws
   that reach nothing has the opposite risk profile, and step 16a adds
   the real coverage in the same phase, so filing it would hand on a
   one-line change with its answer already written.

8. **The arm carries two oracles: the pin, and `check_consistency`.**
   This is the contestable one. The pin referees only the six pinned
   sizes, so on the face of it a fuzzer restricted to them adds little
   over phase 14's pin tests, which already compare those same sizes
   across 80 qemu builds -- a reviewer could fairly say the arm is
   decoration. What makes it worth building is the second oracle:
   `check_consistency` (`tests/helpers/vmdk_structure.py:782`) is
   writer-independent, non-raising, and needs no reference image at
   all, so it judges *every* image the arm produces, including one
   whose geometry no pin describes and one produced by a draw
   combination no test enumerates. Phase 15 hoisted those rules into
   the parser precisely so that a caller other than a test suite could
   use them; this is that caller. The pin answers "is it what qemu
   wrote", `check_consistency` answers "is it a coherent image at all",
   and the second question is the one that generalises to the arms
   phase 17 and later will add.

9. **The descriptor text itself is not compared, only the split.** The
   comparator judges the extent count, the extent names, the per-extent
   lengths and -- for a sparse layout -- the header fields the pin
   records. It does not diff the raw descriptor text, because the
   descriptor's `ddb.*` lines are a known, filed divergence (#964) that
   would fire on every single iteration, and because the descriptor at
   those six sizes is a function of the geometry alone and is already
   pinned across 80 builds. What the fuzzer adds over the pin tests is
   the draw combinations, not more descriptor bytes.

10. **21 GiB is left out of the fuzz draw.** It stays in the pin tests,
    which run it once. A fuzz iteration that writes eleven extent files
    for an image the pin already referees is paying CI time for a
    repeat.

11. **The iter_seed replay break is accepted and recorded.** Adding
    draws to `_create_option_picker` shifts every subsequent rng draw,
    so the replay instructions on open differential-fuzz issues (#1023,
    #963) stop reproducing their iterations. This is unavoidable for
    any change to the pool, it is already a known property of the
    scheme, and the issues are stale oracles in any case. Recorded in
    the commit message and the execution notes; nothing is posted to
    the issues.

12. **The info normaliser is taught the split extent names, and that
    is step 16c's work rather than the convert arm's.** Taken during
    execution, because the plan had this gap filed against the convert
    arm alone and it blocks the create arm too. The differential create
    comparison normalises `qemu-img info` output unconditionally
    (`scripts/differential-fuzz.py:2321-2322`), and `_placeholder_for`
    (`tests/helpers/info_json.py:117`) reduces a sibling to a
    placeholder only for a name `SIBLING_NAME_SUFFIXES` can build, which
    is `('-flat',)`. A split extent is `out-s001.vmdk`, which that rule
    cannot build, so it keeps its absolute path and instar's temporary
    directory is not qemu's: every split draw would report a
    `create_info_divergence` on a path difference and nothing else. The
    helper's own docstring calls this strictness deliberate and says a
    new multi-file subformat has to be taught the rule, so teaching it
    is the designed extension rather than a workaround. The alternative
    considered and rejected was exempting split draws from the info
    comparison, which would keep the step contained at the cost of the
    oracle that found three shipping `info` divergences on multi-file
    VMDK in phase 2.

## Steps

Sequential. Every step runs `pre-commit run --all-files` in the one
worktree, so no two can run at once, and 16d guards the picker that 16c
changes.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 16a | high | opus | none | Add two libFuzzer targets under `src/fuzz/fuzz_targets/`. (1) `fuzz_vmdk_extents.rs`, over `vmdk::parse_descriptor_extents` (`src/crates/vmdk/src/lib.rs:2032`) and `vmdk::parse_extent_line` (`:2073`): feed the raw bytes as lossy UTF-8 and also as a `from_utf8` success path, call both entry points, and on a successful parse walk every extent's accessors so the borrowed filename slices are read. Model the file on `fuzz_vmdk_header.rs`, which is 19 lines. (2) `fuzz_vmdk_split_plan.rs`, over `vmdk::split_layout` (`:417`) and `vmdk::build_split_descriptor` (`:526`): decode a bounded virtual size from the input, pick a `SplitKind`, build the layout, emit the descriptor into a buffer the measuring call sizes, and assert the round trip -- `parse_descriptor_extents` over the emitted text gives the same extent count as `layout.extent_count` and the same per-extent sector counts as `layout.sectors_of_extent(i)`. **Bound the size to about 70 extents** (`SPLIT_EXTENT_SECTORS` is 4,194,304 and `MAX_EXTENTS` is 64): the doc comment at `:510-515` warns that a `u64::MAX` size yields 2^33 extents and hours of work in the measuring pass, which would be reported as a hang. Past 64 extents the round trip must expect `Err(TooManyExtents)` and a zero size must expect `Err(NoExtents)`, both documented at `:518-525`; assert those rather than treating them as failures. Do **not** feed names that are not UTF-8 or that hold `"`, CR or LF: `:502-508` makes refusing those the caller's obligation, so the emitter copying them verbatim is the contract, not a bug. Register both targets in all five places `tools/ci/check-fuzz-targets.sh` checks: a `[[bin]]` stanza in `src/fuzz/Cargo.toml` (see `:55-58`), the `TARGETS=(...)` array in `.github/workflows/coverage-fuzz.yml`, `FAST_TIER` in `tools/ci/fuzz-tier.sh:60-82` (both are pure in-memory targets, so they belong there with the other planner targets), the per-target rows in `docs/testing/coverage-fuzzing.md`, and the three prose counts 47 -> 49 at `docs/testing/coverage-fuzzing.md:16`, `docs/security-audits.md:577` and `docs/development/ci.md:527` -- the hook requires each sentence to match its regex exactly once. Run `tools/ci/check-fuzz-targets.sh` and build the targets. Run each new target under `timeout` for a bounded time and report what it found. Commit subject: `Fuzz the split VMDK emitter and its parser.` |
| 16b | medium | sonnet | none | In `src/fuzz/fuzz_targets/fuzz_create_emitters.rs`, the VMDK subformat selector at `:134-139` draws five subformats, but `plan_vmdk` (`src/crates/create/src/lib.rs:899-905`) returns `Err(CreateError::InvalidSubformat)` for `MonolithicFlat`, `TwoGbMaxExtentSparse` and `TwoGbMaxExtentFlat`, and the target ignores every error (`:26`). Narrow the selector to the two subformats the planner accepts, so the draws land on code instead of on an early return. Say in the module doc comment (`:1-37`) where split create actually lives -- a host-plus-guest path, not a `MetadataPlan` -- so the next reader does not read the narrowed selector as a gap. Note in the commit message that byte 4 of every existing corpus input now selects differently, which is a coverage shift and not a loss. Do not change `plan_vmdk`, and do not add a split arm here: step 16a covers the real emitter. Commit subject: `Draw only the subformats the planner plans.` |
| 16c | high | opus | none | Add the split VMDK structural arm to `scripts/differential-fuzz.py` (6,273 lines). Follow `compare_vhdx_structure` (`:1361`) closely: it compares instar's output against the pinned geometry that was *requested* rather than against what the file claims, and returns a divergence dict or None. Write `compare_vmdk_structure` alongside it, importing from `helpers.vmdk_structure` -- which this script does not import today, while eleven test modules do. Compare the extent count, the extent names, the per-extent lengths and, for a sparse layout only, the header fields the pin records; do **not** diff the raw descriptor text (decision 9). The pinned oracle is `_describe_split_image` (`tests/helpers/qemu_pins.py:854-876`), which records `descriptor`, `extent_names` and `extent_lengths` for both subformats and fills `structure` only when an extent is sparse -- so a flat layout has a real pin with a null `structure`, which must read as "nothing to compare there", not as "no pin". Then extend `_create_option_picker`'s vmdk arm (`:2132-2143`) to draw `twoGbMaxExtentSparse` and `twoGbMaxExtentFlat`, with sizes drawn from the pinned set `1M, 2G, 2049M, 4G, 5G` (`qemu_pins.py:324-329`; leave 21G out, per decision 10) and a `structural_shape` as the fourth return value, mirroring `_create_vhdx_structural_shape` (`:2220`) and `_create_vhdx_pinned_geometry` (`:2190`). Add `check_consistency` (`tests/helpers/vmdk_structure.py:782`) as a second oracle on every split image the arm produces: it is non-raising and writer-independent, it returns a frozen report with `findings` and `unchecked`, and it is what judges an image no pin referees. Key the outcome counters apart from the vhdx ones: `STRUCTURAL_OUTCOMES` (`:1154`) is keyed `operation:outcome`, so a vmdk create arm would otherwise share the `create` key, and `report_structural_problems` (`:1223`), its `FAILED:` text (`:1243`) and the summary line (`:6207`) all say "VHDX" in prose that a vmdk failure must not inherit. Leave the vhdx arm's behaviour unchanged. Run a bounded iteration count locally under `timeout` with a recorded seed and report the structural outcome counters. Commit subject: `Compare split VMDK output in the fuzzer.` |
| 16d | high | sonnet | none | Guard the new draws in `tools/ci/test_differential_fuzz_oracles.py`, which the `ci-tooling` job runs via `python3 -m unittest discover -s tools/ci -t tools/ci` (`.github/workflows/functional-tests.yml:532`). Two things must happen. First, `test_a_non_vhdx_target_gets_no_structural_shape` (`:334`) asserts that every non-vhdx target returns `None` for the shape, so it **fails** as soon as step 16c's vmdk arm returns one: rewrite it to name the targets that do carry a shape rather than assuming only vhdx does, keeping its reason -- a target whose structure no pin describes must not reach the comparator and count a `no_pin_for_geometry` against the arm. Second, add the vmdk equivalent of `test_every_vhdx_draw_carries_a_shape_or_a_reason` (`:316`): enumerate the whole vmdk draw space rather than sampling it, and assert that both split subformats appear across a fixed number of seeded draws, so an option the picker stops drawing fails here instead of silently reducing coverage -- which is the master plan's own stated requirement for this phase and is #664's failure mode. Update the entry for this test file in `docs/development/conventions.md:498`, which describes what it holds, and `docs/testing/differential-fuzzing.md`, which must describe the vmdk arm and both of its oracles. Commit subject: `Prove the fuzzer draws both split subformats.` |

## Gates

**Gate 1, after 16a and before 16c.** Read what the two new targets
actually report on a bounded local run before any differential work
starts. Two outcomes change the phase: a target that hangs rather than
crashes means the size bound in decision 4 is wrong and must be fixed
before it reaches CI, where a timeout is filed as a crash; and a round
trip that fails on well-formed input means the writer and the reader
of this plan's own work disagree, which is a defect to report and would
be the most valuable thing in the phase. The management session runs
each target itself rather than reading the agent's report of it.

**Gate 2, before 16c.** Agree the compared field set with Mikal.
Decisions 6, 8 and 9 settle it on the evidence available, but the cost
of getting it wrong is asymmetric: a field that instar is known to
write differently turns the nightly into noise, which is #838's
complaint, and noise in a fuzz arm is worse than no arm because it
trains the reader to ignore it. The back brief carries this question.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| An unbounded extent count hangs a new target, and CI files the timeout as a crash. | Decision 4 bounds it; gate 1 has the management session run each target under `timeout` and read the result before 16c starts. The doc comment at `src/crates/vmdk/src/lib.rs:510-515` is the authority on why. |
| The new arm refiles known divergences nightly. | Decisions 6 and 9: compare against the pin, not live qemu, and leave the descriptor text -- where #964 lives -- out of the compared set. Gate 2 puts the field set to Mikal before the code is written. |
| `iter_seed` replays on open issues stop reproducing. | Decision 11 accepts it and records it in the commit message and the execution notes. Nothing is posted to the issues. |
| A registration list drifts and the target is never fuzzed, silently. | `tools/ci/check-fuzz-targets.sh` is a pre-commit hook and checks all five lists plus three prose counts; the definition of done runs it and reads its summary line. |
| 16d's rewrite of `test_a_non_vhdx_target_gets_no_structural_shape` weakens it into a test that passes whatever the picker does. | The brief keeps the test's reason, and the definition of done proves the new guard by mutation: stop drawing a split subformat and the named test must fail. |
| A large draw puts sparse-image pressure on the host if the fuzzer is run locally at length. | Local runs are bounded iteration counts under `timeout`, never a full nightly; 21 GiB is out of the draw set, and `make test-ci` and `make test-integration` are not run on this host at all. |

## Definition of done

1. `tools/ci/check-fuzz-targets.sh` exits 0 and its summary line reports
   49 targets agreeing across all three lists.
2. Both new targets build, and `ls src/fuzz/fuzz_targets/*.rs | wc -l`
   is 49.
3. Each new target has been run under `timeout` for a bounded time with
   no crash and no hang; the command, the duration and the outcome are
   recorded in Measurements.
4. `grep -c 'TwoGbMaxExtent\|MonolithicFlat'
   src/fuzz/fuzz_targets/fuzz_create_emitters.rs` is 0, and the
   subformats it draws are exactly the two `plan_vmdk` accepts.
5. `grep -n 'vmdk_structure' scripts/differential-fuzz.py` returns at
   least one import.
6. `grep -c 'twoGbMaxExtentSparse\|twoGbMaxExtentFlat'
   scripts/differential-fuzz.py` is at least 2.
7. `python3 -m unittest discover -s tools/ci -t tools/ci` passes, and
   its run includes the new vmdk draw tests by name.
8. Removing either split subformat from `_create_option_picker` makes a
   named test in `tools/ci/test_differential_fuzz_oracles.py` fail. Run
   it as a mutation, restore from a copy, and record the script's path.
9. The three prose counts checked by `check-fuzz-targets.sh` read 49,
   and each matches its regex exactly once.
10. `docs/testing/coverage-fuzzing.md` has a row for each new target.
11. `docs/testing/differential-fuzzing.md` describes the vmdk
    structural arm and names both of its oracles.
12. `docs/development/conventions.md`'s entry for
    `test_differential_fuzz_oracles.py` describes the vmdk draw guard.
13. No `FAILED:` or summary line reports a vmdk structural outcome as
    "VHDX": `grep -n 'VHDX structural' scripts/differential-fuzz.py`
    names only vhdx-keyed paths.
14. A bounded differential-fuzz run with a recorded seed draws both
    split subformats at least once; its structural outcome counters are
    in Measurements.
15. `make test-rust` passes with the same count as phase 15's
    3,865.
16. `pre-commit run --all-files` exits 0 with no Failed or Error line
    anywhere in its output.
17. No added line outside `docs/plans/` cites a plan, phase, step or
    decision number.

## Measurements

Gate 1, run by the management session rather than read from step 16a's
report, in the devcontainer via `make fuzz-run`:

| Target | Runs | Wall | Coverage | Outcome |
|---|---|---|---|---|
| `fuzz_vmdk_extents` | 1,812,677 | 91 s | 375 | libFuzzer `DONE`, no crash, no slow unit |
| `fuzz_vmdk_split_plan` | 1,332,029 | 91 s | 262 | libFuzzer `DONE`, no crash, no slow unit |

Both reached libFuzzer's own `DONE` inside the budget rather than being
killed by `timeout`, which is the evidence that decision 4's size bound
holds: an unbounded draw would have been killed and filed in CI as a
crash. `src/fuzz/artifacts/` holds a directory for each target and no
crash, timeout or slow-unit file.

Step 16b, after narrowing the selector: `fuzz_create_emitters` reached
`DONE` at 28,199 runs in 93 seconds, coverage 1,107 across 1,481
features from a 183-entry corpus. Not comparable with a pre-change run,
because the same corpus bytes now select different subformats.

`tools/ci/check-fuzz-targets.sh` exits 0 and reports: 49 fuzz targets
agree across `fuzz_targets/`, `Cargo.toml` and `coverage-fuzz.yml`;
FAST_TIER (23 targets) is a subset; 3 docs state the count; FUZZ_DEADLINE
matches the job's 480-minute timeout.

Step 16c, the differential arm, re-run by the management session at the
step's own recorded seed: 120 iterations at seed 20261219 in 58.7
seconds, 0 divergences, exit 0 with `INSTAR_REQUIRE_STRUCTURAL=1` set.
Structural counters: `create:compared x32`,
`create:no_pin_for_geometry x47`, `create_vmdk_split:compared x49`. The
split arm counted no `no_pin_for_geometry` at all, so every split draw
landed on a geometry the pin referees.

The picker's vmdk draw space, enumerated over 2,000 seeded draws by the
management session: `monolithicFlat` 102, `monolithicSparse` 94,
`streamOptimized` 91, `twoGbMaxExtentFlat` 103, `twoGbMaxExtentSparse`
101. All ten subformat-and-size pairs carry a structural shape, across
1M, 2G, 2049M, 4G and 5G in both split subformats; 21 GiB never
appears.

Suites: `test_helpers` 79 of 79 passed with 0 skipped, cross-checked
against 79 individual `... ok` lines so a lost worker could not hide
behind the totals block; the create and convert VMDK selections 72 of
72. `python3 -m unittest discover -s tools/ci -t tools/ci` goes from
360 tests with one failure to 364 with none. `make test-rust` reports
3,865 passed and 0 failed, which is phase 15's count unchanged.
`pre-commit run --all-files` exits 0 with 25 hooks Passed and no Failed
or Error line.

Mutation, re-run by the management session rather than read from the
report: dropping `twoGbMaxExtentFlat` from the picker's draw fails
three named tests -- `test_both_split_subformats_are_drawn_at_every_pinned_size`,
`test_the_single_file_subformats_are_still_drawn` and
`test_a_target_no_pin_describes_gets_no_structural_shape`. The fuzzer
was restored from a copy and confirmed byte-identical afterwards, never
with `git checkout`.

## Future work

- **A `convert` arm for the split subformats.** `op_convert`
  (`scripts/differential-fuzz.py:1497-1509`) draws only raw, qcow2 and
  vhdx, so no vmdk target is reachable through convert at all. The
  convert pins already exist (`_vmdk_convert`, `qemu_pins.py:234`), and
  the sibling-name normalisation the arm also needs is done here under
  decision 12, so what is left is the draw itself.
- **`sibling_placeholder()` in instar-testdata.** `_placeholder_for`'s
  docstring notes that the generator in
  `scripts/generate-baselines.py` keeps its own, looser rule and that a
  new multi-file subformat has to be taught both. Only the instar side
  is taught here, because the fuzzer compares two live runs and never
  reads a generated baseline; a baseline that records split `info`
  output would need the other half.
- **The host-side extent filename refusal.**
  `build_split_descriptor` documents three caller obligations
  (`src/crates/vmdk/src/lib.rs:502-525`) and
  `vmdk_flat_extent_path` is the named precedent for the first. Nothing
  fuzzes the host's refusal of a name holding `"`, CR or LF.
- **`fuzz_create_emitters`' re-parse cap.** `REPARSE_BUFFER_CAP` is
  16 MiB (`:52-62`), so the re-parse oracle is skipped for any image
  whose minimum file size exceeds it. That is deliberate, but it means
  the oracle never sees a large image's header.
- **`plan_vmdk_sparse_extent` is fuzzed by nothing.** Step 16b's review
  found it: `src/crates/create/src/vmdk_sparse.rs:195` is the per-extent
  metadata planner for split-sparse create, called from the guest
  operation at `src/operations/create/src/main.rs:1658`, with unit tests
  in `src/crates/create/src/vmdk_sparse/tests.rs` and no fuzz target
  reaching it. It is the same class of `MetadataPlan`-returning planner
  that `fuzz_create_emitters` covers for the other four, so a draw for it
  belongs in that target. This phase's decision 1 framed the split
  emitter as living only in the `vmdk` crate, which is true of the
  descriptor and not of the per-extent header metadata; a draw needs
  extent index, extent sectors and grain size decoded and an oracle
  chosen, which is its own step rather than a line in this one.

- **Per-arm structural counters.** Keying the vmdk arm apart from the
  vhdx one (step 16c) leaves the counters a two-format special case
  rather than a general scheme. A third format would want the key
  derived rather than written twice.

## Execution notes

Executed 2026-12-19 (AEDT), in the order the step table sets out, with
every step's work reviewed and committed by the management session.

The back brief was answered before any step ran, and every answer
matched what the plan proposed: the comparator's field set stays the
extent count, the extent names, the per-extent lengths and the sparse
header fields the pin records, with the raw descriptor text
deliberately excluded; the phase stays create-only with the convert arm
in Future work; step 16c runs at opus and high effort; and this session
may push the branch and open the pull request once the steps are done
and verified.

Gate 1 passed on the management session's own run of both targets, not
on the agent's report of them. Neither target hung and the round trip
held, so neither of the two outcomes that would have reshaped the phase
occurred. Figures in Measurements.

Step 16b's review turned up a gap the survey missed, and it qualifies
decision 1 rather than contradicting it: `plan_vmdk_sparse_extent`
plans the per-extent header metadata for split-sparse create and no
fuzz target reaches it, so the split emitter does not live only in the
`vmdk` crate as decision 1 implies. Recorded in Future work with the
reason it is not fixed here -- a draw for it needs its own decoded
options and its own oracle -- rather than widened into this step. Step
16b's own comment was corrected by the management session to say this,
because the agent's first version gave one reason for three refusals
that have two.

Before step 16c was briefed, checking a premise the plan did not state
found that the step could not have worked as written: the differential
create comparison normalises `qemu-img info` output on every iteration,
and the normaliser could not reduce a split extent's name to a
placeholder, so every split draw would have diverged on a temporary
directory path and nothing else. Gate 2 had already been answered on
the evidence then available, so the finding went to Mikal rather than
being settled here; he chose to teach the normaliser, which is decision
12. That widened the step to `tests/helpers/info_json.py`, which
fourteen test modules import and whose `FLAT_EXTENT_NAMES` table
`tests/test_create.py` and `tests/test_helpers.py` use directly, so the
existing `-flat` behaviour had to come through unchanged and those
suites were run for the step. `tests/test_convert.py` keeps a separate
table of that name and was deliberately left alone: it describes the
convert writer's choice of extent name, including path-bearing cases
the normaliser never sees, and that file does not import the helper.

Step 16c was committed as two commits rather than one. The halves live
in different files and answer to different decisions, and a reviewer of
a shared test helper should not have to read a 334-line fuzzer diff to
reach it.

Step 16c made three design choices its brief did not cover, and each
was checked against the tree before being kept. The pin helper that
requires a case to be build-independent refuses every split case,
because each has two version groups; the groups differ in the
descriptor alone, which is the one field decision 9 excludes, so the
step requires cross-group agreement on the compared fields instead.
That was verified independently of the step: all twenty split-shaped
pin cases differ on `descriptor` and on nothing else, so the substitute
keeps the helper's guarantee for the fields in use. Had the refusal
been accepted instead, the arm would have compared nothing while
reporting success. The step also found that an iteration chain draws
create up to four times into one directory, so a second split draw met
the first's extents and instar's deliberate refusal to overwrite a
derived extent was reported as an exit-code divergence on about four
per cent of iterations -- #838's shape, in new code -- and gave each
split draw a directory of its own, which was confirmed to leave every
other draw's path untouched. And it added the new divergence fields to
the fuzzer's own classification lists, keying the subformat as a shape
field so sparse and flat stay separate issues while the consistency
findings are per-iteration.

Step 16d renamed the test it rewrote, because the old name stated the
premise that had become false. It kept the test's reason and added the
positive assertion that the targets which should carry a shape do, so
it cannot pass vacuously against a picker that returns nothing
anywhere.

## Back brief

Before executing any step of this plan, back brief the operator on the
understanding of it. These points need an answer first:

1. **The compared field set (gate 2).** Decision 9 compares the extent
   count, names and per-extent lengths, plus the sparse header where
   the pin records one, and deliberately not the raw descriptor text.
   Agree, or compare the descriptor too and allowlist #964's `ddb.*`
   lines by issue number?
2. **Scope: create only.** The convert arm is deferred to Future work
   because `op_convert` draws no vmdk target and the info normaliser
   knows only `-flat` siblings. Agree, or is the phase too thin without
   it?
3. **Model and effort for 16c.** The table says opus at high effort
   against a 6,273-line script with three separate touch points. Fable
   is the alternative where a step must hold a whole subsystem at once.
4. **Whether this session may push and open the pull request.**
