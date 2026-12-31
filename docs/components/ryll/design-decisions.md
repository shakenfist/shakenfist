# Key design decisions

This page records why ryll is shaped the way it is. Each entry captures a
decision and the reasoning behind it, so a change that contradicts one is
a deliberate choice rather than an accident. See
[Architecture](https://github.com/shakenfist/ryll/blob/develop/ARCHITECTURE.md) for the structure these decisions
produced.


1. **Immediate mode rendering** - egui was chosen because SPICE sends bitmap
   tiles to blit onto surfaces. Retained-mode GUIs (like tkinter) accumulate
   objects, causing memory issues. egui just redraws the current surface state
   each frame.

2. **Async over threads** - The Python version used threads with queues. Rust
   uses tokio async tasks with mpsc channels, which is more idiomatic and
   efficient.

3. **Headless mode** - Essential for automated testing. Runs the full protocol
   stack without GUI overhead. Headless is also the first evidence of the
   project's broader **multi-modal client** stance: the SPICE stack is
   frontend-agnostic, and additional frontends (`--web` browser mode shipped
   end-to-end; [why it is a WebRTC transcoder](/components/ryll/web-mode-internals/#why-a-webrtc-transcoder-rather-than-a-browser-spice-client)
   is in its internals guide) are
   first-class peers of the GUI rather than retrofits. When you add or modify a feature, ask which
   modes it should be reachable from; if a mode physically cannot host the
   feature, say so in the docs rather than leaving the gap unstated.

4. **Cadence mode** - Sends automatic keystrokes every 2 seconds, so an
   unattended session generates input the guest reacts to. It was built to
   measure input→display latency, and that measurement was removed as
   unsound: nothing in SPICE correlates an input message with the drawing
   it causes, so a draw arriving just after a keystroke may equally be a
   clock tick, a video-stream frame or a cursor blink. Ryll therefore
   reports no input-to-display figure at all, and the two latency-shaped
   numbers it does report — `RTT` and `PING interval`, defined in
   [Diagnostics](/components/ryll/diagnostics/#statistics-and-instrumentation) — neither
   claims nor approximates one. Measuring the real thing would need an
   instrumented guest or on-screen glyph detection. `--latency-file` was
   to have written the removed measurement to CSV and is still declared
   but never read; see [Multi-mode parity](/components/ryll/multi-mode-parity/).

5. **Graceful Ctrl+C shutdown** - A SIGINT handler in `main.rs` sets a global
   `SHUTDOWN_REQUESTED` AtomicBool. The eframe update loop
   (`ryll/src/app/mod.rs`) and the headless tokio select loop both poll this
   flag and shut down cleanly,
   ensuring capture sessions are finalized.

6. **Unbuffered capture I/O on dedicated threads** - Pcap and MP4 writers in
   `capture.rs` write directly to `File` (no `BufWriter`), so written bytes are
   always on disk and survive SIGINT without explicit flush. Both writers run
   on **dedicated OS threads** owned by `CaptureSession` (`pcap_writer_loop`,
   `video_writer_loop`); the channel handlers and the egui frame loop enqueue
   via non-blocking `try_send` so slow disk cannot back-pressure the SPICE
   socket or stall the GUI. They are threads, not tokio tasks, because the
   session is created before any runtime exists and, in GUI mode, outlives
   each per-connection runtime; running them as tasks made `--capture` panic
   at startup (shakenfist/ryll#399). Queue caps `PCAP_QUEUE_CAPACITY = 1024`
   and `VIDEO_QUEUE_CAPACITY = 8`; drops are counted in per-channel
   `writer_dropped_count` (channels) and `AppSnapshot::video_drop_count`
   (video). MP4 finalisation runs on the encoder thread after the sender
   drops, so a bug report assembled within milliseconds of
   `CaptureSession::close()` may see an unfinalised MP4. That was accepted
   deliberately: finalising synchronously would have blocked the caller (the
   egui update loop among them) on the encoder draining. The exit paths in
   `main` call `CaptureSession::close_and_wait`, which waits up to five
   seconds for both threads to exit, so the MP4 is complete after a clean
   exit even though a detached GUI connection thread may still hold a
   reference to the session; a wedged writer costs the MP4 rather than
   hanging exit. The reasoning behind the drop-on-overflow policy, queue
   sizes and timestamps is in
   [diagnostics.md](/components/ryll/diagnostics/#diagnosing-video-not-keeping-up-how-the-instrumentation-is-shaped).

7. **Display channel capabilities** - Ryll advertises COMPOSITE,
   MONITORS_CONFIG, SIZED_STREAM, A8_SURFACE, plus STREAM_REPORT (4),
   LZ4_COMPRESSION (5), PREF_COMPRESSION (6), MULTI_CODEC (8),
   CODEC_MJPEG (9), CODEC_H264 (11) and PREF_VIDEO_CODEC_TYPE (12).
   The video codec preference lists MJPEG ahead of H.264, so
   spice-server keeps streaming MJPEG, since its H.264 does not yet
   decode in ryll ([#398](https://github.com/shakenfist/ryll/issues/398)),
   while a server that encodes only H.264 can stream that.
   Without COMPOSITE, the guest QXL driver
   falls back to a slow software rendering path that sends only raw Pixmap
   data via `draw_copy`, making keyboard input appear to have no effect
   because the client is overwhelmed with uncompressed frames. The newer
   caps cover stream-report feedback to the server's encoder, LZ4-compressed
   images, multi-codec video negotiation (MJPEG and H.264), and
   per-codec / per-compression preference messages sent at link-up. See
   the "Display Channel Capabilities" table in [spice-protocol.md](/components/ryll/spice-protocol/)
   for the full
   bit list.

8. **GLZ win_head_dist eviction** - The GLZ dictionary evicts cached images
   based on the `win_head_dist` field from each GLZ header, rather than using
   a fixed cache size. This matches the server's reference window and prevents
   both premature eviction (corrupting cross-frame references) and unbounded
   memory growth. Beyond the byte cap, only this field ends an image's stay.
   INVALIDATE_LIST and INVAL_ALL_PIXMAPS name pixmaps in the image cache,
   whose ids are not the dictionary's, and RESET comes on one display channel
   while all of them share the dictionary. spice-gtk leaves its dictionary
   alone for all three. (They used to clear it here.)

   The dictionary holds an image's rows in the order they were sent, because
   that is what the encoder's offsets into it count in. A bottom-up image is
   turned over for drawing only, by `decompress_glz_and_insert`. Until then
   the turned-over image was what went into the dictionary, and references
   to it could copy from the wrong rows.

   That was one cause of cross-frame corruption, but whether it was the cause
   of the coloured-noise band across the top of the primary surface during the
   BIOS/GRUB/kernel-boot window has not been tested. Of the rest of the
   decoder, the control-byte parsing, pixel_flag and image_flag decoding
   and the pixel copy loops were compared against kerbside's Python `glz.py`
   and found faithful. That reference no longer exists upstream -- kerbside
   deleted its Python SPICE stack in `8bc00cc`, and the older
   `testclient/ryll/decompressors.py` before it in `32dfbf8` -- so a later
   comparison has to read it out of kerbside's history
   (`git show 8bc00cc^:kerbside/utilities/glz.py`). The cross-image copy
   loop that comparison covered was replaced by a bounded bulk copy in
   #739, and re-checked against that same file and against spice-server's
   `glz-encode-match.tmpl.c` and spice-gtk's `decode-glz-tmpl.c`: for
   RGB32 it copies the same bytes for any well-formed stream. Malformed
   streams are where the three diverge. Kerbside raises and abandons the
   rest of the image, spice-gtk fails the decode outright, and ryll clips
   the copy and carries on, so a reference that overruns its source or the
   output renders a misaligned image here rather than an error. The cause
   is still open; the surviving hypotheses and
   the pcap entry point for chasing them are in
   [OPEN-QUESTIONS.md](/components/ryll/plans/OPEN-QUESTIONS/).

9. **Pcap TCP segmentation** - Large SPICE messages are split into multiple
   TCP segments in the pcap writer to avoid exceeding the IPv4 maximum packet
   length (65535 bytes), which would panic in the header construction code.

10. **USB panel uses identity-based commands** - The GUI sends device identity
    (bus/address for physical, path/read-only for virtual) rather than
    pre-opened device handles via `UsbCommand`. The channel handler does async
    device lookup and open in its tokio context. This avoids async operations
    in the synchronous egui render loop and keeps device lifecycle management
    co-located in the channel handler. Physical USB device support
    (`RealDevice`, `DeviceSource::Physical`, `UsbCommand::ConnectPhysical`)
    is gated with `#[cfg(target_os = "linux")]` — on macOS/Windows only
    virtual disk devices are available. The file picker for adding virtual disks
    also runs on a background thread with results polled via `try_recv()`.

11. **WebDAV shares local directory via embedded HTTP server** - Each mux
    client gets a `tokio::io::DuplexStream`; hyper parses HTTP/1.1 and
    dav-server handles WebDAV operations against the local filesystem.
    Response data flows back to the main loop via `mpsc::Sender<MuxResponse>`,
    the same pattern used by usbredir's interrupt polling tasks. The Folders
    UI panel mirrors the USB panel structure.

    Responses go out uncompressed. Both SPICEVMC channels decompress
    `COMPRESSED_DATA` from the server, but neither sends it: the WebDAV
    plan asked for send-side LZ4 "from the start" and what was written
    was never called, and was wrong anyway (it wrote the uncompressed
    length twice, so ryll's own receiver could not read it). It was
    removed in preference to fixing it, because the only payloads big
    enough to pay for compression are large GET responses, spice-server
    is not known to accept `COMPRESSED_DATA` from a client, and neither
    has been measured. Measure both before writing it again.

12. **QUIC decoder is a bespoke pure-Rust port** - SPICE QUIC is a
    proprietary image codec (not the IETF QUIC network protocol). No
    pre-existing Rust crate provides SPICE QUIC decoding, so the
    decoder was ported from the canonical C source in
    `spice-common/common/quic.c`. Constant tables (TABRAND_CHAOS,
    BESTTRIGTAB, J) have been verified against the C reference.
    Golomb coding parameters are clamped to safe bounds before use
    to prevent out-of-bounds panics on malformed data.

13. **Multi-monitor via agent infrastructure** - Multiple display channels
    are opened (one per `--monitors N`) and the main channel sends
    `VDAgentMonitorsConfig` to the guest via the VDI port agent protocol.
    The GLZ dictionary is shared across display channels via a
    `GlzDictionary` struct (with notify-based cross-frame reference
    resolution). Surfaces are keyed by `(display_channel_id,
    surface_id)` to prevent cross-channel collisions.

14. **Dedicated audio thread with lock-free ring buffer** - The cpal audio
    output stream runs on a dedicated `std::thread`, not in the tokio
    runtime. This avoids the `unsafe impl Send` that was previously needed
    (cpal streams are `!Send` on macOS/Windows). The tokio network task
    pushes decoded PCM samples into an `rtrb` single-producer
    single-consumer ring buffer; the audio thread drains it into a local
    `VecDeque` for the resampler. This eliminates mutex contention in the
    real-time cpal callback.

15. **Paste-as-keystrokes: cooperative state machine in the select! loop** -
    The paste feature translates text to US-QWERTY scancodes and types them
    as synthetic key events. A `PasteState` struct tracks the current
    character index and sub-step (Press/Release). A conditional third arm in
    the inputs channel's `select!` loop uses `tokio::time::sleep_until` to
    fire at the right moment; between firings the other two arms (server reads
    and UI events) run normally. The `advance_paste` method sends one sub-step
    per invocation and updates the next-fire time. Modifier keys (Ctrl, Shift,
    Alt) are tracked via `KeyDown`/`KeyUp` observations and saved/restored
    around the paste. The `send_key_down`/`send_key_up` helpers bypass event
    recording and modifier tracking for synthetic paste events. Public API:
    `translate_paste(text: &str) -> Result<Vec<PasteKey>, PasteError>`,
    `PasteKey` (struct with press, release, shift fields), `PasteError`
    (enum with Unrepresentable variant).

16. **Mouse mode negotiation** - On session init, ryll requests client mouse
    mode (absolute positioning) via `MOUSE_MODE_REQUEST` if the server
    supports it. If the server remains in server mode (e.g. no SPICE agent),
    ryll sends relative `MOUSE_MOTION` messages instead of absolute
    `MOUSE_POSITION`. The mode is checked on every pointer move in
    `ryll/src/app/ui/surface.rs`.

17. **Event-driven egui repaints rather than a polling cadence** - egui
    only repaints when something asks it to, so `update()` once ended with
    an unconditional `request_repaint_after(16 ms)`. That one line cost
    6.24 cores at idle on a machine with no GPU: egui marks every frame
    dirty, the whole scene is re-rasterised, and Mesa's llvmpipe spreads
    the work across one rasteriser thread per core. Channel handlers now
    wake egui only when an event actually arrives, through the `EventSink`
    whose shape is in
    [Architecture](https://github.com/shakenfist/ryll/blob/develop/ARCHITECTURE.md),
    with a 1 Hz `request_repaint_after` fallback in `update()` for
    time-based UI like the bandwidth and PING-interval sparklines. A new
    channel handler takes an `EventSink` and sends through `emit()`: the
    wake-up used to be a `notify_one()` paired by hand after every
    `event_tx.send(...)`, and one of those pairs turned out to be missing
    in shipped code — found only when the pairing was replaced by
    construction, not by the reviews that read it — which is the argument
    for binding the two together. Measured at 2.80% of one core; the
    figures, and how to reproduce them, are in
    [Development](/components/ryll/development/#measuring-idle-cpu).

    Two alternatives were weighed and rejected. Passing an `egui::Context`
    into every channel handler is the directly event-driven shape, but it
    would put an egui dependency in the protocol and renderer crates,
    which have no business holding one; the `Notify` and its bridge task
    buy the same wake-up with a frontend-agnostic primitive, which is what
    lets headless, web and RDP reuse the same handlers. And merely slowing
    the cadence — 33 ms, 50 ms — cannot reach a low idle figure at all:
    llvmpipe has no skip-if-unchanged path, so 20-30 full frames a second
    of an unchanged scene still costs whole cores.

    Two things that are deliberately *not* on this list of causes, because
    they were measured rather than assumed: protocol logging, and the
    per-channel `select!` read loops. Both cost under 1% of one core, so a
    future idle-CPU problem should not be attributed to either without a
    measurement. See [Development](/components/ryll/development/#measuring-idle-cpu).

18. **Draw-op coverage: one `decode_*` per opcode, warn-once everything
    skipped** - Every implemented `DRAW_*` opcode on the display channel
    follows the same shape: a pure `fn decode_<op>(payload) ->
    io::Result<<Op>Outcome>` classifier that parses the wire struct
    and returns an Outcome enum describing what to do (`Paint`,
    `SkipNonOpPut { rop }`, etc.), then an `async fn handle_<op>` shim
    that destructures the outcome, fires `warn_once!` on each skip
    variant, and emits a typed `ChannelEvent`. Any feature the handler
    deliberately ignores (non-`OP_PUT` ROP descriptors, non-solid
    brushes, non-null `SpiceQMask`, non-zero `alpha_flags`, etc.) must
    fire `warn_once!` with a stable colon-delimited static key so the
    gap enters the process-global warn_once registry. Unknown opcodes
    use `log_unknown_once` which registers the same way but includes a
    first-occurrence hex dump. See STYLEGUIDE.md §"warn_once for
    protocol gaps" for the full convention (key format, test
    discipline, append-only contract).

19. **Colour conversion in the channel, not the surface** - SPICE
    colour fields (brush colours, chroma keys, BGRX image pixels) are
    BGRX on the wire; `DisplaySurface` stores pixels as RGBA. The
    conversion lives exclusively in the channel handler (before event
    emission) so surface helpers trust their inputs are already RGBA.
    Concretely: `FillRect.colour`, `ImageReadyChroma.chroma_rgba`, and
    every `ImageReady*.pixels` buffer reach `ryll/src/app/events.rs`
    pre-converted.
    The idiom at the channel site is `[(c>>16)&0xff, (c>>8)&0xff,
    c&0xff, 0xff]` for a wire `u32` colour. Do NOT add BGRX handling
    inside `DisplaySurface` — surfaces are RGBA-only.

20. **`--pedantic` mode: registry observer pattern** - The warn_once
    registry is a process-global `HashSet<&'static str>` with a
    `register_gap_observer(Fn(&'static str))` hook. The observer fires
    once per newly-inserted key (with replay-on-late-registration so
    observers don't miss keys fired before they registered). Two
    layers sit on top today: the GUI's notification store, which
    registers an observer so each new key becomes a bell
    notification (the `☰` Protocol gaps window then reads
    `warn_once_keys()` on demand, needing no observer of its own),
    and `--pedantic` mode which registers an observer that
    spawns a tokio task per new gap to write a bug-report zip via
    `BugReport::write_pedantic`. The observer is registered inside
    `RyllApp::new` / `run_headless` so it captures live
    `TrafficBuffers` and `ChannelSnapshots` rather than stubs — this
    matters because the traffic pcap is what makes a pedantic report
    actionable for debugging.

21. **Auto-disconnect snapshots and the bug-report directory chain** -
    Every `ChannelEvent::Error` / `ChannelEvent::Disconnected` calls
    `RyllApp::maybe_write_disconnect_snapshot`, which builds a
    `bugreport::DisconnectCause` (channel name, error message,
    keepalive-timeout flag from `MainSnapshot`, session uptime,
    per-channel diagnostics map) and invokes
    `BugReport::write_disconnect`. The fire-on-every-channel scope
    is deliberate: under ticket-based deployments (oVirt, Kerbside)
    every channel disconnect is permanent, so the data must be
    captured at the moment of failure. A 60 s cooldown is enforced
    via `RyllApp::last_disconnect_report_at` and is updated even on
    write failure to avoid retry storms. Output directory resolution
    (shared with the manual F12 / Menu → Report path via
    `manual_bug_report_dir`):
    `--bug-report-dir` → `<--capture>/bug-reports/` → CWD. The
    `--pedantic-dir` flag falls back through the same chain when
    unspecified: `--pedantic-dir` → `--bug-report-dir` →
    `./ryll-pedantic-reports/`. Runtime metrics are deliberately
    `RuntimeMetrics::unavailable(...)` here — sampling on the GUI
    thread blocks the render loop for ~1 s.

22. **Notifications go through the unified store, not direct UI
    calls** - The notification store at `ryll/src/notifications.rs`
    is the single producer boundary. Channel handlers emit
    `ChannelEvent::Notification` for the host's event drain to push; the
    bug-report writer, the screenshot dialog, and the gap observer push
    `NotificationEntry` values via `Arc<Mutex<NotificationStore>>`; the
    GUI side panel and the status-bar bell read from the same store.
    Adding a new notification producer means: build a
    `NotificationEntry::new(severity, source, message)` (optionally
    `.with_visibility(v)`), then `notifications.lock().push(entry)`.
    New `NotificationSource` variants are added to the enum in
    `notifications.rs`; the side panel's `NotificationSource::label()`
    impl dictates how the new variant renders. Bug-report zips
    automatically include any new entries via `notifications.json`.
    Current source inventory: `Gap`, `BugReport`, `Spice {channel,
    what}`, `Internal`, `Connection` (every
    connection-state transition, pushed via the
    `RyllApp::push_connection_event` helper).

    Prefer `RyllApp::push_notification` over a bare
    `notifications.lock().push(entry)` from inside `RyllApp`:
    the wrapper *also* captures a `TrafficBuffers` snapshot
    keyed by the new entry's id. That
    snapshot is what the "File…" button on each
    notification row consumes to produce an at-fire bug
    report. Producers outside `RyllApp` (channel handlers,
    pedantic observer) still go through the raw store —
    they don't have access to the snapshot store, and the
    button falls back gracefully to post-event-only when
    no snapshot exists.

23. **Auto-reconnect: pure state-machine transition, side effects
    at the call site** - The `ReconnectState` enum on `RyllApp`
    (`ryll/src/app/reconnect.rs`) replaces the old `show_disconnect_dialog`
    boolean. `Idle` / `Pending { attempt, next_at, latest_error }` /
    `Modal(ModalVariant)`. The transition function
    `ReconnectState::on_disconnect()` is pure — it takes the current
    state, an `awaiting_outcome` bool, the cluster-reset timestamp,
    the wall clock, a `ReconnectPolicy`, and the latest error
    string, and returns the next state (or `None` for a duplicate
    storm event to ignore). Side effects — pushing notifications,
    bumping `auto_reconnect_count`, writing the disconnect snapshot,
    logging clock-skew warnings — live at the call site in
    `RyllApp::handle_critical_disconnect`, never inside the
    transition function. This keeps the state machine unit-testable
    (see the `reconnect_*` and `ticket_*` tests in `ryll/src/app/reconnect.rs`) without
    building a full `RyllApp`. When extending: pure transitions add
    branches to `on_disconnect`; side effects go in the handler. The
    `awaiting_reconnect_outcome` flag on `RyllApp` is the gate that
    distinguishes "the in-flight retry just failed" from "another
    channel in the same storm just dropped" — set when the
    GUI-tick poll calls `reconnect()`, cleared on the next event.
    Three modal variants exist (`Generic { latest_error }`,
    `OneShotConsumed`, `TicketExpired { expired_at }`) driven by
    `ReconnectPolicy` derived from the `.vv` file's
    `delete-this-file` and `ticket-valid-until` keys; the policy
    short-circuits the state machine straight to the matching
    Modal when retry would be doomed.

24. **Key auto-repeat is the client's job** - While a key is held, ryll
    sends each host (or browser) auto-repeat to the guest as another
    press of the same key, with no release in between. That is what a
    PS/2 keyboard puts on the wire, and what spice-gtk does. Servers
    that inject keys through XTest, such as andris, never repeat a
    key themselves, so dropping repeats left keys unable to repeat
    there (#561). On a QEMU guest the repeated make code does not
    double the repeat rate: the guest kernel reports it as a repeat,
    and X servers, libinput and Wayland compositors discard kernel
    repeats and run their own timer. ryll's held-key set, not the
    toolkit's `repeat` flag, decides what counts as a repeat, and on
    macOS a repeat while Cmd is down is withheld like any other Cmd
    chord. Earlier plans record dropping repeats as a fix (the WebRTC
    soak's input findings, and the retired PR #31 follow-up, whose text
    the plans index links); this entry reverses them.

25. **The PyPI wheel embeds the binary rather than fetching it** - `pip
    install ryll` installs a per-arch `manylinux_2_28` wheel with the
    compiled GUI binary already inside it (maturin `bindings = "bin"`,
    from `ryll/pyproject.toml`), so the install works offline and fetches
    nothing from GitHub the first time `ryll` runs. Two alternatives were
    rejected, and the first of them was fully built and working before it
    was dropped: a pure-Python `py3-none-any` wheel whose console script
    downloads and SHA256-verifies the release binary on first run, which
    puts a runtime GitHub dependency plus launcher, download and verify
    code on every user's machine; and compiling at install time from a
    maturin sdist, which needs a Rust toolchain and every GUI/audio
    `-dev` library present while `pip install` runs, so it fails in a
    container or on a fresh desktop. The cost the embedded wheel carries
    instead -- a manylinux build lane and larger per-arch wheels -- falls
    on CI rather than on users. kerbside-proxy builds its wheel with
    maturin's `--zig`, which does not work here, because zig's sysroot
    has no GUI/audio dev libraries; `tools/build-ryll-wheel.sh` runs the
    build natively inside the `manylinux_2_28` container instead. See
    [Releasing](/components/ryll/releasing/#the-pypi-wheels-platform-tag) for what the
    wheel's platform tag does and does not promise.

26. **The status bar is glanceable state; feature actions live in the
    menu** - The bottom panel shows only what an operator reads
    continuously -- volume, latency, bandwidth and their sparklines, the
    FPS readout, the Cadence indicator, the USB device description --
    while anything an operator *invokes* sits behind the `☰` menu at the
    right edge (`ryll/src/app/mod.rs`). The row had grown a button per
    feature as USB, WebDAV, screenshots, bug reports and the traffic
    viewer landed, which mixed commands into the state and crowded out
    the state, so a new feature gets a menu entry rather than another
    button. The glyph is the unicode `☰` rather than an image, matching
    the `🔇`/`🔊` buttons beside it and keeping the GUI free of an asset
    pipeline. Side-panel entries and persistent settings are checkboxes,
    so the menu shows whether their panel is open; one-shot actions are
    buttons, and those with a host shortcut advertise it (see
    `HostShortcut`). Protocol gaps are neither: a gap is a notification,
    so `register_gap_notification_observer` pushes it into the
    notification store and it is read from the bell and its side panel
    rather than from a status-bar badge or a menu entry.

27. **The crates are workspace members, not separate repositories** -
    All seven crates live in this repository. A type change in
    `shakenfist-spice-protocol` and every call site it touches is then
    one commit and one CI run rather than a multi-repository version
    dance, one `Cargo.lock` keeps every member on the same dependency
    versions, and one CI and pre-commit configuration covers them all.
    They are versioned together (`version.workspace = true`, and
    [Releasing](/components/ryll/releasing/) bumps them as a set), so the independent
    versioning separate repositories would buy goes unused. The layout
    does not block publication: `tools/publish-crates.sh` runs `cargo
    publish` per crate in dependency order, and `ryll/Cargo.toml` uses
    the dual-spec `{ path = "...", version = "..." }` idiom so Cargo
    takes the path for local builds and the version for the published
    artefact. The choice is reversible rather than permanent: if a
    crate ever needs its own repository, `git filter-repo` can lift it
    out with its history.

28. **Packaging: one native artifact per platform, with the choices that
    shape them** - The distributable formats and the reasons behind each
    choice, so a change to one is deliberate. Where a decision was
    reversed since the packaging plan, the page says so rather than
    repeating the plan.

    - `Cargo.lock` is committed, because ryll is a binary and CI, release
      and developer builds must resolve the same dependencies; the
      release workflow checks that the lockfile agrees with the tag.
    - `ctrlc` handles Ctrl+C instead of a raw `libc::signal`, because
      the latter does not compile on Windows and `ctrlc` also covers
      the Unix signal.
    - macOS binaries are Apple Silicon only, built with
      `MACOSX_DEPLOYMENT_TARGET=14.0` (Sonoma) in `ci.yml`,
      `release.yml` and `manual-build.yml`. That floor was chosen when
      14 was the oldest macOS Apple still supported, and it is far above
      eframe's own minimum; Intel is not built because Apple is ending
      security updates for every Intel Mac in 2026 and nobody
      supported would run it. Revisit both if someone asks.
    - Distribution on macOS is a Homebrew tap (`shakenfist/homebrew-tap`),
      not homebrew-core, which requires popularity and review. The
      `update-homebrew` job in `release.yml` edits the tap's formula in
      place with a token for that repository, because `GITHUB_TOKEN`
      cannot push to another one, and is `continue-on-error` so a missing
      or expired token leaves the release itself complete.
    - RPMs come from `cargo-generate-rpm`, with no spec file or
      `rpmbuild`: it builds from Cargo metadata on any Linux runner, and
      its `ldd`-based auto-requires record SONAMEs, which every RPM
      distribution resolves itself. Move to a spec file only on hitting a
      limitation it cannot express. The `.deb` is likewise `cargo-deb`
      with `$auto` dependencies.
    - Windows is a `.zip` holding `ryll.exe`, not an MSI, which would
      need the WiX toolset for Start Menu shortcuts that a test client
      does not need. Windows builds drop only the `capture` feature,
      because its dependencies (`pcap-file`, `etherparse`, `mp4`) do not
      build there per the comment in `release.yml`; see
      [Binary portability](/components/ryll/portability/).
    - None of the macOS or Windows binaries are code-signed, so the first
      run of a downloaded one meets Gatekeeper or SmartScreen; see
      [Installation](/components/ryll/installation/).
    - `release.yml` carries its own copy of the build matrix rather than
      calling `ci.yml`, so a change that suits pull-request feedback
      (which jobs run, what they are capped at) cannot silently change
      what a release builds, and the reverse.
    - The Docker devcontainer stays the primary local build for Linux,
      because the developer works across several Rust toolchain
      versions and the container selects the right one without touching
      the host; the packaging jobs take their binary from that build.

    The text the decision came out of is in the
    [retired packaging plan](https://github.com/shakenfist/ryll/blob/8634fe4e378c7b2b33aca59b3ae907f8a97d2798/docs/plans/PLAN-packaging.md).

29. **A superseded connection attempt is abandoned before it links** -
    A GUI reconnect, or a retry firing, signals the previous attempt
    with a per-connection cancel flag rather than aborting its task:
    the task owns a tokio runtime, and the host raising the flag runs
    on the egui UI thread, which must not block on a channel task
    mid-write. Once a session's channel tasks exist they poll that flag
    every 100 ms, but setup -- the main channel's dial and link
    handshake, the wait for `MAIN_INIT` and `CHANNELS_LIST`, and each
    secondary channel's link -- has no such poll, so a superseded
    attempt used to complete the whole setup and register a session
    with the server before noticing. The server saw two sessions per
    reconnect, the first acking nothing before the second displaced it,
    which is enough for a client to fill a bounded client cap by itself
    ([ryll#810](https://github.com/shakenfist/ryll/issues/810)).
    `run_connection` now checks the flag at each setup checkpoint and
    returns `Ok(())` -- a cancelled attempt is not a failed one, and
    nobody is waiting to hear about it -- which drops the channel-task
    set and so closes whatever had been linked. A cancel that lands
    inside a single dial or handshake still costs that one link, which
    is as tight as checkpoints can get without a cancellation point
    inside the protocol crate.

30. **The embedder chooses the rustls crypto provider; ryll chooses
    aws-lc-rs** - `shakenfist-spice-protocol` and `shakenfist-spice-rdp`
    enable no rustls provider feature and never construct a provider
    outside their tests: TLS reads the process-wide default
    (`CryptoProvider::get_default`) and fails with a message naming
    the remedy if there is none, which each crate's
    `tests/no_crypto_provider.rs` checks in a process where nothing
    installed one. A provider feature in a library
    decides which crypto library every consumer builds, and these
    crates sit under every consumer of the renderer, including
    server-role ones that want display decode and nothing else. The
    aws-lc-rs provider brings aws-lc-sys, a C library built with
    cmake, so `tools/check-slim-renderer.sh` bans it from the slim
    renderer's dependency tree (#593). The libraries' tests take
    aws-lc-rs through a dev-dependency, which never reaches a
    consumer.

    ryll itself installs `rustls::crypto::aws_lc_rs::default_provider()`
    in `main()`. It used to install ring's, matching what the libraries
    then enabled, until rustls 0.23.48 deprecated
    `ring::default_provider()` because ring has no post-quantum key
    exchange; aws-lc-rs offers `X25519MLKEM768` first, through
    rustls's default `prefer-post-quantum` feature, so ryll keeps
    rustls's default features on. That costs ryll
    nothing in build terms, because reqwest and the webrtc stack
    already link aws-lc-sys into it. An embedder of the library crates
    must now enable a rustls provider feature itself rather than
    relying on these crates' `ring` feature; kerbside's proxy already
    declares its own.
