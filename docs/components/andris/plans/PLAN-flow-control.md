# Flow control: pace on what the link absorbs, and detect streams from the desktop

## Prompt

Before responding to questions or discussion points in this
document, explore the andris repository and the ryll crates it
builds on. Read the relevant source and ground your answers in
what the code actually does today. Do not speculate about either
codebase when you could read it instead.

This plan is unusual in that most of its evidence already exists
and lives in another repository. Kerbside's
`docs/performance/` holds three pages that bear on it directly --
`ack-window.md`, `proxy-backpressure.md` and
`dbus-display-spike.md` -- and its `tools/shaped-link/` holds the
rig that produced them, which already runs andris. Read those
before proposing anything: this plan's failure mode is a
re-derivation of a measurement somebody already made, or a change
argued from a projection. The spike's own words are "a projection
is not a pass".

Andris is a SPICE *server*. Ryll (`shakenfist/ryll`) is the SPICE
client whose shared crates andris depends on, and kerbside
(`shakenfist/kerbside`) is the SPICE proxy between them. Key
references:

- `andris/src/server/channel.rs`: the ack window, `may_send`,
  `wait_for_room` and the `bytes_sent` counter. This is where
  pacing lives today.
- `andris/src/server/display.rs`: the display channel's loop, the
  `room` test that gates a frame, `frame()`, `refresh()`,
  `server_drop()` and `detect()`.
- `andris/src/server/updates/heat.rs`: stream detection, and the
  module doc that states the defect in its own words.
- `andris/src/server/updates/lossy.rs` and `updates/stream.rs`:
  the two schedulers a pacing change perturbs.
- `andris/src/platform/damage.rs`: how damage reaches the server,
  and the one place a change's time is lost.
- `andris/src/server/playback.rs:101`: the existing `socket2`
  precedent, for reaching a socket option from andris.

`ARCHITECTURE.md` carries the shape of the repository, `AGENTS.md`
the conventions and invariants, and
`docs/plans/PLAN-x11-desktop.md` the design commitments. Andris is
built with `make`, which runs cargo inside a Docker devcontainer;
cargo is never run on the host.

## Situation

Citations here name a function where the phases below are going to
move it, and a line only where the code is quoted beside the number
so a reader can see at once whether it has drifted. Two of this
section's `display.rs` line numbers had already drifted onto the
wrong function before phase 1 started, which is what prompted the
convention.

### What andris paces on today

Andris paces on a count of messages, with no byte accounting
anywhere in the decision:

- `andris/src/server/channel.rs:38`: `ACK_WINDOW: u32 = 20`, "The
  ack window display and cursor ask for, as spice-server does."
- `channel.rs:263-265`: `may_send` is
  `self.unacked <= 2 * u64::from(self.window)`, so the threshold
  is 41 messages in flight, whatever they weigh.
- `channel.rs:625-646`: `wait_for_room` loops on `may_send` and
  reads the client until an `ACK` arrives. Nothing in it looks at
  how many bytes the outstanding messages are.
- `display.rs:185` and `cursor.rs:56` both call
  `start_acks(ACK_WINDOW)`.

So one 200-byte cursor message and one 300 KiB lossless
full-screen draw occupy the same share of the window. The window
says nothing about what the link is carrying, which is the
quantity that matters when the link, rather than the client, is
the limit.

Andris already measures the right quantity, for metrics only:
`channel.rs:344-346` records `bytes_sent` for every message it
writes. The number the pacing decision wants is counted a few
lines from where the decision is made, and thrown away.

### What the measurements already say

Both halves of this are measured, on a shaped-link rig, and
neither needs re-deriving:

- Kerbside's `docs/performance/ack-window.md` (2026-10-28)
  observed spice-server's window -- the same mechanism andris
  copied -- from inside the proxy. The in-flight count peaked at
  exactly 2W+1 on every run that reached the limit and never went
  above it; channels sat at that limit for up to 92% of the time.
  At 80 ms / 10 Mbit the window's worth of messages averaged
  42 KiB each, about 2.4 MiB had not reached the client, and that
  is the 2.1 s keypress latency.
- The same page **refutes** the throughput-cap half of the older
  argument: at 80 ms / 50 Mbit the window is not what limits
  throughput, and removing it would gain little there. The claim
  that survives is the one this plan needs -- the window bounds
  the *backlog*, in messages of any size, and on a slow link that
  is seconds of stale updates.
- Kerbside's `docs/performance/dbus-display-spike.md` (2026-10-29)
  measured andris itself, through the proxy, on fourteen cells.
  Its verdict is a **conditional** no-go: cost and reachable
  sources pass, and latency fails in four of fourteen cells. At
  80 ms / 5 Mbit busy, spice-server with streaming off drew the
  key press at a p50 of 371 ms and andris at 3263 ms.
- That page attributes the failure to andris rather than to the
  D-Bus display, names the two changes that would plausibly turn
  the verdict, and prescribes the measurement that would show
  whether they did. Those two changes are #156 and #155.

### Why the two issues are one plan

#155 asks that stream heat be counted from what the platform
delivers rather than from what andris sent. It cannot be fixed on
its own, and the reason is one line of the display loop
(`display.rs:231-239`):

```rust
let cap_open = now >= display.next_frame;
let room = display.conn.may_send();
if display.damage_pending && cap_open && room {
    Box::pin(display.frame()).await?;
```

`frame()` is where the capture, the diff against the shadow and
`detect()` all happen. It runs only when `room` -- the ack window
having space. So when the window is full andris does not capture,
does not diff, and records no heat at all. The measurement #155
wants to re-source does not exist for the frames the window
suppressed. The loop's own comment, eight lines below, says as
much.

That makes the loop self-reinforcing, which is why it matters
beyond the spike: spaced sends prevent the stream, and the absence
of a stream is what keeps the sends spaced. A guest plainly
playing video is served as stills indefinitely, and nothing in the
loop can break out on its own. `heat.rs:52-54` states the bound
flatly: "a desktop that sends fewer than 10 frames a second never
streams."

Fixing #155 therefore means either capturing and diffing while the
window is full -- which is #156 under another name -- or taking
change times from the platform's damage reports, which runs into
`damage.rs` having no clock, damage arriving from non-tokio
threads, and `heat.rs` using `tokio::time::Instant` on purpose so
that tests can pause time. Either way the two issues are one
decision about where andris's flow control and its stream
detection take their inputs from.

### Why this is bigger than it looks

`SET_ACK`/`ACK` is SPICE protocol, negotiated with the client. It
paces *every* channel for *every* client, not just the qemu
platform, so a change here reaches the X11 backend and every
existing client at once. Two schedulers also read the same
signals:

- `updates/lossy.rs` postpones a lossy tile's repair whenever
  damage touches it, and a frame that is not captured still
  merges damage.
- `updates/stream.rs:219-222` cuts a stream's bitrate by a quarter
  when two server drops fall close together, and `server_drop`
  (in `display.rs`) is reached when the ack window suppressed a
  frame that would have fed the stream. Change what suppresses a
  frame and the stream's rate control moves with it.

  Note what that counter is not. `server_drop` returns early
  unless a stream is live (its `live_mut` guard), so it counts
  stream-rate backoff and not window-suppressed frames, and it is
  zero by construction in exactly the no-stream cells the spike
  found failing. Nothing in andris counts a frame the `room` test
  suppressed. Phase 1 decides what to do about that.

One protocol constraint bounds the design before phase 2 starts.
`SetAck`'s `window` field is a count of messages: the client is
asked to acknowledge every `window` messages. A byte-denominated
window is not expressible in `SET_ACK` and cannot be asked of a
client. Any byte accounting is therefore andris's own, on top of
or instead of the window -- not a different argument to
`start_acks`.

### The rig already exists

#156 says a rig that shapes a link is part of the work. It is
not: `kerbside/tools/shaped-link/run-matrix.sh` is that rig, it is
wholly unprivileged, and it already puts andris in front of qemu
over a D-Bus display, where spice-server would otherwise be. It
has a `build-andris.sh` that builds andris at a chosen commit, a
`keydraw-latency.py` that measures keypress-to-draw, and a
`summarise.py`. What this plan needs is an entry point into it for
andris's own purposes and a baseline recorded in andris, not a new
rig.

## Mission and problem statement

Make andris pace on what the link absorbs rather than on a count
of messages, and make it decide to stream from what the desktop
changed rather than from what it managed to send; then re-measure
on the rig that found the defect, and record what the numbers say.

The problem is not that either change is hard to write. It is that
neither can be *proven* by a unit test, both move the behaviour of
every existing client, and the evidence that they help is a
measurement nobody has repeated since 2026-10-29. A plan that
landed two plausible changes and declared the loop fixed would be
indistinguishable from a plan that made things worse on links
nobody tested.

So the deliverable is the two changes **and** an honest
re-measurement of the cells that failed, recorded where the
original verdict lives. Whether kerbside's D-Bus helper verdict
turns from no-go to go is an outcome of that measurement, not a
commitment of this plan.

## Open questions

1. **Does this plan commit to turning the spike's verdict?**
   Proposed: no. The two changes and the re-measurement bind; the
   verdict is whatever the numbers say. If the helper is still
   worse than streaming off in a cell, that is the finding, and
   phase 4 records it with what is left to do.
2. **Socket pacing, or a byte budget andris keeps itself?**
   Proposed: a budget andris keeps, because `SET_ACK`'s `window`
   is a count of messages and cannot be re-denominated without
   changing the protocol and every client. `TCP_NOTSENT_LOWAT`,
   which kerbside already implements on its client leg as
   `PROXY_CLIENT_NOTSENT_LOWAT_BYTES`, then informs that budget
   rather than replacing it. Note that kerbside measured no
   latency win from it -- but kerbside is the proxy, and the
   backlog it was fighting sat in spice-server on the far side.
   Andris *is* the server, so the lever lands differently here.
   Phase 2 confirms by measurement, not by analogy.

   Andris already does this once, which is both the precedent and
   the warning. `playback.rs:210-220` sets `TCP_NOTSENT_LOWAT` on
   the playback channel, reaching the `TcpStream` under plain,
   client and server TLS alike, and its own doc comment states
   the limit of the mechanism: "Only unsent data is limited: what
   the network holds in flight is not, so a slow link is not
   throttled." So the option bounds andris's local queue and not
   the bandwidth-delay product. On the failing cells the backlog
   the user waits behind is partly in flight, so
   `TCP_NOTSENT_LOWAT` cannot be the whole answer and the budget
   has to count what andris has handed over as well.

   **Answered in phase 2's planning: a budget andris keeps, and
   `TCP_NOTSENT_LOWAT` does not inform it.** The proposal was
   right about the budget and wrong about the socket, for a
   reason of topology rather than of mechanism. Andris's socket
   peer is kerbside, not the client: on the rig the proxy is on
   localhost, in deployment it is a LAN hop, and the shaped link
   is the proxy's *client* leg. So any kernel-side instrument on
   andris's own socket -- `TCP_NOTSENT_LOWAT`, `SIOCOUTQ`,
   `TCP_INFO` -- reads near zero in exactly the cells that fail,
   while the backlog sits in the proxy. It is the same artefact
   phase 1 found in the proxy's own counter. The only end-to-end
   signal andris has is the client's `ACK`, so the budget is
   denominated in bytes sent and not yet acknowledged, counted as
   the framed `message.len()` before rustls sees it. See
   [phase 2](/components/andris/plans/PLAN-flow-control-phase-02-pacing/), decisions 2
   and 3.
3. **Does the ack window stay at all?** Proposed: yes, and it
   stops being what paces. It is what makes a client that has
   stopped consuming visible -- `MAX_PENDING`, and the stalled
   channel path -- and dropping `SET_ACK` would change behaviour
   for every client already in the field for no measured gain.
4. **How large is the budget, and is it RTT-aware?** Andris
   already measures `PING`/`PONG` round trips
   (`channel.rs`, `MAX_PLAUSIBLE_RTT`), but a bandwidth-delay
   product needs a rate estimate as well. Proposed: a fixed
   budget first, measured; RTT-awareness only if the numbers ask
   for it. The spike's failing cells are bandwidth-bound, and
   `ack-window.md` found the window's own throughput effect
   overstated, so the simple thing may be enough.
5. **Where is the platform-side diff done, and who pays for it?**
   The qemu listener already copies every update into its own
   screen and reads every pixel; the X11 backend captures on
   demand. Proposed: the counting is shared and lives in
   `platform/`, not in `qemu/`, because #155's benefit reaches
   X11 on slow links too. Phase 3 decides what each backend
   contributes.

   **Answered in phase 3's planning: the mechanism is shared, and
   only qemu diffs pixels.** Both backends already funnel through
   `DamageHub`, so that is where the stamped changes are
   recorded. qemu diffs inside `Framebuffer::copy`, which has the
   old and the new pixels in hand and so pays only for a
   comparison in a loop that runs anyway -- and must diff,
   because `update_from_patch` reports the whole clipped
   rectangle whether or not a pixel differs, so counting its
   damage would start streams on repaints that changed nothing.
   X11 does not diff: it has no screen copy, so a diff there
   would cost a GetImage per damage event or a held copy of the
   screen. X11 therefore counts a redraw that changed nothing as
   a change, which is accepted and bounded by
   `MIN_PHOTOGRAPHIC_PERCENT`.
6. **Where does a change's timestamp come from?** `heat.rs` uses
   `tokio::time::Instant` deliberately so tests can pause time,
   and damage arrives on threads that are not tokio's.
   Proposed: the platform stamps a change when it copies it, with
   a clock phase 3 chooses, and `heat.rs` keeps its own clock for
   everything else. The alternative -- `heat.rs` taking a plain
   `std::time::Instant` -- would cost the pausable-time tests
   that make its behaviour testable at all.

   **Answered in phase 3's planning: the platform stamps with
   `tokio::time::Instant`, and nothing is given up.** The feared
   trade-off does not exist. Tokio's own clock returns
   `Instant::from_std(std::time::Instant::now())` unless
   something in the process has paused time, and falls back to
   the same value on a thread with no runtime even when something
   has, so a stamp taken on qemu's D-Bus handler or X11's damage
   thread is the monotonic clock in production. One panic path
   survives and is not reachable in normal operation: a thread
   whose thread-locals have already been destroyed.
   `heat.rs` keeps its clock and every pausable-time test it has.
   What the fallback does cost is a test that pauses time and
   then stamps from a thread that is not tokio's: it would mix
   wall-clock and paused stamps and pass while proving nothing,
   so phase 3's tests inject stamps instead.
7. **Does the cursor channel change too?** It also calls
   `start_acks(ACK_WINDOW)`, and its messages are small, so it is
   the case the message-counted window serves least badly.
   Proposed: display only in phase 2, stated rather than left
   implicit.
8. **Does the new pacing ship behind a flag?** Proposed: yes
   during the plan, so that phase 4 can measure old against new
   on the same rig run, and phase 4 decides whether the flag
   stays. A flag that outlives its measurement is debt.
9. **Is `ACK_WINDOW = 20` still the right number once pacing is
   byte-denominated?** `ack-window.md` found spice-server picks 40
   on a link it judges slow, and andris always asks for 20.
   Was proposed as out of scope; **phase 2's planning reversed
   that, and the window is in scope for the display channel.**
   The reason is an arithmetic one the proposal had missed. An
   `ACK` is earned only when the client has received a whole
   window, so a byte gate that blocks partway through a window
   leaves `unacked_bytes` with nothing to retire it and the
   channel stalls. The liveness rule is therefore *once a window
   is started, finish it*, and that floors in-flight bytes at one
   window's worth whatever the budget says -- 3.1 MiB, or about
   12 s at 2 Mbit, at window 20 and the heavy cell's 155.9 KiB
   mean. A budget under its own floor is decoration. So the
   display channel asks for 4, the cursor channel keeps 20, and
   the message ceiling is separated from the window so that
   shrinking one does not tighten the other. See
   [phase 2](/components/andris/plans/PLAN-flow-control-phase-02-pacing/), decisions 5
   and 7. Note the direction: spice-server grows the window on a
   slow link to reduce ack traffic, and andris shrinks it to
   bound the backlog. The two heuristics solve opposite
   problems.

## Execution

Phases land in andris, except phase 4, which also updates a
document that lives in kerbside. Phase plans are written with
`/next-phase` as each phase comes up.

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. A baseline on the shaped link | PLAN-flow-control-phase-01-baseline.md | Complete | 67e76d5 |
| 2. Pace on bytes, not messages | PLAN-flow-control-phase-02-pacing.md | Complete | 14305a2 |
| 3. Heat from what the platform delivers | PLAN-flow-control-phase-03-heat.md | Complete | 545ace9 |
| 4. Re-measure, and the spike's verdict | [PLAN-flow-control-phase-04-remeasure.md](/components/andris/plans/PLAN-flow-control-phase-04-remeasure/) | Complete | 7f30aa7 (#179), kerbside ea97a9f (#830) |
| 5. Push audit | [PLAN-flow-control-phase-05-push-audit.md](/components/andris/plans/PLAN-flow-control-phase-05-push-audit/) | Complete | 9abe5c8 (#188); findings 76490ec (#189), kerbside 2854e4e (#831) |

The push audit records no `Merged` cell in the table above: it closes
itself out in its own pull request, there being no later phase to do
it. For the record, it landed as `9abe5c8` (#188), and this pull
request -- the one that resolves its findings -- is the first thing
able to say so. Its own landing, and kerbside's, are recorded in the
`Merged` cell above by the change that marked this plan `Complete`.

### Phase 1: A baseline on the shaped link

Give andris a documented way into `kerbside/tools/shaped-link/`,
and record a baseline for andris at this plan's starting commit in
a new `docs/performance/` directory. No andris behaviour changes
in this phase.

The cells to run are the four that failed, plus 150 ms / 2 Mbit
heavy, plus two that passed as controls: 80 ms / 10 Mbit busy,
where andris did stream and was within 5 ms of
`streaming-video=all`, and 20 ms / 50 Mbit busy. The controls
matter more than they look: phase 2 changes pacing for every link,
and a plan that only measures where andris was bad cannot notice
it broke where andris was good.

Record what andris itself saw beside the keypress-to-draw
figures, because the spike's numbers were taken from the proxy's
side and this plan's changes are visible first from andris's.
That costs more than it sounds: the rig captures andris's log but
reads nothing from it, andris has no control socket or metrics
endpoint, and its counters reach the outside world only through
the periodic summary and the session-end line
(`stats.rs:520-560`), which print a display rate rather than
`bytes_sent` and leave the per-channel byte counters out on
purpose (`stats.rs:650-660`). The phase plan says which figures
are parsed from the log, which are derived, and which need a
counter that does not exist yet.

This phase is worth doing even if phases 2 and 3 are abandoned: it
is the difference between andris having a performance measurement
and andris borrowing one from another repository's spike.

Definition of done includes: the baseline reproduces the spike's
helper column within the rig's own repeatability, or says where it
does not and why; and the command that produced it is in the doc,
with the host it ran on and the date.

One cell was expected to yield no figure, and that expectation
was wrong: it is corrected here rather than left for a reader to
trip over. The spike's helper timed out at 150 ms / 2 Mbit on
every repeat, on busy and on heavy, and so did the relay with
streaming off on heavy, so this plan predicted "no sample, timed
out" for both. Phase 1 measured 40 samples per repeat with no
timeouts at 150 ms / 2 Mbit busy, at a p50 of 6139 ms: an
unusable console, but a measured one. Only the heavy cell carries
a timeout. See
[the baseline](/components/andris/performance/flow-control-baseline/).

### Phase 2: Pace on bytes, not messages

What phase 1 measured changes where this phase should look.
Andris may well not queue up against the ack window: the proxy's
`kerbside_proxy_ack_window_stalled_seconds_total` puts the display
channel at the threshold 0% of the time in all eight cells, with
no stalls, and andris sends at about half the message rate the
window allows. The waits phase 1 added come to 1.3% of a session
at 150 ms / 2 Mbit busy against a p50 of 6.1 s.

**Neither of those two figures is conclusive yet, and this phase
starts by making them so.** The proxy counts a message once it has
read it off the backend leg, so its share is a lower bound on what
andris saw whenever the backend holds a backlog; and the counter
phase 1 added recorded only waits that began before a frame, not
the ones taken between a frame's own draws, which on a link
carrying 150 KiB messages is where the blocking plausibly is. The
complete counter landed after the matrix ran. So: re-measure one
fast cell and one slow one, and only then decide whether a
byte-denominated window would remove stalls or whether there are
none to remove. Do not take "there are none" as settled.

What the measurement does show is that the window charges sixty
times as much for the same permission depending on what a message
weighs -- a mean of 2.6 KiB where a stream exists and 155.9 KiB
where none does, so 41 messages in flight is 0.10 MiB or 6.24 MiB
-- and that andris's ack lag is, within 10% in six of eight
cells, exactly one window of its own messages draining at the
link's rate. The quantity missing is a byte budget before andris
hands work to the socket, not a different argument to
`start_acks`. See
[the baseline](/components/andris/performance/flow-control-baseline/).

Replace the `room` test at the top of the display loop
(`display.rs:231-233`, the `cap_open`/`room` gate) with one
denominated in bytes, per open questions 2 to 4, keeping
`SET_ACK` for what it is good at.

Planned in
[PLAN-flow-control-phase-02-pacing.md](/components/andris/plans/PLAN-flow-control-phase-02-pacing/).
Three of its decisions change what this section had assumed, and
are recorded against the open questions they answer: the budget is
retired by the client's `ACK`s rather than read from andris's own
socket (open question 2), the display channel's `SET_ACK` window
drops to 4 because a byte budget cannot bound in-flight below one
window's worth (open question 9), and the message ceiling is
separated from the window so that shrinking one does not tighten
the other. The phase was gated on re-measuring two cells with the
complete counter, against a threshold the phase plan committed to
before the figures were known. **That gate has opened.** With the
complete counter, the display channel spends 92.8% of a
150 ms / 2 Mbit busy session waiting for the ack window, in
episodes averaging 4.4 s, against a threshold of 10% or 33 ms. The
keypress latencies reproduce phase 1's to within 0.3%, so the
counter is the only variable; the wait is the display channel's
alone, the cursor channel having sent two messages in the session;
and this refutes the proxy-derived "0% of the time" reading, which
the baseline had already flagged as a lower bound. See
[the re-measurement](/components/andris/performance/flow-control-baseline/).

One consequence for the design: the measured 57 KB mean message
makes 41 messages in flight 2.34 MB, which drains in 9.4 s at
2 Mbit against a measured ack lag of 9.15 s. The model therefore
predicts this link to within 3%, and run forward it says the
1 MiB budget the phase plan was reviewed with would have left the
slow cell near 3 to 4 s. The budget is 256 KiB instead.

The one constraint that is not negotiable: the loop has to *ask*
whether there is room, not discover it by blocking inside a write.
`send` already awaits `write_all` under a `WRITE_TIMEOUT`
(`channel.rs:334-340`), and a display channel blocked in a write
is a display channel not reading the client -- which is where
stream reports, acks and `MAX_PENDING` all live. Backpressure has
to be observable before the encode, not discovered after it.

Note that this is a change to make rather than a property to
preserve. Phase 2's survey found that today's code satisfies the
constraint only for the loop's own gate: `Display::send` and
`Display::send_msg` (`display.rs:505-515`) each await
`conn.wait_for_room()` before *every* draw, so a frame that began
with room and ran out of it between its own draws blocks
mid-frame. That is where phase 1's "lower bound" caveat comes
from, and on a link carrying 150 KiB messages it is where the
blocking plausibly is.

TLS makes the accounting a choice rather than a given: the write
goes through `tokio-rustls`, so andris can see what it handed to
rustls and, separately, what the socket has not sent. The phase
plan says which of those the budget counts, and why.

Settle the two interactions explicitly rather than discovering
them in phase 4: `lossy.rs`'s postponement of repairs, and
`stream.rs:219-222`'s server-drop signal, which exists because the
ack window suppressed a frame and will fire on different
occasions once the budget decides that.

Definition of done includes: a unit test showing that a large
lossless draw and a small cursor message no longer take the same
share of the budget; the controls from phase 1 unmoved; and
`#156` closed from the pull request that lands this.

### Phase 3: Heat from what the platform delivers

Record changed tiles at the platform's rate rather than at the
send rate, by diffing each update as the platform copies it into
its own screen, per open questions 5 and 6.

The one part that cannot simply be moved is `photographic`.
`HeatMap::record` takes two regions (`heat.rs:170`), and the
photographic one is an encoder decision. `choose_encoding`
(`updates/encode.rs:394`) is handed a per-tile `photographic`
flag, set by `compresses_poorly` and gated by
`big_enough_for_jpeg` where the rect is cut up
(`updates/encode.rs:270-277`); it sends JPEG only if the result
is small enough to pay, and otherwise falls back to LZ4 or a
bitmap. So the verdict that matters is the *outcome* rather than
the prediction, and `frame()` reads it back from the draws that
came out lossy (its `is_lossy` filter over `update.draws`). The
platform cannot make that call: it has encoded nothing, and the
call is not knowable before encoding. `MIN_PHOTOGRAPHIC_PERCENT` (`heat.rs:66`)
is what stops a scrolling terminal or a build log from streaming,
so it cannot be dropped. The fix splits the two inputs: change
*times* at the platform's rate, and the photographic share still
from what the encoder decided about the tiles it did send.

Definition of done includes: #155's own acceptance test --
changes arriving at 30 Hz while frames are sent at 4 Hz start a
stream, which today cannot happen; a cell from phase 1 in which a
stream now starts and did not before; and `#155` closed from the
pull request that lands this.

### Phase 4: Re-measure, and the spike's verdict

Re-run the phase 1 cells at the new commit, with the flag from
open question 8 both ways, and record the result in andris's
`docs/performance/` and in kerbside's
`docs/performance/dbus-display-spike.md`, which is where the
verdict being tested lives. The kerbside change is a pull request
against kerbside, opened from this plan and reviewed there.

Two things about "both ways" that phase 4's planning established
and this section originally had wrong. The flag turns phase 2 off
and nothing else: phase 3's counting is unconditional, so
budget-off still carries it, and what the comparison isolates is
the budget against a phase-3 baseline rather than new against old.
Recovering the pre-plan condition at all needs an older sha
through `ANDRIS_REF`. And it cannot be done in one matrix run:
`ANDRIS_ARGS` is read once per invocation and applies to every
helper display in it, so both ways is two runs at roughly double
the wall clock.

The spike set the bar: the latency criterion passes if the helper
is no longer worse than `streaming-video=off` in any cell. If it
passes, the verdict becomes go, the other two criteria already
having passed. If it does not, say which cells are left and name
what is still unexplained -- the spike flagged two candidates
itself, the first twenty frames that go as JPEG before any stream
starts, and the 2 Mbit warm-up it never measured.

A projection is not a pass. A phase that ends "the numbers should
improve" has not done this phase.

Phase 2's survey of the other repositories found what else that
kerbside pull request owes, beyond the verdict itself. In
`kerbside/docs/performance/transcoding-spike.md`:

- `:303-306` states that "Andris paces on a SPICE ACK window of 20
  (`ACK_WINDOW` ...)", which is now only true with the budget
  turned off, and concludes that "A narrower window would only add
  round trips". That second claim is the one phase 2 contradicts:
  andris now asks for a narrower window deliberately, because how
  often the client reports is what bounds the backlog the budget
  can see. Two repositories asserting opposite things about the
  same mechanism is worse than a stale figure, so this is the
  first thing the kerbside pull request should fix.
- `:460` calls andris's pacing "socket pacing", which was never
  how it worked and is a different framing from the message count
  it actually used. Worth correcting in the same pass.

  This entry originally named `:42`, `:165` and `:333`. Phase 4's
  survey found none of the three is about andris -- `:42` is the
  transcoder, `:165` compares the transcoder against the relay,
  and `:333` is a recommendation made to the D-Bus spike -- and
  found `:460`, which the list had missed.

Phase 4's survey found three more stale statements, all in
`dbus-display-spike.md` and all owed by the same pull request:
`:42-45` and `:166-179`, which say heat is recorded on the frames
andris sends and cite `heat.rs` at `440b782`, and `:181-189`,
which says andris paces on an ACK window counted in messages. The
first two are what phase 3 fixed and the third is what phase 2
fixed.

Nothing in ryll's docs states andris's ack window or its pacing,
so ryll needs no change on this account.

Definition of done includes: the kerbside pull request open or
merged, with the figures; andris's own page saying what changed,
on what host, on what date; and the two `transcoding-spike.md`
corrections above.

**What the re-measurement found**, on 2026-12-16 at `9e09301`,
recorded in full in
[docs/performance/flow-control-baseline.md](/components/andris/performance/flow-control-baseline/):

- **The latency criterion passes, so the verdict becomes go.** In
  each of the five cells the spike's pass condition names, the
  helper's pooled p50 beats `streaming-video=off` in the same cell
  of the same run: 105.9 ms against 2072.8 at 80 ms / 10 Mbit
  heavy, 108.5 against 369.4 at 80 ms / 5 Mbit busy, 104.3 against
  4964.6 at 80 ms / 5 Mbit heavy, 192.2 against 836.0 at
  150 ms / 2 Mbit busy, and 194.9 against no draw at all at
  150 ms / 2 Mbit heavy. Four of those five had the helper losing
  in October. The other two criteria are unchanged, so the verdict
  is go, "narrowly" still belonging to reachable sources.
- The three phase 1 control cells are unmoved: +1.2%, +6.6% and
  -0.6%, each inside 10% or 5 ms.
- The two changes compose rather than overlap. With the budget off
  and heat counting still in place the helper still draws at
  193 ms on the slowest cell, so phase 3 is what moves the median;
  the budget is what bounds the backlog, cutting the ack lag five
  to six times on the heavy slow cells and the worst keypress at
  150 ms / 2 Mbit heavy from 2940 ms to 658 ms. Neither shows in
  the other's figures.
- The budget is no worse than the budget off in any cell, by at
  most 3.9 ms and in the budget's favour, so open question 8 is
  answered the first way: `--display-byte-budget` is removed and
  the budget becomes unconditional.
- A stream starts on every link now, every helper case creating
  exactly one stream and sending zero bitmap draws. The spike's
  warm-up worry is bounded rather than measured: the metrics
  interval in which the stream was created carried 3 to 12 JPEG
  draws across the five criterion cells, and some of those may
  have followed the stream rather than preceded it.
- Found and not fixed: `streaming-video=all` is now far the slower
  of the two on the hardest cells, 7299 ms against the helper's
  195. Nothing in this plan touched spice-server. It is under
  *Future work*.

### Phase 5: Push audit

`PUSH-AUDIT.md` over the accumulated diff of every phase that
landed, against `develop`, per the `plan-push-audit-phase` block
in `PLAN-TEMPLATE.md`. Each phase records its merge commit in the
`Merged` column above as it lands.

**The audit range, so it never has to be derived again.** Four
landings, each a pull request whose merge commit has two parents, so
each is read as `git diff <merge>^1 <merge>` and the simple form of
the record applies throughout -- no direct landing, and no root
commit needing the empty tree:

| Phase | Merge | Pull request |
|-------|-------|--------------|
| 1 | `67e76d5` | #163 |
| 2 | `14305a2` | #171 |
| 3 | `545ace9` | #174 |
| 4 | `7f30aa7` | #179 |

Together they are 31 distinct paths, 7,588 insertions and 510
deletions. A path appears once per landing that touched it, so the
raw count of changed-file rows across the four is 61 rather than 31.

The judgement agents were given patch files rather than a revision
range, because by the time this phase runs its own branch holds
nothing but the audit, and six slices partition the whole exactly:

| Slice | Paths | Insertions | Deletions |
|-------|-------|------------|-----------|
| `andris/src/server` | 4 | 1,270 | 219 |
| `andris/src/platform` | 4 | 789 | 48 |
| the rest of `andris/src` | 2 | 39 | 29 |
| `andris/tests` | 6 | 722 | 123 |
| `tools` and the pre-commit config | 3 | 316 | 10 |
| documentation outside `docs/plans` | 5 | 1,260 | 30 |
| `docs/plans` (measured, not audited) | 7 | 3,192 | 51 |

The partition was the first step's gate: the six patches carry 46 of
the 61 rows and the plan files the remaining 15. Just over 2,100
lines of the insertions are code and tests; the single largest
document is the baseline page at 1,170, and the plan's own files are
3,192 of the total, which is why they are measured and not audited.

**Kerbside `ea97a9f` (#830) was audited in this phase**, not in the
pull request that landed it. The shared block above asks for a phase
landing in another repository to be audited there and cited here, and
that did not happen when #830 merged, so there was no citation to
make. Rather than declare the plan audited with a hole in it, this
phase reviewed those two pages itself, documentation only, since the
landing is two markdown files and kerbside's test suite has nothing
to say about them.

## Agent guidance

### Execution model

All implementation is done by sub-agents briefed from the phase
plans, never in the management session. The management session
plans, reviews the actual diffs and commits.

Phases 1 and 4 are measurement rather than implementation, and
they get reviewed harder, not more softly: a figure nobody checked
is worse than no figure. The management session reads the raw
results, not only the summary, and checks that the cells claimed
were the cells run.

### Planning effort

This master plan was written at high effort. Phase 2 should be
planned at high effort: it changes flow control for every channel
and every client, and it is the phase whose mistakes would be
invisible until a slow link found them. Phase 3 at high effort for
the clock and the `photographic` split. Phases 1 and 4 can be
planned at medium effort, since the rig and the procedure both
exist.

### Management session review checklist

- [ ] `pre-commit run --all-files` passes.
- [ ] `make lint` and `make test` pass (cargo runs in Docker,
      never on the host).
- [ ] A measurement phase names what was run, at what commit, on
      what host, on what date -- and the cells it did not run.
- [ ] The phase 1 control cells are unmoved, or the regression is
      named and argued.
- [ ] Andris emits no message type absent from ryll's
      `logging::message_names` tables. A pacing change must not
      introduce one.
- [ ] No code was translated from x11spice or spice-server.
- [ ] The X11 backend was tested, not only the qemu one: the
      spike's rig exercises qemu, and this plan's changes reach
      both.

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* The code passes `pre-commit run --all-files`.
* `make lint` and `make test` pass. Cargo runs inside Docker,
  never on the host.
* Andris's pacing decision is denominated in bytes, and a large
  lossless draw and a small cursor message no longer occupy the
  same share of it.
* Stream detection no longer depends on andris's send rate:
  changes arriving at 30 Hz while frames are sent at 4 Hz start a
  stream, proven by a test.
* `andris/src/server/updates/heat.rs` no longer carries a module
  doc saying a desktop that sends fewer than ten frames a second
  never streams, because it no longer does.
* The cells the D-Bus display spike measured are re-measured at a
  known andris commit, on a named host, on a stated date, and the
  figures are recorded in andris's `docs/performance/` and in
  kerbside's `dbus-display-spike.md`.
* Whether the spike's latency criterion now passes is recorded as
  a fact, either way, with what is left to do if it does not.
* The phase 1 control cells are no worse than their baseline, or
  the regression is documented with the reason it was accepted.
* #155 and #156 are closed from the pull requests that fixed them.
* Every SPICE message type andris sends is named in ryll's
  `logging::message_names`, so kerbside will accept it.
* No code was translated from x11spice or spice-server.

**Verdicts, recorded by the push audit on 2026-12-17.** Each was
checked against the tree rather than against the phase reports that
claimed it. Phase 4 reported these in its own session but never wrote
a mark into this plan, which its definition of done had asked for and
which is why the marks arrive here instead.

| Criterion | Verdict | Evidence |
|-----------|---------|----------|
| pre-commit passes | Met | Wave 1, fourteen hooks, no failures or skips |
| `make lint` and `make test` pass, cargo in Docker | Met | Wave 1, lint clean for the default build and the qemu feature; both test runs 18 ok suites, no failures, 832 tests under the feature |
| Pacing denominated in bytes | Met | A 256 KiB budget on the display channel, where the cursor channel is still paced by message count alone -- which is the criterion's "no longer the same share", and has a test of its own |
| Stream detection independent of send rate, proven by a test | Met | `changes_at_thirty_hertz_with_verdicts_at_four_hertz_stream` in the heat map, with a lossless negative control, plus an end-to-end test of a video streaming while frames go out slower than it changes |
| The heat map's module doc no longer claims a slow desktop never streams | Met | No such text survives in `andris/src` |
| The spike's cells re-measured at a known commit, host and date, recorded in both repositories | Met | The 2026-12-16 section of the baseline page, and the December table in kerbside's spike |
| The verdict recorded either way | Met | Go, in both repositories |
| The control cells no worse, or the regression argued | Met | Three controls, each inside ten per cent or five milliseconds |
| #155 and #156 closed from the pull requests that fixed them | Met | Both closed as completed |
| Every message type andris sends is named in ryll's `logging::message_names` | Met, untouched | The plan added no message type, so the invariant was not re-proved so much as left intact; the test that asserts it is phase 3's |
| No code translated from x11spice or spice-server | Met | No reviewer of the four code slices found translated code |

The management review checklist above is satisfied on the same
evidence, with one item answered by this phase rather than by a
measurement phase: the X11 backend is exercised by the test suite on
both of wave 1's runs, but the rig itself drives qemu, so the X11
path has no shaped-link figure. The audit records that as a gap in
coverage rather than as a passed check -- see the lane finding under
*Items deferred from the push audit*.

### Documentation index maintenance

This plan has a row in the *Master plans* table of
`docs/plans/index.md`, added when it was created. Each phase plan
is linked from that row as it is written, and the status column
reaches `Complete` when every phase has, including the push audit
and every finding it raises.

**Complete as of 2026-12-17.** Every phase is, the audit landed as
`9abe5c8` (#188), and both sets of findings it raised have landed:
andris's as `76490ec` (#189) and kerbside's as `2854e4e`
(shakenfist/kerbside#831). The condition above counts every finding
the audit raises and not only the ones in this repository, which is
why the status waited on a second repository's pull request, and why
this record is written in a third change rather than in either of
them -- no pull request can record its own merge commit.

One of the six kerbside findings was not fixed, and not declined
either: the audit reported the JPEG warm-up figure as cited to a page
that does not contain it, and it did not reproduce. The twenty-frame
threshold is cited to andris's heat map at the measured commit,
`dbus-helper-measurements.md` does state it, and every outbound link
and in-page anchor on the spike resolves. It is recorded there as not
sustained. That is the second of this audit's own findings to fail
verification, after a convention scan reported phase citations that
were an artefact of the brief it was given.

This plan creates `docs/performance/` in andris, which did not
exist before. `docs/index.md` gains its entry in phase 1, not at
the end: a measurement nobody can find is a measurement that gets
taken twice.

A plan whose re-measurement shows the changes did not turn the
spike's verdict is `Complete`, not `Abandoned`, provided the
changes themselves are right and the finding is recorded. The
measurement was the deliverable.

### Future work

- **A byte-denominated or RTT-aware `SET_ACK` upstream.**
  Kerbside's `proxy-backpressure.md` names this as the upstream
  alternative to its own client-leg pacing. It is a change to the
  SPICE protocol and to spice-server, not to andris, and nothing
  in this plan should be read as staging it.
- **Revisit `ACK_WINDOW` on the channels phase 2 leaves alone.**
  Phase 2 takes the display channel to 4 and answers open
  question 9 for it; cursor, inputs and playback keep 20 because
  nothing measured says otherwise. What is still open is the
  window andris would ask for if it knew the link's rate, which
  is the RTT-aware version of open question 4 and needs a rate
  estimate andris does not have.
- **A better frame-size prediction than the previous frame.**
  Phase 2's gate predicts a frame's byte cost from the frame
  before it (decision 6), which mispredicts on a desktop that
  alternates a small cursor frame with a large draw: the draw is
  admitted on the cursor frame's prediction, one frame's worth
  over budget. A running maximum or an exponential average would
  reduce it. Phase 4 measured whether the simple prediction costs
  anything and found nothing the rig can resolve: the budget on is
  within 3.9 ms of the budget off in every cell, and the helper
  stays within a few milliseconds of `streaming-video=all` at the
  fast end. So this is no longer gated on a measurement, and it is
  no longer urgent either -- it stays here as a known
  imprecision rather than as a cost anyone has observed.
- **Splitting `platform/damage.rs`.** Phase 3 left it at 1491
  lines against a 1500-line ratchet, so the next change to it has
  to split it first. The seam is visible already: the `Region` and
  tile-grid arithmetic is half the file and has nothing to do with
  subscriptions, waking or the hub's bookkeeping. Not done in
  phase 3 because a split and a behaviour change in one pull
  request is a review nobody can do properly.

- **Narrowing capture to the tiles that really changed.** Once
  phase 3 has qemu diffing each update inside the copy it already
  does, andris knows which tiles of a damaged rectangle actually
  differ, and could capture and encode only those. Phase 3
  deliberately does not: it keeps the diff off the path that
  decides what reaches the client, because a diff that is wrong
  there leaves stale pixels on the screen with nothing to correct
  them, where the same bug in phase 3's design only mis-counts
  heat. Phase 4's control cells say the diff costs nothing
  measurable -- the three are within 10% or 5 ms of their phase 1
  figures, with the diff running in all of them -- so what is left
  to establish before narrowing capture is how often it fires and
  whether its verdict is reliable enough to decide what reaches the
  client.

- **`stats.rs`'s dangling Prometheus comment.** Done, outside this
  plan. Phase 2's survey found the comment claiming the summary's
  per-channel byte counters were "carried by the Prometheus
  metrics" when andris had none, and filed it as #172 rather than
  fixing it, since the budget reads its bytes from the ack window
  and not from the counters. #172 was closed by giving andris the
  metrics rather than by correcting the comment:
  `--metrics-address` now serves them, and
  [docs/running.md](/components/andris/running/) lists them.
- **#157, the JPEG fringe, was fixed while this plan ran, and two
  pages still say it was not.** It was a sibling of these two from
  the same umbrella (#62) and genuinely separate: it was about the
  granularity at which an encoding is chosen, and nothing in this
  plan addressed it, since the byte budget decides when a frame
  goes and not how its area is cut. The fix came from elsewhere.
  `1ef26c4`, "Choose an encoding one tile at a time.", landed in
  #167 on 2026-12-12 and replaced the whole-rectangle judgement
  with a per-tile pass that cuts a rectangle into photographic and
  other parts; #157 is closed, and what the new classifier costs is
  #168, which is open. Phase 4 wrote this entry four days after
  that landed, describing the defect as live, and wrote the same
  claim into kerbside's `transcoding-spike.md`, which still says
  andris classifies merged rectangles and lists the fringe as
  open. Correcting kerbside is a finding of the push audit rather
  than an edit here, because it is another repository.
- **`streaming-video=all` on a starved link.** Phase 4 measured
  spice-server's own streaming beside the helper and found it the
  slower of the two by a wide margin on the hardest cells: 7299 ms
  against the helper's 195 at 150 ms / 2 Mbit heavy, and a p95 of
  681 ms and a worst sample of 1522 ms against 123 and 145 at
  80 ms / 5 Mbit heavy. The helper is still a few milliseconds
  behind it at the fast end, so what changed is the bottom end.
  Nothing in this plan touched spice-server, so this is a property
  of the two designs under a starved link rather than a regression
  anywhere -- and why it degrades there is open, and is not
  andris's to close.
- **The fourth corner of the comparison.** Phase 1 measured
  neither change, phase 4's run A both and its run B the byte
  budget off with heat counting on. Budget on with heat counting
  off is the corner nobody has run as a full matrix: phase 2
  measured two of its cells at `22c9f8d` on 2026-12-13 and no
  more. Phase 4's decision 4 left a third run unscheduled because
  the comparison does not turn on it, which is still true; what it
  would buy is a per-cell attribution between the two changes
  rather than the aggregate one the counters give.
- **The first twenty frames.** A stream starts only after
  `HOT_FRAMES` changes, and the frames before it go as JPEG. The
  spike flagged that it never measured the warm-up and named this
  as the first place to look if the slow cells still failed; they
  do not, so the trigger has not fired. The warm-up itself is
  still not measured directly, only bounded: at 150 ms / 2 Mbit
  the interval in which the stream was created carried 3 and 8
  JPEG draws, which is an upper bound on it. Measuring it would
  need a counter of what went before the stream started, which
  nothing records.
- **BBR on the dogfood path.** `proxy-backpressure.md` and
  `quic-transport-bench.md` both found Cubic costly under loss.
  That is a host and kerbside question, not an andris one.

### Items deferred from the push audit

The audit ran on 2026-12-17 over the range recorded in the phase 5
section; the findings and the triage behind them are in
[PLAN-flow-control-phase-05-push-audit.md](/components/andris/plans/PLAN-flow-control-phase-05-push-audit/).
Twelve findings stand against the plan. None is a defect a user would
see, and the two serious ones are both documentation that a phase
made false and no later phase revisited -- which is the failure a
push audit exists to catch and which nothing in wave 1 could have
found.

**Fixed, in the pull request that followed the audit.** Ten of the
twelve, all small, each listed here with what was done:

- `ARCHITECTURE.md`'s stream path and the reading guide's heat-map
  entry, which still describe heat as counted from the frames the
  display channel sends. Phase 3 moved that to the rate the platform
  delivers damage and edited `ARCHITECTURE.md` for the byte budget
  while leaving the sentence it had just falsified. These two are the
  serious ones, because the plan's own success criteria claim the
  send-rate dependence is gone.
- The pacing subsection in `docs/running.md`, which was added inside
  *Options* ahead of paragraphs about signal handling, the desktop
  going away and options being checked together, so that all of them
  now read as part of pacing.
- The baseline page, on two counts: its phase 4 invocations cannot be
  reproduced -- session scratch paths the page itself says were
  reaped, an undefined guest variable, and a build reference that
  predates the budget -- and its phase 4 prose contradicts its own
  tables about which displays drew on the slowest heavy cell.
- The snapshot field documenting a budget that can be switched off,
  a state phase 4 abolished, where the recorder's doc beside it was
  corrected and this one was missed.
- The qemu framebuffer comment saying a whole screen is counted as
  change by its caller, which its caller contradicts by resizing the
  hub instead.
- The byte budget's prediction, which a lossless refresh never
  updates because `refresh` sends its draws without going through the
  frame path that assigns it.
- A test comment still distinguishing the budget's gate from the
  message ceiling's "without one", and two test helpers whose window
  parameter every remaining caller passes the same value.
- The pre-commit hook this plan added, missing from the page that
  enumerates them.

What was done for each: `ARCHITECTURE.md` and the reading guide now
say the change times are the platform's and the frame supplies only
the verdict, and the reading guide says why counting frames could not
work at four frames a second; the pacing subsection moved to the end
of *Options*, so the signal-handling and exit-code material sits back
under its own heading and the deep link still resolves; the baseline
page's runbook no longer pins one run's sha as though it were the one
to build, defines the guest path it had always used undefined, and
says plainly that the recorded result directories were session
scratch and are gone; its phase 4 prose now says the helper is the
only display that draws *usefully* on the hardest cell, naming
spice-server's 7299 ms against the helper's 195, and a ratio
described as "roughly double" reads as what it is; the snapshot field
documents the channel the budget paces rather than a budget that can
be switched off; the qemu comment says the caller resizes the hub;
`refresh` now measures what it put on the wire, so a lossless refresh
sizes the next frame instead of leaving a stale prediction; the test
comment drops the branch that no longer exists, and the two helpers
that existed only to vary a window are collapsed into one; and the
development page lists the hook this plan added.

The budget gate also gained the boundary test it lacked. It runs a
display channel with a budget smaller than a single tile, which no
default-budget test can distinguish from a gate that merely notices
large frames, and it was mutation-checked: with the comparison
against the budget replaced by one that always passes, the test
fails.

**Declined, with the reason.** Three surfaces the reviewers raised
and this plan does not accept as findings. The byte budget is not a
hard bound on the backlog, because up to three messages of any size
precede it and the real bound is the budget plus three draws: that is
deliberate, is what keeps a frame larger than the whole budget
sendable, and is already #169. A client can inflate the window-wait
total by withholding acknowledgements and then sending one, which
makes the figure coarse but not untrue, and the counter's own
documentation says so. The display loop's gate reads are a snapshot
that a message sent between the read and the wait can stale, which
self-heals because that message re-earns the window.

**Split, and the half that belongs here is done.** The ack window
retires a window on any acknowledgement once the generation is
synced, without checking that a window was sent. That is deliberate
and documented, and the accounting is sound throughout -- saturating,
in step, never out of range. What this plan owns is the consequence
for its own evidence: a client that over-acknowledges switches both
gates off and makes `server_drops` read zero in precisely the case
where the channel is outrunning it, and `server_drops` is the counter
this plan offers as proof that the tail is bounded. An acknowledgement
that arrives with less than a window outstanding is now logged, which
changes no behaviour and gives an operator reading a suspiciously
clean session something to see.

**Coverage gaps that need a lane rather than a test.** The budget
gate has no unit test -- nothing names the three methods that
implement it, and "dropped rather than queued" is asserted by counter
only, by a test that loops over several holds to hedge a metric race
its own comment admits. A boundary test with a small budget is cheap
and is in the fix list above. The two platform gaps are not: real
XDamage events starting a stream is testable but only on the Xvfb
lane, and the qemu shared-memory path is not exercisable on CI at all
as built, since the feature compiles without a guest or a qemu
process. Both are recorded here rather than fixed.

**File length, where this plan spent its headroom.** The ratchet
allows 1,500 lines. No file this plan changed is over it, though
`andris/src/config.rs` has since been, at 1,528: the metrics work put
it there on 2026-12-17, after this audit, and `tools/source-size-baseline`
now lists five files rather than four. Two of the plan's own files sit
just under:

- `andris/src/platform/damage.rs`, at 1,491 after this plan added
  201, has nine lines of headroom. It wants splitting, which
  *Future work* already says, and the audit confirms rather than
  re-files it. The seam is exact: geometry -- the tile constant,
  `Rectangle` and `Region` -- runs to where `Change` begins, and the
  hub runs from there to the tests. That is roughly 436 lines against
  317, and every line phase 3 added landed on the hub side, so the
  hub half is the one that will keep growing. The one cost is that
  three test helpers are shared across the cut.
- `andris/src/server/channel.rs`, after this plan added 547 lines --
  the largest source change in the plan -- was recorded nowhere until
  this audit. It stood at 1,480 when the audit measured it and at
  1,497 once the findings pull request had added a comment to the
  acknowledgement path and trimmed elsewhere to pay for it: three
  lines of headroom, which is the clearest argument the audit's own
  figures can make for the split. It also wants
  splitting, and its seam is the flow control itself: `AckWindow`
  and the implementation block for acknowledged opcodes, two
  non-contiguous blocks of roughly 281 production lines that extract
  cleanly as a child module, leaving framing, the common messages
  and the channel context at about 525. It is also the one file every
  phase of this plan touched.

Neither is fixed here. Splitting a file this plan has just rewritten
is a change to review on its own, not a rider on an audit, and the
ratchet is not breached. The figures above are as at 2026-12-17; the
one in *Future work* for `damage.rs` is the entry that will outlive
this plan.

**Predates the plan, so an issue rather than a finding.** A display
channel parked waiting for an acknowledgement is never reaped, so a
client that answers main-channel pings while withholding display
acknowledgements freezes its own display and holds a session slot
indefinitely. The reaping machinery is outside the audited slices and
the behaviour is unchanged from before phase 2.

**Kerbside's share**, which lands in that repository rather than
this one. The JPEG fringe is called open on two pages rather than
the one phase 4 knew about; `docs/index.md` still describes the
helper as not productised yet, against the revised verdict; the
spike's opening still says it argues from two sources without
re-measuring; its cost row still reads "Passes" on October's figures
under a heading that says December; and the JPEG warm-up figure is
cited to a page that does not contain it. Most consequentially,
`dbus-helper-measurements.md` does mislead a reader arriving from the
"go" verdict, stating its ack-window claim in the present tense and
as a cause while naming the measured commit only in its procedure --
which means phase 4's judgement that the page could be left alone,
recorded as a definition-of-done item passing on judgement, was
wrong.

### Bugs fixed during this work

This plan is formed from #155 and #156, both filed from the #62
umbrella on 2026-12-10 and both verified against the code before this
plan was written. Both are closed, from the pull requests that fixed
them: #155 by phase 3 and #156 by phase 2.

Beyond those two, the plan fixed nothing that had been filed as a
bug, and the push audit found nothing that a user would have seen as
one. What it did fix without a bug number is the thing phase 3 was
built to establish: a link too slow to stream could never start the
stream that would relieve it, because heat was counted once per frame
andris managed to send and every gap at four frames a second exceeds
the two-hundred-millisecond ceiling. Phase 2's byte gate had made
that worse before phase 3 made it moot. It was a design defect this
plan identified, measured and removed rather than an issue anyone had
raised, and the measurement is in `docs/performance/`.

#157 was verified at the same time as the other two and recorded
under *Future work* rather than adopted. It has since been fixed
elsewhere; see that entry.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
