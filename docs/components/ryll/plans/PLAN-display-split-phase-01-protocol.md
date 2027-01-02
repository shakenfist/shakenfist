# Splitting the display.rs files, phase 1: protocol messages

Master plan: [PLAN-display-split.md](/components/ryll/plans/PLAN-display-split/).

**Planning effort:** medium. **Review effort:** medium; the move is
checked by script, so read the edits around it.

**Gate:** no step runs until
[#995](https://github.com/shakenfist/ryll/pull/995) has merged. This
plan is written against its head, `bf36a3f1`, and the line numbers
below are that version's.

## Scope

In: moving everything in `shakenfist-spice-protocol/src/messages/display.rs`
except its module doc and one helper into seven child modules, with
each type's tests; and doc-link checking for the protocol crate.

Out: the renderer; any change to a type, reader, writer or test;
moving the `io::Result` draw readers onto `BoundedReader` (#136).

## What the survey found

The master plan's section was right about the shape of the file and
which types it holds. Four things needed correcting or adding. The
commit that adds this file corrects the first in the master plan.

1. **#995 changes the file.** It is 3,264 lines there (1,751 code,
   1,513 tests), not 3,153. The PR adds `JpegAlphaHeader` (730-786)
   and two tests, all belonging in `image.rs`.
2. **`geometry.rs` is not one contiguous block.** `SpiceBrush`
   (180-248) sits between `SpicePoint` and `SpiceQMask`.
3. **Four doc links break when moved, and CI would not notice.**
   `make lint` checks doc links for `ryll` and
   `shakenfist-spice-renderer` only. The links are
   `super::vd_agent::MonitorsConfig` (1319), `StreamReport` (1595),
   `DrawCopy` from `image.rs` (807, 842), and `BoundedReader` in the
   module doc (14), once the parent stops importing it. The protocol
   crate already has one broken link, to
   `capabilities::DISPLAY_CODEC_H264`, for the same reason.
4. **No production item needs more visibility.** Every private item
   is used only by its own child, except `write_sized_bytes`, which
   stays in the parent where its children can see it.

Nothing names a `messages::display::` path, `display` is a private
module, and its 42 public names collide with none of its siblings'.
There are 53 tests in the file (51 on `develop`).

### The partition

| Child | Code lines | Test lines | Size | Tests |
|---|---|---|---:|---:|
| `geometry.rs` | 26-179, 249-282 | 1771-1895 | 313 | 7 |
| `draw_ops.rs` | 180-248, 283-529 | 2941-3263 | 639 | 15 |
| `image.rs` | 530-873 | 2289-2554 | 610 | 9 |
| `draw_copy.rs` | 874-1208 | 2270-2288, 2555-2940 | 740 | 11 |
| `surface.rs` | 1209-1348 | 1896-1975 | 220 | 4 |
| `stream.rs` | 1349-1625 | 1976-2131 | 433 | 5 |
| `client.rs` | 1626-1751 | 2132-2204 | 199 | 2 |
| `display.rs` keeps | 1-25 | 1758-1770, 2207-2269 | ~125 | 0 |

Sizes exclude each new file's imports and module doc.

## Decisions

1. **Glob re-exports: `mod geometry; pub use geometry::*;`.** The
   split modules in `ryll/` use explicit lists, so this is the choice
   most open to argument. The immediate parent, `messages/mod.rs`,
   uses globs, and this module's purpose is to export everything it
   holds. A glob cannot drop one of 42 public names from a published
   crate's API; a hand-written list can.
2. **Children import each other's types through the parent**
   (`use super::{Rect, SpicePoint};`), not by sibling path, so a type
   can move again without touching its users.
3. **Shared test helpers go in an inline `#[cfg(test)] mod
   test_support` in `display.rs`**, as `pub(super)` functions: `le32`,
   `rect`, `descriptor` and the five `*_image` helpers. `head`,
   `stream_create`, `bitmap_header`, `draw_copy`,
   `hand_laid_draw_copy` and `draw_copy_body` each have one user, and
   move with it.
4. **Tests stay inline in each child.** That is the convention in this
   crate, and no file passes 850 lines with them.
5. **Turn on doc-link checking for this crate first.** It is one `-p`
   in the `Makefile` and one link fixed. Without it, the only check
   on item 3 above is a command somebody has to remember, and the
   next move has the same hole.
6. **The module doc stays on `display.rs`.** Each child gets a one or
   two line `//!` of its own.

## Step plan

One sub-agent can carry 1b to 1e in turn, since each needs the same
reading. Every step is its own commit, which builds and passes tests.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | low | sonnet | none | In the `Makefile` lint recipe, add `-p shakenfist-spice-protocol` to the `cargo doc` command that names `-p ryll -p shakenfist-spice-renderer`. Fix the broken link to `capabilities::DISPLAY_CODEC_H264` in that crate with a path that resolves. Rustdoc's "links to private item" warnings are not failures; leave them. If #995 or later work added other broken links, fix those too. Commit: `Check the protocol crate's doc links.` |
| 1b | medium | sonnet | none | First re-derive the partition above if `display.rs` differs from `bf36a3f1`. Create `test_support` (decision 3), then `messages/display/geometry.rs`. Cut and paste whole lines: no rewording, reordering or reformatting. Give the child only the imports it uses and prune the parent's, since clippy denies unused imports. Its tests need `use crate::messages::assert_round_trip`. Commit: `Move display geometry types to a module.` |
| 1c | medium | sonnet | none | The same for `draw_ops.rs`, then `image.rs`, one commit each. `draw_ops.rs` must import `WireType` though it never names it: it calls `SpicePoint::decode` and `SpiceQMask::decode`. `image.rs` uses `super::write_sized_bytes`, and its two links to `DrawCopy` need the path `super::DrawCopy`. |
| 1d | medium | sonnet | none | The same for `draw_copy.rs`. Its tests use `ImageDescriptor`, `ImageType`, `bitmap_flags` and `clip_type`, which its production code does not, so the test module imports them. The comment `// --- Image and DRAW_COPY tests ---` spans two children; replace it with nothing. |
| 1e | medium | sonnet | none | The same for `surface.rs`, `stream.rs` and `client.rs`, one commit each. The link in `surface.rs` becomes `crate::messages::vd_agent::MonitorsConfig`; the one to `StreamReport` in `stream.rs` becomes `super::StreamReport`. When the parent no longer imports `BoundedReader`, give the module doc's link a full path. |
| 1f | low | sonnet | none | Delete the `messages/display.rs` line from `tools/source-size-baseline` by hand; `--update` would touch other entries. In `docs/extending.md`, where it says `messages` has one submodule per channel, add that `display` is itself split into submodules by kind of message. Leave the old path in completed plans alone. Commit: `Drop display messages from the size baseline.` |

## Checking the move

Run from the worktree. `BASE` is the commit before step 1b.

Lines that differ, ignoring blanks, imports, module lines and module
docs. Expect only the reworded links, the dropped section comment,
the `test_support` signatures, and the repeated `mod tests` wrappers:

```bash
D=shakenfist-spice-protocol/src/messages/display
norm() { grep -vE '^\s*$|^\s*(pub )?use |^\s*(pub )?mod |^\s*//!' | sort; }
diff <(git show "$BASE:$D.rs" | norm) <(cat "$D.rs" "$D"/*.rs | norm)
```

A multi-line `use` leaves its inner lines in the output, which is
expected.

Test names, before and after. Expect no difference, and 53 names:

```bash
make fetch target-dir
eval "$(make -s print-DOCKER_RUN_OFFLINE) ryll-dev \
    cargo test --frozen -p shakenfist-spice-protocol --lib -- --list" \
    | sed -n 's/: test$//p' | grep '^messages::display::' \
    | sed 's/.*:://' | sort
```

Then `pre-commit run --all-files`, `make lint`, `make test`, and the
three fuzz targets which use these types: `make
fuzz-build-fuzz_client_bound`, `fuzz-build-fuzz_server_bound` and
`fuzz-build-fuzz_jpeg_alpha`. `make package-check` needs a clean tree,
so it runs after the last commit.

## Risks and mitigations

* **#995 changes again before it merges.** Line numbers go stale. Step
  1b re-derives them, and the line diff catches anything missed
  because it compares against the real base.
* **Another pull request edits the file during the move.** The
  management session checks open pull requests for this path before
  step 1b and again before the push.
* **A test is lost or silently not compiled.** The name comparison
  catches it; a passing test run would not.

## Definition of done

- [x] The line diff shows only the differences listed above.
- [x] The test name lists before and after are identical.
- [x] `messages/display.rs` is under 200 lines and no child is over 850.
- [x] `git diff <merge base> -- shakenfist-spice-renderer
      shakenfist-spice-protocol/fuzz` is empty: no consumer changed.
- [x] `make lint` checks the protocol crate's doc links, and passes.
- [x] `messages/display.rs` is gone from `tools/source-size-baseline`,
      and no line was added.
- [x] Pre-commit, `make test`, the fuzz builds and `make package-check`
      pass.

## Execution notes

* 2027-01-01 (AEDT): #995 merged as `01113b40`. `messages/display.rs`
  is byte-identical to `bf36a3f1`, so the partition stands.
* The operator confirmed decision 1 (globs), and approved pushing and
  opening the pull request once the definition of done passes.
* #995 left `develop` failing the size ratchet: the renderer's
  `display.rs` is 7,043 lines against a ceiling of 6,865. #1006 raises
  the entry, so this phase does not. The branch was rebased once #1006
  had merged as `4e1db851`, and every check was run again.
* Results: `display.rs` is 117 lines and the largest child,
  `draw_copy.rs`, is 757. All 53 test names match. The moved lines were
  also compared in order against the partition, which the sorted diff
  above cannot do; only the four doc links differ.
* Children import `WireType` from `crate::messages`, not through the
  parent, which no longer uses it.

## Back brief

Before step 1a, confirm that #995 has merged, say whether the file
still matches the partition, and restate decision 1, since changing
the re-export style afterwards means touching every step.
