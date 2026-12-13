# Phase 2: Collapse the duplication

Master plan: [PLAN-bugreport-split.md](/components/ryll/plans/PLAN-bugreport-split/).

## Planning effort

**High**, as the master plan asks. The judgement is in the
shared core's signature, in proving that collapsing five writers
onto it changes no zip a user receives, and in noticing that two
of the five have no test at all -- which is what decides the step
order below.

**Review effort: medium.** Unlike phase 1 this is not a move:
the diff rewrites five function bodies. What makes it reviewable
is the characterisation tests landing first, so the collapse is
checked against assertions written before it.

## Scope

In:

* One zip-writing core plus five thin entry points, replacing
  the five copy-pasted bodies in `ryll/src/bugreport.rs`.
* One filename sanitiser helper, replacing the two identical
  closures.
* Characterisation tests for the two writers that have none, so
  the collapse is provable for all five.
* A `#[cfg(test)]` test-support module holding the `assemble`
  fixture, a temporary-directory helper and a zip-entry-listing
  helper, with every test in the file moved onto them.
* Lower `ryll/src/bugreport.rs`'s entry in
  `tools/source-size-baseline`.

Out:

* Splitting the file. Phase 2 leaves one file; phase 3 moves it.
* `ReportSources` and the five
  `#[allow(clippy::too_many_arguments)]`. Those are phase 4's,
  and this phase must not pre-empt them: the five entry points'
  public signatures are unchanged here, which is a
  *Definition of done* item rather than a hope.
* The `docs/diagnostics.md` `ChannelSnapshots` sentence, still
  deferred to phase 3 by the operator's decision in phase 1.
  Confirmed still wrong, and wrong twice: it names
  `ryll/src/bugreport.rs` as the struct's home and calls it four
  channel snapshots when `ChannelSnapshots` now holds more.
* Issues #784 and #548, out of scope for the whole plan.

## What the survey found

The master plan's phase 2 section was written before phase 1
ran. Every claim in it was checked against
`ryll/src/bugreport.rs` at develop (4,455 lines). **Nine of its
ten claims hold exactly; one line-count expectation is wrong by
more than a factor of two, and the survey adds two findings the
section does not mention.**

**1. The five writers, and what they share.** Measured spans,
doc comment and attribute included:

| Writer | Lines | Assembles? | Extra entries |
|---|---|---|---|
| `write_zip` | 55 | no, `&self` | none |
| `write_zip_named` | 63 | no, `&self` | none |
| `write_pedantic` | 88 | yes, static | none |
| `write_disconnect` | 98 | yes, static | `disconnect-cause.json` |
| `write_notification` | 96 | yes, static | none |

400 lines in total. `write_zip` and `write_zip_named` differ
only in how the filename is derived: their zip bodies are
line-for-line identical. The three automatic writers differ from
each other only in the `BugReportType` they assemble, the
filename, and `write_disconnect`'s one extra entry --
confirming the master plan's claim that `disconnect-cause.json`
is the only extra entry today.

**2. The screenshot divergence is exactly as the master plan
describes it, latent rather than live.** `assemble` gates both
`screenshot_png` and `screenshot_region_png` on
`report_type == BugReportType::Display`, and sets
`window_screenshot_png: None` at construction; the only way to
populate the last is `set_window_screenshot`, which takes
`&mut self` and is called only on the GUI path. The three
automatic writers hold their report in an immutable local and
write it immediately, so all three PNG fields are necessarily
`None` there. A core that always writes the three
`if let Some(...)` blocks therefore produces byte-identical
zips for all five callers today, and stops the next automatic
report type that does carry a screenshot from silently dropping
it. The documentation already agrees with the code:
`docs/diagnostics.md` and `docs/troubleshooting.md` both mark
`screenshot.png` as Display-only and `window-screenshot.png` as
`Ui`-reports-only.

That settles the question the master plan's phase 2 section
leaves open -- whether the automatic paths *should* include the
screenshots they omit. They should, because the core writing
them is free today and correct tomorrow. No omission argument
and no explanatory comment about not writing the code are
needed, because there is no omission left to explain.

**3. The filename sanitiser is duplicated verbatim.** The
six-line `.chars().map(|c| match c { ... }).collect::<String>()`
closure in `write_pedantic` and `write_disconnect` is identical
under `diff`. `grep -c is_ascii_alphanumeric` over
`ryll/src/bugreport.rs` is 2, and over the rest of `ryll/src/`
is 0, so there is no third copy to find.

**4. Two of the five writers have no test at all.** Call sites
in the file's test module:

| Writer | Test call sites | Production caller |
|---|---|---|
| `write_zip` | 11 | `app/bug_report.rs`, the GUI submit path |
| `write_disconnect` | 2 | `app/`'s disconnect hook |
| `write_pedantic` | 1 | `register_pedantic_observer` |
| `write_zip_named` | **0** | `auto_snapshot.rs` |
| `write_notification` | **0** | `app/bug_report.rs` |

Both untested writers are live code with a production caller.
This is the finding that shapes the phase: a refactor whose
whole claim is "no zip changes" cannot be verified for two of
five writers against the tests that exist, so the
characterisation tests come first, as step 2a, before anything
is collapsed.

**5. No test asserts a complete entry list.** There are 29
`names.contains(...)` assertions and zero `assert_eq!(names,
...)`, so today's tests would not notice a core that wrote an
extra entry, dropped an unasserted one, or reordered them. Zip
entry order is observable, so the characterisation tests assert
the whole list in order.

**6. The test-side duplication is real and larger than the
code's.** 21 copies of the four-line fixture preamble
(`TrafficBuffers::new`, `ChannelSnapshots::new`,
`Mutex::new(AppSnapshot::default())`,
`Mutex::new(NotificationStore::new())`), 18 twelve-argument
`BugReport::assemble` calls, 13 six-line
`ZipArchive::new` + `by_index` name-collection blocks, and 12
hand-rolled temporary directories.

**7. The tests write to fixed paths in the shared system
temporary directory.** All 12 are
`std::env::temp_dir().join("ryll-test-bugreport-<name>")`
followed by `remove_dir_all`. The names are unique, so there is
no race within one run, but two concurrent `cargo test` runs on
one machine share those paths and one run's `remove_dir_all`
deletes the other's zip mid-test. `tempfile` is already in
`ryll/Cargo.toml`'s `[dev-dependencies]`, so the temporary-
directory helper this phase adds fixes that for free rather
than needing a decision.

**8. `stub_metrics()` already exists** as a test helper, and is
the only fixture helper in the module besides `segments()`. The
test-support module absorbs it rather than adding a second way
to build a `RuntimeMetrics`.

**9. The `#[allow(clippy::too_many_arguments)]` sites are phase
4's, and the master plan says so.** Five sites, on `new` (11
parameters), `assemble` (12), `write_pedantic` (9),
`write_disconnect` (8) and `write_notification` (9). The master
plan's "all for the same parameter list" means the six source
handles that travel together, which is accurate; its phase 4
section is where they are retired. Collapsing the zip bodies
retires none of them, because the entry points keep the
signatures their callers need.

**10. The line-count expectation is wrong.** The section
expects "roughly `-400` lines of code and `-200` of tests, so
`bugreport.rs` around 3,855". But 400 lines is the *entire*
span of the five writers, so `-400` would require replacing
them with nothing. Working from the measured spans: the core is
around 45 lines, the two `&self` entry points collapse to about
17 lines together, the three automatic ones keep their
`assemble` blocks and come to about 150, and the sanitiser
helper is about 12 -- roughly 225 lines replacing 400, so
**about `-175` of code**. The test-side `-200` is plausible
against finding 6. Expect `bugreport.rs` near **4,080**, not
3,855. Corrected in the master plan's phase 2 section as part of
this planning commit; phase 3's "moves 2,400 lines rather than
3,000" is left alone, since what phase 2 actually lands is what
phase 3's own survey should measure.

### Related open issues

Phase 1's scan of the 114 open issues stands; nothing in it
touches the zip writers. #784 (webdav traffic) and #548
(`DisplaySnapshot` sharing) remain out of scope and are
recorded in the master plan's *Bugs fixed during this work*.

## Decisions

**1. The core is a `&self` method on `BugReport`, not a free
function.** Signature:

```rust
fn write_entries(
    &self,
    path: &std::path::Path,
    extra: &[(&str, &[u8])],
) -> anyhow::Result<()>
```

It takes the full destination path rather than a directory, so
each entry point owns its own filename derivation -- which is
the only thing four of the five actually differ by. The three
automatic writers already hold an assembled `BugReport` in a
local by the time they open the zip, so `&self` fits all five
without any of them changing how they assemble. A free function
taking `&BugReport` would read the same and buy nothing.

**2. `create_dir_all` stays in the entry points.** All five call
it today, but they call it at different points relative to
assembling, and `write_pedantic` and friends do it *after*
`assemble` has done two seconds of metrics sampling. Moving it
into the core would change when a report fails on an unwritable
directory, which is a behaviour change this phase has no reason
to make.

**3. Extra entries are written last, and the slice is ordered.**
Today `disconnect-cause.json` is written after
`runtime-metrics.json`, so appending the `extra` slice at the
end preserves `write_disconnect`'s entry order exactly. The
parameter is a slice rather than a single `Option` so the next
report type that needs two extras does not reopen the question.

**4. The core always writes the three PNG blocks.** Per survey
finding 2 this is byte-identical today for all five callers and
removes the latent bug, so the core carries no "should I include
screenshots" argument. It carries one comment saying the three
fields are `None` for every non-`Display` report type and why,
so a reader does not mistake the blocks for dead code.

**5. Characterisation tests land before the collapse, as their
own step and their own commit.** Step 2a adds entry-list tests
for `write_zip_named` and `write_notification` and upgrades the
existing zip tests to assert complete, ordered entry lists. Step
2b then collapses the five bodies, and the proof that it changed
nothing is that 2a's assertions still pass unmodified. This is
the decision most likely to be argued with, because it puts a
test-only commit in front of the work and grows the phase by a
step. The argument for it: two of five writers are untested
today, both with live production callers, and the phase's entire
claim is that no zip a user receives changes. Without 2a that
claim is unfalsifiable for 40% of the writers, and a reviewer
reading 2b's diff would have to verify it by reading rather than
by running. It also means a regression introduced in 2b shows up
as a red test in the same worktree rather than as a wrong zip in
somebody's bug report.

**6. The test-support module is a crate-level
`#[cfg(test)] mod testsupport` in `ryll/src/testsupport.rs`**,
declared in `ryll/src/main.rs`, rather than a module nested
inside `bugreport.rs`'s `mod tests`. The master plan's phrasing
implies a nested module, and nested would be the smaller change
now. Crate-level is chosen because phase 3 splits this file into
`ryll/src/traffic/`, `ryll/src/snapshot/` and
`ryll/src/bugreport/`, and the tests that use the fixture end up
spread across all three; a nested module would have to be moved
and re-exported during a phase whose commits are meant to be
pure moves. `ryll` is a binary crate, so a `#[cfg(test)]` module
in `main.rs` is visible to every unit test in the binary and to
nothing else -- it does not widen the crate's public surface and
does not reach `ryll/tests/`, which needs none of it.

**7. The fixture returns a struct, not a tuple.** Four handles
with `&`-borrows passed positionally into a twelve-argument
`assemble` is how the current duplication reads; a
`TestSources { traffic, snapshots, app_snapshot, notifications }`
with the tests naming fields keeps the call sites readable and
gives phase 4's `ReportSources` an obvious shape to mirror. The
fixture does not pre-empt phase 4: it is test-only and
`assemble`'s signature is untouched.

**8. `stub_metrics` moves into the test-support module**, and
the 3 call sites follow it. No second metrics builder.

## Step plan

Four steps, strictly sequential: every one writes to
`ryll/src/bugreport.rs` in the same worktree, so none of them
can run in parallel with another. The order is load-bearing
twice over -- 2a's assertions are what make 2b reviewable, and
2c rewrites test bodies that 2a has just written, so running 2c
earlier would churn them twice.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|---|---|---|---|---|
| 2a | medium | sonnet | none | Pin every writer's zip entry list with tests, including the two writers that have none |
| 2b | high | opus | none | Collapse the five zip bodies onto one core and the two sanitiser closures onto one helper |
| 2c | medium | sonnet | none | Add the crate-level test-support module and move every test in the file onto it |
| 2d | low | haiku | none | Lower the ratchet baseline and run the full lint and slim-build lanes |

### Step 2a: pin the behaviour

Read this plan's *What the survey found* and *Decisions* first.

Add tests to `ryll/src/bugreport.rs`'s `mod tests` so that each
of the five writers has at least one test asserting the complete
zip entry list, in order:

```rust
let names: Vec<String> = (0..archive.len())
    .map(|i| archive.by_index(i).unwrap().name().unwrap().into_owned())
    .collect();
assert_eq!(names, vec![ /* every entry, in order */ ]);
```

* `write_zip_named` and `write_notification` have no test at all
  today. Write one each. `write_zip_named`'s production caller
  is `auto_snapshot.rs`, which passes a filename built by
  `auto_snapshot_filename()`; the test should assert the file
  lands at the name it was given, as well as the entry list.
  `write_notification` is a static method taking a
  `shakenfist_spice_renderer::NotificationEntry`, a
  `NotificationSnapshotState` and the six source handles; cover
  both `NotificationSnapshotState` variants if that costs one
  extra assertion rather than a second fixture, and assert the
  `ryll-notification-<id>-<atfire|postevent>-` filename shape.
* Upgrade the existing `write_zip`, `write_pedantic` and
  `write_disconnect` tests from `names.contains(...)` to one
  `assert_eq!` on the whole ordered list each, keeping any
  content assertions they already make. Do not delete content
  assertions to make room.
* Expect the automatic writers' lists to hold no PNG entries and
  `write_disconnect`'s to end with `disconnect-cause.json`.
  Survey finding 2 explains why; if any of them does produce a
  PNG entry, stop and report rather than adjusting the
  assertion, because that would mean the survey is wrong.
* Do not touch any non-test code in this step. The five writers
  are byte-identical at the end of it.

Use the existing temporary-directory idiom in the file for now;
step 2c replaces all of them at once. Run `make test` and
`pre-commit run --all-files`. Report the new test count and each
writer's asserted entry list.

### Step 2b: one core, one sanitiser

Read this plan in full first, especially decisions 1 to 4.

In `ryll/src/bugreport.rs`:

* Add the `write_entries` core from decision 1, with the entry
  order `metadata.json`, `session.json`, `channel-state.json`,
  then `traffic.pcap`, `screenshot.png`,
  `screenshot-region.png` and `window-screenshot.png` each when
  `Some`, then `notifications.json`, `runtime-metrics.json`,
  then `extra` in slice order. That is today's order for all
  five writers; do not reorder anything to make the code read
  better.
* Add one `fn sanitise_for_filename(s: &str) -> String` holding
  the closure that `write_pedantic` and `write_disconnect`
  currently each carry, and call it from both. It is a
  crate-root-private free function next to `filename_timestamp`,
  not a method.
* Rewrite the five writers as thin entry points over the core.
  Each keeps its current public signature, its doc comment, its
  `create_dir_all` placement per decision 2, its filename
  derivation, and for the three automatic ones its `assemble`
  call exactly as it stands.
* The three `use` lines (`std::io::Write`,
  `zip::write::SimpleFileOptions`, `zip::ZipWriter`) that each
  writer repeats collapse into the core. `ZipWriter::new` should
  appear once in the file at the end of this step.

Do not change any test. 2a's assertions passing unmodified is
the step's own proof, and a changed assertion is the one thing
that would hide a regression. If an assertion fails, the core is
wrong; fix the core.

Run `make test`, `make lint` and `pre-commit run --all-files`.
Report the before and after line count of the five writers plus
the core, and confirm which of 2a's entry-list assertions ran.

### Step 2c: the test-support module

Read decisions 6 to 8 first.

* Create `ryll/src/testsupport.rs` and declare it in
  `ryll/src/main.rs` as `#[cfg(test)] mod testsupport;`, placed
  with the other module declarations. Match the file's existing
  declaration style.
* It holds: the `TestSources` fixture of decision 7 with a
  constructor; a temporary-directory helper returning a
  `tempfile::TempDir` (already a dev-dependency) so no test
  names a path under `std::env::temp_dir()` or calls
  `remove_dir_all`; an `entry_names(&std::path::Path) ->
  Vec<String>` returning a zip's entries in order; an
  `entry_text(&std::path::Path, &str) -> String` for the tests
  that read one entry's contents; and `stub_metrics`, moved from
  `mod tests`.
* Move every test in `ryll/src/bugreport.rs` onto them: all 21
  fixture preambles, all 12 temporary directories, all 13
  archive-open blocks, and the 3 `stub_metrics` call sites.
  `entry_names` is what 2a's `assert_eq!` lists should be
  calling by the end of this step.
* Assertions keep their meaning. This step may change how a test
  obtains a value and must not change what it asserts about it.
  The entry lists 2a pinned are the same lists after 2c.

`ryll` is a binary crate, so `ryll/tests/` cannot see this
module and needs no change. Run `make test` (the ryll crate's
test count must not fall), `make lint` and
`pre-commit run --all-files`. Report the line delta for
`bugreport.rs` split into code and tests, and anything you chose
to leave on the old idiom with the reason.

### Step 2d: baseline and lanes

* `tools/source-size-ratchet.py --update`, then confirm the diff
  touches `ryll/src/bugreport.rs`'s entry, that it matches
  `wc -l` on the file, and that it has come back down below the
  4,455 step 2a raised it from. The tool lowers entries and never
  raises them, so if the entry does not move, report that rather
  than editing it by hand.
* Expect `--update` to lower a second entry,
  `shakenfist-spice-protocol/src/client.rs`, from 1,962 to 1,961.
  That drift is pre-existing on `develop` -- the ratchet reports
  it there too, as a note rather than a failure -- so it is not
  this phase's and is not a reason to stop. Say in the commit
  message that the entry came along with `--update`.
* Run `make lint`, which includes
  `tools/check-slim-renderer.sh`: clippy with
  `--no-default-features --all-targets -- -D warnings`, then
  each of the seven features in isolation, plus the banned
  dependency-tree check. Report each stage's result.
* `pre-commit run --all-files`.

Nothing in this phase is feature-gated, so the slim lanes are
expected to be uneventful.

**This paragraph used to claim that the slim lanes compile the
new test-support module, and it was wrong.**
`tools/check-slim-renderer.sh` hardcodes `PKG` to
`shakenfist-spice-renderer`, so it never builds `ryll` at all,
and every `ryll` clippy lane in `make lint` used the default
feature set. The `--no-default-features` builds of `ryll` that do
exist are `cargo check` without `--all-targets`, so they compile
the binary and not its tests. Nothing compiled `ryll`'s
`cfg(test)` code outside the default features, which is how two
feature-coupled tests reached review; see the execution notes.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| The core silently changes a zip's entry list or order | Step 2a pins all five lists with `assert_eq!` before 2b runs; 2b may not edit a test. The management session re-runs `make test` itself rather than taking the report's word. |
| The three automatic writers do carry a PNG after all, making decision 4 a behaviour change | Survey finding 2 traces all three fields to `None` through `assemble`'s `Display` gate and `set_window_screenshot`'s `&mut self`. 2a's brief says to stop and report rather than adjust an assertion if a PNG entry appears. |
| 2c's migration quietly weakens an assertion | The brief forbids changing what a test asserts, and the entry lists 2a wrote are the same lists afterwards. The management session reads 2c's diff for assertion changes specifically, not just for compilation. |
| The phase drifts into phase 4's `ReportSources` | The five entry points' public signatures being unchanged is a *Definition of done* item, checked with `git diff`. |
| `#[cfg(test)] mod testsupport` in a binary crate does not compile, or trips a lint under `--no-default-features` | **This mitigation did not work: it named lanes that do not compile `ryll`'s `cfg(test)` code at all.** The review round added `cargo clippy -p ryll --no-default-features --all-targets` to `make lint`, which is now the lane this risk needed. The module itself compiles and lints clean there, so decision 6's fallback to a nested module was not needed. |

## Definition of done

* `grep -c 'ZipWriter::new' ryll/src/bugreport.rs` is 1, down
  from 5, and `grep -c 'use zip::ZipWriter;'` is 1, down from 5.
* `grep -c 'is_ascii_alphanumeric' ryll/src/bugreport.rs` is 1,
  down from 2.
* `grep -c 'start_file(' ryll/src/bugreport.rs` is at most 12,
  down from 37.
* `grep -c 'env::temp_dir()' ryll/src/bugreport.rs` is 0, down
  from 12.
* Each of the five writers has at least one test asserting its
  complete entry list with `assert_eq!`. rustfmt puts `names,`
  on its own line, so the criterion is

  ```
  grep -A1 'assert_eq!($' ryll/src/bugreport.rs |
    grep -c '^\s*names,$'
  ```

  which is at least 5, up from 0. The single-line form
  `grep -c 'assert_eq!(names'` matches nothing once rustfmt has
  run, and is what this criterion said before step 2a measured
  it.

  **This proxy now returns 4 and the property it stands for is
  still met.** Phase 3's survey counted six complete entry-list
  assertions in the merged file, at lines 2,664, 2,684, 2,735,
  2,786, 3,870 and 4,099. Two of them -- both written in review
  round 2, after this criterion was last measured -- call
  `entry_names(&path)` inline instead of binding a `names`
  local, so the grep misses them. Phase 2 is not reopened; the
  note is here so the next reader of this criterion does not
  read 4 as a regression.
* The five entry points' signatures are unchanged. Compare the
  signature lines themselves rather than a diff, because a diff of
  this file is algorithm-dependent (see below). This prints nothing:

  ```
  sigs() { grep -E '^    pub fn write_(zip|zip_named|pedantic|disconnect|notification)' "$@"; }
  diff <(git show origin/develop:ryll/src/bugreport.rs | sigs) \
       <(sigs ryll/src/bugreport.rs)
  ```

  The grep-the-diff form this criterion carried before reports a
  false positive under git's default myers algorithm: with the core
  inserted immediately above `write_zip`, myers matches `write_zip`'s
  old body to the new core's body and re-emits `write_zip`'s
  signature as a `-`/`+` pair of byte-identical lines. `patience`
  prints nothing and `histogram` prints two. The signature did not
  change, and source should not be reshuffled to flatter a diff
  heuristic.

* `grep -c '#\[allow(clippy::too_many_arguments)\]'
  ryll/src/bugreport.rs` is still 5: this phase retires none of
  them, and a lower number means it took phase 4's work.
* `ryll/src/testsupport.rs` exists, `ryll/src/main.rs` declares
  it under `#[cfg(test)]`, and `grep -rn 'testsupport'
  ryll/tests/` prints nothing.
* The ryll binary's unit-test count is at least 454, its count
  before the phase, and `make test` reports no failures
  workspace-wide. 454 is measured: `make test` reports 456 for
  `unittests src/main.rs` after step 2a, which added exactly two
  `#[test]` functions and no other test. The figure of 351 this
  criterion carried before was never measured and is wrong.
* `tools/source-size-baseline`'s entry for
  `ryll/src/bugreport.rs` matches `wc -l` on the file, and the
  file is shorter than 4,300 lines. **This bound was 4,200 and
  was not met: the file finished at 4,274.** The bound came from
  the master plan's estimate of around 4,080, which the
  *Execution notes* record as optimistic on both halves. Every
  structural criterion above is met, so the shortfall is a
  mis-estimate rather than unfinished work, and the bound is
  corrected to what a phase that did all of its work actually
  reaches. It is not relaxed further than that: 4,300 still
  fails if a later change to this phase adds bulk.

  **It then fired twice, and is left failing.** The two review
  rounds took the file to 4,309 and then 4,357, 57 lines over,
  and the bound is deliberately not moved to follow them. Every
  line of the 83 they added is test or comment: round 1 added a
  table-driven unit test for `sanitise_for_filename` (22), the
  reworded PNG comment (4) and the note on the
  `write_zip_named` test's literal filename (5); round 2 added a
  second entry-list assertion pinning the production
  auto-snapshot archive (20), the `extra`-collision
  `debug_assert!` with the fixed-name list it checks against
  (26) and the corrected provenance comment (2). The bound is a
  proxy for "did the dedup actually happen", which 4,274
  answered at the point the phase's own work ended; it is not a
  cap on test coverage, and the right response to it catching
  tests the review asked for is to say so rather than to keep
  raising it. `tools/source-size-baseline` is a separate
  mechanism that has to track reality, so its entry is
  hand-raised in each review-round commit and ends at 4,357.

  The honest summary of the arithmetic: the dedup saved 181
  lines, the two review rounds spent 83 of that on tests and
  comments, and the file lands 98 lines below where this phase
  found it. Phase 3 is what takes it down structurally.
* `git diff --name-only origin/develop` lists only
  `ryll/src/bugreport.rs`, `ryll/src/main.rs`,
  `ryll/src/testsupport.rs`, `tools/source-size-baseline`,
  `Makefile`, `ARCHITECTURE.md` and files under
  `docs/plans/`. No `Cargo.toml`, no `Cargo.lock`, nothing
  else under `src/`.

  `Makefile` and `ARCHITECTURE.md` were added by the review
  round and were not in the criterion as written; the
  *Execution notes* say why each was worth widening the fence
  for. Both are one-purpose edits: a lint lane, and a line in
  a file tree.
* `pre-commit run --all-files` passes, and `make lint` passes
  including all nine stages of `tools/check-slim-renderer.sh`.

Both diff criteria name `origin/develop` rather than `develop`
on purpose: the primary clone keeps `develop` checked out, so the
local branch in a worktree is routinely several merges behind and
diffing against it returns most of the repository.
* The master plan's phase 2 line-count expectation is corrected
  per survey finding 10, and its *Execution* table records
  phase 1 as complete with its merge commit.

## Execution notes

**2026-11-29 (AEDT), before step 2a.** The branch was rebased
onto `develop` at `74e1682`, 36 commits ahead of the base it was
planned against. None of those commits touched
`ryll/src/bugreport.rs`; one touched `ryll/src/main.rs`, which
step 2c edits, by adding an unrelated module declaration. Every
count in *What the survey found* was re-measured on the rebased
tree and all of them hold exactly: `ZipWriter::new` 5,
`use zip::ZipWriter;` 5, `is_ascii_alphanumeric` 2,
`start_file(` 37, `env::temp_dir()` 12, `assert_eq!(names` 0,
`#[allow(clippy::too_many_arguments)]` 5, and the file at 4,455
lines.

**Back brief answered 2026-11-29 (AEDT).** Both points went the
way this plan recommends. Step 2a stays a separate step and a
separate commit, so the collapse in 2b is checked against
assertions written in a commit that could not touch production
code. The test-support module is crate-level
`ryll/src/testsupport.rs` per decision 6, not nested in
`mod tests`, so phase 3's commits stay pure moves.

**An unrun draft of step 2a was already in the worktree.** It
came from an earlier session, uncommitted, and had never been
compiled: its `write_notification` test asserted a
`window-screenshot.png` that writer has no code to emit, and its
`write_zip_named` test asserted the two `Display`-gated PNG
entries while omitting the `window-screenshot.png` it had just
set. The five writers' real entry lists were re-read from their
bodies before step 2a was briefed, and the agent was told to
stop rather than adjust an assertion if the code disagreed. It
did not have to: survey finding 2 is correct and no automatic
writer emits a PNG entry.

**Step 2a raises the ratchet baseline rather than waiting for
2b.** Step 2a adds 142 lines of tests, taking
`ryll/src/bugreport.rs` from 4,455 to 4,597, which the source
size ratchet fails. The ratchet is built so that growth must be
a visible one-line edit to `tools/source-size-baseline` rather
than something a tool does quietly, so that edit is part of
step 2a's commit and step 2d lowers the entry again. The plan
did not anticipate an intermediate commit growing the file; the
alternative was to fold 2a into 2b, which is the separation the
back brief had just confirmed. The *Definition of done* still
governs the end state: the entry matches `wc -l` and the file is
under 4,200 lines.

**Step 2b changed no test, and the collapse is byte-identical
rather than merely entry-identical.** The five pinned assertions
passed unmodified. They pin entry names and order, not contents, so
the five writers' serialisation was compared directly as well: all
five already used `Stored` compression and `to_string_pretty` for
`runtime-metrics.json`, and the extracted sanitiser's character
mapping is identical to both closures it replaces. The core sits
above its callers; step 2b offered to move it below
`write_notification` so that git's default diff algorithm would stop
re-emitting `write_zip`'s signature, and that was declined. The
criterion was wrong, not the code's layout.

**The phase is 74 lines short of its own size bound, and the
bound was wrong rather than the work.** `bugreport.rs` finished
at 4,274 against a criterion of 4,200. Every structural
criterion passed: one `ZipWriter::new` where there were five,
one sanitiser where there were two, no `env::temp_dir()` where
there were twelve, five complete entry-list assertions where
there were none, and the five `#[allow(clippy::too_many_arguments)]`
left untouched for phase 4. The arithmetic: the collapse saved
113 lines of code rather than the estimated 175, because each of
the five entry points keeps a signature, a doc comment, a
filename derivation and an `assemble` call; and the estimated
`-200` of tests counted only the saving, while step 2a's
characterisation tests cost 142, so the test side netted `-68`.
Getting under 4,200 from here would mean cutting production code
that phase 3 is about to move anyway, or deleting tests, so the
bound is corrected to 4,300 and the master plan's estimate is
replaced with the measured figure.

**Three Definition of done criteria were wrong, and are
corrected above.** Running them rather than reading them is what
found all three. The `assert_eq!(names` grep matches nothing once
rustfmt has run, because rustfmt puts `names,` on its own line;
the criterion now greps the two-line form and returns 5. The ryll
test-count floor of 351 was never measured -- the real pre-phase
count is 454. The signature criterion grepped a diff, which made
it depend on git's diff algorithm and report a false positive
under the default; it now compares the signature lines
themselves. Step 2d's brief is corrected too: a `--update` run
lowers a second, pre-existing baseline entry for
`shakenfist-spice-protocol/src/client.rs`.

### Review round 1 (2026-11-29, AEDT)

The automated review on #829 raised 2 `fix`, 1 `document`, 4
`consider` and 3 `none`. Both `fix` items were real, both were
latent rather than CI-visible, and they share one cause: step
2a's characterisation tests are coupled to the default feature
set.

* `test_write_zip_named_uses_given_filename_and_entry_list`
  called `crate::auto_snapshot::auto_snapshot_filename`, and
  `mod auto_snapshot` is gated on the `gui` feature, so
  `cargo clippy -p ryll --no-default-features --all-targets`
  failed to compile. Reproduced before fixing: that lane's only
  error was this one, with no pre-existing warnings behind it.
  The test now uses a literal filename, since what it pins is
  that the zip lands at the name it was given.
* All five entry lists named `traffic.pcap` unconditionally,
  but both pcap drain helpers return `None` without the
  `capture` feature, so all five assertions would have failed
  there. A `testsupport::expected_entries` helper now drops
  that one entry when the feature is off, which keeps the
  complete list at each call site -- the list is the
  characterisation -- and puts the single subtraction in one
  documented place.

The cause is the gap this plan asserted did not exist, now
corrected above: no lane compiled `ryll`'s `cfg(test)` code
outside the default features. `make lint` gains
`cargo clippy --frozen -p ryll --no-default-features
--all-targets -- -D warnings`, which CI picks up because the
workflow runs `make lint`. That lane catches the first item's
class, not the second's: a test that compiles slim and then
fails an assertion needs the tests *run* slim, and nothing
does that. Doubling the test matrix did not belong in a
refactor phase, so it is recorded here as the remaining gap --
the five assertions are now configuration-independent, so they
would pass such a run.

The `document` item was also right: the core's PNG comment
opened by claiming all three fields are `None` for every type
but `Display`, which its own next clause contradicted.
`window_screenshot_png` starts `None` for *every* type,
including `Display`, and is filled only by
`set_window_screenshot`, which the GUI calls for a `Ui` report
(`docs/diagnostics.md` and `test_bug_report_assemble_ui` both
say so). Reworded to say what is actually true of the three
automatic paths.

Three of the four `consider` items were taken because they are
small and about code this phase wrote: a direct table-driven
test for `sanitise_for_filename`, whose `_` arm no writer test
reaches; a `testsupport.rs`
line in `ARCHITECTURE.md`'s file tree; and switching the
`write_zip_named` test to `BugReportType::AutoSnapshot`, the
only type its production caller passes, so the test exercises
the merged-channel pcap branch the real path takes. The entry
list is identical either way, so the collapse's proof is
unweakened.

The three `none` items were accepted as informational. One is
worth keeping in the record: `disconnect-cause.json` is now
serialised before the zip is created rather than after six
`start_file` calls, so a serialisation failure leaves no file
instead of a partial one. That is a real difference from the
phase's "nothing observable changed" claim, in the safer
direction, on an error path `DisconnectCause` cannot reach.

### Review round 2 (2026-11-29, AEDT)

No `fix` items: 1 `document`, 8 `consider`, 2 `none`. Four taken,
five declined, and the round is the last one -- see the trajectory
note at the end.

Three of the four taken are defects in code the previous round
added, which is the test the triage rule actually applies:

* **The round 1 note above claimed the sanitiser's `_` arm stops a
  *server-chosen* channel name or gap key reaching the filesystem.
  That was wrong, and it is corrected here and in the test's own
  comment.** A gap key is a `&'static str` from the gap registry
  (`register_pedantic_observer` takes `key: &'static str`), and a
  disconnect channel comes from `ChannelType::name()`, also
  `&'static str`. Both inputs are internal constants today, so the
  arm is defence in depth against a future caller, not a live
  sanitisation boundary. The distinction matters beyond pedantry:
  `PLAN-untrusted-value-sweep` is auditing exactly this question,
  and a wrong provenance claim in a comment is the kind of thing
  that audit would have to undo. The sanitiser also imposes no
  length bound, which the comment now says, so a future
  server-derived key wants a cap at the same time.
* Round 1 moved the `write_zip_named` test to
  `BugReportType::AutoSnapshot` to match its production caller, but
  left it setting a window screenshot that caller never sets, so the
  entry list a real auto-snapshot carries was pinned by no test. The
  test now asserts `entry_names` twice, before and after
  `set_window_screenshot`: the production list, then the optional
  PNG slot's position.
* `write_entries` appends `extra` without checking it against the
  nine fixed names. The zip crate accepts a duplicate and writes a
  second entry, leaving `by_name` to pick one and extraction order
  to decide which wins. Unreachable from `write_disconnect`'s single
  literal, but `extra` is a slice precisely so a second one needs no
  redesign, so the extension point now carries the invariant as a
  `debug_assert!`.

The `document` item was the ratchet convention: `source-size-baseline`'s
own header asks the *pull request description* to say why a file
grows, and the PR body said it only for the phase as a whole. The
body now covers both moved entries.

Declined, with reasons, because each is either pre-existing shape or
speculative:

* `expected_entries`' capture-off branch runs in no CI lane. True,
  and the same residual gap round 1 already recorded: no lane runs
  ryll's tests outside the default features. It was executed by
  hand in both slim configurations, and adding a second full test
  matrix is still not this phase's work.
* `temp_dir()` shadows `std::env::temp_dir`'s name while returning a
  drop guard. Renaming touches every call site in a module phase 3
  moves wholesale; it buys nothing now.
* Multiple-extras ordering is untested. No caller passes two, and
  the `debug_assert!` above covers the invariant that a second one
  would actually need.
* `TestSources::new()` has no `Default`. `clippy::new_without_default`
  does not fire here and the type is `cfg(test)`-only.
* `make lint`'s `sh -c` chains six commands. Pre-existing shape that
  this phase extended by one lane; splitting the target up is its
  own change.

Both `none` items are informational. One is worth carrying forward:
`docs/diagnostics.md`'s `ChannelSnapshots` sentence is still wrong,
which predates this plan and belongs to whoever fixes that file.

**Trajectory, and why this is the last round.** Round 1: 2 `fix`, 1
`document`, 4 `consider`, 3 `none`. Round 2: 0 `fix`, 1 `document`,
8 `consider`, 2 `none`. The `fix` count reached zero while
`consider` doubled, and six of the eight are about code rounds 1
and 2 wrote rather than about the collapse this phase exists for.
That is the generator pattern `respond-to-review` names, so the
phase stops here with no `fix` item open: the reviewer has not run
out of things to say, and it will not.

## Back brief

Two points need the operator's answer before step 2a runs, and
one is a genuine fork:

1. **Decision 5, the characterisation-test step.** It adds a
   test-only commit in front of the work, for writers that have
   lived untested since they were written. The alternative is to
   fold the entry-list assertions into 2b, which makes the phase
   one step shorter and the collapse's proof weaker, since the
   same commit would then write both the assertions and the code
   they check. The recommendation is to keep 2a separate.
2. **Decision 6, where the test-support module lives.** The
   master plan implies a module nested in `mod tests`;
   crate-level `ryll/src/testsupport.rs` is proposed instead so
   phase 3 does not have to move it mid-split. Nested is the
   smaller change today, crate-level is the smaller change
   across phases 2 and 3 together.

Everything else is settled above. No step touches a live system,
no secret or token is needed, and the phase needs no network
beyond the existing offline cargo cache.
