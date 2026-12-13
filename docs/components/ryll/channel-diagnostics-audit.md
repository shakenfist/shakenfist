# Channel diagnostics audit

## Why this doc exists

Every active SPICE channel should surface enough state in a bug report
that an operator can characterise its current behaviour without
re-running the session with extra logging. This document records the
per-channel observability audit as a living checklist: when a new
channel is added, a new section should be added here before the channel
lands. The audit was originally motivated by an audio-silence bug whose
bug report contained no packet counts, no decoder errors, and no
device-side stats to distinguish between competing hypotheses (history
in [PLAN-stream-caps-and-flap](/components/ryll/plans/PLAN-stream-caps-and-flap/)).

## Current audit matrix

Field counts are the number of public fields on the channel's snapshot
struct in `shakenfist-spice-renderer/src/snapshots.rs` (last verified
2026-11-30, by counting them). Update the **Fields** and **Notes** columns when a
channel's snapshot changes.

| Channel | Fields | Channel-specific signals | Notes |
|---|---|---|---|
| display | 64 | rich: per-stream counters, decoder backends, decode rings, STREAM_REPORT, destroyed-streams ring | no per-opcode maps — deliberate, see below |
| main | 36 | mm_time tracking, session_id, keepalive_timeout_fired, agent request/reply stats | complete |
| inputs | 18 | motion_count, recent_events, recent_motion | complete |
| cursor | 18 | cache_entries, cache_contents, ack-window state | complete |
| playback | 37 | full session / decode / device pipeline, output device and stream-failure state | complete |
| usbredir | 20 | caps handshake, redirected-device list, connect/disconnect totals | complete |
| webdav | 20 | HTTP request/response counters | complete |
| record | 0 | channel skipped at link time | intentional — see below |

## Minimum diagnostic baseline

Every channel snapshot publishes the eight transport common fields
plus the four per-opcode baseline fields. The one exception is
display, which carries the transport common fields but not the
per-opcode maps — its per-stream instrumentation was judged sufficient
(see the display section below). The baseline fields are declared
inline per snapshot struct rather than via a shared
`#[serde(flatten)]`'d struct — less DRY but avoids the serde-flatten
footgun and is consistent with the rest of the file.

### Transport common (universal)

| Field | Description |
|---|---|
| `bytes_in` | Total bytes received on this channel since session start |
| `bytes_out` | Total bytes sent on this channel since session start |
| `last_recv_ts_secs` | Wall-clock timestamp (seconds) of the most recent received message; None if nothing received yet |
| `last_send_ts_secs` | Wall-clock timestamp (seconds) of the most recent sent message; None if nothing sent yet |
| `ping_recv_count` | Number of PING messages received from the server |
| `pong_send_count` | Number of PONG replies sent to the server |
| `last_ping_recv_ts_secs` | Timestamp of the most recent PING received; None if no PING received yet |
| `writer_dropped_count` | Number of outbound writes dropped because the write queue was full |

### Per-opcode baseline (all channels)

| Field | Description |
|---|---|
| `messages_recv_by_opcode` | Map of server-opcode → receive count since session start; gives a complete picture of what message types the server has sent on this channel |
| `messages_send_by_opcode` | Map of client-opcode → send count since session start |
| `last_unknown_opcode` | The most recent opcode the channel received but did not recognise; surfaces protocol-coverage gaps that `warn_once` would otherwise swallow silently |
| `unknown_opcode_count` | Total number of unrecognised opcodes received since session start |

All four are produced by the shared `OpcodeCounters` type in
`shakenfist-spice-renderer/src/opcode_counters.rs`, which every
channel owns one of. Two properties of that type matter when reading
a report:

- **Only named opcodes get a map entry.** The receive opcode is a
  server-chosen `u16`, so an unbounded map is a denial-of-service
  primitive: ~65 000 header-only messages (about 400 KB, sent once)
  would leave every later snapshot publish cloning a 65 000-node map
  under the snapshot mutex. An opcode the protocol crate's
  `message_names` table has no name for therefore folds into
  `last_unknown_opcode` / `unknown_opcode_count` instead of growing
  `messages_recv_by_opcode`.
- **`unknown_opcode_count` covers two cases.** An opcode with no
  protocol name at all, and a named opcode that reached the
  handler's catch-all arm (a real coverage gap). Each message is
  counted once, never both.

A `recent_action_ring` field (a bounded ring of structured
"interesting event" rows) was discussed as a fifth baseline addition
but is deferred — display's `recent_decodes` is the only precedent and
promoting it to every channel adds complexity without a clear
immediate payoff. Revisit if a future channel needs a time-ordered
event log.

Every snapshot has a serialiser test in
`shakenfist-spice-renderer/tests/snapshots.rs`
(`test_<channel>_snapshot_serialises`) that constructs a fully
populated snapshot, serialises it to JSON, and asserts each field is
present — catching serde renames before they reach a real bug report.

## Per-channel state

### display

The display channel carries rich channel-specific instrumentation:
per-stream packet/decode/frame counters, the active video decoder
backend per stream (`video_decoder_backend`, e.g. "MJPEG (ImageIO)"
or "H264 (openh264)"; the older `mjpeg_decoder_backend` field is
retained for backwards compatibility with bug-report consumers that
key on it), recent decode-duration rings, STREAM_REPORT fields, and a
`streams_recently_destroyed` ring that feeds the stream-flap
notifications.

Display carries the four per-opcode baseline fields like every other
channel. It also carries two stream-safety counters and two counters
for server-chosen values it bounded:

- `streams_rejected_total` — `STREAM_CREATE` messages refused
  because the concurrent-stream cap (`MAX_CONCURRENT_STREAMS`, 16)
  was already reached. `stream_id` is a server-chosen `u32` and each
  open stream owns a video decoder — an H.264 decoder costs
  megabytes — so an uncapped map is a memory-exhaustion primitive. A
  non-zero value means the server asked for more concurrent streams
  than the client will carry decoders for.
- A re-`STREAM_CREATE` on a stream id that is still open retires the
  previous stream through the normal teardown path, so it appears in
  `streams_recently_destroyed` and is counted in
  `streams_destroyed_total`. It is exempt from the cap, since
  replacing an entry cannot grow the map, and the replacement
  decoder is built *before* the teardown: a re-create naming a codec
  this build cannot decode is ignored outright rather than
  destroying the working stream and failing to replace it.
- `activate_reports_clamped` — `STREAM_ACTIVATE_REPORT` messages with
  a window below `STREAM_REPORT_MIN_WINDOW_SIZE` (5 frames) or a
  timeout outside 100 to 60,000 ms, which ryll raised or lowered to the
  bound. One per message, not per field. A window of zero or one would
  otherwise make a report fire on every frame. Non-zero means the
  server asked for a cadence below the floor or a timeout outside the
  range; a window under 5 is raised to 5, which an honest server
  asking for 2 also meets. Counted where the message is decoded,
  before the stream it names is looked up, so it records what the
  server asked for rather than what was applied -- a report for a
  stream that does not exist is counted and then dropped.
- `glz_dictionary_cross_refs_abandoned` — GLZ cross-image references
  skipped without waiting because the image being decoded had already
  spent its single 100 ms wait budget. Nothing is refused: the
  reference is treated as unsatisfied, like one to an evicted id.
  Counted on the dictionary shared by every display channel, so it
  spans the session. Non-zero means an image referenced ids the
  dictionary did not have: a server encoding against a window ryll has
  already dropped, or one trying to hold the display channel's task.

`image_cache_ids` is the 64 most recently used cache keys, MRU
first — not the full key set. The cache can hold millions of entries
and the snapshot is republished on every send; `image_cache_entries`
carries the true total.

### main

Main has session identity (`session_id`), multimedia clock state
(`mm_time_now`, `mm_time_set_count`, `last_mm_time_set_ts_secs` — a
frozen clock with a non-advancing set count points at the server
having stopped sending `MULTI_MEDIA_TIME` ticks),
keepalive-timeout bookkeeping (`keepalive_timeout_fired`), agent
round-trip stats (see below), and the four per-opcode baseline
fields.

The agent round-trip stats track vdagent-mediated requests that
expect a `VD_AGENT_REPLY` (today: `VD_AGENT_MONITORS_CONFIG`):
`agent_request_count`, `agent_reply_count`,
`agent_reply_error_count` (replies whose error field is not `VD_AGENT_SUCCESS`, 1),
`last_agent_reply_ts_secs`, `last_agent_reply_lag_us`, a bounded
`recent_agent_reply_lag_us` ring, and
`outstanding_agent_request_count`. That last one is not a stall
signal: on QXL guests the agent never sees `MONITORS_CONFIG`, so no
reply comes. Stalls are read from agent token starvation instead:
`agent_tokens`, `queued_agent_message_count`,
`agent_starved_since_ts_secs` and `agent_stall_count`.

No channel has client-keepalive send counters. Main's
spurious-PONG keepalive was a band-aid made redundant when the
underlying main-channel wedge was fixed (`370d8ce5`), and the
inputs channel's KEY_MODIFIERS restatement, kept on the same
hypothesis, was removed because the server applies KEY_MODIFIERS
by toggling the guest's locks: each restatement undid a lock
changed from inside the guest or by another client (#517).

`channel_lists_refused` counts `CHANNELS_LIST` messages dropped whole
because they held more than `ChannelsList::MAX_CHANNEL_ENTRIES` (64)
entries. A real session lists about a dozen. Non-zero means the server
offered a list ryll would otherwise have turned into thousands of
connections; the session ran on with whatever list it had already
accepted, so if the refused list was the first there is main and no
picture. The link planner's own per-type skips (`too many heads` past
16 displays or cursors, a second playback, inputs, usbredir or webdav)
are logged but not counted.

One nuance: the per-opcode map is less useful on main than on other
channels because the agent-related opcodes (`VD_AGENT_*`) are nested
under main's payload framing — a flat opcode map at the main-channel
level won't distinguish agent message subtypes. The agent stats above
cover flow control and the request/reply cycle; for deeper agent
traffic inspection, decode the `AGENT_DATA` payloads in the bug
report's `traffic.pcap`.

### inputs

Inputs has `motion_count`, `button_state`, `secs_since_last_key`, two
rings of recent input with timestamps — `recent_events` for keys,
buttons and modifiers, and `recent_motion` for pointer moves — and the
four per-opcode baseline fields. The rings are separate because motion
arrives fast enough to evict every click and key from a shared one
within two seconds (#432). No
channel-specific gaps identified.

### cursor

Cursor has `cache_entries` (current number of cached cursors),
`cache_contents` (a summary of what is cached), ack-window state
(`ack_generation`, `ack_window`, `message_count`, `last_ack`), and
the four per-opcode baseline fields. No channel-specific gaps
identified.

### playback

Playback's channel-specific fields close the gap that motivated this
audit: without them, an operator reading a playback snapshot could
not tell whether the server sent any audio data, whether the client
decoded it, or whether the audio device actually consumed it. The
snapshot surfaces:

**Session metadata:**
- `channel_linked` — whether a running playback channel has
  published the snapshot; `false` in a build without the `audio`
  feature, a session with no playback channel, or once the channel
  has closed, which an all-zero snapshot
  otherwise cannot be told apart from
- `current_session` — populated while a playback session is active:
  when it started (`started_at_secs`), the multimedia clock value the
  server assigned at start (`mm_time_at_start`), and the negotiated
  `sample_rate_hz`, `channels`, and `codec` (Opus, raw PCM, or an
  unrecognised codec number)
- `start_count` / `stop_count` — cumulative `PLAYBACK_START` /
  `PLAYBACK_STOP` messages received since session open; `start_count`
  counts only the STARTs that were acted on
- `starts_refused` — cumulative `PLAYBACK_START` messages dropped
  because the channel count or sample rate they declared was outside
  what any output could serve. No real server sends one, so a non-zero
  value means the server is malformed or adversarial
- `last_volume_per_channel`, `last_mute`, `last_latency_ms` — the
  most recent volume, mute, and latency-hint values set by the server

**Data plumbing:**
- `data_packets_received` / `data_packets_decoded` /
  `data_packets_decode_failed` — `PLAYBACK_DATA` packet counters.
  `data_packets_decode_failed` counts Opus packets ryll's decoder
  rejected, which were therefore neither played nor forwarded: in
  `--rdp` and `--web` modes the packet reaches the RDP client or the
  browser only after ryll has decoded it.
- `data_bytes_received` — total compressed bytes received
- `pcm_bytes_produced` — total PCM bytes produced by the decoder
- `recent_decode_durations_us` — a recent ring of per-packet decode
  durations in microseconds, for spotting decode-latency spikes

**Device pipeline (fed from audio-thread atomics):**
- `device_callbacks_total` — cpal output-callback invocations since
  the most recent device open (proves the audio device is pulling)
- `device_underrun_count` — callbacks where the ring buffer had zero
  ready samples at entry: true underruns where we handed the device
  silence. A callback that found the consumer state locked by a
  dying stream's last callback also hands over silence and is counted
  here
- `ring_overflow_count` — decoded samples dropped because the ring
  buffer was full (decoder running ahead of the device clock)
- `samples_consumed_total` — samples consumed by the device since the
  most recent device open
- `device_xrun_count` — buffer under- or overruns the platform itself
  reported on the output stream, as distinct from ryll running dry

**Output stream:**
- `output` — the device the session is playing through, with the
  sample rate, channel count and sample format the stream was opened
  with; `None` when no stream is playing
- `output_error` — why the last attempt to open or keep a stream
  failed, cleared when one starts
- `output_streams_started` / `output_failure_count` /
  `output_reroute_count` — streams opened (including rebuilds),
  failures (including each retry), and platform reroutes to a new
  default device
- `data_packets_unsupported_codec` — DATA packets dropped because the
  server negotiated a codec ryll cannot play

Together these answer: "did the server send audio? did we decode it?
did the device pull it, and which device was it?" — the questions an
audio-silence bug report needs, verified against a live session to
confirm the instrumentation distinguishes the failure modes as
designed. ryll's own volume slider and mute button are recorded in
`session.json` (`audio_volume_percent`, `audio_muted`), since they
apply on top of anything the guest sends.

### usbredir

**Handshake:**
- `server_caps` / `client_caps` — the capability bitmaps observed and
  sent during the usbredir hello exchange

**Device tracking:**
- `redirected_devices` — the list of currently-redirected devices;
  each entry carries the USB vendor ID, product ID, device class,
  the time the redirect was established (`attached_at_secs`), and
  bytes transferred in each direction (`bytes_to_guest` /
  `bytes_from_guest`). The byte counters cover usbredir-protocol
  bytes — framed usbredir messages outbound, decompressed SPICEVMC
  payload inbound — and reset on each attachment, so they are not
  comparable with the channel-wide `bytes_in` / `bytes_out`
- `device_connect_total` / `device_disconnect_total` — cumulative
  device connect/disconnect events since channel open
- `last_device_event_ts_secs` — timestamp of the most recent device
  connect or disconnect event

**Server-chosen values:**
- `bulk_writes_refused` — cumulative mass-storage data-out phases the
  virtual disk refused because the server delivered more bytes than
  the `WRITE(10)` command declared. Nothing was written; the command
  ended with a failed status. The count is the channel's own, so it
  survives the disk being detached. A well-behaved server never
  overshoots, so non-zero means a malformed or hostile one.
- `decompressed_size_limit_exceeded_count` — `COMPRESSED_DATA` frames
  dropped because their declared uncompressed size exceeded the
  64 MiB cap. This is the usbredir channel's own counter; the webdav
  channel has one of the same name, and each counts only its own
  channel's frames.

### webdav

- `http_requests_received` — HTTP requests received over the
  spice-vmc transport
- `http_response_bytes_sent` — total bytes sent in HTTP response
  bodies
- `active_session_count` — currently-open HTTP connection objects
- `last_request_ts_secs` / `last_response_ts_secs` — timestamps of
  the most recent HTTP request received and response sent
- `decompressed_size_limit_exceeded_count` — times the
  decompressed-size limit was exceeded (a warn-only path; the count
  lets operators know the limit is being hit). The usbredir channel
  has a counter of the same name for its own frames
- `mux_clients_dropped_backpressure` — mux clients closed because
  their outbound request queue was full. The client is closed rather
  than the data discarded, so the guest sees a clean EOF and
  reconnects. Non-zero means a shared-folder client fell far enough
  behind the guest to be given up on, which an ordinary file transfer
  does not do. A client whose writer task had already gone is closed
  the same way but not counted: that is a response that closed before
  the guest finished sending, not a client falling behind
- `mux_clients_reaped_idle` — mux clients closed because they carried
  no bytes in either direction for five minutes. The SPICE channel is to
  the SPICE server rather than to the guest's spice-webdavd, so a daemon
  that dies mid-request leaves a client none of the ordinary teardown
  paths can reach, holding three tasks and one of the 64 concurrent-client
  slots for the life of the channel. Non-zero means the sweep found such a
  client -- or closed a live keep-alive connection that had been quiet for
  five minutes, which costs the guest one reconnect
- `mux_frames_discarded_after_close` — mux frames dropped because they
  named a client ryll had already closed. A close and the frames the
  guest had already sent cross in flight, and those bytes are the
  middle of an HTTP request: read as a new client they would start one
  mid-stream, so the id is held closed until the guest's own disconnect
  frame releases it or the five-second hold lapses. It usually
  accompanies a dropped or refused client; on its own it is a guest
  writing to a connection it has been told is closed, or a
  spice-webdavd that restarted and reused an id still held

The counters for bounded server-chosen values (`channel_lists_refused`,
`activate_reports_clamped`, `glz_dictionary_cross_refs_abandoned`,
`bulk_writes_refused`, the usbredir `decompressed_size_limit_exceeded_count`,
`mux_clients_dropped_backpressure`, `mux_clients_reaped_idle` and
`mux_frames_discarded_after_close`) are not in the control socket's
`stats` result, and the control-socket protocol version is unchanged by
them. They are read from the channel's `channel-state.json` in a bug
report, so a poll cannot see them.

### record

The record channel is not established: it falls through to the
generic skip arm in `shakenfist-spice-renderer/src/session.rs`'s
channel dispatch (the handler logs `Skipping channel: record`). There
is no user-visible surface for microphone capture today and no
`RecordSnapshot` struct. This is intentional. If microphone capture
is added in the future, a `RecordSnapshot` should be created at that
point following the baseline template in this document.

## How to add a new channel

1. **Define a snapshot struct** in
   `shakenfist-spice-renderer/src/snapshots.rs`. Start with the eight
   transport common fields (copy from any existing snapshot) plus the
   four per-opcode baseline fields (`messages_recv_by_opcode`,
   `messages_send_by_opcode`, `last_unknown_opcode`,
   `unknown_opcode_count`). Add channel-specific fields below a
   separating comment.
2. **Wire opcode counting** by giving the channel an
   `OpcodeCounters` field, constructed with that channel's
   `message_names` server and client functions. Call `record_recv`
   before dispatch, `record_send` from the single send path,
   `note_unknown` from the catch-all `match` arm, and
   `publish_into(&mut *snap)` from `update_snapshot`. Do not
   hand-roll the four fields: the counters must stay bounded, and
   `OpcodeCounters` is where that bound lives.
3. **Extend `ChannelSnapshots`** in
   `shakenfist-spice-renderer/src/snapshots.rs`: add a field for the
   new snapshot type, initialise it in `new()`, and add arms in
   `snapshot_json_for` (both the single-channel match and the `"all"`
   merge used by auto-snapshot reports).
4. **Wire the bug-report side** in `ryll/src/bugreport/metadata.rs` so the
   appropriate report type's `channel_name()` resolves to the new
   channel and its snapshot lands in the report's channel-state JSON.
5. **Write a serialiser test** in
   `shakenfist-spice-renderer/tests/snapshots.rs`, next to the type
   added in step 3 and mirroring the
   `test_display_snapshot_serialises` pattern: construct a snapshot
   with all fields populated, serialise to JSON, and assert that each
   field is present with the expected value. This catches serde
   renames and flatten footguns before they reach a real bug report.
6. **Update this document**: refresh the audit matrix and add or
   update the channel's section under *Per-channel state* with a
   brief description of what it surfaces and what gaps (if any)
   remain.
