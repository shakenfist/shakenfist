# Phase 3: Three modules

Master plan: [PLAN-bugreport-split.md](/components/ryll/plans/PLAN-bugreport-split/).

## Planning effort

**Medium**, which is what the master plan allows -- "medium, if
phase 1's consumer table is good; high if it raised surprises".
Phase 1's table is good: every one of its sixteen rows was
re-checked name by name against the tree and only one row is
stale, in a way phase 2 caused rather than phase 1 getting it
wrong.

The survey did raise two surprises, but both are decisions this
plan takes rather than mechanics a step has to work out. One
destination file lands over the 800-line target; and the file's
module-level `allow(dead_code)` has to be re-sited across eleven
modules, now judged against a lint lane that did not exist when
the target layout was drawn. Decisions 1 and 3 settle them, and
settling them here is what keeps the planning at medium.

**Review effort: low.** Every commit but two is a move, and the
*Definition of done* gives a function-name invariant that fails
if any move loses, gains or renames a function. The two
exceptions -- the re-export deletion and the test-helper rename
-- are small and get their own commits.

## Scope

In:

* `git mv ryll/src/bugreport.rs ryll/src/bugreport/mod.rs`, and
  the split to eleven files: `ryll/src/traffic/{mod,ring,budget}.rs`,
  `ryll/src/snapshot/{mod,keyboard}.rs` and
  `ryll/src/bugreport/{mod,metadata,disconnect,assemble,zip,pedantic}.rs`.
* Tests move with the code they test, attributed per test.
* `mod traffic;` and `mod snapshot;` in `ryll/src/main.rs`.
* Repointing the imports in the eighteen files that name
  `crate::bugreport`, per phase 1's consumer table as corrected
  below.
* Deleting the `pub use shakenfist_spice_renderer::snapshots::{...}`
  block and its `#[allow(unused_imports)]`, and repointing the
  six files that reach `ChannelSnapshots` through it.
* Fixing `docs/diagnostics.md`'s `ChannelSnapshots` sentence,
  deferred to this phase by the operator in phase 1.
* Re-siting `#![cfg_attr(not(feature = "gui"), allow(dead_code))]`
  across the new modules.
* Renaming `testsupport::entry_bytes` to `zip_entry_bytes`, in a
  commit of its own.
* `tools/source-size-baseline` and `ARCHITECTURE.md`.

Out:

* **Any change that is not a move.** No reformatting, no
  renaming, no tightened types, no improved comment, in the move
  commits. The two deliberate non-moves above are separate
  commits for exactly this reason.
* `ReportSources` and the five
  `#[allow(clippy::too_many_arguments)]`. Phase 4's, and the
  count staying at 5 is a *Definition of done* item.
* Moving the five helpers to `ryll/src/png.rs` and
  `ryll/src/format.rs`. Phase 5's. They park in
  `bugreport/mod.rs` meanwhile -- decision 2.
* The CI gap phase 2 recorded: nothing *runs* ryll's tests
  outside the default feature set. Still unfiled, still out of
  scope, and this phase does not make it worse.
* Issues #784 and #548, out of scope for the whole plan.

## What the survey found

Eleven findings. Four change what the phase does (1, 2, 3, 8),
five are corrections to stale facts in the master plan and phase
1's table (5, 6, 7, 10, 11), and two are confirmations worth one
sentence each (4, 9).

### 1. The two biggest destination files, measured

The master plan's target layout was drawn before phases 1 and 2
ran, and says its line counts "are estimates for review, not a
specification". Here is the measurement, taken against
`ryll/src/bugreport.rs` at `c0aedd8` (4,357 lines: production 1
to 2,338, one flat `mod tests` 2,339 to 4,357).

| Destination | Code | Tests | Total | Plan's estimate |
|---|---:|---:|---:|---|
| `traffic/ring.rs` | 198 | 182 | 380 | 199 + ~200 |
| `traffic/mod.rs` | 412 | 112 | 524 | 411 + ~100 |
| `traffic/budget.rs` | 157 | 175 | 332 | 157 + ~180 |
| `snapshot/mod.rs` | 187 | 51 | 238 | 187 + ~160 |
| `snapshot/keyboard.rs` | 129 | 63 | 192 | 130 + ~65 |
| `bugreport/mod.rs` | 218 | 181 | 399 | ~90 + 0 |
| `bugreport/metadata.rs` | 175 | 140 | 315 | 144 + ~111 |
| `bugreport/disconnect.rs` | 233 | 77 | 310 | 233 + ~111 |
| `bugreport/assemble.rs` | 231 | 561 | 836 | ~230 + ~450 |
| `bugreport/zip.rs` | 327 | 470 | **797** | ~200 + ~260 |
| `bugreport/pedantic.rs` | 79 | 0 | 79 | 81 + 0 |

The code column is accurate: ten of eleven rows are within
seven lines of the estimate. The `bugreport/assemble.rs` row
originally read 186 and 747; step 3e measured the production
region it names as 231 lines and the finished file as 836. The
master plan's `~230` estimate was right all along and this
table's own measurement was the error -- which is worth knowing,
because the *Definition of done*'s file-size criterion was
derived from the wrong figure. `bugreport/mod.rs` is larger
because it holds the five helpers until phase 5 (decision 2),
and `bugreport/zip.rs` is larger because the estimate of ~200
predates phase 2 collapsing five writers onto a core: the core
is 92 lines, the five entry points 222, the sanitiser 13.

The test column is where the estimates are wrong, and they are
wrong in a way that matters:

* **`bugreport/zip.rs` carries 470 lines of test, not ~260.**
  This is where phase 2's work landed. Its characterisation
  tests cost 142 lines and both review rounds' 83 lines went
  almost entirely into this group -- the sanitiser unit test,
  the second entry-list assertion and the `extra`-collision
  `debug_assert!` are all zip tests. The estimate was written
  before any of that existed.
* **`bugreport/assemble.rs` carries 561, not ~450**, and
  `snapshot/mod.rs` 51, not ~160. These are the same error with
  its sign flipped: the estimate put the `Ui*` and input
  serialisation tests under `snapshot`, but
  `test_bug_report_assemble_ui` (77 lines) and
  `test_bug_report_assemble_input` (32) call
  `BugReport::assemble` and assert on the assembled report's
  JSON. They test `assemble`, so they go with it.

These figures are the moved regions only. Each new file also
gains a module doc comment and its own `use` block, which is 10
to 25 lines, so treat the totals as floors: `bugreport/zip.rs`
lands slightly over 800 and is the subject of decision 1.

### 2. The whole-file `allow(dead_code)` has to be re-sited

`ryll/src/bugreport.rs:19` is an inner attribute:

```rust
#![cfg_attr(not(feature = "gui"), allow(dead_code))]
```

It covers the entire 4,357-line file, and the module docs above
it explain why: most of the zip-writing API is reachable only
from the eframe GUI, so a `--no-default-features` build warns
dead code on it, and `-D warnings` would fail.

Split into eleven modules, that one attribute becomes a judgement
per module. Getting it wrong in either direction is a defect:
too few and the slim build fails, too many and a module carries
a blanket suppression it does not need, which is how real dead
code gets to hide later.

The thing that makes this tractable is new. Phase 2's review
round 1 added

```
cargo clippy --frozen -p ryll --no-default-features --all-targets -- -D warnings
```

to `make lint`, because nothing before it compiled ryll's
`cfg(test)` code outside the default features. That lane is now
this phase's oracle, and it runs in CI via
`.github/workflows/ci.yml`'s `make lint`. Decision 3 says how to
use it.

### 3. Twenty-two capture-gating attributes, in two forms

Nineteen are `#[cfg(feature = "capture")]`, at lines 28, 178,
187, 263, 265, 301, 324, 614, 681, 712, 732 in production and
3593, 3600, 3609, 3624, 3638, 3690, 4299, 4340 in tests. The
other three are the fallback arms, `#[cfg(not(feature =
"capture"))]`, at 643, 717 and 736 -- all inside
`impl TrafficBuffers`. Twenty-two attributes in all, which is
to say in all three traffic regions and nowhere else. A move
that drops one of the three negative arms breaks the slim build
without breaking the default one. Line 28 is the gated
`use crate::capture;`, so each of `traffic/ring.rs`,
`traffic/budget.rs` and `traffic/mod.rs` needs its own gated
import rather than inheriting one. `main.rs` declares a
`#[cfg(not(feature = "capture"))] mod capture { ... }` stub at
lines 17 to 55, so `crate::capture` resolves in both
configurations and the gating is about the call sites, not the
path.

### 4. The 58 tests are interleaved, not grouped

Confirmed, and it is the single biggest difference between this
phase and a block move. `mod tests` is flat, and traffic tests
appear in four separate stretches -- three long ones, and a
single test stranded between a metadata test and an assemble
test -- with keyboard, snapshot, helper, zip and assemble
tests between them. So "tests move with the
code they test" is a per-test attribution of 58 items across ten
files, not eleven range moves. `git blame -C -C` still follows
each one, but no move commit is a contiguous range, and the
review has to be per test. The attribution is in decision 4 so
no step re-derives it.

### 5. The consumer counts are stale by exactly phase 2's new file

The master plan says `git grep -c 'crate::bugreport' -- ryll/src`
"finds 24 references in 17 files besides the module itself". It
now finds **25 references in 18 files**. The eighteenth is
`ryll/src/testsupport.rs`, which phase 2 created and which
imports `AppSnapshot`, `ChannelSnapshots` and `TrafficBuffers`.

Likewise `ChannelSnapshots` has **six** importers, not five:
`app/connection.rs`, `app/mod.rs`, `auto_snapshot.rs`,
`main.rs`, `rdp.rs` and now `testsupport.rs`. Both the master
plan's mission point 4 and phase 1's consumer table say five.
Corrected at source in the planning commit.

### 6. The re-export claim holds, name by name

Fifteen names in the block, and exactly one -- `ChannelSnapshots`
-- is reached through it from outside `bugreport.rs`. Checked
individually rather than by trusting the count, because three of
the other fourteen do appear elsewhere in `ryll/src` and a
grep for the name alone would have reported them as consumers:
`streaming_state.rs` imports `DisplaySnapshot` and
`StreamSnapshot` straight from
`shakenfist_spice_renderer::snapshots` at line 20, and
`app/events.rs:514` and `app/mod.rs:338` mention `MainSnapshot`
only in doc comments. The remaining eleven appear nowhere in
`ryll/src` outside `bugreport.rs`.

### 7. `bugreport/testsupport.rs` is not a destination any more

The target layout's twelfth row is
`bugreport/testsupport.rs` (`#[cfg(test)]`), ~80 lines. Phase 2
put it at crate level instead -- `ryll/src/testsupport.rs`, 91
lines, declared `#[cfg(test)] mod testsupport;` at
`ryll/src/main.rs:15` -- on the operator's answer to phase 2's
back brief, chosen precisely so phase 3 would not have to move
it mid-split. So this phase creates **eleven** files, not
twelve, and that row is struck from the layout.

That decision is also what makes decision 1 affordable: had the
fixture stayed nested inside `mod tests`, its 91 lines would
have had to be duplicated across the test modules that use it,
and `bugreport/zip.rs` is the file that would have carried most
of them.

### 8. Two different functions called `entry_bytes`

* `ryll/src/bugreport.rs:114` -- `fn entry_bytes(entry:
  &TrafficEntry) -> usize`, the ring buffer's byte-cap
  accounting.
* `ryll/src/testsupport.rs:76` -- `pub fn entry_bytes(path:
  &Path, name: &str) -> Vec<u8>`, which reads one entry out of a
  zip.

Inside `mod tests` the explicit `use crate::testsupport::{...,
entry_bytes, ...}` shadows the `use super::*` glob, so the
production function is currently unreachable by that name from
any test in the file. It compiles, and no test calls it -- the
four uses of `entry_bytes` in the test module are all the zip
one.

Splitting the file resolves the shadowing by accident, since the
two end up in different modules, which is the reason to deal with
it deliberately instead: `traffic/ring.rs`'s tests will want the
production one and `bugreport/zip.rs`'s the zip one, and a reader
of either will not know the other exists. Decision 5 renames the
test helper.

### 9. `docs/diagnostics.md:255` is wrong twice

> The `ChannelSnapshots` struct in `ryll/src/bugreport.rs` holds
> the four channel snapshot `Arc<Mutex<T>>` values and is created
> alongside `TrafficBuffers` in `run_connection()`.

It is declared at `shakenfist-spice-renderer/src/snapshots.rs:1016`,
and it has **seven** fields: `display`, `inputs`, `cursor`,
`main`, `playback`, `usbredir`, `webdav`. Phase 1 found the first
error and the operator deferred the fix to this phase; the count
is the second. Deleting the re-export is what turns the first
half from misleading into a dangling pointer, so the fix belongs
in that commit.

### 10. Phase 5's estimates are off, which is phase 5's problem

Recorded so phase 5's planner does not re-measure: `png.rs` is
70 lines of code and ~152 of test, against the layout's 110 and
~340; `format.rs` is 56 and 29, against 50 and ~50. The ~340 for
png tests looks like it counted the three region-crop tests
(104 lines), which assert on what the zip contains and so belong
with `assemble`. No action in this phase beyond correcting the
table.

### 11. Phase 2's entry-list criterion under-reports

Not a defect, but it will mislead whoever re-runs it. Phase 2's
*Definition of done* measures entry-list assertions with

```
grep -A1 'assert_eq!($' ryll/src/bugreport.rs | grep -c '^\s*names,$'
```

and asks for at least 5. It now returns **4**, while the
property it stands for is comfortably met: there are **six**
complete entry-list assertions, at lines 2,673, 2,693, 2,744,
2,795, 3,879 and 4,108. Two of them call `entry_names(&path)`
inline instead of binding a `names` local, so the proxy misses
them -- and both are from review round 2, which is after the
criterion was last measured. Corrected at source with a footnote
in phase 2's plan; the phase is not reopened.

## Decisions

1. **Accept `bugreport/zip.rs` at a little over 800 lines
   rather than splitting it further.** The master plan reserves
   this choice for this phase -- "phase 3 decides between a
   further split and a stated reason, and says which it chose"
   -- and the stated reason is this. Measured, the file is 327
   lines of code and 470 of test, 797, plus its own header and
   imports: call it 820.

   What keeps it there is phase 2, working as intended. The core
   plus five entry points is 327 lines because an entry point
   that keeps a signature, a doc comment, a filename derivation
   and an `assemble` call has a floor, which phase 2's execution
   notes already measured; and 470 lines of test is what it
   costs to have all five writers' entry lists pinned, which
   before phase 2 they were not. Splitting the core away from
   the five entry points that call it would put the collapse
   phase 2 just made provable back across a file boundary.

   The precedent is in the same family of plans:
   `PLAN-app-split`'s push audit accepted `app/reconnect.rs` at
   881 lines with a written reason. 820 is inside "roughly 800",
   it is a sixth of where the file started, and phase 4 takes
   about 25 lines back off this file specifically -- five
   `#[allow(clippy::too_many_arguments)]` and the six-argument
   `Self::assemble` calls in three entry points.

   This is the decision a reviewer is most likely to argue with,
   and the honest counter-argument is that "roughly 800" is
   being asked to stretch to 820 by the phase that chose the
   number. The alternative considered and rejected was an
   out-of-line `#[cfg(test)] mod tests;` in a sibling
   `zip/tests.rs`, which would halve every file in the set.
   There is not one out-of-line test module anywhere in this
   repository -- `find ryll/src shakenfist-spice-* -name
   tests.rs` is empty -- so adopting one here would be a
   repo-wide convention change smuggled inside a phase whose
   commits have to read as pure moves. If the convention is
   worth changing, it is worth changing on its own.

2. **The five crate-root helpers park in `bugreport/mod.rs`.**
   `chrono_now`, `filename_timestamp`, `format_size`,
   `encode_png` and `encode_region_png` -- 126 lines of code and
   181 of test -- have no destination in this phase. The master
   plan is deliberate that they stay out of the move ("keeping
   it out of the move keeps phase 3's commits pure"), but its
   layout table lists `png.rs` and `format.rs` at the crate root
   without saying where the functions live between phase 3 and
   phase 5. `bugreport/mod.rs` is the holding pen, and phase 5's
   whole job is to empty it.

   Rejected: a `bugreport/helpers.rs` created only for phase 5
   to delete, which is the "module named for nothing" the master
   plan's open question 2 already rejected; and pulling phase 5
   forward, which would mix a naming change into the move
   commits.

3. **Re-site the `allow(dead_code)` per module, narrowest
   first, with the slim lint lane as the oracle.** Start by
   adding the attribute to no new module. Run
   `cargo clippy --frozen -p ryll --no-default-features
   --all-targets -- -D warnings`, and add
   `#![cfg_attr(not(feature = "gui"), allow(dead_code))]` only
   to the modules it names, then re-run until clean. Record in
   the *Execution notes* which modules ended up needing it; that
   list is a fact about where GUI-only code actually lives, and
   it is worth having written down.

   The expectation was `bugreport/zip.rs` and probably
   `bugreport/mod.rs`, and that the traffic and snapshot modules
   need nothing -- the module docs say the traffic ring buffer is
   "always active regardless of `--capture`". **That expectation
   was wrong, and the lane said so at step 3b**: `traffic/mod.rs`
   needs the attribute. Recording traffic is indeed always
   active, but almost everything that *reads* it is in `app/`,
   which is `#[cfg(feature = "gui")]`, so a slim build records
   traffic nothing reads. Being wrong here cost nothing, which is
   the point of deciding it this way round rather than copying
   the attribute into all eleven files and finding out nothing.
   The per-module verdicts are in the *Execution notes*.

   One thing the lane taught that the decision did not
   anticipate: `dead_code` does not cover a `pub use`. A
   re-export whose only consumer is GUI-only is an *unused
   import* in a slim build, and needs its own narrow
   `#[cfg_attr(not(feature = "gui"), allow(unused_imports))]`
   even once the module-level `allow(dead_code)` is in place.

4. **Tests are attributed per test, from this table.** Derived
   in the survey; steps use it rather than re-deriving it, and
   the reviewer checks against it. Line spans are at `c0aedd8`.

   | Destination | Tests |
   |---|---|
   | `traffic/ring.rs` | `test_ring_buffer_push_and_evict`, `traffic_entry_clone_shares_pcap_frame_via_arc`, `traffic_entry_segments_large_message`, `traffic_ring_byte_cap_evicts_segmented_entries` |
   | `traffic/mod.rs` | `test_recent_view_entries`, `test_traffic_buffers_record`, `test_traffic_buffers_unknown_channel_ignored`, `test_drain_unknown_channel`, `traffic_buffer_per_channel_caps_match_plan`, `traffic_buffer_total_budget_is_50mb`, `traffic_buffer_display_holds_more_than_other_channels` |
   | `traffic/budget.rs` | the `segments` helper, `newest_within_budget_keeps_everything_that_fits`, `newest_within_budget_leaves_out_the_oldest`, `newest_within_budget_never_keeps_part_of_a_message`, `drain_within_budget_keeps_the_newest_and_says_so`, `report_pcap_budget_is_what_the_other_files_leave`, `display_report_with_a_full_ring_fits_a_github_attachment`, `oversized_for_attachment_reports_only_what_is_over_the_limit` |
   | `snapshot/mod.rs` | `test_app_snapshot_serialises`, `ui_snapshot_is_null_where_no_gui_keeps_it` |
   | `snapshot/keyboard.rs` | `keyboard_snapshot_serialises` |
   | `bugreport/mod.rs` | `test_chrono_now_format`, `test_filename_timestamp`, `test_format_size`, `test_encode_png`, `test_encode_png_1x1`, `test_encode_region_png_clamps_and_skips_degenerate`, `test_encode_region_png_pixels_match_source`, `test_trigger_snapshot_worker_encodes_png` |
   | `bugreport/metadata.rs` | `test_report_metadata_serialises`, `test_bug_report_type_channel_name`, `test_bug_report_type_pedantic_channel_name`, `test_disconnect_channel_name_routing` |
   | `bugreport/disconnect.rs` | `test_collect_per_channel_round_trips_keepalive_and_traffic`, `test_collect_per_channel_marks_each_channels_state` |
   | `bugreport/assemble.rs` | `test_bug_report_assemble_display`, `..._defaults_trigger_to_submit`, `..._propagates_explicit_trigger`, `test_bug_report_uses_precomputed_png_when_provided`, `..._falls_back_to_live_encoding_when_no_precomputed_png`, `..._drops_precomputed_png_for_non_display`, `test_bug_report_writes_region_crop_when_region_present`, `..._no_region_crop_without_region`, `..._no_region_crop_for_non_display`, `test_bug_report_assemble_input`, `..._ui`, `..._cursor`, `..._connection`, `..._audio` |
   | `bugreport/zip.rs` | `sanitise_for_filename_maps_every_character_class`, `test_write_zip_named_uses_given_filename_and_entry_list`, `test_write_notification_entry_list_and_filename`, `test_bug_report_zip_metadata_has_trigger_fields`, `test_bug_report_runtime_metrics_in_zip`, `test_write_pedantic_produces_zip`, `bug_report_zip_includes_notifications_json`, `test_write_disconnect_produces_zip_with_cause_json`, `test_write_disconnect_sanitises_channel_in_filename` |
   | `bugreport/pedantic.rs` | none |

   Two attributions are judgement calls and are the ones to
   argue with if any are wrong.
   `test_trigger_snapshot_worker_encodes_png` reads like an
   `app/trigger_snapshot.rs` test from its name, but its own
   comment says "No egui or RyllApp involved" and its body
   spawns a thread that calls `encode_png`: it is an
   `encode_png` test, so it goes where `encode_png` goes. And
   the three `..._region_crop...` tests assert on the zip's
   `screenshot-region.png` entry produced through `assemble`,
   not on `encode_region_png` directly, so they stay with
   `assemble`.

5. **Rename `testsupport::entry_bytes` to `zip_entry_bytes`, in
   its own commit, before the split.** Five call sites, all in
   `ryll/src/bugreport.rs`'s test module, plus the declaration
   and the import list. It is not a move, so it does not belong
   in a move commit; doing it first means the move commits carry
   the final name and nobody has to read the collision twice.

   Rejected: renaming the production `entry_bytes` instead. It
   is the older name, it is accurate for what it does, and it is
   production code -- this phase does not rename production
   code.

6. **Fix `docs/diagnostics.md:255` in the same commit as the
   re-export deletion**, correcting both the location and the
   field count. That commit is what makes the sentence a
   dangling pointer, so the doc fix is part of the change rather
   than a tidy-up beside it.

7. **Correct the stale facts at their source in the planning
   commit**, not in a step: the master plan's mission point 4
   (24/17 to 25/18, five importers to six), its target layout
   (strike the `bugreport/testsupport.rs` row, correct the
   `png.rs` and `format.rs` estimates per finding 10, and note
   that the test columns for `assemble` and `snapshot` were
   swapped), phase 1's consumer table (add `testsupport.rs` to
   the `TrafficBuffers`, `AppSnapshot` and `ChannelSnapshots`
   rows), and a footnote on phase 2's entry-list criterion per
   finding 11.

8. **Order against the three unpushed branches: `honest-stats`
   lands first, or its one overlap is re-applied by hand.** See
   the risk table. This is the one point in the back brief that
   needs an answer before step 3a runs.

## Step plan

Seven steps, strictly sequential. Every one writes to the same
worktree and every one runs cargo, so none can run beside
another, and the order is load-bearing three times over: 3a
renames a helper whose final name every later step's moved tests
must carry; 3b and 3c take the two non-bug-report concerns out
first, so 3d and 3e are carving a 2,400-line file rather than a
4,300-line one; and 3d takes the three self-contained regions
before 3e, so 3e's diff is only the two files that need judgement.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|---|---|---|---|---|
| 3a | low | haiku | none | Rename `testsupport::entry_bytes` to `zip_entry_bytes` and its five call sites |
| 3b | high | opus | none | Move the three traffic regions to `ryll/src/traffic/`, with their nineteen tests and their capture gating, and repoint the importers |
| 3c | medium | sonnet | none | Move the two snapshot regions to `ryll/src/snapshot/` with their three tests, and repoint the importers |
| 3d | medium | sonnet | none | `git mv` to `bugreport/mod.rs` and carve out `metadata.rs`, `disconnect.rs` and `pedantic.rs` |
| 3e | high | opus | none | Carve `assemble.rs` and `zip.rs` out of `bugreport/mod.rs`, and re-site the `allow(dead_code)` against the slim lint lane |
| 3f | medium | sonnet | none | Delete the re-export block, repoint the six `ChannelSnapshots` importers, and fix the `docs/diagnostics.md` sentence |
| 3g | low | haiku | none | Baseline, `ARCHITECTURE.md`, and every lint and test lane |

Isolation is `none` throughout. If the management session wants
a step isolated after all -- 3e is the candidate -- the worktree
is made by hand from the phase head with `git worktree add`, not
with the Agent tool's `isolation: "worktree"`, which branches
from the primary clone's `develop` and would silently drop the
earlier steps.

Every brief in this phase carries the same three sentences, and
they matter more here than the step-specific detail:

> This is a move. Nothing may change except `use`, `mod` and
> visibility. Do not reformat, do not rename, do not improve a
> comment, do not tighten a type, do not add or remove a test,
> and do not fix anything you notice is wrong -- report it
> instead. A move commit that also contains an improvement
> cannot be reviewed as a move and `git blame -C -C` will not
> follow it.

### Step 3a: one name for one thing

Rename `pub fn entry_bytes` at `ryll/src/testsupport.rs:76` to
`zip_entry_bytes`, update the import list at
`ryll/src/bugreport.rs:2351` and the four call sites in that
file's test module (they are the only ones; `git grep -n
entry_bytes -- ryll/src` finds them all). Leave the production
`fn entry_bytes` at `ryll/src/bugreport.rs:114` alone.

Why: two unrelated functions share the name, and inside
`mod tests` the explicit import shadows the `use super::*` glob
so the production one is unreachable there. The split puts them
in different files, where the collision stops being visible
without stopping being confusing. See survey finding 8.

This is the one step that is not a move, which is why it is
alone in its commit.

### Step 3b: the traffic module

Create `ryll/src/traffic/mod.rs`, `ryll/src/traffic/ring.rs` and
`ryll/src/traffic/budget.rs`, add `mod traffic;` to
`ryll/src/main.rs`'s first module group, and move these regions
out of `ryll/src/bugreport.rs` unchanged. Line numbers are at
`c0aedd8`, before step 3a's rename shifts nothing in them.

* `ring.rs` -- lines 45 to 242: `TrafficDirection`,
  `TrafficEntry`, `TrafficViewEntry`, `fn entry_bytes`,
  `TrafficRingBuffer` and its `impl`.
* `budget.rs` -- lines 243 to 399:
  `GITHUB_ATTACHMENT_LIMIT_BYTES`, `REPORT_TARGET_BYTES`,
  `REPORT_OVERHEAD_BYTES`, `MIN_REPORT_PCAP_BYTES`,
  `PCAP_FILE_HEADER_BYTES`, `PCAP_RECORD_HEADER_BYTES`,
  `TrafficCaptureSummary`, `newest_within_budget`,
  `write_newest_pcap`, `report_pcap_budget`,
  `oversized_for_attachment`.
* `mod.rs` -- lines 400 to 811: the six per-channel byte
  constants, `TOTAL_TRAFFIC_BUFFER_BYTES`, the `const _: ()
  assert!`, `CHANNELS`, `TrafficBuffers` and its `impl`, and
  `impl TrafficSink for TrafficBuffers`.

Move the nineteen tests named for these three files in decision
4's table. They are **not** contiguous: they fall in four
stretches, interleaved with tests that stay, and one of the four
is a single test on its own -- `test_recent_view_entries`, which
sits between a `BugReportType` test and an `assemble` test and
is the one a range-based move loses. Take them one at a time,
with the comment block above each one, and work from the names
in decision 4 rather than from any line range.

Non-obvious constraints:

* Fourteen capture-gating attributes live in these regions:
  eleven `#[cfg(feature = "capture")]`, including the gated
  `use crate::capture;` at line 28, and three
  `#[cfg(not(feature = "capture"))]` fallback arms at 643, 717
  and 736, all inside `impl TrafficBuffers` and so all bound
  for `traffic/mod.rs`. Only `traffic/mod.rs` needs the gated
  `use crate::capture;`, because only it names `capture::`
  unqualified; `ring.rs` and `budget.rs` each reach it once
  through the fully qualified `crate::capture::pcap_header()`
  and so must **not** import it, or the unused import fails
  `-D warnings`. Eight more positive attributes are on tests
  you are moving. Survey
  finding 3 lists every line number. Dropping a negative arm
  breaks the slim build only, so the default `make test` will
  not notice; the slim clippy lane will.
* `TrafficSink` comes from `shakenfist_spice_renderer::traffic`
  and is needed only by `traffic/mod.rs`, which holds the
  `impl TrafficSink for TrafficBuffers`. **No** traffic file
  needs `shakenfist_spice_renderer::metrics::RuntimeMetrics`,
  despite what this plan said: nothing between lines 45 and 811
  mentions it, and `TrafficCaptureSummary` derives `Serialize`
  only. `PcapWriter` and `PcapPacket` are imported
  function-locally in both places that use them, so they travel
  with the functions and need no file-level import. Each file
  imports what it uses; none of them may import what it does
  not.
* The slim lint lane decides which of the three needs
  `#![cfg_attr(not(feature = "gui"), allow(dead_code))]`, per
  decision 3: add none, run the lane, add it only where the lane
  names something. Do not treat decision 3's *expectation* that
  none of the three needs it as a prohibition -- it was wrong,
  and `traffic/mod.rs` needs one, which covers all three because
  lint levels descend into submodules.
* Repoint, per phase 1's consumer table: `app/bug_report.rs`,
  `app/connection.rs`, `app/mod.rs`,
  `app/notification_snapshots.rs`, `app/ui/traffic_panel.rs`,
  `auto_snapshot.rs`, `main.rs`, `rdp.rs` and
  `testsupport.rs` for `TrafficBuffers`;
  `app/ui/traffic_panel.rs` for `TrafficDirection` and
  `TrafficViewEntry`; `app/bug_report.rs` for
  `GITHUB_ATTACHMENT_LIMIT_BYTES` and
  `oversized_for_attachment`, which go to `traffic::budget`.

Run `make test` and the slim clippy lane
(`cargo clippy --frozen -p ryll --no-default-features
--all-targets -- -D warnings`) before reporting. Report the
ryll binary's test count; it must not have changed.

### Step 3c: the snapshot module

Create `ryll/src/snapshot/mod.rs` and
`ryll/src/snapshot/keyboard.rs`, add `mod snapshot;` to
`ryll/src/main.rs`, and move:

* `mod.rs` -- lines 812 to 1,007: `SurfaceInfo`, `AppSnapshot`,
  `impl Default for AppSnapshot`, `UiSnapshot`, `UiState`,
  `OpenUiElement`, `UiChange`. Tests
  `test_app_snapshot_serialises` and
  `ui_snapshot_is_null_where_no_gui_keeps_it`.
* `keyboard.rs` -- lines 1,008 to 1,136: `KeyboardSnapshot`,
  `HeldKeyRecord`, `KeyLogEntry`, `KeyLogEvent`, `KeyOutcome`,
  `KeyModifiers`, `SentScancodes`, `impl SentScancodes`,
  `impl Serialize for SentScancodes`. Test
  `keyboard_snapshot_serialises`.

Stop at line 1,136. Line 1,137 is `chrono_now`, which stays in
`bugreport/` until phase 5 -- decision 2.

Repoint `app/events.rs` (`SurfaceInfo`), `app/ui_state.rs`
(`OpenUiElement`, `UiChange`, `UiSnapshot`, `UiState`),
`input_egui.rs` (the seven keyboard names) and `app/mod.rs`,
`auto_snapshot.rs`, `main.rs`, `rdp.rs`, `testsupport.rs`
(`AppSnapshot`).

`AppSnapshot` is the region the `honest-stats` branch also
changed. That branch is already in this branch's base -- it was
rebased onto it before step 3a -- so the change comes along with
the move and needs no special handling. The line numbers above
are the re-measured ones; see the *Execution notes*.

### Step 3d: carve the three self-contained regions

`git mv ryll/src/bugreport.rs ryll/src/bugreport/mod.rs` -- use
`git mv`, not a copy and delete, so rename detection is
unambiguous. Then carve out of it:

* `bugreport/metadata.rs` -- lines 1,291 to 1,418
  (`NotificationSnapshotState`, `BugReportType` and its `impl`,
  `ReportRegion`) and 1,652 to 1,698 (`TriggerTimestamps`,
  `ReportMetadata`). Two non-adjacent regions into one file.
  Tests per decision 4.
* `bugreport/disconnect.rs` -- lines 1,419 to 1,651
  (`PerChannelDiagnostics`, `ChannelState`, `ChannelEnd`,
  `DisconnectCause`, `impl DisconnectCause`,
  `impl PerChannelDiagnostics`). Two tests.
* `bugreport/pedantic.rs` -- lines 1,276 to 1,290
  (`PedanticConfig`, `PEDANTIC_REPORT_CAP`) and
  `BugReport::register_pedantic_observer` at 2,282 to 2,345. No
  tests. The method is an inherent `impl BugReport` block in
  another module of the same crate, which Rust permits; keep it
  as `impl BugReport { ... }` in `pedantic.rs`.

What stays in `bugreport/mod.rs` after this step: the module
docs, the re-export block (3f deletes it), `chrono_now`,
`filename_timestamp`, `sanitise_for_filename`, `encode_png`,
`encode_region_png`, `format_size`, `BugReport`, and the `impl
BugReport` holding `new`, `assemble`, `set_window_screenshot`,
`write_entries` and the five writers. 3e splits that.

**This step repoints nothing.** The plan originally listed
`app/bug_report.rs`, `app/mod.rs`, `app/ui/dialogs.rs`,
`app/ui/keys.rs`, `app/ui/stats_bar.rs`, `auto_snapshot.rs` and
`app/trigger_snapshot.rs` for the metadata names, both of the
first two for `ChannelEnd` and `DisconnectCause`, and
`app/mod.rs`, `main.rs` and `rdp.rs` for `PedanticConfig`. Every
one of those references spells it `crate::bugreport::X`, as a
`use` or fully qualified, so a re-export in `bugreport/mod.rs`
keeps all of them resolving unchanged and none of the files
needs an edit. The instruction presupposed consumers would say
`crate::bugreport::metadata::X`, which is what the
private-submodule convention of decision 1 exists to prevent.
Checked file by file before the step ran.

### Step 3e: the two that need judgement

Carve `bugreport/assemble.rs` and `bugreport/zip.rs` out of
`bugreport/mod.rs`, as further `impl BugReport` blocks:

* `assemble.rs` -- `new`, `assemble`, `set_window_screenshot`
  (lines 1,740 to 1,967). Fourteen tests per
  decision 4.
* `zip.rs` -- `sanitise_for_filename` (1,178 to 1,190),
  `write_entries` (1,968 to 2,059) and the five entry points
  `write_zip`, `write_zip_named`, `write_pedantic`,
  `write_disconnect`, `write_notification` (2,060 to 2,281).
  Nine tests per decision 4.

`bugreport/mod.rs` is then the module docs, `BugReport` itself,
and the five helpers parked for phase 5.

The judgement in this step is decision 3, and it is the whole
reason the step is `high`/`opus`. Do it in this order:

1. Do the carve with no `allow(dead_code)` added anywhere, and
   with the inner attribute deleted from `bugreport/mod.rs`.
2. Run `cargo clippy --frozen -p ryll --no-default-features
   --all-targets -- -D warnings`.
3. Add `#![cfg_attr(not(feature = "gui"), allow(dead_code))]`
   only to the modules clippy names, and only those. Re-run
   until clean.
4. Report the list of modules that needed it, and the exact
   diagnostics that put each one there.

Do not short-circuit step 1 by copying the attribute into every
new file. A blanket suppression in a module that does not need
one is how real dead code hides, and the list from step 4 is a
fact worth recording.

Two constraints that are easy to miss. The five
`#[allow(clippy::too_many_arguments)]` move with the functions
they annotate -- three land in `zip.rs`, two in `assemble.rs` --
and the count across `ryll/src/bugreport/` must still be five;
retiring one is phase 4's. And the test modules reach `crate::testsupport` at crate level,
so the import is `use crate::testsupport::{...}` and nothing
needs moving. The names split differently from what this plan
said, though: `zip.rs`'s tests take `TestSources`, `temp_dir`,
`entry_names`, `expected_entries`, `entry_text` and
`stub_metrics` plus `BTreeMap`, while **`zip_entry_bytes` is used
only by `assemble.rs`'s tests**, as is `serde_json::json!`.
`mod.rs`'s test module ends up needing nothing but
`use super::*`. An import a module no longer uses fails
`-D warnings`, so this matters to the step rather than being a
detail.

### Step 3f: the re-export, and the sentence it made true

Delete lines 34 to 41 of what is now `bugreport/mod.rs`: the
comment, the `#[allow(unused_imports)]` and the `pub use
shakenfist_spice_renderer::snapshots::{...}` block of fifteen
names. Repoint the six files that reach `ChannelSnapshots`
through it -- `app/connection.rs`, `app/mod.rs`,
`auto_snapshot.rs`, `main.rs`, `rdp.rs`, `testsupport.rs` -- at
`shakenfist_spice_renderer::snapshots::ChannelSnapshots`.

Exactly one of the fifteen is used outside the module; survey
finding 6 checked all fifteen individually. If the build
disagrees, stop and report rather than re-adding a name.

**Six is now too few, and the line numbers above are stale.**
Step 3d gave `ChannelSnapshots` two consumers *inside*
`bugreport/`, at `pedantic.rs` and `disconnect.rs`, each reaching
it as `super::ChannelSnapshots` through the very block this step
deletes. Step 3e may add more when it carves `assemble.rs` and
`zip.rs`. So this step repoints the six external files plus every
`super::ChannelSnapshots` under `ryll/src/bugreport/`, and the
count and the block's position are both measured immediately
before the step runs rather than read from here.

Also in this commit:

* Rewrite the second paragraph of `bugreport/mod.rs`'s module
  docs, which currently says "this module re-exports them so
  callers in `ryll/` can keep importing them from
  `crate::bugreport::*`". After this commit it does not.
* Fix `docs/diagnostics.md:255`. It says the `ChannelSnapshots`
  struct is in `ryll/src/bugreport.rs` and holds "the four
  channel snapshot `Arc<Mutex<T>>` values". It is declared at
  `shakenfist-spice-renderer/src/snapshots.rs:1016` and holds
  seven: `display`, `inputs`, `cursor`, `main`, `playback`,
  `usbredir`, `webdav`. Correct both. The rest of the sentence
  -- created alongside `TrafficBuffers` in `run_connection()` --
  is right; leave it.

### Step 3g: baseline, tree, lanes

* `python3 tools/source-size-ratchet.py --update`, then read the
  diff: `ryll/src/bugreport.rs` must leave
  `tools/source-size-baseline` and no `ryll/src/` path may
  arrive. If one arrives, stop and report -- it means a
  destination file is over the 1,500-line threshold, which the
  measurement in survey finding 1 says cannot happen.
* `ARCHITECTURE.md`: replace the `bugreport.rs` entry in the
  `ryll/src/` tree (lines 222 to 224) with entries for
  `bugreport/`, `snapshot/` and `traffic/`, each with its files,
  in the tree's existing column-aligned comment style. Update
  the `TrafficSink` implementor row at line 149, which says
  `bugreport::TrafficBuffers`, to `traffic::TrafficBuffers`.
* `make lint`, `make test`, and
  `pre-commit run --all-files`, all to exit 0. Report the ryll
  binary's test count and confirm `make lint` printed "Slim
  renderer check passed".

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| The `honest-stats-2026-11-29` branch changes `ryll/src/bugreport.rs`, which this phase deletes | **Resolved before step 3a.** That branch is open as [#831](https://github.com/shakenfist/ryll/pull/831) and this branch was rebased onto its head `0d59f45`, so its change arrives in the base and no hunk is re-applied by hand. Its nine net lines inside `AppSnapshot` move with step 3c, and every line number in this plan was re-measured on the rebased tree -- see the *Execution notes*. The cost carried instead is that this phase cannot merge until #831 does, and that the push is held until then. |
| The `app-split-audit-findings` branch edits `app/trigger_snapshot.rs` and `app/ui/traffic_panel.rs`, whose `use` lines steps 3b and 3d repoint | One `use` line each, in files whose other hunks are test additions. Whichever lands second resolves a two-line conflict. Recorded rather than sequenced. |
| `untrusted-value-sweep-phase-03-close-the-gaps` edits `shakenfist-spice-renderer/src/snapshots.rs`, which step 3f points six files at | Low: 3f adds importers of `ChannelSnapshots`, it does not change the type. Only a rename of `ChannelSnapshots` on that branch would conflict, and its scope is sanitising server-supplied text. No action. |
| A move commit quietly changes behaviour, and `make test` stays green because the test moved with it | The function-name invariant in the *Definition of done* is the mechanical guard: it fails if any function is lost, gained or renamed anywhere in `ryll/src`. Decision 4's table is the guard for tests specifically -- the reviewer checks each destination against it rather than counting. The master plan's own review note applies: `make test` is not evidence on its own. |
| A sub-agent reformats, renames or improves while moving | Every brief carries the three-sentence prohibition above, and the management session reads each diff for edits that are not the move before committing. This is the failure mode the master plan names for every phase. |
| `allow(dead_code)` ends up on modules that do not need it, hiding future dead code | Decision 3 inverts the default: add none, let the slim clippy lane name the modules, add only those, and record the list. The lane exists because of phase 2's review round 1; before that there was nothing to ask. |
| `bugreport/zip.rs` lands over the 800-line target | Decision 1 accepts it with the measurement stated, and the *Definition of done* pins it at no more than 910 so an accident still fails. It was pinned at 830 until the 2026-12-12 rebase carried `develop`'s 72-line `test_bug_report_populated_runtime_metrics_in_zip` into this file. Phase 4 removes about 25 lines from it. |
| The split leaves a `use` cycle between `traffic` and `bugreport` | `traffic/budget.rs` holds `write_newest_pcap` and `report_pcap_budget`, which `bugreport/zip.rs` calls, and nothing in `traffic/` calls into `bugreport/`. Rust permits module cycles anyway; the check is that the dependency stays one-way, and step 3b reports if it cannot. |

## Definition of done

* `ryll/src/bugreport.rs` does not exist, and these eleven files
  do: `ryll/src/traffic/{mod,ring,budget}.rs`,
  `ryll/src/snapshot/{mod,keyboard}.rs`,
  `ryll/src/bugreport/{mod,metadata,disconnect,assemble,zip,pedantic}.rs`.
* **The function-name invariant.** This prints exactly two
  lines, `-entry_bytes` and `+zip_entry_bytes`, and nothing
  else:

  ```
  names() { git grep -hoP '^\s*(pub(\([a-z():]+\))? )?(async )?fn \K\w+' \
    $1 -- ryll/src | sort; }
  diff <(names 01016f0f) <(names HEAD)
  ```

  `01016f0f` is this branch's base: `origin/develop` at the
  2026-12-12 rebase. That extraction yields 1,165 names with md5
  `38f72a78e73eab17916419ebda9f4eb3`. Every move is
  name-preserving, so any other line in the diff is a function
  this phase lost, gained or renamed by accident.

  **Name the commit, never the branch.** This criterion read
  `names honest-stats-2026-11-29` until 2026-12-12. That branch
  kept moving after the phase was measured against it, reaching
  1,055 names, so running the criterion as written reported about
  110 functions lost -- which looks like catastrophic damage and
  was an artefact of the baseline, not of the phase. A criterion
  whose baseline can change underneath it is not a criterion.

  This catches a test *deleted* during a move, which a green
  `make test` does not. It does **not** catch a test *disabled*
  during a move: strip a `#[test]` attribute and the function is
  still there, so the census is unchanged and `make test` still
  exits 0, two tests short and silent about it. Step 3c is where
  that happened. What catches it is the attribute census, which
  must print the same number twice:

  ```
  for r in 01016f0f HEAD; do \
    git grep -h '^\s*#\[test\]' $r -- ryll/src | wc -l; done
  ```

  Both reads are **503**. This replaces the "ryll binary's
  unit-test count is still 460" criterion that stood here until
  2026-12-12: 460 was measured on a base that `develop` has long
  since passed, so the figure could only ever be checked by
  rebuilding that base, while the attribute census compares the
  two trees that actually matter and needs no build at all.
* Of the eleven files this phase creates, none exceeds 910
  lines, and the two over 800 are `bugreport/zip.rs` at 900
  and `bugreport/assemble.rs` at 837:

  ```
  wc -l ryll/src/traffic/*.rs ryll/src/snapshot/*.rs \
    ryll/src/bugreport/*.rs | sort -rn
  ```

  This first read "no file under `ryll/src/` exceeds 830 lines,
  and `ryll/src/bugreport/zip.rs` is the only one over 800",
  checked with `find ryll/src -name '*.rs' | xargs wc -l | sort
  -rn | head -5`. Step 3e found that wrong three ways. The scope
  was the whole of `ryll/src`, where `capture.rs` has been 1,789
  lines throughout, so the claim was false before this phase
  started and the command printed exactly that. The figures came
  from survey finding 1, which under-measured `assemble.rs` by 45
  lines. And the command tested neither half of the claim. It is
  now scoped to the files this phase is answerable for, with the
  measured figures. All eleven sit far inside the 1,500-line
  ratchet threshold, and five files elsewhere in `ryll/src` are
  longer than either of the two over 800.
* `tools/source-size-baseline` contains no `ryll/src/bugreport.rs`
  entry and no `ryll/src/` entry that was not there before
  (`git diff honest-stats-2026-11-29 -- tools/source-size-baseline`
  shows one deletion and no addition), and
  `python3 tools/source-size-ratchet.py` exits 0.
* `grep -rc '#\[allow(clippy::too_many_arguments)\]'
  ryll/src/bugreport/` totals 5. Fewer means this phase took
  phase 4's work.
* `git grep -n 'crate::bugreport' -- ryll/src` mentions only
  bug-report names and the five parked helpers. Specifically it
  must not mention `TrafficBuffers`, `TrafficDirection`,
  `TrafficViewEntry`, `GITHUB_ATTACHMENT_LIMIT_BYTES`,
  `oversized_for_attachment`, `AppSnapshot`, `SurfaceInfo`,
  `OpenUiElement`, `UiChange`, `UiSnapshot`, `UiState`,
  `ChannelSnapshots` or any `Key*`/`SentScancodes` name; it
  will still mention `chrono_now`, `filename_timestamp`,
  `format_size`, `encode_png` and `encode_region_png`, which
  phase 5 moves.

  Consequently **five** of the eight files phase 1 predicted
  would stop importing from `bugreport` do so here --
  `app/connection.rs`, `app/events.rs`,
  `app/notification_snapshots.rs`, `app/ui_state.rs`,
  `input_egui.rs`. The other three keep one import each until
  phase 5: `app/screenshots.rs`, `app/ui/traffic_panel.rs` and
  `capture.rs`. Phase 1's "eight of the seventeen files stop
  importing from `bugreport` altogether once the split lands" is
  true of phases 3 and 5 together, not of this phase alone.
* `git grep -c 'pub use shakenfist_spice_renderer::snapshots'
  -- ryll/src` is 0, and so is
  `git grep -c '^#\[allow(unused_imports)\]' -- ryll/src/bugreport/`.

  The second grep is anchored and matches only the *unconditional*
  attribute, which is the transitional re-export block's and the
  thing this criterion is aimed at. It deliberately does not match
  `#[cfg_attr(not(feature = "gui"), allow(unused_imports))]`, which
  is a different statement -- that a re-export's only consumers are
  GUI-only -- and which `traffic/mod.rs` and `snapshot/mod.rs` both
  carry for that reason. Step 3d needs one too, on `ChannelEnd`.
  Written as the plan first had it, the criterion banned under
  `bugreport/` the very pattern it requires two modules away.
* `docs/diagnostics.md` names
  `shakenfist-spice-renderer/src/snapshots.rs` as
  `ChannelSnapshots`'s home and says seven, and
  `git grep -c 'ChannelSnapshots.*ryll/src/bugreport' -- docs/
  ':!docs/plans'` is 0.

  The exclusion is not a loophole. Unscoped, that grep matches
  **its own text in this criterion**, so it could never return 0
  however much documentation was fixed; it also matches the
  passage in step 3f's section that quotes the wrong sentence in
  order to correct it, and a line in the completed
  `PLAN-stream-caps-and-flap-phase-04-channel-diagnostics.md`,
  which is a historical record of what was true in 2026 and is
  not ours to rewrite. What the criterion is for is live
  documentation, which is `docs/` outside `docs/plans/`.
* `make lint` exits 0, printing "Slim renderer check passed",
  and includes the `-p ryll --no-default-features --all-targets`
  lane phase 2 added. `make test` reports no failures
  workspace-wide: 2,129 passed, 0 failed, of which the ryll
  binary's own unit tests are 608 (607 passed, 1 ignored). That
  608 is a figure to compare against `develop`, not a constant
  this phase preserves -- `develop` gained 148 ryll tests between
  this branch's first base and its second. The invariant that
  binds is the `#[test]` census above.
* `pre-commit run --all-files` exits 0.
* No `.git-blame-ignore-revs` is added, and `git blame -C -C`
  on three spot-checked moved functions -- one in
  `traffic/ring.rs`, one in `snapshot/keyboard.rs`, one in
  `bugreport/zip.rs` -- attributes them to their pre-phase
  commits, not to this phase's. The three are named in the
  *Execution notes* with the commit each one blames to.

  **Blame the whole file, not a line range.** `git blame -C -C
  -L 127,127` on a moved function reports the *move* commit,
  because restricting the range curtails the rename and copy
  detection that makes `-C -C` work. Run `git blame -C -C` over
  the file and read the line you want out of the output. Checked
  the wrong way first here, and it looked like two of the three
  spot-checks had failed.
* `git diff --name-only 01016f0f` lists only:
  `ryll/src/main.rs`, `ryll/src/testsupport.rs`, the eleven new
  files, the deleted `ryll/src/bugreport.rs`, the repointed
  consumers under `ryll/src/` -- which the 2026-12-12 rebase
  added `ryll/src/app/ui/stats_bar.rs` to, because `develop`
  taught that file to read `AppSnapshot` after this phase moved
  it -- `tools/source-size-baseline`,
  `ARCHITECTURE.md`, and these five documentation files --
  `docs/diagnostics.md`, `docs/channel-diagnostics-audit.md`,
  `docs/multi-mode-parity.md`, `docs/rendering-pipeline.md` --
  plus files under `docs/plans/`. No `Cargo.toml`, no
  `Cargo.lock`, no `Makefile`, nothing under
  `shakenfist-spice-*`.

  The last three of those documentation files, and
  `ryll/src/notifications.rs` among the consumers, were not in
  this list as first written. Step 3g swept for every mention of
  `ryll/src/bugreport.rs` outside `docs/plans/` and found nine,
  where the plan had accounted for two. A phase that deletes a
  file should not leave the repository documenting it, and
  `docs/channel-diagnostics-audit.md`'s is forward-looking
  guidance that would send its next reader to a path that no
  longer exists. The list was drawn from the same survey that did
  not look for these, so it is widened rather than used to
  justify leaving them. Three mentions are deliberately left:
  `shakenfist-spice-renderer/tests/snapshots.rs` says the types
  "moved here from `ryll/src/bugreport.rs`", which is accurate
  history; and `docs/design-decisions.md`'s
  `bugreport::DisconnectCause` and `docs/rendering-pipeline.md`'s
  `bugreport::filename_timestamp` are both still correct, since
  those names are still reached at `crate::bugreport`.
* The master plan's mission point 4, target layout and phase 3
  section are corrected per decision 7, phase 1's consumer table
  gains `testsupport.rs`, phase 2's entry-list criterion gains
  the footnote from finding 11, and the *Execution* table
  records phase 2 as complete with merge commit `c0aedd8`.

The diff criteria named `honest-stats-2026-11-29` while that
branch was this one's base and unmerged. #831 landed by squash on
2026-12-05, so those commits are in `origin/develop` under
different shas and that base is not an ancestor of it. The
criteria now name `01016f0f`, the `origin/develop` commit this
branch was rebased onto on 2026-12-12. They name the sha rather
than `develop` or `origin/develop` for two reasons: the primary
clone keeps `develop` checked out, so a worktree's local
`develop` is routinely several merges behind, and a moving
baseline is what broke the function-name census above.

## Execution notes

**2026-11-30 (AEDT), before step 3a. The branch was rebased onto
`honest-stats-2026-11-29` rather than waiting for it to merge.**
Back brief question 1 was answered at planning time as
"`honest-stats` lands first", and that branch turned out to be
further along than the plan recorded: it is pushed as
`origin/honest-stats-2026-11-29` and open as
[#831](https://github.com/shakenfist/ryll/pull/831) at head
`0d59f45`, not "five commits on no remote". The operator chose to
rebase this branch onto that head and implement on top rather
than idle until #831 merges, so `honest-stats`' content still
goes first and no hunk is re-applied by hand. The push is held
until #831 is on `develop`. #831 is itself `BLOCKED`, on failing
`cargo audit` and `cargo deny` checks that are advisory failures
rather than anything that branch did, and are not this phase's
to fix.

One consequence: this branch's base is not an ancestor of
`origin/develop`, so the three *Definition of done* criteria that
diffed against `origin/develop` are run against
`honest-stats-2026-11-29` instead, and the function-name baseline
moves with them. `origin/develop` still yields exactly 942 names
with md5 `30d5e402385081d8414f290060763350`, so the plan's figure
survived the remote advancing from `c0aedd8` to `7c610d2`; the
base this phase actually builds on yields **947** with md5
`3ef655360c7f3b765ca1cd91176c4d6b`. The five extra names are
`honest-stats`' own: `auto_snapshot_label`,
`cap_is_reached_at_the_constant_not_one_past_it`,
`label_shows_zips_on_disk_against_the_cap`,
`prune_to_cap_remaining_counts_zips_from_an_earlier_run` and
`retiring_cap_reached`.

**Every line number in this plan was re-measured on the rebased
tree, and the citations in the step plan are now the re-measured
ones.** `honest-stats` adds nine net lines inside `AppSnapshot`,
so `ryll/src/bugreport.rs` is 4,366 lines rather than 4,357 and
every citation below that struct shifted by exactly +9. The
destination table in survey finding 1 is left as measured at
`c0aedd8` and is now a floor for `snapshot/mod.rs` by those nine
lines; no other destination changes, and the decision 1 argument
about `bugreport/zip.rs` is untouched by the rebase.

Three citations were wrong independently of the rebase, and are
corrected here rather than carried into a sub-agent's brief:

* The 22 capture-gating attributes are **not** all
  `#[cfg(feature = "capture")]`, as survey finding 3 said.
  Nineteen are; the other three are
  `#[cfg(not(feature = "capture"))]` fallback arms at 643, 717
  and 736, all inside `impl TrafficBuffers`. This is the one that
  mattered: a move that drops a negative arm breaks the slim
  build while leaving `make test` green, so step 3b's brief names
  both forms and the slim clippy lane is the check.
* The re-export block step 3f deletes is at lines 34 to 41, not
  33 to 44.
* `docs/diagnostics.md`'s `ChannelSnapshots` sentence is at line
  255, not 239. `honest-stats` added sixteen lines above it.

**The baseline, measured on the rebased tree before step 3a.**
`make test` exits 0 with 1,873 tests passed and none failed
workspace-wide, of which the ryll binary's own unit tests are
**460**. That 460 is the figure the *Definition of done* means by
"the ryll binary's unit-test count is unchanged from `develop`",
and every step reports it. `ryll/src/bugreport.rs` is 4,366 lines
and holds 58 of those tests.

**Two of step 3b's non-obvious constraints were also wrong, and
both would have been fought rather than noticed.** The plan said
each of the three traffic files needs its own gated
`use crate::capture;`. Only `traffic/mod.rs` does; the other two
reach capture through a fully qualified path, and an import they
do not use fails `-D warnings`, so an agent told to add one would
have had to choose between the brief and the compiler. The plan
also said `TrafficCaptureSummary`'s region uses `RuntimeMetrics`.
It does not, and nothing else in the three regions does either.

**Line numbers in the step plan are planning-time coordinates,
and each brief carries freshly measured ones instead.** Seven
sequential steps rewrite the same file, so a citation measured
before step 3a is wrong by the time step 3e reads it -- step 3a
alone moved every test-region line down by one, by reflowing an
import list across two lines. Rather than re-edit the plan after
each step, the management session measures the coordinates a step
needs immediately before briefing it, and the step's brief is the
authority on where things are. The plan's numbers stay as the
record of what was measured at planning time. Two of them were
wrong about content rather than position, and those are corrected
above: `test_recent_view_entries` tests
`TrafficBuffers::recent_view_entries` and so belongs to
`traffic/mod.rs`, not `traffic/ring.rs`; and it sits outside all
three line ranges survey finding 4 gave for the traffic tests,
making four stretches rather than three. A step that had moved
ranges instead of names would have left it behind, pointing at a
type that had moved out from under it.

**Step 3b: `traffic/mod.rs` needs the slim-build
`allow(dead_code)`, and the gui-only re-export needs its own
`allow(unused_imports)`.** Decision 3's method worked exactly as
designed -- add the attribute nowhere, let the slim clippy lane
name the modules -- but its stated expectation that the traffic
modules need nothing was wrong, and had been passed to the step
as a prohibition rather than a prediction. The lane named ten
items across all three files: `TrafficEntry`'s seven fields,
`TrafficRingBuffer::{client_seq, server_seq, entries}`,
`TrafficBuffers::{session_start, snapshot, recent_view_entries}`,
`GITHUB_ATTACHMENT_LIMIT_BYTES` and `oversized_for_attachment`.
Every one of their consumers is under `app/`, which is
`#[cfg(feature = "gui")]`. One inner attribute in
`traffic/mod.rs` covers all three files. A second, narrower one
is needed on `pub use budget::{...}`, because `dead_code` says
nothing about an unused re-export. Both were added by the
management session during review, not by the step: the step
reported the blocker rather than editing against its brief, which
is the right way round. **Modules needing the attribute so far:
`traffic/mod.rs`.**

**Step 3b widened two items beyond decision 2's four-item
table, and the review reverted a third.** Forced by the split:
`TrafficRingBuffer::{client_seq, server_seq}` to `pub(super)`,
because `TrafficBuffers::build_segmented_frames` stayed in
`traffic/mod.rs` and writes them; and `BugReport::metadata_json`
to `pub(crate)`, because decision 4 sends
`display_report_with_a_full_ring_fits_a_github_attachment` to
`traffic/budget.rs` and it reads that field. The second leaves
`traffic/budget.rs`'s test module importing
`crate::bugreport::{BugReport, BugReportType}` -- a test-only
reverse dependency, which production `traffic/` does not have.
The alternative was to widen `REPORT_TARGET_BYTES` and
`MIN_REPORT_PCAP_BYTES` instead and leave the test in
`bugreport.rs` for steps 3d and 3e to re-home; one field beat
two consts. Reverted in review: `REPORT_TARGET_BYTES` was
widened to `pub(crate)` for a reader that turned out to be a
comment, so it is private again, as at `c0aedd8`.

**Step 3b's move left `bugreport.rs`'s module doc describing a
ring buffer that is no longer in the file.** Corrected in review,
along with a comment in `traffic/mod.rs` siting the runtime twin
of the budget assert "in bugreport::tests", which is now
`traffic::tests::traffic_buffer_total_budget_is_50mb`. Both are
consequences of the move rather than improvements to it, which is
why they are in the move commit and not held for step 3g.

**Step 3c moved cleanly: zero visibility changes.** Comparing
the sorted lines of `bugreport.rs` before the step against
`bugreport.rs`, `snapshot/mod.rs` and `snapshot/keyboard.rs`
after it leaves **no** removed line at all, so every item the two
regions needed was already `pub`. `snapshot/mod.rs` declares
`mod keyboard;` private and re-exports its seven public types,
as `traffic/mod.rs` does and as `app/mod.rs` has always done.
The plan's consumer list for the step was right about which
files need editing: `app/trigger_snapshot.rs`, which it omits,
names `AppSnapshot` only in a doc comment's code span and
correctly stays untouched.

**`snapshot/mod.rs` also needs the slim-build attribute.**
Decision 3's method has now run three times and named a module
every time, for the same reason each time: the code is always
written, but almost everything that *reads* it is behind the
`gui` feature. The lane named six unused re-exports
(`HeldKeyRecord`, `KeyLogEntry`, `KeyLogEvent`, `KeyModifiers`,
`KeyOutcome`, `SentScancodes` -- not `KeyboardSnapshot`, which
`AppSnapshot` holds), ten never-constructed enum variants across
`KeyLogEvent` and `KeyOutcome`, and `SentScancodes::new`. None of
those is a real finding: all eleven are constructed in
`input_egui.rs`, which is `#[cfg(feature = "gui")]`, so they are
live in every build that has a GUI and dead only in the slim
lane. **Modules needing the attribute so far: `traffic/mod.rs`,
`snapshot/mod.rs`**, each with a narrower
`allow(unused_imports)` beside it on the gui-only `pub use`.

**A test was silently disabled during step 3c, and only the test
count noticed.** Removing `ui_snapshot_is_null_where_no_gui_keeps_it`
-- a five-line test nine hundred lines from the other two the
step moved -- also took the `#[test]` attribute off its
neighbour, `test_bug_report_type_channel_name`. The function was
still there and still compiled, so the function-name census read
947 as expected and `make test` exited 0. The run reported 459
instead of 460, which is the only reason it was caught. The
*Definition of done* overstated what the census catches and is
corrected above. Every remaining step's brief carries the
expected count of 460 for this reason.

**Commit shape for this phase: a step's commit touches only
`ryll/src/`, and plan prose goes in a commit of its own.** Seven
move commits whose diffs are mechanically checkable as moves is
the property this phase exists to produce, and it is worth more
than a lower commit count.

**Step 3d repoints nothing outside `bugreport/`, and changed no
visibility.** The sorted-line comparison leaves three removed
lines, all of them one import splitting into two or three as its
names went to different files. `bugreport/mod.rs` declares
`metadata`, `disconnect` and `pedantic` private and re-exports
what callers need; `PerChannelDiagnostics`, `ChannelState` and
`PEDANTIC_REPORT_CAP` have no user outside their own submodule
and are not re-exported. The plan's instruction to repoint seven
consumer files was wrong and is corrected above.
`git mv` kept the rename detectable: `git status` reports
`R ryll/src/bugreport.rs -> ryll/src/bugreport/mod.rs`.
`register_pedantic_observer` sits in its own
`impl BugReport { ... }` in `pedantic.rs`, per decision 2.

**`ChannelEnd` forced a decision the definition of done had
foreclosed, and the criterion was wrong rather than the code.**
The slim lane named `pub use disconnect::ChannelEnd` as an
unused re-export: `ChannelEnd` is `collect_per_channel`'s input
type and only `app/` ever constructs one, so a build without the
GUI compiles the type and never names it. The step reported it
and stopped, as briefed, because the criterion
`git grep -c 'allow(unused_imports)' -- ryll/src/bugreport/` is 0
forbade the obvious fix. Gating the re-export on `gui` was the
alternative and was rejected: the type exists in a slim build,
only the name is unused, and a conditional public API would fail
confusingly the first time a non-GUI caller wanted it. The
criterion was a proxy -- the transitional re-export block's
blanket attribute was the only `allow(unused_imports)` in the
file when the criterion was written -- and as written it banned
under `bugreport/` the exact pattern `traffic/mod.rs` and
`snapshot/mod.rs` both carry. It is now anchored to match only
the unconditional form, and the re-export is split so the
narrow attribute covers `ChannelEnd` alone.

**The size ratchet needed the baseline entry renamed, not
raised.** `git mv` left the baseline naming a path that no longer
exists while `bugreport/mod.rs` arrived at 2,000 lines with no
entry, so `pre-commit` failed on a file that is halfway through
being split. The entry is renamed to the new path and lowered
from 4,367 to 2,000, which keeps the file sorted by path and the
ratchet's never-raise property intact. Step 3e takes
`bugreport/mod.rs` under the 1,500-line threshold and step 3g
drops the entry, so the end state is still the one the
*Definition of done* requires: one deletion against
`honest-stats-2026-11-29` and no addition.

**Step 3e: decision 3's answer, in full.** Carved with no
attribute anywhere and the inner one deleted from
`bugreport/mod.rs`, the slim lane named thirteen items in five
modules:

| Module | What the lane named |
|---|---|
| `assemble.rs` | `new`, `set_window_screenshot` |
| `zip.rs` | `write_zip`, `write_zip_named`, `write_disconnect`, `write_notification` |
| `metadata.rs` | `NotificationSnapshotState::{AtFire, PostEventOnly}`, `BugReportType`'s nine variants, `Usb` |
| `disconnect.rs` | `PerChannelDiagnostics`, `ChannelState`, `ChannelEnd`, `DisconnectCause`, `collect_per_channel`, `set_state` |
| `bugreport/mod.rs` | `format_size`, and nothing else |
| `pedantic.rs` | nothing |

So four files take a module-level
`#![cfg_attr(not(feature = "gui"), allow(dead_code))]`:
`assemble.rs`, `zip.rs`, `metadata.rs`, `disconnect.rs`.
`bugreport/mod.rs` was named for one item, and the step put an
**item-level** attribute on `fn format_size` rather than a
module-level one, because a module-level attribute in `mod.rs`
descends into `pedantic.rs`, which the lane did not name. That
was the step's own judgement rather than the brief's and it is
kept: it leaves `pedantic.rs` the one file in this phase with no
dead-code suppression at all, so real dead code appearing there
would still fail the lane. A single attribute in `mod.rs` would
have been one line instead of five, and would have been the
blanket suppression decision 3 exists to avoid.

**Modules needing the attribute, for the whole phase:**
`traffic/mod.rs` (covering `ring.rs` and `budget.rs`),
`snapshot/mod.rs` (covering `keyboard.rs`),
`bugreport/{assemble,zip,metadata,disconnect}.rs`, and
`bugreport/mod.rs` on one item. Three carry a narrow
`allow(unused_imports)` beside it for a GUI-only re-export:
`traffic/mod.rs`, `snapshot/mod.rs` and `bugreport/mod.rs`
(`ChannelEnd`). `bugreport/pedantic.rs` carries nothing.

**All eight private `BugReport` fields widened to `pub(super)`**
-- `session_json`, `channel_state_json`, `pcap_bytes`,
`screenshot_png`, `screenshot_region_png`,
`window_screenshot_png`, `runtime_metrics`, `notifications_json`
-- because `assemble` constructs the struct and the zip writers
read it, both from a different module after this step.
`metadata_json` stays `pub(crate)`. Nothing else widened:
`sanitise_for_filename` and `write_entries` stay private, used
only inside `zip.rs`. That is the whole of the step's non-move
content; the sorted-line comparison removes ten lines, the eight
field declarations and two words of a comment.

**`assemble.rs` is 836 lines, and the criterion was wrong rather
than the carve.** Re-homing a test would have bought the old
830-line figure: `test_bug_report_assemble_ui` is 76 lines and
the three region-crop tests are 101. That was rejected. Decision
4 puts each test with the code it exercises and those are
assemble tests; moving one to satisfy a number derived from a
mis-measurement would be fitting the structure to a stale
prediction. The criterion is corrected above instead, and 836
lines is unremarkable here -- the ratchet threshold is 1,500 and
five files elsewhere in `ryll/src` are longer.

**Two things worth keeping from the step's own notes.** The
`ChannelEnd` comment said "the module-level `allow(dead_code)`
above", and after this step there is no module-level attribute in
`bugreport/mod.rs`; it now names `disconnect`'s instead. And
`mod zip;` sits beside the external `zip` crate without
ambiguity only because production `zip.rs` imports with an
explicit `use super::{...}`: a `use super::*` there would make
`zip::CompressionMethod` ambiguous. Worth knowing before anyone
tidies that header.

**Step 3f repointed ten consumers, not the six this plan said.**
The final count, measured on the tree: `app/connection.rs`,
`app/mod.rs`, `auto_snapshot.rs`, `main.rs`, `rdp.rs` and
`testsupport.rs` outside `bugreport/`, and
`bugreport/{assemble,disconnect,pedantic,zip}.rs` inside it. The
four inside were all created by steps 3d and 3e, each reaching
the type as `super::ChannelSnapshots` through the very block 3f
deletes -- so the number grew twice while the phase ran. Two of
them, in `assemble.rs` and `zip.rs`, name it on a *continuation*
line of a braced `use super::{...}`, which a grep for
`use.*ChannelSnapshots` does not find; they were missed on a
first pass here and caught on a second. None of the ten merged
into an existing import, because no file already imported from
`shakenfist_spice_renderer::snapshots`; each took a new line.
Survey finding 6 held up: of the fifteen names in the block,
`ChannelSnapshots` really is the only one reached through it.
`streaming_state.rs` uses `DisplaySnapshot` and `StreamSnapshot`
but imports them from the renderer directly, and was not touched.

**The deletion also took two comments that would have been left
saying something false.** The banner paragraph at what was
`mod.rs:41` ended "They are re-exported above as a transitional
convenience", and after the deletion there is nothing above; the
single line below it recorded the same move again. Both are gone,
and the module doc's own sentence -- "Channel-state snapshot
types live in `shakenfist_spice_renderer::snapshots`" -- is now
the one place that states it. `docs/diagnostics.md` names the
renderer file with no line number, because the
no-source-line-numbers hook excludes only `docs/plans/`.

**Two definition-of-done criteria that this step is what
satisfies now read 0:** no
`pub use shakenfist_spice_renderer::snapshots` anywhere in
`ryll/src`, and no unconditional `#[allow(unused_imports)]` under
`ryll/src/bugreport/`. The third, the `docs/` grep, needed its
scope corrected above before it could ever pass.

**Step 3g, and the blame spot-checks the definition of done
asks for.** All three moved functions blame through to the
commit that wrote them, with `ryll/src/bugreport.rs` named as
the path they came from:

| Function | Now at | Blames to |
|---|---|---|
| `TrafficRingBuffer::push` | `traffic/ring.rs:127` | `1c5b80e9`, 2026-04-03, from `src/bugreport.rs` |
| `SentScancodes::as_slice` | `snapshot/keyboard.rs:129` | `09dffac2`, 2026-10-14, from `ryll/src/bugreport.rs` |
| `BugReport::write_entries` | `bugreport/zip.rs:50` | `2b1381f3`, 2026-11-29 (phase 2), from `ryll/src/bugreport.rs` |

Whole-file attribution to this phase's own commits is 13 of 372
lines in `traffic/ring.rs`, 10 of 209 in `snapshot/keyboard.rs`
and 21 of 830 in `bugreport/zip.rs` -- the module docs, the
`mod`/`use` plumbing and the attributes, which is everything
this phase actually wrote. The `-L` gotcha that nearly made this
look like a failure is recorded with the criterion above.

Step 3g also swept the old path out of the documentation: seven
references fixed where the plan listed two, and three left alone
as still-true or as accurate history. Both figures in the
file-size criterion moved by one, from 836 and 829 to 837 and
830, because step 3f added an import line to each of those two
files after step 3e measured them. `bugreport/zip.rs` moved again
on 2026-12-12, to 900, when the rebase carried `develop`'s
72-line runtime-metrics test into it; the measured sizes that
bind are the ones in the *Definition of done*, and the table
above is the point-in-time reading step 3e took.

**Back brief question 3 answered: yes.** This session may push
and open the pull request once the *Definition of done* passes,
on the same terms as phase 2.

### 2026-12-12: the rebase onto `develop`, and what it had to carry

The phase was implemented on 2026-11-30 and then sat unpushed
until 2026-12-05 and unmerged until now. Two things had to be
true before it could open a pull request, and the second is the
only part of this phase that was not mechanical.

**#831 merged by squash, so the base was never an ancestor of
`develop`.** A plain `git rebase origin/develop` tries to
re-apply #831's own commits and conflicts in six files for
nothing. The command that works is
`git rebase --onto origin/develop 0d59f45`, which replays only
this phase's seventeen commits.

**`develop` changed `ryll/src/bugreport.rs` in exactly the
regions this phase moves.** Seven commits did, for 132
insertions and 29 deletions, and `bugreport.rs` resolves as a
single delete-vs-modify block: taking this branch's side of it
silently reverts all seven, and the function-name census does
**not** notice, because it compares names and not bodies. A body
reverted to its pre-migration form still reads 1,165 names, and
`make test` still passes. Each hunk was therefore read into
whichever module now owns those lines:

| `develop` commit | What it changed | Carried into |
|---|---|---|
| `1875e42a` Migrate the pcap writers to pcap-file 3 | `PcapPacket::new` became fallible; the error type moved to `pcap_file::pcap::PcapError` | `traffic/ring.rs`, `traffic/budget.rs` |
| `79de8202` Derive the traffic filters from the channel list | `CHANNELS` became `pub(crate)`, with its doc and `TrafficBuffers`' rewritten | `traffic/mod.rs` |
| `f186c1e9` Count the auto-snapshots that are on disk | `auto_snapshots_on_disk` became `Option<u64>`, with its doc, its `Default` and the issue-#433 fixture | `snapshot/mod.rs` |
| `1e3f4d09` Say "?" when nothing has counted the zips | the null-not-zero assertions, and `stats_bar.rs` learning to read `AppSnapshot` | `snapshot/mod.rs`, `app/ui/stats_bar.rs` |
| `83b49b25` Report no memory reading, not a zero one | `test_bug_report_populated_runtime_metrics_in_zip`, 72 lines | `bugreport/zip.rs` |
| `3fa36362`, `a8ceccc5` | the `Unavailable` payload checked as JSON rather than substrings | `bugreport/zip.rs` |

Two checks stood in for "nothing was silently reverted", because
neither the census nor `make test` can see it:

1. A grep per hunk, eighteen of them, asserting the `develop`
   side of each change is present in the module that now owns it.
   Run before the rebase it failed seventeen of eighteen, which
   is what makes passing afterwards mean something.
2. Every non-blank line of `develop`'s `bugreport.rs`, stripped
   and sorted, compared against the same of the eleven new files
   plus `testsupport.rs`. Forty-two lines of `develop`'s file
   have no counterpart, and each is an import, a module doc, a
   `pub(super)` the move added, the `entry_bytes` ->
   `zip_entry_bytes` rename, or part of the re-export block step
   3f deletes on purpose. **No function body is among them**,
   which is the result the census cannot give.

One thing the rebase broke that only the compiler caught:
`develop` had added `AppSnapshot` to `stats_bar.rs`'s
`use crate::bugreport::{...}`, a line this phase never touched
because the pre-rebase branch did not import it there. The merge
kept `develop`'s line naming a module that no longer holds the
type, and `make build` failed on it. The fix is one import,
amended into step 3c -- the commit that moves `AppSnapshot` --
so every commit still builds.

`tools/source-size-baseline` conflicted three times, trivially
each time: `develop`'s figures were kept over the stale ones, and
the phase's deletion of the `ryll/src/bugreport.rs` entry stands.

Two items of bookkeeping that notes left outstanding turned out
not to be: the master plan records phase 2 as complete with merge
commit `c0aedd8`, which is right, and it records phase 3 as `In
progress`, which is also right -- that cell becomes `Complete`
when phase 4 closes it out, not here.

## Back brief

Three points needed the operator's answer before step 3a runs.
The first was a genuine fork; the other two were confirmations.
**All three are answered, on 2026-11-30 (AEDT)** -- the first
two at planning time, the third when implementation began. The
answers are recorded inline below.

1. **Which lands first, this phase or `honest-stats-2026-11-29`?**
   That branch is five commits on no remote in
   `../ryll-wt-honest-stats`, and it changes
   `ryll/src/bugreport.rs` -- the file this phase deletes. The
   overlap is small and known: 17 lines in two hunks, both
   inside `AppSnapshot`, which step 3c moves to
   `snapshot/mod.rs`. Either order works. Landing `honest-stats`
   first costs a rebase and nothing else; landing this phase
   first costs a hand re-application of two hunks into a file
   that did not exist when they were written, and five smaller
   conflicts in files both touch. The recommendation is
   `honest-stats` first, because it is the smaller change and
   the one that is already finished.

   **Answered: `honest-stats` lands first, and on 2026-11-30 the
   operator settled how.** Rather than idling until that branch
   merges, this branch was rebased onto its head and the phase
   implemented on top, so `honest-stats`' content still precedes
   the split and nothing is re-applied by hand. The push waits
   until it is on `develop`. The rebase moved every line number
   below `AppSnapshot` by +9 and all of them were re-measured
   before step 3a rather than trusted -- the branch is open as
   [#831](https://github.com/shakenfist/ryll/pull/831), and the
   *Execution notes* record what the re-measurement changed.

2. **Decision 1, accepting `bugreport/zip.rs` at about 820
   lines.** The master plan's target is "no resulting file
   exceeds roughly 800 lines" and it gives this phase the choice
   between a further split and a stated reason. The reason is
   stated, the alternative -- out-of-line test modules -- would
   change a repo-wide convention inside a move phase, and phase
   4 takes about 25 lines back off this file. Confirm, or say
   which further split you want.

   **Answered: accepted at about 820 with the stated reason.**
   Neither alternative was taken -- not splitting the core from
   its five entry points, and not adopting out-of-line test
   modules. The *Definition of done* pins the file at no more
   than 910, so an accidental overrun still fails. It landed at
   830 and the 2026-12-12 rebase took it to 900, all 70 of them
   a test `develop` wrote for a file this phase had already
   carved; the ceiling moved rather than the test being dropped
   or the file split inside a rebase.

3. **May this session push and open the pull request when the
   phase is implemented?** Phase 2's answer was yes, and the
   standing rule is that a push is not permission to open a PR.
   Asking now rather than at the end.

   **Answered: yes, on 2026-11-30 (AEDT)**, on the same terms as
   phase 2, and not before #831 is on `develop`.

Everything else is settled above. No step touches a live system,
no secret or token is needed, and the phase needs no network
beyond the existing offline cargo cache.
