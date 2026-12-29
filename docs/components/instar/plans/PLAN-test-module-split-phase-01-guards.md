# Splitting the largest test modules phase 1: guards and move checker

## Status: In progress

## Prompt

Before responding to questions or discussion points in this document,
explore the instar codebase thoroughly. Read relevant source files,
understand existing patterns (the integration suite, the Makefile's
stestr selectors, the CI guards in `tools/ci`), and ground your answers
in what the code actually does today. Do not speculate about the
codebase when you could read it instead. Flag any uncertainty explicitly
rather than guessing.

This is phase 1 of [PLAN-test-module-split.md](/components/instar/plans/PLAN-test-module-split/),
which holds the target layout and the rules every move follows.

## Planning effort

High, as the master plan asks. Each script is small, but phases 2 to 6
offer their output in place of a line-by-line review of 23,000 moved
lines.

## Scope

In:

- `tools/ci/check-test-partition.py`: empty selections, stale ids,
  repeated ids, and a job it invents today;
- `tools/ci/check-test-modules.py`: packages, and the ways a package can
  hide tests;
- a check that every test the mutation harnesses name exists;
- `tools/ci/check-moved-tests.py`, its wrapper and its tests;
- a rehearsal of one real move, which is then discarded;
- the documentation of all of these.

Out:

- moving any test or constant, which starts in phase 2;
- renaming rows in `tests/stestr-timing.txt`. Phases 3 to 6 do that with
  their moves. A missed row costs balance, not coverage;
- seeding timing hints into the pull-request jobs, which is future work
  in the master plan.

## What the survey found

Surveyed against `3d82314e`. Nothing in this phase has already shipped,
and the line, class and per-job test counts in the master plan hold for
the five modules. stestr behaviour was observed with version 4.2.1.

**Claims in the master plan that needed correcting**, all corrected
there in the commit that adds this file:

1. **`--check-patterns` does not run on every commit.** The hooks are
   filtered by path and nothing under `tests/` triggers them. CI runs
   them on pull requests. Neither looks at test ids.
2. **`REVIEWS.md` now has marks under `tests/`**, on four files. None is
   one of the five modules.
3. **`test_rebase_chain_formats.py` also imports from a test module**,
   and what it imports is a class, `TestRebaseSmoke`. That class has no
   tests, so nothing repeats today.
4. **Packages work in stestr only with an `__init__.py`.** See below.

**What the design has to respect:**

- **The partition guard invents a job.** It reads the step title `Test
  the stestr run-integrity guard` as the command `stestr run guard`, and
  reports `workflow-inline:guard` claiming one test. Any orphan with
  `guard` in its id is therefore reported as covered.
- **A package can lose its tests with nothing failing:**

  | Layout | What stestr does |
  |--------|------------------|
  | Package with no `__init__.py` | Ignores the package |
  | The same, with a stale `test_convert.py` beside it | Runs the stale file, ignores the package |
  | Package with `__init__.py` and a stale `test_convert.py` | Fails with `ImportError` |
  | Test class re-exported by `__init__.py`, or imported by a sibling | Runs its tests twice |

- **A repeat is visible only in an unfiltered list.** `stestr list`
  prints the repeated id twice, but `stestr list 'test_convert\.'`
  prints it once.
- **`check-test-modules.py` passes with a package present and
  undocumented**, and ignores any bullet whose path has a second slash.
- **`_real_test_ids()`** in `test_check_test_partition.py` reads only
  top-level files, so it would lose moved classes.
- **Six of the 54 partition guard tests use fixtures in which some job
  selects nothing.** An empty selection becoming an error breaks them.
- **69 test ids and one module name are held by the harnesses.** 41 of
  the ids are in the five modules. All exist today. Three belong to
  tests generated with `setattr`, so reading the source does not find
  them, and `tests/stestr-timing.txt` lacks two others. Only
  `stestr list` is a sound reference.
- **`mutate-differencing.sh --list` already prints resolved ids.** The
  four harnesses in `tools/mutate/` have no `--list`.
- **Comparing "classes and definitions" would miss** the comments
  between them (388 lines in the five modules), the seven `setattr`
  loops, the module docstrings and the imports. Python's own
  `ast.get_source_segment` also leaves out decorators.
- **Moved text can stay identical and change meaning.**
  `_instar_target_name` is defined differently in `test_create.py` and
  `test_resize.py`. A class that ends up importing the wrong one has not
  changed by a character.
- **`stestr list` takes under a second** over the whole suite and needs
  no testdata for the five modules. Their ids are the same with and
  without it. `test_info_safe` and `test_oslo_crossval` are different:
  they generate about 1,470 tests from testdata. That is why the guard
  counts 4,092 tests where the timing file has 5,432.
- **`ci-tooling` checks out one commit**, so nothing there can compare
  two revisions. It discovers `tools/ci/test_*.py` by itself.

## Decisions

1. **A job or matrix leg that selects no tests is an error.** No
   exemption mechanism is added, because none is legitimately empty
   today.
2. **A test id written out in any selector must exist.** The rule covers
   every selector, not only the nightly one the master plan named: the
   merge queue excludes the same six ids, and a stale id there puts a
   slow test back in the queue.
3. **A repeated id is an error.** This enforces the rule that no module
   imports a test class with tests in it, for the whole suite and after
   this plan ends. It does not catch tests repeated through inheritance,
   which have different ids; phase 5 deals with those.
4. **Step titles are not commands.** The guard stops reading `name:`
   lines, and requires `run` to be a whole word.
5. **Package rules live in `check-test-modules.py`**, which runs on
   every commit and needs no stestr. For each `tests/test_*/` directory
   that holds a `.py` file:

   - `__init__.py` exists and holds nothing but comments and a
     docstring, so it cannot re-export a class;
   - there is no `tests/test_<name>.py` of the same name;
   - every other file is named `test_*.py`. A `vhd.py` would never be
     discovered, and shared code belongs in `tests/helpers/`;
   - there are no packages inside it;
   - each module has its own bullet in `docs/testing/harness.md`.

   A directory holding only `__pycache__` is ignored, because switching
   branches leaves those behind.
6. **Every mutation harness has `--list`, in one format:** the case
   name, `integration` or `rust`, then the target. The check runs each
   harness instead of parsing shell, and a new harness without `--list`
   fails it. It runs from `check-test-partition.sh`, which already has
   the list of tests.
7. **The move checker compares two directory trees and two id lists**,
   and knows nothing about git or stestr. A wrapper,
   `check-moved-tests.sh`, exports both revisions with `git archive`,
   lists the tests in each and calls it. The comparison is then testable
   without either, and no checkout is touched.
8. **It compares all of `tests/`, not the module being split.** Code
   moves to `tests/helpers/` as well as into packages, and an unexpected
   change elsewhere in a move should show up too.
9. **Changes fall into three classes:**

   | Class | Examples | Result |
   |-------|----------|--------|
   | Allowed | An identical statement in another file | Counted |
   | Listed | Imports, module docstrings, new or removed Python files, stale timing rows | Printed for the reviewer, exit 0 |
   | Refused | Any other added, missing or altered statement or comment block, or any other file | Printed as a diff, exit 1 |

   A statement is compared as whole lines, from its first decorator to
   its last line. A comment block between statements is an entry of its
   own.
10. **It checks what names refer to, not only text.** For each moved
    statement, every module-level name it uses is followed through
    imports within `tests/` to a definition, in both revisions. A name
    that reaches a different definition, or none, is refused. So is a
    name bound twice in one module where it was not before.
11. **It compares ids and selections.** Ids are compared as a multiset
    after dropping the module inside a package, so
    `test_convert.test_vhd.TestX.test_y` equals
    `test_convert.TestX.test_y`. Each job and matrix leg must select the
    same tests in both revisions, using each revision's own Makefile.
    Equal counts are not enough, because one test can replace another.
12. **A deliberate exception is named on the command line.**
    `--expect-changed NAME` covers a statement, or a comment block by
    its first line. `--expect-dropped REGEX` covers removed ids, for the
    90 repeats in phase 5. Each fails if it matches nothing, so a stale
    exception cannot be copied from one phase to the next.
13. **Whoever makes the move runs the checker, not CI.** A CI step would
    refuse every ordinary change to a test. Its own tests do run in CI.
    Each phase pastes the command and its output into the pull request.
14. **It is deleted when the plan ends**, by the pull request that
    closes phase 8. The guards in decisions 1 to 6 are permanent. If
    `test_bench.py` is split later, git history has the checker.
15. **It shares no code with `check-moved-items.py`**, the checker being
    written for [the VMM split](/components/instar/plans/PLAN-vmm-main-split/). That one needs
    a Rust lexer, and this one uses Python's `ast` and `tokenize`. They
    do share conventions: the three classes, `--expect-changed`, and
    being run by hand.

Decision 10 was put to the operator on 2026-12-28, who chose to include
it. It is the largest part of the checker, and only one name is known to
be ambiguous today. The case for it is that this is the one way a move
can go wrong with every other check green: the text matches, the test
exists, it runs in the right job, and it may still pass while asserting
something else.

## Steps

Sequential, in this phase's one worktree. Each committed step is one
commit and runs `pre-commit run --all-files` first. No step needs cargo,
Docker or a built `instar`.

Constraints for every brief: Python wraps at 120 columns, uses single
quotes except for docstrings, and runs under `python3 -I`, where a
script's own directory is not on `sys.path`. No Python inside shell
files. `tools/comment-block-baseline` gives
`tools/ci/check-test-partition.py`, `tools/mutate-differencing.sh` and
every file in `tools/mutate/` no room to lengthen their long comment
blocks. Cite no plan phases outside `docs/plans/`.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | high | opus | none | Tighten `tools/ci/check-test-partition.py` to decisions 1 to 4. (i) In `discover_jobs`, stop the step title `Test the stestr run-integrity guard` in `functional-tests.yml` becoming a job: ignore a match on a `name:` line, and require whitespace or end of line after `run`. The real `stestr run test_oslo_crossval` must still be found. (ii) In `main`, fail if any job selects no test. In `check_matrix_partition`, fail if any leg selects none, including a leg with no selector whose baseline is empty. (iii) Collect every literal `module.Class.test` id from the include and exclude sources of all jobs and legs, unescaping `\.`, and fail on any that is not in the list. Both the merge-queue lookahead and the nightly alternation hold six. Say in the docstring that wildcards such as `TestConvert.*Vhd` are covered only by (ii). (iv) Fail on an id that occurs twice in the input, and say in the message that a test class was probably imported by another module. Follow the existing style: every section reports whatever the earlier ones found, and each failure ends with how to fix it. In `tools/ci/test_check_test_partition.py`, give the six tests whose fixtures leave a selection empty a fixture that does not, without weakening what they assert; keep every other test. Add tests for each new failure, for the step title, and for the two renames in the master plan's Situation table: flat `test_convert_vhd.` and packaged `test_convert.test_vhd.` must both fail. Run `tools/ci/check-test-partition.sh`: it must pass and list no `workflow-inline:guard`. Subject: `Fail the partition guard on empty selections.` |
| 1b | medium | opus | none | Teach `tools/ci/check-test-modules.py` about packages, to decision 5. `on_disk` returns paths relative to `tests/`, such as `test_convert/test_vhd.py`; `BULLET_RE` accepts one optional directory; messages name the full path. Report each broken package rule separately. Decide whether `__init__.py` holds code with `ast`, not by its size. Update the docstring, which says only the top level is scanned, and the sentence introducing the list in `docs/testing/harness.md`. Extend `tools/ci/test_check_test_modules.py` with a test per rule, a package documented correctly, an undocumented module in a package, a bullet for a packaged module that does not exist, and a directory holding only `__pycache__`. In `tools/ci/test_check_test_partition.py`, make `_real_test_ids()` read packages too, and test that against a temporary directory. Subject: `Check test packages in the module list guard.` |
| 1c | medium | opus | none | Check the ids in the mutation harnesses, to decision 6. Add `--list` to `tools/mutate/output-integrity.sh`, `image-lock.sh`, `address-policy.sh` and `descriptor-bound.sh`, printing one line per target in the format of `tools/mutate-differencing.sh --list`: case name, `integration` or `rust`, target. A case with several tests prints several lines. It must return before the dirty-tree check, any backup, build or mutation, and must respect case names given as arguments. `backups.sh` is a library, not a harness. Write `tools/ci/check-mutation-test-ids.py`: it takes `--test-ids FILE`, runs `--list` on `tools/mutate-differencing.sh` and on each harness in `tools/mutate/`, and fails if an integration target names nothing. A target may be an id or a prefix ending at a dot, because `image-lock.sh` names the whole module `test_image_lock`. It also fails if a harness has no `--list`, or if none lists any integration target, so that a format change cannot empty the check. Tests go in `tools/ci/test_check_mutation_test_ids.py`, using small fake harnesses. In `tools/ci/check-test-partition.sh`, write the unfiltered `stestr list` to a temporary file, stop hiding its errors, and run both checks over it, reporting both before exiting non-zero if either failed. Prove it on the real tree: change one id in `output-integrity.sh`, see the failure name the harness, case and id, and revert. Expect 69 distinct ids and one module. Subject: `Check that mutation harness test ids exist.` |
| 1d | high | opus | none | Write `tools/ci/check-moved-tests.py`, `tools/ci/check-moved-tests.sh` and `tools/ci/test_check_moved_tests.py` to decisions 7 to 14. The Python takes `--base-tree`, `--head-tree`, `--base-ids`, `--head-ids` and the two `--expect-` options. Read files with `ast` for statement spans and `tokenize` for comments. A span runs from the first decorator through `end_lineno`, as whole lines. Two statements on one line, or a file that does not parse, is an error and never a skip. Entries are compared as a multiset over every `.py` under `tests/`; pair a missing entry with an added one of the same name to print a diff. For decision 10, collect the names each statement loads, except those bound in the statement's own scopes, using `symtable` if it is simpler than walking scopes by hand; map each module's top-level bindings; follow `from x import y` while `x` is a file under `tests/`; compare the text of the definition reached, or the import itself for anything outside `tests/`. Refuse `import *` of a module under `tests/`. State in the docstring what is not checked: attributes reached through a module object, names inside strings, and the order of statements within a file. For decision 11, load `check-test-partition.py` with `importlib`, as its tests do, and use its job and leg discovery on each tree's own Makefile, workflows and runner scripts. The wrapper takes `--base` (default: the merge base with `origin/develop`) and `--head` (default `HEAD`), refuses to run with uncommitted changes under `tests/` or in the Makefile when the head is `HEAD`, builds a virtual environment as `check-test-partition.sh` does, exports both revisions into a temporary directory with `git archive`, and runs an unfiltered `stestr list` in each. Tests must show it accepting a module split into a package, a constant moved to `tests/helpers/`, and a class that gains only imports; listing a changed docstring or import; and refusing a changed literal, an edited or dropped comment inside a class and between classes, a dropped decorator, a changed `setattr` loop, a missing test, a test collected twice, a name that now reaches a different definition, a name that reaches none, a name newly bound twice, a selector that swaps one test for another at the same count, and an unused `--expect-` option. Two tests run on the real tree: comparing it with itself is clean, and rejoining the entries and blank lines of each of the five modules reproduces the file exactly. Subject: `Add a checker for tests that only move.` |
| 1e | high | opus | worktree | Rehearsal; nothing from this step is kept. In a throwaway worktree of this branch, with throwaway local commits, turn `tests/test_convert.py` into a package of two modules following the master plan's rules: `test_vhd.py`, holding the classes the `convert-vhd` job selects, and `test_rest.py`, holding everything else. Before changing a selector, run `tools/ci/check-test-partition.sh` and record what it says: it must fail. Then update the `convert-vhd` selector, both halves of the merge-queue and nightly split, the harness ids and the documentation bullets, until `check-test-partition.sh`, `check-test-modules.py` and `check-moved-tests.sh` all pass. Report the full output of the last. Then make eight separate edits, confirming each is refused and by which check: change a digit in an assertion; delete a comment line inside a class; delete a comment between classes; drop a decorator; delete one test; import a test class into the other module; delete `__init__.py`; point an import at a different constant of the same name. Report anything legitimate that was refused, anything wrong that was accepted, and anything phase 3 should know. Do not alter the scripts. Remove the worktree and its branch afterwards. |
| 1f | medium | sonnet | none | Documentation. `docs/development/conventions.md`: in the "Scripts" list, correct the `check-test-modules.py` entry, and add `check-mutation-test-ids.py` and `check-moved-tests.sh`, the latter with its command line and the statement that it is run by hand for a pull request that moves tests. Update the paragraph on `check-test-partition.sh` there, and "CI job layout and the partition guard" in `docs/testing/running.md`, to say that it also fails on an empty selection, a selector naming a missing test, a repeated id and a stale harness id. In the harness section of `docs/testing/differencing.md`, say that `--check-patterns` does not check test ids and name what does, and mention `--list` for the harnesses in `tools/mutate/`. Use no source line numbers, which the `docs-line-references` hook refuses. Leave `AGENTS.md` alone; its advice on adding a module still holds. Subject: `Document the test move guards.` |

The management session reviews 1d by reading its tests before its code,
and fixes anything 1e finds as a revision to the commit concerned before
the branch is pushed.

## Risks and mitigations

- **The checker accepts something it should refuse.** Its tests are
  written from the list of ways a move goes wrong, and step 1e attacks
  it with real edits. After 1d, the management session uses the
  `mutation-check` skill to confirm that each refusal has a test that
  notices its loss.
- **Decision 10 refuses legitimate moves**, and people learn to ignore
  it. The rehearsal moves all 64 classes of the largest module. If that
  produces a false refusal which cannot be fixed simply, tell the
  operator before the branch is pushed.
- **Fixing the six old tests hides a regression.** The management
  session reads that part of 1a's diff itself, and checks that each test
  still asserts what it did.
- **The VMM split's phase 1 edits the same places.** Its branch also
  changes `docs/development/conventions.md` and the row next to this
  plan's in `docs/plans/index.md`. Whichever lands second rebases. It
  does not touch the mutation harnesses, though its later phases do.

## Definition of done

- [x] `tools/ci/check-test-partition.sh` passes, lists no
      `workflow-inline:guard`, and reports 50 tests for `convert-vhd`,
      327 for `convert-qcow2` and 6 for the nightly.
- [x] Both renames in the master plan's Situation table fail the guard.
- [x] Every partition guard test that existed before still exists.
- [x] Deleting a package's `__init__.py` fails `check-test-modules.py`.
- [x] Changing any one integration id in a harness fails
      `check-test-partition.sh`.
- [x] `tools/ci/check-moved-tests.sh` over this branch passes with no
      `--expect-` option, because this phase changes nothing in
      `tests/`: `git diff --stat origin/develop...HEAD -- tests/` is
      empty.
- [x] The rehearsal's eight edits were each refused, and its result is
      recorded below.
- [x] `python3 -m unittest discover -s tools/ci -t tools/ci` and
      `pre-commit run --all-files` pass.

## Back brief

Before executing any step, back brief the operator on your understanding
of this plan and how the work aligns with it.

One gate follows step 1e. Show the operator the checker's output for the
rehearsed move before phase 2 is planned, because that output is what
every later pull request will offer in place of a line-by-line review.

## Rehearsal result

Run on 2026-12-29 (AEDT). `test_convert.py` became `test_vhd.py`, 15
classes in 1,376 lines, and `test_rest.py`, 49 classes in 7,109 lines.
The commits were made in a throwaway worktree, which has been removed.

Before any selector changed, all three tools failed. The partition guard
reported 50 orphans, an empty `convert-vhd` job, an empty nightly and 19
problems with harness ids. Once the selectors, ids and documentation
were updated, all three passed and the move checker needed no
`--expect-` option.

All eight edits were refused:

| Edit | Refused by |
|------|------------|
| Change a digit in an assertion | Move checker |
| Delete a comment inside a class | Move checker |
| Delete a comment between classes | Move checker |
| Drop a decorator | Move checker |
| Delete a test | Move checker |
| Import a test class into the other module | Move checker, partition guard |
| Delete `__init__.py` | All three |
| Point an import at a different constant | Move checker |

Five more edits were tried, looking for a way through:

| Edit | Outcome |
|------|---------|
| Change a digit in a golden file | Was only listed by file name. The checker now refuses it |
| Leave the timing rows with their old ids | Was not reported. The checker now lists them |
| Move a comment above another class | Listed for the reviewer |
| Point a harness case at a different test that exists | Not reported |
| Drop the `$$` that ends the queue selector | Not reported, because it selects the same tests today |

The last two are outside `tests/`, so a reviewer reads them in the
ordinary diff, which is short: the rehearsal changed four Makefile lines
and four harness lines.

What phase 3 should know:

- `test_convert\.test_vhd\.TestConvert.*Vhd` selects the same 50 tests,
  and has to go in both the `stestr list` and `stestr run` lines. If VHDX
  has its own module, the selector has to name both.
- The harness ids to change are `FIXED_CONVERT` and one literal in
  `mutate-differencing.sh`, and `NO_CREATE` and `DEVICE` in
  `output-integrity.sh`.
- 302 rows of `tests/stestr-timing.txt` change, and the file is sorted.
- Two class docstrings in `test_adversarial.py` name
  `tests/test_convert.py`. Correcting them needs `--expect-changed`, once
  for each class.
- Nothing checks the mentions in `docs/commentary/reading-order.md`,
  `output_finish.rs`, `vmdk_create.rs` and `check-testdata-fixtures.sh`.
- `make clean-tests` does not remove a package's `__pycache__`.

## Execution notes

- 2026-12-29 (AEDT): the operator approved pushing and opening the pull
  request in advance, provided every item above passes, with the
  rehearsal output in its description. That replaces the gate after step
  1e.
- Step 1a found that `test_prose_about_stestr_run_is_not_a_job` could not
  fail, and fixed its fixture.
- Step 1c lists a third kind of target, `check`, for one case in
  `image-lock.sh` that runs a script. A package is refused as a target:
  `python3 -m unittest` runs nothing for one and exits non-zero, which a
  harness counts as a caught mutant.
- Step 1d does not use `tokenize`. Whatever lies between two statements
  has to be blank or a comment, and anything else is an error. It goes
  further than decision 10 by refusing `__file__` used from a different
  directory, and by telling apart identical functions that call
  different helpers.
- Both test lists are made with no testdata visible. The four
  `test_map.TestMapCrossProfile` tests and the scenario expansions are
  therefore compared as source only.
- 52 mutants of the move checker were all caught by its tests, as were
  five more of the code added after the rehearsal.
