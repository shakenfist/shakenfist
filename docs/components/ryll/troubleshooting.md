# Troubleshooting

Common issues and how to resolve them.

## Connection Issues

### "Could not connect"

In GUI mode a connection attempt that fails before a session exists
opens a "Could not connect" dialog naming the target and the error,
with Reconnect and Close buttons. Every stage of opening a channel is
bounded: the TCP dial by 15 seconds, then the TLS handshake, the SPICE
link exchange and authentication by 15 seconds each. A peer that never
answers therefore fails in at most about a minute rather than hanging.
The error names the stage that failed, which tells you where to look:

- `connecting to <host>:<port>: ...` or `timed out after 15s connecting
  to ...`: nothing answered on that port. See "Connection refused"
  below. A timeout rather than a refusal usually means packets are being
  dropped silently, by a firewall or a missing route.
- `TLS handshake with ... did not complete within 15s`: something
  accepted the TCP connection but did not answer the TLS handshake. Test
  the port with
  `openssl s_client -connect <host>:<tls-port> -CAfile ca.pem`.
- `SPICE link handshake ... did not complete`: the transport opened but
  no SPICE server replied on it.

On macOS 15 and later a process that has not been granted Local Network
access gets `No route to host` when it connects to a LAN address. Check
System Settings > Privacy & Security > Local Network for the terminal
you launched ryll from.

### "Connection refused"

**Symptom:**
```
Error: connecting to <host>:<port>: Connection refused (os error 111)
```

**Causes:**
- SPICE server not running
- Wrong host or port
- Firewall blocking connection

**Solutions:**
1. Verify the SPICE server is running:
   ```bash
   # Check if port is listening
   nc -zv <host> <port>
   ```
2. Check firewall rules on server
3. Verify the .vv file has correct host/port

### "The server requires a secured (TLS) connection"

**Symptom:**
```
Error: the server refused the link because it requires a secured (TLS)
connection (NeedSecured): connect to its TLS port instead
```

**Cause:** Server only accepts TLS connections, but you connected to the
insecure port. `NeedSecured` is the SPICE error code the server sent in
its link reply; ryll reports it as a typed `LinkRefusal::NeedSecured`, so
a library consumer can match it rather than reading the message.

**Solution:** Use `tls-port` in your .vv file, or specify both ports with
`--direct`:
```bash
ryll --direct 192.168.1.100:5900:5901
```

### "Authentication failed"

**Symptom:**
```
Error: Authentication failed: PermissionDenied
```

**Causes:**
- Wrong password
- No password provided when required
- Password encoding issue

**Solutions:**
1. Verify password in .vv file is correct
2. Check if server requires a password:
   ```bash
   # In QEMU, check -spice options
   ```
3. Try quoting the password if it contains special characters

### TLS Certificate Errors

**Symptom:**
```
Error: TLS handshake with <host>:<port>: invalid peer certificate: UnknownIssuer
```

**Cause:** Server's TLS certificate isn't trusted.

**Solutions:**
1. The `ca=` field in a .vv file contains inline PEM content
   (with `\n` escape sequences), not a file path. Ensure the
   full certificate is included.
2. A `ca=` field replaces the public CA roots rather than adding
   to them: it asserts a private PKI, so a certificate that chains
   to a public CA but not to the one named in the .vv is rejected.
   A server whose certificate comes from a public CA must be used
   without a `ca=` field.
3. Ryll accepts hostname mismatches when a custom CA is provided
   or a `host-subject` is pinned (SPICE self-signed certificates
   typically lack SAN extensions, so the name check fails against
   a backend reached by IP). With neither, the public roots apply
   and the certificate's name must match the host connected to,
   because the name is then all that identifies the backend.

### Warning: certificate accepted on the CA alone

**Symptom:** A warning in the log, and in the GUI's notifications
panel, once per connection:
```
TLS: certificate accepted on the CA alone: its name does not match the server and ...
```

**Cause:** The connection uses a `ca=` field, the server's certificate
does not carry the name ryll dialled (usual for a SPICE backend
reached by IP), and no `host-subject` is set. The CA is then the only
identity check: any certificate that CA has issued, to any host in
the same PKI, would have been accepted. A compromised host inside the
cluster could answer for this one. Shaken Fist produces exactly this
shape unless the operator has configured a certificate subject.

The connection still proceeds. Refusing it would break every
deployment that publishes no subject, so ryll warns instead.

**Solution:** Pin the server's identity with `host-subject` in the
.vv file, set to the server certificate's full subject (see
[Configuration](/components/ryll/configuration/#supported-fields)). For Shaken Fist,
set `spice_server_cert_subject` so the subject is published in the
.vv file. A pinned connection does not warn, and fails if the
certificate's subject does not match.

### "pinned host_subject: certificate subject does not match"

**Symptom:**
```
Error: TLS handshake with <host>:<port>: invalid peer certificate:
Other(OtherError(pinned host_subject: certificate subject does not match
expected "CN=hv1": attribute 0 (CN) value "hv2" does not match))
```

**Cause:** The `host-subject` pinned in the .vv file is not the subject
of the certificate the server presented. Either the .vv file is stale --
the server's certificate has been reissued with a different subject since
it was written -- or the connection reached a different server than the
one the file names.

The whole chain matters here: `invalid peer certificate` alone is also
what an untrusted issuer or an expired certificate gives, and the
`pinned host_subject` part is what says a pin refused this one. Ryll
prints the chain; a consumer of the `shakenfist-spice-protocol` crate
that renders only the outermost error will show the first line only.

**Solution:** Fetch a fresh .vv file, or correct `host-subject` to the
certificate's full subject (see
[Configuration](/components/ryll/configuration/#supported-fields)). To see the subject
a server presents:
```bash
openssl s_client -connect <host>:<tls-port> </dev/null 2>/dev/null \
    | openssl x509 -noout -subject
```

### Session drops when pasting large text into the guest

**Symptom:** Every channel disconnects at once, without a TLS
`close_notify`, just after a paste in the guest. The log's last main-channel
line is `clipboard to guest (N bytes)` with N above about 14,000. The
hypervisor's QEMU log shows `invalid agent message: data exceeds size from
header`.

**Cause:** Builds without the fix for issue #447 stop sending a large
clipboard message when the server's agent tokens run out, and never finish
it. spice-server then reads the next agent message as the rest of the old
one and disconnects the client. Neither the guest nor ryll has crashed.

**Solution:** Upgrade. ryll now holds the unsent chunks until the server
returns tokens. On an affected build, copy something short on the host
before pasting into the guest.

### Text copied in the guest arrives on the host cut short

**Symptom:** Copying a short piece of text in the guest works, but copying
more than about 2 KB puts only the first part on the host clipboard.

**Cause:** Builds without the fix for issue #474 took each 2048-byte
`AGENT_DATA` message from the server to be a whole guest agent message, so
a larger message was cut to its first chunk and its later chunks were
misread as new messages. ryll now reassembles the chunks; see
[spice-protocol.md](/components/ryll/spice-protocol/).

**Solution:** Upgrade. On a fixed build a guest clipboard copy is dropped
only if it exceeds 100 MiB, and the log then carries one
`agent message from guest dropped` warning.

## Display Issues

### "Waiting for display..." stays forever

**Symptom:** GUI shows "Waiting for display..." but never shows content.

**Causes:**
- Server isn't sending display data
- Display channel didn't connect properly
- Decompression errors (check verbose output)

**Solutions:**
1. Enable verbose logging:
   ```bash
   ryll --file test.vv -v
   ```
2. Check that the VM has a display configured
3. Look for decompression errors in the log

### Black or corrupted display

**Symptom:** Window appears but content is black or garbled.

**Causes:**
- Image decompression failing (check for WARN lines in log)
- Unsupported image type (LZ_PLT and SURFACE are not yet implemented)
- GLZ cross-frame dictionary corruption

**Solutions:**
1. Enable verbose logging (`-v`) and check `/tmp/ryll.log` for
   decompression errors or "unsupported image type" warnings
2. Look for "no pixels produced" lines which indicate a draw_copy
   was received but could not be decoded
3. GLZ corruption may appear as random wrong pixels in parts of
   the screen. One cause, references to bottom-up images, has been
   fixed; see Q6 in [OPEN-QUESTIONS.md](/components/ryll/plans/OPEN-QUESTIONS/) for
   what is left of it

### Streaming indicator

The status bar at the bottom of the window has a small
triangle (▶) glyph immediately to the left of the volume
controls. Its colour reflects the live state of the SPICE
display channel's video-stream path (MJPEG / H.264 / VP8 etc.,
i.e. the `STREAM_CREATE` / `STREAM_DATA` / `STREAM_DESTROY`
flow — not the per-frame draw_copy path).

| Colour | State | Meaning |
| --- | --- | --- |
| Grey | Off | No stream is active and none was destroyed in the last 5 s. The guest is either painting through draw_copy or idle. |
| Green | Active | One or more streams are open. Hover for the per-stream codec, dimensions, decoded-frame count, and lifetime. |
| Amber | RecentlyDestroyed | No active stream, but the server tore one down within the last 5 s. Reverts to grey if no new stream replaces it. |
| Red | Flapping | Three or more streams have been destroyed in the last 30 s with mean lifetime under 3 s. A `Warn` notification also fires once per 60 s while the pattern persists. |

What to put in a bug report when the indicator is amber or red:

1. The session pcap (start ryll with `--capture <dir>` so the
   wire traffic is on disk before the symptom appears).
2. A bug report filed from the notification panel while the
   icon is in the relevant colour — the auto-attached display
   snapshot includes `streams_recently_destroyed`, which is
   what the classifier uses.
3. The guest workload that was running (which application's
   video region the server was promoting to a stream).

The thresholds (3 destroys, 30 s window, 3 s mean lifetime,
60 s notification cool-down) are not yet configurable; they
live in `ryll/src/streaming_state.rs` and are tuned for the
flap pattern seen on QXL guests above the resolution cliff
(streams created and torn down within a few seconds, then
never re-engaged — see
[Libvirt / SPICE server recommendations](/components/ryll/libvirt-spice-recommendations/)).
Open an issue if a different workload trips them too easily
or not easily enough.

### JPEG decoder backend selection

MJPEG video streams are decoded by a per-platform JPEG decoder
selected at display-channel startup. The active backend is
exposed in bug reports as `mjpeg_decoder_backend` in the
`channel-state.json` display-channel snapshot. Selection priority:

- **macOS**: ImageIO (Apple Silicon's dedicated media block
  when available)
- **Windows**: WIC (hardware codec support where available)
- **Linux**: VA-API (hardware-accelerated JPEG via libva,
  probed at runtime if installed)
- **Fallback**: libjpeg-turbo via the vendored `mozjpeg` crate
- **Last resort**: Pure-Rust `jpeg-decoder` crate

If MJPEG video is decoding slowly or using excessive CPU,
check the `mjpeg_decoder_backend` field in a bug report (F12,
Display category). If the backend is `jpeg-decoder` (pure Rust)
on a platform that normally supports hardware acceleration, it
indicates the hardware codec was unavailable at startup. On
Linux, install `libva-dev` and ensure a render node exists at
`/dev/dri/renderD128` for VA-API support.

## Input Issues

### Keyboard input not working

**Symptom:** Key presses in the window don't reach the VM, or keys
are sent but the display never updates in response.

**Causes:**
- Inputs channel didn't connect
- Focus not on the ryll window (click on it first)
- The VM's text field may not have focus -- use Tab to
  navigate to the input field
- Scancode mapping issue for your keyboard layout
- Missing display channel capabilities (if COMPOSITE is not
  advertised, the guest QXL driver uses a slow software
  rendering path that can flood the client with uncompressed
  data, making it appear unresponsive)

**Solutions:**
1. Click on the ryll window to give it OS-level focus
2. Use Tab to move focus to the VM's input field
3. Check `/tmp/ryll.log` for `app: key` lines to confirm
   egui is receiving key events
4. Check for `inputs: key down:` lines to confirm keys are
   being sent to the server
5. Enable verbose logging and check that the display channel
   link negotiation includes COMPOSITE in the advertised
   capabilities

### A key stays held down in the guest

**Symptom:** the guest repeats a key you are not holding, or one you
never pressed.

ryll sends the guest a press when a key goes down and a release when
it comes up. If the host never delivers the release, or delivers it
as a different key, the guest is left holding the key and repeats it
until ryll lets go of every held key: when the window loses focus,
or when a dialog such as the bug report opens.

**What to do:** press F12 while the key is still repeating, and
report it as an **Input** bug. The `keyboard` section of the report's
`session.json` records what ryll saw and did:

- `held` lists the keys the guest has been sent a press for and no
  release yet, with the scancode that releases each.
- `withheld` lists keys pressed with the macOS Cmd key down. ryll
  keeps those from the guest, and their releases too.
- `recent_events` holds the last 256 keyboard events egui handed ryll:
  key presses and releases, clipboard events, modifier changes and
  focus loss. Each records the logical and physical key, whether it
  was a press or a repeat, the modifiers, what ryll did with it
  (`outcome`), and the scancodes it sent (`sent`). The F12 dialog
  releases every held key, so the last entries are `release_all`
  ones naming the key that was stuck.
- `at_secs` is seconds since the session started, the clock the
  inputs channel's `recent_events` and `traffic.pcap` also use. That
  makes it possible to match a press on the wire to the host event
  behind it, and to see whether its release ever arrived.

`events_seen` counts every event logged in the session, including
those that have since dropped out of `recent_events`.

### Mouse not working

**Symptom:** Mouse cursor visible but clicks don't register.

**Causes:**
- Network stalls can cause the input channel to fill with mouse motion
  events, which previously caused button press/release events to be
  silently dropped (fixed in 0.1.2 via motion coalescing)
- Opening a UI dialog (bug report, traffic viewer) while a mouse button
  is held could suppress the release event, leaving the server stuck in
  a "button held" state (fixed in 0.1.2 via synthetic releases)
- Known issue: mouse clicks through kerbside proxy may not
  produce display responses depending on VM/agent config
- The SPICE agent in the VM may not be running

**Solutions:**
1. Use Tab to navigate instead of mouse clicking
2. Run ryll with `--verbose` and check `/tmp/ryll.log` for
   `inputs: mouse down:` lines to confirm clicks are being sent.
   They are debug-level, so they do not appear without it
3. Submit a bug report (F12) with category **Input** — the
   channel-state.json will show whether button events are
   reaching the wire
4. The `tools/test_click.py` script can test click delivery
   independently of ryll

### "event dropped: send timed out after 5s" in the log

**Symptom:** `/tmp/ryll.log` contains
`channels: <Kind> event dropped: send timed out after 5s; renderer event
consumer is wedged or starved`, and the notification panel shows a Warn
"The display stalled and missed some updates from the server".

**Meaning:** The UI thread stopped draining the event queue for more than
5 seconds, so the main channel gave up on one event rather than stop
answering server PINGs. A related warning, `still waiting, as this event ends
the session`, means the terminal `Disconnected(Main)` event is being held
until the UI drains again; it is never dropped.

**What is and is not lost:** Latency samples, notifications and
monitors-config events are dropped. Mouse mode, agent state and session end
are not: they travel on `watch` channels or a non-dropping send.

**Where to look:** In `channel-state.json`, the main channel's
`events_dropped_count`, `events_dropped_by_kind` and `last_event_drop_ts_secs`
say what was dropped and when. To rule out a stale mouse mode, compare the
app's `mouse_mode` with main's `server_mouse_mode`.

**Causes:**
- The window was hidden: minimised, behind other windows, on another
  Space, or under the macOS lock screen. eframe does not draw a hidden
  window, and builds without the fix for issue #444 only drained the queue
  while drawing, so the queue filled within seconds and stayed full until
  the window was shown again. In a bug report this shows as hours of drops
  (mostly `Latency`) with healthy PING/PONG counts throughout. ryll now
  drains the queue from `App::logic`, which eframe keeps calling for hidden
  windows.
- A UI-thread stall while the window is visible, usually during a guest
  reboot, tracked as issue #430.

### Session becomes unresponsive after idle period

**Symptom:** After leaving the session idle for a few minutes, all
input (keyboard and mouse) stops working. The display may also
freeze.

**Causes:**
- NAT devices, firewalls, or load balancers can silently drop idle
  TCP connections. Prior to 0.1.2 ryll did not set TCP keepalive,
  so idle channel sockets could be dropped without either end
  detecting it
- The SPICE server pings secondary channels only every 300 s; if
  the TCP path is already broken, the ping never arrives
- Versions before 0.1.6 had a client-side deadlock: after
  roughly 7m45s of idle the main channel task blocked forever on
  an internal event queue whose receiver had been dropped, so
  PONGs stopped and the server tore the session down about 45 s
  later

**Solutions:**
1. Upgrade to 0.1.2+ which enables TCP keepalive (30 s idle,
   3 probes at 15 s) on all channel sockets
2. Upgrade to 0.1.6+ which fixes the idle deadlock (commit
   `370d8ce5`; regression-guarded by `make test-k1-idle`)
3. If the problem persists, check whether a network appliance
   between client and server has an unusually short idle timeout

## USB Issues

### Connection drops when attaching a USB device

**Symptom:** All channels disconnect shortly after a USB device is
connected. The QEMU log may show "usbredirparser: error invalid
packet" or an assertion failure in `redirect.c`.

**Causes:**
- Protocol mismatch between ryll and the QEMU usbredirparser version
- Server rejecting a message with unexpected length or type

**Solutions:**
1. Check the QEMU/libvirt log for the exact error message
2. Submit a bug report — the "Report this as a bug" button appears on
   both USB errors (in the USB panel) and generic channel errors (in
   the main display area)
3. Use `--capture <DIR>` to record pcap traffic for analysis

## Performance Issues

### High CPU usage

**Symptom:** ryll uses excessive CPU even when display is static.

**Causes:**
- Should not happen — the render loop polls at 20 FPS when idle
- May indicate a decompression loop or excessive mouse events

**Solutions:**
1. In headless mode, CPU usage should be near zero
2. Check if the server is sending excessive updates

### High latency

**Symptom:** Noticeable delay between input and display response.

**Causes:**
- Network latency
- Server processing time
- Proxy overhead (if using kerbside)

**Solutions:**
1. Use `--cadence` to drive input on a known cadence, and read the
   control socket's `input_rtt` and `latency` events for the numbers
   (`--latency-file` is accepted but writes nothing; see
   [Latency File Format](/components/ryll/configuration/#latency-file-format))
2. Compare with direct connection (no proxy)
3. Check network conditions

## Build Issues

### Missing graphics libraries

**Symptom:**
```
error: failed to run custom build command for `eframe`
```

**Cause:** Missing X11/OpenGL development libraries.

**Solution:** Install required dependencies:
```bash
apt-get install -y \
    libxcb-render0-dev libxcb-shape0-dev libxcb-xfixes0-dev libxcb1-dev \
    libx11-dev libxkbcommon-dev libgl1-mesa-dev libegl1-mesa-dev \
    libwayland-dev libssl-dev pkg-config
```

Or use the devcontainer:
```bash
make build
```

### Binary won't run on another machine

**Symptom:**
```
error while loading shared libraries: libxcb.so.1
```

**Cause:** Target machine is missing required libraries.

**Solution:** See [portability.md](/components/ryll/portability/) for details on binary
compatibility.

## Debugging Tips

### Enable verbose logging

```bash
ryll --file test.vv -v 2>&1 | tee debug.log
```

`--verbose` raises ryll's own crates to `debug` and leaves every
dependency at `info`. Debug output from a dependency, such as the
embedded WebDAV server's request logging, needs `RUST_LOG=debug` (or a
directive naming that crate). Asking for it admits text the guest chose
from crates ryll does not own into the log, unsanitised, so an escape
sequence in a file name can drive the terminal you read it in; read such
a log in a pager or with `cat -v`.

### Check what channels connected

Look for lines like:
```
INFO Connected to main channel successfully
INFO Connected to display channel successfully
INFO Connected to inputs channel successfully
INFO Connected to cursor channel successfully
```

### Replay draw_copy regions

The `scripts/replay_draw_copy.py` script parses verbose ryll logs
and generates an HTML animation showing where each `draw_copy`
operation landed on the surface. This is useful for diagnosing
rendering issues like misplaced tiles or missing regions.

```bash
ryll --file test.vv -v 2>&1 | tee debug.log
python3 scripts/replay_draw_copy.py debug.log -o replay.html
# Open replay.html in a browser — use Play/Step to animate
```

### Monitor network traffic

```bash
# See SPICE traffic (unencrypted only)
tcpdump -i any port 5900 -w spice.pcap
```

### Inspect a `--capture` pcap

`ryll --capture <dir>` writes one pcap per channel plus a
video of the primary surface. `tools/pcap-inspect.py`
parses those pcaps without needing tshark or scapy:

```bash
# What SPICE message types fired during the session?
tools/pcap-inspect.py opcodes <dir>/display.pcap

# Which image codecs dominate the DRAW_COPY traffic?
tools/pcap-inspect.py draw-copy <dir>/display.pcap

# What did the server send in the last 5 seconds of the
# capture, right after the artefact appeared?
tools/pcap-inspect.py timeline <dir>/display.pcap --since-last 5
```

Handy when the user reports a visual artefact that's too
fast to screenshot: capture with `--capture`, reproduce,
then use the pcap to narrow the window before diving into
source.

### Test with headless mode first

Headless mode eliminates GUI-related issues:
```bash
ryll --file test.vv --headless -v
```

If headless works but GUI doesn't, the issue is in the rendering layer.

## Bug Reports

Ryll has a built-in bug report feature that captures a snapshot of
the client's state at the moment you observe a problem.

### When to use bug reports

Use a bug report when you see:
- Display corruption (garbled pixels, wrong colours, missing regions)
- Input not working (keys or mouse not reaching the VM)
- Unexpected cursor behaviour
- Connection issues that are hard to describe

### How to generate a bug report

1. Press **F12** or click the **Report** button in the status bar.
2. A dialog appears with a privacy warning. Review it — reports may
   contain screen contents, typed keystrokes, and protocol traffic.
3. Select the **report type**:
   - **Display** — captures a screenshot, image cache state, and
     display channel traffic.
   - **Input** — captures keyboard/mouse state and recent events.
   - **Cursor** — captures the cursor cache and position.
   - **Connection** — captures session info and main channel traffic.
   - **USB** — captures usbredir channel and device state.
   - **Audio** — captures the playback channel and output device.
   - **ryll itself** — for a problem in ryll's own window rather
     than the guest's (a panel or menu that opened by itself, say):
     captures a screenshot of the whole window, which panels, menus
     and dialogs were open and when they opened, and recent
     keyboard and mouse events.
4. Optionally enter a brief **description** of what you observed.
5. Click **Capture**.

For Display reports, after clicking Capture you enter **region
selection mode**: drag a rectangle over the area of corruption.
A red overlay shows your selection.  Press **Escape** to skip and
capture without highlighting a specific region.  The report is not
written until you do one or the other; until then the guest gets
no input, and the menu's Report and Screenshot entries are
disabled.  If the window closes or ryll reconnects first, the
report is written without a region.

### What the zip file contains

```
ryll-bugreport-YYYY-MM-DDTHH-MM-SSZ.zip
├── metadata.json         — report type, description, ryll
│                           version, platform, target,
│                           timestamp (submit), triggered_at
│                           (dialog-open), submitted uptime
│                           and triggered uptime
├── session.json          — FPS, bandwidth, surfaces, uptime,
│                           keyboard state and recent key events,
│                           ryll's open panels, menus and dialogs
├── channel-state.json    — snapshot of the affected channel
├── traffic.pcap          — recent protocol traffic (pcap format),
│                           trimmed so the zip fits GitHub's
│                           25 MB attachment limit
├── screenshot.png        — full display surface captured at the
│                           moment the dialog opened (Display
│                           reports only)
├── screenshot-region.png — crop of the submit-time surface at
│                           the selected region (Display reports
│                           only, when a region was drawn)
├── window-screenshot.png — ryll's whole window, panels and menus
│                           included, as it was when the report
│                           started ("ryll itself" reports only)
└── runtime-metrics.json  — process and per-thread CPU / RSS
```

**Mac-specific verification.** If you are debugging the
runtime-metrics output specifically on a Mac, see
[`macos-metrics-verification.md`](/components/ryll/macos-metrics-verification/)
for a step-by-step acceptance-test runbook and a Mach
port-leak soak procedure.

**Timestamps.** `metadata.json` carries two timestamps:
`timestamp` / `session_uptime_secs` are when the zip was
written; `triggered_at` / `triggered_uptime_secs` are when the
user opened the dialog. For short-lived artefacts the gap
between the two is where you should be looking in
`traffic.pcap` — subtract a few seconds from
`triggered_uptime_secs`.

**Two images for Display reports.** `screenshot.png` is
captured the moment you open the dialog (before the artefact
can fade); `screenshot-region.png` is produced after you drag
the region and shows what was on screen at submit time,
cropped to your selection. Compare the two to see what
changed while you were typing the description.

### Where reports are saved

- If `--capture <DIR>` is active: `<DIR>/bug-reports/`
- Otherwise: the current working directory

### Reading display `channel-state.json` for "video not keeping up"

When a Display bug report is submitted because video appears to
stutter or fall behind, these fields in `channel-state.json` tell
you which part of the pipeline was slow without re-running the
session. Why they are these fields is in
[diagnostics.md](/components/ryll/diagnostics/#diagnosing-video-not-keeping-up-how-the-instrumentation-is-shaped).

- `decode_total_count`, `decode_failed_count`,
  `decode_from_cache_count` — cumulative decode counters since
  the channel started.
- `decode_recent_min_us`, `decode_recent_max_us`,
  `decode_recent_mean_us` — min / max / mean decompression
  wall-time in microseconds over the most recent decodes that
  actually invoked the decoder (cache hits and failures are
  excluded). Read alongside `recent_decodes[].decode_duration_us`
  and `.image_type` to see whether GLZ or JPEG is the slow
  format. A mean above a few milliseconds on a busy session
  points at decode CPU as the bottleneck.
- `socket_read_count`, `socket_reads_at_chunk_cap`,
  `socket_max_chunk_bytes` — how often the channel's 256 KB
  socket read returned full (a proxy for "the OS recv buffer
  had bytes waiting when we read"). A high ratio of
  `socket_reads_at_chunk_cap` to `socket_read_count` indicates
  the read loop is not keeping up with the arrival rate; a low
  ratio means the wire / server is the bottleneck, not us.
- `ack_send_count`, `last_ack_send_ts_secs`,
  `recent_ack_intervals_secs` — ACK cadence. A long tail in
  `recent_ack_intervals_secs` (or a gap between
  `last_ack_send_ts_secs` and `triggered_uptime_secs`) means we
  stopped consuming server messages for that long, which
  applies SPICE-level backpressure on the server.
- `writer_dropped_count` — number of pcap-capture packets the
  dedicated writer thread's bounded queue rejected because it
  was full. Zero unless `--capture` is active. A non-zero
  value implicates disk speed (or anything else slowing the
  writer thread) rather than decode CPU or socket-read pacing;
  the rest of the SPICE pipeline keeps running because the
  enqueue is non-blocking.

In `session.json` (a sibling artefact in the same zip):

- `video_drop_count` — number of display frames dropped
  because the H.264 encoder thread's queue was full when the
  egui frame loop tried to enqueue. Zero unless `--capture`
  is active. A non-zero value implicates encoder CPU (or MP4
  write speed) rather than the SPICE pipeline; the egui frame
  loop stays responsive because the enqueue is non-blocking.
- `image_ready_lag_recent_{min,max,mean}_us` and
  `display_mark_lag_recent_{min,max,mean}_us` — microseconds
  spent waiting in the renderer→app mpsc queue, computed
  over a bounded recent window of samples. `image_ready_*`
  covers per-image emissions (high cadence); `display_mark_*`
  covers per-frame-boundary emissions. A high mean here when
  `channel-state.json`'s `decode_recent_max_us` and
  `socket_reads_at_chunk_cap` look healthy implicates the
  egui loop / GUI thread as the bottleneck — typically a
  long-running synchronous operation inside `App::update`
  starving the event drain. `max` is the most informative
  single number; within-batch samples are correlated so
  `mean` is biased by batch size.

**MP4 finalisation trade-off.** The MP4 moov atom is written
by the encoder thread after the sender drops, not synchronously by `CaptureSession::close()`.
In practice the encoder thread finalises within milliseconds of
close, but a bug report assembled in a very short window
after a disconnect may see an unfinalised (unplayable)
`display.mp4`. On a clean exit (window close or SIGINT) ryll
waits up to five seconds for the encoder thread before the
process exits, so the capture directory's own `display.mp4` is
complete unless ryll was killed or crashed, or the encoder was
wedged (the log then says the writer threads were still
running). The pcap files and the rest of the report are
unaffected.

To read the report:

1. `unzip ryll-bugreport-*.zip` and open `channel-state.json`.
2. Check `decode_recent_*` first — if decode dominates, the
   server is sending fine; look at decoder CPU or compression
   format.
3. If decode is fast, check `socket_reads_at_chunk_cap` vs
   `socket_read_count` — a high ratio means the read loop is
   behind; a low ratio means arrival is the bottleneck.
4. Cross-check `recent_ack_intervals_secs` — flat intervals at
   the expected cadence mean SPICE flow control is healthy;
   long gaps mean we paused.

### Live traffic viewer

Press **F11** or click **Traffic** in the status bar to open a side
panel showing SPICE protocol messages in real time.  This is useful
for live debugging without generating a full bug report.

- Use the channel checkboxes to filter by channel (e.g. hide the
  noisy display channel to focus on inputs).
- Click **Pause** to freeze the display for inspection.

## Playback channel observability

The playback (audio) channel exposes detailed diagnostics in bug
reports to help characterise silent-audio or stuttering symptoms.
File an **Audio** bug report (F12): its `channel-state.json` is the
playback snapshot, with counters for every stage of the audio
pipeline. A Connection report covers only the main channel and will
not help here. Use the snapshot to answer "where did the audio go?"

**Reading playback diagnostics:**

- **`data_packets_received` > 0**: Server is sending audio DATA packets.
  If this is zero mid-session, the server stopped sending (check whether
  audio is muted on the server, or whether the session is in a paused
  state).

- **`data_packets_decode_failed` > 0**: ryll's Opus decoder rejected a
  packet, so the packet was neither played nor forwarded. In `--rdp` and
  `--web` modes the packet reaches the RDP client or the browser only
  after ryll has decoded it, so a failure here is audio that client never
  heard either: silence or gaps in a client with working audio point at
  this counter first. A real server sends none, so a steady count means
  the server's stream is malformed, or the stream's shape is one ryll
  cannot decode (see the entry on `channels` above); there is no setting that lets
  such a packet through.

- **`data_packets_decoded` (roughly equal to `data_packets_received`)**:
  Audio decoder is keeping up. If decoded is significantly less than
  received, the decoder is failing or too slow; check `data_packets_decode_failed`.
  An Opus session with more than 2 `channels` fails every packet by
  construction (an Opus decoder takes 1 or 2), so look at `channels` in
  `current_session` first.

- **`device_callbacks_total` increasing**: CoreAudio (macOS), WASAPI
  (Windows), or ALSA (Linux) is pulling audio samples from the device.
  If this is flat mid-session, the device has stopped requesting audio
  (device-side problem, not ryll).

- **`device_underrun_count` rising**: The audio pipeline ran out of decoded
  samples when the device asked for them, so silence was fed to the speaker.
  Non-zero = buffer starvation. Cross-check with `data_packets_decoded`;
  if decoded is high but underruns are rising, the ring buffer is too small
  or samples are being dropped upstream.

- **`ring_overflow_count` rising**: Decoded samples were dropped because the
  ring buffer was full. This suggests the device clock has stopped or is
  running much slower than the network; the encoder is ahead of the consumer.

- **`current_session: Some(...) vs None`**: When the session is `None`, audio
  was never started (no SPICE_MSG_PLAYBACK_START received) or was stopped
  (SPICE_MSG_PLAYBACK_STOP received). When present, it includes the sample
  rate, channel count, and codec (Opus or raw PCM) the server declared.

- **`data_packets_unsupported_codec` > 0**: The server negotiated a codec
  ryll cannot play, so every DATA packet is being dropped. ryll also raises
  a notification the first time this happens.

- **`starts_refused` > 0**: A `PLAYBACK_START` declared a channel count or
  sample rate outside the range any output could serve, so the stream it
  described was dropped whole rather than set up. The accepted ranges are
  1 to 8 channels and 4 kHz to 384 kHz; a real server sends 2 channels at
  48 kHz. A non-zero count means something upstream is malformed or
  hostile, not misconfigured. The log carries the values of the first
  refusal only (it is a once-per-session warning, so a server cannot
  flood it); the counter carries the rest. A refusal leaves any running
  stream alone, so with a live `current_session` its codec, rate and
  channels may describe a stream the server has since replaced.

- **`output`**: The device the sound is going to. If it is not the device
  you are listening to, the problem is local routing, not ryll or the
  guest. On a platform that moves default-device streams by itself (macOS),
  `output_reroute_count` counts those moves.

- **`output: null` with `output_error` set, during a session**: ryll has
  no working output stream — no device, or the stream died (device
  unplugged, sample rate changed underneath it, audio server restarted).
  ryll retries with a backoff of up to 30 seconds, and raises one
  notification when output is lost and another once a new stream has
  played for 10 seconds. If `current_session` is null, nothing is
  retrying: `output_error` is the last error of an earlier session, kept
  for the report.

- **`output_streams_started` climbing in step with `output_failure_count`**:
  the device opens and then dies straight away. ryll keeps doubling the
  backoff for a stream that dies within 10 seconds, so this settles at
  one attempt every 30 seconds, inside a single notified failure streak.

- **`--web` mode**: The `output*` fields describe the stream ryll opens
  on the host it runs on, not what the browser hears; browser audio is
  forwarded before that stream. On a server with no audio device,
  `output: null`, an `output_error` of "no audio output device found"
  and an `output_failure_count` that climbs every 30 seconds are
  expected and harmless. The notifications are suppressed in this mode
  for the same reason.

- **`audio_volume_percent` / `audio_muted` in `session.json`**: ryll's own
  status-bar volume and mute, applied on top of the guest's volume. Check
  these first.

**USB and WebDAV analogues:**

For USB redirect issues, the `usbredir` section includes
`redirected_devices` (list of currently-forwarded devices with vendor/product
IDs and per-device byte counts) and `device_connect_total` /
`device_disconnect_total` (connection event counts). For file-share issues,
the `webdav` section includes `http_requests_received` (HTTP request count)
and `active_session_count` (currently-open connections).

## Counters for values a server chose

Ryll bounds several values a server picks (see "Values a server
chooses" in [`spice-protocol.md`](/components/ryll/spice-protocol/)) and counts each
time a bound had to act. None of these counters is in the control
socket's `stats` result; read them from the `channel-state.json` of
the channel's bug report. A real server leaves all of them at zero, so
a non-zero value means something upstream is malformed or hostile, not
that ryll is misconfigured. Each of these also logs, once per session
rather than once per occurrence, and the counter carries the rest; the
level is `warn` except where a bullet below says otherwise.

- **`channel_lists_refused` > 0** (main): a `CHANNELS_LIST` held more
  than 64 entries and was dropped whole. The session carries on with
  whatever list it had already accepted, so if the refused list was
  the first the symptom is a connected session with no picture. Check
  the server, not ryll's options; there is no setting to raise the cap.
- **`activate_reports_clamped` > 0** (display): a
  `STREAM_ACTIVATE_REPORT` asked for a window under 5 frames or a
  timeout outside 100 to 60,000 ms and ryll used the bound instead.
  Video is unaffected; ryll simply reports less often than the server
  asked.
- **`glz_dictionary_cross_refs_abandoned` > 0** (display): an image's
  GLZ stream referenced ids the dictionary did not hold, and after the
  first such reference spent its 100 ms wait the rest were skipped. The
  pixels those references would have copied are missing, so look for
  corrupted regions at the same time. A server encoding against a
  larger window than ryll keeps (`--glz-dictionary-cap-mib`) is the
  benign cause; see "Glz dictionary pressure" below.

  Read zero here as "no image named more than one id the dictionary
  did not hold", not as "none at all". The reference that spends an
  image's budget is the one that waited, and it is reported by the
  `glz: cross-image ref ... not in dictionary after 100ms timeout`
  warning rather than by this counter, so an image with exactly one
  unsatisfied reference leaves the counter at zero. The abandonments
  this counter does carry are logged at `debug`, not `warn`: one image
  can produce a great many of them, and the warning above has already
  named the first.
- **`bulk_writes_refused` > 0** (usbredir): a mass-storage write
  delivered more bytes than its command declared and was refused with
  nothing written. The guest saw a failed command and may report an
  I/O error on the shared disk; the image is intact.
- **`decompressed_size_limit_exceeded_count` > 0** (usbredir, and
  separately webdav, which has a counter of the same name): a
  `COMPRESSED_DATA` frame declared more than 64 MiB uncompressed and was
  dropped. Read the one in the channel you are debugging.
- **`mux_clients_dropped_backpressure` > 0** (webdav): a shared-folder
  client's request queue filled and the client was closed. The guest
  reconnects, so the visible symptom is a transfer that restarted. An
  ordinary file transfer does not do this; look at what the host disk
  or the WebDAV directory was doing. A client whose response closed
  before the guest finished sending its request is closed too, with
  the same `webdav: dropping client` log line, but is not counted
  here: that is how a rejected PUT ends.
- **`mux_clients_reaped_idle` > 0** (webdav): a shared-folder client
  went five minutes without a byte in either direction and was closed.
  Usually that client's `spice-webdavd` died mid-request: the SPICE
  channel is to the SPICE server, so it survives the daemon and nothing
  else can free the client, which holds one of the 64 concurrent-client
  slots until it does. A count that climbs steadily towards 64 while the
  share still works is that daemon dying repeatedly -- look at the
  guest's journal for it. A single count alongside a shared folder that
  paused for minutes and then re-opened a connection is the other case:
  a live keep-alive connection that was merely quiet, which costs one
  reconnect and nothing else.
- **`mux_frames_discarded_after_close` > 0** (webdav): request bytes
  arrived for a shared-folder client ryll had closed, and were dropped
  rather than being read as a new connection starting mid-request. In
  ordinary operation the guest has finished sending before a close goes
  out, so this stays at zero; it rises alongside a client ryll gave up
  on, where the close and the rest of the request cross in flight. Read
  it beside `mux_clients_dropped_backpressure` and the 64-client cap.
  Climbing with neither of those is either a guest writing to a
  connection it has been told is closed, or a `spice-webdavd` that
  restarted: ryll holds a closed connection id for five seconds, and a
  restarted daemon numbers its connections from one again, so the
  first frames of a connection that reuses a held id are discarded.
  That case costs one stalled request and clears itself, either when
  the guest closes the connection or when the hold lapses; a share
  that stays broken for longer than that is not this.

## Guest agent diagnostics

The guest agent (vdagent) carries clipboard and display-resize messages
between ryll and the guest. ryll watches whether it is still reading them.

**How a stall is detected.** spice-server limits how much agent data the
client may have outstanding: each `AGENT_DATA` chunk costs one token, the
client starts with 10, and the server hands them back in batches of five
as the guest consumes the data. If ryll has agent messages waiting, has no
tokens left, and gets none back for 5 seconds, the guest has stopped
reading. A Warn notification then appears: "Guest agent is not accepting
messages (clipboard and display resize are on hold)". While the stall
lasts it repeats every 20 seconds, folding into the same panel entry and
raising its count. When tokens come back, the log records `guest agent
accepting messages again after Ns` and the episode ends.

Nothing is checked while ryll has nothing to send: an agent that stalls
while idle is noticed the next time you copy, paste or resize. ryll used to
probe the agent every 30 seconds with `VD_AGENT_MONITORS_CONFIG` and wait
for a `VD_AGENT_REPLY`. On QXL guests spice-server passes that message to
the display device instead of the agent, so the reply never came and the
probe reported a stall on healthy guests (issue #429).

**Agent fields in `MainSnapshot` (visible in Connection bug reports):**

| Field | Meaning |
|-------|---------|
| `agent_tokens` | Agent tokens ryll holds right now: `AGENT_DATA` chunks it may send before the server returns more. |
| `queued_agent_message_count` | Agent messages waiting for tokens, including one partly sent. Usually zero. |
| `agent_starved_since_ts_secs` | Session-relative seconds at which ryll ran out of tokens with messages still queued, while that is still the case. Set means the guest is not reading right now. |
| `agent_stall_count` | Starvation episodes that lasted long enough to raise the notification. Cumulative. |
| `agent_request_count` | `VD_AGENT_MONITORS_CONFIG` messages sent (one per window resize or display change). |
| `agent_reply_count` | `VD_AGENT_REPLY` messages received. Stays at zero on QXL guests, where the agent never sees `MONITORS_CONFIG`; that is normal. |
| `agent_reply_error_count` | Replies whose error code is not `VD_AGENT_SUCCESS` (1). Should be zero. |
| `last_agent_reply_ts_secs` | Session-relative seconds of the most recent REPLY. |
| `last_agent_reply_lag_us` | Microseconds between the most recent matched send and its REPLY, where replies arrive at all. |
| `recent_agent_reply_lag_us` | Ring of the last 16 reply lags, in microseconds. |
| `outstanding_agent_request_count` | `MONITORS_CONFIG` sends without a matched REPLY. Grows by one per send on QXL guests and is not a stall signal; saturates at 99. |
| `resize_requests_sent_count` | Display sizes sent to the agent. Cumulative. |
| `resize_unapplied_count` | How many of those the guest never applied. Cumulative. |
| `outstanding_resize` | The size sent and not yet judged, with the session-relative seconds at which it was queued for the agent. `None` between requests. |

### The guest ignores a resize

Resizing the ryll window, or asking for a size over the control socket,
sends the guest a `VD_AGENT_MONITORS_CONFIG` and nothing more: the
request is fire-and-forget, and on a QXL guest the agent never replies
to it at all. A guest that acts on it creates a new primary surface,
which is the only evidence ryll gets.

So ryll watches for that surface. If none arrives within 5 seconds of
the request, a Warn notification says "The guest did not apply the
requested display resolution -- check that spice-vdagent is running in
the guest's desktop session", the log line beside it names the size,
and `resize_unapplied_count` grows. The notification's text is the
same for every size, so dragging a window edge on such a guest folds
into one entry rather than one per size it passed through. The size
the guest picks need not be the one asked for -- a driver pads the mode,
a desktop rounds it -- so any new primary surface counts as the guest
having acted, including one the same size as the old one. A request for
the size the guest is already at is not judged at all: there is nothing
for it to apply, and a control client polling `resize` with the size it
just read would otherwise be told the guest had ignored it.

The five seconds are the guest's. A request still waiting in ryll's own
agent queue for tokens the agent is not returning has not reached the
guest, so the deadline waits another interval rather than blaming
spice-vdagent; that case has its own notification ("Guest agent is not
accepting messages..."), and `queued_agent_message_count` and
`agent_starved_since_ts_secs` in the same table are where it shows. A
request the agent never collected is dropped unjudged when the agent
disconnects.

The usual causes, in the order worth checking inside the guest:

- the per-user `spice-vdagent` is not running in the desktop session
  (the system `spice-vdagentd` answering the capabilities exchange at
  connect is not enough): `pgrep -a spice-vdagent`. That includes a
  guest still booting or sitting at its login screen, where the first
  resize ryll sends on connect can arrive before any desktop session
  has an agent; if the warning appeared only then, resize again once
  the desktop is up before looking further;
- the desktop does not honour agent-driven resizes, which some Wayland
  sessions do not;
- the display driver has no such mode: `xrandr` in the guest.

## Auto-snapshot mode for intermittent issues

When you're hunting for an intermittent issue (audio that drops silent for 30
seconds, streams that flap between encodings, latency that spikes mid-session),
it's often too late to hit F12 after the symptom passes. **Auto-snapshot mode**
is a "flight-data-recorder" that fires a complete bug-report zip every N seconds
into a rolling subdirectory, capturing whatever was happening at that moment
regardless of whether you noticed a problem in real time.

### When to enable auto-snapshot mode

- **Intermittent audio issues** — audio works fine for minutes, then goes silent
  for 30 seconds, then returns. You can correlate playback counters across
  snapshots before and after the silence to find where the pipeline broke.
- **Stream flapping** — SPICE streams are constantly created and destroyed,
  causing display lag. Auto-snapshot captures stream-state transitions across
  multiple snapshots.
- **Intermittent latency spikes** — responsiveness drops for 10 seconds then
  recovers. The snapshots before, during, and after the spike show CPU usage,
  decode latencies, and buffer states.
- **Mysterious disconnects** — the session drops unexpectedly and you didn't
  see an error message. Auto-snapshots up to the disconnect provide the
  channel state and traffic at the moment before the fault.

### Usage

```bash
# Fire a snapshot every 30 seconds, keep the last 20 zips (~30 MiB at typical sizes)
ryll --file connection.vv --auto-snapshot-interval 30

# Custom cap and output directory
ryll --file connection.vv --auto-snapshot-interval 60 \
     --auto-snapshot-cap 10 --bug-report-dir /tmp/session-debug
```

At session start, an `Info` notification confirms auto-snapshot mode is enabled
with the interval, cap, and target path. The status bar shows
`Auto-snapshot: N/{cap}` while the mode runs, where N is the number of zips in
the directory: it rises with each write until the cap is reached and then stays
there, because pruning keeps it bounded. Reusing a `--bug-report-dir` starts it
at whatever the previous run left behind, counted at startup — so an N *above*
the cap means that directory was inherited with more zips than the current cap
allows, which happens when the cap was lowered between runs or a previous run
died mid-prune. The startup count is a listing and not a prune, deliberately, so
nothing of the previous run is deleted before this session writes a snapshot of
its own; the first write's prune then brings N down to the cap. Hover the line
for how many this session wrote and pruned. N comes from a listing taken after
each write, so it holds its last value — rather than dropping to zero — if the
directory ever cannot be read; a `cannot read output dir` warning in the log is
the reason when it stops advancing. Where *no* listing has succeeded yet, N is
`?` rather than 0: a directory carrying the write bit but not the read bit lets
every snapshot land while no listing ever counts them, and `0/{cap}` would be a
number nothing measured. The same warning says why, and the report JSON carries
`auto_snapshots_on_disk` as null in that case. No per-snapshot notifications are
sent so the panel doesn't spam.

### Finding and reading auto-snapshot files

Snapshots are written to `<bug-report-dir>/auto-snapshots/` with filenames that
encode the UTC timestamp and session uptime:

```
ryll-auto-snapshot-2026-05-18T20-37-42Z-T+47.3s.zip
```

Each zip is a complete bug-report artefact containing:
- **`channel-state.json`** — all channels merged with full diagnostics (playback
  counters, stream state, latencies, decoding metrics, etc.)
- **`traffic.pcap`** — raw SPICE traffic covering all channels for the ~N-second
  window preceding the snapshot
- **`metadata.json`** — session context (ryll version, platform, target)
- **`runtime-metrics.json`** — CPU, memory, and FD usage at snapshot time
- **`notifications.json`** — all in-app notifications (channel events, gaps, etc.)
- **Screenshot** — the display surface at snapshot time (if available)

To diagnose an intermittent issue:
1. Run the session with auto-snapshot enabled
2. After reproducing the symptom, review the snapshots around the time it occurred
3. Compare `channel-state.json` across adjacent snapshots to see what changed
4. Use `tools/pcap-inspect.py` on the `.pcap` files to see what traffic flowed

The rolling cap is enforced by age (oldest files pruned first), so disk usage
stays bounded. At the default cap of 20 zips with typical sizes (~1 MiB each),
you'll use ~20 MiB total.

See [auto-snapshot mode](/components/ryll/diagnostics/#auto-snapshot-mode---auto-snapshot-interval)
in the diagnostics guide for more details on what each field means.

## Display image cache pressure

The SPICE server flags certain decoded image frames with `CACHE_ME` to
reduce bandwidth on future repeated use. Ryll caches these decoded RGBA
frames client-side; without a bound, sustained video playback can cause
the cache to grow unbounded. Measured against full-frame ZlibGlzRgb
video, an uncapped cache grew at 30 MiB/s and reached 2.8 GiB in 90
seconds.

The `--image-cache-cap-mib` flag (default 256 MiB) bounds the cache with
an LRU eviction policy: when the total cached bytes exceed the cap, the
least-recently-used entries are evicted until the cap is satisfied. This
is essential for long-running desktop sessions without risk of OOM.

The cap counts pixel bytes only, so it is paired with an entry-count
cap of `cap_bytes / 128` entries — 128 bytes being a round figure
charged slightly over the roughly 123 bytes of per-entry container
overhead (LRU node, the reference-counted header each cached buffer
carries, hash-map slot, allocator headers) that the byte counter
cannot see. Without it a stream of tiny images — a 1x1
RGBA image accounts for 4 bytes and really costs around 120 — would
fit tens of millions of entries inside a 256 MiB cap and take
gigabytes of RSS. The same pairing applies to the GLZ dictionary,
which shares the same LRU implementation. Entry-cap evictions are
counted in `image_cache_evictions_total` /
`glz_dictionary_evictions_total` like any other cap-driven eviction.

Both caps count the pixels the cache owns. The GLZ dictionary also
shares its buffers with decodes in flight: a decode holds a reference
to its source image, so an entry evicted while one of its fragments
is being copied stays alive until that copy finishes, and resident
bytes can briefly exceed `--glz-dictionary-cap-mib` by up to one
source image per display channel decoding at that moment. That is a
transient rather than a leak — the entry is freed as soon as the
decode lets go of it — but it is why a snapshot taken during heavy
GLZ traffic can read a little above the cap. The image cache lends
its entries out rather than sharing them, so `--image-cache-cap-mib`
has no such transient.

### Interpreting cache statistics in a bug report

When you file a Display bug report (F12), the `channel-state.json`
includes three cache-related fields under the display channel entry:

- **`image_cache_cap_bytes`** — the configured cap in bytes. This
  confirms what cap the session ran under without re-reading the CLI
  invocation. Multiply by 1,048,576 to convert MiB flags (e.g. `256 MiB
  = 268,435,456 bytes`).

- **`image_cache_evictions_total`** — cumulative count of LRU evictions
  since the session started. High counts indicate the workload is
  churning past the cap; compare this across snapshots to see eviction
  rate. If the eviction count is zero but `image_cache_bytes` is steady
  around the cap, the cache is at equilibrium (most accesses hit
  recently-cached entries).

- **`image_cache_evicted_bytes_total`** — cumulative bytes freed by LRU
  evictions since the session started. Correlate with
  `image_cache_bytes` to assess cache pressure: if
  `image_cache_evicted_bytes_total` is much larger than
  `image_cache_cap_bytes`, the workload is heavily churning past the
  cap; if `image_cache_evicted_bytes_total` is small and
  `image_cache_bytes` is steady well below the cap, the workload is
  not pressuring the cache at all.

### Adjusting the cache cap

**Lower the cap on small-RAM hosts.** Ryll's default is 256 MiB,
suitable for typical 8–16 GiB desktop machines. On a 2 GiB or 4 GiB
embedded system, reduce the cap (e.g. `--image-cache-cap-mib 64` or
`--image-cache-cap-mib 128`) to leave more RAM for other processes.
Monitor auto-snapshots to confirm `image_cache_bytes` never exceeds the
cap and evictions are not excessive.

**Raise the cap for heavy CACHE_ME workloads.** If you are running
sustained video playback (e.g. a full-frame animated desktop) and you
see high `image_cache_evictions_total` across auto-snapshots with
`image_cache_bytes` constantly at the cap, the workload is aggressively
churning. Increase the cap (e.g. `--image-cache-cap-mib 512`) so more
frames stay hot in cache, reducing the decode load on the next replay.
This is a trade-off: larger cache = higher RAM cost but potentially
fewer redecompressions of the same frame.

## Glz dictionary pressure

GLZ ("Generic LZ") is a dictionary-based compression variant SPICE uses
on `Glz` and `ZlibGlz` image payloads. Decoding a GLZ-compressed frame
can reference back-window entries from earlier frames the server told
the client to remember (`IMAGE_FLAGS_CACHE_ME` on the originating
Glz/ZlibGlz payload). The shared GLZ dictionary holds those decoded
entries client-side so subsequent back-references resolve.

The GLZ dictionary was originally an unbounded
`Mutex<HashMap<u64, Vec<u8>>>` — entries were appended on every
`CACHE_ME` payload and removed only on explicit server-driven
`inval_*` messages. Workloads where the server never sent `inval_*`
(notably the full-frame ZlibGlzRgb video fallback observed in
sessions 003a and 004d-g) leaked memory at roughly 30 MiB/s and drove
the multi-GiB RSS runaway that motivated capping it. This
also produced one of the more confusing snapshot readings of the
project: a 5 GiB `image_cache_bytes` value against a 256 MiB cap,
because the snapshot then summed the two caches together (see the
schema-change note below).

The `--glz-dictionary-cap-mib` flag (default 256 MiB; see
[configuration.md](/components/ryll/configuration/)) bounds the dictionary with the
same byte-capped LRU as the image cache: when total entry bytes exceed
the cap, oldest entries are evicted until the cap is satisfied.

### Schema change: caches reported separately

Bug reports written by older ryll builds summed two caches into one
set of fields: `image_cache_bytes`, `image_cache_entries`, and
`image_cache_ids` covered the renderer's `BoundedImageCache` together
with the SPICE `GlzDictionary` decompression cache. This made bug
reports ambiguous: a 5 GiB `image_cache_bytes` reading against a
256 MiB cap — which we have observed in practice — actually came
from the GLZ dictionary, not the image cache, but nothing in the
snapshot distinguished the two.

Current builds report the two separately: the `image_cache_*`
fields reflect only the
`BoundedImageCache` (CACHE_ME-flagged decoded RGBA frames).
`image_cache_ids` is also truncated to the 64 most recently used
keys, MRU first, rather than being the full sorted key set;
`image_cache_entries` carries the true total. The GLZ
dictionary's state is reported separately under the new
`glz_dictionary_*` fields described below. As a result,
`image_cache_bytes` in a current bug report will be roughly an order
of magnitude smaller than the same field in an older report under an
equivalent workload; to compare against an older report, add
`image_cache_bytes + glz_dictionary_bytes`.

### Interpreting GLZ dictionary statistics in a bug report

When you file a Display bug report (F12), the `channel-state.json`
includes five GLZ-related fields under the display channel entry:

- **`glz_dictionary_bytes`** — current total bytes held by the GLZ
  dictionary. Should always be at or below `glz_dictionary_cap_bytes`.
  A reading well below the cap means the workload is not GLZ-heavy
  (or `win_head_dist` is keeping the dictionary trimmed); a reading
  pegged at the cap means the LRU is actively recycling entries.

- **`glz_dictionary_entries`** — current entry count. Read alongside
  `glz_dictionary_bytes` to estimate average entry size (a 256 MiB
  reading with ~25 entries implies ~10 MiB per entry, i.e.
  full-frame RGBA payloads — the symptom of the QXL resolution-cliff
  fallback path).

- **`glz_dictionary_cap_bytes`** — the configured cap in bytes,
  mirroring `--glz-dictionary-cap-mib`. Surfaced so a bug report
  tells you what cap the session ran under without re-reading the
  CLI invocation. Multiply MiB flags by 1,048,576 (e.g. `256 MiB =
  268,435,456 bytes`).

- **`glz_dictionary_evictions_total`** — cumulative count of LRU
  evictions since the session started. High counts indicate the
  workload is churning past the cap. Zero with `glz_dictionary_bytes`
  pinned near the cap means the dictionary is at steady-state where
  `win_head_dist` keeps it just at the boundary.

- **`glz_dictionary_evicted_bytes_total`** — cumulative bytes freed
  by LRU evictions. If this is much larger than `glz_dictionary_cap_bytes`,
  the workload has churned through many cap-fulls of GLZ entries;
  if it stays small while `glz_dictionary_bytes` is steady, the
  dictionary is not under pressure.

### Adjusting the GLZ dictionary cap

**Lower the cap on small-RAM hosts.** As with the image cache, the
default 256 MiB suits 8–16 GiB desktops. On embedded or low-RAM hosts,
reduce both caps together (e.g. `--image-cache-cap-mib 64
--glz-dictionary-cap-mib 64`). Monitor auto-snapshots to confirm
`glz_dictionary_bytes` never exceeds the cap and that evictions are
not so aggressive they break GLZ back-references (which would show up
as decode failures or visual corruption in the rendered surface, not
as a counter — file a bug report if you see that pattern).

**Raise the cap for sustained GLZ-heavy workloads.** If
`glz_dictionary_evictions_total` is rising fast across auto-snapshots
with `glz_dictionary_bytes` constantly at the cap, the server is
producing more GLZ back-references than the cap can hold hot.
Raise the cap (e.g. `--glz-dictionary-cap-mib 512`) so more entries
stay resident. The trade-off is exactly the same shape as the image
cache: larger dictionary = higher RAM cost but potentially better
decompression locality.

**Reduce GLZ pressure server-side as well.** Many high-RSS sessions
trace back to the QXL streaming-heuristic cliff at 1600+ pixel-wide
guests, where every video frame falls back to a full-frame ZlibGlzRgb
update. See [`libvirt-spice-recommendations.md`](/components/ryll/libvirt-spice-recommendations/)
for the server-side recommendations (`auto_lz` instead of `auto_glz`,
`streaming-video=filter` instead of `all`, `virtio-vga` instead of
`qxl`) that reduce how often the GLZ path fires in the first place.

## Getting Help

If you can't resolve an issue:

1. Generate a bug report (F12) to capture the current state
2. Collect verbose logs: `ryll --file test.vv -v 2>&1 | tee debug.log`
3. Note the exact error message
4. Note your OS, Rust version, and how you built ryll
5. Open an issue on the GitHub repository with the bug report zip
   and log file attached
