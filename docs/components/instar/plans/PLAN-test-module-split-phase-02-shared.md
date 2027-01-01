# Splitting the largest test modules phase 2: shared constants

## Status: Complete

## Prompt

Before responding to questions or discussion points in this document,
explore the instar codebase thoroughly. Read relevant source files,
understand existing patterns (the integration suite, `tests/helpers/`,
the CI guards in `tools/ci`), and ground your answers in what the code
actually does today. Do not speculate about the codebase when you could
read it instead. Flag any uncertainty explicitly rather than guessing.

This is phase 2 of [PLAN-test-module-split.md](/components/instar/plans/PLAN-test-module-split/),
which holds the target layout and the rules every move follows.

## Planning effort

Medium, as the master plan asks. The move is small and has been tried
end to end.

## Scope

In:

- moving 17 constants and one base class from three test modules to two
  new files in `tests/helpers/`;
- the imports of the five modules that use them;
- three comments that say where those names live.

Out:

- creating a package, or moving any class that holds tests;
- the imports among the split VMDK modules, and `TestRebaseSmoke`, which
  `test_rebase_chain_formats.py` imports. None touches the five modules;
- `TestResizeSmoke` and the runners that `test_create.py` classes borrow
  from `TestCreateSmoke`. See decision 2.

## What the survey found

Surveyed against `19dd1054`. The master plan's description of this phase
was right: it names every import that touches the five modules, and
nothing has moved already. Three gaps in the later phases' sections were
corrected in the commit that adds this file, so that later planning need
not find them again:

1. **Phase 5:** three VHDX classes borrow methods from `TestCreateSmoke`
   by attribute.
2. **Phase 6:** `TestResizeSmoke` is the base of every other class in
   `test_resize.py`, across all four new modules.
3. **Phase 3:** two manifest classes subclass test classes, so all four
   must stay in one module.

**What the design has to respect:**

- **The whole move was tried in a throwaway clone.** The move checker
  passed with no `--expect-` option. Both lists held 4,092 tests, and
  every job selected the same tests.
- **Copying a constant is refused.** `QEMU_CANNOT_OPEN` needs `KiB` and
  `MiB`. Defining them again in the new helper added two statements and
  failed the checker. `helpers/vhdx_structure.py` already has both.
- **So is reaching a name through its module.** Changing
  `CHAIN_FIXTURE_PARENT` to `differencing.CHAIN_FIXTURE_PARENT` alters
  the statement that uses it.
- **There is no import cycle.** `base.py` imports only `comparators`,
  `scratch`, `testdata` and `types` from the helpers. The new
  differencing helper will be the first to import `base`, so `base.py`
  must never import it.
- **The comment ratchet needs one new entry.** Two comment blocks over 15
  lines, of 17 and 18, move to the differencing helper.
- **No page in `docs/` names anything that moves.**
- **No human review mark is lost.** The four files in `tests/` that have
  one are not touched.

## Decisions

1. **Two helpers, named for what they hold:**

   | File | Receives | From |
   |------|----------|------|
   | `tests/helpers/vhdx_fixed.py` | `PARTIAL_PAST_FIRST_CHUNK`, `RUNTIME_CREATE_IMAGES`, `QEMU_CANNOT_OPEN` | `test_vhdx_fixed_fixtures.py` |
   | | `TiB`, `VHDX_FIXED_TOO_LARGE_FOR_EXT4`, `VHDX_FIXED_TOO_LARGE_FOR_EXT4_FILE_LENGTH` | `test_create.py` |
   | `tests/helpers/differencing.py` | `DifferencingTestBase` and the 11 constants below | `test_differencing.py` |

   `TiB` moves because the two size limits are built from it.
   `test_create.py` imports it back for the one other use.
2. **Only code that is already shared moves, with one exception.** A base
   class with one importing module gains nothing from moving now, and the
   pull request that needs it is where a reviewer can judge it. The
   exception is `test_differencing.py`. The base class needs two of its
   constants, and moving those two alone would divide one run of related
   tables, whose comments refer to each other, between two files.
3. **The 11 differencing constants are those that more than one of phase
   4's modules, or the base class, will use:** `DIFFERENCING_FIXTURES`,
   `DIFFERENCING_CHAIN_FIXTURES`, `PARENTLESS_DIFFERENCING_FIXTURES`,
   `IMAGE_VIRTUAL_SIZE`, `COMPOSED_CHAIN_FIXTURES`,
   `CHAIN_FIXTURE_FORMAT`, `CHAIN_FIXTURE_PARENT`, `CHAIN_PROBE_SECTORS`,
   `GRANDCHILD_CHAIN_FIXTURES`, `CHAIN_FIXTURE_ANCESTORS` and
   `GRANDCHILD_PROBE_SECTORS`. Only `DIFFERENCING_FIXTURES` is used
   directly by a single module; it moves because
   `PARENTLESS_DIFFERENCING_FIXTURES` is derived from it. Seven others
   stay, because one new module uses each.

   That rests on this assignment of classes, which the master plan
   implies but did not spell out. Prefixes are dropped:

   | Module | Classes |
   |--------|---------|
   | `test_composition.py` | Composition, DepthThree, DepthThreeAllDifferencing, BenchComposes, CompareTwoChains, DdMatchesConvert, InfoReports |
   | `test_refusal.py` | Refusal, NonComposingRefusalPolicy, ConvertLeavesNoOutput, MapStillRefuses, ParentAbsent, NegativeControls, CreateRefusesAsBacking |
   | `test_in_place.py` | RebaseThroughChain, CommitDoesNotOpenTheAncestor |
   | `test_malformed.py` | BlockOffsetsNamingTheImagesOwnStructure, MalformedMetadata, AdversarialLocators, InfoValidatesTheDynamicHeader, FooterCopyChecksum |
   | `test_oracle.py` | LibvhdiOracle, OracleComposes, CreatedChildComposes |

4. **The moved names keep their spelling, and are imported by name.** No
   statement that uses one changes.
5. **Moved comments keep their words**, except the one on
   `COMPOSED_CHAIN_FIXTURES`, whose "below" would point at another file:
   it was reworded in a commit after the move, and the checker reports it
   as a changed comment, to be named with `--expect-changed` on the
   comment's first line.
6. **Text that this move makes false is corrected in the same commit.**
   There are three places, none inside a class: the
   `DifferencingTestBase` bullet in the docstring of
   `test_differencing.py`; the docstring of
   `test_differencing_parent_format.py`, which says it shares "that
   module's" base class; and the comment in
   `tools/ci/check-testdata-fixtures.sh` that places
   `differencing_image` and `composed_golden` in `test_differencing.py`.
   The checker lists changed module docstrings for the reviewer.
7. **The nine optional suggestions from phase 1's review are declined.**
   They were still open when
   [#1226](https://github.com/shakenfist/instar/pull/1226) merged. None is
   a wrong result, and this pull request should show a move and nothing
   else.

   | Suggestion | Why not |
   |------------|---------|
   | The base revision is listed with the head's requirements | The checker is deleted with this plan, and no phase changes `tests/requirements.txt` |
   | Pairing is quadratic in unmatched entries | Same tool. Only a change that is not a move gets there |
   | `check-moved-tests.sh` has no tests | Same tool |
   | `--list` is trusted from a text match | Needs a harness that names the option and ignores it. Kept as future work |
   | Exit status 1 where 2 means "could not run" | CI treats them alike. Future work |
   | Unclear message for a case with no targets | No such case exists. Future work |
   | Two unreported file errors end in a traceback | They still fail. Future work |
   | A step title folded over two lines is read as a command | No workflow has one. Future work |
   | `AGENTS.md` does not mention `--list` | The check's own message says what to add, and every line there is loaded into every session |

The decision a reviewer is most likely to question is the second. Moving
`TestResizeSmoke` now would shorten phase 6, but it would also put a
third subject in this pull request for a class that nothing outside its
file uses yet.

## Steps

Sequential, in this phase's one worktree. Each step is one commit and
runs `pre-commit run --all-files` first. No step needs cargo, Docker or a
built `instar`.

Constraints for every brief: this is a move, so do not improve anything.
Every moved statement, comment and docstring keeps its exact text, and a
comment moves with the statement it sits above. Python wraps at 120
columns and uses single quotes except for docstrings. A new helper has a
short module docstring that says what it holds. Imports are absolute
(`from helpers.x import y`), parenthesised when long. Cite no plan phases
outside `docs/plans/`. Leave the work uncommitted.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | medium | sonnet | none | Create `tests/helpers/vhdx_fixed.py` and move into it the six names decision 1 lists, each with the comment above it. From `test_vhdx_fixed_fixtures.py`: `PARTIAL_PAST_FIRST_CHUNK` and `RUNTIME_CREATE_IMAGES`, which share one comment, and `QEMU_CANNOT_OPEN`. From `test_create.py`: `TiB`, `VHDX_FIXED_TOO_LARGE_FOR_EXT4` and `VHDX_FIXED_TOO_LARGE_FOR_EXT4_FILE_LENGTH`. `VHDX_FIXED_2_TIB_OPTIONS`, which sits between `TiB` and the limits, stays with its comment. Import `KiB` and `MiB` from `helpers.vhdx_structure`; do not define them. `test_vhdx_fixed_fixtures.py` keeps its own `KiB` and `MiB`, which it uses elsewhere. Replace the imports in `test_convert.py`, `test_create.py` and `test_vhdx_fixed_fixtures.py`, importing only what each uses. Run `tools/source-size-ratchet.py`, `tools/ci/check-test-partition.sh` and the pre-commit hooks. Subject: `Move the shared fixed VHDX sizes to a helper.` |
| 2b | medium | sonnet | none | Create `tests/helpers/differencing.py` and move into it `DifferencingTestBase` and the 11 constants in decision 3, in their present order, each with the comment above it. It needs `re`, `shutil`, `subprocess`, `Path` and `from base import InstarTestBase`. These stay in `test_differencing.py` with their comments: `NEGATIVE_CONTROL_FIXTURES`, `GRANDCHILD_SHADOWED_SECTORS`, `MAP_REFUSAL`, `MAP_ERROR_CODE` and the three `*_LOCATOR_*` tables. Replace the imports there and in `test_differencing_parent_format.py`, and remove any import that `test_differencing.py` no longer uses, among them `InstarTestBase`. Correct the three places in decision 6, changing no more than the location each one states. Add `35 18 tests/helpers/differencing.py` to `tools/comment-block-baseline` by hand, in path order, after confirming the numbers with `tools/source-size-ratchet.py`; then run it with `--update`, which lowers the entry for `test_differencing.py`. Run the same checks as 2a. Subject: `Move the differencing test base to a helper.` The commit body says why the baseline gains an entry: the blocks moved, and none grew. |

After each commit the management session runs `tools/ci/check-moved-tests.sh`
itself. Its output over the whole branch goes in the pull request.

## Risks and mitigations

- **A name reaches a different definition.** `KiB`, `MiB` and `TiB` are
  defined in several test modules. The move checker follows each name to
  its definition in both revisions, and refuses a difference.
- **A test starts skipping.** The differencing fixtures and the libvhdi
  classes skip when something is missing, and the move checker does not
  run tests. The management session compares the pass and skip counts of
  the pull request's integration jobs with those of a recent run without
  this change.
- **The integration suite cannot be run in the planning session**, which
  has no permission to build. CI on the pull request is the first run of
  the moved code, so the last item below can only be ticked there.
- **The VMM split is planning its own phase 2.** It edits the neighbouring
  row in `docs/plans/index.md`, so whichever lands second rebases.

## Definition of done

- [x] `tools/ci/check-moved-tests.sh` passes over the branch with no
      `--expect-` option. True of the move; the review fixes that followed
      it need two, as the execution notes say.
- [x] `git grep -lE '^(from|import) test_' -- tests/` lists seven files:
      `test_rebase_chain_formats.py`, `test_vmdk_descriptor_refusal.py`,
      `test_check_vmdk_split.py`, `test_convert_vmdk_split_flat.py`,
      `test_convert_vmdk_split_sparse.py`,
      `test_create_vmdk_split_sparse.py` and
      `test_measure_vmdk_split.py`.
- [x] `tools/ci/check-test-partition.sh` passes, with 4,092 tests, 50 for
      `convert-vhd`, 327 for `convert-qcow2` and 6 for the nightly.
- [x] `git diff origin/develop...HEAD -- tools/source-size-baseline
      tools/comment-block-baseline` raises no existing number, and adds
      only the entry for `tests/helpers/differencing.py`.
- [x] No file in `tools/` or `tests/` still says that a moved name is in
      the module it left.
- [x] `pre-commit run --all-files` passes.
- [x] On the pull request, each integration job passes with the same
      number of passes and skips as a recent run without this change.

## Back brief

Before executing any step, back brief the operator on your understanding
of this plan and how the work aligns with it. No other gate is needed.
Nothing here is expensive to undo, and the whole move has been tried.

## Execution notes

- 2026-12-30 (AEDT): the operator approved pushing and opening the pull
  request in advance, provided every item that can be checked locally
  passes. The last item needs that pull request's CI, so it is not ticked
  here.
- The partition guard counts 4,096 tests where `instar-testdata` is
  checked out beside the repository, because
  `test_map.TestMapCrossProfile` gains four. The 4,092 above is the count
  without it, which is what the move checker and `ci-tooling` see.
- `tools/source-size-ratchet.py --update` also lowers entries for files a
  change does not touch. Step 2b put those back, to keep the diff to the
  move. Later phases should do the same.
- 2026-12-30 (AEDT): the integration jobs of
  [#1232](https://github.com/shakenfist/instar/pull/1232), at the head that
  held only the move, were compared with those of #1231, which changes only
  the timing file. All 5,877 test outcomes were the same, skip reasons
  included. The comparison was not repeated after the review fixes, which
  change two comments, or after the rebase.
- Over the merged pull request the move checker needs `--expect-changed`
  twice: for the reworded comment in decision 5, and for the new comment
  above `from base import InstarTestBase` in `helpers/differencing.py`.

## Later-phase items

* A single `tests/helpers/sizes.py` holding `KiB`/`MiB`/`GiB`/`TiB`, with the
  per-module copies deleted, so a units constant does not settle in a
  format-specific helper.
* Reflow the 120-column block in `helpers/vhdx_fixed.py` to the file's
  narrower width and spell `12 * 1024 * 1024` as `12 * MiB`, in a commit that
  is not a move.
