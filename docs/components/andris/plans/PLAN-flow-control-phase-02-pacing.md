# Phase 2: Pace on bytes, not messages

Make andris's display channel decide whether to capture, encode
and send from what the link has yet to absorb, rather than from a
count of messages that charges the same for a 200-byte cursor
update and a 300 KiB lossless draw. Phase 1 measured the
disparity; this phase removes it, and closes #156.

Master plan:
[PLAN-flow-control.md](/components/andris/plans/PLAN-flow-control/), phase 2 of five.

**Planning effort: high.** The master plan assigns high effort to
phases that turn on SPICE protocol semantics, concurrency or flow
control. This one turns on all three, and it changes `SET_ACK`
behaviour for every client already in the field.

## Scope

In scope:

- **A re-measurement that settles phase 1's two open figures**,
  on one fast cell and one slow one, with the complete wait
  counter. Decision 1 pre-commits what the figures have to show
  before anything is built.
- **A byte budget the display loop consults before it captures**,
  denominated in bytes andris has sent and the client has not yet
  acknowledged. See decisions 2 to 6.
- **A smaller `SET_ACK` window on the display channel**, which is
  what gives the budget usable resolution. This reverses the
  master plan's open question 9, which had the window out of
  scope; decision 5 says why, and the master plan has been
  corrected at source.
- **A ceiling on unacknowledged messages that no longer moves
  with the window**, so that shrinking the window does not tighten
  pacing as a side effect. Decision 7.
- **A flag**, so phase 4 can measure old against new on a rig
  run of its own. Decision 9.
- **The two interactions the master plan asks be settled
  explicitly**: `lossy.rs`'s postponement of repairs, and
  `stream.rs`'s server-drop signal. Decision 10.

Out of scope, explicitly:

- **#155, stream heat from the platform.** Phase 3. This phase
  changes *when* a frame is suppressed, which changes when heat is
  not recorded; it does not change where heat comes from.
- **The full eight-cell matrix.** Phase 4 re-runs it. This phase
  runs two cells, and only to settle decision 1's gate.
- **The cursor channel.** It keeps `ACK_WINDOW = 20` and gains no
  budget. Its messages are small, so the message-counted window
  is the case it serves least badly -- the master plan's open
  question 7, stated rather than left implicit.
- **RTT-awareness or a rate estimate.** Open question 4 defers it;
  decision 8 keeps the budget fixed, and phase 4 decides whether
  the numbers ask for more.
- **`TCP_NOTSENT_LOWAT` on the display channel.** Decision 3
  rejects it on topology grounds, not on effort.
- **Revisiting `ACK_WINDOW` on any channel but display**, and
  revisiting what window andris would ask for if it knew the
  link's rate. Both are noted in the master plan's Future work.

## What the survey found

A read-only survey ran against `develop` at 22c9f8d before this
plan was written. The headline is unusual and worth stating
plainly: **the phase 2 section's substance holds.** It was
corrected after phase 1 executed, at commit 381f50a, so the
staleness this step normally finds had already been dealt with.
Every figure it quotes checks out against
[the baseline](/components/andris/performance/flow-control-baseline/) --
the 0%-at-threshold finding, the half-the-allowed-message-rate
finding, the 1.3% of session at 150 ms / 2 Mbit busy against a
p50 of 6.1 s, the 2.6 KiB and 155.9 KiB means and the sixty-fold
ratio, and the ack lag being one window of andris's own messages
draining at the link rate in six of eight cells.

Four things the survey found that this plan had to absorb:

1. **The master plan's one non-negotiable constraint is already
   violated by today's code.** The section says "the loop has to
   *ask* whether there is room, not discover it by blocking inside
   a write". The loop does ask, once, at `display.rs:231-233`. But
   `Display::send` and `Display::send_msg`
   (`display.rs:505-515`) each call `conn.wait_for_room().await`
   before *every* draw, so a frame that began with room and ran
   out of it between its own draws blocks mid-frame -- which is
   exactly what phase 1's "lower bound" caveat was about, and
   exactly where a link carrying 150 KiB messages does its
   blocking. The constraint is therefore a change this phase has
   to make, not a property it has to preserve. Decision 6 is built
   on this. **Corrected at source** in the master plan.

2. **`bytes_sent` is already counted one line from the decision
   that wants it.** `channel.rs:344-346` records
   `message.len()` per message into `stats.rs:252-256`, read only
   by the session summary and `total_bytes()`. Nothing in pacing
   reads it. The master plan said this; what it got wrong was the
   line (`:337-339`), now **corrected at source**.

3. **Nothing of this phase's core was pre-empted.** No byte
   budget, no `TCP_NOTSENT_LOWAT` on display, no ask-before-encode
   gate exists anywhere. `TCP_NOTSENT_LOWAT` exists only on the
   playback channel (`playback.rs:200-220`, `limit_unsent`), and
   its own doc comment states the limit the master plan quotes.

4. **A dangling doc comment.** `stats.rs:738` says the omitted
   per-channel byte counters are carried "by the Prometheus
   metrics". There is no Prometheus code and no `/metrics`
   endpoint anywhere in `andris/src`. It does not affect this
   phase -- the budget reads its bytes from the ack window, not
   from the counters -- but it will mislead the next reader of
   `stats.rs`. Filed rather than fixed here; see risk 5.

Stale line references the survey found and this plan has
**corrected at source** in `PLAN-flow-control.md`: `:67`
(`wait_for_room`, now `channel.rs:625-646`), `:80` (`bytes_sent`,
now `:344-346`), `:393` (`WRITE_TIMEOUT`, now `:334-340`), `:427`
(`MIN_PHOTOGRAPHIC_PERCENT`, now `heat.rs:66`). The `index.md`
row's "done, not yet merged" and its unqualified "0% of the time"
are corrected in the same commit as phase 1's close-out.

Two claims the survey could not verify, both carried forward
rather than relied on: kerbside's
`PROXY_CLIENT_NOTSENT_LOWAT_BYTES` was not found in the kerbside
checkout's `rust/` tree, and the spike's "four of fourteen cells"
could not be confirmed beyond the conditional no-go at
`dbus-display-spike.md:48`. Neither bears on a decision below.

## Decisions

### 1. Re-measure first, against a threshold pre-committed here

The master plan is explicit that phase 1's two headline figures
are not conclusive -- the proxy's 0% is a lower bound, and
andris's own counter was incomplete when the matrix ran -- and
that this phase must not take "there are no stalls" as settled.
So step 2a re-measures, and step 2b is a gate rather than a
formality.

**The threshold, committed before the number is known:** build
the budget if, in the slow cell (150 ms / 2 Mbit busy), andris's
own complete counter shows *either*

- window waits totalling **more than 10% of wall-clock session
  time**, or
- a **mean wait per episode above 33 ms**, one frame interval at
  `DEFAULT_FRAME_INTERVAL_MS` (`config.rs:35`).

Below both, the ack window is not what makes the 6.1 s p50, and
the phase stops at step 2b: it records that finding in the
baseline doc, says so in the master plan, and the effort moves to
phase 3. The first limb catches a mechanism that is expensive in
aggregate; the second catches one that is rare but long enough to
be felt per keypress. Phase 1's incomplete counter read 1.3% and
120 ms per episode (4783 ms over 40 waits), so the second limb is
already met on the old figures and the gate will most likely open -- which is the point
of writing it down now rather than after the run.

### 2. The budget counts bytes the client has not acknowledged

Not bytes the kernel has not sent, and not bytes handed to
rustls. **This is the decision a reviewer is most likely to
disagree with, so here is the reasoning in full.**

The obvious instrument is the socket. `SIOCOUTQ` would give
andris, in one ioctl, the bytes it has handed over that TCP has
neither sent nor had acknowledged -- precisely "what the link has
yet to absorb", and precisely the quantity the master plan's open
question 2 says `TCP_NOTSENT_LOWAT` cannot supply because it
bounds only the unsent part.

It is the wrong instrument here, because of where andris sits.
Andris's socket peer is kerbside, not the client. In the rig that
found the defect, the proxy is on localhost; in deployment it is a
LAN hop. The shaped link is the proxy's *client* leg. So the
kernel's view of andris's own socket reads near zero while the
backlog the user is waiting behind sits in the proxy -- which is
the same artefact phase 1 already identified in the proxy's own
counter, and the reason the baseline doc says andris's counter is
the figure to believe. An instrument that reads zero in exactly
the failing cells is worse than no instrument, because it would
make the budget look harmless and do nothing.

The only end-to-end signal andris has about the far end is the
client's `ACK`. It is already arriving, already counted, and it
means the client *received* the bytes -- past the proxy, past the
shaped link. So the budget is denominated in bytes sent and not
yet acknowledged, and its retirement is driven by `ACK`.

The cost of this choice is granularity, and decisions 4 and 5 are
about paying it.

### 3. `TCP_NOTSENT_LOWAT` is not added to the display channel

It follows from decision 2. The master plan's open question 2
proposed it as informing the budget rather than replacing it, and
on the strength of andris's own precedent at `playback.rs:210-220`.
But what it bounds is andris's local queue toward the proxy, which
decision 2 has just established is not where the backlog is. Open
question 2 is answered: the budget is andris's own, and
`TCP_NOTSENT_LOWAT` does not inform it. Recorded in the master
plan.

TLS accounting follows too, and answers the section's question
about it: the budget counts the **framed message length**, the
same `message.len()` that `channel.rs:344-346` already records,
measured before rustls sees it. TLS record overhead is a near
constant 0.4% on 150 KiB messages and does not change any
comparison the budget makes. What rustls has buffered internally
is not counted, and does not need to be: it is bounded by one
record and retires in microseconds.

### 4. Byte retirement is exact, at message granularity

`AckWindow` already queues one `Instant` per completed window in
`window_ends` (`channel.rs:215-217`). Add a queue of per-message
byte counts: `sent()` pushes the framed length, `ack()` pops
`window` of them and subtracts their sum from a running
`unacked_bytes`.

This is exact rather than approximate -- `unacked_bytes` is
always the true sum of the messages the client has not
acknowledged -- and the queue holds at most the message ceiling's
worth of entries, so a few dozen `u32`s. The alternative,
tracking bytes only per completed window, would have made the
figure as coarse as the window and is not needed.

### 5. The display channel asks for a window of 4, not 20

This reverses the master plan's open question 9, which had
`ACK_WINDOW` out of scope. **The arithmetic that forces it:**

An `ACK` is earned only when the client has received a whole
window. So if andris stops partway through a window on a byte
gate, no further `ACK` is coming, `unacked_bytes` has nothing to
retire it, and the channel stalls until the client happens to
send something else. The liveness rule that follows is *once a
window is started, finish it* -- the byte gate may only block at
a window boundary.

That sets a floor. At a boundary with everything acknowledged,
the next thing andris does is send a whole window. So in-flight
bytes can never be bounded below **one window's worth**, whatever
the budget says. At `ACK_WINDOW = 20` and the heavy cell's
155.9 KiB mean, the floor is 3.1 MiB -- about 12 seconds at
2 Mbit. A budget under that floor would be decoration: it would
narrow the in-flight allowance from 41 messages to 20, a two-fold
improvement where the message-weight disparity is sixty-fold, and
phase 4 would re-measure the failing cells and find them still
failing with the floor as the reason.

Four is the window the display channel asks for. The floor it
leaves is four mean messages, and the mean depends on the
workload, so the floor does too: 4 x 57 KB is 228 KB in a busy
cell, and 4 x 155.9 KiB is 624 KiB in a heavy one. Against the
256 KiB budget decision 8 sets, that means the budget binds in
busy cells and the floor binds in heavy ones -- about 1.0 s and
about 2.5 s of backlog respectively at 2 Mbit. Both are large
improvements on the 6.2 s and 14.8 s those cells measure today,
and neither is sub-second. Going lower in heavy cells would need
a window of 1, which is an `ACK` per message; phase 4 decides
whether the heavy cells still justify that. The cost is an `ACK` every four
messages instead of every twenty: at the 4 to 11 messages a
second phase 1 measured, that is one or three extra tiny messages
a second upstream, and on a fast link a few hundred -- bytes that
do not matter and wakeups on a socket andris is already reading.

Note the direction this moves in relative to spice-server, which
`ack-window.md` found picks 40 on a link it judges slow, to
*reduce* ack traffic. Andris's problem is the opposite of the one
that heuristic solves: it needs the client to report more often,
not less, because reporting frequency is what bounds the backlog.
That difference is worth a sentence in the docs, so that the next
person comparing the two does not read andris's 4 as a mistake.

The cursor channel keeps 20. It is unaffected by the budget and
its messages are small, so nothing is gained by changing it and
every client's cursor behaviour would move for no measured
reason.

### 6. The gate is per-frame, before the capture, and sized for a frame

The loop asks once, before `frame()`, whether a frame's worth of
bytes will fit:

```
unacked_bytes + predicted_frame_bytes <= budget
```

where `predicted_frame_bytes` is **the previous frame's actual
total**, which the channel already counts. A self-calibrating
prediction from one number andris has, with no new estimator.

Two things follow, and both matter:

- **The per-message `wait_for_room` stays, and stays denominated
  in messages.** It becomes the safety net rather than the pacing
  mechanism. This is what satisfies the master plan's constraint:
  the byte question is asked before the capture and the encode,
  once, and a frame that has started never blocks on bytes
  mid-way. Survey finding 1 is the reason this has to be said
  explicitly -- today's code blocks mid-frame, and a budget added
  without this would block mid-frame too, with the display
  channel not reading the client while it did.
- **The budget delays the next frame; it cannot shrink one
  frame.** A single lossless full-screen draw larger than the
  whole budget still goes, because refusing it would deadlock.
  The budget's job is to stop frames piling up, not to make any
  one frame smaller. Stated here because it is the first thing a
  reader will test it against.

### 7. The message ceiling stops moving with the window

`may_send` is `unacked <= 2 * window` (`channel.rs:263-265`), so
at window 20 the ceiling is 41 messages. Shrink the window to 4
and that ceiling becomes 9 -- tighter than most frames, so the
message-counted window would start blocking mid-frame constantly
and reintroduce the problem decision 6 just removed, worse than
before.

So the two roles separate. `SET_ACK`'s window becomes andris's
**ack resolution**: how often the client reports. A new constant
becomes the **message ceiling**, set to 41 so that today's
behaviour is preserved exactly where the budget is off. The
ceiling keeps doing what open question 3 says the window is good
at -- making a client that has stopped consuming visible, via
`MAX_PENDING` and the stalled-channel path -- and the resolution
stops being entangled with it.

This is the change with the widest blast radius in the phase, and
it is on `AckWindow`, which both channels share. The cursor
channel's behaviour must come out identical: window 20, ceiling
41, which is what `2 * 20 + 1` gives today.

### 8. The budget is fixed at 256 KiB, and settable

Open question 4 proposes fixed first, measured, and that holds: a
bandwidth-delay product needs a rate estimate andris does not
have, and `ack-window.md` found the window's own throughput
effect overstated, so the simple thing may be enough.

**This decision was changed after step 2a measured, from the
1 MiB this plan was reviewed with.** The reason is the mean
message size the re-measurement pinned down. At 57 KB a message,
41 messages in flight is 2.34 MB, which at 2 Mbit takes 9.4 s to
drain -- and the measured ack lag is 9.15 s, so the model
predicts the link to within 3%. Run the same model forward: a
1 MiB budget is 4.2 s of backlog at 2 Mbit, so it would have
taken the slow cell's 6.2 s p50 to perhaps 3 to 4 s. Better, and
still failing. 256 KiB is 1.05 s.

256 KiB is the default. It is above the 228 KB floor that window 4
leaves in a busy cell, so the budget binds there rather than the
floor; it is a second at 2 Mbit, 210 ms at 10 Mbit and 42 ms at
50 Mbit; and at every cell the rig measures it is two to seven
times the bandwidth-delay product, so it does not starve the
link. The case it would throttle is a high bandwidth-delay
product link -- 100 Mbit at 200 ms is a 2.5 MB product -- which
is not a desktop deployment andris has. Phase 4 decides whether
it should move, and the flag is how phase 4 finds out.

### 9. It ships behind a flag, and the flag is expected to die

Open question 8, confirmed. `--display-byte-budget BYTES` on
`Args` in `andris/src/config.rs`, defaulting to 256 KiB, with `0`
meaning off: window 20, ceiling 41, no byte gate, which is
`develop`'s behaviour exactly. Phase 4 measures old against new,
and phase 4 decides whether the flag stays. A
flag that outlives its measurement is debt, and that sentence
belongs in phase 4's scope, not in a comment here.

This decision said originally that phase 4 would do that in one
matrix run. Phase 4's planning found it cannot: `ANDRIS_ARGS` is
read once per invocation of the rig and applies to every helper
display in it, so the two configurations are two runs. The
comparison is also narrower than this decision assumed, because
phase 3 shipped with no flag of its own: budget-off still counts
change at the platform's rate, so what the flag isolates is this
phase's budget and not the pair.

The window follows the flag rather than being its own knob: with
the budget off there is no reason to ask for 4, and with it on
there is no reason to ask for 20. One flag, two coupled effects,
documented as such.

### 10. `server_drop` keeps its meaning; `lossy.rs` is untouched

The master plan asks that both interactions be settled here
rather than discovered in phase 4.

**`stream.rs`.** `SERVER_DROP_WINDOW` (`stream.rs:219-222`) cuts
a stream's bitrate by a quarter when two server drops fall close
together, and `server_drop` (`display.rs:906-911`) returns early
unless a stream is live. The byte gate feeds the same
`stream_blocked` path the message gate does: a frame that was due
and was suppressed is a server drop, whichever gate suppressed
it. That is the right answer rather than the convenient one --
the signal means "the server could not send a frame that was
due", and the budget does not change what that means to a
stream's rate control. What does change is the occasions it fires
on, which is why phase 4 re-measures streaming cells and not only
the failing ones.

The comment at `display.rs:241-243` describes the suppression as
the ack window's, and must be rewritten to name both gates.

**`lossy.rs`.** Untouched. It postpones a tile's repair whenever
damage touches it (`lossy.rs:16-17`), and damage merges whether
or not a frame was captured, so its input does not change. The
refresh path at `display.rs:251` gains the byte gate alongside
the existing `room` test, because a refresh is a frame and should
not jump a queue the budget is holding back.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | medium | sonnet | none | Re-measure two cells on kerbside's shaped-link rig with the complete wait counter, which landed in `22e6df7`/`b923cbb` *after* phase 1's matrix ran on `3cd90ad`. The runbook is `docs/performance/flow-control-baseline.md` itself -- sections *Build the inputs* (`:57`) and *Run the rig* (`:116`). Follow it exactly; do not invent an invocation. Cells: 80 ms / 10 Mbit busy (fast) and 150 ms / 2 Mbit busy (slow). Build andris at `develop` with kerbside's `build-andris.sh`. Parse each case directory with `tools/parse-andris-session.py`. Report, per cell: window-wait count, total wait ms, session length, wait as a percentage of session, mean ms per episode, and the keypress p50. **Change no andris code.** If the rig will not run, say so and stop -- do not substitute a synthetic benchmark. |
| 2b | high | opus | none | Decide decision 1's gate against step 2a's figures and write the result into `docs/performance/flow-control-baseline.md` as a new dated section, and the verdict into `PLAN-flow-control.md`'s phase 2 section. The threshold is in decision 1 and is not to be renegotiated after seeing the number. If the gate does not open, the phase ends here: say so in both files, name what moves to phase 3, and stop. This step exists so that the gate is a commit, not a conversation. |
| 2c | high | opus | none | Separate the ack window's two roles in `andris/src/server/channel.rs`. Add `MAX_UNACKED_MESSAGES: u64 = 41` and change `AckWindow::may_send` (`:263-265`) from `self.unacked <= 2 * u64::from(self.window)` to compare against it, so the ceiling no longer moves with `window`. Add `unacked_bytes: u64` and a `VecDeque<u32>` of per-message framed lengths: `sent()` (`:232-238`) takes the length and pushes it, `ack()` (`:255-260`) pops `window` entries and subtracts their sum. Add `unacked_bytes()` beside `unacked()` (`:598`). `ChannelConn::send` (`:321-348`) already has `message.len()`; pass it to `ack.sent()`. **Do not add the byte gate to `may_send` or to `wait_for_room` in this step** -- decision 6 puts the gate in the display loop, and a byte test inside `wait_for_room` would block mid-frame. Unit tests: the ceiling is 41 at window 20 and still 41 at window 4; `unacked_bytes` is exact across a send/ack sequence of mixed sizes; it returns to zero when every window is acked. |
| 2d | high | opus | none | Add the budget and the per-frame gate. `--display-byte-budget BYTES` on `Args` in `andris/src/config.rs` (clap `#[arg(long, value_name = "BYTES")]`, pattern at `:140-256`), default 256 KiB, `0` means off. Thread it to the display channel. In `display.rs`, keep `let room = display.conn.may_send();` and add a byte test: a frame may start when `conn.unacked_bytes() + predicted <= budget`, where `predicted` is the previous frame's total framed bytes, held on `Display` and updated at the end of `frame()`; before the first frame `predicted` is 0, so the first frame always goes. Apply the same test to the refresh path (`:251`). When the budget is 0, the test is always true and `start_acks` asks for 20; when it is non-zero, `display.rs:185` asks for 4 (decision 5). `cursor.rs:56` stays at 20 unconditionally. Extend `stream_blocked` (`:241-246`) to fire when either gate suppressed a due frame, and rewrite the comment at `:241-243`, which currently names only the ack window. **Do not touch `updates/lossy.rs`.** |
| 2e | high | opus | none | The test decision 6 and the definition of done both turn on: a large lossless draw and a small cursor-sized message no longer take the same share of the budget. Write it against `AckWindow` and against the display loop's gate, not against a live socket. Add an integration test in `andris/tests/display.rs` (pattern at `:269-321`, `a_wait_part_way_through_a_frame_is_recorded`, which phase 1 added for the wait counter) showing that with a 256 KiB budget, a frame whose previous frame was 200 KiB is held while one whose previous frame was 3 KiB is not, and that the held frame counts as a server drop when a stream is live and does not when none is. Also assert the cursor channel's behaviour is byte-for-byte what it is on `develop`: window 20, ceiling 41, no gate. |
| 2f | medium | sonnet | none | Document it. `docs/running.md` gains `--display-byte-budget`: what it bounds, the 256 KiB default, that 0 restores the message-counted window, and that it also changes the display channel's `SET_ACK` window to 4. Add the sentence decision 5 asks for, on why andris asks for a smaller window where spice-server asks for a larger one on a slow link. Check whether ryll's `docs/spice-protocol.md` or kerbside's docs state andris's ack window as 20; if so, report it and do **not** edit another repository -- phase 4 carries the cross-repository documentation. `AGENTS.md` and `ARCHITECTURE.md` are almost certainly untouched: the component inventory does not change and no convention does. Say so rather than editing them. |
| 2g | medium | sonnet | none | Verify and prepare the landing. `pre-commit run --all-files`, `make lint`, `make test`, all in Docker. Confirm andris emits no SPICE message type absent from ryll's `logging::message_names` -- this phase sends no new type, so the check is that `SET_ACK` is unchanged in kind. Run the `mutation-check` helper over step 2e's tests to prove they would catch the budget being removed. Report the source-size ratchet's verdict. Draft the pull request body closing #156. |

Each step is its own commit. Subjects, in order: *Re-measure two
cells with the complete counter.*, *Record the gate's verdict for
phase 2.*, *Separate the ack window's resolution from its
ceiling.*, *Pace the display loop on bytes, not messages.*, *Test
that a draw and a cursor no longer cost the same.*, *Document the
display byte budget.*, *Verify phase 2 and prepare the landing.*

## Risks and mitigations

| Risk | Mitigation |
|------|------------|
| The gate at step 2b does not open, and the phase has built nothing. | That is the honest outcome, not a failure, and decision 1 pre-commits the threshold so it cannot be argued around after the number is seen. Step 2b is a commit that records the finding. The management session checks the figures against the threshold itself rather than taking step 2b's verdict. |
| A window of 4 stalls the display channel on a client that acks lazily or in batches. | The message ceiling stays at 41 (decision 7), so the number of messages andris may have outstanding is unchanged; only the client's reporting frequency moves. The management session reviews step 2c's tests for the ceiling specifically, at both window sizes. Ryll is the client the rig uses, and step 2a runs before any of this lands, so a client-side regression shows up in step 2e's integration test and again in phase 4's matrix. |
| The byte gate blocks mid-frame and the display channel stops reading the client, which is where stream reports, acks and `MAX_PENDING` live. | Decision 6 puts the gate before `frame()` and nowhere else, and step 2c's brief forbids a byte test in `wait_for_room`. The management session greps the step 2d diff for `unacked_bytes` and confirms every call site is in the loop's own gate, not in a send path. |
| `AckWindow` is shared, so a mistake in step 2c changes the cursor channel too. | Step 2e asserts the cursor channel's window and ceiling explicitly, and decision 7 states the numbers that must come out unchanged. `make test` runs the existing cursor tests. |
| The previous frame is a poor predictor: a desktop that alternates a 3 KiB cursor frame with a 300 KB draw admits the draw on the cursor frame's prediction. | Accepted, and bounded: the error is one frame's worth of bytes over budget. A running maximum or an exponential average would reduce it; both are premature before phase 4 has measured whether the simple prediction costs anything. Noted in the master plan's Future work. |
| At 256 KiB the budget is smaller than one lossless full-screen draw (about 300 KB), so on a full-redraw workload the gate degenerates to one frame in flight at a time. | Intended, and it is what decision 6 means by the budget delaying the next frame rather than shrinking one frame: a draw larger than the whole budget still goes, and the next frame waits for it to drain. One frame in flight at 2 Mbit is about 1.2 s, which is the behaviour the phase is trying to produce. Step 2e asserts a frame alone over budget is still admitted, so this cannot regress into a deadlock. Phase 4 measures whether a full-redraw workload pays for it in throughput. |
| `stats.rs:738`'s reference to Prometheus metrics that do not exist misleads the next reader. | Out of scope here, and step 2d must not fix it in passing. Step 2g files it as an issue, so it is recorded rather than dropped. |

## Definition of done

- Step 2a's two cells are recorded in
  `docs/performance/flow-control-baseline.md` as a dated section,
  with the window-wait percentage and the mean per episode for
  each, and the invocation and every version that could move
  them.
- Decision 1's threshold is compared against those figures in
  writing, and the verdict appears in both the baseline doc and
  `PLAN-flow-control.md`'s phase 2 section. If the gate did not
  open, every item below is struck through with a sentence saying
  so, and the phase is complete at that point.
- `grep -n 'unacked <= 2' andris/src/server/channel.rs` returns
  nothing: the ceiling no longer derives from the window.
- A test fails if `AckWindow`'s ceiling is not 41 at window 20
  **and** at window 4.
- A test fails if `unacked_bytes` is not the exact sum of the
  framed lengths of the messages not yet acknowledged, across a
  mixed-size send and ack sequence.
- A test fails if a frame whose predecessor was 200 KiB is
  admitted while 256 KiB of bytes is unacknowledged, and a test
  fails if a frame whose predecessor was 3 KiB is refused in the
  same state. This is the "a draw and a cursor no longer cost the
  same" criterion, falsifiable.
- A test fails if the cursor channel's window is not 20 or its
  ceiling is not 41.
- `--display-byte-budget 0` reproduces `develop`'s behaviour:
  `git diff` of the display loop's gate under that setting is
  behaviourally empty, asserted by a test that the gate is always
  open and `start_acks` is called with 20.
- `grep -rn 'display-byte-budget' docs/` finds it in
  `docs/running.md`, with the 256 KiB default, the meaning of 0,
  and the coupled window change all stated.
- No fact about the window's size is stated differently on two
  pages: `docs/running.md`, the baseline doc and the master plan
  agree on 20-with-budget-off and 4-with-budget-on.
- `git diff develop...HEAD --stat` shows no change under
  `andris/src/server/updates/`.
- The `mutation-check` helper reports that removing the byte gate,
  and separately reverting the ceiling to `2 * window`, each make
  a test fail -- and names which test.
- `pre-commit run --all-files` passes, and the source-size
  ratchet needs no new baseline entry, or the entry is in the diff
  with a sentence saying why.
- `make lint` and `make test` pass, in Docker.
- #156 is closed from the pull request that lands this, and
  `stats.rs:738`'s dangling Prometheus comment is filed as its own
  issue.
- Nothing the phase started is still running.

## Execution notes

- **Back brief answered, 2026-12-13 (AEDT).** Both gates cleared in
  one pass. Step 2a's rig run approved for both cells as planned,
  and this session was given permission to push the branch and open
  the pull request when the phase is verified. Decision 1's gate at
  step 2b is unchanged and still stops the run: the figures go to
  the operator before step 2c starts.
- **Step 2a's deliverable, clarified before it ran.** Row 2a tells
  the sub-agent to *report* the figures, while the step's commit
  subject is *Re-measure two cells with the complete counter.* The
  two are reconciled by the management session writing the dated
  section of
  [the baseline](/components/andris/performance/flow-control-baseline/) from the
  agent's report, so the agent measures and commits nothing, and
  step 2b adds only the verdict against decision 1's threshold.
  That keeps the measurement and the judgement in separate commits,
  which was the intent of splitting the two rows.
- **Step 2b was run in the management session, not delegated,
  2026-12-13.** The step table gives it to an opus sub-agent, and
  `CLAUDE.md` says to follow a plan's instruction to fan work out
  rather than collapse it into inline work -- so this is a
  departure, recorded rather than silent. The reason is this
  plan's own back brief, which says the gate must not be decided
  by the agent that wants to proceed. By the time step 2b came up
  the gate had been decided, from step 2a's figures, by the
  management session with the operator: a sub-agent would have had
  nothing left to judge, and delegating the writing-up of a
  verdict already reached would have been theatre. Steps 2c
  onward are delegated as the table asks.
- **Decision 8 changed after step 2a measured, 2026-12-13, with
  the operator's agreement.** The budget is 256 KiB, not the 1 MiB
  this plan was reviewed with. Decision 8 carries the arithmetic.
  Decision 5's floor figure was corrected in the same pass: it had
  used the heavy cell's 155.9 KiB mean throughout, giving a single
  624 KiB floor, when the floor is four mean messages and the mean
  is workload-dependent -- 228 KB in a busy cell. The consequence
  the plan now states, rather than implying a uniform win, is that
  the budget binds in busy cells and the floor binds in heavy
  ones, about 1.0 s and about 2.5 s of backlog at 2 Mbit. A
  further risk row was added for the case the smaller budget
  creates: at 256 KiB the budget is below one lossless
  full-screen draw, so a full-redraw workload degenerates to one
  frame in flight at a time.
- **Two things this plan did not anticipate, found in step 2d,
  2026-12-13.** Neither is a departure from a decision; both are
  gaps in the plan that the implementation walked into.
  - **`scrub` needed the gate too.** The plan names the damage
    frame, the refresh path and the stream's server-drop signal,
    and says nothing about `Display::scrub`, which gates on
    `may_send` alone. A periodic lossless re-read of the whole
    desktop is exactly the bulk a budget exists to hold back on a
    slow link, and left ungated it would have shown up in phase 4
    as a periodic latency spike with no obvious cause. It is gated
    now. Nothing is starved: the scrub tick comes round again, as
    it already did when the ack window was full.
  - **The byte gate needed a counter of its own.** The plan asked
    for the gate and said nothing about observing it, so the first
    implementation shipped a new blocking mechanism with nothing
    counting it. That is the mistake phase 1 made -- its wait
    counter was incomplete and its baseline understated the real
    figure by a factor of 74, which is the only reason step 2a had
    to re-measure. `budget_wait` now mirrors `window_wait` through
    `stats.rs`, the summary line, `docs/running.md` and
    `tools/parse-andris-session.py`, which is the path phase 4
    reads figures through. The two counters are deliberately
    separate: `window_wait` means the message ceiling's cost and
    has to keep meaning it.
- **One citation in this plan was wrong, corrected at source,
  2026-12-13.** Step 2e's brief cited `andris/tests/display.rs`
  `:259-318` as the pattern phase 1 added for the wait counter. That
  range straddles the end of
  `while_acks_are_withheld_damage_merges_into_one_frame` (`:213-262`)
  and most of the test actually wanted,
  `a_wait_part_way_through_a_frame_is_recorded`, which is
  `:269-321`. Found by checking the briefs' premises before sending
  them rather than by the agent tripping over it.
- **A counter's two ends have to be marked in the same kind of
  place, found by CI on the first push, 2026-12-13.** The first
  implementation marked the start of a budget wait inside
  `ChannelConn::wait_for_ack` and its end in the display loop's
  gate. A `select!` returns as soon as any one branch is ready and
  need never poll the branch holding the wait, so a pass where the
  scrub tick or a timer came due ended with a frame held and
  nothing marking it; the `ACK` that freed the frame was then
  charged to neither counter, while the drop it caused was counted.
  `ChannelConn::budget_wait_begin` now marks the start at the gate,
  beside the end, where the decision to wait is reached every pass
  and cannot be skipped. The test this failed in
  (`a_frame_the_budget_holds_back_is_a_server_drop`) drove one hold
  and asserted on it; it drives several now and takes the first that
  is charged, and names both counters and the drop count when none
  is, which is the diagnosis the first failure did not carry.

## Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.

Two gates in particular need the operator rather than a
sub-agent:

- **Decision 1's gate, at step 2b.** Bring the figures and the
  threshold, and do not start step 2c until the operator has seen
  both. The whole phase turns on it, and a gate decided by the
  agent that wants to proceed is not a gate.
- **Step 2a's rig run, before it starts.** It runs on kerbside's
  shaped-link rig against a qemu guest, which is the operator's
  machine and his network namespaces. Phase 1 established the
  procedure, so this is a shorter ask than it was, but it is still
  his to say when.
