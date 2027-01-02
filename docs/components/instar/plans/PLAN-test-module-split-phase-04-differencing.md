# Splitting the largest test modules phase 4: differencing

## Status: In progress

## Prompt

Before responding to questions or discussion points in this document,
explore the instar codebase thoroughly. Read relevant source files,
understand existing patterns (the integration suite, `tests/helpers/`,
the CI guards in `tools/ci`), and ground your answers in what the code
actually does today. Do not speculate about the codebase when you could
read it instead. Flag any uncertainty explicitly rather than guessing.

This is phase 4 of [PLAN-test-module-split.md](/components/instar/plans/PLAN-test-module-split/),
which holds the target layout and the rules every move follows.

## Planning effort

Medium, as the master plan asks. The implementation is medium too: the
whole split was rehearsed while this was written, and every guard passed.

## Scope

In:

- `tests/test_differencing.py`, 4,724 lines, 24 classes and 81 tests,
  becomes the package `tests/test_differencing/` with five modules;
- everything keyed by the ids or path that change:
  `tools/mutate-differencing.sh`, `tests/stestr-timing.txt`,
  `docs/testing/harness.md`, `Makefile`'s `clean-tests` and the two
  baselines;
- the text in `tests/` that the move makes false.

Out:

- any change to what a test does;
- the other pages, scripts and workflow comments that name the module,
  which phase 7 takes;
- making the partition guard know about `INSTAR_REQUIRE_LIBVHDI`. See
  decision 6.

## What the survey found

Surveyed against `cd411a7a`. Nothing in this phase has shipped already, and
the master plan's layout, line estimates and description of the harness are
right. Three things there were incomplete, and are corrected in the commit
that adds this file:

1. Only two of the three oracle classes use the Python binding.
   `TestDifferencingLibvhdiOracle` runs the `vhdiinfo` command instead.
2. Phase 7's list of places that name the old paths left out
   `.github/workflows/functional-tests.yml`.
3. Three files phase 7 would edit have a human review mark: that workflow,
   `docs/testing/differencing.md` and `docs/quirks/differencing.md`.

**What the design has to respect:**

- **No selector changes.** `integration-core` takes these tests because no
  other job does, and `test_differencing` still matches them all.
- **Nothing new is shared.** Phase 2 moved what more than one module needs.
  Each of the seven tables left in the file is used by one target module.
- **No class refers to another in code.** Several name one in prose. Those
  that say "above" or "below" stay true if classes keep their order.
- **The module docstring is 120 lines and is not boilerplate.** It explains
  why composing and refusing are tested side by side, and has an entry for
  most classes.
- **Nothing this phase touches has a review mark.**
- **`pre-commit run --all-files` already fails on `develop`.**
  [#1238](https://github.com/shakenfist/instar/pull/1238) moved shellcheck
  to 0.12, whose new SC2337 check warns 29 times in 17 scripts. CI does not
  run that hook. This phase edits none of the 17, and does not fix them.

**The rehearsal.** A script made the split in a throwaway clone, in the
stages below. The move checker passed at each, with no `--expect-` option
for the move. The partition guard, the module list, the size ratchet,
flake8 and the `tools/ci` tests passed. The integration suite was not run.

## Decisions

1. **The classes go where phase 2's plan put them**, in their present
   order. The `TestDifferencing` prefix is dropped, except where a name is
   written in full.

   | Module | Lines | Tests | Classes |
   |--------|-------|-------|---------|
   | `test_composition.py` | 1,160 | 19 | Composition, DepthThree, DepthThreeAllDifferencing, BenchComposes, CompareTwoChains, DdMatchesConvert, InfoReports, and `GRANDCHILD_SHADOWED_SECTORS` |
   | `test_refusal.py` | 1,030 | 30 | Refusal, NonComposingRefusalPolicy, ConvertLeavesNoOutput, MapStillRefuses, ParentAbsent, NegativeControls, CreateRefusesAsBacking, and `NEGATIVE_CONTROL_FIXTURES`, `MAP_REFUSAL` and `MAP_ERROR_CODE` |
   | `test_in_place.py` | 450 | 5 | RebaseThroughChain, CommitDoesNotOpenTheAncestor |
   | `test_malformed.py` | 1,120 | 20 | `TestVhdxBlockOffsetsNamingTheImagesOwnStructure`, AdversarialLocators, InfoValidatesTheDynamicHeader, `TestVhdxMalformedMetadata`, `TestVhdFooterCopyChecksum`, and the three `*_LOCATOR_*` tables |
   | `test_oracle.py` | 960 | 7 | LibvhdiOracle, OracleComposes, CreatedChildComposes |

   Lines are whole files from the rehearsal, headers included. None needs
   an entry in the size baseline.
2. **The module docstring is divided, not dropped.** The overview, which is
   about the whole suite, becomes the docstring of `__init__.py`, which the
   module guard allows. So does the entry for `DifferencingTestBase`. Each
   other entry goes, word for word, under a one-line summary in the
   docstring of the module that receives its class. The line "The classes
   are:" goes. The docstring has no entry for `DepthThreeAllDifferencing`,
   `TestVhdxMalformedMetadata` or `TestVhdFooterCopyChecksum`, and none is
   written here.
3. **Two commits for the move.** The first makes the package and takes out
   `test_malformed.py` and `test_oracle.py`. The second takes out
   `test_refusal.py` and `test_in_place.py`, which leaves
   `test_composition.py`. Both pass every guard. Five commits would rewrite
   the timing file and baselines five times for no easier a read.
4. **The comment-block entry moves whole.** Both long blocks sit above
   `*_LOCATOR_*` tables, so `45 23` goes to `test_malformed.py` unchanged.
5. **Text in `tests/` that the move makes false is corrected in a commit
   after it.** Each says "this file" about tests that are now elsewhere, or
   gives the old path:

   | Where | Now says | Becomes |
   |-------|----------|---------|
   | LibvhdiOracle | "It is exercised elsewhere in this file, where the" | "It is exercised in `test_malformed.py`, where the" |
   | OracleComposes | "everywhere in this file already, and" | "throughout `test_composition.py`, and" |
   | OracleComposes | "every other test in this file and" | "every other test in this package and" |
   | CreatedChildComposes | "every composition this file checks" | "every composition this package checks" |
   | `TestCheckVhdDifferencing` in `tests/test_check_formats.py` | "in tests/test_differencing.py;" | "in tests/test_differencing/;" |
   | docstring of `tests/test_differencing_parent_format.py` | "A sibling of `test_differencing.py`" | "A sibling of `test_differencing/`" |
   | the same | "`test_differencing.py`'s `TestDifferencingParentAbsent` pins the first" | "`TestDifferencingParentAbsent` in `test_differencing/test_refusal.py` pins the first" |

   The move needs no exception. This commit needs `--expect-changed` for
   the four classes in the table.
6. **The guard gap is recorded, not fixed.** `ENV_REQUIRED_BY` in
   `check-test-partition.py` ties a test to the variable that stops it
   skipping, and has no entry for these three classes. The job does set
   `INSTAR_REQUIRE_LIBVHDI` today, so nothing skips. An entry would notice
   if that line were lost. It is a guard change, which this pull request
   should not mix with a move, so it is in the master plan's future work.

The decision a reviewer is most likely to question is the second. Phase 3
gave each module one line and its package a comment. It had a one-line
docstring to start with, and this file's holds reasons that are written
nowhere else.

## Steps

Sequential, in this phase's one worktree. Each step is one commit and runs
`pre-commit run --all-files` first. No step needs cargo, Docker or a built
`instar`.

Constraints for every brief:

- This is a move, so do not improve anything. Every moved statement,
  comment and docstring keeps its exact text. Do not retype code: move it
  with a throwaway script that copies line ranges found with `ast`. A
  comment above a statement moves with it.
- Each new module has its docstring from decision 2, then only the imports
  it uses, in the style and order of the present file.
- Add the module to ids: `test_differencing.TestX` becomes
  `test_differencing.<module>.TestX`. Keep `tests/stestr-timing.txt` in
  byte order.
- `docs/testing/harness.md` has one bullet for each module in "Test
  modules", in path order. Divide the wording of the present
  `tests/test_differencing.py` bullet, keep its link to
  `differencing.md` on the oracle module, and say what is missing from it.
- Do not use `--update` on the size ratchet. It lowers entries for files
  this change does not touch.
- Cite no plan phases outside `docs/plans/`. Leave the work uncommitted.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | medium | sonnet | none | Create `tests/test_differencing/`. Its `__init__.py` holds the docstring in decision 2 and no code. Move `tests/test_differencing.py` into it: `test_malformed.py` and `test_oracle.py` as decision 1 says, and all the rest, for now, in `test_composition.py`. Give every id its module in the 13 assignments in `tools/mutate-differencing.sh` that name `test_differencing.Test`, and in the 78 timing rows. Those now in `test_composition` change again in step 4b. In `tools/source-size-baseline`, replace `4724 tests/test_differencing.py` with an entry for `tests/test_differencing/test_composition.py` at its actual length; in `tools/comment-block-baseline`, give the `45 23` entry its new path. Add the package's `__pycache__` to the Makefile's `clean-tests`. Run `tools/ci/check-test-partition.sh`, `tools/ci/check-test-modules.py` and `tools/source-size-ratchet.py`. Subject: `Make the differencing tests a package.` |
| 4b | medium | sonnet | none | Move the classes and tables for `test_refusal.py` and `test_in_place.py` out of `test_composition.py`, with their docstring entries. Update the harness ids, the timing rows and the `harness.md` bullets. Remove the size baseline entry: `test_composition.py` is now short enough to need none. Same checks as 4a. Subject: `Split out the refusal and in-place tests.` |
| 4c | low | sonnet | none | Make the seven corrections in decision 5 and no others, rewrapping only the lines that need it. Subject: `Correct pointers to the moved differencing tests.` |

After each commit the management session runs `tools/ci/check-moved-tests.sh`
itself. Its output for steps 4a and 4b, and again for the whole branch, goes
in the pull request.

## Risks and mitigations

- **The libvhdi tests start to skip.** A skip reads as a pass. The
  management session looks for the seven tests of `test_oracle` by name in
  the `integration-core` log, and each must say `ok`.
- **Another test starts skipping.** The management session compares every
  test's outcome in the pull request's integration jobs with a recent run
  without this change, with the module name removed.
- **[#1241](https://github.com/shakenfist/instar/pull/1241) lands first.**
  It edits `tools/mutate-differencing.sh`, but no line that holds a test
  id. After a rebase, whoever does it runs every check again. Its row in
  `docs/plans/index.md` is next to this plan's, and may conflict.
- **Someone changes `tests/test_differencing.py` on `develop` first.** Git
  may follow the rename and put the change in the wrong module without a
  word. After any rebase, list `git log <old base>..origin/develop --
  tests/test_differencing.py`, and place each change by decision 1.
- **The integration suite cannot be run in the planning session**, which
  has no permission to build. CI on the pull request is the first run of
  the moved code.

## Definition of done

- [x] `tools/ci/check-moved-tests.sh` passes over steps 4a and 4b with no
      `--expect-` option, and over the branch with only `--expect-changed`
      for the four classes in decision 5. It lists no stale timing row.
- [x] `tools/ci/check-test-partition.sh` passes.
- [x] `tests/test_differencing.py` does not exist, and
      `tests/test_differencing/` holds the five modules in decision 1 and an
      `__init__.py` with a docstring and no code.
- [x] No module in the package is over 1,500 lines, and `git grep
      test_differencing tools/source-size-baseline
      tools/comment-block-baseline` finds one line, `45 23
      tests/test_differencing/test_malformed.py`.
- [x] `git grep -nE 'test_differencing(\\?\.)Test' -- Makefile
      'tools/mutate*' tests/stestr-timing.txt` finds nothing, and `git grep
      -n 'test_differencing\.py' -- tests` finds nothing.
- [x] Every class entry in the old module docstring is in the docstring of
      the module that holds the class.
- [x] `python3 -m unittest discover -s tools/ci -t tools/ci` passes, and
      `pre-commit run --all-files` fails only where `develop` does.
- [ ] On the pull request, every test in the integration jobs has the same
      outcome as in a recent run without this change, and the seven tests of
      `test_oracle` passed rather than skipped.

## Back brief

Before executing any step, back brief the operator on your understanding of
this plan and how the work aligns with it. The gate is decision 2, where
the docstring goes: it is the one part of this phase that is not a
mechanical move.

## Execution notes

- 2027-01-01 (AEDT): the operator agreed to the layout in decision 1 and to
  dividing the docstring as decision 2 says. They approved pushing and
  opening the pull request in advance, provided every item that can be
  checked locally passes. The last item needs that pull request's CI, so it
  is not ticked here.
- The steps were run in order. Apart from wording, both move steps came out
  the same as the rehearsal.
- The branch was rebased before it was pushed, over
  [#1241](https://github.com/shakenfist/instar/pull/1241). The only
  conflict was the expected one in `docs/plans/index.md`. Nothing had
  changed in `tests/`, and every check above was run again afterwards.
- #1241 moved `UnresolvedParent` to `src/vmm/src/chain_discovery.rs`. The
  comment on `ADVERSARIAL_LOCATOR_REASONS` in `test_malformed.py` still
  says `main.rs`. It was already wrong on `develop`, so this move leaves it
  alone.
- `pre-commit run --all-files` failed only on the 29 shellcheck warnings
  that `develop` has, which
  [#1245](https://github.com/shakenfist/instar/issues/1245) tracks.
  `rust-check` and `binary-sizes` were skipped, as no Rust changed.
