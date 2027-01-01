# PR 999 follow-up: accumulated relative mouse motion

## Situation

PR [#999](https://github.com/shakenfist/ryll/pull/999) stopped
relative mouse motion being dropped when the `MOUSE_MOTION_ACK`
window is full. Deltas now accumulate in an
`unsent_motion: (i32, i32)` field and are flushed when an ack
arrives or with the next button press or release.

The contributor revised the branch after the review and
before it merged. Three documentation items this plan raised
were fixed on their branch and are marked below. One of them
ran the other way: this plan recorded ryll's claim that
spice-server "acknowledges only the pointer messages it
consumes", and the contributor corrected it. They were right,
and it is confirmed -- `inputs-channel.cpp` calls
`on_mouse_motion()` for both `MOUSE_MOTION` and
`MOUSE_POSITION` unconditionally, before the mouse-mode check,
which only gates whether the movement reaches the guest.

Wave 0 was clean, Wave 1 found no blocking security issue, and
the design was checked against `channel-inputs.c`: upstream
accumulates `c->dx += dx` unconditionally into a fixed `int`
pair, flushes when the window has room, flushes on ack, and
flushes before press and release. The PR reproduces that, and
its `saturating_add` is strictly safer than upstream's `+=`
on `int`, where signed overflow is undefined behaviour.

The resource-exhaustion answer is clean for a structural
reason worth recording: `unsent_motion` is 8 bytes of fixed
state, not a queue, so pending motion cannot grow in memory
however long the link stalls, and every flush is driven by an
inbound ack or a user event, never a timer, so the client
cannot spin. Backpressure is the pre-existing mechanism and
is untouched.

**The deliberate divergence from spice-gtk is right, and more
strongly than the commit message argues.** Upstream assigns
`c->bs` to the new button state *before* `send_motion()` on
both press and release, and stamps a motion's `buttons_state`
at flush time, so it delivers pre-click motion as
motion-with-the-button-down and post-drag motion as
motion-with-the-button-up. The PR sends motion first, with
the old mask. What the commit message does not say is that
this matters more in ryll than in spice-gtk:
`pointer.rs:102-105` makes `PointerTranslator::button()` emit
a catch-up `MouseMotion` immediately before every press and
release in server mode, so upstream's ordering would produce
a spurious drag on *every* click in server mode, not only
when the window was full. Adopting upstream's order would be
a regression. The new test pins this by asserting
`buttons_state == before` for both press and release.

## Must fix

None.

## Should fix

These are comment and documentation accuracy items that this
PR made wrong, so they are the contributor's, and they are
cheap. The first is the one worth asking for.

- **RESOLVED on the contributor's branch. The `MouseUp`
  comment at `inputs.rs:874-879` now contradicts the line
  below it.** It reads "Clear button state first, then send
  position with cleared state before the release -- matches
  spice-gtk ordering", and the PR inserts
  `send_unsent_motion().await?` immediately above
  `self.button_state &= !button`. So "clear first" is now
  false, deliberately, and the comment cites the upstream
  ordering as justification for an ordering the code no
  longer follows. The `MouseUp` arm gets no explanation of
  the divergence at all -- the reasoning lives only in the
  `MouseDown` arm 45 lines earlier. A reader arriving at
  `MouseUp` sees a rationale that argues against the line
  above it. Rewrite in place, merged with the new "here and
  on release" note, and re-anchor by symbol
  (`spice_inputs_channel_button_release`, `mouse_motion`)
  rather than by line number -- the cited
  `channel-inputs.c:502`, `:509-510` and `:438-439` are
  435-436, 505 and 506-507 in our reference checkout, and
  the drift is not a uniform offset, so it is probably a
  different spice-gtk version.
- **RESOLVED on the contributor's branch.
  `docs/web-frontend.md` ~427 still says "drops
  everything"**, in the very section the PR edits: "a client
  sending the form the server did not negotiate fills the
  window once and drops everything after it". In server mode
  motion is now held back, not dropped.
- **RESOLVED on the contributor's branch.
  `docs/web-frontend.md` ~419's new text says "ryll holds
  back every move", which is wrong for client mode**, where
  positions are still dropped. It should distinguish the two
  modes.
- **Three code comments the PR did not update.**
  `MotionWedgeDetector`'s doc (~line 43) still says it "drops
  every move for the rest of the session, silently";
  `MotionRoundTrip`'s doc and `MAX_ROUND_TRIPS_PENDING` name
  only the position sent with each press or release as
  counted but ungated, where flushed motion is now a second
  such message.
- **`docs/spice-protocol.md` claims parity for exactly the
  ordering that differs.** "or before a button event, as
  spice-gtk does" should state both divergences: that ryll
  sends on an ack only if the window then has room, and that
  at a button event it sends motion *before* changing the
  button state.
- **One operator-visible consequence is worth a sentence** in
  the same section: in server mode, motion made while the
  window was full is no longer lost, so after a stall the
  guest pointer can jump the accumulated distance when the
  server resumes, or at the next click. In a support case
  that shows up as a click moving the pointer before
  pressing.

## Should consider

- **The mouse-mode reset is keyed on the wrong signal.**
  Switching *to* client mode is handled -- the reset sits at
  the top of the `MouseMove` arm, before the throttle check,
  and `MouseMove` is only produced in client mode -- but it
  is attached to a *MouseMove event*, not to the mode change.
  `InputsChannel` never learns the mode; it is not given
  `SessionState::mouse_mode`'s `watch`, which each frontend
  reads for itself. So: window full in server mode, mode
  switches to client, the user clicks without moving first,
  and `MouseDown`'s flush puts a `MOUSE_MOTION` on the wire
  while the server is in client mode -- which is the "client
  is sending the wrong kind" case `snapshots.rs:583-587`
  exists to diagnose. Narrow and self-correcting on the next
  move. The clean fix is to hand the channel the `mouse_mode`
  receiver and reset on change; the cheap one is to flush
  only when the last pointer event was relative.
- **Reconnect is fine, and better than upstream.**
  `InputsChannel::new` runs per connection attempt with
  `unsent_motion: (0, 0)`, where
  `spice_inputs_channel_reset` zeroes `motion_count` but
  leaves `c->dx`/`c->dy`. Recorded so nobody "fixes" it.
- **`record_motion`'s `x: dx as u32`** makes a negative delta
  read as e.g. 4294967254 in a bug-report snapshot.
  Pre-existing -- the deleted code had the same cast -- and
  display-only, since nothing computes from `recent_motion`.
  What this PR does is entrench it: its own test helper has
  to undo the cast with `e.x as i32`, which is the clearest
  argument yet that the field should be `i32`, or that the
  record should carry a separate signed delta pair.
- **`shakenfist-spice-rdp/src/input.rs:325-337` passes a
  client's relative delta through unvalidated in server
  mode**, bounded only by RDP's own int16, where the web and
  egui frontends derive the delta from consecutive
  surface-clamped positions and are implicitly bounded.
  Pre-existing and out of this PR's scope, but this PR is why
  it is worth filing: before, N oversized deltas arriving on
  a full window were dropped; now they add up, capped at
  `i32::MAX`, and are guaranteed delivery at the next ack or
  click. Still only a pointer teleport in the guest. **File
  against the RDP crate.**
- **The pre-existing batch coalescer** at `inputs.rs` ~461
  still uses unchecked `total_dx += dx` before reaching the
  new saturating code, which would panic in a debug build and
  has no test.
- **`unsent_motion` is not in `InputsSnapshot`**, so a bug
  report cannot show motion still waiting. A half-line on
  `snapshots.rs:429` would also help a reader understand that
  a server-mode `recent_motion` entry can now be a sum of
  many host moves, stamped at send time rather than when the
  user moved.
- **One unreflowed doc line** ("back, and complain once per
  wedge if the throttle looks wedged rather than merely")
  runs ~90 columns where the file wraps near 70. It does not
  fail `cargo fmt --check` -- there is no `rustfmt.toml`, so
  `wrap_comments` is off.
- **`inputs.rs` has four lines of ratchet headroom left.**
  Measured once merged, not estimated:
  `tools/source-size-baseline:32` holds 3318 and the file is
  3479 against a 5% allowance of 3483. The next change to it
  needs the baseline entry raised by hand with a reason --
  which includes the comment rewrite above, so do them
  together and check. Note the ratchet did not run on this PR
  and will not run in the merge queue: ci.yml's job is
  excluded on `merge_group` and skipped for pull requests from
  forks, so the first failure lands on the next internal pull
  request. #1006 raises the `display.rs` entry for the same
  reason but deliberately leaves this one alone, since the
  tool asks for an edit only once the ceiling is crossed.

A correction to the Wave 1 record, so the merge write-up does
not repeat it: the PR **does** re-check the window on ack
(`if self.motion_count < MOTION_ACK_BUNCH * 2`), where
upstream's `inputs_handle_ack` sends unconditionally. It was
first reported as matching upstream here. It is a divergence,
the PR's own comment is honest about it, and the consequence
is bounded and tested -- motion held behind a click burst
waits one extra ack.

## Test coverage gaps

Coverage of the new behaviour is good: four of the five new
tests would fail on the pre-fix code, and the three that
prove the fix pin accumulation, the ack-driven flush with its
`<=` boundary, and the flush-before-button ordering including
the wire bytes and the pre-change `buttons_state`. The
mouse-mode reset is tested. No new public function or channel
handler ships.

- **The new test can hang rather than fail, and ~23 existing
  tests share the exposure.** `read_sent` is a bare
  `read_exact` on a live loopback socket
  (`test_support.rs:76-83`); the channel stays alive holding
  the write end, so no EOF arrives and a short send blocks
  instead of failing. It does *not* hang on the pre-fix code
  -- there the first read's `assert_eq!` fails at once -- but
  it does hang on plausible regressions: a lower
  `MOTION_ACK_BUNCH` or an off-by-one in the window check
  blocks the first `read_sent(motion_len * 8)`, and a gated
  or removed click position lets the 17-byte read eat into
  the button message so the 9-byte read blocks. In CI this
  burns a runner to the 60- or 120-minute `timeout-minutes`
  with no assertion message; locally `make test` has no
  bound. **Fix it in the helper, with a
  `tokio::time::timeout`, so every caller benefits** -- about
  31 tests reach `read_sent`, of which roughly 23 are
  unbounded, and `read_mux_close` already carries a comment
  naming this exact trap. One caveat to verify after the
  change: `an_idle_channel_sends_only_its_opening_key_modifiers`
  is `start_paused = true`, and tokio's paused clock can
  auto-advance while real socket IO is pending, so run that
  one repeatedly.
- **A mode change with no following `MouseMove` is
  untested**, which is the coverage half of the correctness
  item above.
- **No functional or end-to-end test** drives `MouseMotion`,
  so nothing outside the unit tests would have failed before
  this change. `make test-qemu` is unlikely to exercise a
  full ack window in server mouse mode; a manual check over a
  slowed link is the real proof.
- The send-error path in `send_unsent_motion` is uncovered
  (happy path only). The pending motion is taken before the
  send, so an error loses it -- moot, since the error ends
  the channel.
- The new `saturating_add` has no extreme-value test.
- Run-loop ordering -- batch coalescing of motions followed
  by a button in `run()` -- is untested; the new tests call
  `handle_input_event` directly.
- The tests hardcode values assuming `MOTION_ACK_BUNCH == 4`.
  Only the `* 8` turns a constant change into a hang.

## Administration

### Tracking

- Original PR: https://github.com/shakenfist/ryll/pull/999
- Contributor: geiman (Matt Geiman)
- Reviewed under `MERGE-TEMPLATE.md` on 2026-12-31, teachy
  level **light**, range
  `b160e38faffd..e5c60935ca82`.

### Context

- This is the only PR in the #995-#999 batch that does not
  touch the image-decode path, so it is independent of the
  other four except for the shared
  `docs/spice-protocol.md` conflict.
- The `read_sent` fix is worth doing on its own account
  rather than as part of this follow-up, since it protects
  every channel test in the renderer.
