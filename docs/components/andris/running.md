# Running andris

How to build andris, point it at an X display, and connect to it with
ryll, directly or through kerbside. For building and testing the
code itself, see [development.md](/components/andris/development/).

Andris exports a display that is already running. It never starts or
configures a desktop: it connects to the X server as an ordinary
client, captures the root window, and injects keys and pointer events
with the XTEST extension.

## Installing and building

Most people should install the wheel from PyPI:

```bash
pipx install andris        # or: pip install --user andris
```

It holds the compiled binary, with the H.264 encoder built in, for
x86_64 and aarch64 Linux with glibc 2.28 or newer. To run it as a
service beside xrdp, continue at [xrdp.md](/components/andris/xrdp/#installing); to
give it a desktop of its own to export, see
[own-session.md](/components/andris/own-session/).

To build it yourself:

```bash
make release
```

builds `target/release/andris` inside the devcontainer; `make build`
makes a debug binary at `target/debug/andris`. See
[development.md](/components/andris/development/) for why the build runs in Docker.
The binary is an ordinary dynamically linked executable, so copy it
to the machine whose desktop you want to export. It needs only the C
and C++ runtime libraries. libpulse is optional: andris loads it when
it first needs sound, and without it logs `cannot load libpulse, so
andris serves without sound`, naming the package to install
(`libpulse0` on Debian and Ubuntu, `pulseaudio-libs` on Fedora and
RHEL), and offers no playback channel, as `--no-audio` does. Everything
else works.

Ryll's `shakenfist-spice-compression` crate bundles openh264, so the
first build also compiles it even though andris only encodes images
([ryll#499](https://github.com/shakenfist/ryll/issues/499)).

## Options

```text
andris --ticket-file PATH [options]
```

| Option | Default | Meaning |
|--------|---------|---------|
| `--ticket-file PATH` | none; required | File holding the SPICE ticket (password) clients must present |
| `--platform x11\|synthetic\|qemu` | `x11` | The display system to export; `qemu` only in a build with the `qemu` feature |
| `--display DISPLAY` | the `DISPLAY` environment variable | The X display to export, such as `:10`; used by `--platform x11` |
| `--synthetic-size WxH` | `1024x768` | The test pattern's size; used by `--platform synthetic` |
| `--qmp PATH` | none | The QMP socket of the qemu whose guest to export; required by `--platform qemu` and refused with any other, and present only in a build with the `qemu` feature |
| `--listen ADDR:PORT` | `127.0.0.1:5900` | The plain TCP listener |
| `--tls-listen ADDR:PORT` | none | A TLS listener; needs `--tls-cert` and `--tls-key` |
| `--tls-cert PATH` | none | The TLS certificate chain, as PEM, leaf first |
| `--tls-key PATH` | none | The TLS private key, as PEM |
| `--metrics-address ADDR:PORT` | none | Serve Prometheus metrics on this address. Andris serves none without it. It must be a loopback address unless `--metrics-allow-remote` is given (see [Prometheus metrics](#prometheus-metrics)) |
| `--metrics-allow-remote` | off | Let `--metrics-address` bind an address other than loopback. The exposition is unauthenticated, so this asserts that only a scraper can reach it |
| `--frame-interval-ms MS` | `33` | The shortest time between two frames, a cap on the frame rate (33 is about 30 frames a second); at least 20. It is a cap, not a timer: see [What a client gets](#what-a-client-gets) |
| `--scrub-period SECONDS` | `4` | How long the scrub takes to re-read the whole desktop, looking for changes the X server did not report, a sixteenth of it at a time; from 1 to 3600. A longer period costs less CPU and leaves a change damage missed unsent for longer; it is not the whole of what a still desktop costs (see [High CPU use](#high-cpu-use)) |
| `--max-clients CLIENTS` | `3` | How many clients may hold the desktop at once, 1 or more; at that many, a new client evicts the longest-quiet one (see [Listeners, TLS and the loopback rule](#listeners-tls-and-the-loopback-rule)) |
| `--client-timeout SECONDS` | `90` | The longest a session may go without andris receiving any message on any of its channels, a `PONG` included; `0` disables the deadline, and 1 to 59 is refused, as andris pings every 30 seconds and a client has to be left time to answer one (see [Listeners, TLS and the loopback rule](#listeners-tls-and-the-loopback-rule)) |
| `--jpeg-quality QUALITY` | `85` | The JPEG quality, 1 to 100, for areas that look photographic; `0` never sends JPEG (see [What a client gets](#what-a-client-gets)) |
| `--no-audio` | off | Capture no sound, and offer clients no playback channel (see [Audio](#audio)) |
| `--audio-source NAME` | `@DEFAULT_MONITOR@` | The PulseAudio source to capture the desktop's sound from; used by `--platform x11`, and refused with `--no-audio` and with `--platform synthetic` |
| `--no-clipboard` | off | Share no clipboard in either direction, and announce no clipboard capability (see [Clipboard](#clipboard)) |
| `--share-clipboard-secrets` | off | Read and share text a password manager marked as a secret, which andris otherwise leaves on the desktop; used by `--platform x11`, and refused with `--no-clipboard` and with any other platform (see [Clipboard](#clipboard)) |

`andris --help` prints the same list. Logs go to stderr at `info`
level; set `RUST_LOG` (for example `RUST_LOG=andris=debug`) to
change that. At that level andris still says why a session went: the
first of a session's channels to close is logged at `warn` if an
error closed it, or at `info` if the client did, and the session's
last line (`session ends after ...`) names that channel and the
reason in its `closed_first` field. The channels that close after it
are logged only at `debug`, since the first is usually their cause.
When another client takes a session over, that line's `replaced_by`
field says so instead, and no channel is named.

SIGINT (Ctrl-C) and SIGTERM (what systemd and `kill` send) each shut
andris down cleanly. It closes the client's connections, releases any
key or mouse button the client still held, and waits up to five
seconds for the desktop to take those releases before it exits with
status 0, so nothing is left held down on the desktop.

Andris attaches to a desktop; it does not own one. If the X server it
exports goes away (the session logs out, or the server exits or is
killed), andris logs an error saying why, closes the client's
connections within a second, and exits with status 1. There is no
desktop left to release held keys into. It does not wait for a new X
server; whatever started andris must start it again once there is one.

Options are checked together before anything starts, and each error
names the option at fault and how to fix it. The three TLS options go
together: give all or none.

So andris exits with one of three statuses:

| Status | Meaning |
|--------|---------|
| 0 | Stopped by SIGINT or SIGTERM |
| 1 | The desktop went away, or another failure after the options were accepted, such as an X server that cannot be reached or a listener that cannot bind |
| 2 | The options were refused (a bad combination, a ticket file that is unreadable, not private, empty or too long, or a TLS certificate or key that cannot be loaded), and nothing was started |

Status 2 means a person has to change something before andris can
start; the systemd unit in [xrdp.md](/components/andris/xrdp/) does not restart after
it.

### Pacing a slow link

A client acknowledges the display channel's messages in batches of a
window's worth, and andris stops sending once 41 are unacknowledged,
whatever window it asked for. A count of messages says little about
bytes, though: one frame can be many kilobytes, so on a slow link
those messages can hold a backlog that takes seconds to drain, and
everything the user does waits behind it. So the display channel also
holds a byte budget of 256 KiB: before each frame, andris waits until
the bytes it has sent that the client has not yet acknowledged, plus
what the last frame cost, fit within it. A frame larger than the whole
budget is still sent; the budget delays the frame after it. Every wait
for room is counted in the summary lines' `budget waits` (see
[Metrics](#the-session-summary)). None of this is configurable.

The budget is also why the display channel asks for an
acknowledgement window of 4 messages where the cursor channel asks for
20, and so why andris asks for a *smaller* window on a slow link where
spice-server asks for a *larger* one. The two solve opposite problems.
spice-server grows its window to cut down on acknowledgement traffic.
Andris shrinks its window because how often the client reports is what
bounds the backlog it can accumulate: the budget can only be checked
against what the client has reported, so frequent reports keep the
figure close to the truth.

## Exporting an X display

```bash
(umask 077; head -c 24 /dev/urandom | base64 > ticket)
DISPLAY=:10 XAUTHORITY=$HOME/.Xauthority \
    target/release/andris --ticket-file ticket
```

Andris must run as a user the X server will accept, which for an
xrdp session is the session's user. The display comes from
`--display`, or failing that `DISPLAY`; with neither, andris refuses
to start. Authorisation uses the usual X mechanisms, so set
`XAUTHORITY` if the session's cookie is not in `~/.Xauthority`. It is
read afresh on each attempt below, so a cookie written while the display
is still absent is the one andris uses; a display that is already
listening and refuses andris's credentials is a display that is there,
though, so that exits rather than waiting for a cookie, and systemd
restarts into it.

A display on this machine (`:10`, `unix:10` or `unix/:10`) that has not
started yet is waited for rather than refused: andris logs one line
saying so, repeats it once a minute, and connects as soon as the display
appears, which is what makes starting andris before the session it
exports harmless (see [xrdp.md](/components/andris/xrdp/)). Nothing is listening on the
SPICE port until the desktop is open. SIGINT or SIGTERM stops andris
with status 0 at any point before then: during the wait between
attempts, and during an attempt itself, which can block for minutes on
a display whose socket exists while its X server answers nothing, or on
a remote `host:N` behind a filter that drops packets, until the kernel's
connect timeout expires. Everything else still refuses to start: a
display that is there and will not have andris, one that fails the
checks below, and a remote `host:N` display that cannot be reached. Run
by hand with a display number that will never appear, andris therefore
waits instead of exiting.

To run andris as a service beside xrdp, see [xrdp.md](/components/andris/xrdp/). To
run it on a display and desktop it has to itself, see
[own-session.md](/components/andris/own-session/).

Before it listens, andris checks the X server and refuses to start,
naming every problem it found, unless:

- the root window's depth is 24 or 32, stored at 32 bits a pixel;
- the image byte order is LSBFirst and the root visual is TrueColor
  with the usual BGRX masks (`0xff0000`, `0x00ff00`, `0x0000ff`);
- the XTEST, XFIXES, XKEYBOARD and DAMAGE extensions are present.

Xvfb at 24 bits meets these, and the end-to-end test runs against
it.

The DAMAGE extension is how andris learns which parts of the desktop
changed, so an X server without it is refused. MIT-SHM is optional.
Andris reads the screen with it when it can: it shares a memfd with
the X server (`ShmAttachFd`, MIT-SHM 1.2), so pixels do not cross the
X socket. It falls back to the slower `GetImage` when the server lacks
MIT-SHM 1.2, when the display is reached over TCP (a file descriptor
cannot cross it), or when the server refuses the shared segment. Which
it uses, and why, is logged at info at startup, as
`capturing the screen with MIT-SHM, through a shared memfd` or
`capturing the screen with GetImage, because ...` followed by the
reason. Use a local display (`:10`, not `host:10`) to get MIT-SHM.
If captures through the shared segment keep failing, as they do if
another client detaches it, andris attaches a fresh one once and then
switches to `GetImage` for good, logging a warning each time.

The server's keyboard layout is read once at startup, so a layout
changed afterwards with `setxkbmap` is not noticed until andris
restarts.

An X server that stops answering andris leaves the client with a
frozen picture and dead input, most often because another X client
holds a server grab. If a capture, a resize or a read of the lock
keys has waited five seconds for the X server, andris logs a warning:
`the X11 capture thread has not answered in 5.0 s; the X server may
be stalled, perhaps by another X client holding a server grab` (or
the input thread, for the lock keys). It keeps waiting, since a grab
can lift by itself, and logs `the X11 capture thread answered after
37.5 s` at info when the answer comes, or another warning if the
thread stops without answering. Key presses and pointer motion
are only queued, so a stall shows there only once the queue fills or
the lock keys are next read.

## The synthetic platform

```bash
target/release/andris --platform synthetic --ticket-file ticket
```

exports a generated test pattern instead of a display: eight colour
bars with an orange square that moves along them. It needs no X
server and records the input it is given rather than injecting it.
It is for trying a client, load testing, and the tests.
`--synthetic-size` sets its size.

## The qemu platform

A build with the `qemu` cargo feature (`cargo build --features qemu`,
or `make release FEATURES=qemu`) can export a qemu guest's screen
instead of an X display, taken from qemu's D-Bus display. The default
build, and the wheel, leave it out. Start qemu with a peer-to-peer
D-Bus display and a QMP socket that andris may use:

```bash
qemu-system-x86_64 ... -vga none -device virtio-vga \
    -display dbus,p2p=on,gl=off -qmp unix:/run/vm1/qmp.sock,server=on,wait=off
target/release/andris --platform qemu --qmp /run/vm1/qmp.sock --ticket-file ticket
```

Andris passes qemu a socket over QMP (`getfd`, then `add_client` with
protocol `@dbus-display`), registers a display listener on the first
console, and waits up to 10 seconds for qemu's first picture before it
listens for clients. Each QMP command must be read and answered within
10 seconds too. Andris then closes QMP, which gives full control of
qemu, so the QMP socket is free for other tools once andris has
attached; a restarted andris attaches through it again. Andris learns
that qemu has exited when qemu closes the display connection, and then
stops, as it does when an X server goes. qemu's D-Bus display needs its
`ui-dbus` module (Debian's `qemu-system-modules-opengl`).

The guest's screen arrives in one of two ways, chosen by qemu:

- **Shared memory**, for virtio-gpu's 2D resources: qemu shares the
  screen once, then sends only the rectangles the guest flushed.
- **Pixels in each message**, for std-vga and bochs-display, whose
  screen is video memory: qemu polls it every 30 ms and sends each
  band of changed scanlines, at full width.

A shared screen andris refuses, one in a pixel format it cannot read
say, is refused to qemu, which sends pixels in each message from then
on.

Either way andris copies each change into a framebuffer of its own
and captures from that. Each change is logged at debug level
(`RUST_LOG=andris::platform::qemu=debug`) with the wall-clock time it
arrived and how long the copy took, on the clock qemu's trace log
uses.

#### When andris cannot keep up

qemu does not wait for a listener that is not draining its messages.
It queues them, in its own memory and without bound -- at 184 to 262
MiB/s for a page-flipping guest -- so a host can run out of memory
because of a process that is not andris, and that none of andris's own
limits reach.

So andris watches how much of its time the listener spends copying.
When copies fill 98% of the last two seconds for two windows running,
or one copy has been running for a second, it registers a fresh
listener and drops the old connection, which is what makes qemu let go
of what it had queued:

```
WARN  andris is not keeping up with qemu's display updates
      (copies filled 100% of the last 2000ms); re-registering the
      listener so that qemu drops what it has queued for the old one
INFO  re-registered andris's display listener with qemu
```

A full window of copying is not acted on the first time andris sees
it. It says andris is the bottleneck, which is not the same as saying
qemu's queue is growing: a guest producing at exactly the rate andris
drains fills the window with the queue held steady. So the first such
window is reported and nothing else happens, and a second window --
a whole two seconds later, so that the two are weighed over time that
does not overlap -- is what calls for the re-registration:

```
INFO  andris filled a whole window of qemu's display updates (copies
      filled 99% of the last 2000ms); waiting for a second window
      before re-registering the listener, since a guest producing at
      exactly the rate andris drains fills one without qemu's queue
      growing
```

That costs up to one more window of queueing -- about 500 MiB at the
worst rate measured -- and in exchange a guest that only wobbles about
the threshold keeps its frames, paying no stall at all. An INFO line
with no WARN after it is that wobble; while it goes on, the line is
repeated at most once every ten seconds. A copy stuck for a second is
not held back this way: a handler that has not returned is proof
rather than a proportion.

Three things worth knowing if you see the warning:

- **Re-registering stalls the guest briefly.** qemu holds its main loop
  while it hands the new listener the screen, so this is not free. At
  most one re-registration happens every ten seconds, and a guest
  andris simply cannot keep up with therefore pays that cost every ten
  seconds, and says so in the log each time. The alternative is
  unbounded growth in qemu, which is worse.
- **A warning on its own is not a problem to fix.** One re-registration
  after a mode change or a burst of drawing is the watchdog doing its
  job. A log full of them says the host cannot copy this guest's screen
  as fast as the guest produces it, which is a question about the
  guest's display device or the host's load, not about this setting.
- **"A copy has been running" is a different warning.** It is the one
  acted on at once, and also the one a re-registration may not mend. A
  listener stuck inside one copy holds up its replacement too, so the
  fresh listener lands only once that copy ends, or not at all if it
  takes more than ten seconds, and qemu's queue grows meanwhile. On the
  shared-memory path it is worse than queuing: the stuck copy holds the
  screen the fresh listener must be given before it can start, and qemu
  hands that over with its main loop held, so the guest is stopped
  rather than merely queued until the stall ends. It points at
  something holding andris up -- a lock, or a host that keeps
  descheduling it -- rather than at a slow screen. A copy that is still
  stuck after the re-registration is not re-registered for again, since
  the next listener would wait on the same thing, but andris says so
  every ten seconds until it ends:

  ```
  WARN  andris's display listener is still stuck in one copy, after
        12034ms; re-registering again cannot help until it ends
  ```

Input goes back to the console's keyboard and mouse on the same
D-Bus connection:

- **Keys** go as qnums, qemu's numbering of PC scan codes, through a
  table generated from keycodemapdb by `scripts/gen-qemu-qnums.py`. A
  key with no qnum is dropped.
- **The mouse** follows the guest's: absolute if the guest has a
  tablet (`-device usb-tablet`), otherwise relative. Andris reads which
  from qemu at most once a second, and again after qemu refuses a
  motion. For a relative mouse, client mouse mode's positions are sent
  as the distance from the last position, so the guest's own pointer
  acceleration can make its pointer drift from the client's; give the
  guest a tablet.
- **The lock state** is the keyboard's, as qemu reports it.

The cursor is the shape a virtio-gpu guest sets for its hardware
cursor, hidden while qemu says the guest hides it. A guest that draws
its own pointer into the screen, as one on std-vga does, has no
cursor shape, so the client draws its own.

### Limits

- **Only virtio-gpu in 2D mode has been measured.** On it, each
  rectangle the guest flushed reached andris unchanged, a fraction of a
  millisecond later. std-vga and bochs-display work, over the polled
  path above, but each update is copied through the socket at full
  width.
- **A stalled andris grows qemu's memory on some guests.** qemu sends
  updates without waiting for andris, and queues what andris has not
  read. On the shared-memory path with a guest that draws into one
  buffer, the queue holds only rectangles, and stays small. On std-vga,
  where every update carries its pixels, and with a virtio-gpu guest
  that flips between buffers, which makes qemu share the screen again
  and wait for andris to answer, a listener that stops reading grows
  qemu by hundreds of megabytes a second; qemu frees the queue when
  andris drops the listener, which the watchdog
  [above](#when-andris-cannot-keep-up) does when the listener falls
  behind; a listener stuck inside one copy is replaced only once that
  copy ends. A flipping guest also freezes for up to a second while
  qemu waits, after which qemu sends andris whole frames in each
  message for as long as andris stays attached. Treat the qemu platform
  as an experiment, not something to put in front of production
  guests.
- One head (qemu's first console), and no GPU (`gl=on`) scanout.
- No resizing the guest from the client, no clipboard, and no sound.
- `-display dbus` without `p2p=on`, the mode libvirt's
  `<graphics type='dbus'/>` defaults to, is not supported.

## The ticket file

Clients authenticate with a SPICE ticket, which is a password
andris reads from `--ticket-file`. The file must:

- be a regular file owned by the user andris runs as, whose mode
  gives group and other no access, so `chmod 600` it; andris refuses
  a file with any group or other bit set, or owned by anyone else;
- hold 1 to 60 bytes (SPICE's limit), not counting one trailing
  newline, which is stripped.

Make the ticket long and random:

```bash
(umask 077; head -c 24 /dev/urandom | base64 > ticket)
```

writes 32 characters of base64 to a file only you can read. Length
matters because andris only slows wrong guesses, and never locks a
client out: a client whose ticket is wrong waits a second for its
answer, and how many handshakes one address may have in progress is
capped, and falls further as the pool fills (see
[Listeners, TLS and the loopback rule](#listeners-tls-and-the-loopback-rule)). A short ticket can still be guessed, so andris logs a
warning at startup for one under 16 bytes, but accepts it.

The ticket is read once at startup, and is never logged. Each wrong
ticket is logged at `info` with the client's address, for tools such
as fail2ban, at most once every 10 seconds with a count of those
since the last.

A client told that its ticket was refused, with no such line in the
log, gave the right ticket for a channel of a session that had
already ended: one that raced its own reconnect, say, or was replaced
by another client. Andris refuses that the same way as a wrong
ticket, so that a client which has not proved it holds the ticket
learns nothing about which session is current, and logs it at `info`
with the channel and the session's connection id, throttled as the
wrong ticket is. Reconnecting fixes it.

The `--tls-key` file is held to the same rules of ownership and mode.

## Listeners, TLS and the loopback rule

By default andris listens for plain TCP on loopback, at the address
the [options](#options) table gives. Because
SPICE sends the ticket over the connection, andris refuses to start
with a `--listen` address that is not a loopback address (`127.0.0.0/8`
or `::1`) unless a TLS listener is also configured.

The [Prometheus metrics](#prometheus-metrics) endpoint is a listener of
its own: it follows its own loopback rule (`--metrics-allow-remote`
lifts it) and TLS does not apply to it.

To serve beyond the local machine, add a TLS listener:

```bash
target/release/andris --ticket-file ticket \
    --listen 127.0.0.1:5900 \
    --tls-listen 0.0.0.0:5901 --tls-cert cert.pem --tls-key key.pem
```

`--tls-cert` must be an *end-entity* certificate, leaf first, with the
addresses clients reach andris by among its subject alternative names.
A certificate authority's own certificate will not do, even though
`openssl req -x509` makes one by default and the result serves
spice-gtk clients perfectly well: ryll, which verifies with rustls,
refuses it with
`invalid peer certificate: Other(OtherError(CaUsedAsEndEntity))`. Make
a certificate authority, keep its certificate for clients to trust,
and sign a server certificate with `CA:FALSE`,
`extendedKeyUsage=serverAuth` and those names, as spice-server's own
instructions do.

With TLS configured, the plain listener stops serving sessions: it
answers every link with "need secured", which sends a SPICE client
to the TLS listener. With TLS configured, `--listen` may be any
address. Clients are not asked for certificates.

The redirect names no port, so the client has to have been told the
TLS one already: it is the port the client would have used had it
started with TLS. A client configured with only the plain port gives
up there instead -- spice-gtk logs
`Missing port value, not attempting TLS connection` and disconnects
before it authenticates. A `.vv` file therefore needs `tls-port`,
with or without `port`, and a client with one port field wants the
TLS port in it.

Unauthenticated connections are limited, so that a few peers cannot
occupy every handshake slot. **The limits do not make andris proof
against a distributed flood:** they raise the number of source
addresses needed to hold every slot from two to about thirty, and an
attacker with that many can still keep other clients out by
connecting and sending nothing. Expose andris only where you would
accept that.

The limits themselves:

- at most 64 connections may be in their handshake at once on the
  listeners that serve SPICE;
- with TLS configured, the plain listener's redirects have their own
  limit of 16, so a flood of the plain port cannot starve the TLS one;
- at most 4 connections from one address may be in their handshake at
  once, on any listener, and fewer as the pool fills: the allowance
  falls with the free permits, reaching one when the pool is nearly
  full. Four while the pool is quiet lets a client link its main
  channel and then its display, cursor and inputs channels in
  parallel, as spice-gtk does. An IPv6 address counts by its /64, so
  one host with a routed /64 counts once;
- at most 2 RSA keys for ticket encryption are generated at once. A
  key takes about 20 ms, so a full handshake pool waits behind about
  32 of them: of the order of a second, inside the 10 second limit on
  that step. The limit stays at 2 as the pool grows, because what it
  bounds is how much of the desktop's CPU a flood can take at once.

A fixed cap per address would bound one address and nothing else,
since an attacker chooses how many addresses to use. Letting the
allowance fall as the pool fills makes the last permits cost one
address each, which is where the thirty above comes from.

A client whose main channel links and whose display, cursor or inputs
channel is then refused does not come up without that channel: ryll
fails the whole connection if any channel it planned cannot link, so
the session ends with an error instead of running with no pointer or
no keyboard. The connection is closed before any byte of its link
reply, so the client has nothing from andris to report as the reason;
andris's own log carries it.

Connections past a limit are closed immediately, and the refusals
are logged at most every 10 seconds. The first step of a handshake,
which a peer can stall without having proved anything, has a 3
second limit: on the TLS listener the TLS handshake and then the
SPICE link message each get 3 seconds, and on the plain listener the
link message does. Every later step has a 10 second limit.

Andris serves up to `--max-clients` clients at once, three by
default. When that many already hold the desktop, a client that
authenticates evicts the one that has been quiet longest, meaning
longest since andris last received any message on any of its
channels, a `PONG` included. Linking a channel counts as well, so a
client still opening its channels is never the quiet one. With a
limit of 1 each new client replaces the one before it. The evicted
client is told why on its main channel: first a `NOTIFY` (severity
warn, visibility high) whose text gives the IP address that took the
session over, then `DISCONNECTING` with reason `SPICE_LINK_ERR_OK`.
spice-server never sends `DISCONNECTING`, so a client can read it as
"andris ended this session on purpose; do not reconnect by
yourself". Otherwise an auto-reconnecting client takes the desktop
straight back from the client that has just taken it, and the two
fight over it.

From the moment of the eviction, the old client's input no longer
reaches the desktop. Its other channels close as soon as the two
messages are written, so the client hears why before it sees any
channel go. Its main channel closes once the client closes it, or 2
seconds after the replacement if it does not. A session that ends
for any other reason, such as andris shutting down, closes without
either message, so a client still reconnects after a restart. The
same goes for a session that goes quiet. Andris ends a session it
has heard nothing from for `--client-timeout` seconds, measured as
above so that a `PONG` counts: 90 seconds by default, which is three
ping intervals, and `0` disables the deadline. Nothing shorter than
two ping intervals is accepted, because a client is only asked
anything once an interval: at one, the deadline would fall as the
next `PING` was written and no answer to it could arrive in time, so
every idle session would end however healthy it was. The client is
sent nothing and its socket simply closes, because the farewell
exists to stop a client reconnecting, and one that went quiet
because its machine slept must be free to reconnect when it wakes.
The session's slot is free as soon as it ends, and its `session
ends` line says how long it had been quiet. The deadline counts
messages received, so it does not reclaim a connection that keeps
answering pings with nobody behind it; ryll currently opens two
connections per reconnect attempt, and a leaked one may answer pings
and keep its slot
([ryll#810](https://github.com/shakenfist/ryll/issues/810)). The log
line for a replacement gives both clients' addresses and ports, and
the old session's `session ends` line says which address replaced
it.

Input from several clients interleaves in the desktop's queue in the
order it arrives, as it already does between RDP and SPICE (see
[xrdp.md](/components/andris/xrdp/)).

A session has at most one channel of each type: a new link of a type
the session already has replaces, and closes, the old channel.

## What a client gets

A connection opens five channels, and ryll opens all five:

| Channel | What andris sends or does |
|---------|---------------------------|
| main | Opens the session, lists the other channels, applies the client's mouse mode request, pings every 30 seconds, and plays the guest agent (below), which carries the clipboard and desktop resizing |
| display | The desktop as images (below) |
| inputs | Applies the client's keys and pointer events to the desktop, and reports the desktop's lock-key state |
| cursor | The pointer's shape as it changes, as an alpha cursor |
| playback | The desktop's sound, as Opus or raw PCM (see [Audio](#audio)); absent with `--no-audio` |

**Display.** Andris sends the first frame whole. After that it
captures only the parts of the desktop the platform reports as
damaged, compares them, in tiles of 64x64 pixels, with what it last
sent, and sends only the tiles whose pixels changed, merged into at
most 32 rectangles a frame and followed by a `MARK`, which ryll counts
as a frame. A rectangle whose pixels come to more than 4 MiB is split
by rows, so that one draw never exceeds what kerbside will carry. A desktop that does not change captures and sends no
frames. Frames start at most once every `--frame-interval-ms`, and
only when there is damage to send, so the option bounds the frame rate
and the work a busy desktop costs; it does nothing for a still one.
Each rectangle is a JPEG
when its content looks photographic and JPEG is allowed (below), an
LZ4-compressed image when the client can decode LZ4 and the result is
smaller, and an uncompressed bitmap otherwise; a client that asks for
no compression gets bitmaps. A rectangle holding both kinds of content
is cut along its tiles first, so that one draw never sends text as
part of a photograph.
If the desktop changes size, the display surface is recreated at the
new size. A slow client is not flooded: while too much is
unacknowledged, no frame starts, and changes merge until the client
catches up, when one frame brings it up to date. A capture that fails,
as one can while the desktop is being resized, is retried and logged
as a warning; the display channel closes after ten failed captures in a row,
frame or scrub, or at once if the connection to the X display has gone.

**The scrub.** The X server does not report every change, so andris
also re-reads the whole desktop at least once every `--scrub-period`,
one slice of whole tile rows every sixteenth of it: four seconds and
250 ms at the default. It compares each slice with
what it last sent, and any tile that differs is sent in the next frame as if it had
been reported. A change damage missed therefore reaches the client
within about one period. The scrub runs even on a still desktop,
where it sends nothing but still costs a slice's capture and
comparison each tick, which is what a longer period buys back (see
[High CPU use](#high-cpu-use)). It
pauses while the client is behind (the ack window is full) and for a
moment after a failed capture.

**JPEG.** Andris sends JPEG, at `--jpeg-quality`,
only when the client leaves the choice of compression to the server:
it has sent no compression preference, or has asked for `auto-glz` (ryll's default) or
`auto-lz`. A client that asks for a particular compression (`lz4`,
say) gets lossless images only, and one that asks for `OFF` gets bitmaps, and `--jpeg-quality 0` turns JPEG off
for every client. Whether content looks photographic is decided one
64x64 tile at a time: a tile goes as JPEG when LZ4 would save less
than half of its bytes. Text and user interface compress far better
than that, so they are never sent as JPEG; photographs are. Smooth
gradients compress well enough with LZ4 that they stay lossless.

Tiles that agree are merged back into rectangles, and a rectangle is
sent as JPEG only if it then covers at least 4096 pixels, its shortest
side is at least 16 pixels, and the JPEG is at most half the size of
what would otherwise be sent. The size tests are the draw's question,
not the tile's: a tile the desktop's edge clips is too small for a
JPEG of its own, but it is not cut out of the photograph it belongs
to. A rectangle whose two kinds of content interleave tile by tile,
which would take more than eight draws to separate, is sent losslessly
instead -- exact pixels for more bytes, rather than a message for
every run of tiles, and rather than a JPEG over content that is not a
photograph. Eight is what the shape this is for needs: a
photograph with changed content around it separates into the
photograph, a band above it, a strip either side and a band below,
and a caption inside that ring adds one or two more. The budget stays
small because the pacing above counts messages rather than bytes, so
cutting a rectangle up spends the thing a slow client is short of.

A JPEG is approximate, so the tiles it drew are sent again
losslessly once they have gone half a second without changing. That
refresh is a frame of its own, followed by a `MARK`, and waits for the
frame rate cap and for a slow client like any frame. A still screen
therefore always ends up exact, while an area that keeps changing,
such as a video, stays JPEG for as long as it changes, unless the
client can take it as a [video stream](#video-streams).

That is why the cut above matters, rather than being a nicety: fresh
damage to a tile postpones its refresh, so a caption or a window
border beside a playing video is re-damaged on every frame of it and
its refresh never comes while the video plays. Text next to moving
content is kept out of the JPEG in the first place instead of being
mended afterwards.

**Keys.** Keys are typed by position, not by character. The client's
scancodes become evdev key codes, and those become whichever
keycodes this X server uses for the same keys, so they work whatever
keycodes the server was configured with.

**Mouse modes.** The session starts in client mouse mode: the client
sends absolute positions and draws the pointer itself. A client may
ask for server mode, in which it sends relative motion. Andris applies
absolute positions only in client mode and relative motion only in
server mode.

Server mode moves the desktop's pointer, but andris does not yet tell
the client where that pointer is: it sends no `CURSOR_MOVE`, and every
cursor shape carries position (0, 0). A client in server mode that
draws the pointer from the server's reports, as spice-gtk does, draws
it in the wrong place. Use client mode, which ryll uses.

**The agent.** A SPICE server usually relays the main channel's agent
messages to a helper program running in the guest. Andris runs inside
the desktop it exports, so it plays that agent itself: the agent is
connected from the moment the main channel opens, and stays connected
until the channel closes. There is nothing to install or start in the
desktop. The agent carries the clipboard and desktop resizing, and is
what makes a client's "share clipboard" and "resize guest to window"
options work. A client must reassemble agent messages that span several
chunks, which ryll does only from a revision with agent reassembly, so
use ryll 0.3.0 or newer, as described in
[Connecting with ryll](#connecting-with-ryll).

**Copy and paste.** The desktop's `CLIPBOARD` selection and the
client's clipboard are shared in both directions, as UTF-8 text. When
the client copies, andris fetches the text at once and puts it on the
desktop's clipboard; when text is copied on the desktop, andris offers
it to the client, and sends it when the client asks. Text over 16 MiB
is dropped, with a warning in the log, and the clipboard keeps what it
held. Only text on `CLIPBOARD` crosses: the `PRIMARY` selection (select
to copy, middle-click to paste) and images are not carried, and a
client's request for anything else is answered with an empty clipboard.
Text identical to the text that last crossed, in either direction, is
not sent again; this stops two clipboard bridges on one machine
passing a copy back and forth for ever (see
[xrdp.md](/components/andris/xrdp/#clipboard-with-rdp-and-spice-together)). If the
desktop's clipboard owner does not answer a request for its text within
10 seconds, andris gives up on that fetch and offers the client
nothing.

**More than one client.** With more than one client connected, four
rules apply. The desktop's text is offered to every client. A client's
text goes to the desktop, and the last client to set it wins. A
client's text is also offered to every *other* client, so a copy on one
machine pastes on another; andris hands it to them itself, because the
desktop cannot report back text andris put there. And text does not
come back to the client that sent it. Text identical to what last
crossed is not sent again, in any of those directions, which is what
breaks the loop a shared clipboard would otherwise make.

Two limits are worth knowing. A client that connects after another has
copied is not offered that text. It is on the desktop's clipboard, so
pasting on the desktop still works, and the next copy anywhere reaches
it.

And the comparison that breaks the loop is against the *last* text that
crossed, one text per client, not against every text that has crossed.
With three or more clients and copies interleaved with the desktop's,
a slow echo can arrive after newer text has crossed, no longer be
recognised, and cross again -- so a text can come round once more
rather than never. It is a flap and not an endless loop: it needs an
echo that outlived a newer copy, and each pass needs another. Keeping
one text per client is deliberate -- the alternative is holding a
record of every text that has crossed for the life of the session,
which is the opposite of what the rest of this section is for.

**What the clipboard shares.** Because andris offers each copy as it
is made, and ryll fetches what it is offered at once, every text copied
on the desktop reaches the connected SPICE client whether or not anyone
pastes it there. Connect only clients you would trust with the
session's clipboard. Andris offers nothing to a client that does not
announce clipboard sharing.

**When an offer is withdrawn.** A program on the desktop that clears
the clipboard -- a password manager on its timer, say -- withdraws the
offer standing on every client, though a client that already fetched
the text has it. Text that came from *another client* is not withdrawn
that way: andris put that text on the desktop itself, and is not told
about text it set, so "the desktop's clipboard is empty" is what taking
the selection looks like from here rather than news that the text has
gone. The consequence is worth stating plainly: once a client's text
has crossed to the others, nothing retracts it from them -- not a
desktop clipboard clear, not another program taking `CLIPBOARD` --
until some other text is offered in its place, which the next copy
anywhere does. Copy something harmless after a password if that
matters.

**When andris reads the desktop's clipboard.** Only while a client is
asking for it. The clipboard is read once a client has presented its
ticket, linked its main channel and announced that it takes clipboard
grabs; before that andris watches who owns the desktop's `CLIPBOARD` but
converts nothing, so no text it holds is in andris's memory or
fingerprinted in its log. The first client to announce starts the
reading, and that first read is of whatever is on the clipboard then --
so text copied before anyone connected does reach the first client that
does.

Each client sharing the clipboard holds its own share of the reading, and
the share goes with the session: the client disconnecting, being replaced
and timing out end it alike. While any client holds one, every copy made
on the desktop is read. When the last one goes, andris stops converting
and drops the text it read, so "not read with no client connected" holds
after the last client of a run leaves as well as before the first one
arrives -- there is nothing to restart andris for. The next client to
announce starts the reading afresh and is read whatever the clipboard
holds then, as the first client of the run was.

Two things are deliberately not undone when the last client leaves. Text
a client put on the desktop's clipboard with a copy stays there, because
it was sent to the desktop to be pasted and the operator has every
reason to expect it; what this governs is what andris reads, not what the
desktop holds. And andris goes on watching who owns `CLIPBOARD`, because
that is how it serves the text it has been given; watching is not
reading, and converts nothing.

**Text a password manager marked as a secret.** Several X password
managers -- KeePassXC among them -- offer an `x-kde-passwordManagerHint`
target beside the text, which is how they tell a clipboard manager not
to keep or pass the text on. Andris honours it: an owner that offers
that target is not asked for its text at all, and the client is offered
nothing, with one `info` line in the log saying so. The hint lives in
the owner's target list, so a password manager that does not answer
`TARGETS` cannot be honoured, and its text is read like any other.

`--share-clipboard-secrets` turns that off, and hinted text is read and
offered like any other text. Use it where pasting a password copied in
the session onto the client's own machine matters more than keeping it
off that machine; it is refused together with `--no-clipboard`, which
shares nothing either way.

`--no-clipboard` shares none, in either direction, and andris does
not read the desktop's clipboard at all: under `--platform x11` it
does not even watch `CLIPBOARD`, and its clipboard connection, window
and threads are never started, so neither its memory nor its log ever
holds a fingerprint of the text. Andris then
announces no clipboard capability, so a client's "share clipboard"
has nothing to act on rather than appearing to work while the text
goes nowhere, and a clipboard message from a client that sends one
anyway is ignored. Use it where the desktop is a real session whose
clipboard is not the client's business; sharing is on by default,
which is what every client expects.

Debug logs carry a fingerprint of clipboard text, never the text, so
that one text can be followed from the desktop to the client. The
fingerprint is computed under a key andris picks at start-up, so it
means nothing outside the run that produced it and a short text
cannot be recovered from a log by trying candidates.

**Resizing.** When the client asks for a desktop size, as ryll does
when its window is resized, andris changes the X server's size through
RandR, and the display surface follows (see Display above). A size
outside what the X server allows is clamped to its range: the client
is told the size it actually got, or, if the desktop already has the
clamped size, that the request was refused. The resize needs an X
server whose RandR allows a client to change the screen size. Xvfb
does, up to the size it started with. xorgxrdp does not (see
[xrdp.md](/components/andris/xrdp/#resizing)). Where it is refused, the client gets an
error reply, the desktop keeps its size, and andris logs one warning
for the connection, not one for each request. A resize that fails part
way is undone. Where undoing it also fails, andris logs a warning for
each step it could not put back, and the refusal's log line says the
desktop may be left part way rather than that it kept its size. The
client gets the same error reply either way. RandR is optional:
without it, or without RandR 1.2, andris still serves the desktop and
refuses every resize in the same way.

While more than one client holds the desktop its size is fixed, so
that two windows of different sizes do not fight over it. A client
that asks for a different size is refused with the same error reply,
and is told why on its main channel with a notification. Only that
client is told, not the other one, and it is told once per spell of
being refused rather than once per request: the next resize that is
applied ends the spell, so a refusal after that is notified again. A
client that asks for the size the desktop already has is not refused,
however many clients are connected, which is what a client re-sending
its configuration on a window event is doing. When the other client
leaves, the desktop keeps the size it had until the remaining client
asks again, which it does on its next window event or when it
reconnects. A refused resize counts against the allowance below, so a
client that keeps asking runs into the same limit as one whose
resizes are being applied.

How often a client may resize is limited, because each resize
reconfigures the operator's real screen and makes andris re-encode
the whole desktop: three may be asked for at once, and one more
becomes available every two seconds. A resize past that is refused
before the X server is asked, so the screen is left alone; the client
gets the same error reply as any other refusal, and one warning is
logged for the connection. The allowance belongs to the main channel's
connection, so a client that relinks its main channel starts with a
fresh three; a relink costs a full handshake, which is slower than the
resizes it buys. A client that sends a configuration more
than once as its window settles is unaffected. One that streams them
while a window is dragged will have some refused, and the last size it
was refused is applied once the allowance refills, so the desktop ends
at the size the window settled on rather than at whichever intermediate
size the last allowance bought. Only that one size waits, replaced by
each later refusal, and a resize that is applied in the meantime
discards it. The client is not told when it is applied: its request was
answered with an error at the time, and the new size reaches it as any
other resize does.

### Video streams

An area that keeps changing like a video can go to the client as an
H.264 stream rather than as a JPEG for every frame. Andris starts one
when the platform has reported changes to a region of the desktop at
least 20 times within two seconds, with no gap over 200 ms between
them, and at least a fifth of those changes went out as JPEG, so it
looks photographic.
What counts is how often the desktop changed, not how many frames
andris managed to send. A display channel too slow to send every change
can still start a stream, and a link that carries only four frames a
second no longer hides a video playing at thirty.
Whether a region looks photographic is still decided by what the
encoder actually sent: a tile that has never been sent counts as not
photographic until it has been, so a stream starts only once the
region has gone out as JPEG at least once. A repaint of the same
pixels does not count as a change under qemu, which compares the
pixels it receives with what the screen already shows, but does under
X11, which is told only that a region was damaged and cannot tell a
repaint from a real change; an application on X11 that keeps
repainting unchanged pixels over an area last sent as JPEG can
therefore start a stream.
The region must be at least 128 pixels each way, and at most 3840 by
2160, either way round, which is the most the encoder takes; a larger
one stays on JPEG draws whole, rather than being streamed in part.
A stream is made of whole 64-pixel tiles with even sides, so where a
video reaches an edge of the desktop whose size is odd, the last few
pixels along that edge go as draws.
Text, a scrolling terminal or a progress bar changes as often but
compresses well, goes as LZ4, and never streams; neither does anything
when JPEG is off (see above), since a client that asked for exact
pixels gets them.
There is at most one stream on a connection, the largest such region.

Inside the stream's rectangle, each frame that changes any of it goes
out as one stream frame of the whole rectangle, in place of draws.
Everything else on the desktop is drawn as usual. A stream ends after
a second without a change in its rectangle, or when the changing area
grows to more than twice its size (a video window enlarged or moved),
and detection then starts afresh. A resize of the desktop ends it too.
When it ends, the stream's area is sent again losslessly at once, so
that text near a paused video, or the paused picture, is exact in
about a second.

A client gets streams only if it advertises both the `MULTI_CODEC` and
`CODEC_H264` display capabilities; andris encodes only H.264, so the
client's codec preference order changes nothing. Any other client gets
JPEG draws, as above. Ryll advertises H.264 after MJPEG, and
`--no-h264` turns that off; a ryll older than that change
([ryll#552](https://github.com/shakenfist/ryll/pull/552)) gets JPEG
draws. A client that reports it cannot decode a stream, or an encoder
failure, ends the stream and stops any more on that connection, with
one warning.

Andris tunes the encoder for video and gives it a bitrate budget for
the stream's size and frame rate. It asks the client for a report
every five frames, and lowers the budget quickly when the client says
frames are late or arriving with little time to spare, or when the ack
window is full (a server drop) twice in a second. It raises it by a
tenth after two seconds of clean reports, never above its starting
budget or below 256 kbit/s. It also keeps the encoder's frame-rate
budget near the rate it really sends at, since a stream sends frames
only when its area changes. When the encoder skips a frame to hold the
budget, nothing is sent for it. A client without the `STREAM_REPORT`
display capability still gets streams, but is never asked for reports,
so only server drops lower its budget, and nothing raises it.

Each frame is timestamped 80 ms after it was captured, which is the
latency budget: a client counts a frame late only when sending it took
longer. A client that presents frames at their timestamp, such as
spice-gtk and remote-viewer, therefore shows a stream up to 80 ms
behind the desktop. Ryll paints frames as they arrive and pays
nothing.

Andris logs at info when a stream starts, with its rectangle and the
bitrate it aims for, and when it ends, with why:

```
starting a video stream session=1 stream=0 rect=320x256+64+64 target_kbps=1000
ending a video stream session=1 stream=0 why=it has been still
```

The reasons are `it has been still`, `a changing area has outgrown it`,
`the client cannot decode it` and `encoding failed`, with the error.
At debug, the display channel also logs each client report and each
bitrate change. The [metrics](#the-session-summary) line counts streams.

**Patents.** The H.264 encoder is Cisco's openh264, whose code is
BSD-2-Clause. Andris builds it from source, as ryll does, and a build
from source carries none of Cisco's patent licence, which covers only
Cisco's own binary downloaded onto the user's machine. The wheels on
PyPI carry the encoder compiled from source, so the same holds for
them. This is a statement of the position, not legal advice; if H.264
patents matter to you, check them for your use.

**Input reaches a locked screen.** Andris never consults the
screensaver or the lock state: XTEST input from a client that has
presented the ticket wakes a blanked screen, and reaches the grab a
screen locker holds. That is what every remote-desktop server does,
and it is the ticket, not the lock screen, that decides who may type
on the desktop. Treat the ticket as granting unattended access.

### Not supported

- Clipboard images and the `PRIMARY` selection, and any resize the X
  server refuses.
- Video streams for clients without H.264, and more than one stream
  at a time.
- The desktop's volume and mute (see [Audio](#audio)), the client's
  volume, and a microphone.

### Known client gaps

Two quirks of ryll shape what andris sends:

- Ryll waits for a ping after the main channel's `INIT` before it asks
  for the channel list, so andris sends one straight after `INIT`
  ([ryll#502](https://github.com/shakenfist/ryll/issues/502)).
- Ryll stops reading the channel list at the inputs channel, so andris
  lists inputs last
  ([ryll#509](https://github.com/shakenfist/ryll/issues/509)); any
  channel listed after it would never be opened.

Ryll's protocol crate also does not yet name the inputs channel's
`KEY_SCANCODE` capability, so andris defines the constant itself
([ryll#503](https://github.com/shakenfist/ryll/issues/503)).

## Audio

Andris sends the desktop's sound to the client on the playback
channel. A client that links the channel hears whatever the desktop
plays.

**What is captured.** Andris records the monitor of the session's
default sink, which carries whatever that sink plays, over the
PulseAudio protocol. PipeWire's `pipewire-pulse` serves the same
protocol, so one code path covers PulseAudio and PipeWire, and an
xrdp sink module loaded into either (see
[xrdp.md](/components/andris/xrdp/#sound)). `--audio-source NAME` names another
PulseAudio source instead, such as `xrdp-sink.monitor`; list them with
`pactl list short sources`. `--no-audio` captures nothing and leaves
the playback channel out of the channel list, and a client that asks
for it anyway is refused.

Andris resolves the default sink when the playback channel links. If
the default sink changes during a session, andris keeps the monitor
it opened until the client's playback channel reconnects.

Capture runs only while a client's playback channel is open. With
nobody listening, andris does not hold the sound server or keep a sink
awake.

**Codecs.** Sound is 48 kHz stereo in frames of 10 ms. A client that
advertises the Opus capability gets Opus at 96 kbit/s. Any other
client gets raw 16-bit PCM. Andris chooses once, when the channel
links.

**Silence.** A monitor delivers digital silence when nothing plays.
Andris sends `STOP` after one second in which every sample is within
8 of zero, and `START`, then that frame, as soon as sound returns. An
idle desktop costs the client nothing, and a client such as
spice-gtk gets a real stop. A paused or muted source is silence, so it
stops the stream too.

**Latency and sync.** Andris stamps audio and video with one clock,
the session's elapsed time. Video is stamped 80 ms ahead. spice-gtk
(`remote-viewer`) sets its clock from the audio it plays, and so
delays video to match it. Ryll plays audio and shows video as each
arrives, with no sync between them
([ryll#575](https://github.com/shakenfist/ryll/issues/575)), and does
not bound how far its playback ring can drift
([ryll#576](https://github.com/shakenfist/ryll/issues/576)). Andris
paces nothing itself: it sends each frame as the sound server delivers
it.

**A slow client loses sound rather than gaining latency.** Capture
hands frames to the channel through a queue of eight, 80 ms. When the
queue is full andris drops the oldest frame and counts it. The
playback socket also limits how much unsent data it holds, so a
stalled client does not make the kernel buffer seconds of sound that
would play late. The client's own receive buffer is out of andris's
reach.

**Muting the local speakers.** What it does to the remote stream
depends on the sink the monitor belongs to.

- A null sink, or any sink that applies volume in software: the
  monitor follows the sink's volume and mute. Muting it, or turning it
  to half, silences or halves the remote stream.
- The xrdp sink: the monitor ignores both. The remote stream plays at
  full volume however the sink is set.
- A real sound card under PipeWire: muting it silences the remote
  stream, as the null sink does. This was seen on an HDA card;
  whether its volume reaches the stream was not checked, and other
  cards may differ.

**Volume and mute are not forwarded.** Andris advertises the volume
capability but sends neither `VOLUME` nor `MUTE`, and does not apply
the client's volume to the desktop. The client plays at its own
volume.

**Without libpulse.** Andris loads libpulse, `libpulse-simple.so.0`,
when it starts with `--platform x11` and sound enabled. If it is not
installed, andris logs one warning, `cannot load libpulse, so andris
serves without sound`, naming the package to install (`libpulse0` on
Debian and Ubuntu, `pulseaudio-libs` on Fedora and RHEL), and carries
on as with `--no-audio`: clients are offered no playback channel. It
does not try again until it restarts.

**Without a sound server.** If libpulse is there but andris cannot
reach a sound server, or the source is gone, it logs one warning each
time a client links the channel and carries on: the playback channel
stays linked and silent, every other channel works, and capture is
tried again each time a client links the channel. Where PulseAudio is
installed and none is running, libpulse may start a daemon of its
own. Set `PULSE_SERVER` to name a server, or use `--no-audio`, if that
is not wanted.

**Feedback.** A SPICE client running on the desktop andris captures
plays the sound back into the sink andris records, which sends it to
the client again, and so on without end. Run the client elsewhere, or
give it no sound server of its own. `make e2e` points ryll at an
unreachable `PULSE_SERVER` for this reason.

The [metrics](#the-session-summary) line counts audio frames, their bitrate, how
long Opus took to encode them, how many were dropped, and how many
times the stream started and stopped.

## Metrics

Andris reports what it is doing two ways: a line in the log while a
client is being served, and, if it is asked for one, a Prometheus
endpoint. They do not carry the same figures -- the summary is what a
person reads in a journal, and the endpoint is what a dashboard reads
over time -- so where a figure appears is noted below.

### The session summary

While a client is receiving frames, andris logs one line at info every
10 seconds, and one more when the session ends, for the whole session.
Nothing is logged for an interval in which no frame, refresh, stream
frame or audio frame was sent, so an idle desktop is silent. A line reads:

```
metrics: 12.4 fps (1 refreshes), draws lz4=118 bitmap=0 jpeg=6, display 842 kbit/s, capture 1.8 ms (220 ms in all), encode 3.2 ms (390 ms in all), ack lag 4.1 ms, ping 0.6 ms, scrub tiles 0, changed 31.5% of captured, streams created=0 destroyed=0, stream frames 0 at 0 kbit/s, stream encode - ms (- ms in all), server drops 0, window waits 0 for 0 ms, budget waits 2 for 1900 ms, stream target -, audio frames 0 at 0 kbit/s, opus encode - ms, audio drops 0, audio starts=0 stops=0, process cpu 6.3% of a core, rss 412 MB, clients 1
```

- `fps` is frames per second over the interval, and `refreshes` how
  many of them were lossless resends of JPEG areas.
- `draws` counts the draws sent, by encoding. A rectangle holding both
  a photograph and content that is not one is cut along its tiles, so
  it counts once for each draw the cut takes.
- `display` is the display channel's output.
- `capture` and `encode` are mean milliseconds per desktop capture and
  per comparing-and-encoding pass, and in brackets the milliseconds all
  of them took together over the interval. The total is what to weigh
  against the interval's own length, and against the same figure from
  another session, when asking what the display path costs.
- `ack lag` is the mean time from sending the message that completes
  an acknowledgement window to the client's `ACK`; it rises when the
  client or the network falls behind.
- `ping` is the latest round trip to the client.
- `scrub tiles` is how many tiles the periodic re-read found changed
  that the X server's damage reports had not; a steadily nonzero
  figure means damage is being missed.
- `changed` is the share of captured pixels that had actually
  changed; a low figure means damage reports are coarser than the
  real changes.
- `streams created` and `destroyed` count [video streams](#video-streams)
  started and ended in the interval. `stream frames` is how many
  stream frames were sent, and `at` what `kbit/s`; they are not draws,
  nor counted in `fps`.
- `stream encode` is the mean milliseconds to capture and encode a
  stream frame, and in brackets the milliseconds all of them took
  together. Where an area is streaming, this rather than `encode` is
  where its cost appears: a streamed area sends no draws.
- `server drops` is how many stream frames were skipped because the
  client had too much unacknowledged.
- `window waits` is how many times andris had to wait for the client's
  `ACK` to open an acknowledgement window, and `for` how many
  milliseconds in all. Every wait counts: one that held up a frame or a
  refresh before it started, one taken part way through a frame between
  its draws, and the cursor channel's window as well as the display
  channel's. Unlike `server drops`, it counts without a video stream, so
  it shows a client or link that cannot keep up with the desktop. The
  total is summed over the session's channels, which can wait at the
  same time, so it is not bounded by the 10 second interval: compare it
  with the interval for a rough share of the time, and read a total over
  the interval as two channels waiting at once rather than as an error.
- `budget waits` is how many times the display channel held a frame back
  because the byte budget had no room for one of the last frame's size,
  and `for` how many milliseconds in all. It is the byte gate's cost
  where `window waits` is the message ceiling's, so the two say which of
  them paces a link. One episode is one hold, charged to the moment the
  budget made room, so an interval's total can exceed the interval only
  because a hold straddles two of them.
- `stream target` is the live stream's target bitrate, or `-` with
  none. Many creations and destructions in one interval mean streams
  are flapping.
- `audio frames` is how many 10 ms frames the playback channel sent,
  and `at` what `kbit/s`.
- `opus encode` is the mean milliseconds to encode a frame; it stays
  `-` for a client that gets raw PCM.
- `audio drops` is how many frames capture dropped because the client
  fell behind.
- `audio starts` and `stops` count the `START` and `STOP` messages
  sent; the silence rule makes them come in pairs.
- `process cpu` is the CPU andris itself used over the interval, as a
  share of one core, so it can pass 100%. On a session's last line it
  is what the process used while that session lasted, rather than
  since andris started. It is read from `/proc` in 10 ms ticks, so
  over a 10 s interval it moves in steps of 0.1%. It and `rss`, the
  process's resident memory in megabytes as it is when the line is
  written, are process-wide rather than the session's, and so are
  repeated on every session's line.
- `clients` is how many sessions were live when the line was written.
  On a session's last line that includes the session that is ending.

A `-` means there was nothing to average in the interval.

### Prometheus metrics

With `--metrics-address`, andris serves the Prometheus text exposition
on `/metrics` over plain HTTP, and 404s every other path:

```
andris --ticket-file ~/.config/andris/ticket --metrics-address 127.0.0.1:9187
curl -s http://127.0.0.1:9187/metrics
```

Without the option andris opens no second port at all.

The endpoint is unauthenticated, and what it exposes is worth reading
before binding it anywhere. It names no secret -- no ticket, no
clipboard text, no pixels, not even a session id -- but the counters
say whether anyone is connected, whether the desktop is busy or idle,
and whether video or sound is playing, at whatever resolution the
reader cares to poll at. A reader scraping every few milliseconds gets
an activity trace of the person at the keyboard rather than a
dashboard sample. So:

- Andris refuses an address that is not loopback unless
  `--metrics-allow-remote` says the network it binds is one only a
  scraper can reach. Prefer naming an interface explicitly over
  `0.0.0.0`, which also binds VPN and container interfaces that appear
  later.
- On a host with more than one user account, loopback is not a
  boundary: any local user can read it. Andris's threat model trusts
  whoever holds the ticket, the X cookie or andris's own account, and
  another account on the same machine is none of those.
- A page in a browser on the desktop can reach a loopback port by
  rebinding a hostname it controls, so a loopback bind is not proof
  against a hostile web page either.
- Where a fleet is scraped through `node_exporter` rather than
  per-process, a loopback bind and a relay is the safer arrangement.

The endpoint serves eight connections at once, gives each 30 seconds
to send its request and 60 in all; a ninth is closed rather than
queued, so a client that opens connections and never reads can hold
the desktop's file descriptors only for a minute at a time. Andris
closes each connection after answering, so a scraper reconnects for
every scrape.

Andris is one process per X display -- `andris@10.service` exports
`:10` -- so each instance needs an address of its own. `andris.env` is
read by every instance of the unit, so the address cannot go there on
a host running more than one: put it in a drop-in for that instance
(`systemctl --user edit andris@10`), as
[Running andris alongside xrdp](/components/andris/xrdp/) describes for local changes
to the unit.

Every metric is a process-wide total, counted since andris started and
across every session it has served, and is present from the first
scrape with a value of zero. None is labelled by session: a session id
is random and a desktop sees many, so a label of one would grow the
series set without bound, and the per-session figures are in the
summary above.

With more than one client each session counts its own frames, draws and
bytes, so a rate over `andris_frames_total`, `andris_draws_total` or
`andris_channel_bytes_total` is work sent to clients, not the desktop's
frame rate. Divide by `andris_sessions_live` for a per-client figure.

| Metric | Type | Meaning |
|--------|------|---------|
| `andris_frames_total` | counter | Frames sent for damage the platform reported |
| `andris_refreshes_total` | counter | Lossless refreshes of areas previously sent as JPEG |
| `andris_draws_total{encoding}` | counter | Draws sent, by encoding: `lz4`, `bitmap` or `jpeg` |
| `andris_draw_bytes_total{encoding}` | counter | Bytes of draw bodies sent, by encoding |
| `andris_channel_bytes_total{channel}` | counter | Bytes written to clients, by channel: `main`, `display`, `inputs`, `cursor` or `playback` |
| `andris_streams_created_total` | counter | Video streams started for a photographic area |
| `andris_streams_destroyed_total` | counter | Video streams ended |
| `andris_stream_frames_total` | counter | Video stream frames sent |
| `andris_stream_bytes_total` | counter | Bytes of video stream frames sent |
| `andris_stream_server_drops_total` | counter | Stream frames dropped before being sent |
| `andris_audio_frames_total` | counter | Audio frames sent to clients |
| `andris_audio_drops_total` | counter | Audio frames dropped because the playback channel fell behind |
| `andris_audio_starts_total` | counter | Times the playback stream started after silence |
| `andris_audio_stops_total` | counter | Times the playback stream stopped for silence |
| `andris_sessions_total` | counter | Sessions begun since andris started |
| `andris_sessions_live` | gauge | Sessions holding the desktop right now |
| `andris_process_cpu_seconds_total` | counter | CPU andris has used, user and system. Read from `/proc` in 10 ms ticks, so an idle andris reports no movement at all |
| `andris_process_resident_memory_bytes` | gauge | Andris's resident memory |

The per-encoding and per-channel byte counters are the figures the
session summary leaves out: it gives display and playback bytes as
rates, and six more numbers would not earn their width in a log line.
They are here instead.

Three of the summary's figures are deliberately absent. The timings
(`capture`, `encode`, `ack lag`, `ping`, the waits) are means over a
session, which do not add up across sessions and would want histograms
rather than counters to be worth scraping; `scrub tiles` and `changed`
are diagnostics for one desktop's damage reporting; and
`stream target` is the live stream's aim, which has no meaning once
more than one session can have a stream. Read those in the log.

### High CPU use

On a still desktop -- one client watching, nothing changing, no input
-- a session cost **about three points of one core** over six 120 s
windows at each of two geometries, and about nine tenths of that was
the capture of the desktop's audio rather than the scrub; with
`--no-audio` the same session cost a third of a point. So
`--scrub-period` is not the knob here: stretching it to a minute buys
back about a tenth of the floor, and the audio capture is the rest.
[Performance](/components/andris/performance/#a-still-desktop-and-a-scrolling-one)
has the figures with their conditions. If andris uses more than that,
or a busy desktop does, look at the [metrics](#the-session-summary) line and the
startup log:

- The startup log says how the screen is captured. `GetImage` means
  every pixel crosses the X socket, which costs far more than MIT-SHM;
  the reason it gives (no MIT-SHM 1.2, a TCP display, a refused
  segment) is the thing to fix. A local display is the usual cure.
- `capture` is the time to read the pixels and `encode` the time to
  compare and compress them. A `capture` of many milliseconds with
  `GetImage` is the socket; with MIT-SHM it is the X server being
  slow, such as under software rendering. A large `encode` means a lot
  of pixels are changing, or a lot are being sent as JPEG.
- A high `fps` that sits at the cap (about 30 at the default) is a
  desktop that never stops changing, such as a video that is not
  streaming (see [Video streams](#video-streams)). Raising
  `--frame-interval-ms` lowers the frame rate, and so the CPU use, at
  the price of smoothness; `--jpeg-quality 0` removes JPEG's encode
  cost, and with it any streaming. A video that streams costs the H.264
  encode instead, shown as `stream encode`.
- A steadily nonzero `scrub tiles` means the X server is missing
  damage, so the scrub is doing real work; a `changed` figure that is
  low means damage reports are coarse and most of each capture is
  unchanged.
- No metrics line at all means nothing was sent in the interval -- no
  frame, refresh, stream frame or audio frame -- so no CPU went on
  sending. What is left is the scrub and
  any sound capture, and of the two the sound capture is usually the
  larger: raising `--scrub-period` lowers only the scrub's share, at
  the price of how long a change the X server did not report can go
  unsent.

For what to expect, and what each additional client adds, see
[Performance](/components/andris/performance/).

## Connecting with ryll

Use ryll 0.3.0 or newer. Ryll 0.1.7 and earlier decode LZ4 images
differently from how spice-server and andris send them
(shakenfist/ryll#475): the pointer moves, but the display never
paints, and ryll logs `LZ4 unsupported spice format` for every draw.
Earlier releases also lack the agent reassembly that the clipboard
needs.

Ryll's `--direct` option has no password, so a ticket needs a
virt-viewer `.vv` file. Write one:

```ini
[virt-viewer]
type=spice
host=127.0.0.1
port=5900
password=a-secret
```

and open it:

```bash
ryll --file andris.vv
```

`password` is the contents of the ticket file. The file holds the
ticket, so keep it private (`chmod 600`). Ryll's documentation covers
the `.vv` keys it understands for TLS. If the machine running
andris is remote, forward its port instead of opening the listener:
`ssh -L 5900:127.0.0.1:5900 host`.

## Fronting andris with kerbside

Kerbside can front andris with its static console source, which maps
a console entry onto a SPICE server it does not manage. The fields
map to andris's options like this:

| Kerbside field | Andris |
|----------------|--------|
| `hypervisor_ip` | The address andris is reachable at; `127.0.0.1` if kerbside runs on the same machine |
| `insecure_port` | The port of `--listen`, such as `5900` |
| `secure_port` | The port of `--tls-listen`, optional; kerbside also needs the source's `ca_cert` to verify the certificate |
| `ticket` | The contents of the ticket file |

```yaml
- source: andris
  type: static
  consoles:
    - uuid: "6f4e2c1a-0000-0000-0000-0000000000a1"
      name: "xrdp-desktop"
      hypervisor: "localhost"
      hypervisor_ip: "127.0.0.1"
      insecure_port: 5900
      ticket: "a-secret"
```

Kerbside's own documentation covers the source and its
other fields, and warns that the static source is not intended for
production use:
[console-sources.md](https://github.com/shakenfist/kerbside/blob/develop/docs/console-sources.md).
Andris sends only message types that kerbside's allowlist accepts,
so a session through kerbside needs no special configuration.
Every connection through kerbside comes from kerbside's address, so
one address's allowance of handshakes in progress applies to all of
kerbside's clients together: the whole per-address allowance above
while andris's handshake pool is quiet, which is enough for one client
linking its channels in parallel, and fewer as the pool fills. A connection past the
allowance is closed rather than queued, so several clients linking
through one kerbside at the same moment may have to reconnect.

### Trying it with kerbside's demo stack

Kerbside ships a demo stack, a compose file with a database, kerbside
from PyPI and a static source, which can front a live desktop for a
trial. The demo's own arrangement does not fit: it reaches its target
over the compose network, and andris refuses a listener beyond
loopback without TLS. So this recipe runs kerbside's container on the
host's network, with every listener it opens bound to `127.0.0.1`, and
points its static source at andris on loopback too. Nothing then
listens beyond the machine, and a remote client reaches it through an
SSH tunnel.

**Read this first.** Kerbside's demo has no real authentication. It
mints a bearer token for anyone who can run `kerbside demo token`,
because interactive login works only with Keystone, and its compose
file binds its ports to loopback for that reason (see its
[demo README](https://github.com/shakenfist/kerbside/blob/develop/demo/README.md)).
Binding the listeners more widely would put an unauthenticated console
proxy in front of your desktop. Nothing here may listen on any
address but `127.0.0.1`: check with `ss -ltn` before you rely on it,
and remember that loopback is open to every account on the machine
(see [On a shared host](/components/andris/xrdp/#on-a-shared-host)). Run the demo only
for a trial, and remove it afterwards.

Kerbside can bind the two SPICE listeners and the REST API to
loopback, but not by the same means:

- **The SPICE listeners**, 5900 for TLS and 5901 for redirects,
  share one setting, `KERBSIDE_VDI_ADDRESS`.
- **The REST API**, 13002, has no setting. The demo's entrypoint
  starts gunicorn with `--bind 0.0.0.0:13002`, so the recipe mounts a
  copy of the entrypoint with that address changed.

Kerbside's database must also be reachable from a container on the
host's network, so the recipe publishes it on loopback.

You need Docker Compose 2.24 or newer, for the `!reset` tag.

1. **Make andris listen on port 5910.** The unit's default, 5900, is
   the port kerbside's TLS listener takes. Put this in
   `~/.config/andris/andris.env`, and restart the instance (here
   `andris@10`):

   ```bash
   ANDRIS_ARGS=--listen 127.0.0.1:5910
   ```

   ```bash
   systemctl --user restart andris@10
   ```

2. **Fetch kerbside's demo at v0.7.0**, the release the andris tests
   run against:

   ```bash
   git clone --branch v0.7.0 --depth 1 https://github.com/shakenfist/kerbside
   cd kerbside/demo
   ```

3. **Write a source for andris**, with the ticket from the ticket
   file, and a copy of the entrypoint that binds gunicorn to
   loopback:

   ```bash
   (umask 077; cat > sources-andris.yaml <<YAML
   - source: andris
     type: static
     consoles:
       - uuid: "6f4e2c1a-0000-0000-0000-0000000000a1"
         name: "xrdp-desktop"
         hypervisor: "localhost"
         hypervisor_ip: "127.0.0.1"
         insecure_port: 5910
         ticket: "$(cat ~/.config/andris/ticket)"
   YAML
   )
   sed 's/0\.0\.0\.0:\${API_PORT}/127.0.0.1:${API_PORT}/' entrypoint.sh \
       > entrypoint-loopback.sh
   chmod +x entrypoint-loopback.sh
   grep -q '127\.0\.0\.1:\${API_PORT}' entrypoint-loopback.sh \
       && ! grep -q '0\.0\.0\.0' entrypoint-loopback.sh \
       || { echo 'entrypoint-loopback.sh still binds 0.0.0.0: stop' >&2; false; }
   ```

   The check matters: if a later kerbside changes that line, `sed`
   matches nothing, and under host networking the copy would put
   kerbside's API, which mints console tokens, on every interface.

4. **Write a compose override**, `compose.host.yml`, beside the
   demo's `docker-compose.yml`:

   ```yaml
   services:
     db:
       ports:
         - '127.0.0.1:3306:3306'

     kerbside:
       network_mode: host
       ports: !reset []
       environment:
         KERBSIDE_SQL_URL: mysql://kerbside:kerbside@127.0.0.1/kerbside
         KERBSIDE_VDI_ADDRESS: 127.0.0.1
       volumes:
         - ./sources-andris.yaml:/etc/kerbside/sources.yaml:ro
         - ./entrypoint-loopback.sh:/usr/local/bin/kerbside-demo-entrypoint:ro
   ```

   The demo's `spice-target` container still starts, and nothing uses
   it. Kerbside's own `KERBSIDE_PUBLIC_FQDN`, `127.0.0.1`, is already
   what the `.vv` file names.

5. **Bring it up.** Naming the override in `COMPOSE_FILE` makes the
   demo's `get-console.sh`, which runs `docker compose` itself, use
   it too. Pin the kerbside release the image installs to the tag you
   fetched:

   ```bash
   export COMPOSE_FILE=docker-compose.yml:compose.host.yml
   KERBSIDE_SOURCE=kerbside==0.7.0 docker compose up -d --build
   ss -Hltn | awk '$4 ~ /:(5900|5901|13002|3306|5910)$/ { print }
       $4 ~ /:(5900|5901|13002|3306|5910)$/ && $4 !~ /^127\.0\.0\.1:/ { bad = 1 }
       END { if (bad) { print "a port above is not on loopback: stop"; exit 1 } }'
   ```

   It lists the stack's listening sockets, and fails if any of them
   is bound to an address other than `127.0.0.1`. Stop if it does.

6. **Fetch a `.vv` file.** The script waits for the stack, mints a
   token and writes `demo-console.vv`:

   ```bash
   ./get-console.sh
   ```

   The file holds a token that works for five minutes, so connect
   soon, and ryll deletes it once it has read it.

7. **Connect from the remote machine.** Copy the `.vv` file there,
   and forward kerbside's ports to the host, so that the `.vv`'s
   `127.0.0.1`, and the certificate kerbside's demo issues for it,
   are right:

   ```bash
   ssh -L 5900:127.0.0.1:5900 -L 5901:127.0.0.1:5901 \
       -L 13002:127.0.0.1:13002 host
   ryll --file demo-console.vv
   ```

   Port 13002 is the web UI, which you cannot log into; ryll needs
   only 5900, and a spice-gtk client such as `remote-viewer` 5901
   too. The `.vv` carries the demo's CA and the certificate subject to
   expect, so there is nothing to install.

To remove the trial, run `docker compose down -v` in the demo
directory, delete `sources-andris.yaml`, which holds the ticket, and
take the `ANDRIS_ARGS` line out of `andris.env` if you do not want it.
The ticket was copied into kerbside's container too, so if you
want it gone, replace it as [xrdp.md](/components/andris/xrdp/#configuring) says.
