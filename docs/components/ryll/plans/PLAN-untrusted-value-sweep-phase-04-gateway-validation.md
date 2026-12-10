# Phase 4: Gateway validation

Master plan: [PLAN-untrusted-value-sweep.md](/components/ryll/plans/PLAN-untrusted-value-sweep/).
Previous phase: [PLAN-untrusted-value-sweep-phase-03-close-the-gaps.md](/components/ryll/plans/PLAN-untrusted-value-sweep-phase-03-close-the-gaps/).

## Planning effort

**High.** The *what* was settled by phase 2 — four held rows, named
by message and field — so this phase could have been planned at
medium. The *how* turns on one design call the master plan
deliberately left open (its open question 3), and the survey found
the question's own premise to be wrong in a way that changes the
answer. That is what high effort is for.

**Review effort: medium.** Three of the four code commits are small
and read quickly. What wants a reviewer's attention is decision 1,
which departs from the master plan's own framing, and decision 6,
which declines to share a constant between two sinks that look like
they should share one.

## Scope

In:

* The four held gateway rows from phase 2's *Held rows* section:
  `PLAYBACK_DATA`'s `data` and its Opus frame count across the RDP
  and WebRTC boundaries, `AGENT_DATA / VD_AGENT_CLIPBOARD`'s `data`
  across the RDP boundary, and `CURSOR_INIT`/`CURSOR_SET`'s
  `header.width`/`header.height` across the WebRTC boundary.
* Issue #692, which is the filed half of the first row.
* The gateway rule itself, written into `STYLEGUIDE.md` beside the
  two conventions phases 1 and 3 established: what ryll owes a
  third party when it re-emits guest-origin bytes.
* A mutation check over every new gate and bound, in the shape
  phase 1's step 1d and phase 3's step 3h used.
* The close-out of phase 3 (the first commit; see *Execution* in
  the master plan and the `plan-phase-landing` shared block),
  including two stale facts the completion check found.

Out:

* **The `--web` signalling path.** SDP and ICE are browser-origin,
  not guest-origin; the browser is the untrusted party there and a
  different body of work is already bounding it (`8e221bc`,
  `333516d`, `6b63c9a` on `shakenfist-spice-webrtc`). Decision 7.
* **The guest clipboard reaching the *host* clipboard**
  (`main_channel.rs`, `GuestClipboard::Data`). That is the master
  plan's open question 4 and its answer is still "do nothing, log
  byte counts only". It is a different boundary from this phase's
  RDP one and must not be conflated with it.
* **Issue #866** (webdav idle-client slots). Phase 3 recorded that
  "phase 4 owns the choice"; this phase's answer is that it is a
  client-lifecycle question rather than a gateway one, and it stays
  on the issue. Decision 8.
* **The regression guard.** Phase 5 owns it. This phase leaves unit
  and refusal tests beside each fix, which is not a handler-level
  property target.
* **Video pixels.** Both frontends re-encode the guest's framebuffer
  rather than forwarding it, so the guest's bytes reach no
  third-party decoder. Decoder hardening is a separate concern and
  is not this plan's.
* **Sharing one cursor scaler between the two sinks.** Decision 6.
* **`kerbside`**, which is in the same gateway position. Open
  question 5, still in the master plan's *Future work*.

## What the survey found

Surveyed on `develop` at `eb75129`. The master plan's Phase 4
section is six lines long and three of its five claims are stale.
All five have been corrected at source in
[PLAN-untrusted-value-sweep.md](/components/ryll/plans/PLAN-untrusted-value-sweep/)'s
Phase 4 section and open question 3, and in the `docs/plans/index.md`
row, as part of this phase's planning commit — a later step should
not redo that.

**The `#692` ordering is unchanged and nothing has shipped.**
`on_opus_packet` is still called at
`shakenfist-spice-renderer/src/channels/playback.rs:1291-1294`,
before `decode_opus` at `:1296`. The decode result never feeds back
into the forward; a failure only increments
`data_packets_decode_failed` at `:1315`. The only gate on the arm is
the `!d.is_empty()` filter at `:1271`. `git diff --stat cc7c7f6
develop` touches ten lines of this file and none of the forward
path, and phase 3's *Scope / Out* held the row explicitly.

**The premise of open question 3 is wrong, and this is the survey's
most load-bearing finding.** The question offers a structural check
on "the TOC byte and frame count that `opus_packet_samples_48k`
already parses" as the cheaper alternative to a decode gate. That
helper (`playback.rs:331-350`) is a duration *estimate*, not a
validator: it rejects nothing, returns a default for an empty or
truncated packet, and checks none of the framing RFC 6716 §3
requires. Building a structural gate therefore means writing a new
Opus packet parser, not calling an existing one. Meanwhile the
question's stated cost for the decode gate — ordering latency — is
mostly illusory: `decode_opus` already runs on **every** Opus
packet unconditionally, regardless of output mode and regardless of
whether a sink exists (`:1296`, inside the `audio_mode == OPUS`
arm with no sink condition), because the counters and the
`on_decoded_pcm` tap need it. The decode is already paid for. See
decision 1.

**The fourth held row has the same root as the first.** The
`samples` value the sink receives at `:1292` comes from that same
estimating helper, and it drives both the RDP wave timestamp
(`shakenfist-spice-rdp/src/audio.rs`, `send`) and the WebRTC RTP
timestamp (`shakenfist-spice-webrtc/src/bridge.rs:2093`,
`rtp_timestamp.wrapping_add(samples_in_packet)`). A guest therefore
chooses a timestamp increment that no code checks against what the
packet actually contains. Decision 2 closes this as a side effect
of decision 1 rather than as separate work.

**The RDP clipboard bridge is narrow in format but bounded in only
one direction.** The master plan's Phase 4 section asks us to
"confirm it is already narrow enough"; it is not, and the master
plan already says so sixty lines earlier at `:121-127` without the
Phase 4 section having been updated to match. Format is genuinely
narrow: `offer_guest_copies`
(`shakenfist-spice-rdp/src/clipboard.rs:283-310`) offers
`CF_UNICODETEXT` only, `on_file_contents_*` and `on_lock`/`on_unlock`
are no-ops at `:428-442`, and there is no HTML, image or file path.
The client-to-guest direction is bounded, by `client_text(&response,
MAX_CLIENT_TEXT_BYTES)` at `:465-481`. The guest-to-client
direction, `on_format_data_request` at `:365-391`, takes
`channel.clipboard().text()`, runs `lf_to_crlf` and hands the result
to `OwnedFormatDataResponse::new_unicode_string` with no size check,
no refusal and no counter. The only bound anywhere upstream is the
main channel's parse bound, `MAX_AGENT_MESSAGE_SIZE`
(`shakenfist-spice-protocol/src/messages/agent_stream.rs:53`).

Phase 2's held row cites `main_channel.rs:2105` for the clipboard;
after phase 3 that code has moved, and `handle_guest_clipboard` is
now at `:2091` with `GuestClipboard::Data` at `:2122`. Cite the
names, not phase 2's lines.

**The web cursor path has no geometry bound where the RDP path
has one.** `ryll/src/web/cursor.rs:147-156` passes `image.width`
and `image.height` to `png::Encoder::new` exactly as the guest set
them, base64s the result and sends it over the control data
channel. `shakenfist-spice-rdp/src/cursor.rs` scales any pointer
whose longest side exceeds `MAX_POINTER_SIDE` (96) down to fit
(`:28`, `:146-155`). The only bound on the web side is the cursor
cache's `MAX_CURSOR_CACHE_BYTES`
(`shakenfist-spice-renderer/src/channels/cursor.rs:41`), which
bounds the cache rather than any single emission. The RDP side is
the pattern to copy.

**The WebRTC media path exists and is reachable in every build.**
`ryll/Cargo.toml:153` depends on `shakenfist-spice-webrtc`
unconditionally; `--web` is a runtime mode, not a cargo feature,
and the `gui` and `audio` features that `--no-default-features`
removes do not disable it. `WebPlaybackSink::on_opus_packet`
(`ryll/src/web/audio.rs:76-103`) forwards the packet to
`run_audio_pump` (`bridge.rs:2042-2098`), which payloads it into
RTP for a browser. Raw PCM on that path is discarded with a
warn-once at `web/audio.rs:112-122`, so Opus is the whole of it.

**A counter home exists for the clipboard refusal, which was not
obvious.** The RDP relay has no snapshot of any kind, and
`AudioRelay` carries `warn_once!` keys but no counters. However
`MemoryClipboard` is defined in the *renderer*
(`shakenfist-spice-renderer/src/clipboard.rs:73`) and the RDP
bridge holds a `&MemoryClipboard`
(`shakenfist-spice-rdp/src/clipboard.rs:148`), so a counter on it is
reachable both from the refusal site and from the renderer's
snapshot publishing. Decision 5.

**The existing test fixtures survive the gate, contrary to first
appearances.** Every direct `on_opus_packet` call in test code is
made on the relay or the sink — below the gate, which moves the
*caller* in the renderer — so the arbitrary-byte relay tests in
`shakenfist-spice-rdp/src/audio.rs`, the `b"hello-opus"` test in
`ryll/src/web/audio.rs` and `loopback.rs:1217` are all unaffected.
The one test that drives the renderer's DATA arm with Opus,
`a_sink_session_sees_start_packets_decoded_pcm_and_stop`
(`playback.rs:1884`), uses a real decodable `SILENT_STEREO_OPUS`
fixture and keeps passing. No fixture churn is needed; a new
negative test is.

**One thing the survey confirms rather than corrects:** nothing in
this phase's scope was shipped early. `git log cc7c7f6..develop`
has no gateway-shaped commit, issue #692 is still open, and its one
comment is a themed-batch pass noting the defect still reproduces
and was left alone because this plan owns it.

## Decisions

1. **Open question 3 is answered: gate the Opus forward on ryll's
   own decode, and do not build a structural check.** Move the
   `on_opus_packet` call out of the pre-decode position at
   `playback.rs:1291-1294` and into the `Some(pcm)` arm of the
   existing `match decoded` at `:1301`, so a packet reaches a
   third-party decoder only after ryll's own decoder has accepted
   it.

   The master plan framed this as a trade between latency and
   safety. It is not, because the decode already happens on every
   Opus packet whether a sink exists or not: the change is a
   reorder within one arm, not an added decode. What remains of
   the cost is that the forward now waits for a decode that was
   already being performed before the next message is processed.

   The alternative — a structural check on the packet's framing —
   is strictly worse here. It cannot reuse
   `opus_packet_samples_48k`, which validates nothing, so it means
   writing and maintaining a second Opus parser whose own
   correctness becomes a new liability, in order to accept a subset
   of packets that the real decoder is about to judge anyway.

   The risk the master plan raises is real but small: ryll's
   decoder may refuse a packet some client would have played, and
   that audio is then dropped rather than forwarded. The decoder
   in play is libopus-equivalent, so a packet it refuses is one
   RFC 6716 calls invalid, and the existing
   `data_packets_decode_failed` counter makes the drop visible
   rather than silent. This is the decision a reviewer is most
   likely to want revisited, so it is gate 1 of the back brief.

2. **The frame count handed to a sink comes from the decoded PCM,
   not from the TOC estimate.** In the `Some(pcm)` arm the sample
   count is known exactly, so the sink gets `pcm.len()` divided by
   the channel count instead of `opus_packet_samples_48k`'s
   estimate. This closes phase 2's fourth held row — the guest-
   chosen RTP and wave timestamp increment — without a bound, a
   constant or a counter of its own, because after this change no
   guest-supplied number reaches the timestamp arithmetic at all.

   A consequence worth stating: `opus_packet_samples_48k` loses its
   only production call site and becomes test-only. Delete it and
   its helper `samples_per_frame_48k`, with the four unit tests
   that cover them, rather than leaving a validator-shaped function
   lying around for someone to mistake for one later. Its doc
   comment currently claims "the decoder downstream still validates
   the packet on its own", which is the precise belief this phase
   exists to correct, and that is reason enough not to keep it.

3. **#692 gets no new counter.** `data_packets_decode_failed`
   (`playback.rs:1315`) already counts exactly the set of packets
   the gate now refuses to forward, and it is already published and
   already documented. Adding a second counter for the same event
   would make two numbers that must agree forever. The phase
   changes what the existing counter *means* — it now counts
   packets not forwarded, not merely packets not played locally —
   and step 4d says so in the diagnostics docs.

4. **The clipboard's guest-to-client direction is bounded at the
   emission point, and refused rather than truncated.** The check
   goes in `on_format_data_request`
   (`shakenfist-spice-rdp/src/clipboard.rs:365-391`), after
   `lf_to_crlf` so it measures what will actually be sent, and an
   over-cap text answers `OwnedFormatDataResponse::new_error()` —
   the same answer the function already gives for a format it did
   not offer, so the client has a code path for it. Truncating is
   wrong here for `STYLEGUIDE.md`'s stated reason: a truncated
   paste looks like a successful one, and the exception phase 3
   carved for `STREAM_ACTIVATE_REPORT` was explicitly bounded to
   values that tune ryll's own cadence rather than describing data.

   The cap is `MAX_CLIPBOARD_DATA_SIZE`, the same constant the
   client-to-guest direction already uses via
   `MAX_CLIENT_TEXT_BYTES` (`:61`). Picking a smaller number is a
   product judgement about how large a clipboard ought to be, with
   no evidence behind it in this repository; using the existing
   constant leaves one number in the system, already documented,
   and makes the two directions symmetrical. If the counter ever
   fires in a real bug report, that is the evidence for revisiting
   it.

5. **The clipboard refusal counter lives on `MemoryClipboard`**
   (`shakenfist-spice-renderer/src/clipboard.rs:73`), not on the
   RDP bridge. The bridge has no snapshot to publish into and
   giving it one is a larger change than this row justifies, while
   `MemoryClipboard` is already shared between the refusal site and
   the control socket.

   **Corrected during step 4b, in two ways.** This decision as first
   written said to follow `starts_refused`'s publish through a
   channel snapshot. That route does not exist: no snapshot
   publisher can see a concrete `MemoryClipboard` — the main channel
   holds an `Arc<dyn ClipboardBackend>` — and `ChannelSnapshots` has
   no clipboard member. The reachable published surface is the
   control socket's `stats`, which reads the counter off the
   clipboard directly, and that is what the step did.

   It also said the change spends no `PROTOCOL_VERSION` bump,
   because the control-socket view is serde-defaulted. That inverts
   the repository's own rule. `docs/control-socket-protocol.md`'s
   *Versioning* section defines a minor bump as an additive,
   backward-compatible change and then requires that "every field
   added by a minor version is `#[serde(default)]`" — so the default
   is the *consequence* of a bump, not a substitute for one. A new
   object in the `stats` result is exactly the v1.6 `playback` case,
   and `starts_refused` itself spent v1.7. Phase 3 needed no bump
   because its counters went to the bug-report snapshot only, never
   to the control socket, and this plan carried that conclusion
   across to a change on the other surface. **The phase bumps
   `PROTOCOL_VERSION` to 1.9.**

6. **The web cursor's geometry is clamped by scaling, mirroring the
   RDP side, and the two constants stay separate.** Clamp rather
   than refuse: a cursor is presentation, and refusing one leaves
   the user looking at a stale pointer with no way to tell why,
   whereas scaling preserves the function entirely. The RDP side
   already set this precedent and `STYLEGUIDE.md`'s clamp exception
   covers it on the same grounds.

   The arguable half is that this adds a *second* 96-pixel-ish
   constant rather than sharing one scaler between the two sinks.
   Sharing would be less code and it is what a reviewer will ask
   for. The reason not to is that the two caps answer different
   questions: the RDP one is a protocol encode limit — past it the
   pointer fails to encode and the client is dropped, as the
   comment at `shakenfist-spice-rdp/src/cursor.rs:26-28` says —
   while the web one bounds how much PNG and base64 goes down a
   control data channel. A shared constant would assert that those
   two numbers must move together, and they need not. Each file
   gets its own constant, and each doc comment says which question
   it answers and points at the other. This is gate 2 of the back
   brief.

7. **`--web` signalling is out of scope**, because its untrusted
   party is the browser rather than the guest and this plan is
   about guest-origin bytes. The master plan's Phase 4 wording
   conflated signalling with media; the planning commit corrects it
   rather than letting this phase inherit work that belongs to the
   `--web` offer hardening.

8. **Issue #866 stays on the issue.** Phase 3's notes say "phase 4
   owns the choice" about webdav idle-client slots, so this phase
   owes an answer, and the answer is that it is a client-lifecycle
   question with no third party on the far side of it. Nothing in
   this phase's scope touches it and it should not be smuggled in
   because a phase boundary mentioned it. The planning commit adds
   a line to the master plan's *Future work* so the hand-off is
   recorded rather than merely declined here.

9. **Two stale facts found by the completion check are corrected in
   the close-out commit, not left for a reader to trip over.**
   Phase 3's definition of done asks for `grep -c 'PROTOCOL_VERSION:
   &str = "1.7"'` to return 1, but the tree carries `"1.8"`
   (`shakenfist-spice-renderer/src/control/protocol.rs:70`): commit
   `c105813` bumped it on 2026-12-03, which is an ancestor of phase
   3's branch point `b3888f5`, so phase 3's decision 2 held and
   spent no version — only the plan's literal is wrong. And the
   master plan's *Future work* still lists "usbredir does not count
   its LZ4 size refusal in a snapshot counter where webdav does",
   which phase 3's commit `9778a5e` fixed. Both are corrected with
   a dated note rather than a silent edit, because a landed plan is
   a record.

10. **One review item from phase 3 had no durable home and gets
    one.** Phase 3's review round 2 declined its item 9 — surfacing
    a refused `CHANNELS_LIST` as something other than a connection
    timeout — with written reasoning, but the reasoning lives only
    in that plan's prose: there is no issue and no *Future work*
    bullet, so it would have vanished. The close-out commit adds it
    to the master plan's *Future work*. It is not this phase's
    work; it is a diagnostics improvement on a refusal phase 3
    already made correctly.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | high | opus | none | **Gate the Opus forward on ryll's own decode (#692).** Read decisions 1, 2 and 3 of this plan first; the ordering is the whole point and a reviewer will check it. In `shakenfist-spice-renderer/src/channels/playback.rs`, the `audio_mode == audio_data_mode::OPUS` arm of `playback_server::DATA` (opens `:1288`) currently calls the sink at `:1291-1294` *before* `decode_opus` at `:1296`. Move that sink call into the `Some(pcm)` arm of the `match decoded` at `:1301-1318`, beside the existing `on_decoded_pcm` call at `:1305-1309`, so `on_opus_packet` runs only for a packet ryll decoded. Pass the frame count as `pcm.len() / usize::from(self.channels_u8())` (guard a zero channel count, which `PlaybackStart::playable()` at `:1195` should already preclude — if it does, say so in the commit message rather than adding a branch the tests cannot reach) and **not** `opus_packet_samples_48k`. Keep the call after `dur_us` is computed at `:1299` so the sink stays outside the timed span, which the comment at `:1276-1277` requires. The `None` arm keeps its `data_packets_decode_failed` increment at `:1313-1316` and gains nothing: decision 3 says no new counter. Then delete `opus_packet_samples_48k` (`:331-350`) and `samples_per_frame_48k` (`:355`) along with their four unit tests at `:2383-2418` and the import at `:1695`, since `:1292` was the only production call site — confirm that with a `git grep` before deleting rather than trusting this brief. Tests: a new negative test that an undecodable Opus packet reaches no sink but does increment `data_packets_decode_failed`, modelled on `a_sink_session_sees_start_packets_decoded_pcm_and_stop` (`:1884`) which uses the real `SILENT_STEREO_OPUS` fixture and must keep passing unchanged; and a test that the frames value a sink receives equals the decoded sample count per channel rather than a TOC estimate. Do **not** touch `shakenfist-spice-rdp/src/audio.rs`, `shakenfist-spice-webrtc/` or `ryll/src/web/audio.rs` — the gate is in the caller and every sink-side test fixture stays valid, which the survey verified. Do not touch `docs/` or `STYLEGUIDE.md`; step 4d owns both |
| 4b | medium | opus | none | **Bound the clipboard's guest-to-client direction.** Read decisions 4 and 5. In `shakenfist-spice-rdp/src/clipboard.rs`, `on_format_data_request` (`:365-391`) sends `channel.clipboard().text()` through `lf_to_crlf` into `OwnedFormatDataResponse::new_unicode_string` with no size check. Add the check *after* `lf_to_crlf` at `:383`, so it measures the bytes that will actually be sent, against `MAX_CLIPBOARD_DATA_SIZE` — the same constant `MAX_CLIENT_TEXT_BYTES` aliases at `:61` for the opposite direction; reuse it rather than introducing a number. Over the cap: answer `OwnedFormatDataResponse::new_error()`, which the `None` arm at `:388` already does for an unoffered format, and fire `warn_once!` with a fixed key such as `"rdp-clipboard:guest_text:too_large"` — fixed, not per-size, for the reason the comment at `shakenfist-spice-renderer/src/channels/playback.rs:1327-1329` gives. Add the counter to `MemoryClipboard` in `shakenfist-spice-renderer/src/clipboard.rs:73` (the bridge holds a `&MemoryClipboard` at `clipboard.rs:148`, so the refusal site can reach it; an interior-mutability counter is acceptable here since `text()` takes `&self`), and publish it following `starts_refused`'s shape — field, init, `saturating_add`, and the publish into the snapshot as `playback.rs:870`, `:962`, `:1196` and `:1613` do. The control-socket view is serde-defaulted (`shakenfist-spice-renderer/src/control/protocol.rs:711-726`) so **do not** bump `PROTOCOL_VERSION`. Tests: a text one byte over the cap answers an error response and increments the counter; one at the cap sends normally; and the counter survives into the published snapshot. Note that format narrowness is already correct — `offer_guest_copies` at `:283-310` offers `CF_UNICODETEXT` only and the file-contents and lock handlers at `:428-442` are no-ops — so do not add format handling, and do not touch the client-to-guest path at `:465-481`, which is already bounded. Leave `shakenfist-spice-renderer/src/channels/main_channel.rs` alone entirely: the guest-to-*host* clipboard is the master plan's open question 4 and is explicitly out of scope |
| 4c | medium | opus | none | **Clamp the web frontend's cursor geometry.** Read decision 6, including why the constant is not shared. In `ryll/src/web/cursor.rs`, `encode_png` (`:147-156`) passes `image.width` and `image.height` straight into `png::Encoder::new`. Add a `MAX_POINTER_SIDE`-equivalent constant local to this file — pick the same value as the RDP side's 96 (`shakenfist-spice-rdp/src/cursor.rs:28`) — and scale any shape whose longest side exceeds it down to fit before encoding, mirroring the scaling arithmetic at `shakenfist-spice-rdp/src/cursor.rs:146-160`, including its `.max(1)` so a side never scales to zero. Scale the hot spot by the same proportion, as the RDP code does, or the pointer's click point drifts. The doc comment on the new constant must say which question it answers — bounding PNG and base64 volume on the control data channel — and point at the RDP constant as the one that answers the different question, so the next reader does not "unify" them. Do **not** move either scaler into a shared crate and do not change `shakenfist-spice-rdp/src/cursor.rs`. Add a counter for shapes scaled, in the shape of 4b's, published wherever the web cursor path can reach a snapshot; if there is no reachable snapshot home, use a `warn_once!` with a fixed key alone and say so in the hand-back rather than inventing a snapshot — that is a real finding and the management session wants to hear it. Tests: a 200x120 shape encodes at 96x58 or thereabouts with a proportionally scaled hot spot; a 64x64 shape is untouched; a 1x4000 shape keeps a side of at least 1. Note that `MAX_CURSOR_CACHE_BYTES` (`shakenfist-spice-renderer/src/channels/cursor.rs:41`) bounds the cache and not a single emission, so it is not the bound being added and should not be changed |
| 4d | medium | sonnet | none | **Documentation.** Five files, and no new facts: every gate and bound exists in the tree by the time this step runs, so read the code for the specifics rather than this plan. (1) `STYLEGUIDE.md`: add a third convention beside "Server-chosen values" (`:334`) and "Server-supplied text", named for the gateway rule — when ryll re-emits guest-origin bytes to a third party, the third party's decoder is not ryll's validator, so the re-emission is gated on ryll's own acceptance of the bytes or on a bound ryll applies itself. State the Opus gate as the worked example and the clipboard direction as the bounded case. Say explicitly that the rule covers verbatim forwarding and not re-encoding, since both frontends re-encode video and that is deliberately not in scope. (2) `docs/spice-protocol.md`, *Values a server chooses* (opens `:887`): add the clipboard size bound and the cursor geometry clamp in the voice the existing audio-geometry bullet uses — what the value does downstream, and what happens when it fails. (3) `docs/rdp-mode-internals.md` (the relay section is around `:348`): correct the claim that an Opus packet is forwarded "unchanged" as it arrives, which this phase makes false in its ordering, and say the forward now follows ryll's decode. (4) `docs/channel-diagnostics-audit.md` (playback section around `:236`, `starts_refused` at `:242`) and `docs/troubleshooting.md` (`:823` onward): document the new counters the way `starts_refused` is documented — what non-zero means and what to do — **and** amend the existing `data_packets_decode_failed` entry, whose meaning decision 3 changes: it now counts packets that were neither played nor forwarded. (5) `docs/web-frontend.md` or `docs/web-mode-internals.md`, wherever the cursor path is described: note the clamp. `docs/web-mode-internals.md` **also** describes the audio tap as carrying the "packet before decode", which step 4a made false; correct it there the same way as in `docs/rdp-mode-internals.md`. (6) `docs/control-socket-protocol.md`: step 4b bumped `PROTOCOL_VERSION` to 1.9, so sweep every `1.8` that states the current version — the *Versioning* section's "current version is **1.8**", the `protocol_version` field row's "In v1.x this is `\"1.8\"`" and its list of older versions, and the three example `hello` payloads — and add the `clipboard` object to the `stats` result's documentation with its `guest_texts_refused` field marked "From v1.9", in the shape the `playback` object (v1.6) and `starts_refused` (v1.7) use. Leave the prose about the v1.8 `channel_id` feature alone: it describes when that feature arrived and stays correct. **Constraint:** the `docs-line-references` pre-commit hook forbids `path.rs:123`-style references in every markdown file outside `docs/plans/`, so cite names, not lines. Do not update `ARCHITECTURE.md` — the shape of the system has not changed — and do not add bullets to `README.md` |
| 4e | medium | opus | none | **Mutation check.** Follow the `mutation-check` skill, as steps 1d and 3h did. Break, one at a time and restoring between each: the gate's position in 4a (move the `on_opus_packet` call back above `decode_opus` — a test must fail, and it must be the new negative test, not an unrelated one); 4a's frame-count expression (substitute the deleted TOC estimate's constant 960); 4b's comparison operator and its `new_error()` branch; 4b's counter `saturating_add`; 4c's `longest > MAX_CURSOR_SIDE` comparison (its own constant in `ryll/src/web/cursor.rs`, **not** the RDP crate's `MAX_POINTER_SIDE`, which this phase does not touch), its scaling arithmetic, its `.max(1)` and its hot-spot scaling; and `fit_shape`'s two refusals, the zero side and the short pixel buffer. Each must make a test fail and the hand-back must name **which** test — a mutant killed by an unrelated test is a gap, not a pass. Run each mutant under `timeout` (see the user's process guidance) and count a timed-out mutant as killed. Write the result into this plan's *Execution notes* as the previous phases did: mutants, killed, and the test that killed each |

Isolation is `none` throughout: each step touches files no other
step touches. Run them in order; the step table's order is the
commit order. 4a and 4b both add to the renderer's snapshot
publishing but in different structs.

## Risks and mitigations

| Risk | Mitigation |
|------|------------|
| Decision 1's gate drops audio a client would have played, and the first anyone hears of it is a user reporting silence | `data_packets_decode_failed` already exists, is already published and is documented by 4d as now meaning "not forwarded either", so the symptom names its own cause in a bug report. Gate 1 of the back brief puts the trade to Michael before 4a runs, since reversing the ordering afterwards is a revert of one commit |
| A sub-agent "fixes" the guest-to-host clipboard path while in `main_channel.rs`, because it looks worse than the row it was asked to fix | 4b's brief names the file and says to leave it alone; *Scope / Out* says why. The management session checks `git diff --name-only` after 4b: a diff touching `main_channel.rs` is wrong by construction. Open question 4 owns it |
| 4c finds no snapshot home for its counter and invents one, turning a small clamp into a plumbing change | The brief tells it to fall back to a `warn_once!` and report the absence instead. The management session treats a new snapshot struct in 4c's diff as a signal to stop and re-scope |
| Decision 6's two constants drift apart, or a later reviewer unifies them and reintroduces the coupling | Each constant's doc comment states which question it answers and points at the other, and 4d's `STYLEGUIDE.md` section explains the distinction. Gate 2 of the back brief agrees the shape before 4c is written |
| Deleting `opus_packet_samples_48k` in 4a turns out to break something the grep missed, late in the phase | 4a's brief requires a `git grep` before the delete rather than trusting the plan, and the delete is in the same commit as the gate, so a revert restores both together |
| The phase lands the gate but `kerbside`, in the same gateway position, keeps the old behaviour, so the ecosystem is inconsistent | Out of scope by *Scope / Out* and already recorded as the master plan's open question 5. 4d's `STYLEGUIDE.md` rule is the artefact that makes the convention portable, which is the point of writing it there rather than in ryll's own docs |

## Definition of done

* An undecodable Opus packet reaches no sink: a test asserts both
  that no sink callback fired and that `data_packets_decode_failed`
  incremented, and the real `SILENT_STEREO_OPUS` fixture still
  reaches the sink unchanged.
* The frames value a sink receives for a decodable packet equals
  the decoded sample count per channel, asserted against a real
  packet rather than against a constant.
* This command prints nothing — the estimating helper is gone from
  the code, not merely unused. The pathspec is required because
  three plan files name the helper in prose and always will, which
  the criterion missed as first written:

  ```
  git grep -n 'opus_packet_samples_48k\|samples_per_frame_48k' \
      -- ':!docs/plans/*'
  ```

* A guest clipboard text one byte over `MAX_CLIPBOARD_DATA_SIZE`
  produces an error response to the RDP client and increments a
  counter that reaches the published snapshot; one at the cap is
  sent. Both asserted.
* `git grep -n 'MAX_CLIENT_TEXT_BYTES\|MAX_CLIPBOARD_DATA_SIZE'`
  shows the guest-to-client check using the existing constant, with
  no new size literal introduced in `clipboard.rs`.
* A cursor shape larger than the web clamp on its longest side is
  encoded at or below the clamp with a proportionally scaled hot
  spot, and one at or below it is encoded unscaled. Both asserted,
  and no side ever encodes as zero.
* `shakenfist-spice-rdp/src/cursor.rs` is unchanged by this phase
  (`git diff --stat develop.. -- shakenfist-spice-rdp/src/cursor.rs`
  is empty), and `main_channel.rs` is unchanged by 4b.
* `STYLEGUIDE.md` states the gateway rule, and states that it
  covers verbatim forwarding rather than re-encoding.
* `PROTOCOL_VERSION` is `1.9`, and no `1.8` remains anywhere in the
  tree as a claim about the *current* version. This command prints
  only prose about when the v1.8 `channel_id` feature arrived:

  ```
  git grep -n '1\.8'
  ```
* No fact about the Opus forward's ordering is stated differently
  on two pages: `docs/rdp-mode-internals.md` no longer says a
  packet is forwarded as it arrived, and
  `docs/channel-diagnostics-audit.md` and `docs/troubleshooting.md`
  agree on what `data_packets_decode_failed` now counts.
* This command prints nothing (the line-reference hook's rule,
  checked before the hook runs):

  ```
  git grep -nE '\b[A-Za-z0-9_./-]+\.(rs|toml|sh|ya?ml):[0-9]+' -- \
      '*.md' ':!docs/plans/*'
  ```

* `pre-commit run --all-files` passes, and `make test` passes.
* Every gate, bound and counter this phase adds has a mutant in
  4e's table with the named test that killed it.
* Issue #692 is closed by the pull request body, not by hand.
* The master plan's Phase 4 section and open question 3 no longer
  make any of the three claims the survey found stale, and the
  phase 3 row carries its merge commit.

## Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.

Two gates, because each is cheap to agree and expensive to redo:

1. **Before 4a**, confirm decision 1 — that the Opus forward is
   gated on ryll's own decode rather than on a structural check of
   the packet, on the grounds that the decode is already
   unconditional and a structural check would mean a second Opus
   parser. The alternative accepts a guest packet that ryll's
   decoder would refuse, in exchange for never dropping audio a
   client might have played. This is the decision the master plan
   left open and the one a reviewer is most likely to challenge.
2. **Before 4c**, confirm decision 6's shape — a second, separate
   clamp constant for the web cursor path with a doc comment
   explaining why it is not shared with the RDP one, rather than
   one scaler extracted into a shared crate.

Decision 4's choice of cap (reusing the 100 MiB clipboard constant
for symmetry rather than picking a smaller number for the RDP
direction) does not gate a step, but it is the second most likely
thing a reviewer will want revisited, so raise it at the back brief
rather than at the pull request.

## Execution notes

**2026-12-10 (+1100).** Back brief answered before any step ran. All
four questions came back as planned, so no decision changed: decision
1 (gate the Opus forward on ryll's own decode rather than on a
structural packet check), decision 6 (a second clamp constant for the
web cursor path, documented as to why it is not shared with the RDP
one) and decision 4's cap (reuse the existing clipboard constant for
both directions rather than pick a smaller number for the RDP
direction). The operator also granted this session permission to push
the branch and open the pull request once the definition of done has
been run, which the plan did not assume.

Steps run sequentially in the one worktree rather than in parallel:
every step writes to it and each runs `make test` and `pre-commit`,
which would trip over another step's half-finished work. 4d follows
the code steps because it documents what is in the tree rather than
what the plan predicted, and 4e is last because it mutates what the
others add.

**Step 4a.** Two corrections to this plan, both found by the step
rather than by planning.

The definition of done's `git grep` for the retired helper could
never have printed nothing: phase 2's inventory, the master plan and
this plan all name `opus_packet_samples_48k` in prose, and always
will. The criterion needed the same `':!docs/plans/*'` pathspec its
sibling line-reference grep already carried, and now has it. The
code-level deletion is complete.

The row said four unit tests covered the retired helpers; there are
five, because `samples_per_frame_48k_celt_only_20ms_is_960` covers
the sibling helper. All five tested only the deleted functions and
all five went, which is why the renderer's lib test count falls from
616 to 613 while this step adds two tests.

Two things the row did not ask for were kept deliberately. The step
rewrote `playback_sink.rs`'s module doc and the `on_opus_packet`
rustdoc, which said the sink sees each packet "before decode" and
described `samples_in_packet` as read out of the packet: both became
false, and leaving a trait's documented contract contradicting its
only caller is worse than a slightly wider diff. It is source
rustdoc rather than `docs/`, so step 4d does not own it. The
management session made the same correction in
`shakenfist-spice-webrtc/src/bridge.rs`'s `run_audio_pump` rustdoc,
which the step was told not to touch and which still called the tap
a pre-decode one.

Both of those rustdocs also carried a claim that shorter Opus frames
from spice-server run to "256 samples" (5.33 ms). That is not a legal
Opus frame size at 48 kHz — RFC 6716 allows 120, 240, 480, 960, 1920
and 2880 — so the claim was wrong before this phase and is now also
unreachable, because the count is measured from decoded PCM rather
than guessed. Removed in both places rather than carried forward.

No zero-channel guard was added on the new divisor. `Some(pcm)`
requires a decoder, a decoder exists only for a START that
`PlaybackStart::playable()` accepted, and that predicate's
`MIN_CHANNELS` is 1; `self.channels` changes nowhere else. The row
anticipated this and asked for it to be said rather than branched on,
and the invariant is stated in the comment at the call site.

The source-size ratchet bit at first, and the step answered it by
condensing its own comment and rewriting both new tests in the file's
existing full-call-sequence assertion style rather than by raising
the baseline. `tools/source-size-baseline` is unchanged, and the
rewritten tests additionally assert that the packet callback fires
before the decoded-PCM one. `make test` 613 renderer lib tests, 0
failed across the workspace; `make lint` and `pre-commit run
--all-files` both clean, reproduced in the management session.

**Step 4b.** Two corrections to decision 5, both found by the step,
and the more interesting one is a mistake this plan made rather than
one the step made.

The publish route decision 5 named does not exist. It said to follow
`starts_refused` into a channel snapshot, but no snapshot publisher
can see a concrete `MemoryClipboard` -- the main channel holds an
`Arc<dyn ClipboardBackend>` -- and `ChannelSnapshots` has no
clipboard member. The step routed the counter through the control
socket's `stats`, which reads it off the clipboard directly, and
that is the only published surface that can reach it. No renderer
channel sees the refusal in the first place: whoever re-emits the
guest's text makes it.

That made the version question live, and decision 5 had it backwards.
The plan said the change spends no `PROTOCOL_VERSION` bump because
the view is serde-defaulted. The repository's own rule says the
opposite: a minor bump is an additive change, and `#[serde(default)]`
is what a minor version *requires*, not what excuses one. The `stats`
result's `playback` object spent v1.6 and `starts_refused` spent v1.7,
both the same shape of addition. Phase 3 correctly spent nothing
because its counters went to the bug-report snapshot alone, and this
plan carried that across to the control socket, where it does not
hold. The phase therefore bumps `PROTOCOL_VERSION` to 1.9, the step's
`clipboard` object is marked `(v1.9)` beside `playback`'s `(v1.6)`,
and step 4d's row grew a sixth file to sweep the version through
`docs/control-socket-protocol.md`.

Two further judgement calls, both resolved in the management session.
`handle_stats` now takes `&SessionHandles` rather than three field
references; it needs three of them, so the struct beats a fourth
parameter, and it was kept. And the step had dropped a socket-level
test asserting a non-zero count, to stay inside the file's size
baseline, leaving a mutant that returned `ClipboardStats::default()`
able to survive step 4e. That trade was refused: a known coverage
hole is worse than a larger file, and the ratchet hook's own message
offers raising the baseline with a stated reason as the sanctioned
path. The test is restored and
`shakenfist-spice-renderer/tests/control_socket.rs`'s baseline goes
from 2,646 to 2,681, which the pull request description justifies.
It asserts the object reads zero before any refusal, so it is
present rather than absent, and two afterwards, so it is measured
rather than defaulted.

`make test` 0 failed across 23 suites, reproduced in the management
session; rdp lib 154, renderer lib 615, control socket 48. `make
lint` and `pre-commit run --all-files` clean.

One cost worth recording: the two cap tests allocate on the order of
100 to 400 MiB each, because they test against the real constant
rather than a convenient small one, and the RDP lib suite goes from
roughly 5 seconds to between 11 and 18. Kept, because a bound tested
at a stand-in number is not the bound the code ships, and the helper
is separately tested at a small limit to prove the measurement
happens after the CRLF conversion.

**Step 4c.** No corrections to the plan this time; the row anticipated
what the step found. Recorded here because two of them are judgement
calls that outlived the step.

**There is no published home for a count of scaled shapes, so there
is no count.** The step examined three candidates and reported all
three. `WebState`'s atomics are published nowhere -- one of them
carries a doc comment saying nothing in production reads it. The
control socket's `stats` could take a `cursor` or `web` object, but
that is an additive view costing another `PROTOCOL_VERSION` bump and
another documentation sweep, one step after this phase already spent
1.9 on the clipboard, which is out of proportion to a cursor counter.
The renderer's `ChannelSnapshots.cursor` is genuinely cheap to reach
-- one clone before the move in `run_web` and one parameter -- but it
is the SPICE cursor *channel's* struct, and filing a counter for
ryll's own web re-encode under a channel that did not do the scaling
would mislabel it; in web mode it is also only read under
`--pedantic`. The refusal is therefore a fixed-key `warn_once!`
alone. That is the row's stated fallback rather than a workaround,
and the absence is the finding: ryll's web frontend has no published
diagnostic surface of its own, which is a gap a later plan may want
to close properly rather than by hanging one counter off a
convenient neighbour.

**`fit_shape` now refuses a zero side or a pixel buffer shorter than
its geometry**, where previously the `png` encoder rejected the shape
a step later. Kept: the scaling path indexes that buffer, so it needs
the bound before it reads, and this brings the web path in line with
the RDP path, which has made both checks from the start. It is a
prerequisite of the scaling rather than scope creep, and both
refusals land in the same existing `warn!`.

The constant is named `MAX_CURSOR_SIDE` rather than reusing the RDP
side's `MAX_POINTER_SIDE` name, so that a grep cannot read the two as
one constant -- which is decision 6's whole point carried into the
naming. Step 4e's row was corrected to name it, because as written it
would have sent the mutation check at the RDP constant that this
phase does not touch.

`make test` 0 failed across 23 suites, reproduced in the management
session; ryll bin 545 to 550. `make lint` clean and it covers the
no-default-features lane for `ryll`, which matters because
`ryll/src/web/` is where an ungated import would break the slim
build. `pre-commit run --all-files` clean, with no baseline change.

**Step 4d.** The gateway rule is now a `STYLEGUIDE.md` section of its
own, between the two conventions phases 1 and 3 added. It states both
gating modes -- on ryll's own acceptance, as the Opus forward does, and
on a bound ryll applies itself, as the clipboard direction does -- says
that a bound existing for a different reason is a different constant
even when the numbers match, and says the rule covers verbatim
forwarding rather than re-encoding, since both frontends re-encode
video and that is out of scope. That section, not this plan, is what
makes the convention portable to the ecosystem's other repositories.

Two facts the row predicted did not survive contact with the tree, and
the step reported both rather than writing them anyway. The row asked
for "the new counters" in the diagnostics documentation: 4a added
none, by decision 3, and 4c found no published home for one, so the
only new counter documented is the clipboard's, and it is documented
on the control socket rather than under a channel because that is
where it is published. The cursor clamp is documented as logged once
and not counted, which is what the code does.

`data_packets_decode_failed` changed meaning rather than gaining a
sibling, so it is amended in three places that now agree word for
word: it counts packets neither played nor forwarded. The management
session also corrected its field comment in
`shakenfist-spice-renderer/src/snapshots.rs`, which the step flagged
as incomplete but left alone as code.

Two extras kept. The step added a sentence on the guest-to-client
clipboard bound to `docs/rdp-mode-internals.md`'s clipboard section,
which the row did not list but which documents the bridge the bound
now governs. And in bumping `docs/control-socket-protocol.md` to 1.9
it also advanced the illustrative version numbers in the
minor-mismatch examples and the transcript; those exist to show what
a current server does, so they follow the current version. Every
other `1.8` in the tree is historical -- when `channel_id` arrived,
what a pre-1.8 server could not say -- and was correctly left.

`pre-commit run --all-files`, `make test` (23 suites, 0 failed) and
`make lint` including the slim-renderer lane all clean, reproduced in
the management session.

### Step 4e: mutation check

Run with the `mutation-check` skill's helper (`~/bin/mutation-check`),
14 mutants, each applied to the worktree one at a time and restored
before the next. The mutants were grouped into four runs by the target
that should notice them rather than run whole-workspace each -- the
renderer's `channels::playback` lib tests, the RDP crate's `clipboard`
lib tests, the renderer's lib plus its `control_socket` integration
test, and `ryll`'s `web::cursor` tests -- each through the
devcontainer the way `make test` does (the `docker run` line from
`make -n test`, with narrower cargo arguments and `--no-fail-fast`),
under `timeout --signal=KILL 1500` in the container and the helper's
own 1800 s per-mutant timeout outside it. **No mutant timed out.** The
two that survived their narrow run were re-run against the whole
workspace (`cargo test --frozen --workspace --no-fail-fast --features
shakenfist-spice-compression/encode,ryll/rdp`) before being called
survivors, and survived that too. The helper verified afterwards that
every file was byte-for-byte as it found it.

**First run: 12 killed, 0 timed out, 2 survived.** Both survivors
were 4c's, and both were missing tests rather than missing code, so
this step reported them instead of writing the tests: a test that
kills a mutant belongs to the step that owns the code. Both were then
closed in `ryll/src/web/cursor.rs` and both mutants re-run and killed
-- see *Survivors closed* below. **Final: 14 mutants, 14 killed.**

| # | Mutant | Outcome | Killed by |
|---|--------|---------|-----------|
| 1 | 4a: the `on_opus_packet` call moves back above `decode_opus` | killed | `channels::playback::tests::an_undecodable_opus_packet_reaches_no_sink`, `a_sinks_frame_count_comes_from_the_decoded_samples` |
| 2 | 4a: the frame count becomes the deleted estimate's constant 960 | killed | `channels::playback::tests::a_sinks_frame_count_comes_from_the_decoded_samples` |
| 3 | 4b: `guest_text`'s `>` becomes `>=` | killed | `clipboard::tests::a_data_request_for_text_at_the_limit_is_answered_with_the_text`, `the_guests_text_is_sent_up_to_the_limit_once_its_line_endings_are_crlf` |
| 4 | 4b: `guest_text`'s `>` becomes `<` | killed | `clipboard::tests::a_data_request_for_text_over_the_limit_is_answered_with_an_error_and_counted`, `the_guests_text_is_sent_up_to_the_limit_once_its_line_endings_are_crlf`, `a_data_request_is_answered_with_crlf_utf16_text` |
| 5 | 4b: the over-cap path sends the text anyway instead of `new_error()` | killed | `clipboard::tests::a_data_request_for_text_over_the_limit_is_answered_with_an_error_and_counted` |
| 6 | 4b: `note_guest_text_refused` latches at one rather than adding | killed | `clipboard::tests::refused_guest_texts_are_counted_and_change_nothing_else`, `stats_reports_guest_clipboard_texts_refused` |
| 7 | 4b: `handle_stats` emits `ClipboardStats::default()` | killed | `stats_reports_guest_clipboard_texts_refused` |
| 8 | 4c: `longest <= MAX_CURSOR_SIDE` becomes `>=` | killed | `web::cursor::tests::oversized_shape_is_scaled_to_fit_with_its_hot_spot`, `shape_inside_the_bound_is_untouched`, `long_thin_shape_keeps_a_side_of_at_least_one`, `encode_shape_produces_png_envelope`, `encode_shape_sends_the_scaled_geometry_and_hot_spot` |
| 9 | 4c: `longest <= MAX_CURSOR_SIDE` becomes `<` (the boundary) | **SURVIVED** | — |
| 10 | 4c: the scaling transposes `MAX_CURSOR_SIDE` and `longest` | killed | `web::cursor::tests::oversized_shape_is_scaled_to_fit_with_its_hot_spot`, `long_thin_shape_keeps_a_side_of_at_least_one`, `encode_shape_sends_the_scaled_geometry_and_hot_spot` |
| 11 | 4c: the scaling's `.max(1)` goes | killed | `web::cursor::tests::long_thin_shape_keeps_a_side_of_at_least_one` |
| 12 | 4c: the guest's unscaled hot spot passes through | killed | `web::cursor::tests::oversized_shape_is_scaled_to_fit_with_its_hot_spot`, `encode_shape_sends_the_scaled_geometry_and_hot_spot`, `long_thin_shape_keeps_a_side_of_at_least_one` |
| 13 | 4c: `fit_shape`'s zero-side refusal goes | **SURVIVED** | — |
| 14 | 4c: `fit_shape`'s short-pixel-buffer refusal goes | killed | `web::cursor::tests::shape_shorter_than_its_geometry_is_refused` |

Every kill names a test that is about the behaviour the mutant broke,
so there is no kill-by-an-unrelated-test among them. Two are worth a
word. Mutant 1 could not be made to break the gate's position alone:
above `decode_opus` there is no decoded PCM to measure, so the
pre-decode tap necessarily carries the estimate's 960 with it, which
is why the frame-count test fails beside the negative test the row
asked for. The negative test is there, and it is the one that proves
the gate. Mutant 8's five failures are all real: inverting the
comparison scales every shape inside the bound and passes every shape
outside it, so both sides of the clamp are wrong at once.

**Survivor 9 -- nothing tests the clamp at exactly
`MAX_CURSOR_SIDE`.** `shape_inside_the_bound_is_untouched` uses 64 and
`oversized_shape_is_scaled_to_fit_with_its_hot_spot` uses 200, so a
96-a-side shape is never fitted. Under `<` such a shape takes the
scaling path and comes out at 96x96 with the same hot spot, so the
image on the wire is identical; what changes is that its pixels are
copied rather than borrowed and the `web:cursor:shape_scaled`
warn-once key fires for a shape that was never scaled. The missing
test is a boundary twin of `shape_inside_the_bound_is_untouched` at
exactly `MAX_CURSOR_SIDE`, asserting the borrowed pixels and the
absence of that warn key. Low severity -- a needless copy and a
misleading diagnostic, not a bound that fails to hold.

**Survivor 13 -- `fit_shape` is never called with a zero side.** The
step added the refusal and no test for it; `shape_shorter_than_its_geometry_is_refused`
covers only its sibling. Reading the code rather than measuring it,
the refusal is doing more than tidying up an error message: a 0-by-N
shape with N over the cap scales to 1-by-96 against a zero-length
pixel slice, and the scaling loop indexes it, so without the refusal
that shape panics the web cursor relay instead of being refused. A
0x0 shape is the milder case -- the `png` encoder rejects it a step
later, which is the pre-4c behaviour. The missing tests are
`fit_shape` on a 0x0 and on a 0-by-over-the-cap shape, both expected
to be `Err`, beside the short-buffer one.

Reproduction: `/srv/nobackups/claude-tmp/claude-1000/s/507959258935/scratchpad/step-4e/make-mutants.py`
writes the four mutants files and `run-cargo.sh` beside it runs cargo
in the devcontainer; this step changed no code, and the worktree was
clean when it finished.

**Survivors closed.** Three tests were added to
`ryll/src/web/cursor.rs`, and both surviving mutants were re-applied
afterwards and died.

| Mutant | Now killed by |
|--------|---------------|
| 9: the clamp's boundary (`<=` becomes `<`) | `web::cursor::tests::shape_at_the_bound_is_borrowed_not_scaled` |
| 13: `fit_shape`'s zero-side refusal goes | `web::cursor::tests::zero_sized_shape_is_refused`, `zero_width_shape_over_the_bound_is_refused` |

Survivor 13's reading was confirmed by measurement rather than left
as a code reading. With the refusal deleted,
`zero_width_shape_over_the_bound_is_refused` does not merely fail its
assertion: it panics inside `fit_shape` at the resampling loop's
slice index, which is the failure the refusal exists to prevent. That
run was made in the management session against a copy of the file,
restored from the copy afterwards and checked by hash.

One deliberate departure from what this step asked for. The boundary
test does not assert that the `web:cursor:shape_scaled` key stayed
unregistered, which would have been the most direct expression of the
mutant's effect, because the warn-once registry is process-wide with
no reset between tests and a sibling test firing the same key would
make the assertion pass or fail on test order. The test asserts the
`Cow` is still borrowed instead: order-independent, and it kills the
mutant, since the scaling path always produces an owned buffer. The
test says so in a comment.

`ryll`'s binary tests go 550 to 553. `make test`, `make lint` and
`pre-commit run --all-files` clean after the additions.
