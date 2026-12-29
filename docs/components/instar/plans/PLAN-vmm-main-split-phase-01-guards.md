# Splitting the VMM's main.rs phase 1: guards and move checker

## Status: In progress

## Prompt

Before responding to questions or discussion points in this document,
explore the instar codebase thoroughly. Read relevant source files,
understand existing patterns (VMM structure, guest operation layout,
shared crate conventions, test infrastructure), and ground your answers
in what the code actually does today. Do not speculate about the
codebase when you could read it instead. Flag any uncertainty explicitly
rather than guessing.

This is phase 1 of [PLAN-vmm-main-split.md](/components/instar/plans/PLAN-vmm-main-split/),
which holds the target layout and the rules every move follows.

## Planning effort

High, as the master plan asks. The guards are small, but later phases
rest on the move checker: if it accepts a change it should have refused,
nobody will find that change in a 2,000-line move.

## Scope

In:

- the three checks that read `main.rs` alone and would go quiet as code
  leaves it: `tools/ci/check-vcpu-cpuid.py`,
  `tools/ci/check-run-guest.py`, and the
  `every_path_shaped_key_is_classified` test in
  `src/vmm/src/fetch/scope.rs`;
- `tools/ci/check-moved-items.py` and its tests;
- a rehearsal of one real move, which is then discarded;
- the documentation of all of these.

Out:

- moving any code, which starts in phase 2;
- the mutation harnesses. Their patterns fail loudly when code moves, so
  each phase repoints its own;
- stale references to `main.rs` in prose, which belong to phase 8.

## What the survey found

Surveyed against `71f40d11`. Nothing under `src/vmm` or `tools` changed
since the master plan's survey at `2dc7946f`.

**Two of the master plan's claims needed correcting**, and both are
corrected there in the commit that adds this file.

1. **A third check reads only `main.rs`.**
   `every_path_shaped_key_is_classified` takes `include_str!("../main.rs")`
   and requires every path-shaped `-o` key in it to be classified by the
   URL and file type gates. It is a security check: an unclassified key
   is a path an operator could point at a URL. As the parsers move, a
   new key in another file goes unseen. It would fail only once
   `backing_file` or `data_file` had left `main.rs` altogether.
2. **58 mutation cases name the file, not 52.** The earlier count missed
   six whose search text is held in a variable or a `$'...'` string.

**What holds as written:** both guards pass with a run loop removed,
reporting 16 instead of 17, and `check-vcpu-cpuid.py` passes with no
vCPU at all. `check-run-guest.py` already refuses a source with no run
loop.

**What the design has to respect:**

- Running today's guards once per file does not work. Every file but
  `main.rs` fails, because the helper is not defined there. Whether the
  helper exists, and how many sites there are, are questions about the
  crate.
- All 17 functions that call `create_vcpu` also call `setup_cpuid`,
  `set_sregs` and `run_guest` themselves. Neither guard uses this.
  `check-vcpu-cpuid.py` scans past the end of the function, so a vCPU
  with no CPUID passes if a later function calls `setup_cpuid` before
  its own `set_sregs`. `check-run-guest.py` compares totals, so one
  spare call offsets a missing one.
- No other file in the crate trips either guard's patterns. The mentions
  in `io_thread.rs` are comments, strings and the definition of
  `fatal_error`.
- `backing_file` and `data_file` occur as literals in two files only:
  `main.rs` and `scope.rs`. A scan that includes `scope.rs` would find
  both there and could never fail its own "is it reading literals"
  assertion.
- Under `python3 -I` a script's own directory is not on `sys.path`.
  `check-vmdk-split-pins.py` shows the existing way round that.
- `ci-tooling` checks out one commit, so nothing there can compare
  against a base revision. It discovers `tools/ci/test_*.py` by itself.
- The crate has 391 multi-line strings, 258 of them holding braces and
  eight with lines starting in column 0, plus raw strings such as
  `r"C:\"`. Splitting items on lines or by counting braces in raw text
  gives wrong answers.
- `rustfmt` will re-wrap signatures once `pub(crate)` is added: 22
  top-level functions already exceed 89 columns of the 100 allowed.
- About 390 private struct fields and 60 private methods are candidates
  for wider visibility, so visibility changes will be common.
- Nothing depends on log targets or module paths: `escape.rs` turns
  targets off.

**A justification that is no longer true.** The guards, `AGENTS.md`,
`docs/guest-architecture.md` and `functional-tests.yml` say that no
pull-request job starts a guest. `integration-core` runs on pull
requests and passes `/dev/kvm` to instar. The guards still earn their
place: they need no KVM or build, and they name the faulty line.

## Decisions

1. **The guards take a file or a directory, and default to
   `src/vmm/src`.** `--source` keeps its name. A shared module,
   `tools/ci/vmm_source.py`, holds what both need: reading the crate,
   stripping line comments and finding function bodies. Each guard
   currently has its own copy of the last two.
2. **Sites are checked per function.** A function that calls
   `create_vcpu` must itself call `setup_cpuid` before `set_sregs`, and
   must call `run_guest`. This replaces the comparison of totals and
   closes both weaknesses above. It is stricter than the master plan
   asked for, and worth doing now because the later phases put the
   functions that vouch for each other in different files.

   A shared launcher, listed as future work, would create the vCPU in
   one function and run it in another. It would have to change this
   rule, and should.
3. **Each helper is defined exactly once in the crate.** Two definitions
   are refused even if both are sound, because a call site does not say
   which it uses.
4. **The key scan reads the crate from disk when the test runs**,
   through `CARGO_MANIFEST_DIR`, and skips `fetch/scope.rs`.
   `include_str!` needs a fixed list of files, and a list is what went
   stale here.
5. **The move checker compares tokens, not lines.** It splits source
   into tokens: strings, characters, lifetimes, comments, words and
   punctuation. Whitespace between tokens is ignored, as is a trailing
   comma before a closing bracket, which is all `rustfmt` changes when
   it re-wraps a signature. String contents and comment text are
   compared exactly, apart from a comment's indentation.
6. **It finds files by following `mod` declarations from `main.rs`.** A
   file nobody declared is not compiled, so its items are missing, and
   its tests have stopped running without a failure.
7. **Every item carries the attributes of the modules around it.** Tests
   that lose the `#[cfg(test)]` on their module, or code that gains it,
   are therefore reported.
8. **Changes fall into three classes:**

   | Class | Examples | Result |
   |-------|----------|--------|
   | Allowed | `use` lines, `mod` lines, visibility, new `//!` module docs | Counted, and the last two printed |
   | Listed | A path that differs only in its `crate::`, `super::`, `self::` or module prefix | Printed for the reviewer, exit 0 |
   | Refused | Anything else | Printed as a diff, exit 1 |

   Paths are listed rather than ignored because two modules can hold
   different functions of one name. The crate already has two
   `clear_nonblock`, so where a changed path ends in a name defined more
   than once, it is refused.
9. **A deliberate edit is named on the command line.**
   `--expect-changed NAME` prints that item's diff and passes. It fails
   if the item did not change, so a stale exception cannot sit in a
   command that gets copied from phase to phase. Phase 2 needs this for
   `ACTIVE_MMIO_BASE`.
10. **The checker is run by whoever makes the move, not by CI.** A CI
    step would refuse every ordinary change to the crate. Its tests do
    run in CI. Each phase pastes the command and its summary into the
    pull request. It compares `--base`, by default the merge base with
    `origin/develop`, against the working tree or `--head`.
11. **It is removed when the plan ends.** Phase 9 uses it over the whole
    range and then deletes it in the pull request that closes the plan.
    A lexer nobody runs is something to maintain for nothing.

The decision most open to argument is 5. The alternative is `syn`, a
real Rust parser. It discards ordinary comments, and comments are the
part of a move most easily lost, so it would need a second mechanism to
do the more important half. It would also add a Rust tool to build. The
cost of the choice is a hand-written lexer, and decision 5 is only safe
if that lexer is tested against the whole crate, as step 1c requires.

## Steps

Sequential, in this phase's one worktree. Each committed step is one
commit and runs `pre-commit run --all-files` first.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | high | opus | none | Make `tools/ci/check-vcpu-cpuid.py` and `tools/ci/check-run-guest.py` read the whole VMM crate. Add `tools/ci/vmm_source.py` with: a reader taking a file or a directory and returning `(relative path, lines)` for each `.rs`, sorted, failing if there are none; the `code()` comment stripper both guards now duplicate; and a function-span finder that, like the present `helper_span`, relies on `rustfmt` closing a function with `}` at the indentation of its `fn`. Import it under `python3 -I` the way `check-vmdk-split-pins.py:36` does. `--source` accepts either form and defaults to `src/vmm/src`. Rules: `setup_cpuid` and `run_guest` are each defined exactly once in the crate; every function calling `create_vcpu` calls `setup_cpuid` before `set_sregs` and calls `run_guest`, all within its own body; a `create_vcpu` outside any function the finder can read is a failure, not a skip; no vCPU `.run()` outside `run_guest`; zero vCPUs is a failure in both; every complaint names file and line; the success line still states the count (17). Keep the existing checks on the helpers' bodies. Extend `tools/ci/vmm_source_guard.py` so a test can supply several files, keep every existing mutation test, and add: an unguarded vCPU in a second file; a correct vCPU in a second file, accepted and counted; the helper living in a different file from its callers; a helper defined twice; a vCPU vouched for only by a later function; a spare `run_guest` call failing to offset a missing one; a crate with no vCPU. In `.github/workflows/functional-tests.yml` add the missing `-I` to the CPUID step and correct both steps' comments: `integration-core` does start guests on pull requests, and the reason for the guard is that it needs no KVM or build and names the line. Leave each step's `if:` exactly as it is, which `check-ci-guard-steps.py` enforces. Subject: `Read the whole VMM crate in the vCPU guards.` |
| 1b | medium | sonnet | none | In `src/vmm/src/fetch/scope.rs`, change `every_path_shaped_key_is_classified` (near line 640) to scan every `.rs` file under `concat!(env!("CARGO_MANIFEST_DIR"), "/src")`, read at run time and recursively, except `fetch/scope.rs`. Skip that file by its path, and say in a comment why: it holds the classified keys as literals, so including it would make the "scan found" assertion impossible to fail. Keep the backwards-from-the-suffix matching and its comment. Move the matching into a helper taking `&str`, so the key set is the union over files, and have the unclassified message name the file. Assert that more than one file was read. Correct the comment and the assertion message that say `main.rs`. A scan of the crate today yields exactly `backing_file`, `data_file`, `data_file_raw`, `luks_passphrase_file` and `qcow2_password_file`, so nothing new needs classifying; if you see another key, stop and report it. Prove it works: temporarily add a literal `"probe_file"` to `src/vmm/src/backing.rs`, see the test fail naming that file, and revert. Run tests only through the Makefile (`make test-rust`, or `make test-rust-one`; read its usage in the Makefile). Subject: `Scan the whole crate for path-shaped keys.` |
| 1c | high | opus | none | Write `tools/ci/check-moved-items.py` and `tools/ci/test_check_moved_items.py` to decisions 5 to 11. Read revisions with `git show` and `git ls-tree` into memory; never check anything out. Lexer: normal, byte, C and raw strings with any number of `#`; character literals against lifetimes; line and doc comments; nested block comments, though the crate has none; everything else as words and single punctuation. Items: at depth zero, from the first attached comment or attribute to the closing `}` or `;`. A comment block separated by a blank line from what follows is an entry of its own, so section rulers cannot vanish. Descend into inline modules and file modules alike, honouring `#[path]` and Rust's rule for where a nested module's file lives; `resize_probe_tests.rs` and `in_place_probe_tests.rs` are the two unusual cases. `impl` blocks are compared by their members, so that a method gaining `pub(crate)` is allowed while a missing one is reported by name. Items are compared as a multiset: the crate holds repeated names, including 24 `mod tests` and two `const _`. Any input the lexer cannot read is an error, never a skip. Tests build small git repositories in a temporary directory. They must show it accepting a clean move, added visibility on a function, field and method, a re-wrapped signature, and a module inlined or moved to its own file; listing a changed path; and refusing a changed literal, a changed string that differs only in inner whitespace, a dropped or edited comment, a dropped attribute, a lost or gained `#[cfg(test)]`, a missing item, a duplicated item, two swapped statements, an undeclared file, a changed path ending in a name defined twice, and an `--expect-changed` item that did not change. Two tests run on the real crate: joining the lexer's tokens with the whitespace it skipped reproduces every file byte for byte, and comparing the crate with itself is clean. The whole suite should finish in under a minute. Subject: `Add a checker for code that only moves.` |
| 1d | high | opus | worktree | Rehearsal; nothing from this step is committed. In a throwaway worktree of this branch, move the qemu size parsing and human-readable formatting items out of `src/vmm/src/main.rs` into `src/vmm/src/size.rs`, following the master plan's rules, along with `resize_size_parser_tests`. Choose the items by what compiles. Run `make instar`, `./scripts/check-rust.sh fix`, and `make test-rust`. Then run `check-moved-items.py` and report its full output. Then make five separate edits to the moved code and confirm each is refused: change one digit in a constant, delete one comment line, swap two match arms, drop an attribute, delete one test. Report every case where the checker refused something legitimate or accepted something it should not have, and anything about the move that phase 3 should know. Do not alter the checker. |
| 1e | medium | sonnet | none | Documentation. `docs/development/conventions.md`, "Scripts" list: correct the `check-run-guest.py` and `check-vcpu-cpuid.py` bullets, add `vmm_source.py`, and add `check-moved-items.py` with its command line and the statement that it is run by hand for a pull request that moves code. `docs/guest-architecture.md`, near lines 973 and 1057: both guards read the whole crate and check each function. Correct "no pull-request job starts a guest" there and in the two `AGENTS.md` bullets, keeping those bullets no longer than they are. Cite no plan phases outside `docs/plans/`. Use no source line numbers, which the `docs-line-references` hook refuses. Subject: `Document the crate-wide vCPU guards.` |

The management session reviews 1c by reading its tests before its code,
and fixes anything 1d finds as a revision to 1c's commit before the
branch is pushed.

## Risks and mitigations

- **The checker accepts something it should refuse.** Its tests are
  written from the list of ways a move goes wrong, the lexer is proved
  lossless over the whole crate, and step 1d attacks it with real edits.
  After 1c, the management session uses the `mutation-check` skill on
  the checker to confirm each refusal has a test that notices its loss.
- **The checker refuses so much that people stop reading it.** The
  rehearsal is the test of this. A listing too long to read is a finding
  against decision 8, to be settled before phase 2.
- **Another plan edits the same files.** A plan to split five Python
  test modules was being written in this repository on 2026-12-28. It
  shares `tools/mutate-differencing.sh`, `tools/comment-block-baseline`
  and the end of `docs/plans/index.md` with this one, and no Rust. This
  phase touches only the index row. From phase 2 on, whoever plans a
  phase checks for an open branch of that plan first.
- **Code lands in `main.rs` while a move is in review.** The checker
  compares against the merge base, so a rebase that resolves a conflict
  by dropping the newer change is reported as a changed item only if it
  is run after the rebase. Each phase runs it again on the final head.

## Definition of done

- [x] `python3 -I tools/ci/check-vcpu-cpuid.py` and
      `python3 -I tools/ci/check-run-guest.py`, with no arguments, each
      report 17.
- [x] Moving `run_rebase_guest` into a second file leaves both reporting
      17, and deleting its `setup_cpuid` call there fails.
- [x] Neither guard passes on a crate with no vCPU.
- [x] Every guard mutation test that existed before still exists.
- [x] No check reads `src/vmm/src/main.rs` alone, apart from the
      mutation harnesses: `git grep -n 'main\.rs' -- tools/ci src/vmm`
      shows no other reader of it.
- [x] A new `"..._file"` literal outside `main.rs` fails
      `every_path_shaped_key_is_classified`.
- [x] `check-moved-items.py` is clean between `origin/develop` and this
      branch when given
      `--expect-changed` for `every_path_shaped_key_is_classified`,
      `rust_sources` and `path_shaped_literals`.
- [x] The rehearsal's five edits were each refused, and its result is
      recorded below.
- [x] `make test-rust`, `make lint` and `pre-commit run --all-files`
      pass.

## Back brief

Before executing any step, back brief the operator on your understanding
of this plan and how the work aligns with it.

One gate follows step 1d. Show the operator the checker's output for the
rehearsed move before phase 2 is planned, because that output is what
every later pull request will offer in place of a line-by-line review.

## Rehearsal result

Run on 2026-12-29 (AEDT) against the checker as first written.

Fourteen size items and `resize_size_parser_tests`, 825 lines, moved
from `main.rs` to `size.rs`. It built, lint passed, and `make test-rust`
gave 4,345 passes before and after, with the same test names apart from
the module path. The checker refused nothing in the move.

| Edit | Result |
|------|--------|
| One digit changed | Refused |
| One comment line deleted | Refused |
| Two match arms swapped | Refused |
| An attribute dropped | Refused |
| One test deleted | Refused |

Of 34 further edits, it refused every one that altered moved code, and
none that was legitimate. But a function in the wrong module, a section
heading dragged along, a private helper made `pub` and a false `//!`
line passed as a count, and callers still going through `main.rs` were
not mentioned. The operator saw this output and asked for the report to
name each of those. It now does, and the revised checker gives the same
verdicts on the same move, in 54 lines.

### What phase 3 should know

- `size.rs` needs an entry in `tools/comment-block-baseline`, because
  `parse_qemu_hex_size` carries a 17-line comment. Any new file that
  receives a long comment needs one.
- Four tests in `resize_size_parser_tests` are not about sizes:
  `image_format_names_match_qemu`, `resize_error_codes_have_messages`
  and the two `resize_args_*`. Two that are,
  `snapshot_human_vm_size_spot_checks` and
  `human_sizes_render_zero_with_its_unit`, sit in another module.
- `make instar` after `make test-rust` or `make lint` can fail with
  `GLIBC_2.34 not found`, since the images share `src/target`. Build
  first, or run `make clean-instar` between them.
- `make test-rust` in a new worktree fails unless `.cargo-cache/registry`
  and `.cargo-cache/git` exist, because docker creates them as root.

## Execution notes

- The checker is larger than this plan expected, about 2,000 lines in
  two files. Comparing text alone would accept a swapped import that
  makes an unchanged function call something else, so it also looks up
  what each name refers to.
- `--expect-changed` covers added and removed items as well as edited
  ones.
- `vmm_source.py` has a test file of its own, which was not planned.
- `backing::tests::test_concatenated_rw_boundaries_match_the_published_table`
  fails intermittently, which is
  [#1147](https://github.com/shakenfist/instar/issues/1147). Over 60
  alternating runs of the `instar` crate's tests it failed 13 times on
  `develop` and 12 on this branch, so this phase did not cause it.
