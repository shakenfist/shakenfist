# Flow control phase 3: heat from what the platform delivers

Planning effort: **high**. The phase turns on a streaming
heuristic, a clock shared with a test harness that pauses time,
and new state behind an existing lock, which the project's own
guidance puts at high effort.

## Scope

In scope:

- Change *times* recorded at the rate the platform delivers
  changes, instead of once per frame andris manages to send.
- Both display backends feeding one shared mechanism: qemu with a
  pixel diff, X11 from its damage events.
- The photographic share still decided by the encoder, from the
  tiles it actually sent.
- #155's own acceptance test, and closing #155.

Out of scope, deliberately:

- **Narrowing capture to the diffed rectangles.** Once qemu knows
  which tiles of an update really changed it could also capture
  and encode less. That is a larger and riskier change -- a wrong
  diff would stop pixels reaching the client, rather than only
  mis-counting heat -- and it wants phase 4's measurement to
  justify it. Recorded in the master plan's Future work.
- `andris/src/server/channel.rs`. It stands at 1477 lines against
  the ratchet's 1500 (`tools/source-size-ratchet.py:134`), and
  nothing this phase needs is in it.
- `andris/src/server/updates/lossy.rs`, which tracks tiles due a
  lossless refresh and does not feed heat.
- `choose_encoding` and the encoder's JPEG decision, which this
  phase reads and does not change.
- The full eight-cell matrix. Phase 3 runs the one cell its
  definition of done names; phase 4 re-runs the matrix.
- The synthetic backend beyond keeping it compiling.

## What the survey found

The master plan's phase 3 section (`PLAN-flow-control.md:488-511`)
was written before develop's per-tile encoding work landed. Its
conclusion survives; two of its premises do not. Corrected at
source in this phase's first commit, so a later reader does not
trip over them.

**Confirmed.** `HeatMap::record` takes two regions and is at
`andris/src/server/updates/heat.rs:170`, exactly as cited.
`MIN_PHOTOGRAPHIC_PERCENT` is at `heat.rs:66` and is 20, consumed
at `heat.rs:265` as `photographic * 100 >= changes *
MIN_PHOTOGRAPHIC_PERCENT`. `frame()`
(`andris/src/server/display.rs:758`) does build the photographic
region from an `is_lossy` filter over `update.draws`
(`display.rs:805-809`). There is exactly one non-test caller of
`record`, at `display.rs:999` inside `detect()`, reached only from
the end of `frame()`, so recording is at the send rate as the
section says. Nothing in this phase's scope has already shipped.

**Stale: `choose_encoding`.** It is at
`andris/src/server/updates/encode.rs:394`, not `206-223`, and it
no longer calls `looks_photographic`. Its signature is
`choose_encoding(image, options, photographic: bool)`, and the
flag arrives from `Part.photographic` (`encode.rs:270-277`), set
per tile by `compresses_poorly` and gated by
`big_enough_for_jpeg`, after develop cut rects so that no draw
mixes photographic and non-photographic tiles. Issue #155's own
line references are stale for the same reason.

**Stale, and it strengthens the section's argument.** The section
says the platform cannot make the photographic call "having
encoded nothing". True, but the sharper reason is that the verdict
is an *outcome*, not a prediction: even a tile flagged
photographic is sent as LZ4 or a bitmap when JPEG does not pay
(`encode.rs:413`). `is_lossy` over the draws that came out is the
only place the truth exists.

**Phase 2 made the problem worse.** The loop's send gate is now
`damage_pending && cap_open && room && bytes_fit`
(`display.rs:300-310`), and `bytes_fit` holds a frame back while
unacked bytes plus the previous frame's cost exceed the budget,
even when the ack window has room. Fewer sends mean fewer records.
Meanwhile `DamageHub::damage` keeps ORing rectangles into one
pending region and `take()` collapses them, so many changes become
one recorded change.

**The arithmetic that makes #155 unachievable today.** A tile is
hot at `HOT_FRAMES` (20, `heat.rs:50`) changes inside `HOT_WINDOW`
(2 s, `heat.rs:55`) with no gap over `HOT_MAX_GAP` (200 ms,
`heat.rs:61`), and a gap over that *clears* the tile's history
(`heat.rs:181`). At 4 Hz, twenty records need five seconds and
every gap is 250 ms, so the history clears before it ever fills.
`heat.rs:52-54` already says in prose that sending fewer than ten
frames a second never streams.

**The platform does not diff, and on qemu that matters.**
`Framebuffer::copy` (`andris/src/platform/qemu/framebuffer.rs:230`)
converts pixel format row by row and compares nothing, and
`update_from_patch` returns the whole clipped rectangle whether or
not a pixel differs. Counting qemu's damage as change would
therefore count repaints that changed nothing. X11 has no screen
copy at all: capture is on demand through GetImage or MIT-SHM
(`andris/src/platform/x11/capture.rs:134-149`), and damage arrives
as XDamage `RawRectangles` on its own thread.

**One choke point each.** qemu reaches the hub at
`platform/qemu/listener.rs:399-402`, inside `Shared::update`.
X11 reaches it at `platform/x11/damage.rs:104`, inside `report`.
Both are single call sites.

**Open questions 5 and 6** (`PLAN-flow-control.md:278-292`) are
still open and untouched by phases 1 and 2. This phase answers
both; decisions 1 and 3 below are those answers, and the master
plan is updated to say so.

**Room under the ratchet**, threshold 1500: `channel.rs` 1477,
`display.rs` 1362, `platform/damage.rs` 1296, `encode.rs` 930,
`heat.rs` 590.

## Decisions

### 1. Both backends feed one mechanism; only qemu diffs pixels

This answers open question 5 -- where the platform-side diff is
done and who pays for it -- and it answers it differently for each
backend, because the cost is different.

The shared mechanism lives in `andris/src/platform/damage.rs`, at
`DamageHub`, which both backends already funnel through. qemu
diffs, because `Framebuffer::copy` already has the old and the new
pixels in hand and a comparison rides along in a loop that runs
anyway. X11 does not diff, because its pixels are not in hand: a
diff there would mean a GetImage per damage event, or holding a
full screen copy that does not exist today.

The consequence is an asymmetry worth stating plainly: X11 counts
a redraw that changed nothing as a change, and qemu does not. X11
is the better of the two cases even so, because XDamage comes from
drawing operations the X server actually performed, where qemu's
updates are framebuffer patches that may be byte-identical to what
they overwrite. The residual risk is a stream started over static
photographic content that something keeps repainting; what bounds
it is `MIN_PHOTOGRAPHIC_PERCENT` and the fact that a stream that
should not have started ends on its own once the heat decays.

Mikal chose both backends over qemu alone, so that the production
target benefits and #155 is met rather than half-met.

### 2. Change counting does not touch what gets captured

`DamageHub::damage` keeps its signature and its meaning: the
rectangles that must be re-captured. What changed in planning is
who records: `damage` itself stamps and records what it is given,
so every backend counts change by default, and qemu alone
overrides that with a method carrying the tiles its diff proved
changed.

The first draft had each backend call a second method alongside
`damage`, and step 3a proved that wrong before any of it was
built. There are seven production call sites -- one in X11, two in
qemu, four in the synthetic platform -- and the synthetic one is
the platform every integration test runs on, so an opt-in scheme
would have left the acceptance test unable to pass however
correctly the rest was wired. Recording by default is also the
only version that a fourth backend cannot silently forget.

The alternative -- having qemu report only the diffed rectangles
as damage -- is tempting, because it would also cut what the
encoder has to do. It is rejected for this phase because it puts
the diff on the path that decides whether pixels reach the client
at all. A diff that is wrong in the design chosen here
mis-attributes heat, and a stream starts late or not at all; the
same bug in the rejected design leaves stale pixels on the
client's screen with nothing to correct them. Those failure modes
are not comparable, and the second one is the kind that is found
by a user rather than by a test.

### 3. `heat.rs` keeps tokio's clock, and the platform stamps with it

This answers open question 6. The master plan proposed that the
platform stamp a change "with a clock phase 3 chooses", and feared
that moving `heat.rs` to `std::time::Instant` would cost the
pausable-time tests. Neither cost is necessary.

Read tokio's clock (`time/clock.rs`, tokio 1.54.1 as locked):
`Instant::now()` returns `Instant::from_std(std::time::Instant::
now())` while `DID_PAUSE_CLOCK` is false, and otherwise asks
`with_clock`, which calls `Handle::try_current()` and takes the
same `std` value when that comes back missing-context -- which is
what a thread with no runtime gets. So in production, where
nothing pauses the clock, a stamp from qemu's D-Bus handler or
X11's damage thread is the monotonic clock with a wrapper.
`heat.rs:42` keeps `use tokio::time::Instant`.

Three details matter more than the headline, and each was checked
rather than assumed:

- **`heat.rs`'s own tests never read a clock.** They take one
  `Instant::now()` and then do arithmetic on it -- `last + FRAME`,
  `last + HOT_MAX_GAP` -- so they are independent of which clock
  is in force, and they keep working whatever happens above them.
  The master plan's fear for "the pausable-time tests" was aimed
  at tests that do not exist in that form.
- **`DID_PAUSE_CLOCK` is process-global.** Sixteen unit tests in
  the library binary use `#[tokio::test(start_paused = true)]`, so
  once any of them has run, every later `Instant::now()` in that
  binary takes the `with_clock` path. The fallback is therefore
  live in the test binary, not a theoretical branch, which is
  precisely why the hazard below is worth a definition-of-done
  item.
- **One path does panic**, and it is not reachable in normal
  operation: `with_clock` panics when `Handle::try_current()` fails
  for a reason other than missing context, which is a thread whose
  thread-locals have already been destroyed. A stamp taken while a
  damage thread is being torn down could hit it. Both backends stamp
  from threads that are live and serving, so this is recorded as a
  known edge rather than guarded against.

The hazard is confined to tests, and it is a quiet one: a test
that pauses time and then drives damage from a real thread gets
wall-clock stamps mixed with paused-clock stamps, and would pass
while proving nothing. So the new tests inject stamps instead of
spawning a thread, and the stamping site carries a comment saying
why. That is a definition-of-done item rather than a hope.

### 4. A change inherits the tile's most recent encoder verdict

This is the decision a reviewer is most likely to argue with, and
the one the phase would silently fail without.

`MIN_PHOTOGRAPHIC_PERCENT` compares a tile's photographic changes
against its total recent changes. Once changes arrive at 30 Hz but
encoder verdicts only at 4 Hz, counting unverdicted changes as
non-photographic collapses the share to roughly one in eight, and
*nothing* streams -- the precise opposite of what the phase is
for. The gate would silently become unreachable, which is the same
shape of mistake as phase 1's incomplete wait counter.

So each platform-rate change takes the tile's last known verdict,
and a tile with no verdict yet counts as not photographic. That
direction is chosen because a tile that has never been sent cannot
have earned a JPEG, so the conservative reading can only delay a
stream until the first send -- it can never invent one.

Two alternatives, both rejected. Computing the share only over
verdict-bearing changes preserves today's arithmetic exactly, but
needs a second counter per tile and makes the threshold mean
something different from what its name says. A single sticky
per-tile photographic flag is simpler still and is wrong: it
discards the "20% of recent changes" semantics, which is exactly
what stops a scrolling terminal or a build log from streaming
(`heat.rs:25-26`).

### 5. The drain stays on the send path, and that is sufficient

The display loop drains the subscription's stamped changes and
feeds them to the heat map before `detect()` runs. No new task,
no new wakeup.

This looks wrong at first and is not: the rate at which stamps are
*drained* does not enter the arithmetic, only the stamps
themselves. A frame held four seconds by phase 2's byte budget
drains four seconds of stamps at once, 33 ms apart, and the gap
rule at `heat.rs:181` sees no gap over 200 ms. So a slow link now
helps rather than hinders -- the longer andris is held back, the
denser the evidence that a stream is warranted. Each entry must be
recorded with its own stamp and in order; a batch recorded under
one `now` would reproduce today's bug exactly.

### 6. `record` keeps its signature; a second entry point is added

`HeatMap::record(now, changed, photographic)` stays as it is, with
its single caller in `detect()`, because the encoder genuinely has
both regions at send time and because roughly 220 lines of heat
tests (`heat.rs:334-555`) call it. The new path is its own method
taking one stamped region of changed tiles and applying decision
4's inheritance.

### 7. The queue is per subscription, capped, and oldest-first

Heat is per display subscription, while damage fans out to every
subscription through the hub, so the stamped changes sit beside
`Pending` (`damage.rs:478`) and drain with `take()`
(`damage.rs:529`), under the lock that is already there.

A subscription that stops draining must not grow without bound, so
the queue is capped and drops its oldest entry on overflow, which
is what `heat.rs:191` already does at `MAX_TILE_CHANGES`. Dropping
the oldest is right rather than merely convenient: the newest
stamps are the ones that decide whether a stream should start now.

### 8. `MAX_TILE_CHANGES` is re-denominated, not re-sized

`heat.rs:78-79` computes it as `HOT_WINDOW / MIN_FRAME_INTERVAL_MS
+ HOT_FRAMES`, which is 120, and its doc derives that from the
shortest frame interval. Once changes arrive at the platform's
rate that derivation is a lie, and at a 60 Hz change rate two
seconds is exactly 120 entries.

The number does not need to change: the cap only bounds memory,
`heat.rs:191` drops the oldest rather than refusing the new, and
hotness needs 20, so the cap can never stop a stream. What changes
is the denominator it is derived from and the doc that explains
it, so that the next reader is not misled about what bounds it.

### 9. #155's acceptance test is written first, and must fail first

Phase 2 needed a measurement gate because its benefit was a
guess. Phase 3 does not: #155 states a falsifiable target, and the
test for it can be written before the code. It is step 3a, it must
fail for the stated reason before anything else lands, and the
step reports the failure text.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 3a | high | opus | none | Write #155's acceptance test and leave it failing. Changes arrive at 30 Hz while frames are sent at 4 Hz, and a stream starts. Drive it with paused tokio time, injecting stamps directly rather than spawning a thread -- read decision 3 for why a thread would make the test pass while proving nothing. The harness is `andris/tests/support/display.rs` and `andris/tests/stream.rs`; `heat.rs:334-555` shows the pausable-time style. Report the failure text verbatim: it must fail because the tile's history clears on the 250 ms gap (`heat.rs:181`), not because the test is miswired. Leave everything uncommitted. |
| 3b | high | opus | none | Add the shared mechanism to `andris/src/platform/damage.rs` (1296 lines, 204 under the ratchet). A per-subscription queue of stamped changed-tile regions beside `Pending` (`:478`), drained by a sibling of `take()` (`:529`), under the existing lock. `DamageHub::damage` (`:652`) keeps its signature and its meaning, and additionally stamps and records what it is given, so every backend counts change with no wiring of its own; add beside it the method qemu uses to supply damaged and changed separately. Read decision 2, including why recording is the default rather than opt-in. Cap the queue and drop the oldest on overflow, per decision 7. Stamp with `tokio::time::Instant::now()` and comment at that site why it is safe off-runtime, per decision 3. Unit tests in the file's own test module. |
| 3c | high | opus | none | Give `HeatMap` its platform-rate entry point in `andris/src/server/updates/heat.rs`. `record` (`:170`) keeps its signature and its caller, per decision 6. The new method takes one stamp and one changed region and applies decision 4: each tile's change inherits that tile's most recent `Change.photographic`, and a tile with no history counts as not photographic. Do not change `MIN_PHOTOGRAPHIC_PERCENT`, `HOT_FRAMES`, `HOT_WINDOW` or `HOT_MAX_GAP`. Re-denominate `MAX_TILE_CHANGES` (`:78-79`) and rewrite its doc per decision 8, keeping the value at 120. The module doc (`:8-11`) says heat "records each frame it sends" and is now wrong: rewrite it rather than appending. Tests for the inheritance rule, including a tile that has never been sent. |
| 3d | high | opus | none | Make qemu diff. In `andris/src/platform/qemu/framebuffer.rs`, `copy` (`:230`) converts pixel format row by row into `self.data`; have it also report which tiles actually changed, comparing the converted bytes against what they overwrite. A reusable scratch buffer on the `Framebuffer` is acceptable; a second pass over the whole rectangle is not. `update_from_patch` (`:213`) keeps returning the clipped rectangle for capture, unchanged. Wire the changed tiles through `Shared::update` (`platform/qemu/listener.rs:383-403`), whose damage call is at `:399-402`, to 3b's method that takes damaged and changed separately. qemu's other call site, the full-screen damage on resize at `listener.rs:376`, keeps plain `damage`: a resize really did change every pixel, and there is nothing to diff it against. Correctness matters more than elegance here: a diff that misses a change loses a stream, and one that invents a change invents a stream. Test with an update whose pixels are identical to the screen's, which must report no change. |
| 3e | medium | sonnet | none | Confirm X11 needs no wiring, and say why where a reader will look. Under decision 2 `report` (`andris/src/platform/x11/damage.rs:101-105`) already records change by calling `hub.damage(&batch.damaged)` at `:104`, so this step changes no behaviour: verify that by test rather than by reading, since the whole point of recording by default is that it is easy to believe without checking. Leave a comment at that call site saying X11 counts damage undiffed and why -- a reader who has seen qemu's diff will wonder. The thread is not tokio's, which decision 3 explains is safe. Do not touch `platform/x11/capture.rs`. Extend the existing test around `damage.rs:266-274`. |
| 3f | high | opus | none | Drain and make 3a pass. In `andris/src/server/display.rs` (1362 lines, 138 under the ratchet), drain the subscription's stamped changes and feed each to 3c's entry point, with its own stamp and in order, before `detect()` runs at `:999`. Read decision 5: one batch recorded under a single `now` reproduces the bug this phase exists to fix, so the per-entry stamping is the point. Do not change `frame()`'s photographic region (`:805-809`) or the send gate (`:300-310`). 3a must now pass; report its output. Then run the whole suite and report any test whose expectations the new change rate alters, with your judgement on whether each is a real regression or a test that encoded the old behaviour. |
| 3h | medium | sonnet | none | Run one cell on kerbside's shaped-link rig and record what it shows. The cell is 150 ms / 2 Mbit busy, whose before-figure is `streams_created` 0 (`docs/performance/flow-control-baseline.md:650`). The runbook is a section of that same file -- there is no separate runbook page. Mirror phase 2's step 2a invocation, which was `PROFILES='150:2' ACTIVITIES='busy:30:3' CONFIGS='relay:0:0'` with two repeats, and record the andris, kerbside and qemu versions as that step did. Report `streams_created` before and after, and the keypress latencies beside it so a reader can see whether the stream helped or merely started. Append the cell to `docs/performance/flow-control-baseline.md` in the style of its existing sections. Do not change code. |
| 3g | medium | sonnet | none | Verify and prepare the landing. `pre-commit run --all-files`, `make lint`, `make test`, `make test FEATURES=qemu` -- both, since the qemu platform is behind a cargo feature the plain run does not enable -- and the `mutation-check` helper over 3c's inheritance rule and 3d's diff -- break each and prove a test fails. Document the behaviour change in `docs/` where a user would look for it: streams can now start on a link too slow to have started one before, and the two backends count change differently. Do not add plan phase or decision citations to code or docs. Draft the PR body, noting that #155 is closed by it. Do not file anything or open anything. |

Steps run in sequence: all of them write to one worktree, and 3f
depends on 3b, 3c and 3d being in it.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| The photographic share collapses and the gate becomes unreachable, silently | Decision 4, and 3c tests the inheritance rule directly. 3a fails until the whole path works, so a collapsed share cannot pass as success. |
| qemu's diff is wrong and streams stop being detected at all | 3d tests an identical update reporting no change; 3g mutation-tests the diff. Decision 2 keeps the diff off the path that decides what is captured, so the worst case is mis-counted heat rather than stale pixels. |
| X11 starts streams over static content that something repaints | Accepted and recorded in decision 1. Bounded by `MIN_PHOTOGRAPHIC_PERCENT` and by a stream ending when heat decays. If it bites, the fix is the diff qemu has, and it would need a held screen copy. |
| A test pauses tokio time and stamps from a real thread, passing while proving nothing | Decision 3. 3a injects stamps; the stamping site carries the comment; the definition of done checks it. |
| Streams now start where they never did, and something downstream was relying on that | 3f reports every test whose expectations move, with a judgement per test rather than a blanket update. The management session decides each. |
| `display.rs` or `damage.rs` crosses the 1500-line ratchet | Happened, at step 3b: `damage.rs` reached 1499 and review trimmed it to 1491. No later step may add to it, and `display.rs` has 138 lines for step 3f. `channel.rs` is out of scope at 1477. If a step cannot fit, it says so rather than inventing a split. |

## Definition of done

- [x] #155's acceptance test exists and passes: changes at 30 Hz
      with frames at 4 Hz start a stream.
- [x] That test failed before the implementation, and the failure
      text is recorded in the execution notes.
- [x] A cell from phase 1 in which a stream now starts and did not
      before. The before-figure is `streams_created` 0 on the
      150 ms / 2 Mbit busy cell
      (`docs/performance/flow-control-baseline.md:650`).
- [x] `grep -n 'MIN_PHOTOGRAPHIC_PERCENT\|HOT_FRAMES\|HOT_WINDOW\|HOT_MAX_GAP' andris/src/server/updates/heat.rs`
      shows all four values unchanged from develop.
- [x] `git diff develop...HEAD -- andris/src/server/channel.rs`
      is empty.
- [x] `git diff develop...HEAD -- andris/src/server/updates/lossy.rs`
      is empty.
- [x] `DamageHub::damage`'s signature is unchanged from develop.
- [x] Every backend records change without wiring of its own: the
      synthetic platform is not named in the diff of
      `andris/src/platform/synthetic/`, and the acceptance test
      passes on it regardless.
- [x] An update whose pixels match the screen's reports no change
      on qemu, proved by a test.
- [x] A tile with no encoder verdict counts as not photographic,
      proved by a test.
- [x] No new test both pauses tokio time and takes a stamp on a
      thread that is not tokio's; the stamping site in
      `platform/damage.rs` says why that would be wrong.
- [x] `heat.rs`'s module doc no longer says heat records each frame
      it sends.
- [x] `choose_encoding`'s location and signature are stated
      correctly wherever the plan files state them.
- [x] Every file touched is under the ratchet's 1500 lines, by
      `python3 tools/source-size-ratchet.py` or the pre-commit
      hook.
- [x] `pre-commit run --all-files`, `make lint`, `make test` and
      `make test FEATURES=qemu` all pass. Both test runs are
      needed: the qemu platform is behind a cargo feature that
      `make test` does not enable, and CI runs each of them.
- [x] Mutation testing kills a mutant of the inheritance rule and
      a mutant of qemu's diff, with the helper's output recorded.
- [x] #155 is closed by the pull request that lands this.

## Execution notes

Written as the phase runs: steps taken out of order, decisions
that changed, the date with its timezone, and CI results.

- 2026-12-14 AEDT: phase planned. Mikal chose both backends over
  qemu alone (decision 1).
- 2026-12-14 AEDT: back brief answered. Mikal asked for the
  implementation to run now rather than waiting for the release,
  which answers the back brief's second point; he confirmed the
  rig run and asked for the branch to be pushed and the pull
  request opened when the work is done.
- 2026-12-14 AEDT: the plan as first written had a definition-of-
  done item -- a phase 1 cell where a stream now starts -- that no
  step performed. Added as step 3h, after 3f, on Mikal's go-ahead.
- 2026-12-14 AEDT: step 3d found that `make test` compiles none of
  the qemu platform, which is behind a cargo feature. The runs that
  verified steps 3a to 3c were therefore narrower than they looked,
  though none of those steps touched qemu code. CI runs both `make
  build test` and `make test FEATURES=qemu`, so both are now in the
  definition of done and in step 3g's brief. `make lint` was never
  affected: it already runs clippy with `--features qemu`.
- 2026-12-14 AEDT: step 3b landed the shared mechanism at 1499
  lines of `platform/damage.rs`, one line under the ratchet. Review
  tightened the comments that carried derivations rather than traps,
  which brought it to 1491. Nine lines is not headroom: no later
  step in this phase may add to that file, and the next change to
  it needs the split recorded in the master plan's Future work.
- 2026-12-14 AEDT: step 3a found that the plan could not have
  worked as written. The acceptance test necessarily runs on the
  synthetic platform, which no step wired, so step 3f could never
  have made it pass. Decision 2 amended: recording is the default
  inside `DamageHub::damage` and qemu overrides it, rather than
  each backend opting in. That shrinks step 3e to a verification
  and removes a trap a fourth backend would have fallen into.
- 2026-12-14 AEDT: decision 3 overclaimed that a stamp taken off a
  tokio runtime "cannot panic". Reading `with_clock` shows one
  panic path, on a thread whose thread-locals have been destroyed.
  Corrected at source before any step ran, together with two
  details that sharpen the decision rather than change it: heat's
  own tests do instant arithmetic instead of reading a clock, and
  `DID_PAUSE_CLOCK` is process-global, so the fallback path is
  live in the library test binary.

- 2026-12-14 AEDT: step 3a's acceptance test failed as the plan
  required, but a red commit would break the repository's rule that
  every commit builds and passes. It was committed `#[ignore]`d,
  with the failure recorded verbatim, and step 3f removed the
  marker. The failure was: `no stream after 180 changes over
  6.157873814s, which sent 24 frames of draws, a mean 256.578075ms
  apart` -- twenty-four frames for a hundred and eighty changes,
  each gap over the 200 ms that clears a tile's run.
- 2026-12-14 AEDT: step 3c's first attempt read a tile's inherited
  verdict before pruning, so a verdict survived the gap that should
  have cleared it. Sent back: a video, then a pause, then a
  terminal scrolling in the same tiles would have inherited
  `photographic` for enough of the run to pass the 20% gate and
  stream a scrolling terminal, which is the case that threshold
  exists to prevent. Resolved inside `push`, and pinned by a test.
- 2026-12-14 AEDT: a verification harness used here piped `make
  test` into `tail`, so under `set -e` the shell reported `tail`'s
  status and a failing suite would have been committed as passing.
  Every run after it used `set -euo pipefail` and kept full logs.
  The figures that run reported were re-taken, not trusted.
- 2026-12-14 AEDT: step 3e's brief claimed `listener.rs:376` was
  qemu's resize path. It is not, and the agent corrected it:
  `Shared::replace` sends a true resize to `hub.resize` exactly as
  X11 does. Reviewing that correction found a real gap the plan had
  missed -- a same-size scanout reached the hub undiffed, so a
  guest on the non-shared-memory path would have had every tile
  counted as changing at the scanout rate. Fixed in `39b565c`.
- 2026-12-14 AEDT: draining the platform's changes revealed that a
  change andris also sent was counted twice, once by the platform
  and once by the encoder's `record`, halving the effective
  threshold on links that were already keeping up. Decision 6 had
  kept `record` pushing a change without considering that the
  platform would now push one too. Fixed in `0e0f873`: a change
  carries whether it has a verdict yet, and a frame settles the
  verdict on the tile's most recent open change instead of adding
  one. The freshness bound on that settling was not reasoned into
  existence -- the unbounded rule failed
  `platform_changes_obey_the_gap_and_the_window`.
- 2026-12-14 AEDT: mutation checks, by `~/bin/mutation-check` on
  copies of the tree, never in place. Four mutants, each killed:
  the inherited verdict forced to `false` (4 tests); the freshness
  bound on settling a verdict removed (1 test, exactly
  `platform_changes_obey_the_gap_and_the_window`); qemu's pixel
  comparison forced to "changed" (6 tests); `take_tiles`'s reset of
  its marks removed (2 tests). The two qemu mutants need `make test
  FEATURES=qemu`; under the plain target they are never compiled
  and read as survivors.
- 2026-12-14 AEDT: step 3h ran the 150 ms / 2 Mbit busy cell at
  `5b56837`, two repeats. A stream started in both, where phase 1
  measured none, and keypress-to-draw fell from a median of 6157 ms
  to 191 ms over 80 samples. The run cannot separate this phase
  from phase 2's byte budget: the binary carries both and every
  earlier figure for the cell predates the budget. Figures, limits
  and the invocation are in `docs/performance/flow-control-
  baseline.md`.

- 2026-12-14 AEDT: pushed and opened as
  https://github.com/shakenfist/andris/pull/174, whose body carries
  `Fixes #155`. The branch's head at open was `3a94ff0`, confirmed
  against the pull request's own `headRefOid`.

## Back brief

Before any step runs, the implementing session should back brief
on its understanding of this plan, and get answers to:

1. **Both backends, confirmed.** Decision 1 ships a pixel diff on
   qemu and none on X11, so the two count change differently.
   That asymmetry is deliberate and documented; confirm it is
   still wanted before 3e.
2. **Does phase 3 land before the andris release?** Mikal has said
   he is focused on getting a release out and does not want more
   dragged into current implementation scope. This phase changes
   the capture path on both backends, which is not a small blast
   radius. The plan assumes it waits.
3. **The one-cell rig run.** The definition of done needs a cell
   from phase 1 re-run to show a stream starting where none did.
   That is a shaped-link run on kerbside's rig and needs a
   go-ahead, as phase 2's did.
4. **Whether this session may push and open the pull request.**
