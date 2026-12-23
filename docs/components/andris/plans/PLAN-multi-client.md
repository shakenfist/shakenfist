# Serve one desktop to several clients at once

## Prompt

Before responding to questions or discussion points in this
document, explore the andris repository and the ryll crates it
builds on. Read the relevant source and ground your answers in
what the code actually does today. Do not speculate about either
codebase when you could read it instead. Flag any uncertainty
explicitly rather than guessing.

Andris is a SPICE *server*. Ryll (`shakenfist/ryll`) is the SPICE
client whose shared crates andris depends on, and kerbside
(`shakenfist/kerbside`) is the SPICE proxy that sits between them.
Key references:

- `andris/src/server/session.rs`: the session registry this plan
  changes, and the farewell that `42ef302` added.
- `ryll/src/app/reconnect.rs`: the client half of that farewell.
  `ModalVariant::ServerEnded` is what stops ryll reconnecting, and
  `ReconnectState::server_ended` is what keeps it stopped.
- `kerbside/rust/kerbside-proxy/src/caps.rs` and `allowlist.rs`:
  the per-channel message-type allowlist every message andris adds
  must already satisfy.
- `/srv/src-reference/spice/spice/` (spice-server, LGPL): a
  reference for *behaviour only*, and the source of the current
  one-client-at-a-time commitment. No code is translated from it.
- `/srv/src-reference/spice/spice-protocol/`: canonical wire
  definitions.

`ARCHITECTURE.md` carries the shape of the repository, `AGENTS.md`
the conventions, and `docs/plans/PLAN-x11-desktop.md` the design
commitments this plan deliberately reverses one of. Andris is
built with `make`, which runs cargo inside a Docker devcontainer;
cargo is never run on the host.

## Situation

Andris serves one client at a time. A main-channel link that
authenticates begins a session and replaces the one before it:
`RegistryState` holds `current: Option<Arc<Session>>`, and
`SessionRegistry::begin` swaps it (`andris/src/server/session.rs`).
A secondary channel must name the current session or be refused
with `BadConnectionId` (`server/link.rs:337`). That was the right
call for phase 4 of the X11 desktop plan, and it is written down
as a commitment in eight places. The quotations and line numbers
below are as this plan found them on 2026-11-17; phase 1 made all
eight say something true, and every line has since moved (see
`PLAN-multi-client-phase-05-docs.md`, finding 1):

| Where | What it says |
|-------|--------------|
| `docs/plans/PLAN-x11-desktop.md:122` | "**One client at a time.** A new connection replaces the old one, as spice-server does." |
| `docs/plans/PLAN-x11-desktop.md:125` | "Not covered: Wayland, multiple simultaneous viewers, …" |
| `ARCHITECTURE.md` | Design commitments, and the session-registry row of the component table |
| `README.md:34` | "It exports an X display to one client at a time" |
| `AGENTS.md:12` | "…to one client at a time" |
| `docs/index.md:13` | "channels to one client at a time" |
| `docs/running.md:402-403` | "Andris serves one client at a time. A client that authenticates replaces the one before it." |
| `docs/reading-guide.md:82` | "…serves one client at a time" |

### What went wrong in practice

The operator reaches one desktop from two machines: ryll on a
laptop, and a session through kasm. Dogfooding on 2026-11-17
produced this, from `andris@20`'s journal (local time; the service
was then running the released `v0.1.0`, built 2026-10-19):

| Time | Event |
|------|-------|
| 08:17:54 | A session of 51497 s (2.5 GB sent) is replaced |
| 08:17:55 | Its replacement is replaced **1.1 s** later, having acked nothing (`ack lag -`) after one full-screen frame |
| 08:18:09 | Replaced again, after 14.5 s |
| 08:18:10 | And again **1.0 s** later, same one-frame-no-ack shape |
| 08:21:16 | The operator restarts the unit; a client reconnects within 1 s |
| 08:25:39–40 | The same pair again: 262 s, then 1.0 s |
| 08:30:23 | Restarted again, this time with a rotated ticket |
| 08:30:24, 08:30:46 | `192.168.1.28` refused: wrong ticket |
| 08:30:43 | A session begins and survives 11 hours |

Two clients each treated a silent drop as a network fault and took
the desktop straight back. The operator stopped it by rotating the
ticket, which locks one client out altogether — the workaround
costs him the client he was trying to use.

`42ef302` ("Tell a replaced client why before dropping it.",
2026-10-25) fixes the fight: the replaced client is sent a
`NOTIFY` naming the address that took over, then `DISCONNECTING`
with reason `SPICE_LINK_ERR_OK`, and ryll's `ServerEnded` state
suppresses every automatic retry that follows. It was never
released — `v0.1.0` is the only release and predates it by six
days — so the dogfood host ran without it until it was upgraded
from a locally built wheel on 2026-11-17.

**The farewell is not enough.** It stops a *displaced* client from
reconnecting. It does nothing about the aggressor: ryll waking from
sleep, recovering from a network blip, or spending its
`MAX_RECONNECT_ATTEMPTS` budget still takes the desktop from
whoever holds it. One-sided, silent theft instead of a war is an
improvement, not a fix. The fix is to let both clients hold the
desktop at once.

### What is already ready for this

The platform seams were built multi-consumer, and this is the
reason the plan is tractable at all:

| Seam | Why N consumers already work |
|------|------------------------------|
| Damage | `ScreenSource::subscribe_damage` gives each subscriber its own pending region, starting as the whole desktop; `DamageHub` holds `Vec<Weak<Shared>>` (`platform/damage.rs`) |
| Capture | `capture` and `capture_all` are stateless reads |
| Cursor | `CursorSource::subscribe` returns a `watch::Receiver` |
| Clipboard | `Clipboard::changes` likewise; `set` is a queue |
| Audio | "Each open is a fresh capture, with a queue of its own" (`platform/mod.rs:712`) |
| Per-session state | The shadow, heat map, H.264 stream, ack window, mouse mode, metrics and session id are already owned per channel or per session |

Nothing in the server is process-global except the registry itself
and the platform handles every task shares.

### What is not ready

- **The registry holds one session.** `begin` replaces; `lookup`,
  `current_id` and `end` are written around a single `current`.
- **Nothing evicts a client that has gone.** `PING` goes out every
  30 s (`main_channel.rs:65`) and the `PONG` is recorded for
  round-trip statistics only (`server/channel.rs:466`). No
  deadline, no eviction. Today replacement is the only garbage
  collector, which is why the journal shows sessions of 11, 14 and
  15 hours ending only when someone else connected. With a bounded
  number of slots, a laptop that sleeps becomes a slot leak.
- **Three resources cannot be shared as they stand.** The desktop
  size (`server/agent.rs:648` turns a monitors config into
  `DisplayControl::set_size`, at `:717`), the keyboard lock state
  (`server/inputs.rs:456`, which merges what the channel holds with
  what the desktop has), and the clipboard.
- **Capture and encode are per session.** Two clients means two
  captures and two encodes of the same pixels; the shadows diverge
  by join time and ack window, so there is no free sharing.
- **The tests assume one session.** `ServerHandle::session()` and
  `session_id()` go through `current_id()` (`server/mod.rs:381`),
  and the replacement tests in `tests/{link,main_channel,inputs,
  display,agent,stream,x11}.rs` assert the one-at-a-time
  behaviour.

**Since this was written** (noted 2026-12-11, while phase 4 was
planned; the bullets above describe 2026-11-17 on purpose and are
left as they were). Phase 1 closed the first bullet: the registry
holds up to `--max-clients` sessions, three by default
(`andris/src/config.rs:40` and `:217`), with the cap enforced in
`SessionRegistry::begin` (`andris/src/server/session.rs:574`), and
closed the last: the rig drives several headless sessions at once
through `start_with_max_clients` (`andris/tests/support/mod.rs:147`).
Phase 2 closed the second: `--client-timeout`
(`andris/src/config.rs:231`, 90 s by default), waited on at
`andris/src/server/mod.rs:732`. Phase 3 answered the third, by
stating a rule for each of the three resources and enforcing the
one that needed it. The fourth bullet, capture and encode being per
session, is still true and is phase 4's subject.

### What the two-viewer semantics already are

`docs/xrdp.md:270-295` worked these questions out once already,
for the case of RDP and SPICE showing the same desktop at the same
time, and its answers carry over unchanged: one keyboard layout for
both, because the desktop owns it; lock keys follow whoever
synchronised last; a resize reaches the other viewer as a new
surface. This plan should reuse that reasoning and that page rather
than invent a second set of rules.

## Mission and problem statement

Let a bounded number of SPICE clients hold one X11 desktop at the
same time, so that the operator's laptop and his kasm session can
both be connected, and a client waking from sleep joins the desktop
instead of stealing it.

Specifically:

1. The session registry holds up to `--max-clients` sessions.
2. At capacity, the longest-quiet session is evicted with the
   existing farewell, so `--max-clients 1` is exactly today's
   behaviour.
3. A session whose client has stopped answering pings is evicted
   on a deadline, so a sleeping laptop does not hold a slot.
4. The desktop size, the lock keys and the clipboard have stated
   arbitration rules, consistent with `docs/xrdp.md`.
5. The cost of the second and third client is measured, and the
   duplication of capture and encode is either shared or
   explicitly deferred with numbers behind the decision.
6. The documentation reversal is complete: no page says andris
   serves one client at a time while another says it does not.
   **Met**, in phase 5 and the audit's findings together: phase 5
   gave the rules for a shared desktop one home in
   `docs/several-clients.md` and retired the commitment at
   `PLAN-x11-desktop.md:122`, and finding 2 fixed the one page its
   grep did not reach.

Not covered: multi-monitor, migration, per-client views of
different regions or sizes, read-only or view-only clients, any
form of per-client authorisation beyond the single ticket, and
Wayland. A second client authenticates with the same ticket as the
first and has the same powers; anyone who holds the ticket already
has the desktop's keyboard.

## Open questions

These need the operator's answer before the phase they belong to
is planned. Each carries a recommendation.

1. **What should `--max-clients` default to?** *Recommendation: 1.*
   It keeps the released behaviour for everyone who is not asking
   for this, makes the feature opt-in, and means phase 1 can land
   without changing what any existing deployment does. The
   operator sets 2 or 3 in `~/.config/andris/andris.env`.

   **Answered 2026-11-26: 3**, against the recommendation. The
   feature is therefore on by default, which has two consequences
   the phase plans carry. The documentation cannot lag behind the
   code until phase 5, because every page that promises one client
   is wrong the moment phase 1 lands, so phase 1 makes those
   sentences true. And the test rig pins the cap at 1 so that the
   suite which proves today's behaviour keeps proving it, with a
   test asserting that the shipped default is 3.
2. **At capacity, evict or refuse?** *Recommendation: evict the
   longest-quiet session*, with the `42ef302` farewell. It
   composes: at `--max-clients 1` the only session is always the
   longest-quiet one, so the current replace-on-connect behaviour
   falls out of the general rule rather than being a special case.
   Refusing instead would let one half-open session lock a
   legitimate client out until the liveness deadline fires.
   **Answered 2026-11-26: evict the longest-quiet session.**
3. **How is a resize arbitrated between clients of different
   sizes?** The candidates are last-asker-wins (today's behaviour,
   extended), first-client-owns-the-size, the largest bounding box,
   and refusing resizes whenever more than one client is connected.
   *Recommendation: refuse while more than one client is
   connected*, and tell the client why. Two clients of different
   window sizes otherwise fight over the RandR mode frame by frame,
   and a thrashing desktop is worse for both than a fixed one. This
   is the decision most likely to be argued with, and it is
   reversible in either direction.

   **Answered 2026-11-30: refuse while more than one client is
   connected**, as recommended, and the refusal reaches the client
   as a main-channel `NOTIFY`. This question first said to say so
   "in the `NOTIFY` andris already sends when a resize is refused";
   phase 3's survey found there is no such `NOTIFY` and that the
   eight-byte `VD_AGENT_REPLY` which is sent cannot carry a reason,
   so the phase sends one. Giving the too-frequent-resize refusal
   the same `NOTIFY` was offered at the same time and declined as
   wider than phase 3; it is in Future work.
4. **Is a shared capture in scope, or deferred on measurement?**
   *Recommendation: deferred until phase 4 has numbers.* One
   session on the dogfood display (2128x1264 when this was written;
   2032x1344 when phase 4's anchor run measured it on 2026-12-11,
   within 1.5% of the same area) costs about 3% of a
   core: the service instance that ran 08:30–20:02 on 2026-11-17
   consumed 21 min 59 s of CPU over 11 h 32 m, and the one before
   it 1 h 25 m over 46 h. If two clients cost 6% there is nothing
   to optimise; sharing the capture while keeping per-client
   shadows is a real piece of work and should not be bought
   speculatively.

   **Answered 2026-12-11: deferred, as recommended.** Phase 4's
   ceiling on what sharing could ever save, `(N-1) x per-session
   capture time` at three clients, measured **0.54% to 0.70% of a
   core** on the workload the anchor run chose for the rig -- a
   128x96 picture at 2 frames a second, picked to sit beside the real
   desktop's measured 1.4 fps and 53 kbit/s -- and **4.6% of a core**
   on the real desktop itself, over a 45 s window in which that
   desktop ran at about 10.9 fps because the run's own output was
   scrolling on it. At that desktop's median activity the same
   arithmetic gives about 0.2%. The threshold phase 4 committed to
   before measuring, 5% of a core sustained at three clients, was not
   crossed on any of them, so the shared capture path is not built
   and stays in Future work with these numbers against it.

   The ceiling cannot be compared with that threshold as it was
   written, because `capture` records wall time inside the call
   rather than CPU: on the real desktop the three sessions' capture
   time added to 6.9% of a core while the whole process used 5.4% of
   a core of CPU, so much of capture is waiting on the X server and
   not burning anything. It was weighed instead against that process
   CPU figure, which is what an operator actually spends. Three
   clients on the real desktop cost 5.4% of a core in all, and the
   rig's headline agrees closely at 5.9%. The marginal figure is
   about 1.6 points of a core a client, from the rig, where one, two
   and three clients were measured the same way in the same minutes;
   the real desktop implies a similar one or two points, but only by
   subtracting a systemd figure for an older release at a different
   geometry, so it corroborates rather than measures. Sharing capture would have to
   remove nearly everything andris does to save 5% of a core at that
   load, which no change to one seam can. Note too how 5% was
   calibrated: as "roughly the cost of one whole client" at the 3% a
   client this question assumed. A client measures 1.2 to 1.6 points,
   so the threshold as written asks sharing to buy back three or four
   clients' worth of machine rather than one, and on a quiet desktop
   it was never a test sharing could pass. So what decides this is the
   margin rather than the arithmetic: about an order of magnitude at
   the workload the anchor chose, and more than twenty times at the
   real desktop's median. Only a transiently busy moment on a real
   desktop came anywhere near the threshold, and it was still under
   it.

   The one measured ceiling that does exceed 5% is the rig at 640x480
   and 25 fps, 6.07% of a core of wall time. That picture sends
   15,828 kbit/s a client, three hundred times the real desktop's
   median of 53 kbit/s, and in 400 metrics intervals over six hours
   of ordinary use that desktop neither approached it nor created a
   video stream even once. It is the far end of the curve, not a
   desktop anyone runs, and the verdict does not rest on it.

   What would flip the answer, and what to look at before reopening
   this: a desktop that sustains a large repaint at a high frame rate
   as its normal state -- full-screen video or continuous animation,
   where per-session capture stays above roughly 250 ms in every 10 s
   interval -- or evidence that the wall time matters in its own
   right, because capture waiting on X is saturating the blocking
   pool rather than leaving it idle. Both are visible in the `fps`,
   `process cpu` and per-session capture figures on the metrics line.
   Note also that sharing only ever addresses capture: encode stays
   per session, and at every workload measured it is of the same
   order as capture, so a desktop whose cost turns out to be encode
   is not a case for this work. The figures and the method are in
   `docs/performance.md`.
5. **Does kerbside need to know?** Each kerbside connection to
   andris would be one more session, and kerbside's own limits on
   concurrent clients per console source are not yet read.

   **Answered 2026-11-26 while planning phase 1: no, and it needs
   no change.** Kerbside imposes no per-console client cap. Its
   only cap is `MAX_CONCURRENT_SESSIONS = 1000`, a coarse global
   semaphore on concurrently-handled secure connections
   (`rust/kerbside-proxy/src/main.rs:74-79`). Every "one client at
   a time" in its documentation describes the *backend* SPICE
   server's behaviour rather than a rule kerbside enforces --
   `docs/console-sources.md:256-258` and
   `docs/proxy-architecture.md:518-524` -- which is exactly the
   property this plan removes from andris. What that leaves is a
   cross-repository documentation debt for phase 5, and phase 5's
   survey found it both larger and milder than this answer first
   recorded. Seven places say it, not four:
   `docs/console-sources.md:256` and `:370`,
   `docs/proxy-architecture.md:523`, `docs/testing.md:1447`,
   `docs/use-cases/ovirt.md:124`,
   `docs/use-cases/proxmox.md:117-118` and `:326`, and
   `docs/direct-qemu-harness.md:294`. None of them is wrong today:
   kerbside has no andris console source, so each is a true
   statement about the hypervisor it reaches. Four of them
   generalise it to SPICE servers as a class, which andris is a
   counter-example to, so what phase 5 owes them is narrowing to
   name qemu's or the hypervisor's SPICE server, not reversal. See
   `PLAN-multi-client-phase-05-docs.md`, finding 5 and decision 7.

## Execution

Phases land in andris. Phase plans are written with `/next-phase`
as each phase comes up.

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. A registry of N sessions | PLAN-multi-client-phase-01-registry.md | Complete | dc460de |
| 2. Liveness and eviction | PLAN-multi-client-phase-02-liveness.md | Complete | f2b9f34 |
| 3. Arbitrating the unshareable | PLAN-multi-client-phase-03-arbitration.md | Complete | cd8fb72 |
| 4. The cost of a second client | PLAN-multi-client-phase-04-cost.md | Complete | ef0dced |
| 5. The documentation reversal | PLAN-multi-client-phase-05-docs.md | Complete | b8f76fd (#216), kerbside 9ac30ad (#872) |
| 6. Push audit | PLAN-multi-client-phase-06-push-audit.md | Complete | |

Phases 1, 2 and 3 turn on concurrency and protocol semantics and
should be planned at high effort. Phase 4 is measurement, and
phase 5 follows an established pattern; both can be planned at
medium effort.

Phase 6 records no merge commit, as a push audit does not: it closes
itself out. One pull request followed it, answering the nine findings
the audit raised -- see *Items deferred from the push audit*, where
each carries its answer. The plan is complete with that.

### Phase 1: A registry of N sessions

Turn `RegistryState.current` into a map of live sessions, add
`--max-clients` (default per open question 1), and make the
at-capacity policy the eviction of the longest-quiet session
through the existing farewell path. `lookup` searches every live
session, so a secondary channel finds its own; `end` and `close`
iterate.

The session-replacement machinery is kept, not deleted: `replaced`,
`replaced_by`, `secondary_channels_closed` and `FAREWELL_TIMEOUT`
become the at-capacity path rather than the every-connection path.

`ServerHandle` grows a `sessions()` accessor; `session()` and
`session_id()` stay as "the only session, or panic if there are
several". The phase plan settled this once the count was checked:
there are 32 such call sites, not the ~65 first written here, and
**every one is in `andris/tests/`** -- `andris/src/` has none, so
there is no production helper to leave wrong by construction. The
22 further `conn.session()` calls are
`ChannelContext::session()`, a different method that this plan
does not touch.

Tests cover two sessions coexisting, each with its own channel of
a given type, each seeing damage; a secondary channel naming the
wrong session; and the at-capacity eviction choosing the right
victim. Open question 5's reading of kerbside was done while
planning the phase rather than in it, and is answered above.

Two things this section did not know, found by the phase's survey.
**Nothing records when a session last heard from its client**, so
the longest-quiet rule has no quantity to compare: the `PONG`
handler records a round-trip duration, not an instant
(`server/channel.rs:483-499` into `server/stats.rs:117-131`). The
phase adds that stamp, which is the one piece of phase 2's
mechanism it needs. And **session ids are unique only against the
session being replaced** (`server/session.rs:392-400`), which with
N live sessions would let `lookup` hand a secondary channel the
wrong session.

Definition of done includes: at `--max-clients 1`, the existing
test suite passes unchanged.

### Phase 2: Liveness and eviction

Add a deadline (`--client-timeout`, a small multiple of the 30 s
`PING_INTERVAL`) and end a session that misses it. This is the one
genuinely new mechanism in the plan.

The risk runs one way: evicting a live client on a slow link is
worse than holding a dead slot a little longer, because the dead
slot is merely waste while the eviction is a visible fault. So the
default must be generous.

Three things this section asked for turned out to be already done
or wrongly aimed, found by phase 2's survey and corrected here.

**The stamp already exists, and measures more than this section
asked for.** It said to "record when each session's main channel
last heard a `PONG`". Phase 1 shipped `Session::heard()` and
`quiet_for()` (`server/session.rs:261-280`), stamped at
`server/channel.rs:456`, which is the one point every message on
every channel of the session passes through. Phase 2 adds a
deadline to an existing quantity rather than recording a new one.

**What counts as alive is settled, not open.** This section asked
the phase plan to be explicit about whether a `PONG`, any message
or an ack counts. Phase 1 answered it in `Session::heard`'s own
doc comment: any message counts, down to the `PONG`, which is the
most generous reading and the one this section wanted.
`docs/running.md:405-407` states it.

**The eviction belongs in the session-summary line, not the
metrics line.** This section asked for it to be "counted in the
metrics line that `main_channel.rs` already emits". That line is
`Reporter::interval_line`, which emits nothing unless a frame was
sent in the interval (`server/stats.rs:479-481`), so an abandoned
client on a static desktop could be evicted without a line at
all; and it reports rates over an interval, where an eviction
happens once. `SessionSummary`'s drop line
(`main_channel.rs:119-132`) already logs once per session, with
`replaced_by` and `closed_first`, and is the right home. The
eviction is logged there with the session, the peer and how long
it had been quiet, as this section asked.

### Phase 3: Arbitrating the unshareable

Decide and implement the three arbitration rules, per open
question 3 and `docs/xrdp.md:270-295`:

- **Desktop size.** Per the recommendation, refused while more than
  one client is connected, and the client is told why.
- **Lock keys.** Already "whoever synchronised last"; the phase
  confirms that N clients do not fight.
- **Clipboard.** The desktop's text is offered to every session;
  a client's text goes to the desktop last-setter-wins. There are
  N agents once there are N main channels, so the phase must check
  that N agents cannot loop text between each other.

Input from several clients interleaves in the platform's queue by
arrival, which is the same thing that already happens between RDP
and SPICE, and is documented rather than changed. That is true by
construction: there is one `input: Arc<dyn InputSink>` on the
platform (`platform/mod.rs:758`) and every session injects into it.

Three things this section assumed were found untrue by phase 3's
survey, and are corrected here.

**There is no refusal `NOTIFY` to put a reason in.** This section
said to refuse "with the reason in the existing refusal `NOTIFY`".
Andris sends one `NOTIFY` and it is the replaced-client farewell
(`server/main_channel.rs:280`). A refused resize sends
`VD_AGENT_REPLY` with `VD_AGENT_ERROR`, which is eight bytes of
reply type and error code and cannot carry a reason, and logs the
reason server-side only. So the phase sends a `NOTIFY` of its own.
That is new behaviour but not a new message type: kerbside's
allowlist already passes `NOTIFY` on every channel
(`rust/kerbside-proxy/src/allowlist.rs:46-51`), and ryll already
turns one into a user-visible notification.

**ryll#517 is fixed, and a page of ours still describes it.** This
section asked the phase to confirm the lock keys "given ryll repeats
its lock state on an idle inputs channel". It no longer does: the
issue closed on 2026-10-13, before this plan was written, and the
fix is in the revision andris pins. So two ryll clients cannot fight
over the locks, because neither repeats anything -- and
`docs/xrdp.md` states the withdrawn behaviour as current, which the
phase corrects.

**The clipboard cannot loop, and one line is why.** `offer` records
the text in `last_crossed` as it offers it
(`server/agent.rs:1021`), not only when a client sends text in, so
an agent suppresses an echo of text it offered as well as of text it
was given. What the phase owes is therefore a test that fails when
that line goes, rather than a mechanism.

### Phase 4: The cost of a second client

Measure one, two and three clients against the dogfood display,
and compare with the ~3% of a core per client recorded in open
question 4. Add a two-client lane to `scripts/e2e.sh`.

**Corrected 2026-12-11, while phase 4 was planned.** This section
said the two-client e2e lane was "also what phase 3's arbitration
rules need in order to be tested end to end". Phase 3 tested them
in process instead (`andris/tests/multi_client.rs`), so the lane
needs its own justification, which
[phase 4's plan](/components/andris/plans/PLAN-multi-client-phase-04-cost/) gives it. The
section also assumed the measurement was a matter of running
clients and reading a number: andris cannot measure CPU or memory
at all -- no `getrusage`, no read of `/proc/self/stat`, no
criterion bench, no soak harness, no control socket -- so phase 4
has to build the instrument before it can take the measurement.
The per-session `capture` and `encode` totals it needs for the
shared-capture question are, however, already recorded
(`andris/src/server/stats.rs:144-151`); only the mean is printed.

Then decide whether a shared capture — one capture per frame
feeding N encoders, each keeping its own shadow — is worth
building, and either build it or record the numbers and defer it to
Future work. A deferral with measurements behind it is a result.

### Phase 5: The documentation reversal

Planned in
[PLAN-multi-client-phase-05-docs.md](/components/andris/plans/PLAN-multi-client-phase-05-docs/).

Phase 1 already made the eight places in the table above say
something true, because a default of 3 left them wrong the moment
it landed: the design commitment is now a bounded number of
clients, three by default, rather than one client. Phase 5's
survey checked all eight against the tree and found every one of
them still true after phases 2 to 4, and no two live pages
contradicting each other.

What that leaves is where the rules live rather than whether they
are right. The arbitration rules are stated across four sections
of `docs/running.md` -- the cap and the eviction under a heading
about listeners and TLS -- and the lock-key rule only in
`docs/xrdp.md`, framed as RDP beside SPICE. The phase gives them
one home, `docs/several-clients.md`, by moving them there rather
than restating them. It also retires the commitment at
`PLAN-x11-desktop.md:122`, which this plan reverses and which the
cross-reference at `:125` already says it reverses, and the
Future work entry at `:1019` that this plan has shipped; and it
narrows kerbside's seven general claims (open question 5).

`ARCHITECTURE.md` does **not** change for the shape of the system:
phases 1 to 3 already edited the session-registry row and the
design commitment, and both say the right thing. What it gains is
a link to the new page. `AGENTS.md` does not change: no convention
did.

### Phase 6: Push audit

Planned in [PLAN-multi-client-phase-06-push-audit.md](/components/andris/plans/PLAN-multi-client-phase-06-push-audit/).

Run `PUSH-AUDIT.md` over the merge commits recorded in the `Merged`
column for every phase above. Those are five merge commits, each read
against its first parent, together 45 distinct paths and +8,957 /
-954: `dc460de` (#118), `f2b9f34` (#123), `cd8fb72` (#129), `ef0dced`
(#165) and `b8f76fd` (#216). Phase 5 also landed in kerbside as
`9ac30ad` (#872); the `plan-push-audit-phase` block would have that
audited in its own pull request and cited here, which did not happen,
so phase 6 reviews it directly and records that the citation route was
missed.

This phase records no `Merged` cell of its own: it closes itself out
in its own pull request, and the plan reaches `Complete` only once the
findings it raises are resolved or declined in writing.

The audit ran on 2026-12-22 (AEDT). Its six slices were proved to
partition the whole range exactly before anything was read:

| Slice | Paths | Added | Removed |
|---|---|---|---|
| `andris/src/server` | 9 | 1,630 | 187 |
| `andris/src` outside server and platform | 2 | 249 | 6 |
| `andris/tests` | 9 | 1,748 | 304 |
| `scripts`, `tools`, `Makefile`, `.github`, pre-commit | 7 | 1,189 | 213 |
| Markdown outside `docs/plans` | 10 | 733 | 150 |
| `docs/plans` | 8 | 3,408 | 94 |
| **Whole range** | **45** | **8,957** | **954** |

`andris/src/platform` contributes nothing to the range: five phases of
this work changed the server, the tests and the harness and never
reached a platform backend.

One gap in the range is recorded rather than hidden. The cross-client
clipboard -- `Session::cross`, the per-session mailbox and the
`last_crossed` comparison -- reached `develop` through #135 and #152,
which are standalone pull requests rather than phases of this plan, and
so are outside the `Merged` column and outside this audit. Both carried
an automated review of their own. `docs/several-clients.md` states the
crossing rule as a rule of this feature, so a reader could reasonably
assume the audit covered it; it did not.

## Agent guidance

### Execution model

All implementation is done by sub-agents briefed from the phase
plans, never in the management session. The management session
plans, reviews the actual diffs and commits.

### Planning effort

This master plan was written at high effort. Phases 1, 2 and 3
turn on concurrency and protocol semantics and should be planned at
high effort; phases 4 and 5 can be planned at medium effort.

### Management session review checklist

- [ ] `pre-commit run --all-files` passes.
- [ ] `make lint` and `make test` pass (cargo runs in Docker,
      never on the host).
- [ ] Andris emits no message type absent from ryll's
      `logging::message_names` tables.
- [ ] No code was translated from x11spice or spice-server.
- [ ] At `--max-clients 1`, behaviour is indistinguishable from
      the behaviour before the phase.

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* The code passes `pre-commit run --all-files`.
* `make lint` and `make test` pass. Cargo runs inside Docker,
  never on the host.
* Two ryll clients hold the dogfood desktop at once, each with its
  own cursor, clipboard and sound, and neither displaces the
  other.
* A client that is suspended and never returns is evicted on the
  deadline, and its slot is free.
* At `--max-clients 1`, andris behaves as it did before this plan,
  and the test suite that proved that still passes.
* The cost of each additional client is written down as a measured
  number, not an estimate. **Met.** `docs/performance.md` carries
  it, for a named machine and date: about 1.6 points of a core a
  client on the rig's headline picture, one or two on a real
  desktop, with roughly 10 MB of RSS a client, the spread across
  three runs at each client count, and a curve showing how the
  figure rises with how much of the desktop changes. It is
  repeatable rather than a one-off: `scripts/client-cost.sh`
  produces it, and the `process cpu`, `rss` and `clients` fields on
  andris's metrics line produce it again on any desktop.
* Every SPICE message type andris sends is named in ryll's
  `logging::message_names`, so kerbside will accept it.
* No code was translated from x11spice or spice-server.
* No page of documentation says andris serves one client at a time
  while another says it does not. **Met**, but not in phase 5 alone:
  the push audit found `docs/reading-guide.md:242` still saying, in
  the present tense, "The `SessionRegistry` holds the one current
  `Session`. Look at the single-client replacement", which
  contradicted `docs/several-clients.md`. Phase 5's evidence was a
  grep over three fixed phrasings -- "one client at a time", "one
  client is served", "one session at a time" -- and that paragraph
  said the same thing in none of those words; phase 5 edited two
  other lines of the same file without noticing it. The rest of phase
  5's claim held: every page naming the cap's default says three, and
  each rule is stated in `docs/several-clients.md` and reached from
  the others by a link. `docs/plans/` is out of scope on purpose -- a
  phase plan records what was true when it ran. The commands and
  their output are in
  [PLAN-multi-client-phase-05-docs.md](/components/andris/plans/PLAN-multi-client-phase-05-docs/).
  Finding 2 of this plan's audit-findings pull request rewrote the
  paragraph, so the criterion holds again. The lesson is the audit's
  rather than phase 5's: a grep over fixed phrasings proves only that
  those phrasings are gone.

### Items deferred from the push audit

Phase 6 ran `PUSH-AUDIT.md` over the whole plan on 2026-12-22. Wave 1
passed clean -- `pre-commit run --all-files`, `make lint` and
`make test`, the last with 795 tests across 18 suites and no failures,
including the #215 assertion that has flaked under load. Wave 2's
mechanical scan found no `TODO`, `FIXME`, `HACK` or `XXX`, no new
`unsafe` and no new `dead_code` allow, and all four of this
repository's style invariants hold: `NOTIFY` and `DISCONNECTING` are
both named in ryll's `logging::message_names` at the pinned revision,
nothing depends on `shakenfist-spice-renderer`, platform concerns stay
behind their traits, and no field changed units without a rename. The
citation grep found no `phase N` or `PLAN-` reference outside
`docs/plans/`.

The findings below landed as their own pull request against `develop`,
after phase 6 merged. The plan is not complete until each is fixed or
declined in writing here, and each carries its answer beneath it.

**1. `andris/src/server/stats.rs:1321-1325` fails on any non-Linux
build.** `a_session_snapshot_carries_the_process_figures` asserts
`snapshot.process_cpu_us.is_some()` with no target gate, while the
resident-set assertion directly below it is wrapped in
`#[cfg(target_os = "linux")]`. `process.rs:33-36` returns `None` for
`cpu_time()` off Linux, so the assertion is false everywhere else. CI
builds only Linux, so nothing catches it; the first person to build
for another target under
[PLAN-cross-platform.md](/components/andris/plans/PLAN-cross-platform/) meets a failure that
has nothing to do with their change. Phase 4 added the process
figures, so this is a finding against this plan rather than a
pre-existing fault. **Fix:** gate the assertion as its neighbour is.

**Fixed.** Both figures are now asserted under Linux and asserted to
be absent off it, so the test states `process.rs`'s contract on every
target instead of asserting nothing on most of them.

**2. `docs/reading-guide.md:242` describes single-client behaviour as
current.** It says "The `SessionRegistry` holds the one current
`Session`. Look at the single-client replacement", and says nothing of
the cap or the quiet-client deadline. This is what falsifies success
criterion 6 above. **Fix:** rewrite the paragraph for a registry of up
to `--max-clients` sessions, and link `docs/several-clients.md`.

**Fixed**, and success criterion 6 is met again. The paragraph now
describes the live sessions, `lookup()` searching all of them, the
at-capacity eviction and the `--client-timeout` deadline that ends a
session by cancel rather than with the farewell, and links
`docs/several-clients.md` for the rules.

**3. `docs/several-clients.md`, three wording defects.** Its clipboard
section says "Two limits are worth knowing" and is followed by three
paragraphs, the third having been moved in during phase 5;
`docs/running.md:686` repeats the count when it points here. Its size
section calls the desktop's size "fixed" without the exception at
`andris/src/server/agent.rs:1030-1049`, where a size that cannot be
read lets a resize through. Its first section justifies the tie-break
with "so a client is never evicted the moment it arrives", which does
not follow: an arriving session is not in the live set when the victim
is chosen (`session.rs:575-593` pushes it afterwards), so it could
never be a candidate, and the tie-break only decides between sessions
already there. The rule is right; the reason given for it is not.
**Fix:** correct all three.

**Fixed**, with a fourth the audit missed: the same false reason sat
in `longest_quiet`'s doc comment, so correcting only the page would
have left the code contradicting it. The reason is now what the rule
decides -- of two clients heard from equally recently, the newer keeps
its slot.

**4. `docs/performance.md` carries four loose figures.** The "ten
times" comparison at line 15 is 5.6x at one client and 7.6x at three
by the curve table's own numbers, and only the marginal per-client
comparison approaches ten; "7 to 10 MB" a client at line 17 sits
beside "about 10 MB" in the Choosing section; the 640x480 marginal is
"between 12 and 17" at line 180 and "13 to 17" at line 208; and the
Method section lists four commands for a six-row table, so the
256x192 at 5 fps and 320x240 at 25 fps rows cannot be reproduced.
Every cell named as run has a result and every unrun item is named as
such, and the arithmetic for the ceilings, marginals, the 6.9% wall
time and the 16x bandwidth ratio checks out. **Fix:** reconcile the
four.

**Fixed**, and a fifth with them: reconciling the "ten times" claim
exposed the same paragraph rounding the headline marginal to "about
2" where the page twice says 1.6. No measured number was changed to
make a sentence work; where prose and table disagreed, the table won.

**5. The registry is passed where only a count is wanted.**
`ChannelContext`, `Agent::new` and `SessionSummary::new` each take the
whole `SessionRegistry` and, in three copies of one comment, promise
to read it only through `len()`. Each copy has `begin`, `end` and
`close` within reach, and `agent.rs:1364` already calls
`registry.sessions()`, so the promise is already broken. **Fix:** pass
a count handle, so the rule is enforced by the type rather than by a
comment repeated three times.

**Fixed, with the finding corrected.** There were two such sites, not
three: `agent.rs:412-414` says plainly that it reads `sessions()` to
hand the other clients text this one copied, and does, so its comment
promises nothing it breaks and `Agent` genuinely needs the registry.
`ClientCount` is a handle over the registry exposing the count alone;
`ChannelContext` and `SessionSummary` take it, and the main channel --
the one handler whose agent reaches the other sessions -- is handed
the registry explicitly by a closure at the single dispatch site,
`drive` already taking an `FnOnce`. `metrics.rs:418` also reads only
the count and is deliberately left: changing it reaches into tests
that build a registry directly, for no gain this finding asks for.

**6. `andris/src/server/channel.rs` is three lines under the size
ratchet**, at 1,497 of 1,500, with `AckWindow` and `round_trip` the
obvious seam. The next change to it fails the hook. `agent.rs` is
2,284 lines and `config.rs` 1,613, both already in the baseline, with
seams the code itself names -- the clipboard bridge, resize policy and
flow control in the first, the private-file and ticket helpers in the
second. **Fix or decline:** splitting is real work and nothing is
broken today; a decision is owed either way.

**Decided: split. Already done, by somebody else, within the day.**
Mikal chose the split over declining it. By the time this pull request
came to do it, `channel.rs` had become `channel/mod.rs` at 694 lines:
[#223](https://github.com/shakenfist/andris/pull/223) lifted the ack
window into `channel/ack.rs` (`80748db`) and the tests into
`channel/tests.rs` (`41abc5c`) on 2026-12-23, because its own change to
the file hit the ratchet -- which is precisely what this finding
predicted would happen next, a day before it did. What is left of the
seam is `round_trip` and `MAX_PLAUSIBLE_RTT`, about ten lines of `PONG`
handling that is not ack-window code; moving them would shrink nothing
and would be a different split from the one named here, so it is not
done. `agent.rs` at 2,284 lines and `config.rs` at 1,613 stay in the
baseline with their seams recorded above.

**7. Test gaps at four decision points.** Every rule this plan states
has a test beneath it, and the eviction tie is pinned by
`at_capacity_the_newest_session_is_not_evicted` under a paused clock,
so it would fail if the comparison became `>=`. What is missing: the
held-key release at eviction is covered only by a single-session unit
test, never end to end with a second client taking the desktop, and
never for a timed-out session, which ends by cancel with no `replace`;
`andris/tests/liveness.rs` pins `max_clients = 1` in every constructor
but one, so nothing shows one session timing out while another stays
live; the shipped default of three never runs with three live clients
and a fourth arriving; and `the_slot_a_timed_out_session_held_is_free`
asserts the *absence* of a log string in a registry that is already
empty, which would keep passing if the message were reworded. All four
are testable on CI. **Fix:** add the cases.

**Fixed.** Four cases, and the weak one rewritten. A client evicted at
capacity now has its held key and button released while the other
client goes on typing, which is also what proves the right session was
taken; a timed-out session releases them too, down the cancel path
that has no `replace` and that nothing covered; one session times out
while another, answering its pings, keeps the desktop and is shown
usable afterwards rather than merely still listed; and the shipped
default runs with three live clients and a fourth arriving, sized by
`DEFAULT_MAX_CLIENTS` with a premise assertion, so moving the default
fails here loudly instead of quietly ceasing to test eviction.
`the_slot_a_timed_out_session_held_is_free` reads the two sessions'
state instead of the absence of a log line. The rig gained
`start_with_max_clients_and_timeout`, there being no constructor that
set both, and the three test binaries that press keys now share
`support/input.rs` rather than carrying three copies of `key` and
`send_key`. 813 tests pass; 795 passed before the #223 split and
these four cases.

These are guard tests, and no mutation run has confirmed that each
fails when the rule beneath it breaks: the breaking change for each was
named by reading the code, not by running it. `mutation-check` over
the four is the honest next step if their value is ever doubted.

**8. Two properties of the eviction model that are design, not
defect, and are Mikal's to rule on.** First: a client is evicted on
the measure it controls least. `channel.rs:539` stamps `heard()`
before a message is classified -- deliberately, because stamping in
the handlers would miss every `PONG`, which is all an idle client
sends -- so any well-framed message resets the measure. A client that
chatters is never the quietest, while a person watching a static
desktop answers only `PING` every 30 seconds, so a client that wants
the desktop can take it and keep taking it. All clients share one
ticket, so nothing makes this self-harm. Second: nothing sets
`SO_KEEPALIVE` or `TCP_USER_TIMEOUT` anywhere in `andris/src/` --
`mod.rs:659` sets only `set_nodelay` -- so `--client-timeout` is the
only thing that reclaims a slot from a half-open connection, and
`--client-timeout 0` holds such a slot until restart while its help
text says only that it "disables the deadline". ryll#810 opens two
connections per reconnect attempt, so the one spare slot that
`DEFAULT_MAX_CLIENTS` reasons for is one short of known client
behaviour. Neither is a fault in what the phases built; both are
consequences of the model those phases chose, and they were not
visible while andris served one client.

**Ruled on by Mikal: the first accepted as design, the second split in
two.** The eviction measure stands as it is. Every client presents the
same ticket, so a client that games quietness to keep taking the
desktop is one of the operator's own, and the cost falls on the person
running both -- there is no second trust domain for the measure to
protect. Stamping `heard()` before classification is what makes a
`PONG` count, and a measure that ignored the only message an idle
client sends would evict the quiet watcher in favour of the chatterer,
which is worse.

The second is now two things. `--client-timeout 0`'s help text said
only that it "disables the deadline"; it now says that nothing else
frees a slot held by a dead connection, so 0 holds that slot until
andris restarts. That is a factual gap in user-facing help and is
fixed here. Setting `SO_KEEPALIVE` or `TCP_USER_TIMEOUT` is new
behaviour and wants its own testing, so it is filed as
[#224](https://github.com/shakenfist/andris/issues/224) rather than
done in a findings pull request.

**9. The cross-client clipboard was not audited.** It is outside the
range, for the reason in the phase 6 section. Reading the current
`agent.rs` rather than the patch, its loop-breaking is as documented
-- one remembered text per session, compared after line-ending
normalisation, the sender skipped by id, each crossing bounded by
`MAX_CLIPBOARD_TEXT` -- but that is not a verdict reached by this
audit. **Decision owed:** audit #135 and #152 in a pull request of
their own, or accept their own automated reviews as sufficient and
record that.

**Decided by Mikal: their own reviews stand.** #135 and #152 keep the
automated reviews they landed with, and this is the record of that
decision. What the audit does contribute is a reading of the current
`agent.rs` rather than of those diffs: the loop-breaking is as
documented. The thing to be clear about is what that is not -- nobody
has read those two changes as a diff with the audit's checklist, and
if the cross-client clipboard is ever suspected, that is the first
gap to close.

### Documentation index maintenance

This plan has a row in the *Master plans* table of
`docs/plans/index.md`, added when it was created. Each phase plan
is linked from that row as it is written, and the status column
reaches `Complete` when every phase has, including the push audit
and every finding it raises.

### Future work

- **A shared capture path** -- one capture per frame feeding N
  encoders, each keeping its own shadow. Deferred on 2026-12-11 by
  phase 4's measurements, which is a result and not a
  postponement. The ceiling on what sharing could save,
  `(N-1) x per-session capture time` at three clients, is 0.54% to
  0.70% of a core on a rig workload matched to a real desktop, 4.6%
  on the real desktop during a busier-than-median 45 s window, and
  about 0.2% at that desktop's median; the threshold phase 4 set
  before measuring was 5% of a core sustained at three clients.
  Those figures are wall time inside the capture call rather than
  CPU, and three clients cost the whole process only 5.4% of a
  core, so there is no 5% of CPU there to win. What would change
  the answer is a desktop that sustains a large repaint at a high
  frame rate as its normal state -- the rig reaches a 6.07% ceiling
  at 640x480 and 25 fps, at three hundred times a real desktop's
  median bandwidth -- or a blocking pool starved by the wall time
  capture spends waiting on X. The numbers and the method are in
  `docs/performance.md`; open question 4 has the reasoning.
- **Per-client views.** Different clients seeing different sizes
  of the desktop would remove the resize arbitration problem
  rather than managing it, and is a much larger piece of work:
  scaling, or a per-client surface.
- **View-only clients.** A second ticket that grants the display
  and cursor channels but not inputs. This is the natural next
  question once several people, rather than one operator's two
  machines, can connect.
- **Volume and mute**, which the audio phase of the X11 desktop
  plan left unforwarded, and which several clients make more
  visible.
- **Telling the client why a throttled resize was refused.** Phase
  3 gives the more-than-one-client refusal a `NOTIFY` and leaves
  the too-frequent-resize refusal silent, which was a deliberate
  narrowing on 2026-11-30. Once the mechanism exists, giving it to
  the other caller is small, and leaving one of two refusal paths
  mute is the kind of inconsistency a reader will trip over.
- **Restoring the remaining client's size when another leaves.**
  Phase 3 leaves the desktop at whatever size it had, because
  nothing remembers a client's requested geometry and the registry
  cannot signal that a session went. A client fixes it on its next
  window event, and until then the desktop is a size nobody asked
  for.
- **Clipboard text crossing from one client to another**,
  [shakenfist/andris#128](https://github.com/shakenfist/andris/issues/128),
  found while phase 3 confirmed the clipboard rules. Text copied in
  one client reached the desktop but not the other client, because
  andris is not told about text it set itself -- the platform
  clipboard's documented contract, which both backends implement
  deliberately. Fixing it meant an agent offering inbound text to
  the other sessions directly, keeping the echo suppression that
  stops N agents looping, so it was a mechanism rather than a
  repair and was out of phase 3's scope. Since fixed outside this
  plan, in a themed batch of clipboard fixes: each session now has a
  mailbox of text the other clients copied. A client that connects
  after a copy is still not offered that text, which is the limit
  that remains.

### Bugs fixed during this work

Both were found while diagnosing the 2026-11-17 incident, and both
were filed on 2026-11-26 while phase 1 was planned, as this section
asked:

- **ryll connects twice per reconnect attempt.** Each attempt in
  the journal arrives as two connections about 1.0–1.1 s apart; the
  first gets one full-screen frame, acks nothing, and is displaced
  by the second. Under one-client-at-a-time this is invisible
  noise. With a cap it is not: a client that takes two slots per
  attempt would fill `--max-clients 2` by itself and lock the
  other machine out. Filed as ryll#810, with the 1 s first
  backoff step in `ryll/src/reconnect_policy.rs:22` offered as a
  lead. A prerequisite for trusting a raised cap rather than for
  phase 1's code -- and live from phase 1, since the default is 3.
- **`v0.1.0` predates the farewell.** The only release was built
  2026-10-19 and `42ef302` landed 2026-10-25, so every
  `pipx install andris` has the behaviour that caused the incident.
  Filed as #116: a release, or a note in `docs/running.md`, so
  that the next person to install it does not debug what is
  already fixed. **Open again.** Release 0.2.0 was cut on 2026-12-10
  (`7ee97a4`) and carries `42ef302`, but it was never tagged or
  published to PyPI, and the version bump was reverted (#196) so the
  release can be proposed again from current `develop`. The newest
  installable andris is still 0.1.0. Close this when a release
  carrying the farewell reaches PyPI; 0.2.0 is unpublished, so the
  next release may still take that number.

Phase 6's audit looked for anything else five phases had fixed and
found nothing to add here: the plan's work was building the feature,
not repairing faults, and the two entries above remain the whole list.
What it found instead is in *Items deferred from the push audit*.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
