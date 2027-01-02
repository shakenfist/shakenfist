# Splitting the largest test modules

## Status: In progress

## Prompt

Before responding to questions or discussion points in this
document, explore the instar codebase thoroughly. Read relevant
source files, understand existing patterns (VMM structure, guest
operation layout, shared crate conventions, call table ABI,
format parsing, test infrastructure), and ground your answers in
what the code actually does today. Do not speculate about the
codebase when you could read it instead. Where a question touches
on external concepts (QCOW2, VMDK, VHD/VHDX, LUKS, KVM, virtio,
disk image formats), research as needed to give a confident
answer. Flag any uncertainty explicitly rather than guessing.

Consult `ARCHITECTURE.md` for the overall system structure
(host VMM, KVM guest, call table, device emulation).
Consult `AGENTS.md` for build commands, project conventions,
code organisation, and the security model summary. Consult
`docs/` for format-specific documentation (`docs/qcow2/`,
`docs/raw/`, etc.) and `docs/commentary/` for architectural
decisions and design rationale.

The operator asked on 2026-12-28 for a master plan to split the largest
integration test modules, so that they can be reviewed for the 0.4.0
release. [#1223](https://github.com/shakenfist/instar/issues/1223) tracks
the problem. The survey below was made that day against `2dc7946f`. No test
has moved.

<!-- shared-block: plan-file-conventions v3 -->
Plan file conventions (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-file-conventions.md`):

- All planning documents live in `docs/plans/`.
- A phase is planned in detail either in a file of its own or as a
  prose section of the master plan. Both are allowed, and a
  repository that prefers sections says so once, in a paragraph
  above the table in `docs/plans/index.md`, rather than in every
  plan. A phase file is named for its master plan, sits in the same
  directory as it, and appends `-phase-NN-descriptive` before the
  `.md` extension.
- Either way the master plan tracks every phase, in order, in one
  table under its Execution section. `Merged` is last, and the push
  audit is the last row, for the reasons given in
  `plan-push-audit-phase`. The `Plan` column names the phase file,
  so it is present with phase files and absent with sections --
  there is no file to name:

  | Phase | Plan | Status | Merged |
  |-------|------|--------|--------|
  | 1. Schema migration | PLAN-thing-phase-01-schema.md | Not started | |
  | 2. Public API | PLAN-thing-phase-02-api.md | Not started | |
  | 3. Push audit | - | Not started | |

  Or, where the phases are sections and there is no file to name:

  | Phase | Status | Merged |
  |-------|--------|--------|
  | 1. Schema migration | Not started | |
  | 2. Public API | Not started | |
  | 3. Push audit | Not started | |

  A plan that tracks its phases in prose alone, with no table,
  records each landing as the `Merged:` line in that phase's own
  section, which is the form `plan-push-audit-phase` describes.
  Where `plan-phase-landing` says `Merged` cell, that line is the
  cell.

- One commit per logical change, and at minimum one commit per
  phase. Unrelated changes are not batched into a single commit.
  Each commit is self-contained: it builds, passes tests, and has
  a message explaining what changed and why.
<!-- shared-block-end -->

## Situation

Five integration test modules are too long to review. Human review is
recorded per file, so a reviewer signs off on all of one or none of it,
and any edit withdraws the sign-off. None of the five has been
reviewed. Sizes at `2dc7946f`:

| Module | Lines | Classes | Commits in 90 days |
|--------|-------|---------|--------------------|
| `tests/test_convert.py` | 8,471 | 64 | 27 |
| `tests/test_differencing.py` | 5,182 | 25 | 40 |
| `tests/test_create.py` | 3,806 | 20 | 38 |
| `tests/test_resize.py` | 2,904 | 17 | 29 |
| `tests/test_check_formats.py` | 2,743 | 23 | 22 |

Together they are 23,106 of the 62,251 lines in `tests/test_*.py`.

The seams already exist. No module-level name in `test_convert.py` or
`test_check_formats.py` is used by more than one class, so their classes
can move independently. `test_differencing.py` shares one base class and
a dozen fixture constants. `test_create.py` and `test_resize.py` also
attach generated tests to classes with `setattr` loops, and each loop
has to move with its class, its case table and its factory.

### What makes this more than moving text

1. **A moved test can leave its CI job with nothing failing.** The
   Makefile selects tests by regular expression over the test id, which
   starts with the module name. `tools/ci/check-test-partition.py` was
   run over the committed test ids with the 50 VHD and VHDX conversion
   tests renamed two ways:

   | New id | `convert-vhd` job | Nightly legs | Guard |
   |--------|-------------------|--------------|-------|
   | `test_convert_vhd.TestConvert...` | 0 tests | 0 tests | passes |
   | `test_convert.test_vhd.TestConvert...` | 0 tests | 0 tests | fails: 50 tests in no job |

   With the flat name the tests fall into `integration-core`, which
   excludes only `test_convert\.`, and take about 1,900 seconds of
   test time with them. In both cases the six tests the nightly run
   names by id return to the merge queue, undoing the split that took
   them off it, and the guard still reports that the halves add up.
2. **Importing a test class runs it again.** `unittest` collects every
   test class it finds in a module's namespace, so
   `from x import TestCreateSmoke` repeats its tests in the importing
   module. Shared code has to live in a class with no tests.
3. **Inheritance already does this.** `TestCreateBaselineMatrix`,
   `TestCreateCrossValidation` and `TestCreateRoundTripCheck` subclass
   `TestCreateSmoke` for its helpers and inherit its 30 tests, so those
   run four times in every full run.
4. **The timing hints are keyed by test id.** A renamed test has no
   entry in `tests/stestr-timing.txt` and is assigned round-robin until
   the file is refreshed.
5. **The mutation harnesses name tests by id.**
   `tools/mutate-differencing.sh` and
   `tools/mutate/output-integrity.sh` hold ids from three of the five
   modules. `--check-patterns`, which hooks and CI run, checks only the
   source patterns, so a stale id shows up only when somebody runs the
   case.
6. **Test modules import from each other.** `test_convert`,
   `test_create`, `test_differencing_parent_format`,
   `test_rebase_chain_formats`, `test_vmdk_descriptor_refusal` and the
   split VMDK modules import constants or base classes from other test
   modules.
7. **About 35 files name these modules by path**, among them the
   documentation pages, Rust comments and the CI scripts.

8. **A package can hide its tests.** stestr ignores a package with no
   `__init__.py`, and says nothing.

Nothing in `REVIEWS.md` is lost: it has marks on four files in
`tests/`, and none of them is one of the five.

## Mission and problem statement

Split the five modules by theme, so that each resulting file can be read
in a sitting and described in a sentence. The same tests run, in the
same CI jobs, and assert the same things.

The goal is review, not speed. stestr schedules each test separately and
ignores which file it is in, so splitting files neither improves nor
harms worker balance once the timing hints carry the new ids.

One class per file was considered and rejected. The suite has 442
classes with a median length of 88 lines, so it would produce hundreds
of small files and separate classes that are easier to review together.

### Target layout

Each module becomes a package with the same name, so ids keep their
prefix: `test_convert.TestConvertVhdToRaw.x` becomes
`test_convert.test_vhd.TestConvertVhdToRaw.x`. There are three reasons
to prefer that to flat names such as `test_convert_vhd.py`:

- a mistake in a selector fails the partition guard, as shown above;
- `stestr run test_convert` still means every convert test;
- a `test_convert_` prefix would also match `test_convert_split_sparse`
  and three other existing modules, which belong to `integration-core`.

Class and method names do not change. Line counts are the sum of the
classes that move, without headers or shared tables; the two matrix
modules are estimates that include their case tables and factories.

| Package | Module | Lines | Holds |
|---------|--------|-------|-------|
| `test_convert` | `test_basic.py` | 640 | Raw and qcow2 round trips, source and guest memory size, errors, refusals |
| | `test_backing.py` | 550 | Backing chains, zero flags, snapshots |
| | `test_qcow2_output.py` | 1,340 | Compressed output, large clusters, extended L2 |
| | `test_manifest.py` | 580 | Every manifest image, to raw and to qcow2 |
| | `test_vmdk.py` | 1,110 | VMDK in and out |
| | `test_vhd.py` | 530 | VHD in and out |
| | `test_vhdx.py` | 780 | VHDX in and out |
| | `test_read_only_inputs.py` | 1,300 | Parallels, QCOW1, VDI and DMG sources |
| | `test_luks.py` | 660 | Encrypted input and output |
| | `test_no_create.py` | 850 | `convert -n`, and device nodes as targets |
| `test_differencing` | `test_composition.py` | 1,100 | Operations that compose a chain, and `info` on one |
| | `test_refusal.py` | 970 | Operations that refuse one, absent parents, negative controls |
| | `test_in_place.py` | 420 | `rebase` and `commit` |
| | `test_malformed.py` | 1,000 | Hostile locators, offsets, metadata and checksums |
| | `test_oracle.py` | 930 | Agreement with libvhdi |
| `test_create` | `test_smoke.py` | 1,290 | Smoke tests and size parsing |
| | `test_options.py` | 580 | `-o` options, backing files, preallocation |
| | `test_vhdx.py` | 420 | VHDX layout pins and limits |
| | `test_vmdk_flat.py` | 250 | Flat VMDK |
| | `test_output_file.py` | 260 | Device nodes and files instar did not make |
| | `test_matrix.py` | 550 | Baseline, cross-validation and round-trip matrices |
| `test_resize` | `test_refusal.py` | 740 | Error paths, alignment, suffixes, exact shrink |
| | `test_overlay.py` | 430 | Overlays with a backing file |
| | `test_qcow2.py` | 740 | Snapshots, versions, zero clusters, LUKS, large images |
| | `test_matrix.py` | 600 | Baseline, cross-validation, round-trip and consistency matrices |
| `test_check_formats` | `test_validation.py` | 750 | Detection, corruption and feature bits |
| | `test_qcow2_features.py` | 940 | zstd, refcounts, large clusters, snapshots |
| | `test_extended_l2.py` | 560 | Extended L2 |
| | `test_other_formats.py` | 430 | VHD, VMDK, VDI, Parallels, DMG and QED |

Constants and base classes used by more than one module move to
`tests/helpers/`, which already exists for that. The phase that moves a
class may move a boundary in this table, and says why in its phase plan.

### Rules for every move

- **Move, do not improve.** The text of a class, its comments and its
  docstrings do not change. Only imports, and the names of things that
  moved to `tests/helpers/`, may. A defect found on the way is filed,
  not fixed, because a fix inside a 1,000-line move cannot be reviewed.
- **No test class is imported by another module.** Shared code goes in a
  base class or function with no tests of its own.
- **Everything keyed by test id changes in the same commit** as the
  move: Makefile selectors, `tests/stestr-timing.txt`, the mutation
  harnesses and the module list in `docs/testing/harness.md`.
- **No file is split at a line number.** If a theme passes 1,500 lines,
  find another theme or record why it stays whole.
- **Comments are not shortened** to satisfy the comment-block ratchet.
  Entries in `tools/comment-block-baseline` are divided among the files
  that receive the blocks.

## Open questions

1. **Does this belong in 0.4.0?** Decided 2026-12-28: yes. The operator
   brought it into the release's scope, as an exception to the freeze on
   new plans, because the human review the release requires cannot
   honestly be done on an 8,000-line test file.
2. **Should the next largest modules be included?** `test_bench.py`
   (2,259 lines), `test_commit.py` (2,071) and `test_dd.py` (2,046) are
   over the 1,500-line threshold, as are five shorter ones.
   Recommendation: no. They can be read in a sitting, and each one added
   delays the review this plan exists to allow.
3. **Should the 90 repeated `create` tests be dropped?**
   Recommendation: yes, in phase 5 and in a commit of its own. The
   matrix classes need only helpers, and removing the inheritance is
   what lets them live in another file. The 30 originals still run.

## Execution

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. Guards and move checker | [PLAN-test-module-split-phase-01-guards.md](/components/instar/plans/PLAN-test-module-split-phase-01-guards/) | Complete | `de4d259f` (#1226) |
| 2. Shared constants | [PLAN-test-module-split-phase-02-shared.md](/components/instar/plans/PLAN-test-module-split-phase-02-shared/) | Complete | `88f70e9c` (#1232) |
| 3. Convert | [PLAN-test-module-split-phase-03-convert.md](/components/instar/plans/PLAN-test-module-split-phase-03-convert/) | Complete | `9fc7d3f8` (#1239) |
| 4. Differencing | [PLAN-test-module-split-phase-04-differencing.md](/components/instar/plans/PLAN-test-module-split-phase-04-differencing/) | In progress | |
| 5. Create | PLAN-test-module-split-phase-05-create.md | Not started | |
| 6. Resize and check | PLAN-test-module-split-phase-06-resize-check.md | Not started | |
| 7. Documentation | PLAN-test-module-split-phase-07-docs.md | Not started | |
| 8. Push audit | PLAN-test-module-split-phase-08-push-audit.md | Not started | |

Phase files are written when each phase is planned. Each phase is one
pull request, with one commit per new module where the intermediate
states pass CI. Phases 3 to 6 do not depend on each other, so a module
can be reviewed as soon as its own phase merges.

[#1221](https://github.com/shakenfist/instar/pull/1221) plans the
matching split of `src/vmm/src/main.rs`. The two plans move different
code but both edit `tools/mutate-differencing.sh` and
`tools/mutate/output-integrity.sh`, so whichever phase lands second
rebases over the first. Neither waits for the other.

### Phase 1: Guards and move checker

Plan at high effort. No test moves in this phase.

- `check-test-partition.py` fails when a job or matrix leg selects no
  tests, when an id written out in a selector matches no test, and when
  a test is listed twice. It also stops reading a workflow step's title
  as a job, which today hides any orphan with `guard` in its id. Its
  own tests gain each case, and the flat rename above.
- `check-test-modules.py` reads packages as well as top-level modules.
  Today it lists only `tests/test_*.py`, so a module inside a package
  could go undocumented. It also refuses a package that would hide its
  tests, such as one with no `__init__.py`.
- A new check, run in CI, that every test id named by a mutation harness
  exists.
- `tools/ci/check-moved-tests.py` compares two revisions and fails
  unless every module-level statement and comment is present with
  identical text, every name still refers to the same definition, the
  test ids are the same once the module inside a package is removed,
  and each job selects the same tests. Imports and module docstrings
  are listed for the reviewer instead. Any exception is named on its
  command line, so that the pull request shows it. It is run by hand on
  each move, and the pull request that closes the plan deletes it. Its
  tests must show it catching a changed literal, a dropped comment, a
  dropped decorator, a missing test and a test collected twice.
- Rehearse the convert split in a throwaway worktree, to test all of
  the above. `stestr list` and `stestr run` have been confirmed to
  handle a package that has an `__init__.py`.

### Phase 2: Shared constants

Plan at medium effort. Move what one test module imports from another
into `tests/helpers/`, for imports that touch the five modules: the VHDX
size limits in `test_create`, the fixture lists in
`test_vhdx_fixed_fixtures`, and `DifferencingTestBase` with the 11
fixture constants that more than one of phase 4's modules will use. The
imports among the split VMDK modules, and the one between the two rebase
modules, are left alone.

Code that only one module uses today stays there, even where a later
phase will need to share it. Phases 5 and 6 say what that is.

### Phase 3: Convert

Plan at high effort. First because it is the largest, and because it is
the only one of the five with CI selectors of its own.

- `test_vhd.py` and `test_vhdx.py` move in the same commit as the
  `convert-vhd` selector and both halves of the queue and nightly split.
- The `convert-qcow2` job excludes `Vhd`, matching case. Module names
  are lower case, so `test_vhd` does not trip it, but the selection
  counts are compared before and after rather than assumed.
- The job counts are 50 for `convert-vhd`, 329 for `convert-qcow2` and 6
  for the nightly. The second was 327 until
  [#1235](https://github.com/shakenfist/instar/pull/1235) added two tests.
- `TestConvertCompressedManifestRaw` and
  `TestConvertCompressedManifestQcow2` subclass the two classes that
  convert every manifest image. All four belong in `test_manifest.py`:
  importing either base into another module would run its tests twice.
- The end of phase 1's plan lists what its rehearsal of this move found,
  including the harness ids and timing rows that change.

### Phase 4: Differencing

Plan at medium effort. The mutation harness names more tests here than
in the other four modules. The three libvhdi classes skip when what
they need is missing (the `vhdiinfo` command for one, the Python binding
for two), so the check is that their seven tests ran, not that nothing
failed.

What the new modules share is in `tests/helpers/differencing.py` after
phase 2. Phase 2's plan says which class goes in which module.

### Phase 5: Create

Plan at high effort. The matrix tests are generated, and `CREATE_CASES`
is compared against the baselines on disk, so the table, the factories
and the loops move together. Open question 3 is settled here, in a
commit separate from the moves.

Three VHDX classes do not inherit from `TestCreateSmoke`, but borrow its
`run_instar_create` and `run_instar_info` with assignments such as
`run_instar_create = TestCreateSmoke.run_instar_create`. They move to
another module, which may not import `TestCreateSmoke`. Those two methods
therefore go into a base class with no tests, together with whatever the
matrix classes need. That changes the text of several classes, so it
belongs in the commit that settles open question 3, where
`--expect-changed` names each one.

### Phase 6: Resize and check

Plan at medium effort. `test_resize` follows the pattern of phase 5; its
base class holds no tests, so nothing is repeated today. That class,
`TestResizeSmoke`, is the base of the 16 other classes, in all four new
modules. It moves to `tests/helpers/` with the three functions it calls:
`parse_qemu_size`, `resolve_resize_end_bytes` and `_instar_target_name`.
`test_create.py` defines a different `_instar_target_name`, so the two
must not share a helper.
`TestZstdBackingChain` must stay in a job that sets
`INSTAR_REQUIRE_ZSTD`, which `check-test-partition.py` asserts by class
name.

### Phase 7: Documentation

Plan at medium effort.

- `docs/testing/harness.md`, `docs/testing/running.md` and
  `docs/testing/differencing.md`, whose sections are organised around
  the old modules.
- Every other reference to one of the five paths in `docs/`, `src/`,
  `tools/`, `scripts/`, `.claude/` and `.github/workflows/`.
  `docs/plans/` is history and is left alone.
- `docs/testing/differencing.md`, `docs/quirks/differencing.md` and
  `.github/workflows/functional-tests.yml` have human review marks, which
  any edit discards. The phase plan decides whether each edit is worth it.
- `AGENTS.md`, only where its advice on adding a test module changes.
- `tests/test_adversarial.py` names `tests/test_convert.py` in two
  docstrings, and has a human review mark that any edit discards. Correct
  them when the file next changes for another reason, not on their own.

A reference that a check requires is corrected in the phase that moves
the test; this phase takes the rest.

### Phase 8: Push audit

Runs `PUSH-AUDIT.md` over the union of the recorded ranges. The
questions specific to this plan are whether any test stopped running,
whether any test changed what it asserts, and whether any selector,
script or page still names a module that has gone. The pull request
that closes the plan deletes `check-moved-tests.py`, its wrapper and
its tests.

### How a phase is verified

| Check | What it shows |
|-------|---------------|
| `tools/ci/check-moved-tests.sh` | Every test arrived unaltered, and each job selects the same tests |
| `tools/ci/check-test-partition.sh` | No test is unclaimed or repeated, no selection is empty, and every test a harness names exists |
| `make test-integration` | The suite passes with the same number of passes and skips as before the phase |
| `pre-commit run --all-files` | The module list, ratchets and links agree |

<!-- shared-block: plan-push-audit-phase v6 -->
Push audit phase (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-push-audit-phase.md`):

- Every master plan ends with a phase that runs the repository's
  `PUSH-AUDIT.md` over the whole plan's work. It is the last row of
  the Execution table and it is not optional. The rule binds every
  plan that carries the phase, which is decidable from the plan file
  alone: a plan that is already `Complete`, `Abandoned` or
  `Superseded` and does not carry the phase is not reopened to
  acquire one, and a plan that has the phase runs it even if it
  reaches `Complete` before the phase does.
- That phase audits what every phase of the plan landed, taken
  together, not the last phase alone. Read it from the recorded
  landings, either in one pass per landing with the findings pooled,
  or as the union of the landings' diffs. Never read it as one span
  from the first landing to the last, which also holds unrelated
  work. Auditing one phase at a time without pooling would miss what
  the phases did to each other -- the duplicated helper that only
  exists once phases three and six have both landed, the doc page
  that phase two made wrong and phase five never revisited.
- Once the plan's phases have merged, a diff against the default
  branch is empty and would read as a clean audit. The range is not
  reliably derivable after the fact either: unrelated work lands on
  the default branch between phases, so anything anchored on "since
  the plan file appeared" is far too wide. It has to be recorded. As
  each phase lands, what put it on the default branch goes into the
  plan: the merge commit of its pull request, whose diff against its
  first parent is the whole of what landed, or -- where the phase
  landed directly -- every commit of the phase, or its `first..last`
  range. A single commit is only ever enough when it is a merge
  commit. `first..last` is the label, not the range to diff: `A..B`
  excludes `A`, so a direct landing is read as `<first>^..<last>`.
  Drop the caret and the first commit of the phase falls out of the
  diff silently, which is where a version bump or a column addition
  tends to live.
- Where the Execution phases are a table, that record is a `Merged`
  column, added last so that a row which omits it still reaches
  `Status`; where they are prose sections it is a `Merged:` line in
  the phase's own section. The `Status` column keeps its single
  vocabulary term and nothing else (see `plan-status-vocabulary`).
  A phase that landed in another repository records `<repo> <sha>
  (#pr)` and is audited against that repository's default branch, as
  part of the pull request that lands it; the plan's own push-audit
  phase cites that audit rather than re-running it.
- Phases that landed before the plan started recording them are
  reconstructed rather than left blank. Recover what you can from
  `gh pr list --state merged` and `git rev-list --first-parent`, and
  say in the plan that the range was reconstructed. Do not trust a
  path-filtered `git log` on its own: it lists the commits that
  touched a path without saying which arrived directly and which
  arrived inside a pull request, and recording a commit that came in
  under a merge audits one commit of that pull request rather than
  the pull request. A reconstructed record may be a summary table in
  the audit phase's own section rather than a column or a line in
  the Execution table, which keeps retrospective archaeology out of
  a table that tracks live status. Where a phase accreted over
  months of unrelated commits and no range is recoverable, say that
  instead and name the paths the audit read -- an audit that says
  what it could not scope is a result; one that silently audits
  nothing is not.
- Findings land as their own pull request against the default
  branch, and the plan is not complete until they are resolved or
  explicitly declined in writing. A finding that is declined says
  why, in the plan, where the next reader will find it.
- Where the audit finds nothing, record that in the plan in one
  sentence. It is a real result, and a run of them is the evidence
  for making the phase conditional rather than mandatory.
- A repository with no `PUSH-AUDIT.md` still carries the phase, and
  the phase says that the runbook does not exist yet and what was
  done instead. Silently omitting it is what let the audit go
  untriggered for as long as it did. What is done instead is at
  least the checklist below, applied to the recorded ranges: it is
  a floor, not a substitute for a runbook, and a plan adds the
  questions its own repository's blast radius raises. Each item
  gets a verdict, or a sentence saying why it does not apply.
  Do not borrow another repository's runbook instead: a runbook is
  written for one repository's blast radius.
  1. Every recorded landing takes one of the forms above: a merge
     commit with two parents, whose diff is read against its first
     parent; every commit of a direct landing, or its `first..last`
     range read as `<first>^..<last>`; a landing in another
     repository, whose own audit is cited; or a statement that no
     range is recoverable, naming the paths the audit read.
  2. Anything the diff added that runs unattended -- cron, a timer,
     a scheduled workflow, a self-update -- reports its own failure
     somewhere a human sees, or is named as not doing so.
  3. No secret or token entered any repository, and no private
     hostname or IP address entered a repository more public than
     the one it came from.
  4. Anything the diff removed or renamed has no consumer left,
     checked by grep across every repository that could consume it
     rather than by assumption, with the greps stated.
  5. Where the repository publishes something -- an image, a
     release, a package -- a broken change fails closed: one that
     publishes nothing is recoverable, one that publishes something
     wrong is not.
<!-- shared-block-end -->

!!! note "In this project"

    The Execution phases are the `Phase | Plan | Status` table each
    master plan carries, so the record goes in a `Merged` column
    added after `Status` — last, so that a row which omits it still
    reaches `Status`. Most phases here land as their own pull
    request and the cell holds that one merge commit; a phase that
    landed directly on `develop` records its `first..last` range
    instead. The audit phase itself runs `PUSH-AUDIT.md` over the
    union of those ranges rather than over `git diff develop...HEAD`,
    which is empty once the phases have merged.

    The obligation starts with plans written from here on, and with
    any plan still open that carries an audit phase. Plans that were
    already `Complete` when the rule arrived are not being backfilled,
    so a `Phase | Plan | Status` table with no `Merged` column is a
    plan that predates this, not a plan that has drifted from it.

<!-- shared-block: plan-phase-landing v2 -->
Phase landing (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-phase-landing.md`):

A plan's status and a repository's review state both live in files
that every branch would otherwise rewrite. Left alone, that turns
each of them into a merge-conflict hot spot, and it spends a pull
request and a full CI run on a change that is entirely prose.
Three rules keep them out of the way.

- **A phase is closed out in the first commit of the next phase,
  not in a pull request of its own.** By the time the next phase
  branches, the previous one has merged, so its merge commit is
  known and its `Merged` cell can record the thing the push-audit
  phase actually needs. This is the only ordering that works: a
  phase cannot record its own merge commit, and a separate
  close-out pull request buys that record at the price of a round
  trip. The close-out sets the finished phase's `Status` and
  `Merged` cells and the plan's row in `docs/plans/index.md`, and
  it is committed before the next phase's own work, so that the
  branch never claims the plan is further along than the default
  branch is.

- **The last phase closes itself out.** The push-audit phase is
  the last row of every plan, so no next phase will carry its
  close-out. Where the audit raises findings, the plan is not
  complete until they are resolved or declined. The test for who
  carries the cell is whether a pull request lands *after* the
  audit phase's own: that one is the carrier, and it can record
  the audit phase's merge commit, which by then is known.

  Two orderings leave no carrier, and neither is worth a
  follow-up pull request opened for the sake of one cell. Where
  the audit finds nothing, nothing follows the audit phase. Where
  the audit raised findings but their pull requests landed while
  the audit phase was still in review, nothing follows it either
  -- and that is the common ordering rather than the exception,
  because an audit phase that runs more than one review round is
  most of them, and a finding is usually fixed as soon as it is
  found. In both the phase sets its own `Status`, and the plan's
  index row, to `Complete` in its own pull request and records no
  `Merged` cell; where the findings landed first it names their
  pull requests in the row instead, so what the audit produced is
  still reachable from the table. The push-audit row is the only
  row permitted to omit the cell. The column exists so that the
  push-audit phase can reconstruct what to audit; the audit phase
  is last, so nothing ever reads its own row.

- **`REVIEWS.md` is not pruned or regenerated in a pull request
  that changes code or documentation.** Editing a reviewed file
  stales its mark, and adding or removing an in-scope file moves
  the header count, but neither is the landing pull request's
  business. `prune` regenerates the file whether or not it dropped
  anything, so the `prune-reviews` workflow heals both on the next
  push to the default branch. Pruning from a branch is also wrong
  more often than it is right, though not for the reason it first
  appears: `prune` compares each stamp against `HEAD`, which on a
  branch is the branch tip, so it drops the marks for the files the
  pull request itself touched while keeping marks the default
  branch has already pruned. Committing that state merges a review
  file computed from a stale tree, and can resurrect marks
  `prune-reviews` has already removed. Accumulated staleness is
  reported by the `review-coverage` audit, which recomputes
  coverage against `HEAD` and raises an issue once the backlog is
  worth a review session.

  **A review session is the exception**, and it is not optional
  tidiness: `stamp` regenerates `REVIEWS.md` as well as writing the
  marks, and the rows, the sidecars and the marks are committed
  together (see `docs/code-review-tracking.md`). Where a repository
  requires a pull request to reach its default branch, that is how
  a review session lands, so "not in a pull request" is about the
  kind of change, not the mechanism.

These rules assume phases land one after another. Where two phase
branches are open at once, each closes out only the phase it
directly follows.
<!-- shared-block-end -->

!!! note "In this project"

    instar does track whole-file review, so all three rules apply.
    Splitting a module adds in-scope files and removes one; the
    `prune-reviews` workflow records both on `develop`, so no phase
    runs `prune` or commits `REVIEWS.md`.

<!-- shared-block: plan-status-vocabulary v1 -->
Plan status vocabulary (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-status-vocabulary.md`):

A status cell -- in the master plan's own Execution phase table, and
in the row `docs/plans/index.md` carries for the plan -- holds
exactly one of these terms and nothing else:

- `Proposed` -- written down as a concept, not yet scheduled.
- `Not started` -- scheduled, but no work has begun.
- `In progress` -- work has begun and has not finished.
- `Blocked` -- cannot proceed until something outside the plan
  changes. Say what, in the plan.
- `Complete` -- the work is done.
- `Abandoned` -- deliberately dropped without being done.
- `Superseded` -- replaced by another plan, which the plan names.

The term is the whole cell. No dates, no phase arithmetic, no
parenthetical qualifiers, no summary of what happened: a status is
read to decide whether a plan still wants attention, and prose in
that column has repeatedly grown until it could no longer be read
either by a person scanning the table or by tooling. Detail belongs
in the plan file, and a one-line summary belongs in the index's own
Intent column.

Matching is case-insensitive, so `In Progress` is accepted, but the
spelling above is the one to write.
<!-- shared-block-end -->

## Agent guidance

### Execution model

<!-- shared-block: subagent-execution-model v1 -->
Sub-agent execution model (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-execution-model.md`):

All implementation work is done by sub-agents, never in the
management session. The management session is reserved for
planning, review, and decision-making. This keeps the management
context lean and avoids drowning it in implementation diffs.

The workflow is:

1. **Plan** at high effort in the management session.
2. **Spawn a sub-agent** for each implementation step with the
   brief from the plan, at the recommended effort level and model.
3. **Review** the sub-agent's output in the management session.
   Check the actual files -- the sub-agent's summary describes
   what it intended, not necessarily what it did.
4. **Fix or retry** if the output is wrong. Diagnose whether the
   brief was insufficient (improve it) or the model was too light
   (upgrade it), then re-run.
5. **Commit** once the management session is satisfied.

This applies to all steps, including high-effort ones. If a
sub-agent cannot succeed even with a detailed brief and the right
model, that is a signal the brief needs improving, not that the
management session should do the implementation itself.

Use `isolation: "worktree"` for sub-agents when the change is
risky or experimental; the worktree is discarded if the output is
unsatisfactory. For safe, well-understood changes, sub-agents can
work directly in the main tree.
<!-- shared-block-end -->

### Planning effort

<!-- shared-block: plan-planning-effort v1 -->
Planning effort (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-planning-effort.md`):

The master plan itself is always created at **high effort** -- it
requires broad codebase understanding, cross-referencing several
source files, and judgment calls about scope and sequencing.

Each phase plan states the recommended effort level for planning
that phase. Phases that turn on design decisions, cross-component
coordination, protocol changes, or subtle correctness questions
should be planned at high effort. Phases that are mechanical, or
that follow a pattern already established elsewhere in the
codebase, can be planned at medium effort.
<!-- shared-block-end -->

!!! note "In this project"

    Phases involving deep protocol research, format-spec
    interpretation, or architectural decisions (call-table
    changes, new operations, new shared crates, security
    boundary changes) should be planned at high effort. Phases
    that are mechanical or follow well-established patterns can
    be planned at medium effort.

### Step-level guidance

<!-- shared-block: subagent-step-guidance v2 -->
Sub-agent step guidance (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-step-guidance.md`):

Each phase plan includes a table like this:

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | medium | sonnet | none | One-sentence summary of what to do and which files to touch |
| 1b | high | opus | worktree | Why this needs high effort: requires understanding X to do Y |

**Effort levels**, from cheapest to most thorough:

- **low** -- Purely mechanical changes: rename, reformat, add a
  log line, regenerate generated code. The brief is a complete
  instruction.
- **medium** -- The plan provides enough context to follow a clear
  brief. The sub-agent may read a few files, but the approach is
  already decided.
- **high** -- Requires reading several files, making judgment
  calls, or understanding non-obvious invariants. The sub-agent
  needs to think about edge cases.
- **xhigh** -- The setting for hard coding and agentic steps:
  long-horizon changes, or steps where the sub-agent must both
  research and implement.
- **max** -- Correctness matters more than cost. Expect
  diminishing returns and occasional overthinking; reserve it for
  steps where a wrong answer would be expensive to detect.

**Brief for sub-agent:** this is the key field. Write it as if
briefing a colleague who has never seen the codebase. Include what
to change, which files to touch, what patterns to follow, and any
non-obvious constraints.

A good brief front-loads the research the planner already did, so
the implementing agent does not repeat it. Instead of "add storage
functions for the new object", name the functions to add, the file
they belong in, the existing equivalent to mirror (with line
numbers), and any registration the change also needs.

A brief written to prevent a failure can reintroduce it. Before
writing a verification step, name each file it tests and say why
that file is quiet when the work did nothing. A file whose bytes
the run itself changes, because it carries a timestamp or the very
data the run bumps, can never report "nothing moved" as a whole
file, so it belongs in a did-anything-change test only if the
brief says which part of it is excluded.

The better the brief, the lower the effort level needed and the
lighter the model that can succeed.
<!-- shared-block-end -->

!!! note "In this project"

    The external references that push a step to high effort are
    format specs, the qemu-img source, and the KVM/virtio docs.
    The non-obvious constraints a brief should always state are
    memory layout, the 768KB guest binary cap, the `no_std`
    requirement of the format crates, and the call table
    boundary.

    Format-conversion work is the usual reason to need a
    large-context model: it tends to span the source format
    parser, the destination format writer, the call table, and
    the host-side glue at the same time.

    A worked brief for this codebase: instead of "add tests for
    the QCOW2 L2 parser", write "add tests for
    `parse_l2_entry()` in `src/crates/qcow2/src/lib.rs`. Use the
    adversarial fixtures in
    `instar-testdata/adversarial/qcow2/` (cluster boundary
    edges, OFLAG_COMPRESSED set with extended L2 cluster,
    refcount underflow). The function takes `(entry: u64,
    cluster_bits: u32)` and returns `Option<L2Entry>`."

### Model choice

<!-- shared-block: subagent-model-roster v1 -->
Sub-agent model roster (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/subagent-model-roster.md`):

The planner recommends which model is best suited to each step.
This is a judgment call, not a rigid rule -- the right model
depends on what the step requires, not on whether it is "planning"
or "implementation". The models available to sub-agents are:

- **fable** -- The most capable model available, for the hardest
  reasoning and the longest-horizon work: multi-step changes a
  single sub-agent must carry end to end, or steps whose
  correctness depends on holding a whole subsystem in mind at
  once. It costs materially more than opus, so reserve it for
  steps that have already defeated opus or are expected to.
- **opus** -- The default for steps needing deep reasoning,
  architectural understanding, subtle correctness judgment
  (locking, state machines, migrations), or intricate
  implementation that would be costly to debug if it were wrong.
- **sonnet** -- A good default for well-briefed implementation
  work. Faster and cheaper than opus, and effective when the plan
  front-loads the research and the brief leaves no broad judgment
  calls to make.
- **haiku** -- Suitable for purely mechanical tasks:
  search-and-replace, regenerating generated code, adding log
  lines, running commands. The brief must be a near-complete
  instruction.

Model choice interacts with effort level and brief quality. A
detailed brief compensates for a lighter model -- sonnet at medium
effort with a thorough brief often matches opus at medium effort
with a vague brief. The planner's job is to write briefs good
enough that the recommended model can succeed.

The model also determines the context window: fable, opus and
sonnet have 1M tokens, haiku has 200K. A step that must hold many
files in context at once may need one of the larger-context models
for that reason alone, even when the reasoning itself is
straightforward.

**When in doubt, skew to the more capable model.** Saving money
only matters if the outcome is still acceptable. A failed or
low-quality implementation wastes more time -- and therefore more
money -- than the heavier model would have cost. Recommend a
lighter model only when you are confident the brief is detailed
enough for it to succeed.
<!-- shared-block-end -->

### Management session review checklist

<!-- shared-block: plan-review-checklist v1 -->
Management session review checklist (shared block; do not edit --
the canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-review-checklist.md`):

After a sub-agent completes, the management session verifies:

- [ ] The files that were supposed to change actually changed --
      read them, do not trust the summary.
- [ ] No unrelated files were modified.
- [ ] The changes match the intent of the brief: not merely
      syntactically correct, but semantically right.
- [ ] The project's own pre-merge checks pass, including any
      generated code that has to be regenerated and committed
      (see the project-specific checks below).
- [ ] The commit message follows project conventions, including
      the `Co-Authored-By` line recording model, context window,
      and effort level.
<!-- shared-block-end -->

!!! note "In this project"

    The project-specific checks referred to above are:

    - [ ] `make instar` builds and `make lint` is clean.
    - [ ] Guest binaries pass `make check-binary-sizes` (768KB
          limit per operation).
    - [ ] `make test-rust` and the relevant
          `make test-integration` targets pass.
    - [ ] `pre-commit run --all-files` passes.

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* Every file that came out of the five modules is under 1,500 lines, or
  the plan records why it is not.
* The five modules have no entry in `tools/source-size-baseline`.
* The same tests run as before, apart from the 90 repeats in open
  question 3, and each pull-request job and matrix leg selects the same
  tests as before.
* A selector that matches nothing fails CI.
* No assertion, comment or docstring changed in a move.
* `make test-integration` and `pre-commit run --all-files` pass.

### Documentation index maintenance

This plan has a row in `docs/plans/index.md` and an entry in
`docs/plans/order.yml`. Phase files are linked from the index row as
they are written and are not added to `order.yml`.

<!-- shared-block: plan-closeout-sections v1 -->
Plan close-out sections (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-closeout-sections.md`):

### Future work

We should list obvious extensions, known issues, unrelated bugs we
encountered, and anything else we should one day do but have
chosen to defer to here, so that we do not forget them.

...

### Bugs fixed during this work

This section should list any bugs we encounter during development
that we fixed. You should also scan the project's issue tracker,
where one exists, for directly related issues that we should
either resolve as part of this master plan or at least be aware of
while planning it.

...

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->

!!! note "For this plan"

    Future work:

    * The three `make test-container-*` targets start with an empty
      stestr repository, so pull-request jobs assign tests to workers
      without the timing hints the distro matrix uses. Seeding them may
      shorten those jobs. It is independent of this split.
    * `test_bench.py`, `test_commit.py` and `test_dd.py` are the next
      largest modules. See open question 2.
    * The split VMDK test modules import constants from each other.
    * The docstring of `_CreateCommandHelpers` in `test_create.py` says
      that `TestCreateSmoke` has 28 test cases. It has 30.
    * Five suggestions from the review of
      [#1226](https://github.com/shakenfist/instar/pull/1226) concern
      guards that outlive this plan. Phase 2's plan lists them, and says
      why none was taken up.
    * `KiB`, `MiB`, `GiB` and `TiB` are defined in several test modules and
      helpers. One `tests/helpers/sizes.py` could hold them.
    * `tests/helpers/vhdx_fixed.py` wraps its comments at two widths, and
      spells `12 * MiB` as `12 * 1024 * 1024`.
    * `ENV_REQUIRED_BY` in `check-test-partition.py` has no entry tying the
      three libvhdi classes to `INSTAR_REQUIRE_LIBVHDI`, so the guard would
      not notice if their job stopped setting it and they began to skip.

    Related issues:

    * [#1223](https://github.com/shakenfist/instar/issues/1223) asks for
      this split, and stays open until it is done.
    * [#1211](https://github.com/shakenfist/instar/issues/1211) tracks
      human review coverage, which this plan unblocks for five files.
    * [#1216](https://github.com/shakenfist/instar/issues/1216) is the
      same problem in `src/vmm/src/main.rs`.

    Bugs fixed:

    * `tools/ci/check-test-partition.py` read a workflow step's title as
      a job, and so counted any orphan with `guard` in its id as covered
      (phase 1).
    * It also passed when a job selected no tests, and when a selector
      named a test that does not exist (phase 1).
