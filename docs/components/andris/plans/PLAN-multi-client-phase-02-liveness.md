# Phase 2: Liveness and eviction

Give a session a deadline. A client that has not been heard from
for `--client-timeout` loses its session, so a laptop that sleeps
does not hold a slot until someone else wants it.

Master plan:
[PLAN-multi-client.md](/components/andris/plans/PLAN-multi-client/), phase 2 of six.

**Planning effort: high.** The master plan assigns high effort to
phases 1, 2 and 3, and calls this phase "the one genuinely new
mechanism in the plan". It also notes that the risk runs one way:
evicting a live client on a slow link is a visible fault, while
holding a dead slot a little longer is only waste.

## Scope

In scope:

- `--client-timeout SECONDS`, the longest a session may go unheard
  from before it ends. Default 90, three `PING_INTERVAL`s. Zero
  disables the deadline.
- A session that passes the deadline ends, closing its channels,
  with no farewell.
- The reason is recorded on the session and appears in the
  session-summary log line, beside `replaced_by` and
  `closed_first`.
- The test rig pins "no deadline", and gains a constructor that
  sets a short one.

Out of scope, and why:

- **The stamp itself** -- phase 1 shipped it. `Session::heard()`
  and `quiet_for()` already exist and are already stamped from the
  one place every message on every channel passes (survey finding
  1). This phase adds a deadline to an existing quantity.
- **What counts as alive** -- phase 1 answered it: any message,
  down to the `PONG` (survey finding 2). The master plan asked
  this phase to settle it; it is settled, and this phase documents
  it rather than choosing again.
- **Arbitrating the desktop size, lock keys and clipboard** --
  phase 3.
- **Sharing capture and encode** -- phase 4, on measurements.
- **The `docs/` page on sharing a desktop** -- phase 5. This phase
  extends the connection-limits section that phase 1 wrote; it
  does not start the new page.
- **Fixing ryll's double connect** -- ryll#810. This phase's
  deadline does not reclaim a leaked connection that still answers
  pings, and cannot: see decision 3 and the second risk.
- **Reclaiming a session whose socket has gone but whose client
  never spoke** -- already covered. A closed socket ends the
  channel through `next_event`'s zero-length read
  (`server/channel.rs:471-483`), which ends the session through
  `EndSessionOnDrop`. The deadline is for a client that is gone
  without its socket noticing.

## What the survey found

The master plan's phase 2 section was written on 2026-11-17,
before phase 1 was planned or executed. Verified against `develop`
at `1da9409`.

Correct as written:

| Claim | Where |
|-------|-------|
| `PING` goes out every 30 s | `PING_INTERVAL`, `server/main_channel.rs:65` |
| `--client-timeout` does not exist | absent from `src/` and `docs/` |
| The eviction should log the session, the peer and how long it had been quiet | `begin`'s at-capacity log already does exactly that (`server/session.rs:534-541`), and is the line to mirror |
| This is the one genuinely new mechanism | nothing in `src/` reads `quiet_for()` outside `longest_quiet` (`session.rs:453`) |

Five things the section gets wrong or does not know.

### 1. The stamp exists, and it is broader than the section describes

The section asks this phase to "record when each session's main
channel last heard a `PONG`". Phase 1 shipped that and more:
`Session::last_heard` with `heard()` and `quiet_for()`
(`server/session.rs:160-165`, `:261-280`), stamped at
`server/channel.rs:456` inside `ChannelConn::next_event`,
immediately after a message is taken off the buffer and before
`handle_common` classifies it. That is the one point every message
on every channel of the session passes through -- not the main
channel, and not only `PONG`.

So the quantity this phase needs is already there, measured more
generously than the section imagined. What is missing is only the
deadline.

### 2. "What counts as alive" is answered, not open

The section says "the phase plan must therefore be explicit about
what counts as alive -- a `PONG`, or any message, or an ack". It
is already explicit, in `Session::heard`'s own doc comment
(`session.rs:261-266`):

> Any message counts, down to the `PONG` answering andris's own
> `PING`, which is the most generous reading of a client still
> being there: a client whose user is looking at an unchanging
> desktop sends nothing else, and must not look abandoned for it.

`docs/running.md:405-407` states the same rule for eviction at
capacity. The master plan asked for the most generous reading and
phase 1 shipped it. This phase inherits it, and decision 2 records
that it did not get to choose.

### 3. The metrics line is the wrong home for the eviction

The section says the eviction is "counted in the metrics line that
`main_channel.rs` already emits". Two things make that the wrong
mechanism.

That line is `Reporter::interval_line`
(`server/stats.rs:581-585`), which returns `None` unless
`delta.has_frames()` (`:479-481`) -- a frame, refresh, stream
frame or audio frame in the interval. An abandoned client watching
a static desktop generates none, so the interval in which it is
evicted may log no line at all. The one event that must be visible
would be reported only when something else happened too.

It is also the wrong shape. `interval_line` reports rates over an
interval; an eviction happens once, at the end of a session. A
field added to `StatsSnapshot` has to be written into five places
-- the struct, `snapshot()`, `StatsSnapshot`, the `since!`
invocation and `summary()` -- and `stats.rs`'s own tests
(`SUMMARISED` at `:618-645`, and `snapshot_fields` reading the
`Debug` output) assert that `summary()` names every field. A
once-per-session fact would be forced into a twenty-six-field
format string of rates.

The right home is the line `SessionSummary` already logs once when
the main channel's task ends, however it ends
(`main_channel.rs:119-132`), which already carries `replaced_by`
and `closed_first` for exactly this purpose. Corrected in the
master plan as part of this phase's planning commit.

### 4. There is already a place for the deadline to live

`serve_channel`'s `ServedChannel::Main` arm
(`server/mod.rs:737-760`) is already a `tokio::select!` racing
`drive(ctx, conn, main_channel::run)` against an `overdue` future
that implements `FAREWELL_TIMEOUT`. A second arm there is the
whole mechanism:

- The main channel's task already *is* the session's lifetime.
  `main_channel.rs:30-33` says so: "Its task lives exactly as long
  as the session does: a session ends when its main channel does".
- `EndSessionOnDrop` (`server/mod.rs:687-696`) already calls
  `registry.end(&session)` when that task's guard drops, so the
  arm needs no access to the registry.
- `ChannelContext` (`server/channel.rs:107-119`) does not hold the
  registry, and with this arm it does not need to.

So no sweeper task over `registry.sessions()`, no new interval
constant, and no lifecycle policy inside `serve_reporting`'s
protocol loop.

### 5. The integration tests cannot pause time

`#[tokio::test(start_paused = true)]` appears seven times, every
one of them a unit test inside `andris/src/`
(`server/session.rs:732`, `:896`, `:927`,
`server/channel.rs:716`, `platform/synthetic/tone.rs:249`, `:283`,
`:296`). There is none in `andris/tests/`, whose rig starts a real
server and talks to it over real sockets, where paused time would
stall the reads.

So the deadline's end-to-end test must use a short real deadline,
which is how the rig already handles the handshake's limits --
`ServerOptions.timeouts` is documented as "The handshake's time
limits; tests shorten them" (`server/mod.rs:157`). The self-pacing
future itself gets a unit test under `start_paused`.

### Two smaller findings, for the step briefs

- **A name already taken.** `tests/support/display.rs:312` has
  `pub async fn expect_quiet_for(client, wait)`, which asserts a
  *client* received nothing for a while. It has nothing to do with
  `Session::quiet_for()`. Do not add a second helper whose name
  reads as the same thing.
- **The helpers this phase needs are file-local.** `opening_ping`,
  `pong` and `expect_farewell` (`tests/multi_client.rs:36-79`) are
  private to that file. This phase's tests need a client that
  answers pings and one that does not, so `opening_ping` and
  `pong` move to `tests/support/mod.rs` (step 2c).

## Decisions

1. **The default is 90 seconds, three ping intervals, and the
   option is in seconds.** A client must miss three consecutive
   pings to lose its session. One missed ping is a lost packet;
   two is a stall TCP may still recover from; three, 30 s apart,
   is ninety seconds of silence from a client andris has prompted
   three times. That is the generous default the master plan asks
   for.

   Seconds rather than a multiplier (`--client-timeout-pings 3`),
   because seconds is what an operator reasons in and what andris's
   other time options take. The relationship to `PING_INTERVAL` is
   documented, not encoded.

   A non-zero value below two `PING_INTERVAL`s is refused, in
   `Args::validate()` where "each error names the option at fault
   and says how to fix it" (`config.rs:280-284`). Under 60 s the
   client has not been given a ping it could answer in time, so the
   deadline would end sessions that are merely idle -- precisely
   the one-way risk. The floor was one interval until the review
   round below.

2. **Alive means what phase 1 already made it mean.** Any message
   on any channel of the session, `PONG` included. This phase does
   not redefine it (survey finding 2); it measures the deadline on
   it and says so in `docs/running.md`.

3. **`--client-timeout 0` disables the deadline.** The risk runs
   one way, and an operator on a link bad enough to lose three
   pings in a row needs a way out that is not editing the source.
   Zero meaning none follows the pattern `--jpeg-quality` already
   sets in the same file -- "The parser allows 0 to 100, and 0
   means none" (`config.rs:383-384`) -- so `ServerOptions` carries
   `client_timeout: Option<Duration>` rather than a sentinel
   `Duration::ZERO`.

4. **A timed-out session closes without the farewell.**

   **This is the decision most likely to be argued with**, because
   symmetry says a client losing its session should be told why,
   as an evicted one is. Three reasons it should not be.

   The farewell exists to stop a client reconnecting. Its
   `DISCONNECTING` with reason `SPICE_LINK_ERR_OK` puts ryll into
   `ServerEnded`, which suppresses every automatic retry
   (`main_channel.rs:16-27`). Here that is exactly backwards: the
   laptop that slept *must* reconnect when it wakes, and this
   phase exists to give it a slot to come back to.

   There is also nobody listening. The session is ending precisely
   because nothing has arrived for ninety seconds, so the `NOTIFY`
   would be written into a socket that is not being read.

   And `farewell()` cannot run for a timeout as the code stands:
   it reads `session.replaced_by()` with
   `.context("a session ends for its replacement without one")`
   (`main_channel.rs:259-266`), and a timeout has no replacing
   peer.

   The rule this falls under is already written down, in
   `docs/running.md:421-424`: "A session that ends for any other
   reason, such as andris shutting down, closes without either
   message, so a client still reconnects after a restart." The
   deadline becomes another such reason.

5. **The deadline is a second arm of `serve_channel`'s main
   select, and the future that drives it is self-pacing.**
   Survey finding 4 for the location. The future sleeps for
   `deadline - quiet_for()`, re-reads `quiet_for()`, and repeats;
   it returns when the remainder is zero. It therefore wakes
   exactly when the deadline could first have passed, needs no
   polling interval of its own, and advances under `start_paused`
   for its unit test.

   Rejected: an arm on `pings.tick()` inside `serve_reporting`. It
   would quantise detection to 30 s and put session-lifecycle
   policy into the loop that speaks the protocol.

   Rejected: a sweeper task walking `registry.sessions()`. It
   would need the registry, an interval of its own, and a rule for
   how it ends a session that `EndSessionOnDrop` already
   implements.

6. **A session that is already replaced is left to the farewell.**
   Both the `overdue` arm and the new arm can be ready in the same
   poll, and a replaced session is quiet by construction -- its
   client is being told why and has nothing to say. So once the
   remainder reaches zero the future re-checks
   `session.is_replaced()` and, if it is, waits forever
   (`std::future::pending().await`), leaving the end to the
   farewell path. A `biased;` select would not be enough: it
   decides same-poll ties, not a replacement that happens while
   the future sleeps.

   Without this, a session could be reported as ending for two
   reasons in one summary line. The check does not close the window
   altogether -- a replacement can land between the deadline passing
   and the record being made -- so the summary line itself reports
   the replacement in preference to the quiet time, which is what
   makes "one reason" true rather than merely likely.

7. **The reason is a `OnceLock<Duration>` on `Session`, rendered
   in the summary line.** Survey finding 3. `timed_out:
   OnceLock<Duration>` holding how long the session had been
   quiet, set by the new arm, read by `SessionSummary::drop` and
   logged beside `replaced_by` and `closed_first`. `StatsSnapshot`
   gains nothing, which the definition of done checks as an empty
   diff.

8. **The rig pins no deadline; a CLI test asserts the shipped
   default.** The same split phase 1 chose for `--max-clients`,
   and for the same reason: the existing suite must keep proving
   what it proves, and the rig's pin must not quietly become the
   product default. `tests/support/mod.rs`'s `ServerOptions`
   literal sets `client_timeout: None`, a
   `start_with_client_timeout(Duration)` constructor serves the
   new tests, and a test in `config.rs` asserts the default is 90.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | high | opus | none | The mechanism. In `andris/src/server/session.rs`, add `timed_out: OnceLock<Duration>` to `Session` beside `closed_first` (`:175`), initialised at `:194`, with `fn time_out(&self, quiet_for: Duration)` and `fn timed_out(&self) -> Option<Duration>` following `replaced_by`/`replace` as the model. In `andris/src/server/mod.rs`, add `client_timeout: Option<Duration>` to `ServerOptions` (`:148-163`) beside `max_clients`, doc-commented as the longest a session may go unheard from, `None` for no deadline; carry it on `Shared` (`:308`) next to `timeouts`. **You must also set `client_timeout: None` in the rig's single `ServerOptions` literal in `andris/tests/support/mod.rs` (around `:237-265`) in this same commit**: adding a required field breaks that struct literal, and phase 1 recorded leaving the equivalent pin to a later step as a departure that would have produced a commit that does not compile. Then write the deadline into `serve_channel`'s `ServedChannel::Main` arm (`:737-760`), as a second arm of the existing `tokio::select!` beside `overdue`, which is the pattern to copy. The future: given `Some(deadline)`, loop reading `session.quiet_for()` and `tokio::time::sleep(deadline - quiet_for)` until the remainder is zero; then, per decision 6, if `session.is_replaced()` return `std::future::pending().await` and leave the end to the farewell, else `session.time_out(quiet)` and `info!` with the session id, its peer and the quiet time in milliseconds -- mirror the field names of `begin`'s at-capacity log (`session.rs:534-541`: `old`, `old_peer`, `old_quiet_for_ms`). Given `None`, the arm must never fire. Do **not** call `farewell()` and do not set `replaced_by` (decision 4); letting the arm win drops `drive`, closes the socket and drops `_end`, which ends the session through `EndSessionOnDrop` (`:687-696`). Add the `timed_out` quiet time to `SessionSummary::drop`'s `info!` (`andris/src/server/main_channel.rs:119-132`) beside `replaced_by` and `closed_first`. Unit-test the future under `#[tokio::test(start_paused = true)]`: it returns after the deadline with no traffic; a `heard()` part-way through postpones it by the full deadline again; and it never returns for a replaced session. Do **not** touch `andris/src/server/stats.rs`. Commit: "End a session that stops answering." |
| 2b | medium | sonnet | none | The option. In `andris/src/config.rs`, add `DEFAULT_CLIENT_TIMEOUT_SECS: u64 = 90` beside `DEFAULT_MAX_CLIENTS` (`:39-44`), doc-commented as three `PING_INTERVAL`s and why three (decision 1). Add `--client-timeout SECONDS` to `Args` following `--max-clients` at `:182-190` as the pattern: `default_value_t = DEFAULT_CLIENT_TIMEOUT_SECS`, `value_parser = clap::value_parser!(u64)`, doc comment saying it is the longest a session may go without andris receiving any message on any of its channels, a `PONG` included, that 0 disables the deadline, and that it must otherwise be at least the 30 s ping interval. Add `client_timeout: Option<Duration>` to `Config` (`:270-285`) beside `max_clients`. In `Args::validate()` (`:378-392`) -- **not** `Args::config()`, which does not exist and which this row and the brief built on it both named -- map 0 to `None` and anything else to `Some(Duration::from_secs(n))`, following the `jpeg_quality` line at `:383-384`, which is the established "0 means none" in this file. Reject a value in 1..30 with an error naming `--client-timeout`, since the clap range cannot express "zero or at least thirty" (decision 1). Take the floor from `PING_INTERVAL.as_secs()` rather than writing 30, and count the default from it too, so the two cannot come to disagree. Wire it into `ServerOptions` in `andris/src/lib.rs:153-165`. Tests in `config.rs`'s own test module, following `max_clients_defaults_to_three` (`:992-1016`): the default is 90; 0 gives `None`; 30 and 3600 are accepted; 1 and 29 are refused with a message naming the option. Commit: "Add --client-timeout." |
| 2c | high | opus | none | The tests. First move `opening_ping` and `pong` from `andris/tests/multi_client.rs:36-58` into `andris/tests/support/mod.rs` as `pub` helpers, leaving `expect_farewell` where it is, and update `multi_client.rs` to use them -- a pure move, no behaviour change. Add `start_with_client_timeout(timeout: Duration)` beside `start_with_max_clients` (`:140-157`), which sets `client_timeout: Some(timeout)` and leaves `max_clients` pinned at 1. Then a new `andris/tests/liveness.rs`, following `multi_client.rs` for how a main channel is opened and `wait_until`/`live_ids` are used. Use a deadline of 1 s: well above the rig's scheduling noise even on a loaded host, and well below `WAIT` (`support/mod.rs:51`), so "survives five deadlines" is 5 s against a 20 s bound. Time cannot be paused here because the rig uses real sockets (survey finding 5), so every assertion is a bounded wait, never a bare sleep-and-check. Cover: a client that reads its opening `PING` and never answers loses its session, with `server.live_ids()` becoming empty and its socket closing (`TestClient::expect_closed`, `:632`); it receives **no** `NOTIFY` and no `DISCONNECTING` before the close (decision 4) -- assert on what arrives, not on a timeout alone; a client that answers every ping survives at least five deadlines, driven by `opening_ping`/`pong` plus the 30 s `PING_INTERVAL`, so drive it by sending a message rather than waiting for pings the rig will not deliver in 1.5 s; a client kept alive **only** by traffic on a secondary channel -- open an inputs channel for the session and send on it, proving decision 2's "any message on any channel" rather than just `PONG`; and with `start_with_client_timeout` absent, which is to say the rig default of `None`, a silent client still holds its session after five deadlines' worth of time. Also assert the summary line names the quiet time, using `Captured` (`support/mod.rs:649-672`). Commit: "Test the client-liveness deadline." |
| 2d | medium | sonnet | none | Documentation. In `docs/running.md`, add `--client-timeout SECONDS` to the options table beside `--max-clients` (`:66`), and extend the connection-limits section that phase 1 wrote (`:403-425`) with a paragraph: a session ends when andris has received no message on any of its channels for `--client-timeout`, 90 seconds by default, which is three ping intervals; any message resets it, a `PONG` included, so a client watching an unchanging desktop is never a candidate; `0` disables the deadline; and -- tying into the sentence already at `:421-424` -- no `NOTIFY` and no `DISCONNECTING` are sent, precisely so that a client which comes back from sleep reconnects instead of staying away. Say that the slot is free the moment the session ends. Do **not** write the arbitration rules for resize, lock keys or the clipboard, which do not exist until phase 3, and do not start the sharing page, which is phase 5. Leave `docs/plans/` alone. `ARCHITECTURE.md` needs no change: the session registry's row and the design commitments already say a bounded number of clients, and a deadline on a session is not a change in the shape of the system. Commit: "Document the client-liveness deadline." |

## Execution notes

Written as the phase runs: departures from the briefs above,
premises that were checked, and anything a later step should not
re-derive.

**2026-11-29 (AEDT), the gate is answered in full.** The operator
confirmed decision 4 while this plan was being reviewed: a timed-out
session closes silently, with no `NOTIFY` and no `DISCONNECTING`, so
that a client which comes back from sleep reconnects rather than
staying away. He then confirmed the gate's second item at the back
brief: the option is `--client-timeout SECONDS`, 90 by default, with
`0` disabling the deadline and mapping to `Option<Duration>`, exactly
as decisions 1 and 3 propose. Nothing in the plan changed as a result,
and no step needs to ask again.

**2026-11-29 (AEDT), the suite is verified at reduced parallelism, not
with bare `make test`.** The baseline run on this host failed ten of
the eighteen tests in `andris/tests/stream.rs`, every one of them on
the same assertion, "timed out waiting until a stream starts". It was
not the tree: the host was at a load average of 60 on 16 cores, from
work belonging to other sessions, and re-running `--test stream` alone
at `--test-threads=4` passed all eighteen. Every step of this phase
therefore verifies with

```
cargo test --frozen --workspace -- --test-threads=4
```

inside the devcontainer, and a timeout under load is re-run before it
is believed. The phase changes nothing about the suite's own
parallelism; this is how it is run here, not a property of the code.

**2026-11-29 (AEDT), step 2c's deadline raised from 300 ms to 1 s.**
The plan's own risk list already called this test timing-dependent.
The load measured above makes the risk concrete on this host and not
only in CI: at 300 ms, the test that keeps a client alive by sending
could have its own sends delayed past the deadline and watch the
session end underneath it. At 1 s, "survives five deadlines" is 5 s
against the rig's 20 s `WAIT`, which leaves room for a loaded box
without making the eviction test slow. The step row, the three
definition-of-done items and the risk entry that cited 300 ms were all
corrected rather than left to disagree with each other.

**2026-11-29 (AEDT), step 2b: two corrections and one hole closed.**

- **`Args::config()` does not exist.** The method is
  `Args::validate()`. The row named the wrong one, and so did the
  brief written from it; the step found it immediately and the row is
  corrected above.
- **The relationship to `PING_INTERVAL` was half-derived.** The step
  took the refused floor from `PING_INTERVAL.as_secs()` rather than
  writing 30, which is better than the row asked for. It left the
  default as a bare 90, which is worse than it looks: change the ping
  interval and the floor follows while the default does not, leaving a
  shipped default of one and a half pings and a doc comment claiming
  three. The default is now `3 * PING_INTERVAL.as_secs()`, with the
  test that pins 90 kept, so the figure andris ships cannot move
  without breaking a test. Decision 1 said the relationship would be
  documented rather than encoded; encoding it is the better call and
  the decision is wrong on that point.
- **Nothing proved the option reached the server, and this phase had
  already been bitten by it.** Step 2a left `client_timeout: None` in
  `lib.rs`'s `ServerOptions` literal, because `Config` had no field
  yet; nothing failed, because the option's tests stop at `Config` and
  the test rig builds `ServerOptions` directly without going through
  `Config` or `lib.rs` at all. Only a human reading the diff caught
  it. The mapping is therefore extracted as
  `lib.rs::server_options(Config) -> ServerOptions` with a test that
  every configured value arrives, which closes the hole for
  `max_clients`, `frame_interval` and `jpeg_quality` as well. Checked
  by mutation: restoring `client_timeout: None` makes that test fail
  on `left: None, right: Some(45s)`. This is outside the row's scope
  and is a defect the phase hit rather than one it theorised, so it
  landed with step 2b rather than as an issue.

**2026-11-30 (AEDT), review round 1 on
[PR #123](https://github.com/shakenfist/andris/pull/123): 1 fix, 9
consider.** The fix and seven of the suggestions were taken, all of
them in code this phase added. Three changed behaviour and the
decisions above are corrected to match:

- **The permitted floor of one ping interval ended every idle
  session.** The opening `PING` goes out as the main channel starts
  and the next falls exactly one interval later, so a client that
  answers every ping instantly is still measured as quiet for nearly
  a whole interval. At `--client-timeout 30` the deadline fell at the
  instant the second `PING` was written, before any answer to it
  could arrive, so an idle but healthy client lost its session at
  about 30 s however well it behaved -- which both the option's doc
  comment and `docs/running.md` said it would not. The floor is now
  `MIN_CLIENT_TIMEOUT_SECS`, two intervals, and the texts are
  rewritten. This was the one defect in the round.
- **Linking a channel did not count as the client being heard from.**
  The session is stamped from the first message on a linked channel
  on (`channel.rs`), so nothing a client did while linking and
  authenticating counted, and a client opening four channels -- which
  in a debug build means four RSA keys -- was measured as quiet
  throughout. `link::handshake` now stamps the session when a link
  succeeds. The deadline was never the only thing reading that
  measure: phase 1's eviction rule reads it too, so at capacity the
  client being evicted could be the one still linking.
- **A session could be reported as ending for two reasons.**
  Decision 6's re-check covers a replacement that lands while the
  deadline's future sleeps, but not one that lands between the
  deadline passing and the record being made. The summary line now
  reports the replacement in preference to the quiet time.

Also taken: the configuration guard test asserts the ticket and the
TLS listener as well, which is the hole it was written for one field
wider; `server_options`'s doc comment no longer narrates the incident
that prompted it; the redundant `value_parser` came off
`--client-timeout`; and the two keep-alive tests send before they
read, so a precondition cannot lose a race to the deadline and fail
as a panic rather than the bounded wait the module promises.

Declined, with the reason given on the pull request: an upper bound
on `--client-timeout` (a long deadline is a legitimate choice on a
bad link, `0` already says "never", and tokio clamps the sleep), and
deriving the option's clap help text from the constants (it would put
the same sentence in two places; the numbers now live in the
validation error and in `[default: 90]`, which are derived, and the
doc comment states the relationship without a figure).

## Risks and mitigations

- **A live client on a slow link loses its session.** The master
  plan calls this the one-way risk, and it is the reason the
  default is generous. Mitigations: three missed pings rather than
  one (decision 1); a non-zero value under 60 s refused, so nobody
  can configure a deadline an idle client could not survive;
  `0` to disable it outright (decision 3); and the deadline
  measured on *any* message on *any* channel (decision 2), so a
  client doing anything at all is never a candidate. The
  management session checks the refused range and the default in
  step 2b's tests, and that step 2c's surviving-client test drives
  traffic on a secondary channel rather than only `PONG`.
- **The deadline does not reclaim what ryll#810 leaks.** Phase 1's
  risk list flagged this and left it open: each ryll reconnect
  attempt arrives as two connections, and if the leaked one
  answers pings then it is heard from, so this phase's deadline
  will not end it. That is not a gap in the deadline but the limit
  of measuring liveness by messages received -- a connection that
  talks is alive by every definition andris has. Mitigation:
  nothing in this phase. ryll#810 is the fix; the cap of 3 leaves
  room for the other machine meanwhile; and phase 1's eviction
  rule still prefers the quieter session at capacity. This phase
  should state the limit in `docs/running.md` rather than imply
  the deadline covers it.
- **A session ends for two reasons at once.** A session that is
  replaced is quiet by construction, so the farewell path and the
  deadline can both fire. Mitigation: decision 6's `is_replaced()`
  re-check after the sleep, and a unit test in step 2a that the
  future never returns for a replaced session. The management
  session checks that the summary line reports one reason.
- **The deadline's test is timing-dependent and flakes in CI.**
  Paused time is not available to the rig (survey finding 5), so
  step 2c runs against a 1 s deadline on a host that may be loaded.
  Mitigation: every assertion is a bounded wait through
  `wait_until` or `recv_within` rather than a sleep followed by a
  check, so a slow node makes the test slower rather than red; the
  deadline is an order of magnitude above the rig's scheduling
  noise and two below `WAIT`. Phase 1 recorded running its
  concurrency tests 39 times before trusting them, and this
  phase's should be run repeatedly too.
- **An operator sets a short deadline and blames andris.** The
  shortest permitted deadline is 60 s, two ping intervals, so a
  client that loses a single ping loses its session. Mitigation:
  the option's doc comment and `docs/running.md` both state the
  relationship to `PING_INTERVAL`, and the default is three times
  it. Anything shorter is refused outright, because at one interval
  the deadline falls as the next `PING` is written and no answer
  could arrive in time: that is a deadline no healthy client
  survives, and it was accepted until the review round below.

## Definition of done

Falsifiable items only.

- `--client-timeout` exists, defaults to 90, accepts 0 and
  anything from 60 up, and refuses 1 to 59 with an error naming
  the option. A test in `config.rs` asserts each.
- `make lint` and `make test` pass, and `pre-commit run
  --all-files` is clean. Cargo runs in Docker.
- `git diff develop -- andris/src/server/stats.rs` is empty: the
  eviction is reported in the session-summary line, not counted in
  the metrics line (survey finding 3, decision 7).
- No existing test acquires a deadline: the rig takes one as a
  parameter and every constructor but `start_with_client_timeout`
  passes a named `NO_DEADLINE`. The plan first wrote this as the
  literal being pinned to `None`, which is where step 2a put it; it
  became a parameter in 2c, and the property the item is after is
  unchanged.
- With a 1 s deadline and a client that answers nothing, the
  session ends: `ServerHandle::sessions()` becomes empty and the
  client's socket closes, both within a bounded wait.
- That client receives no `NOTIFY` and no `DISCONNECTING` before
  its socket closes, asserted on what arrives rather than on a
  timeout alone.
- With a 1 s deadline, a client that keeps sending survives at
  least five deadlines; and so does one whose only traffic is on a
  secondary channel, which is what proves the deadline is measured
  on any message rather than on `PONG`.
- With no deadline configured, a silent client still holds its
  session after five deadlines' worth of time.
- The session-summary line for a timed-out session names how long
  it had been quiet, asserted through `Captured`.
- Only one reason is reported for a session that is both replaced
  and quiet, proven by the step 2a unit test that the future never
  returns for a replaced session and by the `main_channel` unit
  test that a session recorded as both reports the replacement
  alone.
- A client is heard from when it links a channel, not only when it
  sends on one already linked, proven by a test that the measure
  falls across a link.
- The slot a timed-out session held is taken by the next client
  without evicting anything, proven by a test that links a second
  client to the one-client rig after the deadline and finds no
  replacement in the log.
- `docs/running.md` documents `--client-timeout` in the options
  table and, in its connection-limits section, states the
  deadline, that any message on any channel resets it, that 0
  disables it, that no farewell is sent and why, and that the
  deadline does not reclaim a connection which answers pings
  without a user behind it (ryll#810).
- No new SPICE message type is sent, so ryll's
  `logging::message_names` needs no change: `git diff develop`
  adds no `send_msg` call.

## Back brief

Before executing any step, back brief the operator on the
understanding of this phase and how the intended work aligns with
it.

**Gate before step 2a.** Two of this phase's decisions are cheap
to agree now and expensive to redo once the tests and
documentation are written against them. Confirm both before
editing:

1. **Decision 4, no farewell for a timed-out session.** It is the
   decision most likely to be argued with, and reversing it later
   would mean a new `DISCONNECTING` reason, a change to ryll's
   `ServerEnded` handling, and rewriting step 2c's assertions and
   step 2d's paragraph.
2. **Decision 3 and the default, `--client-timeout 0` to disable
   and 90 s otherwise.** The shape of the option -- seconds with a
   zero sentinel mapped to `Option<Duration>`, rather than a
   multiplier of `PING_INTERVAL` or a separate `--no-client-timeout`
   flag -- fixes the documentation, the CLI tests and the rig
   constructor.
