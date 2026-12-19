# Multi-extent VMDK phase 15: integration tests

## Status: In progress

## Prompt

Plan phase 15 of
[`PLAN-multi-extent-vmdk.md`](/components/instar/plans/PLAN-multi-extent-vmdk/), invoked as
`/next-phase` with no argument and resolved from what this session had
been working on: it planned, implemented and landed phase 14 in the
same session. The phase's one-line intent asks for "Python integration
coverage for every new surface, including the structural comparator".
The survey found that sentence false in both halves, which is what
this plan is mostly about.

## Planning effort

Medium. The master plan calls phases 14, 15 and 17 mechanical
([`PLAN-multi-extent-vmdk.md:1212`](/components/instar/plans/PLAN-multi-extent-vmdk/)). That
judgement survives the survey for the test-writing work, which follows
patterns four merged phases already established, but one step is not
mechanical and is planned as such: hoisting the self-consistency
checks into the structural parser decides what "internally consistent"
means for a writer this plan built, and the master plan's own Future
work warned against guessing at that definition. Step 15a is briefed
at high effort for that reason.

## Scope

**In scope.** Closing the named gaps the survey found, and only
those:

* `instar compare` on split VMDK beyond the single fixture it covers
  today, including `vmdk-multi-flat`, which has no `compare` case at
  all.
* A multi-gigabyte split-flat image read as a *source*, which nothing
  does today.
* Assertions on the host-side refusals of `map` and `measure` for
  descriptor-driven sources, which are documented and tested by
  nothing, and which `TestMapBaselineSource` currently *skips in
  silence*.
* Hoisting the per-extent self-consistency checks out of the create
  and convert sparse suites into `tests/helpers/vmdk_structure.py`,
  so every caller of the parser gets them.
* Correcting the phase 15 intent at source, in the master plan and in
  `docs/plans/index.md`, since both halves of it are false.

**Out of scope.**

* **The structural comparator**, because it has existed since phase 1.
  See decision 2.
* **Wiring the VMDK parser into `scripts/differential-fuzz.py`.** That
  is phase 16's, explicitly, and the survey confirms the arm does not
  exist. See decision 2.
* **Re-commissioning coverage that already exists.** Create, convert,
  measure, check, resize-refusal, info and the read-side extent
  concatenation are all covered, several of them thoroughly. See
  decision 1 and the table below.
* **`instar map` on flat sources as a feature**, which the master plan
  already excludes twice
  ([`PLAN-multi-extent-vmdk.md:343`](/components/instar/plans/PLAN-multi-extent-vmdk/),
  [`:1389`](/components/instar/plans/PLAN-multi-extent-vmdk/)). This phase asserts the
  refusal; it does not lift it.
* **`measure` on a split *source* as a feature**, which is
  [#1110](https://github.com/shakenfist/instar/issues/1110). Same
  treatment: pin the refusal, do not lift it.
* **`info --ignore-quirks`**, which has no test coverage anywhere in
  the suite and is wider than this plan. It stays in Future work.

## What the survey found

The intent is four sentences and asserts little, which is why the
survey was briefed to establish what is true rather than to check what
it says. Both of its substantive claims are false.

### "Including the structural comparator" is false

`tests/helpers/vmdk_structure.py` is 590 lines and has existed since
phase 1, added as `3194a688`, "Add a structural VMDK parser for
tests." It holds `parse_vmdk` (`:477`), `summarise` (`:505`) and
`structural_diff` (`:570`), reads the descriptor embedded or
standalone, walks every extent in descriptor order, and parses each
sparse extent's VMDK4 header -- flags, capacity, grain size, `rgd` and
`gd` offsets, overhead, descriptor placement -- plus each extent's
actual file length. Its module docstring states the rationale phase
16's intent also states: `qemu-img info` cannot tell a correct extent
split from a wrong one.

It is already a differential oracle. `tests/helpers/qemu_pins.py:45-49`
imports five names from it, `_vmdk_structure` (`:824`) builds the
`structure` field of every sparse pin, and `tools/sweep-qemu-create.py`
compares those structures field by field across all 80 pinned qemu
builds. Phase 14 extended it to `monolithicSparse`. Six test modules
call `parse_vmdk` or its descriptor helpers directly.

There is one thing phase 1 intended and did not deliver. Its step 1b
brief required the parser to be importable the way
`scripts/differential-fuzz.py` imports helpers, and specified the
commit subject "Add a structural VMDK parser for tests **and the
fuzzer**"
([`PLAN-multi-extent-vmdk-phase-01-pin.md:189`](/components/instar/plans/PLAN-multi-extent-vmdk-phase-01-pin/)).
The landed subject drops "and the fuzzer", and so does the work:
`differential-fuzz.py:61` imports `helpers.vhdx_structure` only, has
`compare_vhdx_structure` (`:1361`) and no VMDK equivalent, and no file
under `scripts/` mentions `vmdk_structure`. That wiring is phase 16's
and this plan leaves it there.

### The surfaces are covered, most of them well

| Surface | Covered by | Thin? |
|---|---|---|
| create flat | `tests/test_create_vmdk_split_flat.py` (`:123`, `:232`) | No -- pins at all 80 version groups, extent lengths, the 64-extent ceiling, ceiling+1 refused with nothing written, zero size, pre-existing extent, `grain_size` refused |
| create sparse | `tests/test_create_vmdk_split_sparse.py` (`:296`, `:403`, `:589`, `:700`) | No -- byte-level geometry, live `qemu-img` read/check/convert, refusals |
| convert, both subformats | `tests/test_convert_vmdk_split_flat.py`, `tests/test_convert_vmdk_split_sparse.py` | No |
| measure (target side) | `tests/test_measure_vmdk_split.py` | No, for what it can assert: measure against what create and convert write |
| check | `tests/test_check_vmdk_split.py` (`:353`, `:453`, `:537`, `:583`) | No -- the best-covered surface, with damaged-input cases and agreement with pinned `qemu-img` builds |
| resize | `tests/test_check_vmdk_split.py:666` | Refusal only, which is all there is: qemu-img can resize no VMDK subformat at any pinned version |
| info | `tests/test_info_split_sparse.py`, `tests/test_convert.py:2514`, `tests/test_info_chain_sizes.py` | Adequate |
| read side, sparse | `tests/test_convert_split_sparse.py` (`:90`, `:159`, `:176`) | No -- four generated fixtures plus the 26-extent VMware image |
| **read side, flat** | `tests/test_convert.py:2478` | **Yes.** The only read of an existing split-flat image is `vmdk-multi-flat`, three extents totalling 1.5 MiB |
| **compare** | `tests/test_convert_split_sparse.py:159` | **Yes.** One fixture, `5g-boundary`. `vmdk-multi-flat` has none |
| **map** | nothing that asserts anything | **Yes, and worse than absent.** See below |
| **measure of a split source** | nothing | **Yes.** Refused host-side; #1110 owns the feature |

### `map` is skipped in silence

`instar map` and `instar measure` refuse a descriptor-driven source --
`monolithicFlat` or either `twoGbMaxExtent` subformat -- in a host-side
pre-check, `peek_is_vmdk_descriptor`, before the guest launches. The
refusal is documented at `docs/map.md:366-380` and is policy rather
than inability.

No test asserts it. Worse, `TestMapBaselineSource`
(`tests/test_map.py:314`) iterates every safe-tier fixture, so it
*does* reach the split fixtures, and then discards them under its own
skip category 4 -- "instar itself returns non-zero (instar may not
support the format yet -- feature gap, not regression)" -- while their
`qemu-img` baselines have rc 0. The suite therefore looks like it
covers `map` on these images and does not.

The consequence is narrower than it first appears, and the plan says
so rather than overstating it: a regression that made `map` *emit
wrong output* for a split source would still fail the baseline
comparison, because skip 4 fires only on a non-zero exit. What goes
unasserted is the refusal itself and its message -- so a change that
silently widened the pre-check, or degraded the error it renders,
would pass.

### The self-consistency gap, and the expiry of its deferral

The master plan's Future work
([`:1391`](/components/instar/plans/PLAN-multi-extent-vmdk/)) records that
`vmdk_structure.py` never relates an extent line's declared sector
count to the sparse header's capacity, or to a flat extent's file
length, so an image whose descriptor and extents disagree parses
cleanly and is caught only if the image it is compared against happens
to be right. The survey confirms it: `_parse_extent` (`:452-474`)
records those fields and relates none of them, and never checks
`flat_offset_sectors` against anything.

That entry defers the work to "the phases that use the parser as an
oracle (10, 11 and 16)" -- a list that omits 15 -- because "what
counts as internally consistent is a property of the writer those
phases build, and a refusal added now would be guessing at it".

Phases 10 and 11 addressed it, but test-locally rather than in the
helper: `geometry_of` in
`tests/test_create_vmdk_split_sparse.py:244` asserts `rgd`, `gd` and
overhead against the arithmetic from capacity and grain, and
`assert_the_geometry_is_the_header_it_wrote` in
`tests/test_convert_vmdk_split_sparse.py:312` asserts
`extent.sectors == header.capacity_sectors` at `:335`, plus flags,
entries per table and directory-to-table addressing. Neither lives in
the parser, so the fuzzer and every other `parse_vmdk` caller gets
none of it.

### Run classification

The intent's advice -- check "Ran: N" rather than trusting a green
exit -- is superseded. `tools/ci/check-stestr-run.sh` exists, has its
own tests at `tools/ci/test-check-stestr-run.sh`, is called from
`.github/workflows/functional-tests.yml` at `:1390`, `:1609` and
`:1691`, and is documented at `docs/development/conventions.md:473`
and `docs/testing/running.md:650`. It refuses a run with the
`Length too long` shape, an `inprogress` test with no elapsed time, a
lost worker, a `Ran:` count below the selection count, and an
all-skipped run. "Ran: N" catches one of those five.

The survey found nothing in the split tests that generates an
attachment near the 4 MiB limit; they mostly compare hashes and field
lists, and `test_convert.py:2501` documents avoiding huge byte-string
comparisons. It could not measure whether a *failure* message could
exceed it, which is a real residual and is listed as a risk.

### Fixtures

Split-sparse fixtures are stored in the `instar-testdata` clone under
`custom/format-coverage/`, generated by
`scripts/create-vmdk-split-testdata.sh` against the static 10.2.0
build; split-flat images are generated at test time by
`tests/helpers/vmdk_split.py:32`, `split_flat_image(qemu_img, size,
workdir)`, because a flat extent is a full-length sparse file and
git-LFS stores holes as bytes. That helper has no caller outside its
own unit tests, which is why the large split-flat read gap is cheap to
close. Multi-gigabyte images are cheap in general here because the
extents are sparse, and the create tests already use 5G, 21G and the
64-extent ceiling without large files.

There is no marker, tier or slow-test mechanism in `tests/base.py`;
selection is by stestr regex in the `Makefile`, and
`test-container-core` excludes only `test_convert.`, `test_compare.`
and `test_info_malicious`, so every `test_*_vmdk_split*` module lands
on `integration-core`. `check-test-partition.py` asserts every test is
claimed by some job.

### Corrections made at source in the planning commit

* The phase 15 intent ([`:1141`](/components/instar/plans/PLAN-multi-extent-vmdk/)) rewritten:
  the comparator exists, the surfaces are covered, the gaps are the
  five named above, and run classification goes through
  `check-stestr-run.sh`.
* The phase 15 row in [`index.md`](/components/instar/plans/index/) given a description that
  matches what the survey found.
* The Future work entry at [`:1391`](/components/instar/plans/PLAN-multi-extent-vmdk/)
  amended to record that phases 10 and 11 discharged it test-locally,
  and that phase 15 hoists it.

## Decisions

1. **Do not re-commission coverage that exists.** The intent's "every
   new surface" would re-specify work phases 1, 3, 5, and 10 to 14
   already did, across eleven test modules. The phase closes the five
   named gaps instead. This is the decision that shrinks the phase,
   and the table above is its evidence.

2. **The structural comparator is a correction, not a deliverable,
   and the fuzz wiring stays with phase 16.** The parser exists, is
   used as a differential oracle across 80 qemu builds, and is cited
   by name in three merged phase plans. The only unbuilt half is the
   `compare_vmdk_structure` arm in `differential-fuzz.py`, which
   phase 16's intent asks for in its own words and which needs the
   fuzzer's option picker, not a test file. Phase 15 would have to
   build half of phase 16 to claim it.

3. **Hoist the self-consistency checks into the helper, in this
   phase.** See "the contestable decision" below.

4. **Assert the `map` and `measure` refusals rather than lifting
   them.** Both are documented policy with reasons; lifting either is a
   feature with an owner (#1110 for measure, and the master plan's
   own exclusion for map). A test that pins today's refusal is not
   pre-empting the fix -- it makes the fix a deliberate change to a
   stated expectation rather than a silent behaviour shift. The test
   names #1110 in its docstring so whoever lands that feature finds
   the assertion that must change.

5. **Make the `map` skip explicit instead of removing it.**
   `TestMapBaselineSource`'s skip 4 is correct in general: it exists so
   a format instar does not yet support does not read as a regression.
   The fix is not to delete the category but to stop the split
   fixtures reaching it -- assert their refusal in a test of its own,
   so the behaviour is pinned somewhere, and leave the baseline
   sweep's skip alone. Removing skip 4 would turn every genuine
   feature gap in the suite into a failure.

6. **Close phase 14's unfiled Future work entry here rather than
   filing an issue for it.** Phase 14 recorded that `vmdk-multi-flat`
   has no `compare` coverage and that `TestCompareSplitSparse` covers
   one fixture, with no issue number against it -- so it exists only as
   plan prose and would vanish if the plan were retired. It is
   squarely this phase's subject matter, and closing it costs less
   than filing it.

7. **Generate the large split-flat source, do not store it.**
   `split_flat_image` already does this against a pinned build, and
   the testdata generator's own header records why no split-flat
   fixture is stored: git-LFS stores a flat extent's holes as bytes.

### The contestable decision

Decision 3 is the one a reviewer should argue with. The master plan's
Future work assigns the self-consistency check to "phases 10, 11 and
16", and 15 is not in that list, so taking it here is taking work the
plan gave to someone else.

I think the deferral's stated precondition has expired. The reason
given for deferring was that internal consistency "is a property of
the writer those phases build, and a refusal added now would be
guessing at it". Phases 10 and 11 have now built that writer and, more
to the point, have *defined* the property in their own test-local
assertions -- `extent.sectors == header.capacity_sectors`, the
directory-to-table addressing, overhead against the arithmetic. There
is nothing left to guess: the definition exists in two places, written
twice, and hoisting it is de-duplication rather than invention.

The positive argument is about who should consume it. Phase 16 is
fuzzing work, and the fuzzer has no per-test assertions -- a divergence
arm is all it can express -- so if the check reaches the helper only
in phase 16 it arrives shaped by one consumer that cannot assert
anything else. Test infrastructure is phase 15's subject; phase 16
should find it ready.

The counter-argument I cannot dismiss is that phase 16 then inherits
an API it did not shape, and if the fuzzer wants a different
granularity -- per-extent findings rather than a single verdict -- it
will have to change a function three test modules by then depend on.
Step 15a's brief mitigates this by requiring the check to be a new,
opt-in function that leaves `parse_vmdk`'s behaviour untouched, so
phase 16 can add a second entry point rather than reshape this one.
It does not eliminate the risk.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|---|---|---|---|---|
| 15a. Hoist self-consistency into the parser | High | Opus 5 | Shared worktree | Add an opt-in internal-consistency check to `tests/helpers/vmdk_structure.py`. **Do not change `parse_vmdk`'s behaviour or signature**: three test modules and `tests/helpers/qemu_pins.py` depend on it, and `qemu_pins` builds every sparse pin's `structure` through it, so a parser that started refusing images would break the 80-build sweep. Add a separate function returning a list of human-readable findings, empty when consistent, in the shape `structural_diff` already uses (`:570`). The rules to implement are drawn from the ones phases 10 and 11 already wrote test-locally -- read both, and do not invent a third definition -- but the union is not the answer, because it mixes two kinds of rule. Gate 1 established that the grain directory arithmetic (`rgd` at sector 21, and `gd` and overhead from capacity and grain) is parity with what qemu-img and instar write, not a property of a valid VMDK: the 26-extent VMware fixture has flags 3 and `sectors == capacity_sectors` but puts `rgd` at 1, `gd` at 510 and overhead at 1024, because qemu reserves sectors 1 to 20 for the embedded descriptor and VMware does not. Hoisting it would report false findings against an image this phase points `compare` at, so the arithmetic stays in the create suite and `geometry_of` and `sparse_geometry` keep their names and their home. Hoist only what holds for any writer: `geometry_of` in `tests/test_create_vmdk_split_sparse.py:244` (rgd, gd and overhead against the arithmetic from capacity and grain) and `assert_the_geometry_is_the_header_it_wrote` in `tests/test_convert_vmdk_split_sparse.py:312` (`extent.sectors == header.capacity_sectors` at `:335`, flags, entries per table, directory-to-table addressing). Add the two rules the Future work entry names and neither suite has: a flat extent's declared sectors against its actual `file_length`, and `flat_offset_sectors` against the file. Add the two neighbours that entry also covers, both rules about malformed input that no writer produces: a start offset carried on an extent kind other than `FLAT`, and a `ZERO` extent that carries a filename, which the parser opens and measures today as though it held data. Then re-point both test-local helpers at the new function so the rules live in one place, keeping any assertion that is genuinely local to its suite. Unit tests in `tests/test_vmdk_structure.py` (424 lines, 6 classes -- follow its shape) must cover each rule firing and not firing, constructing inconsistent images by editing a descriptor or truncating an extent in a scratch directory rather than by hand-writing headers. Stdlib only, no import from `tests/base.py` -- the module must stay importable the way `scripts/differential-fuzz.py:41-47` imports helpers, because phase 16 will. Single quotes, 120 columns, trailing whitespace trimmed. Commit subject: `Check a VMDK image against itself.` |
| 15b. The compare and large-flat-read gaps | Medium | Opus 5 | Shared worktree | Two gaps, both in Python integration tests. (1) Widen `TestCompareSplitSparse` (`tests/test_convert_split_sparse.py:159`) past its single `5g-boundary` fixture to the other stored split-sparse fixtures, and add a `compare` case for `vmdk-multi-flat`, which has none at all -- this closes phase 14's Future work entry that has no issue number. Follow the class's existing shape and its `_SplitSparseBase` setup. (2) Add a read of a multi-gigabyte split-flat image as a *source*, which nothing does today: the only existing-image flat read is `tests/test_convert.py:2478`, three extents totalling 1.5 MiB. Generate it with `tests/helpers/vmdk_split.py:32`, `split_flat_image(qemu_img, size, workdir)`, which runs a pinned `qemu-img create` and cleans up after itself, and **do not add a stored fixture** -- `scripts/create-vmdk-split-testdata.sh`'s header records that git-LFS stores a flat extent's holes as bytes. Size it so it crosses the 2 GiB extent boundary at least twice. Assert what instar reads back against `qemu-img`, not against a hand-computed expectation. Keep failure messages small: compare hashes and field lists, never multi-megabyte byte strings (`test_convert.py:2501` documents why). Record each new test's runtime from the stestr output in the report. Commit subject: `Compare and read split VMDK images.` |
| 15c. Pin the map and measure refusals | Medium | Opus 5 | Shared worktree | Assert the host-side refusals that nothing tests. `instar map` and `instar measure` refuse a descriptor-driven source (`monolithicFlat` or either `twoGbMaxExtent` subformat) in `peek_is_vmdk_descriptor` before the guest launches; it is documented at `docs/map.md:366-380` and is policy, not inability. Add tests asserting, for both commands and for at least one flat and one sparse split fixture, that the exit is non-zero and that the rendered message names the descriptor and points at `qemu-img` -- read `docs/map.md` for what the message promises and assert against that, not against a string you invent. **Do not touch `TestMapBaselineSource`'s skip category 4** (`tests/test_map.py:314`): it exists so an unsupported format does not read as a regression, and removing it would turn every feature gap in the suite into a failure; the point of this step is that the behaviour is pinned somewhere else instead. Name [#1110](https://github.com/shakenfist/instar/issues/1110) in the measure test's docstring, because that issue will lift the measure refusal and whoever lands it must find this assertion. Then register any new test module in `docs/testing/harness.md` (see its entry for `tests/test_vmdk_structure.py` at `:866` for the form) and confirm `tools/ci/check-test-partition.py` still passes, since it asserts every test is claimed by a job. Commit subject: `Pin the split VMDK map and measure refusals.` |

Steps run **in sequence**, not in parallel: all three write Python
into one shared worktree and each runs `pre-commit run --all-files`,
which two concurrent steps would trip over. 15a runs first because
15b's assertions may use the function it adds.

## Gates

1. **Before 15a edits anything**, it reports the union of the two
   test-local rule sets it found and the two new rules, as a list, for
   the management session to check against `vmdk_structure.py`'s
   existing fields. A hoist that quietly drops one of phase 10's or
   phase 11's assertions is the failure mode, and it is cheap to catch
   here and expensive to find later.
2. **Before 15b runs**, agree the size of the generated split-flat
   image, because it is the one number in this phase that moves CI
   cost on the longest job. See the risk below.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| **Test runtime on the longest job.** The split modules already cost about 650 s in `integration-core` (`test_convert_vmdk_split_sparse` 303 s, `test_convert_split_sparse` 155 s, `test_convert_vmdk_split_flat` 104 s, `test_measure_vmdk_split` 56 s, `test_create_vmdk_split_sparse` 30 s, from `tests/stestr-timing.txt`). More `compare` cases and a multi-GiB flat read add to exactly that job. | Gate 2 fixes the image size before the step runs. Each step reports the measured runtime of every test it adds, and the management session compares the total against the figures above before committing. Generated images stay sparse, so size costs time rather than disk. |
| **A failure message over 4 MiB kills a stestr worker and the run still exits 0.** The survey could not rule this out for a failing comparison on a multi-GiB image. | Both test steps are briefed to compare hashes and field lists rather than byte strings. Classification is by `tools/ci/check-stestr-run.sh`, never the totals block, which prints `Failed: 0` for a run that lost a worker. |
| **The hoist drops an assertion.** Two test-local rule sets merged by hand into one function is exactly where a rule goes missing, and the suites would still pass if the hoisted function silently checked less. | Gate 1 reviews the rule list before the edit. Mutation-check the hoisted function per the master plan's "mutation-check the guards" rule: break each rule in turn and confirm a test fails. |
| **Pinning a refusal that #1110 will lift.** The measure test must change when that issue is fixed. | Accepted deliberately (decision 4), with the issue named in the test docstring. A test that must be edited by a feature is the normal cost of pinning behaviour; a silent change is worse. |
| **Phase 16 inherits an API it did not shape.** | 15a adds an opt-in function and leaves `parse_vmdk` alone, so phase 16 can add an entry point rather than reshape this one. Stated in the contestable decision rather than treated as solved. |
| **Running the suite here takes the host down.** `make test-ci` and `make test-integration` cause sparse-image page-cache pressure that kills this machine (#996). | Every step runs the touched test classes only, and CI runs the suite. This is in each brief. |

## Definition of done

1. `tests/helpers/vmdk_structure.py` has a function that reports an
   image's internal inconsistencies, and `parse_vmdk`'s signature and
   behaviour are unchanged -- verified by `git diff` on that function
   and by the 80-build sweep still passing.
2. Every rule in `geometry_of`
   (`tests/test_create_vmdk_split_sparse.py:244`) and
   `assert_the_geometry_is_the_header_it_wrote`
   (`tests/test_convert_vmdk_split_sparse.py:312`) is either in the
   hoisted function or still asserted in its own suite; none has
   disappeared. Checked by listing both sets before and after.
3. The hoisted function also checks a flat extent's declared sectors
   against its `file_length`, `flat_offset_sectors` against the file, a
   start offset on an extent kind other than `FLAT`, and a `ZERO`
   extent carrying a filename -- the four rules the Future work entry
   names and no suite had.
4. Breaking each hoisted rule in turn makes a test fail, and the
   failing test is the one that targets that rule. Script path
   recorded in the plan.
5. `instar compare` is asserted on more than one split-sparse fixture,
   and on `vmdk-multi-flat`.
6. A split-flat image larger than 4 GiB is read as a source by at
   least one test, and no new stored fixture was added to
   `instar-testdata`.
7. `instar map` and `instar measure` each have a test asserting a
   non-zero exit and a message naming the descriptor, for at least one
   flat and one sparse split source.
8. `tests/test_map.py`'s skip category 4 is unchanged -- verified by
   `git diff tests/test_map.py`.
9. The measure refusal test names #1110 in its docstring.
10. Every new test module appears in `docs/testing/harness.md`, and
    `tools/ci/check-test-partition.py` exits 0.
11. Each touched test module runs under stestr with `Ran:` matching
    the selection and `tools/ci/check-stestr-run.sh` exiting 0 -- the
    exit code of the run alone is not evidence.
12. The runtime each step adds is measured and recorded in
    *Measurements*, and the split modules' total is compared with the
    650 s baseline above.
13. `pre-commit run --all-files` exits 0, with new files `git add`ed
    first, since the hook is blind to untracked files.
14. No added line outside `docs/plans/` cites a plan phase, step or
    decision number.
15. The phase 15 intent in the master plan and the `index.md` row
    state what the survey found, and the Future work entry at `:1391`
    records that phases 10 and 11 discharged it test-locally.
16. `make test-rust` still passes with the same count as phase 14's
    3,865, since this phase changes no Rust.

## Measurements

Measured during execution on 2026-12-18 (AEDT), on this host.

**What the phase added.** The three new or widened cases cost about 28
seconds, all of it on `integration-core`:

```
TestCompareMultiFlat                      0.3 s
TestCompareSplitSparse (3 images)        17.0 s   was one image at ~6 s
TestReadGeneratedSplitFlat               16.9 s
TestMapRefusesVmdkDescriptor (3 tests)  }
TestMeasureRefusesVmdkDescriptor (2)    }  0.015 s together
```

The refusal module is effectively free because it refuses before the
guest launches, which is the behaviour it exists to pin. The 33 GiB
image was measured into the compare class and left out: it cost 44 s of
the class's 61 s, against 17 s for the other three together.

**Runs, each classified with `tools/ci/check-stestr-run.sh` rather than
the totals block.** Every one reported "no worker lost" and exit 0:

```
test_vmdk_structure + test_create_vmdk_split_sparse
  + test_qemu_create_pins                78 of 78 executed, 0 skipped
test_convert_vmdk_split_sparse           10 of 10 executed, 0 skipped
test_convert_split_sparse                 7 of 7  executed, 0 skipped
test_vmdk_descriptor_refusal              5 of 5  executed, 0 skipped
```

Nothing skipped anywhere, which also means the fixture-missing skip the
refusal module inherits from the split suites did not fire.

**The pin is unaffected.** `tools/sweep-qemu-create.py --check` over the
whole matrix: `80 versions x 57 cases match` in 64.5 s at `--jobs 4`,
exit 0. That is the check that matters for the hoist, because
`summarise` serialises `Extent.as_dict()` straight into the pin, so a
field added or a refusal introduced in the parser would have shifted
every pinned sparse structure across eighty builds.

**Mutation check of the hoisted rules.** 29 mutants, 28 killed and one
survivor expected and recorded as equivalent: the bounds check before a
directory read, which only avoids a large read, because the read
bounds-checks as well. Each mutant ran under `timeout`, was restored
from a copy rather than with `git checkout`, and the file was confirmed
byte-identical afterwards. The script is `mutate.py` under this
session's scratch directory, with its output in `run2.txt`, so the
durable record is here rather than in the path. Two results are worth
naming: "directory first entry zero disabled" and "last table inside the
file disabled" are each killed by exactly the test written for them, and
"padding is looked at" is killed too, so a later change that
reintroduced the zeroed-padding rule the VMware fixture disproves would
fail rather than pass.

**`make test-rust`:** 3,865 passed, 0 failed, across 85 `ok` blocks --
the same count as phases 13 and 14, as expected for a phase that
changes no Rust.

The baseline, from
`tests/stestr-timing.txt` on `origin/develop` at `3d74551a`:

```
test_convert_vmdk_split_sparse   303 s
test_convert_split_sparse        155 s
test_convert_vmdk_split_flat     104 s
test_measure_vmdk_split           56 s
test_create_vmdk_split_sparse     30 s
                                 -----
                                 648 s  in integration-core
```

## Future work

* Wiring `tests/helpers/vmdk_structure.py` into
  `scripts/differential-fuzz.py` as a `compare_vmdk_structure` arm,
  with the split subformats and their options drawn by the picker.
  Phase 16's, and the half of phase 1's step 1b that its commit
  subject dropped.
* `info --ignore-quirks` has no test coverage anywhere in the suite.
  Already recorded in the master plan's Future work; this phase does
  not change it.
* `instar map` and `instar measure` on descriptor-driven sources as
  features, rather than refusals: the master plan excludes map
  ([`:343`](/components/instar/plans/PLAN-multi-extent-vmdk/),
  [`:1389`](/components/instar/plans/PLAN-multi-extent-vmdk/)) and
  [#1110](https://github.com/shakenfist/instar/issues/1110) owns
  measure.
* The split create and convert suites enforce a refusal vocabulary,
  `FORBIDDEN_IN_REFUSALS` at
  `tests/test_create_vmdk_split_flat.py:71`, which bans `\byet\b`
  among other things, on the reasoning that a refusal should say what
  is so rather than promise a roadmap. Both messages this phase pins
  say "not yet supported", so the convention and the shipped `map` and
  `measure` refusals disagree. The messages are out of this phase's
  scope -- lifting either refusal is a feature, and
  [#1110](https://github.com/shakenfist/instar/issues/1110) will
  rewrite the `measure` one when it lands -- so the disagreement is
  recorded rather than resolved ([#1125](https://github.com/shakenfist/instar/issues/1125)), and the refusal tests assert substance
  instead of applying the tuple.
* Whether a failing comparison on a multi-gigabyte split image can
  produce a subunit attachment over 4 MiB is unmeasured. The tests
  here are written to avoid it rather than to find out.

## Execution notes

To be filled in during execution.

**The back brief, 2026-12-18 (AEDT).** All four questions answered in
one pass.

1. *Decision 3, the hoist.* Step 15a runs as planned. The alternative
   offered was to drop it and leave the rules to phase 16, honouring
   the Future work entry's own list; Michael chose to take it here.
2. *Step 15a's model.* Opus 5 at high effort, as the step table says,
   rather than the Fable 5.2 alternative that was offered.
3. *Gate 2, the split-flat image size.* Over 4 GiB, crossing the 2 GiB
   extent boundary twice, so there are three extents and the last is
   partial. The cheaper two-extent option and an 8 GiB option were both
   declined.
4. *Pushing.* This session may push the branch and open the pull
   request once the steps are committed and the definition of done has
   been run.

**Gate 1 reshaped step 15a, 2026-12-18 (AEDT).** The step was briefed
to hoist the union of the two test-local rule sets. Gate 1 found the
union unsafe, and the plan is corrected at source above. Measuring the
26-extent VMware fixture `osboxes-vmdk-split-sparse` through the
shipped parser gave flags 3, `sectors == capacity_sectors` and 512
entries per grain table on every extent -- all writer-agnostic -- but
`rgd_offset_sectors` 1, `gd_offset_sectors` 510 and
`overhead_sectors` 1024, against qemu's 21 and its computed pair,
because qemu reserves sectors 1 to 20 for the embedded descriptor and
VMware does not. So the directory arithmetic is writer parity and
stays in the create suite, where phase 10 put it; the directory
addressing rule was reframed to check that each directory's entries
ascend contiguously from its own first entry rather than from qemu's
formula; the flags check became a precondition that skips the
sparse-layout rules on a streamOptimized image rather than a rule that
fails on one; and the flat-span rule became a bound, a finding only
when the file is shorter than the extent claims, because equality is
writer parity that `tests/test_vmdk_structure.py` already asserts.
Without the gate this would have landed as false findings against a
fixture step 15b reads.

A third ruling of mine did not survive the data either, and the step was
right to overturn it. I had kept "entries past the last table are zero"
in the hoisted directory rule; it fails on every one of the VMware
fixture's 26 extents. Each directory needs 127 tables and has 128
slots, and the padding slot continues the stride rather than being
zeroed -- 510 in the redundant copy, which is 2 + 127 * 4, and 1019 in
the primary, which is 511 + 127 * 4 -- so VMware addresses one table
more than the capacity needs. qemu zeroes it, which makes zeroed
padding writer parity like the arithmetic, and it stays in the create
suite's local `assert_directory_addresses_its_tables`. The stride check
itself is writer-agnostic and was kept, together with two additions the
step made beyond the ruling: a directory's first entry must be non-zero,
and its last table must end inside the file.

Two parser defects surfaced at the same gate and are reported by the
new rules rather than fixed in the parser, whose behaviour this step
must not change: `_parse_extent` passes a start offset through for
every extent kind, so the `Extent` docstring's "is None for every
other kind" was false and is corrected, and a `ZERO` extent carrying a
filename is opened and measured as though it held data.

**Step 15c was sent back once, 2026-12-18 (AEDT).** Its first draft
built the test sources with `instar create` rather than from the stored
fixtures, and said in its module docstring that `create` "writes a split
image entirely on the host". `docs/create.md:17` says the opposite for
the sparse subformat: twoGbMaxExtentSparse is the one create where the
host and the guest each write part of the same image. So a host-side
pre-check, which refuses before any guest launches, was being handed an
input that needed a guest to exist, and a regression in `create` would
have failed a module named for descriptor refusals. The step's stated
reason -- avoiding a testdata dependency -- bought nothing, because the
Makefile's core target excludes only `test_convert.`, `test_compare.`
and `test_info_malicious`, so the module lands on `integration-core`,
which is the job that has the testdata clone. It now reads the stored
`vmdk-multi-flat` and `vmdk-split-sparse-5g` fixtures, which is also the
more honest test: a foreign descriptor is what a user points these
commands at.

**Step order and the build, 2026-12-18 (AEDT).** The three steps run in
sequence as planned, and the `instar` binary is built before 15b rather
than before 15a: 15a's tests exercise the structural parser against
`qemu-img`-written images and need no instar binary, while 15b and 15c
drive instar itself. The build shares `target/` with `pre-commit`'s
clippy hook, so the two are never run at the same time.

**Phase 14 closed out, 2026-12-18.** Merged as `3d74551a`
(PR [#1120](https://github.com/shakenfist/instar/pull/1120)). Three
commits landed on its branch after the phase plan was written, in a
review round: `7c8c7e9a` made `--check` report a pinned version with
no build as a difference, so a partial testdata clone can no longer
pass, and moved the workflow step after the core suite's truncation
check; `eebe4248` dropped the path filter and the stale six-minute
figure from the master plan and the index, corrected the sweep cost to
about 104 s, and added an `if: always()` scratch cleanup; `0cf947c5`
fixed a `SyntaxError` in `tools/ci/check-vmdk-sparse-geometry.py`, an
apostrophe inside a single-quoted f-string, which had broken the CI
tooling job. The phase 14 plan's own 62.9 s figures and its
path-filtered back brief were left as they stand: they are a verbatim
measurement transcript and the question as it was put before any step
ran, and the forward-facing documents were corrected instead.

## Back brief

Before any step runs:

1. **Decision 3: should the self-consistency hoist happen in this
   phase at all?** The master plan's Future work gives it to phases
   10, 11 and 16, and I am taking it here on the argument that the
   deferral's stated precondition -- not knowing what internal
   consistency means for this writer -- expired when phases 10 and 11
   defined it in their own assertions. The alternative is to leave
   15a out, close only the four test gaps, and let phase 16 hoist the
   rules when the fuzzer needs them.
2. **Step 15a's model.** The table says Opus 5 at high effort. This is
   the phase's one judgement-heavy step and the kind you have wanted
   to try Fable on. Happy to run it as Fable 5.2 instead.
3. **Gate 2: how large should the generated split-flat source be?** I
   propose something over 4 GiB so it crosses the 2 GiB extent
   boundary twice. It is sparse, so the cost is runtime on the
   longest CI job rather than disk.
4. **Does this session push and open the pull request?** As with phase
   14, I will not do either without being asked in this session.
