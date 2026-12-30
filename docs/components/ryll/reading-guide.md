# Reading ryll

An order to read ryll's code in, and what to look at in each part. It
is for somebody who knows Rust, knows roughly what SPICE is, and has
not read this tree before. It starts with the documents, goes down to
the wire and back up: the protocol crate, the codecs, the shared
substrate every mode is built on, then each of the four frontends in
turn, then the diagnostics that exist to explain a session after it
has gone wrong, and ends with the tests, the build and the tooling.

Each entry says what a file or directory is for, the types and
functions worth knowing it by, and what to look at closely. "Look at"
is the part that cannot be read off the code: the invariant a file
keeps, where a mistake would be quiet, and what to open beside it.
Code is named by symbol and by path, never by line number, so the
guide stays true as files move.

Three things are worth knowing before the first file.

**Everything is a frontend over one substrate.** `ryll` the binary is
four modes -- an egui GUI, a headless runner, `--web` and `--rdp` --
and none of them owns the SPICE stack. That lives in
`shakenfist-spice-renderer`, which is deliberately egui-free, and the
rule that keeps the modes honest is in `docs/multi-mode-parity.md`: a
feature is not finished when it works in one mode. When you read a
frontend, the question to hold is "what does this add that the
substrate cannot do", and the answer should be small.

**Everything on the wire is untrusted.** The server chooses every
length, dimension, opcode and string ryll parses, and a SPICE server
is not necessarily the operator's friend. `STYLEGUIDE.md` is where the
rules live -- "Dimension safety", "Server-chosen values",
"Server-supplied text" and the `unwrap()` policy -- and they are the
reason for shapes that otherwise look over-careful:
`BoundedReader` instead of slicing, `warn_once!()` and `Ok(())`
instead of an error that would kill a channel, `expect()` with a
reason instead of `unwrap()`, and `sanitise_untrusted` on anything a
server sends that a human will read.

**Conventions that hold everywhere.** `clippy::unwrap_used` and
`clippy::too_many_lines` are warnings workspace-wide, with
`-D warnings` in CI, so a long function carries
`#[expect(clippy::too_many_lines, reason = "...")]` and the reason is
part of the code. Errors are `anyhow` with `.context()`. Channel
handlers return `Result<()>` and never panic. Lines wrap at 120
columns. Most source files end in a `#[cfg(test)]` module, often as
long as the code above it: read the code first, then the test names,
which are usually the clearest statement of what the code promises.

## Orientation

Read these four before any code. Together they take half an hour and
save a day.

* `README.md` -- what ryll is and the four ways to run it. The
  `--web` and `--rdp` invocations are the fastest way to see what the
  later crates exist for.
* `ARCHITECTURE.md` -- the map: the seven crates, what each is for,
  the full `src/` tree with a line per file, the `ChannelEvent`
  versus trait-surface distinction, and the task and channel
  diagrams. This guide assumes it rather than repeating it; keep it
  open in another window.
* `AGENTS.md` -- the conventions an agent (or a newcomer) cannot
  infer by reading: where documentation lives, the parity
  requirement, Cargo feature gating, the long-function and
  comment-block ratchets, and the vendored sfui rule.
* `STYLEGUIDE.md` -- the channel-handler skeleton, the logging
  conventions, and the untrusted-input rules above. Every channel
  handler in the renderer is the same shape, and this is where that
  shape is written down.

`docs/index.md` indexes the rest. The ones this guide points at most
are `docs/spice-protocol.md` (the channel model and the handshake),
`docs/rendering-pipeline.md`, `docs/web-mode-internals.md`,
`docs/rdp-mode-internals.md` and `docs/diagnostics.md`.

## The wire: `shakenfist-spice-protocol`

Start here rather than at `main.rs`. Every layer above is shaped by
what this crate hands it, and it is the crate with the most exposure:
its parsers are what an internet-facing SPICE proxy would run.

* `src/reader.rs` -- `BoundedReader` and `LinkError`. Panic-free,
  overflow-checked reads over a byte slice. **Look at** why it exists
  at all: every other parser in the workspace is built on it so that
  a malformed message is an error rather than a slice-index panic.
  This is the single most load-bearing file in the tree for
  robustness.
* `src/link.rs` -- the SPICE link handshake for both roles. Client:
  `SpiceLinkMess`, `SpiceLinkReply`, `perform_link`,
  `perform_link_with_caps`, `perform_auth`, `encrypt_password`.
  Server and proxy: `read_link_mess`, `send_link_reply`,
  `send_need_secured`, `read_auth_ticket`, `send_auth_result`,
  `generate_ticket_keypair`, `decrypt_password`. Also `SpiceStream`,
  the plain/TLS wrapper, and `LinkRefusal`, the typed error a refused
  link returns. **Look at** the capability negotiation and
  `LinkRefusal::from_reply_error`: a caller downcasts it to tell
  `NeedSecured` (reconnect on the TLS port) from a refusal that is
  final. Read with "The link handshake" in `docs/spice-protocol.md`.
* `src/messages/` -- the wire structs, each with `read` and `write`.
  **Look at** how a `read` validates rather than trusts, and at
  `Notify`, which applies `text::sanitise_untrusted` to its own
  message so that a server cannot paint a terminal or a dialog with
  control characters.
* `src/client.rs` -- `SpiceClient`: connection management, TLS
  verification and TCP keepalive. **Look at** the custom
  `ServerCertVerifier`: SPICE deployments routinely pin a
  self-signed certificate by subject, which `src/host_subject.rs`
  implements (`parse_host_subject`, `ExpectedSubject`) following
  spice-common's `ssl_verify.c`. A refused pin surfaces as
  `PinnedSubjectRejected` inside rustls' `CertificateError::Other`.
  The keepalive values match spice-gtk on purpose; `ARCHITECTURE.md`
  says why.
* `src/proxy.rs` -- HTTP CONNECT tunnelling, for deployments such as
  Proxmox VE's `spiceproxy` where `host=` in a `.vv` is a signed
  pseudo-hostname the proxy resolves. **Look at** the ordering: TCP
  to the proxy, `CONNECT`, then TLS and the SPICE handshake inside
  the tunnel.
* `src/logging.rs` -- message-name tables per channel and direction,
  and the warn-once gap registry behind `warn_once!()`. **Look at**
  the registry rather than the tables: a protocol gap is reported
  once and counted thereafter, which is what keeps a chatty server
  from growing the log at its own message rate, and `--pedantic`
  turns the same registry into a bug report.
* `fuzz/` -- a detached workspace of `cargo fuzz` targets for the
  parsers above, run nightly. Read `docs/ci.md`'s "The nightly fuzz
  lane" beside it: a crash files an issue rather than reddening a
  workflow.

## The codecs: `shakenfist-spice-compression`

Four image decompressors in pure Rust (QUIC -- the SPICE wavelet
codec, not the transport protocol -- GLZ, LZ and LZ4), a JPEG
backend per platform, the MJPEG and H.264 video decoders, and, behind
the `encode` feature, the LZ4, JPEG and H.264 encoders a server or a
transcoding frontend needs.

**Look at** three things. The feature layout first: `lru` is the only
unconditional dependency and every other one is named by the feature
whose module uses it, which is what lets `--web` take the encoders
without the decoders' platform backends. Then `DecompressedImage` and
the crate's own note on why QUIC and the JPEG decoders return their
pixels instead -- a difference the crate documents as permanent
rather than a wart to unify. Then the dimension arithmetic, where
`STYLEGUIDE.md`'s "Dimension safety" rules are enforced: every
product of a server-chosen width, height and stride is checked, and
the fuzz targets and the property tests in the renderer's
`channels/properties.rs` exist because that is where a hostile server
would push.

The GLZ dictionary is shared across display channels and byte
bounded; the `glz` feature is what pulls in tokio, for the
cross-channel wait. Read `docs/spice-protocol.md`'s image-encoding
section beside the decoders.

`shakenfist-spice-usbredir` is small and can be read in one sitting
at any point: `constants`, `messages`, and `UsbredirParser`, a
byte-stream parser that yields `UsbredirMessage` values.

## The substrate: `shakenfist-spice-renderer`

This is the heart of the tree, and the crate to spend the most time
in. It knows SPICE and nothing about any frontend.

* `src/lib.rs` -- the module list, which is the crate's own table of
  contents, and the statement that the host crate is what drives it.
* `src/session.rs` -- `run_connection` and `run_headless`. The
  per-connection orchestrator: connect every channel the server
  advertises, spawn one task each, wait for them to exit cleanly, on
  disconnect, or by the per-connection cancel flag. **Look at** the
  construction order and what the caller is required to supply. Every
  mode in the tree enters the session through this function, so it is
  the junction where host policy (trait objects, notification store,
  Ctrl+C) meets the substrate.
* `src/channels/` -- one handler per SPICE channel, all the same
  shape (`STYLEGUIDE.md`, "Channel handler structure").
  `main_channel.rs` for negotiation and ping/pong, `display.rs` for
  surfaces and draw-op decode, `cursor.rs`, `inputs.rs` (the
  `LogicalKey` enum and the scancode tables), `playback.rs` for
  audio, `usbredir.rs` and `webdav.rs` over SpiceVMC. **Look at**
  `display.rs` first and longest: it is the largest handler, it owns
  the GLZ dictionary and the image cache, and `stream_compose.rs`
  beside it is where a decoded video frame is cropped, flipped,
  scaled and clipped into what may be painted. Then read
  `properties.rs`, which is a generated-input property gate over
  every channel's dispatch -- three properties per channel, plus
  evidence that they are not vacuous -- and `agent_queue.rs`, whose
  comment explains a real disconnect bug: once the first chunk of an
  agent message is on the wire, every remaining byte must follow it.
  `watchdog.rs` is the opt-in gdb hang watchdog, and it is a plain
  thread rather than a task on purpose: a wedged runtime would never
  poll a task.
* `src/display/` -- `surface.rs` holds `DisplaySurface`, the RGBA
  pixel buffer with a dirty flag and a `DamageRegion`; `damage.rs`
  holds the rectangles written since a consumer last took them;
  `clip.rs` holds `clip_area` and `MAX_CLIP_RECTS`. **Look at** the
  side-length clamp and the damage hand-off: the dirty flag says
  whether anything changed and the damage says where, and every
  consumer -- GUI texture cache, encoder, RDP display handler -- is
  built on that pair.
* `src/surface_mirror.rs` -- `SurfaceMirror::apply_event` and
  `DrawOutcome`. The single draw-op dispatch all four modes share.
  **Look at** why it lives here rather than in `ryll/`: the encoder's
  `RealFrameSource` reads from it and the renderer cannot depend back
  on the binary. This is the file that stops web and GUI mode drawing
  differently.
* `src/event_bus.rs` -- `EventBus`: a forwarder drains the renderer's
  `ChannelEvent` mpsc onto a broadcast bus so several consumers can
  tap it without back-pressuring the channel tasks, and a second task
  keeps a `SurfaceMirror` current from the same stream. **Look at**
  the consequence, which `ARCHITECTURE.md` states: the bus lags and
  the main channel's sink abandons events under timeout, so state
  does not travel on it.
* `src/session_state.rs` -- `SessionState`, the `tokio::sync::watch`
  channels for mouse mode and agent state. **Look at** this directly
  after the event bus: watch channels hold only the latest value and
  cannot be dropped, which is exactly why state lives here and events
  do not.
* `src/encoder/` -- `FrameSource` and `FrameRef`
  (`frame_source.rs`), `EncodedFrame` and `EncoderControl`
  (`types.rs`), `H264Encoder` (`h264.rs`), and `EncoderTask`
  (`task.rs`). **Look at**
  the task's contract: a frame-rate cap, encode when a frame is
  available, keyframe on demand, and a consecutive-failure budget
  before it gives up. `SyntheticFrameSource` is what lets the
  pipeline be tested with no SPICE server at all.
* `src/control/` -- the control socket headless and web mode expose:
  `protocol.rs` for the request, response and event types,
  `server.rs` for `Server::bind` and `Server::run`. Read
  `docs/control-socket-protocol.md` beside it; it is the scripted
  interface the functional tests drive a session through.
* The trait surface -- `traffic.rs`, `capture_sink.rs`,
  `notification_sink.rs`, `clipboard.rs` (with `MemoryClipboard`),
  `playback_sink.rs` (`PlaybackSink`, `PlaybackOutput`),
  plus `usb/` and `webdav/` for the device backends. **Look at**
  `ARCHITECTURE.md`'s table of which `ryll/src/` type implements
  each, and at `AGENTS.md`'s "ChannelEvent versus a trait" for the
  rule about which mechanism a new concern should use. Getting this
  wrong is the most common way to make the renderer need the binary.
* The small supporting types, worth a skim each: `pointer.rs`
  (`PointerTranslator`, which turns positions into the input messages
  the negotiated mouse mode wants), `image_cache.rs`
  (`BoundedImageCache`, a byte-bounded LRU), `mm_clock.rs` (the
  shared SPICE `mm_time` clock), `opcode_counters.rs`,
  `snapshots.rs`, `metrics.rs` and `byte_counter.rs`.

## The GUI, and the binary that hosts every mode

* `ryll/src/main.rs` -- the module list with its feature gates, CLI
  entry, mode selection and the Ctrl+C handler. **Look at** the
  `#[cfg(not(feature = "capture"))]` stub module: it is the pattern
  the tree uses for an optional subsystem, keeping the call sites
  free of `cfg`.
* `ryll/src/config.rs` -- argument parsing and the `.vv` format.
  Read `docs/configuration.md` beside it. **Look at** the `.vv`
  parsing: the file comes from a hypervisor's web UI, so it is
  untrusted input like anything else.
* `ryll/src/app/mod.rs` -- `RyllApp`, its fields, construction, and
  the `eframe::App` impl split into `logic` (keeps the session
  ticking whether or not the window is drawn) and `ui` (the call
  sequence that draws one frame). **Look at** that split; it is what
  makes a minimised window behave.
* `ryll/src/app/events.rs` -- `process_events`, the `ChannelEvent`
  dispatch and its per-event handlers. This is the GUI's half of the
  contract the renderer's channels write to.
* `ryll/src/app/connection.rs`, `reconnect.rs`, `session_init.rs` and
  `ryll/src/reconnect_policy.rs` -- reconnect and session respawn.
  **Look at** `reconnect_policy.rs` first: it holds the retry rules
  (backoff, ticket reuse, flap detection) with no GUI dependency,
  which is why `--rdp` can reuse them.
* `ryll/src/app/ui/` -- the draw code, one file per panel, window or
  overlay, with `surface.rs` and `stats_bar.rs` the two to read.
  Each side panel owns its own state. **Look at** `keys.rs`: the
  keyboard focus gate, the hotkeys and the held-key release, where a
  missed release leaves a key stuck down in the guest.
* `ryll/src/display_gui.rs` and `input_egui.rs` -- the two adapters
  that bind egui to the substrate: a texture cache keyed by surface,
  and `egui::Key` to `LogicalKey`. Everything egui-shaped should be
  in these or in `app/`.

Headless mode has no files of its own worth a section: it is
`run_headless` in the renderer plus the control socket, and it is how
most functional testing is done.

## `--web`: `ryll/src/web/` and `shakenfist-spice-webrtc`

Read `docs/web-mode-internals.md` first, then:

* `web/mod.rs` and `web/server.rs` -- `run_web`, `WebState`, the axum
  router, TLS and bind. `web/assets.rs` embeds the browser shell and
  substitutes the session token.
* `web/signalling.rs` -- the `POST /offer` handler and the per-viewer
  encoder and bridge lifecycle. **Look at** the lock-ordering comment
  and obey it: close the existing bridge before restarting the
  encoder, because the bridge's video pump holds the old encoder's
  `frame_rx` and dropping it is what lets the old encoder task exit.
  This is the sharpest edge in web mode.
* `web/lifecycle.rs` -- `run_bridge_reaper`, which waits on the dead
  signal or a replacement and reaps the bridge and encoder only once
  the bridge it holds is confirmed dead.
* `web/control.rs`, `cursor.rs` and `inputs.rs` -- the relays over
  the control datachannel in both directions, with the outbound queue
  and the writer task that drains it, and the mouse-mode tracker that
  chooses absolute or relative pointer messages. `audio.rs` is
  `WebPlaybackSink`, which takes the playback channel's audio as raw
  Opus for passthrough or as decoded PCM, and `notifications.rs` is
  the relay that puts the renderer's notifications into the host's
  store, which each frontend has to do for itself. **Look at**
  `scancode_parity.rs`: `web/assets/app.js` holds a hand-written port
  of `scancode_for_logical_key` because a browser cannot call it, and
  this module is the test that compares the two tables. The last time
  they drifted, every extended key was dead in web mode.
* `shakenfist-spice-webrtc/src/bridge.rs` -- `WebrtcBridge`,
  `BridgeEvents`, `wait_for_dead` and `dead_signal`. **Look at** the
  documented asymmetry: a local `close()` usually does not raise the
  dead signal, which is why the reaper exists.
* The rest of that crate, each file a decision worth reading on its
  own: `bind_addrs.rs` (`UdpBindPolicy` -- which addresses and port
  to bind, and which filters an operator may override),
  `gathering.rs` (the ICE gathering timeout as a typed error),
  `offer.rs` (`validate_offer_sdp`, so an unusable offer is refused
  before the current viewer is retired), `bitrate.rs` (the TWCC
  congestion loop offering the encoder a ceiling), `rtcp.rs` (a
  viewer's PLI or FIR becoming a keyframe request, at most one per
  500 ms) and `sticky.rs` (`StickySignal`). `test_client.rs`'s
  `TestPeer` is how the bridge is tested without a browser.
  `AGENTS.md`'s "WebRTC conventions" is the standing guidance.

## `--rdp`: `ryll/src/rdp.rs` and `shakenfist-spice-rdp`

Behind the default-off `rdp` feature, so a release build does not
carry it. Read `docs/rdp-mode-internals.md` first.

* `ryll/src/rdp.rs` -- `run_rdp`, `supervise` and `SessionLink`.
  **Look at** the lifetime inversion, which is what makes this mode
  different from the others: the RDP listener outlives the SPICE
  connection, so a lost session leaves the client connected looking
  at the last frame darkened while ryll reconnects underneath it.
  `run_connection` consumes its channels, so each attempt gets fresh
  ones and `SessionLink` joins them to the fixed channels the RDP
  server holds.
* `shakenfist-spice-rdp/src/server.rs` -- `serve` and
  `RdpServerHandle` (`lib.rs` is the module list and public surface,
  and holds `SessionHandles`). **Look at** the threading note: IronRDP's server
  type is not `Send`, so it runs on an OS thread with a
  current-thread runtime and talks to the session only through `Send`
  handles. That constraint explains the shape of everything else in
  the crate.
* `display.rs`, `input.rs`, `cursor.rs`, `clipboard.rs`, `audio.rs`
  -- the handlers IronRDP is built with: damaged rectangles read from
  the `SurfaceMirror`, RDP events turned into the renderer's
  `InputEvent`s, the guest cursor shape kept by `spawn_cursor_relay`,
  text both ways through the session's `MemoryClipboard`, and audio
  as passthrough Opus or decoded PCM depending on what the client
  accepts.
* `tls.rs` and `auth.rs` -- the security modes and NLA. **Look at**
  these with `docs/rdp-frontend.md`'s security section: this is the
  one mode where ryll is the server, so it is the one place where a
  client, not a server, is the untrusted party.

## Diagnostics: explaining a session after the fact

This is a larger part of the tree than most clients carry, and it is
where to look when a user reports something you cannot reproduce.
Read `docs/diagnostics.md`, then:

* `ryll/src/traffic/` -- `TrafficBuffers` (the `TrafficSink` impl),
  `TrafficRingBuffer`, and `budget.rs`, which sizes `traffic.pcap` to
  fit a GitHub attachment. **Look at** the budget: the constraint is
  that a bug report has to be uploadable.
* `ryll/src/snapshot/` and the renderer's `snapshots.rs` --
  `AppSnapshot`, `SurfaceInfo`, `KeyboardSnapshot`. The session state
  a report serialises.
* `ryll/src/bugreport/` -- `BugReport` itself, `assemble.rs`,
  `disconnect.rs` (`DisconnectCause` and the per-channel
  diagnostics), `metadata.rs`, `pedantic.rs` (the `--pedantic` gap
  observer and its cap) and `zip.rs`. **Look at** `zip.rs`'s single
  entry writer and `disconnect.rs`'s cause classification; the latter
  is what turns "it dropped" into an answer.
* `ryll/src/capture.rs` and `auto_snapshot.rs` -- pcap and MP4
  capture behind the `capture` feature, and the rolling
  `auto-snapshots/` directory with its cap.
* `ryll/src/notifications.rs` and `streaming_state.rs` -- the
  notification store, and the derived state behind the status bar's
  streaming indicator and its flap heuristic.

## Tests, build and tooling

* `Makefile` -- the entry point every local and CI build goes
  through: `make lint`, `make test`, `make release`, `make
  release-rdp`, `make rdp-smoke`, `make package-check`. Read
  `docs/development.md` beside it, including the local QEMU test
  server, which is how a change is actually exercised.
* `shakenfist-spice-renderer/src/channels/test_support.rs` (exported
  under the `harness` feature, for the handler-level regression guard
  and the fuzz target that drives the same entry point),
  `ryll/src/testsupport.rs`, and the webrtc crate's `test_client.rs`
  under `test-support` -- the fixtures the tests share. **Look at**
  how a test drives a channel's handler with no SPICE server; that is
  the fastest way to understand the construction order in
  `session.rs`.
* `tools/` -- the checkers CI runs, and the most useful reading in
  the repository after the code itself. `check-fork-guards.py`,
  `check-runner-labels.py`, `check-ci-gates.py`,
  `source-size-ratchet.py`, `proxmox-smoke.py` and `wave0-scan.sh`
  each exist because something went wrong once; each has a module
  comment saying what.
* `.github/workflows/` with `docs/ci.md` -- the two tiers, the three
  gates, the fork posture and the nightly lanes. **Look at** "The two
  tiers": which jobs a fork pull request runs, and why all but one of
  them are guarded, is a property of this tree rather than of GitHub.
* `PUSH-AUDIT.md`, `MERGE-TEMPLATE.md`, `PLAN-TEMPLATE.md` and
  `REVIEWS.md` -- the process documents. Read `PUSH-AUDIT.md` before
  your first pull request: it is the review a push is expected to
  have had.

## When this guide stops making sense

If explaining a part of the tree here needs an apology -- a seam that
has to be excused, a flow a reader must be walked around rather than
through -- the finding is not in the guide. The code is due a
refactor, and the explanation that was hard to write is the bug
report. `PUSH-AUDIT.md`'s documentation review asks the same question
of every push, and `docs/plans/` is where an answer that needs more
than one commit goes.
