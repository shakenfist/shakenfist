# Splitting the largest test modules phase 3: convert

## Status: Complete

## Prompt

Before responding to questions or discussion points in this document,
explore the instar codebase thoroughly. Read relevant source files,
understand existing patterns (the integration suite, `tests/helpers/`,
the CI guards in `tools/ci`), and ground your answers in what the code
actually does today. Do not speculate about the codebase when you could
read it instead. Flag any uncertainty explicitly rather than guessing.

This is phase 3 of [PLAN-test-module-split.md](/components/instar/plans/PLAN-test-module-split/),
which holds the target layout and the rules every move follows.

## Planning effort

High, as the master plan asks. The implementation is medium: the whole
split was rehearsed while this was written, and every guard passed.

## Scope

In:

- `tests/test_convert.py`, 8,518 lines and 65 classes, becomes the package
  `tests/test_convert/` with ten modules;
- everything keyed by the ids or path that change: Makefile selectors, two
  mutation harnesses, `tests/stestr-timing.txt`, `docs/testing/harness.md`
  and `tools/source-size-baseline`;
- the text in `tests/`, and the selector table in
  `docs/testing/running.md`, that the move makes false.

Out:

- any change to what a test does;
- the other pages, scripts and Rust comments that name the module, which
  phase 7 takes;
- two docstrings in `tests/test_adversarial.py`. See decision 6.

## What the survey found

Surveyed against `b3c7e539`. The master plan's description of the
mechanics was right, and nothing in this phase has shipped already. What
was out of date has been corrected there in the commit that adds this
file:

1. [#1235](https://github.com/shakenfist/instar/pull/1235) added a class
   and two tests after the master plan was written. `convert-qcow2` now
   selects 329 tests, not 327. `convert-vhd` still selects 50 and the
   nightly 6.
2. The target table did not place that class, or
   `TestStructuredOutputToADeviceNode`.

**What the design has to respect:**

- **The present `convert-vhd` selector finds nothing after the move.**
  `test_convert\.TestConvert.*Vhd` needs the class to follow the package
  name directly. The six ids written out in both the queue and nightly
  selectors match nothing either.
- **Module-level names do not cross modules.** `FLAT_EXTENT_NAMES` is used
  by one VMDK class, and the three `VHDX_FIXED_*` constants by one VHDX
  class. Only imports are shared.
- **No other file imports `test_convert`**, and it uses neither `__file__`
  nor its own name.
- **No guard is blind to a package.** Those that read `tests/` recurse, or
  learnt about packages in phase 1.
- **One comment stops being true.** `TestConvertDetectOnlyRefusal` says that
  `TestConvertDmgToRaw` is "below".
- **`tests/test_adversarial.py` has a human review mark**, which any edit
  discards. Nothing else this phase touches has one.

**The rehearsal.** A script made the whole split in a throwaway clone, as
one commit and again in the stages below. Both gave identical files. The
move checker passed with no `--expect-` option. The partition guard, the
module list, the size ratchet, flake8, the relocation and temporary-file
checks, the documentation links and the `tools/ci` tests all passed. The
integration suite was not run.

## Decisions

1. **The classes go where this table says.** The `TestConvert` prefix is
   dropped, except where a name is written in full. Classes keep their
   present order within a module.

   | Module | Lines | Classes |
   |--------|-------|---------|
   | `test_basic.py` | 670 | BasicQcow2ToRaw, Compressed, RawToRaw, SourceVirtualSize, Errors, RawToQcow2, RoundTrip, GuestMemorySize, DetectOnlyRefusal |
   | `test_backing.py` | 570 | BackingChain, ZeroFlagChain, ToQcow2BackingChain, Snapshot |
   | `test_qcow2_output.py` | 1,360 | ToQcow2CrossValidation, CompressedOutput, LargeCluster, LargeClusterOutput, ExtendedL2Output, `TestExtendedL2SparseOutput`, `TestExtendedL2NarrowIO` |
   | `test_manifest.py` | 600 | ManifestImages, ToQcow2ManifestRaw, CompressedManifestRaw, ToQcow2ManifestQcow2, CompressedManifestQcow2 |
   | `test_vmdk.py` | 1,160 | VmdkToRaw, VmdkFlatRejection, VmdkFlatChain, VmdkMultiExtent, VmdkFlatOutput, VmdkFlatExtentName, VmdkCompare, VmdkStreamOptimized, ToVmdk, ToVmdkCompressed, VmdkToQcow2Roundtrip, VmdkCheckOutput, VmdkGrainSize, and `FLAT_EXTENT_NAMES` |
   | `test_vhd.py` | 550 | VhdToRaw, VhdCompare, ToVhd, VhdCheckOutput, VhdToQcow2Roundtrip, VhdBlockSize |
   | `test_vhdx.py` | 830 | VhdxToRaw, VhdxCompare, ToVhdx, VhdxFixed, VhdxFixedLarge, VhdxCheckOutput, VhdxQemuStructure, VhdxBlockSize, VhdxSizeLimit, and the three `VHDX_FIXED_*` constants |
   | `test_read_only_inputs.py` | 1,320 | ParallelsToRaw, Qcow1ToRaw, VdiToRaw, DmgToRaw |
   | `test_luks.py` | 680 | EncryptedQcow2, LuksQcow2, NativeLuks, NativeLuksV2, LuksWrappedQcow2, LuksEncryptOutput |
   | `test_no_create.py` | 860 | NoCreate, `TestStructuredOutputToADeviceNode` |

   Lines are whole files from the rehearsal, headers included. The longest
   is under 1,500, so no module needs an entry in the size baseline.
2. **`TestStructuredOutputToADeviceNode` goes beside
   `TestConvertNoCreate`.** Half its tests use `-n`, its docstring explains
   itself by a test in that class, and one mutation harness names both.
3. **The `convert-vhd` selector becomes `test_convert\..*Vhd`.** The
   `convert-qcow2` job excludes `Vhd`, so this is the other half of that
   rule: a convert test lands in one job or the other whatever its module
   or class is called. Naming the two modules instead would leave the gap
   that `running.md` warns about, where a class with `Vhd` in its name but
   not after `TestConvert` runs in neither. It selects the same 50 tests.
4. **Four commits for the move, not ten.** The first turns the file into
   `test_convert/test_basic.py` and takes out VHD and VHDX with the
   selectors they need. The next three take out the rest by theme, until
   what remains is `test_basic.py`. Every commit passes the guards. Ten
   commits would rewrite the timing file and the baseline ten times, and a
   reviewer reads the finished files, not the steps.
5. **Text in `tests/` that the move makes false is corrected in a commit
   after it.** That is the "below" in `TestConvertDetectOnlyRefusal`, and
   the module docstring of `test_compare.py`. The move itself needs no
   exception; this commit needs `--expect-changed
   TestConvertDetectOnlyRefusal`.
6. **`tests/test_adversarial.py` is left alone.** Two class docstrings give
   the old path of `TestConvertVdiToRaw` and `TestConvertParallelsToRaw`.
   Correcting them would discard the operator's sign-off on 1,293 lines,
   and both class names can still be found by searching. Phase 7 records
   the choice: correct them when that file next changes for another reason.
7. **Two new tests keep no timing row.** #1235's tests have none today, and
   the refresh workflow adds them. This phase renames the 302 rows that
   exist.

The decision a reviewer is most likely to question is the third, because
it changes a rule as well as a name. The selection is proved equal, and the
selector has to change in any case.

## Steps

Sequential, in this phase's one worktree. Each step is one commit and runs
`pre-commit run --all-files` first. No step needs cargo, Docker or a built
`instar`.

Constraints for every brief:

- This is a move, so do not improve anything. Every moved statement,
  comment and docstring keeps its exact text. Do not retype code: move it
  with a throwaway script that copies line ranges found with `ast`. A
  comment above a statement moves with it.
- Each new module has a one-line docstring that says what it holds, then
  only the imports it uses, in the style and order of the present file.
- Add the module to ids: `test_convert.TestX` becomes
  `test_convert.<module>.TestX`. Keep `tests/stestr-timing.txt` in byte
  order.
- `docs/testing/harness.md` has one bullet for each module in "Test
  modules", in path order. Divide the wording of the present
  `tests/test_convert.py` bullet among them, and say what is missing from
  it.
- Do not use `--update` on the size ratchet. It lowers entries for files
  this change does not touch.
- Cite no plan phases outside `docs/plans/`. Leave the work uncommitted.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | medium | sonnet | none | Create `tests/test_convert/` with an `__init__.py` that holds one comment and no code. Move `tests/test_convert.py` into it: `test_vhd.py` and `test_vhdx.py` as decision 1 says, and all the rest, for now, in `test_basic.py`. In the Makefile, change `test_convert\.TestConvert.*Vhd` to `test_convert\..*Vhd` in both the `stestr list` and `stestr run` lines, and add `test_vhd\.` to the six ids in the queue selector and the same six in the nightly one. Give every other id its module: `FIXED_CONVERT` and the literal under it in `tools/mutate-differencing.sh`, `NO_CREATE` and `DEVICE` in `tools/mutate/output-integrity.sh`, and 302 timing rows. Those now in `test_basic` change again in a later step. Replace the baseline entry `8471 tests/test_convert.py` with one for `tests/test_convert/test_basic.py` at its actual length. Add the package's `__pycache__` to the Makefile's `clean-tests`. In `docs/testing/running.md`, correct the `integration-convert-vhd` row, and the sentence after the table about a class that neither convert job runs, which is no longer possible. Run `tools/ci/check-test-partition.sh`, `tools/ci/check-test-modules.py` and `tools/source-size-ratchet.py`. Subject: `Make the convert tests a package.` |
| 3b | medium | sonnet | none | Move the classes for `test_vmdk.py` and `test_read_only_inputs.py` out of `test_basic.py`, with `FLAT_EXTENT_NAMES` and its comment. Update the ids, the timing rows, the `harness.md` bullets and the baseline entry. Same checks as 3a. Subject: `Split out the VMDK and read-only convert tests.` |
| 3c | medium | sonnet | none | The same for `test_backing.py`, `test_qcow2_output.py` and `test_manifest.py`. The four `*Manifest*` classes that convert to qcow2 include two that subclass the other two, so all must arrive together. Subject: `Split out the qcow2 convert tests.` |
| 3d | medium | sonnet | none | The same for `test_luks.py` and `test_no_create.py`. `NO_CREATE` and `DEVICE` in `output-integrity.sh` get their final module. Remove the baseline entry: `test_basic.py` is now short enough to need none. Subject: `Split out the LUKS and no-create convert tests.` |
| 3e | low | sonnet | none | In `TestConvertDetectOnlyRefusal`, change "lives in TestConvertDmgToRaw below." to "lives in test_read_only_inputs.TestConvertDmgToRaw." In the module docstring of `tests/test_compare.py`, give the new module for the two classes it names. Leave `tests/test_adversarial.py` alone. Subject: `Correct two pointers to the moved convert tests.` |

After each commit the management session runs `tools/ci/check-moved-tests.sh`
itself. Its output for steps 3a to 3d, and again for the whole branch, goes
in the pull request.

## Risks and mitigations

- **Someone changes `tests/test_convert.py` on `develop` first**, as #1235
  did. Git may report a conflict, or may follow the rename and put the
  change in `test_basic.py` without a word. After any rebase, whoever does
  it lists `git log <old base>..origin/develop -- tests/test_convert.py`,
  places each change by decision 1, and runs the move checker against the
  new base.
- **The timing refresh, or the VMM split, lands first.** The refresh
  rewrites the timing file, and the VMM split's phase 3 edits both
  harnesses. Take the version on `develop` and add the module names again.
  The partition guard reports a harness id that matches nothing, and the
  move checker lists stale timing rows.
- **A test starts skipping.** The move checker does not run tests. The
  management session compares every test's outcome in the pull request's
  integration jobs with a recent run without this change, with the module
  name removed.
- **The integration suite cannot be run in the planning session**, which
  has no permission to build. CI on the pull request is the first run of
  the moved code.
- **The nightly selection is not run by a pull request.** The partition
  guard proves that it selects the same six tests, and the management
  session reads the first nightly run after the merge.

## Definition of done

- [x] `tools/ci/check-moved-tests.sh` passes over steps 3a to 3d with no
      `--expect-` option, and over the branch with only `--expect-changed
      TestConvertDetectOnlyRefusal`. It lists no stale timing row.
- [x] `tools/ci/check-test-partition.sh` passes, with 50 tests for
      `convert-vhd`, 329 for `convert-qcow2` and 6 for the nightly, or the
      counts `develop` then has.
- [x] `tests/test_convert.py` does not exist, and `tests/test_convert/`
      holds the ten modules in decision 1 and an `__init__.py` with no code.
- [x] No module in the package is over 1,500 lines, and
      `git grep test_convert tools/source-size-baseline
      tools/comment-block-baseline` finds nothing.
- [x] `git diff --stat origin/develop...HEAD -- tests/test_adversarial.py`
      is empty.
- [x] `git grep -nE 'test_convert(\\?\.)Test' -- Makefile tools/mutate*
      tests/stestr-timing.txt` finds nothing.
- [x] `python3 -m unittest discover -s tools/ci -t tools/ci` and
      `pre-commit run --all-files` pass.
- [x] On the pull request, every test in the integration jobs has the same
      outcome as in a recent run without this change.

## Back brief

Before executing any step, back brief the operator on your understanding of
this plan and how the work aligns with it. The gate is decision 1: where a
class goes is cheap to change now, and means a second move once reviewed
files exist.

## Execution notes

- 2027-01-01 (AEDT): the operator agreed to the layout in decision 1. They
  approved pushing and opening the pull request in advance, provided every
  item that can be checked locally passes. The last item needs that pull
  request's CI, so it is not ticked here.
- The branch was rebased before it was pushed, over
  [#1237](https://github.com/shakenfist/instar/pull/1237), which edits both
  mutation harnesses. The only conflict was the row in
  `docs/plans/index.md`. Nothing had changed in `tests/`, and every check
  above was run again after the rebase.
- The rehearsal's docstring for `test_manifest.py` claimed every image in
  the manifest. The classes take only the raw and qcow2 ones, and the
  docstring now says so.
- The heading "Convert Tests (`test_convert.py`)" in
  `docs/testing/harness.md` is left for phase 7 with the section under it.
- All 5,879 test outcomes in the pull request's four integration jobs
  ([run 53019516951](https://github.com/shakenfist/instar/actions/runs/53019516951))
  are the same as in
  [#1237](https://github.com/shakenfist/instar/pull/1237)'s
  ([run 52928221025](https://github.com/shakenfist/instar/actions/runs/52928221025)).
- The automated review's output did not match its schema, so its job failed
  and its findings were not checked. It reported no bug. Its documentation
  item is the heading above.
