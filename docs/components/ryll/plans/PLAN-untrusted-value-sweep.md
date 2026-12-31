# Untrusted value and text sweep

## Prompt

Before responding to questions or discussion points in this
document, explore the ryll codebase thoroughly. Read relevant
source files, understand existing patterns (SPICE protocol
handling, channel architecture, async task model, image
decompression, egui rendering), and ground your answers in
what the code actually does today. Do not speculate about
the codebase when you could read it instead. Where a question
touches on external concepts (SPICE protocol, QEMU, QXL,
TLS/RSA, LZ/GLZ compression), research as needed to give a
confident answer. Flag any uncertainty explicitly rather than
guessing.

Consult `ARCHITECTURE.md` for the system architecture
overview, channel types, data flow, and code organisation.
Consult `docs/development.md` for build commands, and
`AGENTS.md` for project conventions and a table of protocol
reference sources. Key references
include `shakenfist/kerbside` (Python SPICE proxy with
protocol docs and a reference client),
`/srv/src-reference/spice/spice-protocol/` (canonical SPICE
definitions), `/srv/src-reference/spice/spice-gtk/`
(reference C client), and `/srv/src-reference/qemu/qemu/`
(server-side SPICE in `ui/spice-*`).

<!-- shared-block: plan-file-conventions v3 -->
Plan file conventions (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-file-conventions.md`):

- All planning documents live in `docs/plans/`.
- A phase is planned in detail either in a file of its own or as a
  prose section of the master plan. Both are allowed, and a
  repository that prefers sections says so once, in a paragraph
  above the table in `docs/plans/index.md`, rather than in every
  plan. A phase file is named for its master plan, sits in the same
  directory as it, and appends `-phase-NN-descriptive` before the
  `.md` extension.
- Either way the master plan tracks every phase, in order, in one
  table under its Execution section. `Merged` is last, and the push
  audit is the last row, for the reasons given in
  `plan-push-audit-phase`. The `Plan` column names the phase file,
  so it is present with phase files and absent with sections --
  there is no file to name:

  | Phase | Plan | Status | Merged |
  |-------|------|--------|--------|
  | 1. Schema migration | PLAN-thing-phase-01-schema.md | Not started | |
  | 2. Public API | PLAN-thing-phase-02-api.md | Not started | |
  | 3. Push audit | - | Not started | |

  Or, where the phases are sections and there is no file to name:

  | Phase | Status | Merged |
  |-------|--------|--------|
  | 1. Schema migration | Not started | |
  | 2. Public API | Not started | |
  | 3. Push audit | Not started | |

  A plan that tracks its phases in prose alone, with no table,
  records each landing as the `Merged:` line in that phase's own
  section, which is the form `plan-push-audit-phase` describes.
  Where `plan-phase-landing` says `Merged` cell, that line is the
  cell.

- One commit per logical change, and at minimum one commit per
  phase. Unrelated changes are not batched into a single commit.
  Each commit is self-contained: it builds, passes tests, and has
  a message explaining what changed and why.
<!-- shared-block-end -->

## Situation

Reading the RDP frontend in November 2026 raised a question: ryll
and kerbside have a *protocol* firewall for SPICE, so is there a
*content* firewall missing as well? Nothing, for instance, checks
that the numbers in the audio channel are reasonable.

The protocol firewall is real and it is thorough. `BoundedReader`
makes every parser panic-free and overflow-checked, `ReceiveBuffer`
and `MAX_MESSAGE_BODY` refuse an oversized body before buffering
it, `limits::rgba_len` bounds every decoded image, `MAX_CLIP_RECTS`
bounds a clip, and the fuzz targets in
`shakenfist-spice-protocol/fuzz/` keep the parsers honest against
arbitrary bytes. [Image decoder
hardening](/components/ryll/plans/PLAN-decoder-hardening/) gave image geometry the
shared-limit treatment across eight issues (#171 to #177, #182),
and its root-cause finding was that the bug was the *convention*,
not the call sites.

What none of that covers is a field whose every bit pattern is in
range. A `u32` channel count parses successfully whatever the
server put in it; so does a `u32` sample rate, and so does a string
of ASCII escape sequences. Those values are not inert — ryll sizes
buffers from them, divides by them, logs them, and hands them to
threads a long way from the message they arrived in — and nothing
in the protocol firewall has anything to say about them. The fuzz
targets cannot find this class by construction: the parse
*succeeds*, and the damage happens downstream of it, often on
another thread.

Three instances were found in one afternoon's reading. Two are
fixed by this plan's first phase and the third is issue #692:

| Finding | Where | Consequence |
|---------|-------|-------------|
| `PLAYBACK_START` geometry unvalidated | `channels/playback.rs` START arm, into `AudioThread::spawn` and `Resampler::new` | `channels` reaches `vec![0i16; ch]` in the cpal callback: `0xffffffff` channels is an 8 GiB allocation on a real-time thread. `frequency = 0` is the numerator of a resampling ratio that never advances |
| `SPICE_MSG_NOTIFY` text unsanitised | `Notify::message_text()`, used by seven channels | Up to 64 KiB of server bytes reach `warn!` and a notification entry unfiltered: a newline forges log lines, `ESC[` or the 8-bit CSI drives the terminal of whoever reads the log, a bidi override reorders what a human sees |
| Guest Opus forwarded before validation | `channels/playback.rs` DATA arm, `shakenfist-spice-rdp/src/audio.rs` (#692) | A packet ryll's own decoder rejects has already been sent to the RDP client's decoder, on a machine that trusts ryll and has never heard of the guest |

### The RDP frontend is what makes this worth doing now

In GUI, headless and web-client terms ryll is a *client*:
guest-origin bytes terminate at ryll's own decoders, and the
protocol firewall's job is to stop those decoders panicking or
allocating the host to death. The blast radius is ryll's own
process.

With `--rdp` (and over WebRTC) ryll is a *gateway*: it takes
guest-origin bytes and re-emits them to a third party, under its
own authority, onto a machine that trusts ryll and has no
relationship with the guest at all. That is the classic firewall
position, and ryll has only recently been in it. Framed as
defending a user's ears, a content firewall is a weak idea. Framed
as *ryll does not launder unvalidated guest bytes across a trust
boundary it is the only guard for*, it is a straightforward
posture goal.

### Two places the boundary is already handled correctly

Both implement content filtering by **narrowness** rather than by
inspection, and both are the pattern the rest of this plan extends:

- `fits_pcm` (`shakenfist-spice-rdp/src/audio.rs`) drops any
  decoded stream that is not exactly 48 kHz stereo. Not
  transcoded, not best-effort: dropped.
- The RDP clipboard bridge offers `CF_UNICODETEXT` only, with line
  endings normalised at the boundary. No files, no HTML, no
  images, no `FileContents`. That narrowness of *format* holds and
  is the pattern; this section also claimed the bridge was
  size-capped, which phase 2's inventory found to be true of only
  one of its two directions. The row is held under that phase's
  decision 6 and reported to the operator rather than described
  here, and phase 4 settles it. The Phase 4 section below used to
  ask only that the bridge be confirmed "already narrow enough",
  which is the reading this paragraph warns against; phase 4's
  survey replaced that wording once it found the guest-to-client
  direction unbounded. Treat the bridge as an open question in
  that direction, not as a worked example of it.

### What is deliberately not in scope

Content a human asked for. A guest is entitled to play loud audio
and to draw a bright flashing screen, and nothing in a sample or a
pixel distinguishes a hostile one from a game:

- **Audio level.** There is no metadata lever to close:
  `PLAYBACK_VOLUME` is recorded for bug reports and never applied,
  and ryll's own `VolumeControl` clamps to 0-100, so a server has
  no influence on output level at all. The only remaining lever is
  sample amplitude, which is the content. A limiter would change
  every sound a user hears in order to defend against a thing they
  asked for; if it is ever wanted it ships as a "normalise audio"
  toggle in the UI, an audio-quality feature, and is not called
  security.
- **Display brightness and flashing.** The same argument. Note
  that photosensitivity is the one place where such a control has a
  real safety case, and that is an opt-in accessibility feature,
  not a firewall.

## Mission and problem statement

Make three rules true of ryll, and enforce each by something other
than a reviewer remembering it:

1. Every server-chosen wire value that escapes into client state is
   validated **where it is stored**, not where it is eventually
   used, and a message that fails is refused whole rather than
   clamped.
2. Every server-supplied string is sanitised **in its accessor**,
   so a channel cannot forget to.
3. Everything ryll re-emits to a third party across a trust
   boundary is validated **before** it is re-emitted.

Patching the three known instances would leave the next message
type to make the same mistake, exactly as the image decoders did
before [PLAN-decoder-hardening.md](/components/ryll/plans/PLAN-decoder-hardening/). So
the deliverable is a convention in `STYLEGUIDE.md`, a complete
inventory of where it applies, and a regression guard that fails CI
rather than waiting for a reviewer.

## Open questions

1. **Where does the regression guard live?** The class of bug is
   invisible to the existing parser fuzz targets because the parse
   succeeds. A handler-level target — arbitrary bytes through a
   channel's `process_messages` over the loopback harness — would
   find it directly. Options: a new target in the detached
   `fuzz/` workspace (nightly `cargo fuzz`, so it runs on a
   schedule rather than per-PR), or an `arbitrary`/proptest test
   in-tree that runs in normal CI on every push. Probably both,
   with the in-tree one as the gate.
2. **Can CI assert a memory ceiling?** An alloc bomb is only
   caught by a reviewer noticing the multiplication today. Running
   the handler tests under an `RLIMIT_AS` would turn "allocates
   gigabytes" into a test failure. Is that portable enough across
   the CI platform matrix to be worth it, or does it only run on
   Linux?
3. **How should #692 gate the Opus forward?** **Answered by phase
   4: gate on ryll's own decode.** This question was asked on two
   premises that phase 4's survey found to be wrong. The first is
   that a decode gate costs ordering latency: `decode_opus` already
   runs on every Opus packet regardless of output mode and
   regardless of whether a sink exists, because the counters and
   the decoded-PCM tap need it, so the gate is a reorder within one
   arm rather than an added decode. The second is that
   `opus_packet_samples_48k` already parses a structural check into
   existence: it does not — it is a duration estimate that rejects
   nothing and returns a default for a packet it cannot read, so a
   structural gate would mean writing a second Opus parser. The
   residual risk, that ryll's decoder refuses a packet some client
   would have played, is accepted and made visible through the
   existing `data_packets_decode_failed` counter. Phase 4's
   decision 1 carries the reasoning.
4. **Clipboard paste injection: police it or not?** ryll puts
   guest-chosen bytes into the host clipboard
   (`main_channel.rs`, `GuestClipboard::Data`). A guest that
   copies text carrying newlines or terminal escapes is staging a
   paste-injection attack on whoever pastes into a shell. But
   stripping newlines breaks legitimate multi-line copy, which is
   most of what a clipboard is for. The current answer is to do
   nothing, log byte counts only, and record the reasoning; revisit
   only with a concrete opt-in design.
5. **Does kerbside want the same sweep?** It is in the same
   gateway position for the same messages, and its protocol
   firewall is the sibling of ryll's. The cross-repo single-home
   rule says the convention is documented once; which repository
   owns it is unsettled.

## Execution

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. Audio geometry and notify text | This file, steps below | Complete | f452676 |
| 2. Inventory | PLAN-untrusted-value-sweep-phase-02-inventory.md | Complete | 74e1682 |
| 3. Close the gaps | PLAN-untrusted-value-sweep-phase-03-close-the-gaps.md | Complete | 320fd49 |
| 4. Gateway validation | PLAN-untrusted-value-sweep-phase-04-gateway-validation.md | Complete | 50283f61 |
| 5. Regression guards | PLAN-untrusted-value-sweep-phase-05-regression-guards.md | Complete | dfd6d0dd |
| 6. Push audit | PLAN-untrusted-value-sweep-phase-06-push-audit.md | In progress | |

### Phase 1: Audio geometry and notify text

The two findings that are cheap, objectively correct and have no
design question left in them, plus the convention the later phases
are measured against. One pull request, one commit per step.

| Step | Effort | Model | Isolation | Status | Brief for sub-agent |
|------|--------|-------|-----------|--------|---------------------|
| 1a | medium | opus | none | Complete | `PlaybackStart::playable()` in `shakenfist-spice-protocol/src/messages/playback.rs` with `MIN_`/`MAX_CHANNELS` (1 to 8) and `MIN_`/`MAX_FREQUENCY` (4 kHz to 384 kHz) constants; refuse an unplayable START in the renderer's START arm with a `playback:start:unplayable` `warn_once!` and a `starts_refused` snapshot counter, leaving any running stream untouched. `format` is not validated here |
| 1b | medium | opus | none | Complete | `shakenfist-spice-protocol/src/text.rs` with `sanitise_untrusted`, replacing C0, C1, `DEL` and bidi formatting characters with `U+FFFD` and borrowing when there is nothing to replace; applied inside `Notify::message_text()` so all seven channels inherit it. Review round 1 widened the set with `U+061C` and the two mandatory line separators `U+2028`/`U+2029` (commit `b9dcd61`); `shakenfist-spice-protocol/src/text.rs` and `docs/spice-protocol.md` are the authority on what it refuses |
| 1c | low | sonnet | none | Complete | `STYLEGUIDE.md` "Server-chosen values" and "Server-supplied text" sections, a one-line pointer from `AGENTS.md`'s protocol-handling list, a `docs/spice-protocol.md` "Values a server chooses" section, and the `starts_refused` counter in `docs/channel-diagnostics-audit.md` and `docs/troubleshooting.md` |
| 1d | medium | opus | none | Complete | Mutation-check both fixes: break `playable()`'s bounds and `is_refused`'s character classes in turn and confirm a test fails each time (see the `mutation-check` skill). Result: 15 mutants, 15 killed by the expected tests — the two range checks and both `MIN_` constants, the renderer's refusal and its `continue`, both arms of the sanitising accessor, the borrow fast path, and each of the four refused character classes |

### Phase 2: Inventory

The point of the inventory is to find out whether three findings
in one afternoon means three or thirty. It produces a table, in
the phase plan, of every server-chosen value that escapes into
state and every server-supplied string, with a verdict each:
already bounded, bounded by narrowness, or open.

It must cover, channel by channel: `main` (agent tokens, display
sizes, mouse mode, multimedia time), `display` (stream create and
clip geometry, already largely bounded — confirm rather than
assume), `cursor`, `inputs`, `playback` (the rest of it: `MODE`,
`LATENCY`, `VOLUME`, `MUTE`), `vd_agent` (monitor config, clipboard
types and sizes), `usbredir` and `webdav`. For each, the question is not "is it
parsed safely" — `BoundedReader` answers that — but "what does the
value do after it is stored, and how far from here does that
happen".

There is no generic `port` or `spicevmc` channel to sweep, which
this section used to imply: `session.rs:1310-1313` links
`ChannelType::Port`, `Record`, `Tunnel` and `Smartcard` as
`Skip("not supported")`, so SPICEVMC is only a transport verb and
`spicevmc_server::DATA`/`COMPRESSED_DATA` and
`port_server::INIT`/`EVENT` are arms of the two channels above.
Phase 2's survey corrected that here.

Two specific things to check, because they were noticed and not
chased: `PlaybackStart::format` is ignored entirely (the data path
assumes S16), and a 64 KiB `NOTIFY` per message is a log-volume
lever even once sanitised.

For server-supplied text, Phase 1's review swept every
`from_utf8_lossy` outside test code. Two more reached a log or an
error unsanitised and were closed in Phase 1 itself: the HTTP
proxy's status line (`quote_status_line` in
`shakenfist-spice-protocol/src/proxy.rs`, which is not a SPICE
channel and so is not in the list above) and the usbredir server
hello's version string. The rest are test code, a `dlsym` symbol
name ryll chose itself, or clipboard content the user asked for. That
grep does not find text a parser stores as a `String` by other
means, so the inventory still asks the question of every string field
in each channel above.

Also for the inventory: `sanitise_untrusted` deliberately passes
invisible characters that cannot forge a record, drive a terminal or
reorder the rendering (zero-width characters, the U+E0000 tag block,
the U+FFF9 to U+FFFB annotation marks). Decide whether hiding text
from a reader of a log or bug report is in the threat model, and if
so which of them to refuse without mangling localised text.

**The three things this section asked are answered.** The
inventory is 223 rows — 77 `bounded`, 134 `narrow`, 12 `open` —
measured on `develop` at `cc7c7f6`, and it is in
[PLAN-untrusted-value-sweep-phase-02-inventory.md](/components/ryll/plans/PLAN-untrusted-value-sweep-phase-02-inventory/)
with a worklist for Phase 3, a list of the rows that are held and
what holds each, and a list of the properties Phase 5's guard has
to catch.

* **Is hiding text in the threat model? No, and the refused set is
  not widened.** The three harms the sanitiser exists to stop are
  forging a record, driving a terminal and reordering what a human
  sees; hiding text does none of them, and the raw bytes stay on
  `Notify::message` for a reader who needs to know exactly what
  arrived, including the bug-report capture, which records them
  verbatim. Against that, a filter wide enough to catch hiding
  characters catches `U+200D` ZERO WIDTH JOINER and `U+200C` ZERO
  WIDTH NON-JOINER, which are load-bearing in Persian, Hindi and
  every multi-person emoji sequence. Mangling a localised notify
  to defend against a server that can already lie in plain text is
  the wrong trade, and not mangling localised text is the property
  the current set was designed around. Two deprecated ranges would
  cost no legitimate text and go to *Future work* rather than to
  Phase 3.
* **`PlaybackStart::format` turns out to be `narrow`.** It is read
  once and used only in an `info!`: the decoder comes from the
  separate `MODE` message, and the RAW path is S16-LE by
  construction, so no `format` value can make it read out of
  bounds or allocate more than the payload. The real question the
  field raises is audio correctness rather than a boundary, and it
  is in *Future work*.
* **The 64 KiB `NOTIFY` is a volume problem and not a value
  one.** The log-volume half belongs to issue #436, as *Future
  work* already says: a rate limit is a different mechanism from
  value validation. The notification-store half, which Phase 1 did
  not name, turned out to be closed already — the store is capped
  at 500 entries with a 30-second duplicate fold, so a server
  repeating one `NOTIFY` adds no entries at all, and the `open`
  row this plan provided for does not exist.

### Phase 3: Close the gaps

Apply the Phase 1 convention to what Phase 2 found. A clean
inventory would have been a real result, and this phase would then
have said so in one sentence and closed — but the inventory is not
clean. It ended at 12 `open` rows out of 223, and Phase 3 takes
the seven of them that are actionable now. The other five are
held: four are gateway rows that Phase 4 owns, and the fifth is
the guest clipboard, which open question 4 holds.

**This phase is not one commit per message type, which is how this
section used to read.** Phase 2 found that framing too narrow:
only three of the seven rows are a message value wanting a named
predicate and a refusal in the arm that parsed it. So the commits
group by the shape of the fix instead, in the order the phase 2
plan's *Worklist for phase 3* sets out:

1. **Message-value refusals** (three rows), each in the
   `PlaybackStart::playable` / `starts_refused` shape Phase 1
   established — a named predicate on the message type, a refusal
   of the whole message, a `warn_once!` key, a refusal test and a
   snapshot counter: `CHANNELS_LIST`'s channel count, which today
   buys one TCP connection, task and image-cache budget per
   repeated entry; `STREAM_ACTIVATE_REPORT`'s `max_window_size`,
   whose clamp is off by one against the behaviour its own comment
   says it exists to prevent; and the virtual mass-storage write
   whose length is the bulk packet's rather than the SCSI
   transfer's. This group goes first, because it is the one the
   convention already covers.
2. **A wait budget in the GLZ decompressor** (one row): an image
   whose GLZ stream references ids nothing will insert must not
   wait 100 ms per reference on the display channel's task. There
   is no message field here to hang a predicate on. This section
   used to ask for a *dictionary-membership check*; Phase 3's
   survey found that unsound -- the wait exists because another
   display channel may insert the image a moment later, and the
   ids are server-chosen `u64`, so "never inserted" is not
   knowable without an unbounded record of every id ever seen.
   Phase 3's decision 4 gives the decode of one image a single
   shared deadline instead, which reaches the same property in
   O(1) bookkeeping. (Phase 3's own plan claimed the budget
   also covers a self-reference; step 3d found that wrong,
   since the decoder routes a zero image distance to the
   same-image back-reference branch and it never reaches the
   cross-image wait. Corrected in that plan's decision 4.)
3. **Concurrency** (one row): the webdav channel task awaits a
   guest-sized write inline, ahead of the response queue it is the
   only drainer of, with no timeout anywhere in the cycle.
4. **Dependency configuration** (two rows, one fix): ryll's
   `--verbose` log directive and the `tracing-log` bridge put
   `dav-server`'s `debug!` of the guest's WebDAV request target
   into ryll's own log, where rule 2's accessor cannot reach it
   because ryll never holds the string.

Phase 3 also carries the migration of the surviving bounds into
`docs/spice-protocol.md`'s "Values a server chooses" section, per
decision 1 of the Phase 2 plan.

The phase is planned in
[PLAN-untrusted-value-sweep-phase-03-close-the-gaps.md](/components/ryll/plans/PLAN-untrusted-value-sweep-phase-03-close-the-gaps/),
whose survey re-read all seven rows at the lines Phase 2 cited and
found every one of them still present, with no code changed since
the inventory was measured. Three of the seven want a different
fix from the one the worklist proposed, and the phase plan's
decisions say which and why: the GLZ row above, the
mass-storage row (whose predicate cannot live on the wire type,
because the SCSI transfer length is renderer state the usbredir
crate cannot see), and `STREAM_ACTIVATE_REPORT`, which is clamped
to a named floor rather than refused -- the one place this plan
departs from its own "refuse, do not clamp" rule, with a bounded
exception written into `STYLEGUIDE.md`. Note also that when
phase 3 ran, only `display` and `playback` appeared in the control
socket's `stats` result, so three of the phase's five counters had
no `stats` object to go in; Phase 3 sent all of them to the
bug-report snapshot and spent no protocol version. The single bump
it left for Phase 5 is no longer on offer: phase 4 spent it, taking
`PROTOCOL_VERSION` to `"1.9"`
(`shakenfist-spice-renderer/src/control/protocol.rs:78`) to add the
`clipboard` stats object and its `guest_texts_refused`. A guard
that wants every refusal visible over the socket would be a
further bump, to 1.10.

### Phase 4: Gateway validation

Issue #692 and the general rule behind it, across every path where
ryll re-emits guest-origin bytes verbatim to a third party. Phase
4's survey corrected this section, which was written before phases
1 to 3 ran and made three claims that no longer held:

* **The RDP audio relay**, where the Opus packet is handed to the
  sink before ryll's own decoder has judged it. Issue #692 is the
  filed half. The frame count the sink receives comes from the same
  estimate and drives both frontends' timestamps, which is phase
  2's fourth held row and has the same root.
* **The RDP clipboard bridge.** This section used to say "confirm
  it is already narrow enough", which phase 2's inventory had
  already disproved — as this plan says at *Two places the boundary
  is already handled correctly*. Format is narrow, and the
  client-to-guest direction is size-bounded, but the guest-to-client
  direction has no size check, no refusal and no counter. It is a
  fix, not a confirmation.
* **The WebRTC media path**, specifically the Opus data and its
  frame count, and the cursor geometry, which the RDP path clamps
  and the web path does not. Video is re-encoded on both paths
  rather than forwarded, so it is not in this class.
* **Not the web frontend's signalling.** This section used to pair
  signalling with media. SDP and ICE are browser-origin rather than
  guest-origin, so they belong to the `--web` offer hardening and
  not to this plan.

Open question 3 is settled above, by phase 4's planning rather than
its execution.

### Phase 5: Regression guards

The part that makes the convention survive. Settles open questions
1 and 2 and implements the answer: a handler-level fuzz or
property target that drives arbitrary message bodies through each
channel's dispatch rather than through a parser alone, under a
memory ceiling where the platform allows one.

The phase is planned in
[PLAN-untrusted-value-sweep-phase-05-regression-guards.md](/components/ryll/plans/PLAN-untrusted-value-sweep-phase-05-regression-guards/),
whose survey found this section's premises sound and thin rather
than wrong. Three facts it does not mention shape the work, and
all three were checked against `develop` at `52536c93`:

* **Dispatch is private and not uniform.** `process_messages` is
  private on all seven channels and `handle_message` is private on
  the five that have one; `playback` and `inputs` inline the match
  instead. The only `pub` way in is `run()`. So the phase begins by
  extracting a `handle_message` for those two, which is its
  decision 1.
* **The detached fuzz workspace has no renderer dependency.** It
  carries `libfuzzer-sys`, `rsa`, the protocol crate and the
  compression crate's `lz4` feature alone, and its scaffolding
  (`channels/test_support.rs`) is `#[cfg(test)]`, so nothing
  outside the renderer's own unit tests can construct a channel.
  The C builds are *not* the obstacle they look like: every C
  dependency is behind an optional feature, so a fuzz target can
  take the renderer with `default-features = false, features =
  ["harness", "usbredir", "webdav"]` and reach all seven channels
  with no C toolchain.
* **The in-tree gate needs no visibility change at all**, because
  a `#[cfg(test)]` child module already reaches a private method
  in its own module -- which is how `short_messages_that_end_the_channel`
  (`channels/display.rs:5001`) drives `handle_message` today.

Open question 2's premise is the one the phase overturns. It asks
whether `RLIMIT_AS` is portable across the CI matrix; the phase's
decision 3 answers that `RLIMIT_AS` is the wrong instrument
whatever its portability, because phase 1's own finding was a
*zeroed* 8 GiB allocation and lazy zero pages mean RSS and address
space may never record it. libFuzzer's `-malloc_limit_mb` fails on
the allocation request itself, so the ceiling lives on the fuzz
target rather than in a test binary.

The phase also **declines the `shakenfist/development` consistency
audit** this section used to ask for, and settles open question 5
instead. The mechanism exists and the un-greppable half has a
model to follow (`security-sanitization`, which delegates to a
`PUSH-AUDIT.md` reviewer block), but the convention has exactly
two possible subjects and the second has not adopted it, so the
check would file a `consistency` issue against kerbside for work
nobody has agreed to. The phase files an issue there proposing the
sweep and records the check as waiting on a second adopter.

### Phase 6: Push audit

`PUSH-AUDIT.md` over the accumulated diff of every phase, per the
shared block above.

<!-- shared-block: plan-push-audit-phase v6 -->
Push audit phase (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-push-audit-phase.md`):

- Every master plan ends with a phase that runs the repository's
  `PUSH-AUDIT.md` over the whole plan's work. It is the last row of
  the Execution table and it is not optional. The rule binds every
  plan that carries the phase, which is decidable from the plan file
  alone: a plan that is already `Complete`, `Abandoned` or
  `Superseded` and does not carry the phase is not reopened to
  acquire one, and a plan that has the phase runs it even if it
  reaches `Complete` before the phase does.
- That phase audits what every phase of the plan landed, taken
  together, not the last phase alone. Read it from the recorded
  landings, either in one pass per landing with the findings pooled,
  or as the union of the landings' diffs. Never read it as one span
  from the first landing to the last, which also holds unrelated
  work. Auditing one phase at a time without pooling would miss what
  the phases did to each other -- the duplicated helper that only
  exists once phases three and six have both landed, the doc page
  that phase two made wrong and phase five never revisited.
- Once the plan's phases have merged, a diff against the default
  branch is empty and would read as a clean audit. The range is not
  reliably derivable after the fact either: unrelated work lands on
  the default branch between phases, so anything anchored on "since
  the plan file appeared" is far too wide. It has to be recorded. As
  each phase lands, what put it on the default branch goes into the
  plan: the merge commit of its pull request, whose diff against its
  first parent is the whole of what landed, or -- where the phase
  landed directly -- every commit of the phase, or its `first..last`
  range. A single commit is only ever enough when it is a merge
  commit. `first..last` is the label, not the range to diff: `A..B`
  excludes `A`, so a direct landing is read as `<first>^..<last>`.
  Drop the caret and the first commit of the phase falls out of the
  diff silently, which is where a version bump or a column addition
  tends to live.
- Where the Execution phases are a table, that record is a `Merged`
  column, added last so that a row which omits it still reaches
  `Status`; where they are prose sections it is a `Merged:` line in
  the phase's own section. The `Status` column keeps its single
  vocabulary term and nothing else (see `plan-status-vocabulary`).
  A phase that landed in another repository records `<repo> <sha>
  (#pr)` and is audited against that repository's default branch, as
  part of the pull request that lands it; the plan's own push-audit
  phase cites that audit rather than re-running it.
- Phases that landed before the plan started recording them are
  reconstructed rather than left blank. Recover what you can from
  `gh pr list --state merged` and `git rev-list --first-parent`, and
  say in the plan that the range was reconstructed. Do not trust a
  path-filtered `git log` on its own: it lists the commits that
  touched a path without saying which arrived directly and which
  arrived inside a pull request, and recording a commit that came in
  under a merge audits one commit of that pull request rather than
  the pull request. A reconstructed record may be a summary table in
  the audit phase's own section rather than a column or a line in
  the Execution table, which keeps retrospective archaeology out of
  a table that tracks live status. Where a phase accreted over
  months of unrelated commits and no range is recoverable, say that
  instead and name the paths the audit read -- an audit that says
  what it could not scope is a result; one that silently audits
  nothing is not.
- Findings land as their own pull request against the default
  branch, and the plan is not complete until they are resolved or
  explicitly declined in writing. A finding that is declined says
  why, in the plan, where the next reader will find it.
- Where the audit finds nothing, record that in the plan in one
  sentence. It is a real result, and a run of them is the evidence
  for making the phase conditional rather than mandatory.
- A repository with no `PUSH-AUDIT.md` still carries the phase, and
  the phase says that the runbook does not exist yet and what was
  done instead. Silently omitting it is what let the audit go
  untriggered for as long as it did. What is done instead is at
  least the checklist below, applied to the recorded ranges: it is
  a floor, not a substitute for a runbook, and a plan adds the
  questions its own repository's blast radius raises. Each item
  gets a verdict, or a sentence saying why it does not apply.
  Do not borrow another repository's runbook instead: a runbook is
  written for one repository's blast radius.
  1. Every recorded landing takes one of the forms above: a merge
     commit with two parents, whose diff is read against its first
     parent; every commit of a direct landing, or its `first..last`
     range read as `<first>^..<last>`; a landing in another
     repository, whose own audit is cited; or a statement that no
     range is recoverable, naming the paths the audit read.
  2. Anything the diff added that runs unattended -- cron, a timer,
     a scheduled workflow, a self-update -- reports its own failure
     somewhere a human sees, or is named as not doing so.
  3. No secret or token entered any repository, and no private
     hostname or IP address entered a repository more public than
     the one it came from.
  4. Anything the diff removed or renamed has no consumer left,
     checked by grep across every repository that could consume it
     rather than by assumption, with the greps stated.
  5. Where the repository publishes something -- an image, a
     release, a package -- a broken change fails closed: one that
     publishes nothing is recoverable, one that publishes something
     wrong is not.
<!-- shared-block-end -->

In this repository the Execution phases are the *Phase order*
table each master plan carries, and `Merged` is its last column,
after `Status` — last because a row that omits it must still
reach `Status`. Every phase here lands as its own pull request,
so the cell holds one merge commit; the block's other shapes are
for repositories where a phase lands directly. See *Two ways this
runbook is invoked* in `PUSH-AUDIT.md` for what the push-audit
phase then does with those commits.

<!-- shared-block: plan-phase-landing v2 -->
Phase landing (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-phase-landing.md`):

A plan's status and a repository's review state both live in files
that every branch would otherwise rewrite. Left alone, that turns
each of them into a merge-conflict hot spot, and it spends a pull
request and a full CI run on a change that is entirely prose.
Three rules keep them out of the way.

- **A phase is closed out in the first commit of the next phase,
  not in a pull request of its own.** By the time the next phase
  branches, the previous one has merged, so its merge commit is
  known and its `Merged` cell can record the thing the push-audit
  phase actually needs. This is the only ordering that works: a
  phase cannot record its own merge commit, and a separate
  close-out pull request buys that record at the price of a round
  trip. The close-out sets the finished phase's `Status` and
  `Merged` cells and the plan's row in `docs/plans/index.md`, and
  it is committed before the next phase's own work, so that the
  branch never claims the plan is further along than the default
  branch is.

- **The last phase closes itself out.** The push-audit phase is
  the last row of every plan, so no next phase will carry its
  close-out. Where the audit raises findings, the plan is not
  complete until they are resolved or declined. The test for who
  carries the cell is whether a pull request lands *after* the
  audit phase's own: that one is the carrier, and it can record
  the audit phase's merge commit, which by then is known.

  Two orderings leave no carrier, and neither is worth a
  follow-up pull request opened for the sake of one cell. Where
  the audit finds nothing, nothing follows the audit phase. Where
  the audit raised findings but their pull requests landed while
  the audit phase was still in review, nothing follows it either
  -- and that is the common ordering rather than the exception,
  because an audit phase that runs more than one review round is
  most of them, and a finding is usually fixed as soon as it is
  found. In both the phase sets its own `Status`, and the plan's
  index row, to `Complete` in its own pull request and records no
  `Merged` cell; where the findings landed first it names their
  pull requests in the row instead, so what the audit produced is
  still reachable from the table. The push-audit row is the only
  row permitted to omit the cell. The column exists so that the
  push-audit phase can reconstruct what to audit; the audit phase
  is last, so nothing ever reads its own row.

- **`REVIEWS.md` is not pruned or regenerated in a pull request
  that changes code or documentation.** Editing a reviewed file
  stales its mark, and adding or removing an in-scope file moves
  the header count, but neither is the landing pull request's
  business. `prune` regenerates the file whether or not it dropped
  anything, so the `prune-reviews` workflow heals both on the next
  push to the default branch. Pruning from a branch is also wrong
  more often than it is right, though not for the reason it first
  appears: `prune` compares each stamp against `HEAD`, which on a
  branch is the branch tip, so it drops the marks for the files the
  pull request itself touched while keeping marks the default
  branch has already pruned. Committing that state merges a review
  file computed from a stale tree, and can resurrect marks
  `prune-reviews` has already removed. Accumulated staleness is
  reported by the `review-coverage` audit, which recomputes
  coverage against `HEAD` and raises an issue once the backlog is
  worth a review session.

  **A review session is the exception**, and it is not optional
  tidiness: `stamp` regenerates `REVIEWS.md` as well as writing the
  marks, and the rows, the sidecars and the marks are committed
  together (see `docs/code-review-tracking.md`). Where a repository
  requires a pull request to reach its default branch, that is how
  a review session lands, so "not in a pull request" is about the
  kind of change, not the mechanism.

These rules assume phases land one after another. Where two phase
branches are open at once, each closes out only the phase it
directly follows.
<!-- shared-block-end -->

<!-- shared-block: plan-status-vocabulary v1 -->
Plan status vocabulary (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-status-vocabulary.md`):

A status cell -- in the master plan's own Execution phase table, and
in the row `docs/plans/index.md` carries for the plan -- holds
exactly one of these terms and nothing else:

- `Proposed` -- written down as a concept, not yet scheduled.
- `Not started` -- scheduled, but no work has begun.
- `In progress` -- work has begun and has not finished.
- `Blocked` -- cannot proceed until something outside the plan
  changes. Say what, in the plan.
- `Complete` -- the work is done.
- `Abandoned` -- deliberately dropped without being done.
- `Superseded` -- replaced by another plan, which the plan names.

The term is the whole cell. No dates, no phase arithmetic, no
parenthetical qualifiers, no summary of what happened: a status is
read to decide whether a plan still wants attention, and prose in
that column has repeatedly grown until it could no longer be read
either by a person scanning the table or by tooling. Detail belongs
in the plan file, and a one-line summary belongs in the index's own
Intent column.

Matching is case-insensitive, so `In Progress` is accepted, but the
spelling above is the one to write.
<!-- shared-block-end -->

## Agent guidance

### Execution model

<!-- shared-block: subagent-execution-model v1 -->
Sub-agent execution model (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-execution-model.md`):

All implementation work is done by sub-agents, never in the
management session. The management session is reserved for
planning, review, and decision-making. This keeps the management
context lean and avoids drowning it in implementation diffs.

The workflow is:

1. **Plan** at high effort in the management session.
2. **Spawn a sub-agent** for each implementation step with the
   brief from the plan, at the recommended effort level and model.
3. **Review** the sub-agent's output in the management session.
   Check the actual files -- the sub-agent's summary describes
   what it intended, not necessarily what it did.
4. **Fix or retry** if the output is wrong. Diagnose whether the
   brief was insufficient (improve it) or the model was too light
   (upgrade it), then re-run.
5. **Commit** once the management session is satisfied.

This applies to all steps, including high-effort ones. If a
sub-agent cannot succeed even with a detailed brief and the right
model, that is a signal the brief needs improving, not that the
management session should do the implementation itself.

Use `isolation: "worktree"` for sub-agents when the change is
risky or experimental; the worktree is discarded if the output is
unsatisfactory. For safe, well-understood changes, sub-agents can
work directly in the main tree.
<!-- shared-block-end -->

### Planning effort

<!-- shared-block: plan-planning-effort v1 -->
Planning effort (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-planning-effort.md`):

The master plan itself is always created at **high effort** -- it
requires broad codebase understanding, cross-referencing several
source files, and judgment calls about scope and sequencing.

Each phase plan states the recommended effort level for planning
that phase. Phases that turn on design decisions, cross-component
coordination, protocol changes, or subtle correctness questions
should be planned at high effort. Phases that are mechanical, or
that follow a pattern already established elsewhere in the
codebase, can be planned at medium effort.
<!-- shared-block-end -->

!!! note "In this project"

    Phases involving deep protocol research, algorithm
    understanding, or architectural decisions should be planned
    at high effort. Phases that are mechanical or follow
    well-established patterns can be planned at medium effort.

### Step-level guidance

<!-- shared-block: subagent-step-guidance v2 -->
Sub-agent step guidance (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-step-guidance.md`):

Each phase plan includes a table like this:

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | medium | sonnet | none | One-sentence summary of what to do and which files to touch |
| 1b | high | opus | worktree | Why this needs high effort: requires understanding X to do Y |

**Effort levels**, from cheapest to most thorough:

- **low** -- Purely mechanical changes: rename, reformat, add a
  log line, regenerate generated code. The brief is a complete
  instruction.
- **medium** -- The plan provides enough context to follow a clear
  brief. The sub-agent may read a few files, but the approach is
  already decided.
- **high** -- Requires reading several files, making judgment
  calls, or understanding non-obvious invariants. The sub-agent
  needs to think about edge cases.
- **xhigh** -- The setting for hard coding and agentic steps:
  long-horizon changes, or steps where the sub-agent must both
  research and implement.
- **max** -- Correctness matters more than cost. Expect
  diminishing returns and occasional overthinking; reserve it for
  steps where a wrong answer would be expensive to detect.

**Brief for sub-agent:** this is the key field. Write it as if
briefing a colleague who has never seen the codebase. Include what
to change, which files to touch, what patterns to follow, and any
non-obvious constraints.

A good brief front-loads the research the planner already did, so
the implementing agent does not repeat it. Instead of "add storage
functions for the new object", name the functions to add, the file
they belong in, the existing equivalent to mirror (with line
numbers), and any registration the change also needs.

A brief written to prevent a failure can reintroduce it. Before
writing a verification step, name each file it tests and say why
that file is quiet when the work did nothing. A file whose bytes
the run itself changes, because it carries a timestamp or the very
data the run bumps, can never report "nothing moved" as a whole
file, so it belongs in a did-anything-change test only if the
brief says which part of it is excluded.

The better the brief, the lower the effort level needed and the
lighter the model that can succeed.
<!-- shared-block-end -->

!!! note "In this project"

    A worked brief for this codebase: instead of "add tests for
    the QUIC decoder", write "add tests for `quic_decode()` in
    `shakenfist-spice-compression/src/quic.rs`. Test vectors: a
    2x2 RGBA image encoded with the reference C encoder at
    `/srv/src-reference/spice/spice-common/...`. The function
    takes `(data, width, height)` and returns
    `Option<Vec<u8>>` of RGBA pixels."

### Model choice

<!-- shared-block: subagent-model-roster v1 -->
Sub-agent model roster (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/subagent-model-roster.md`):

The planner recommends which model is best suited to each step.
This is a judgment call, not a rigid rule -- the right model
depends on what the step requires, not on whether it is "planning"
or "implementation". The models available to sub-agents are:

- **fable** -- The most capable model available, for the hardest
  reasoning and the longest-horizon work: multi-step changes a
  single sub-agent must carry end to end, or steps whose
  correctness depends on holding a whole subsystem in mind at
  once. It costs materially more than opus, so reserve it for
  steps that have already defeated opus or are expected to.
- **opus** -- The default for steps needing deep reasoning,
  architectural understanding, subtle correctness judgment
  (locking, state machines, migrations), or intricate
  implementation that would be costly to debug if it were wrong.
- **sonnet** -- A good default for well-briefed implementation
  work. Faster and cheaper than opus, and effective when the plan
  front-loads the research and the brief leaves no broad judgment
  calls to make.
- **haiku** -- Suitable for purely mechanical tasks:
  search-and-replace, regenerating generated code, adding log
  lines, running commands. The brief must be a near-complete
  instruction.

Model choice interacts with effort level and brief quality. A
detailed brief compensates for a lighter model -- sonnet at medium
effort with a thorough brief often matches opus at medium effort
with a vague brief. The planner's job is to write briefs good
enough that the recommended model can succeed.

The model also determines the context window: fable, opus and
sonnet have 1M tokens, haiku has 200K. A step that must hold many
files in context at once may need one of the larger-context models
for that reason alone, even when the reasoning itself is
straightforward.

**When in doubt, skew to the more capable model.** Saving money
only matters if the outcome is still acceptable. A failed or
low-quality implementation wastes more time -- and therefore more
money -- than the heavier model would have cost. Recommend a
lighter model only when you are confident the brief is detailed
enough for it to succeed.
<!-- shared-block-end -->

### Management session review checklist

<!-- shared-block: plan-review-checklist v1 -->
Management session review checklist (shared block; do not edit --
the canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-review-checklist.md`):

After a sub-agent completes, the management session verifies:

- [ ] The files that were supposed to change actually changed --
      read them, do not trust the summary.
- [ ] No unrelated files were modified.
- [ ] The changes match the intent of the brief: not merely
      syntactically correct, but semantically right.
- [ ] The project's own pre-merge checks pass, including any
      generated code that has to be regenerated and committed
      (see the project-specific checks below).
- [ ] The commit message follows project conventions, including
      the `Co-Authored-By` line recording model, context window,
      and effort level.
<!-- shared-block-end -->

!!! note "In this project"

    The project-specific checks referred to above are:

    - [ ] The code builds (`pre-commit run --all-files` or
          equivalent).
    - [ ] Tests pass (`cargo test --workspace` or equivalent).

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* The code passes `pre-commit run --all-files` (rustfmt,
  clippy with `-D warnings`, shellcheck).
* New code follows existing patterns: channel handler
  structure, message parsing via `byteorder`, async tasks
  via tokio, event communication via mpsc channels.
* There are unit tests for new logic, and the existing tests
  still pass (`make test`).
* Lines are wrapped at 120 characters, single quotes for
  Rust strings where applicable.
* Documentation in `docs/` has been updated to describe any
  new features or configuration options — including
  `docs/spice-protocol.md` if the change adds or modifies
  channels, message types, or compression algorithms.
* `ARCHITECTURE.md` has been updated only if the shape of
  the system changed, and `AGENTS.md` only if a convention
  changed. Both are a summary and an index into `docs/`.
* If the changes affect SPICE protocol behaviour, the
  relevant documentation in `shakenfist/kerbside/docs/` has
  also been reviewed and updated if needed.

### Documentation index maintenance

When creating a new master plan from this template, update
the following files in `docs/plans/`:

* **`index.md`** — add a row to the *Master plans* table
  with the creation date, a link to the plan, a one-line
  intent summary, the initial status, and links to each
  phase plan file. Keep the table in chronological order.
* **`order.yml`** — add an entry for the new master plan
  so it appears in the documentation navigation bar. Phase
  files should *not* be added to `order.yml`.

When all phases of a plan are complete — including the
push-audit phase, and every finding it raised — update the
status column in `index.md` to *Complete*.

### Future work

* Issue #692, if the gateway phase is descoped: the finding stands
  on its own and does not need the rest of this plan.
* Open question 4 (clipboard paste injection) if a design appears
  that does not break multi-line copy.
* Open question 5 is settled by phase 5: kerbside wants the same
  sweep and should get it as a plan of its own rather than a phase of
  this one, and kerbside#825 proposes it there. What stays here is the
  `shakenfist/development` consistency audit this plan's phase 5
  section used to ask for: the mechanism exists and the un-greppable
  half of the convention has a model to follow in
  `security-sanitization`, but a cross-repository check whose only two
  possible subjects are ryll and kerbside is a lint until a second
  repository has adopted the convention, and ryll's own lint belongs in
  ryll. Worth building once kerbside has answered.
* Per-channel message size caps (#436) are the volume half of the
  same story: this plan bounds what a value *means*, not how often
  it arrives. Phase 2 found several more instances of the same
  lever — a `warn!` or `debug!` per message in `MULTI_MEDIA_TIME`,
  in `MONITORS_CONFIG`'s per-head logging, in both channels' LZ4
  refusals and in webdav's unknown-mux-client path — and sent all
  of them there, including the 64 KiB `NOTIFY`'s one line per
  message, which is why this plan does not treat `NOTIFY` volume
  as its own work.
* The two deprecated character ranges `sanitise_untrusted` passes,
  `U+FFF9`–`U+FFFB` (the interlinear annotation marks) and
  `U+E0001` (LANGUAGE TAG). Phase 2's decision 3 declined to
  refuse them because they hide text rather than forging a record,
  driving a terminal or reordering the rendering — but they are
  deprecated for interchange, appear in no living script, and so
  would cost no legitimate text. A two-line change to `is_refused`
  and one test if they are ever wanted.
* The `format`/`MODE` audio-correctness question (Phase 2's
  decision 4): ryll picks its decoder from `MODE` and ignores
  `PlaybackStart::format`, so a server that declares a RAW format
  which is not S16 gets noise rendered rather than a refusal. Not
  a boundary bug; the honest fix is to refuse a `MODE`/`format`
  combination ryll cannot play.
* Surfacing a refused `CHANNELS_LIST` as something other than a
  connection timeout. Phase 3's review round 2 declined this as
  item 9, with reasoning, because it changes how the main channel
  reports an outcome to the session and wants its own commit and
  test. The refusal itself is correct; this is the diagnostic half.
* Issue #866's webdav idle-client slots. Phase 3 recorded that
  phase 4 owned the choice; phase 4 declined it as a client-
  lifecycle question with no third party on the far side, so it
  stayed on the issue -- which closed on 2026-12-10.
* A cursor hot spot that falls outside its own shape. Phase 4
  clamps the hot spot of a shape it scales, because scaling would
  otherwise leave it pointing at a pixel that no longer exists, but a
  shape small enough to pass through unscaled still carries whatever
  hot spot the guest chose. Nothing sizes, indexes or allocates on it
  -- it reaches the browser as a number in a JSON envelope and the
  RDP path clamps it regardless -- so it is a rendering oddity rather
  than a boundary bug, and phase 4 left it alone. The honest fix is
  to clamp it into the shape on both paths.
* Incidental gaps the inventory found that are out of this plan's
  scope and are candidates for issues: `STREAM_CLIP` is parsed and
  discarded, so a stream's clip is never applied at all; several
  `STREAM_CREATE` and `STREAM_DATA_SIZED` fields are parsed and
  never read; `CURSOR_INIT`'s trail fields likewise. The usbredir
  LZ4 counter gap this bullet also used to list was closed by
  phase 3 (`9778a5e`).

### Items deferred from the push audit

Phase 6 ran `PUSH-AUDIT.md` over the five phase merges and produced 54
findings. One, `CQ1-7`, was withdrawn as invalid and replaced by
`CQ1-7R`; the other 53 and `CQ1-7R` are all disposed of below, two of
them by recording the declination phase 5 had already written. The
audit's own record, with the evidence for each, is in
[PLAN-untrusted-value-sweep-phase-06-push-audit.md](/components/ryll/plans/PLAN-untrusted-value-sweep-phase-06-push-audit/).

Findings are **fixed in the findings pull request**, **declined** with a
reason, or **filed as an issue** because they predate this plan or are
larger than it. Nothing is left without a decision.

#### Fixed in the findings pull request

| id | What | Why it is fixed rather than declined |
|----|------|--------------------------------------|
| SEC2-10 | Web cursor hot spot unclamped on the unscaled path | The one live functional defect the audit found, and it defeats a goal phase 4 stated. Three lines in the early return |
| DOC1 | Counter preamble contradicted by two of its own bullets | An operator who trusts it treats an honest server as hostile, and is steered away from ryll's own option where that option is the cause |
| FUZZ-DRAIN | Fuzz target's `drain` uses `try_read` and `feed` never yields | The same race `bc55375c` fixed in the in-tree helper. It voids two claims the target's header makes, and costs one `yield_now` and an awaited read |
| CQ2-14 | `fuzz/Cargo.toml` claims the tree "compiles no C at all" | False, and introduced by this plan: `ring` builds C via `rustls-webpki`. The next person deciding whether a fuzz dependency is safe would rely on it |
| CQ1-7R | `warn_once!`'s doc claims lazy message evaluation | The `format!` is eager and the registry mutex is taken on every call. The false doc already caused a reviewer in this audit to call a correct guard redundant, and it invites the same error at forty other call sites |
| CQ2-17 | `guest_text`'s comment misstates the unit: the text is what `CF_UNICODETEXT` carries, UTF-16 code units, while `limit` is compared against UTF-8 `len()` | A one-line comment correction, on a comment whose whole job is to say which bound applies |
| ST1, ST2, ST3 | Three `warn_once!` keys each cover two or three distinct refusals | A key that cannot tell two refusals apart silences the second one. Phase 1 set this convention; these three break it |
| ST4, ST5 | One key hyphenated against the convention; one key whose message names a different channel | Cheap, and a key is a diagnostic contract |
| SEC1-8 | `cross_refs_abandoned` is the one new counter on wrapping `fetch_add` | Consistency with the other eight, which all saturate |
| CQ2-18, CQ2-19 | A comment overstating where ryll sanitises; an appended paragraph in `text.rs` | Both are accuracy, not taste |
| DOC3 | The playback range restated in four places with no pointer to the constants | The repository's convention is to point at the constant; a restated number goes stale silently |

#### Declined, with reasons

| id | What | Why declined |
|----|------|--------------|
| SEC2-14 | `guest_text` measures after converting to CRLF, not before | Measuring after is the bound, and `guest_text` says so: what goes to the client is the CRLF form, taken under the same `limit` as the client's text, so neither direction can offer a paste the other could not carry. Measuring first would let a text of n LF lines be accepted and then sent as `limit + n` bytes, loosening the bound and breaking the symmetry with `client_text`, which measures after `crlf_to_lf` for the same reason. Only `CQ2-17`, the unit in the comment, is a defect |
| TR4 | The property gate cannot see a refusal that returns `Ok(())` | Already declined in writing by phase 5. Closing it is a change to the gate's scoring, not a fix |
| DEC2 | The webdav backpressure drop is unreachable from a generated sequence | Already declined in writing by phase 5. Needs a hand-built queue-filling test |
| SEC1-3 | Taking the webdav write off the channel task grew guest-held buffering about 32-fold | Bounded, reachable only by a guest that opens 64 clients and stalls them, and honestly documented at the constant. It bought the removal of a real deadlock that wedged `PING` |
| SEC1-7 | `harness` is reachable via `--all-features` or a downstream consumer | Exposes API surface only, never behaviour, and the manifest already says it is not a public API promise |
| SEC1-10 | `MAX_HEADS` does not de-duplicate channel ids | Deliberate and documented: a four-monitor guest legitimately lists four displays with distinct ids |
| ST6 | Two of nine new counters are on the control socket, seven snapshot-only | A documented design choice, stated on both doc pages |
| CQ1-6 | The `inputs.rs` rename churned about eight test call sites | This is phase 5's recorded done-criterion failure. The rename was the point of the step; the churn is mechanical and changed no assertion |
| CQ1-4, CQ1-5, CQ1-1, CQ1-2, CQ2-13 | Five refactors: splitting `properties.rs`, a `harness_impl!` macro, a `refuse!` macro, a shared `decompress_vmc`, and the fuzz target's seven identical arms | All are real and none is a defect. A refactor of working, tested code does not belong in a pull request whose subject is audit findings. Filed as #933 instead, so the next person to touch these files has the analysis |

#### To be filed as issues

These predate this plan or are larger than it, so they are issues
rather than findings. All are filed. They are grouped by theme rather
than one issue per row, which is this repository's own practice for
push-audit follow-ups (#672 and #656 are the precedents); the *Issue*
column gives the issue and, where the issue is a numbered list, the
item within it. Filing them was a precondition for this plan going
*Complete*, and it is met.

| id | Issue | What |
|----|-------|------|
| SEC1-2 | #930.1 | The activate-report window floor is re-fired per frame through a server-chosen `MULTI_MEDIA_TIME`, so the amplification the floor exists to stop costs one extra inbound message per frame |
| SEC1-9 / SEC2-12 | #930.2 | The GLZ wait budget bounds one image, not the aggregate: a stream of images each naming one unsatisfiable reference holds the display task 100 ms apiece, and nothing refuses |
| SEC1-1 | #931 | Whether `image_cache_cap_bytes` should be divided by `MAX_HEADS` rather than handed whole to each display. The misleading comment is fixed in the findings pull request; changing the cap's meaning is a design question with an operator-visible flag attached |
| SEC1-5 | #930.3 | About ten server-driveable plain `warn!` sites left in `usbredir.rs` after the `warn_once!` sweep converted four |
| SEC1-4, SEC1-6 | #930.4, #930.5 | A snapshot publish per hostile message on two refusal paths; `write_buf` appended to before the overshoot check, so one packet permanently inflates its capacity |
| SEC2-13 | #930.6 | Sanitised notify text can reach about 192 KiB and the 500-entry store makes about 94 MiB; the sanitiser's doc asks callers to cap the result and no caller does |
| SEC2-15, SEC2-16, SEC2-17 | #930.7-9 | `--verbose` is level-based so a dependency logging untrusted text at `warn` still reaches the terminal unsanitised; `"`, `=` and `,` survive sanitising so `log_detail`'s field boundaries are forgeable; `w * h * 4` overflows on a 32-bit target |
| TR1 | #932.1 | The Opus gate, the `CHANNELS_LIST` bound and the `START` refusal have no live-server test, and no `make test-qemu` result is recorded for these phases |
| TR2, TR3 | #932.2, #932.3 | `RECENTLY_CLOSED_IDS` eviction is untested and no mutant covered it; the 64 MiB decompression cap is tested at zero and cap+1 but never at the cap |
| TR6 | #932.5 | The guest-to-client clipboard bound is tested through `set_host_text` rather than a real guest offer, so the guest-copy path the bound exists for is never driven |
| CQ2-10 | #933.5 | Two callers decode lossily and then sanitise, one of them hand-rolling `Cow` juggling to avoid a double allocation; a `sanitise_untrusted_bytes` helper in `text.rs` removes both |
| TR5 | #932.4 | Twelve assertions use `warn_once_keys().contains` against a process-wide set that is never cleared, so they cannot test "once rather than per occurrence" nor attribute a firing to their own test |
| TR7, TR8, CQ1-3 + TR9 | #932.6-8 | The liveness property's PING arm is stateless and a synchronous spin only hangs it; the rate bound loosens on a slow runner; the `$min_refusing` floors count how many opcodes refuse rather than which |
| CQ2-16 | #934.5 | Two source-size baseline raises that look like the wrong call, where a test-module split was the obvious seam |
| CQ1-8 + ST7, CQ1-9 + ST8, CQ2-15, CQ2-20, CQ1-10 | #934.1-4, #933.7 | Comment proportion and placement across `snapshots.rs`, `webdav.rs`, the `Makefile` and the web cursor, plus a counter living on `MemoryClipboard` because both sides hold the clipboard |
| DOC2 | #934.6 | Four restated caps have no named constant to point at, so the code needs naming before the docs can stop quoting numbers |

#### Recorded as not findings

- `ARCHITECTURE.md` was reported as changed by 42 lines across the five
  merges. It is unchanged by all five; the figure came from the
  date-window diff and belongs to six unrelated commits.
- The fuzz lockfile was reported as newly adding `ring`. It does not:
  `ring` was present before phase 5. What is wrong is the comment, as
  CQ2-14 records.
- Wave 1's eight long-line hits are none of them this plan's: four are
  outside the audited files and four predate the plan's first merge.

### Bugs fixed during this work

The unvalidated `PLAYBACK_START` geometry and the unsanitised
`SPICE_MSG_NOTIFY` text, both in Phase 1 and neither previously
filed as an issue. Issue #692 was filed by the same review and is
owned by Phase 4.

Phase 6's audit found one more, which is fixed in the findings pull
request rather than on this branch -- `SEC2-10`, under *Items deferred
from the push audit*. The web frontend's cursor hot spot is clamped
only when the shape is scaled down, so an in-bound shape carries the
server's raw value to the browser, which draws the pointer away from
where input lands. Phase 4 clamped the geometry and left the hot spot,
which is the same finding its own scope statement aimed at.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
