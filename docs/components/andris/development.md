# Development

How to build, test and contribute to andris, and how its continuous
integration works. For the conventions AI coding assistants follow
see
[AGENTS.md](https://github.com/shakenfist/andris/blob/develop/AGENTS.md).

The workspace has one crate, `andris`, a library and the binary
that runs it. How to run andris is in [running.md](/components/andris/running/), and
what it is meant to become is set out in the
[master plan](/components/andris/plans/PLAN-x11-desktop/).

## Prerequisites

Docker. Nothing else is needed on the host, and in particular no
Rust toolchain: every cargo invocation runs inside a devcontainer
built from
[`.devcontainer/Dockerfile`](https://github.com/shakenfist/andris/blob/develop/.devcontainer/Dockerfile)
(Debian with a C toolchain, `pkg-config`, `nasm`, `libpulse-dev` and
stable Rust with rustfmt and clippy). `nasm` is for openh264, which andris builds from
source for its H.264 encoder: without it the crate silently skips its
assembly, and a 1080p frame takes about 2.7 times as long to encode.
Run `make` targets as an ordinary user in the docker group; the
container runs as your uid and gid.

## Make targets

```bash
make build      # debug build of the whole workspace
make release    # release build
make test       # cargo test (FEATURES=qemu adds the qemu platform;
                # TESTARGS=NAME runs only the tests matching NAME)
make lint       # cargo fmt --check, then clippy -D warnings, both builds
make ryll-headless  # build ryll's headless client at the pinned revision
make e2e        # run andris against Xvfb, driven by ryll
make e2e-xrdp   # run andris against a real xrdp session, in a container
make e2e-kerbside  # run the end-to-end checks through kerbside's demo stack
make client-cost   # measure what each additional SPICE client costs
make wheel ARCH=x86_64  # build the manylinux wheel (or ARCH=aarch64), into target/wheels
make lint-fix   # rustfmt and clippy --fix
make fetch      # pre-download crates into the cargo cache
make lock       # refresh Cargo.lock after editing a Cargo.toml
make clean      # remove target/ and an in-checkout cargo cache
make help       # list the targets
```

`make devcontainer` builds the `andris-dev` image; the other targets
depend on it.

Every target and script that builds an image goes through
[`scripts/docker-build-retry.sh`](https://github.com/shakenfist/andris/blob/develop/scripts/docker-build-retry.sh),
which runs the build again when it fails: three attempts, waiting five
seconds and then ten. That is `make devcontainer`,
`scripts/build-andris-wheel.sh`, `scripts/wheel-smoke.sh`,
`scripts/e2e-xrdp.sh`, and the `docker compose build` of kerbside's demo
stack in `scripts/e2e-kerbside.sh` -- the wrapper takes a docker command
that names a build, so the compose form goes through it too. The CI
runners are ephemeral, so each job pulls the base images again from their
upstream registries and the images built on andris-dev run `apt-get`;
one dropped connection used to fail the job, and in the merge queue that
ejects the pull request. Every failure is retried, since the exit status
does not say which were transient, so a genuinely broken Dockerfile takes
fifteen seconds longer to report; the wrapper then exits what docker
exited, keeping a daemon-level failure (125) distinct from a build that
failed. `RETRIES` and `RETRY_DELAY` override the attempts and the first
wait, and a value of either that is not a number is refused with exit 2
rather than taken as an attempt count.

### The end-to-end test

`make e2e` runs andris against a real X server and a real client.
Inside the devcontainer, with no network and a read-only checkout,
[`scripts/e2e.sh`](https://github.com/shakenfist/andris/blob/develop/scripts/e2e.sh)
starts Xvfb and runs the X11 backend's integration test,
`andris/tests/x11.rs`, against its bare root window: it draws a
rectangle, waits for the damage, and captures it through both MIT-SHM
and `GetImage`. It then detaches andris's shared segment from a second
connection, finding it through X-Resource 1.2 as another client
could, and checks that capture recovers: first with a fresh segment,
then, after a second detach, through `GetImage`. A second test resizes
the display through andris's RandR display control: smaller, wider
than Xvfb allows (clamped to its widest), narrower and taller, and back
to the start, each reaching damage subscribers as a resize; then larger
than Xvfb allows, which is refused. It checks that andris leaves none
of the modes it creates behind. Four more check the clipboard with
`xclip`: copies on the display reach andris, including a copy of the
same text again, text over a megabyte (which arrives in pieces, by
INCR), and text an owner offers only as Latin-1; text andris is given
pastes on the display, as UTF-8, Latin-1 where it can be, and in pieces
when large, while a requestor that stops taking pieces holds up no
other paste; another program that takes the clipboard from andris is
followed, and andris stops serving; and an owner that never answers is
given up on after andris's 10-second timeout, while andris still takes
and serves text meanwhile. The tests take turns with the display, which
they read from `ANDRIS_TEST_DISPLAY`. The script sets it to the display
Xvfb chose: it starts the server with `-displayfd` and reads the number
back, so the tests drive the X server this run started rather than
whatever answers on a fixed display number, and two runs on one host do
not collide. It then asserts that display is serving the screen size it
asked for, because a display of another size would fail the resize
assertions for the wrong reason. When the variable is unset, as under `make test`, each
prints that it is skipping and passes. A pass that tested nothing is
only safe where nothing meant to run, so the script also sets
`ANDRIS_TEST_REQUIRED`, which turns that skip into a failure: this lane
cannot go green without having run these tests against a real X server.
The script then starts a full-screen window that logs the keys it
receives, starts the debug andris against that display, and connects
ryll's headless client through a `.vv` file. Last, it asserts, over
ryll's control socket:

- **frames**: a frame of the window arrived;
- **keys**: two keys reached the window;
- **idle silence**: with nothing changing, once the desktop has settled (the
  driver waits for quiet first), no draw arrives for two seconds, since andris sends frames only on damage;
- **a small change**: a key makes the window repaint a 64x64 square,
  which must reach the client in fewer draws than there are 64-row
  bands in the screen;
- **the clipboard**: text set with ryll's `clipboard_set` pastes on the
  display with `xclip`, and text copied there with `xclip` reaches
  ryll's `clipboard_get`, each way at three sizes: within one 2048-byte
  agent chunk, over it, and over the megabyte above which X clients
  send text in pieces, by INCR. A paste of the largest by hand checks
  that andris served it by INCR;
- **resizes**: ryll's `resize` to a smaller size and back each reach
  ryll as a new surface; two sizes larger than Xvfb's `-screen` size
  are refused, andris logs the refusal once, and the surface keeps its
  size. The resize checks read andris's log, and ryll's, whose debug
  lines record each agent reply;
- **video**: [`scripts/e2e-video.py`](https://github.com/shakenfist/andris/blob/develop/scripts/e2e-video.py)
  paints a moving 320x240 photographic pattern at about 25 frames a
  second beside a static text area. Within 15 seconds ryll's `stats`
  show one H.264 stream decoding frames, which keeps decoding for
  three more seconds with no decode failure and no second stream, and
  andris logs a stream rectangle that covers the video and not the
  text. When the picture stops, the stream must be destroyed within two
  seconds, and within two more a screenshot of the area must match the
  picture's last frame exactly, which shows the lossless repair.
  Andris runs with debug logging for its display channel so the driver
  can summarise the client's stream reports and the bitrate changes.

After ryll stops, andris's session-end metrics line must count one
stream created and destroyed. A second ryll, started with `--no-h264`,
then watches the same picture for five seconds: it must see no stream
created, and andris's session-end line for it must count JPEG draws
and no stream.

Two clients then hold the desktop at once, against the same andris,
which runs the shipped default of three clients: the only place in the
suite where two do. Each has its own control socket and its own driver,
and the two drivers run together. Both must receive a frame; andris's
own `clients` count must reach two on a metrics line, which a second
client replacing the first would not give; a resize from one is
refused, only that client is told the size is fixed, and the desktop
keeps its size. When the first client stops, its last metrics line
must still count two live, and the second must keep its session and
receive a frame sent after the first left, a change to a square the
keylogger flips with each press of `y`. Its own last line then counts
one, and neither session may have been replaced.

**Audio.** Before andris starts, the script runs an unprivileged
PulseAudio daemon whose only sink, so its default, is a null sink at
48 kHz, and exports `PULSE_SERVER` naming its socket. Andris, `pacat`
and `pactl` reach it through that variable and nothing else on the
host. With it up, the PulseAudio capture's integration test
(`andris/tests/pulse.rs`) runs there too, gated by
`ANDRIS_TEST_PULSE`: it plays tones into the sink and reads them back
through andris's capture. Under `make test` the variable is unset, so
the test skips and passes; here `ANDRIS_TEST_REQUIRED` is set as well,
so a skip would fail the lane instead. The driver then plays a 440 Hz
tone for five
seconds with `pacat` and checks, through ryll's `stats` `playback`
section, that ryll saw one start and Opus at 48 kHz in two channels,
decoded at least 400 packets with no failure, and saw a stop within two
seconds of the tone ending. Andris's session-end metrics line must
count at least that many audio frames and one audio start and stop.

Ryll is built with its `audio` feature, so that it opens the playback
channel, but every ryll the script starts is given a `PULSE_SERVER`
that does not exist. The devcontainer's ALSA default is PulseAudio's
plugin, so a ryll with the script's server would play the decoded tone
into the null sink, andris would capture it again, and the stream
would never stop. Never point a ryll at the sound server andris
captures. Nothing here touches the host's sound server.

A second andris, started with `--no-audio` on another port, must give
a third ryll no playback channel: its `stats` never has a `playback`
section, and ryll's log lists no playback channel and links none.
Andris warns each time a client links the playback channel and it
cannot capture sound, so the script also fails if the first andris
logged that warning, or an `ERROR`.

It also checks ryll's log for all five channels, and stops ryll with
SIGINT and andris with SIGTERM; all three must exit 0. Last, it starts a
second andris against the same display and kills Xvfb under it: that
andris must exit 1 within ten seconds, logging that the desktop has
gone and why. It fails if the first andris logs an `ERROR`, and prints
every log on failure.

It needs nothing on the host beyond Docker: Xvfb and Python are in
the devcontainer image, and `make ryll-headless`, which `make e2e`
depends on, builds ryll with `--no-default-features --features
audio` (no GUI or capture, but with audio) at the revision
`Cargo.lock` pins for `shakenfist-spice-protocol`. That build needs the network, installs
into `ryll/<revision>/` under the cargo cache, and is skipped when the
binary for that revision is already there. Moving the ryll pin builds
ryll afresh.

### The kerbside lane

`make e2e-kerbside` runs the end-to-end checks with ryll connected
through kerbside's proxy, so that every channel andris serves, the
playback channel among them, crosses kerbside's message allowlist. It
fetches kerbside's repository at the commit `KERBSIDE_REV` names in
the Makefile, a release tagged `v$KERBSIDE_VERSION`, and runs its demo
stack (MariaDB and the released kerbside from PyPI) with
[`scripts/kerbside-lane/compose.override.yml`](https://github.com/shakenfist/andris/blob/develop/scripts/kerbside-lane/compose.override.yml)
on top. The override swaps the demo's qemu for a placeholder, points
kerbside's static source at andris with a ticket made for the run,
puts the stack on an internal network, and publishes no port.

Andris, ryll, Xvfb and PulseAudio run together in one `andris-dev`
container, in the kerbside container's network namespace. Andris then
listens on `127.0.0.1:5910`, as it must without TLS, and ryll reaches
kerbside's TLS port on the same loopback with a `.vv` file from the
demo's `get-console.sh`. [`scripts/e2e.sh`](https://github.com/shakenfist/andris/blob/develop/scripts/e2e.sh)
runs in its `E2E_VIA=kerbside` mode, which drives every channel: a
frame, keys, the clipboard both ways, one H.264 stream and one Opus
stream. Kerbside's log must then show "hypervisor connection
successful" for all five channels, and no firewall verdict, denial or
termination. The script is
[`scripts/e2e-kerbside.sh`](https://github.com/shakenfist/andris/blob/develop/scripts/e2e-kerbside.sh);
it redacts the run's secrets from the logs it keeps in
`target/kerbside-lane/`, and removes the stack with
`docker compose down -v` however it ends.

It needs Docker Compose 2.24 or newer, for `!reset`, and the network
to build the stack's images and fetch kerbside, but not to run it. The
CI runners have Docker but not Compose, so the merge-tier job first
runs `scripts/install-compose.sh`, which installs Debian's
`docker-compose` package where `docker compose` does not already run.

Bump the kerbside pin by hand, since Renovate tracks neither value:
set `KERBSIDE_VERSION` to the new release and `KERBSIDE_REV` to the
full commit its tag `v<version>` names, together. The fetch fails if
the tag names another commit. The version in
[Trying it with kerbside's demo stack](/components/andris/running/#trying-it-with-kerbsides-demo-stack)
moves with them, since that recipe runs the release the lane tests.

### The wheel

`make wheel ARCH=x86_64` (or `aarch64`, on a host of that
architecture) builds andris into a `manylinux_2_28` wheel in
`target/wheels/`, with openh264 compiled in and checked for its SIMD
code. It builds in its own image, on the manylinux base pinned by
digest, with Rust and maturin at exact versions that Renovate bumps,
and with the same offline split as the targets above. The tag is
earned: maturin's policy check runs without an exception list, and
fails if the binary links a library outside the policy. The build
also fails if the binary has an RPATH or RUNPATH.
[`scripts/wheel-smoke.sh`](https://github.com/shakenfist/andris/blob/develop/scripts/wheel-smoke.sh)
then installs the wheel as pipx would in a stock `python:3-slim`
container, which has no libpulse, no X server and no systemd, and
checks that the binary runs, that `install-unit` writes a unit naming
it, and that andris serves without sound. How a release publishes
the wheels is in [releasing.md](/components/andris/releasing/).

Most of those checks are about what the binary does, not how it is
packaged, so `scripts/wheel-smoke.sh --binary [BINARY]` runs them
against an unpackaged binary (by default `target/debug/andris`, as
`make build` leaves it), in the same container. CI runs that in the
`Build and test` job, on the debug build the job already has, so a
change that alters andris's behaviour in a bare container, such as its
exit status, fails at "Can enqueue". Only the wheel's packaging checks
(the platform tag and the pip install) wait for the merge tier's
`Build the wheel` job, which compiles a release build of the whole
tree and costs about four minutes of an `l` runner.

### Measuring what a client costs

`make client-cost` runs
[`scripts/client-cost.sh`](https://github.com/shakenfist/andris/blob/develop/scripts/client-cost.sh),
which measures the marginal cost of a SPICE client. It is run by hand
on a machine whose load is known, never in CI: CPU figures from a
shared runner are noise.

It runs the same workload three times, against one, two and three
concurrent headless ryll clients, and prints what each pass cost and
the differences between them. The workload drives the desktop rather
than the clients -- `scripts/e2e-video.py` paints a moving picture to
its own schedule, whatever is watching -- so every pass sees the same
desktop, which is what makes a difference between them a marginal
cost.

Holding the desktop still is not enough on its own, because andris has
two encoders and which one a session uses is not the operator's choice.
An area becomes a [video stream](/components/andris/running/#video-streams) only once
its tiles have each changed in enough frames, closely enough together,
and under contention a session falls behind often enough that part of
its hot area stops qualifying. Measured without a warm-up, at 640x480
with two clients, one session streamed the whole picture while the
other streamed part of it and sent the rest as twenty-five JPEG draws
a second, at eight times the bandwidth, for the same desktop --
averaged into a table that reads as the cost of a client when it is
the cost of an encoder, and the reason the display column of an
earlier version of this rig could go negative from two clients to
three. The warm-up below is what fixed that; the refusal below is what
catches it when the warm-up is not enough.

So a run names the path it measures, with `--workload`:

- `draws`, the default, gives every client `--no-h264`. A client that
  cannot take H.264 never gets a stream, so nothing can promote and
  the comparing-and-encoding path is what is exercised. This is the
  deterministic mode, and its passes are always comparable.
- `stream` lets the clients take H.264 and waits for every session to
  be streaming, with no draws at all, before it measures. It is the
  realistic path, but a session can settle on a mixture of the two
  instead, and the pass then fails rather than reporting it. How often
  that happens depends on the machine and the picture: a picture light
  enough that every session keeps up promotes cleanly, and
  `--video 320x240` is there for that.

Each pass then, before it samples anything: waits for andris to report
in its own [metrics](/components/andris/running/#the-session-summary) line that exactly N
sessions are live, and fails if the count never settles there, since ryll opens
two connections per reconnect attempt and counting ryll processes is
not counting sessions; waits for every session to show the mode's path
for a whole interval; and discards a `--warmup`, so that no interval
spent reaching the path is measured.

After the window it decides whether the pass is usable at all. Every
session must have stayed on the mode's path, and the busiest session's
display bandwidth must be within half again of the quietest; a pass
that fails either is reported as failed rather than averaged, and a
run whose passes did not all take the same path prints no marginal
table. The process CPU andris reports is also cross-checked against
`/proc/<pid>/stat` for the same pid, and a pass whose two readings
disagree fails. An instrument that silently reports incomparable
passes is worse than one that refuses.

Every per-session figure in the output is that session's whole total
over the window -- not a per-event mean, which for capture is a couple
of milliseconds and invites the opposite conclusion.

The two modes do not measure the same cost, so a quoted number should
say which one produced it -- and at one picture size they cost much
the same CPU a client, differing mostly in bandwidth. What moves the
cost of a client, and the shared-capture ceiling with it, is how much
of the desktop is changing rather than which encoder runs. A number
from this rig is therefore a statement about a picture size as much
as about a client, and a picture chosen to resemble a real desktop is
the only one worth quoting on its own.

The measured figures live in [Performance](/components/andris/performance/), which is
the page to update when they are measured again; this section
describes the rig rather than its results, so that one set of numbers
does not age in two places.

`--workload`, `--geometry`, `--duration`, `--warmup`, `--clients` and
`--video` change what is measured; `--help` lists them. Options reach
the script through `CLIENT_COST_ARGS`, as in
`make client-cost CLIENT_COST_ARGS="--workload stream --duration 120"`.

### Measuring what a desktop costs

`make desktop-cost` runs
[`scripts/desktop-cost.sh`](https://github.com/shakenfist/andris/blob/develop/scripts/desktop-cost.sh),
which measures what one desktop costs andris: the CPU of a session
watching a still desktop, and the frame rate a scrolling full-screen
terminal reaches. Like `client-cost` it is run by hand, never in CI,
and on a machine with nothing else of consequence running. This rig
needs that at least as much, and it checks rather than trusts: it
samples how many cores are idle while each window is open and refuses
the pass if the machine ran short, because a busy machine does not
inflate andris's figure but starves it, so the window reads low. The
least and the mean it saw sit beside every figure it prints.

The still figure is a floor, not a cost, and the rig reports it as
three terms: the scrub, which re-reads the whole desktop over its
period whether or not anything changed; the sound capture, which runs
for as long as a client's playback channel is open; and what is
neither. The sound capture is normally the largest of the three. The
scrub is priced by measuring at two scrub periods, and the sound
capture only by a pass with `--no-audio`, which is why the default run
makes three still passes rather than two.

The scroll is measured at both frame caps, the 33 ms default and the
20 ms minimum. At the default the frame rate is pinned by the cap, so
the only question that pass can answer is whether the cap is being
met; what the pipeline can carry is answered only by the shorter
interval.

It refuses rather than reports a figure it cannot stand behind: a pass
fails if the client never reaches the desktop at the stated geometry or
drops during the window, if andris's count of the frames it marked
disagrees with ryll's count of the marks it received, if andris's own
CPU figure disagrees with `/proc`, if the desktop was not still in a
still pass, or if the machine had fewer than `--min-idle-cores` cores
idle at any sample while a window was open. The idle count is the whole
machine's, this run's own processes included, so `--min-idle-cores` assumes a
machine with cores well in excess of what the rig itself uses. Every figure it prints
carries its geometry, window, frame cap and scrub period. The rig runs
on its own Xvfb and never touches the display it was started from.

The measured figures live in [Performance](/components/andris/performance/). Options
reach the script through `DESKTOP_COST_ARGS`, as in
`make desktop-cost DESKTOP_COST_ARGS="--duration 120"`; `--help` lists
them.

`scripts/client-cost.sh`, `scripts/desktop-cost.sh` and `scripts/e2e.sh`
share their setup -- `say`, `start`, `stop`, `wait_until`, `now_us`,
`proc_cpu_us`, the Xvfb, the sound server, the ticket, the `.vv` and the
cleanup trap -- through
[`scripts/e2e-lib.sh`](https://github.com/shakenfist/andris/blob/develop/scripts/e2e-lib.sh),
which all three source. `scripts/e2e-xrdp.sh` and
`scripts/e2e-kerbside.sh` still carry copies of two of those helpers
each.

### The xrdp test bed

`make e2e-xrdp` runs andris against a real xrdp session. It builds
a Docker image (`andris-xrdp-testbed`, on top of `andris-dev`) with
xrdp, xorgxrdp and a FreeRDP client, and in a throwaway container,
[`scripts/xrdp-testbed/run.sh`](https://github.com/shakenfist/andris/blob/develop/scripts/xrdp-testbed/run.sh)
starts xrdp and connects FreeRDP, so that xrdp starts a real Xorg
session, on display `:50`. Andris and ryll's headless client then
share that session with the RDP client, and
[`scripts/e2e-xrdp-drive.py`](https://github.com/shakenfist/andris/blob/develop/scripts/e2e-xrdp-drive.py)
checks, after a smoke test, that:

- keys typed alternately over RDP and SPICE arrive once each, in order;
- modifiers held over one protocol apply to keys from the other;
- lock keys set over RDP and by ryll behave as
  [xrdp.md](/components/andris/xrdp/#rdp-and-spice-together) says;
- an RDP resize reaches ryll as a new surface;
- an RDP disconnect and reconnect leave andris and ryll connected;
- an RDP reconnect with another layout changes what SPICE keys type;
- two lines copied on FreeRDP's display reach ryll with the LF line
  ends they started with, though RDP carries them as CRLF, and two
  lines set in ryll paste on FreeRDP's display;
- the clipboard does not loop when the RDP client and ryll share one
  clipboard, as they do on a Mac. A stand-in for that shared clipboard,
  [`scripts/e2e-pasteboard.py`](https://github.com/shakenfist/andris/blob/develop/scripts/e2e-pasteboard.py),
  joins FreeRDP's display and ryll, so each copy can come back into the
  session through the other client; after a copy of two lines in the
  session and one on FreeRDP's display, andris must log one crossing
  for each, and none in the five seconds after, though RDP brings each
  back with CRLF line ends;
- a resize from ryll is refused, since xorgxrdp does not let clients
  resize it: andris logs it once, ryll keeps the session's size, and an
  RDP resize afterwards still reaches ryll;
- a moving picture played in the session (X12), which xorgxrdp also
  sends to FreeRDP, becomes one H.264 stream that ryll decodes with no
  failure and is destroyed once the picture stops, while FreeRDP stays
  connected and logs no error;
- a 440 Hz tone played in the session with `pacat` (X13), into the
  xrdp sink, reaches ryll as Opus: it decodes packets with no failure
  and the stream stops once the tone ends, while FreeRDP stays
  connected and logs no error;
- ending the session makes andris exit with status 1.

The session has a sound server, as a Debian 13 desktop does:
PipeWire, WirePlumber and `pipewire-pulse` under `dbus-run-session`,
started in that order, with each waiting for the one before (starting
them together raced). The test bed has no desktop to run autostart
entries, so the session then runs xrdp's loader script itself, which
makes `xrdp-sink` the default. The test waits for that before it
starts andris, since andris resolves the default sink when a playback
channel links. FreeRDP connects with `/sound:sys:fake`. The session's
`PULSE_SERVER` names pipewire-pulse's socket, so no PulseAudio client
can start a daemon of its own, and ryll gets an unreachable one.

Every clipboard check copies text not used before, because FreeRDP
and xrdp keep what they last fetched. Andris runs there with debug
logging for the clipboard, so its log carries a fingerprint of each
text that passes, and the stand-in's carries each text's length in the
order it saw them. Andris keys its fingerprint afresh every run, so the
two logs share no hash: a failed check is traced by order and length,
without the text itself.

The container has no network, and its own `/tmp`, so no X server or
xrdp session on the host can be reached from it. Never aim a test that
resizes, logs out or types into a session at a real one: the test bed
exists so that nobody has to.

It needs Docker, plus the network the first time, to build the image
and install its packages; the image is rebuilt only when its inputs
change. It is not part of CI: what it guards is xrdp's behaviour, and
a remote-desktop client driven through `xdotool` on a shared runner is
the sort of check that flakes. A warm run, with the image and binaries
current, takes about 45 seconds.

### The JPEG corpus measurement

`andris/tests/jpeg_corpus.rs` is an ignored test that measures real
screen content, to justify the constants of the JPEG classifier in
`server/updates/encode.rs`. It asserts nothing about andris's behaviour; it
prints, per image and rectangle size, the LZ4 and JPEG sizes and encode
rates, and the share of rectangles and of area the classifier would
send as JPEG.

It reads every file in `target/corpus` (or the directory in
`$ANDRIS_JPEG_CORPUS`): raw packed 32-bit B, G, R, X pixels, named
`<name>_<W>x<H>.bgrx`. Put the files there, then run it in release,
inside the devcontainer, so the timings mean something:

```bash
cargo test --release --frozen --test jpeg_corpus -- --ignored --nocapture
```

`make test` skips it. A capture of a real desktop must never be
committed: it holds whatever was on the screen. `target/` is
untracked, and the test prints numbers, never pixels.

### Why compiling targets are offline

`build`, `release`, `test`, `lint` and `lint-fix` first run
`make fetch`. `fetch` and `lock` are the only targets allowed
network access, and neither compiles anything. A dependency's
`build.rs` runs arbitrary code at compile time, so the compiling
targets pass `--frozen` and run inside a sandbox:

- `--network none`, so a compromised crate cannot reach the network
  to fetch a payload or send anything out.
- The cargo cache mounted read-only, so a build script cannot poison
  the downloaded crates for later runs.
- For `build`, `release`, `test` and `lint`, the checkout mounted
  read-only with only `target/` writable. The default cargo cache
  lives inside the checkout, so a writable checkout would let a
  build script rewrite `.cargo-cache` (which CI's cache action then
  saves for every later run) or plant a `core.fsmonitor` or
  `core.hooksPath` setting in `.git/config`, which would run on the
  host the next time anything there runs git. Sources, `Cargo.lock`,
  `.git` and the cache are all out of reach; `target/` is not, so its
  contents are only as trustworthy as the code compiled into them.
  The Makefile refuses to run if `target` is a symlink, since
  mounting one writable would undo the read-only checkout.

`lint-fix` is the exception to the last point. rustfmt and
`clippy --fix` rewrite sources, so it mounts the checkout writable,
and clippy compiles the dependency tree to do its work: build
scripts run with `.git` and an in-checkout cache writable. It is
still offline with a read-only cache mount, but run it only on code
you trust. CI never runs it.

The consequence is that `Cargo.lock` is never written by a build.
After adding or bumping a dependency, run `make lock`, which is the
one target that updates the lockfile (it still runs no build
script). Without it the next build fails at `fetch` with "the lock
file needs to be updated".

The cargo download cache lives in `.cargo-cache` in the checkout.
Override `CARGO_CACHE` to move it, for example to a directory a CI
runner keeps between jobs. `make clean` only deletes the cache when
it is inside the checkout. Set `CARGO_BUILD_JOBS` in your
environment to bound build parallelism on a small machine.

## Mutation testing

A test written alongside a fix only proves the fix if it fails
without it. Mutation testing checks that: break one part of the
change, run the test that is meant to catch it, and confirm the test
fails. A mutant the suite still passes under has survived, which
means nothing in the suite would notice that part of the change going
missing -- a guard with no test behind it, however carefully the test
was written.

`TESTARGS` runs one test on its own, which is what makes a run of any
size practical:

```bash
make test TESTARGS=latin1_round_trips_and_refuses_what_it_lacks
```

`FEATURES` combines with it, so `make test FEATURES=qemu
TESTARGS=<name>` reaches a test in the qemu platform. The shell
splits the value on whitespace, so `TESTARGS='--test x11 clipboard'`
narrows to the matching tests in one integration test binary as well;
a filter containing a space cannot be given. Everything else about
the run is unchanged, so a mutated tree still compiles under
[the offline sandbox](#why-compiling-targets-are-offline) -- the
mutation is applied on the host, to a checkout the container mounts
read-only.

Four things are worth knowing before running one by hand. The
`mutation-check` skill does all of them, and takes a list of mutants
rather than a script per change.

- **Restore each file byte for byte, from a copy taken before the
  run** -- never with `git checkout`, which also reverts whatever else
  is uncommitted in the worktree. Restore on the interrupting signals
  too: a run killed between mutating and restoring leaves the mutation
  in the tree, where the next `make test` silently tests it.
- **Bound each run, and check for a container afterwards.** A mutant
  can turn a test that finishes into one that never does, and `make
  test` has no timeout of its own. Killing make does not stop the
  container it started, so a hung run leaves an `andris-dev` container
  running until `docker ps` finds it and it is stopped by hand.
- **Check which test failed, not just that one did.** A mutant killed
  by a test other than the one written for it usually broke something
  else on the way, and says nothing about the test under examination.
- **Expect a few mutants to be state-equivalent**, where removing a
  check changes no state that any test could observe -- an early exit
  in front of a check made again further down, say. No test can kill
  one, and writing a test that appears to is worse than leaving it:
  say in the code comment that the check is an early exit, rather than
  claiming a property the code does not enforce.

## Lints and style

`make lint` treats every clippy warning as an error.
`clippy::unwrap_used` is on for the workspace: production code must
not call `unwrap()`, while tests may (`clippy.toml` sets
`allow-unwrap-in-tests`).

`clippy::too_many_lines` is on for the workspace as well, so that a
function growing past a length nobody chose is reported on the pull
request that grows it rather than on none of them.
[`clippy.toml`](https://github.com/shakenfist/andris/blob/develop/clippy.toml)
sets the threshold to 100 lines -- clippy counts a function's lines
with its blank and comment-only lines removed -- and records the
distribution it was measured against, so the next person to change it
can see what it was chosen for. A function that should stay long
carries `#[expect(clippy::too_many_lines, reason = "...")]` saying why.
`#[expect]` rather than `#[allow]`: rustc warns when an `expect` is
unfulfilled, so the exemption goes when the function is shortened,
while an `allow` would sit there licensing the function to grow back.
Three functions carry one today -- the X11 backend's constructor, the
SPICE link handshake, and the qemu backend's end-to-end test -- and
each reason is beside the function it excuses.

Dependencies are checked by `cargo deny` against
[`deny.toml`](https://github.com/shakenfist/andris/blob/develop/deny.toml):
a licence allowlist, yanked crates denied, and crates.io as the only
registry. Git dependencies are denied except for the ryll
repository and qemu-display, which only the optional `qemu` feature
uses; `andris/Cargo.toml` says why that is pinned to a commit. Add a
licence to the allowlist only when a dependency needs it, and give
every advisory ignore a URL and a rationale.
`cargo audit` runs too and does not read `deny.toml`, so
[`.cargo/audit.toml`](https://github.com/shakenfist/andris/blob/develop/.cargo/audit.toml)
repeats the same advisory ignores; change both together.

### The source size ratchet

A file that is already too long rarely got there in one pull request
either, and the argument above applies again with the file as the unit.
`tools/source-size-ratchet.py` lists every source file longer than
1,500 lines in
[`tools/source-size-baseline`](https://github.com/shakenfist/andris/blob/develop/tools/source-size-baseline)
with a line count. An entry is a floor with 5% of itself (truncated) as
headroom above it: a listed file may grow inside that with no edit, and
the hook passes and prints a note. It may not grow past the headroom,
and no new file may cross the line, unless the pull request that does
it also raises or adds that file's entry by hand -- a one-line diff a
reviewer cannot scroll past -- and says in its description why the file
should grow rather than split. Two files are
listed today, `server/agent.rs` and `server/updates/stream.rs`.

Shrinking needs no edit at all: an entry higher than its file is noted
and passes, and `tools/source-size-ratchet.py --update` tightens the
baseline when you want it tightened. It never raises an entry, because
that is the reviewable decision. Getting under the line by deleting a
file's comments is not one of the fixes on offer.

`tools/source-size-exclude` names the trees nobody reviews here, which
is the generated keycode tables and nothing else: a file that is merely
long belongs in the baseline, where its length is visible.

The same walk ratchets comment blocks against a baseline of their own,
[`tools/comment-block-baseline`](https://github.com/shakenfist/andris/blob/develop/tools/comment-block-baseline).
A comment block is a run of full-line comments with no code line
between them, and one over 15 lines gets an entry holding two numbers:
the total length of the file's oversize blocks and the length of its
longest. Either rising fails, with no headroom, so one block cannot grow
by another paying for it, and the two fixes are the same two the length
pass offers -- rewrite the block to the `comment-proportion` rule in
`PUSH-AUDIT.md`, or raise the entry by hand and say why. The pass reads
configuration the length pass does not, so shell, YAML and TOML are
measured too; `.css` has no line comment and is not. Its exclude file
is separate,
[`tools/comment-block-exclude`](https://github.com/shakenfist/andris/blob/develop/tools/comment-block-exclude),
because the wider extension list would otherwise change which of the
length pass's patterns count as used; both name the same two generated
files here.

The script is a byte-for-byte copy of
[`templates/source-size-ratchet/`](https://github.com/shakenfist/development/tree/main/templates/source-size-ratchet)
in shakenfist/development, as four of the release scripts are of their
own template. Change it there and re-sync; its threshold is a constant
rather than a flag so that one review of the template is a review of
every copy. For the same reason there is no local harness over it, as
there is over `tools/release-version.sh`: that script reads this
repository's own version fields, so only a local fixture can pin its
behaviour, while the ratchet has nothing repo-specific to pin and a
test of it belongs beside the template. The template carries no test
suite today, which is a gap there rather than here.

## Pre-commit

```bash
pre-commit run --all-files
```

Run this before proposing a commit; CI runs the same hooks. The
hooks are:

- **rustfmt and clippy**, through
  [`scripts/check-rust.sh`](https://github.com/shakenfist/andris/blob/develop/scripts/check-rust.sh),
  which calls `make lint` so the hook and the Makefile cannot drift.
  It runs only when a `.rs` file or a `Cargo.toml`/`Cargo.lock`
  changes.
- **The source size ratchet**,
  [`tools/source-size-ratchet.py`](https://github.com/shakenfist/andris/blob/develop/tools/source-size-ratchet.py),
  described above. It always runs, since any file it measures, either
  baseline and either exclude file can each change the verdict.
- **The release version check's fixtures**,
  [`tools/test-release-version.sh`](https://github.com/shakenfist/andris/blob/develop/tools/test-release-version.sh),
  which runs `tools/release-version.sh check` against fixture
  `Cargo.toml` and `Cargo.lock` files. It runs only when one of the
  two scripts changes.
- **The session parser's fixtures**,
  [`tools/test-parse-andris-session.sh`](https://github.com/shakenfist/andris/blob/develop/tools/test-parse-andris-session.sh),
  which runs
  [`tools/parse-andris-session.py`](https://github.com/shakenfist/andris/blob/develop/tools/parse-andris-session.py)
  over fixture sessions. It runs when either script changes and also
  when `docs/running.md` or `andris/src/server/stats.rs` does, so that
  the parser and the counters it reads fail together rather than the
  parser drifting from the summary line it parses.
- **The docker build retry wrapper**,
  [`scripts/test-docker-build-retry.sh`](https://github.com/shakenfist/andris/blob/develop/scripts/test-docker-build-retry.sh),
  which runs
  [`scripts/docker-build-retry.sh`](https://github.com/shakenfist/andris/blob/develop/scripts/docker-build-retry.sh)
  against a fake `docker` that fails as many times as each check asks
  it to. It runs only when one of the two scripts changes.
- **actionlint** over the workflows, using
  [`.github/actionlint.yaml`](https://github.com/shakenfist/andris/blob/develop/.github/actionlint.yaml)
  to declare the self-hosted runner labels in use.
- **shellcheck** over `scripts/` and `tools/`.
- **gitleaks** for secrets.
- **skillsaw**, which lints the agent context such as `AGENTS.md`.
- Whitespace, end-of-file, YAML and JSON syntax, and merge-conflict checks.

Install pre-commit in a virtualenv, since Debian-based systems
refuse a system-wide pip install.

## Continuous integration

CI runs in two tiers, and `develop` is protected by a merge queue.
A pull request gets the cheap checks on self-hosted runners. What
would actually land is then rebuilt and retested once, as the merge
queue's candidate commit. The workflow is
[`ci.yml`](https://github.com/shakenfist/andris/blob/develop/.github/workflows/ci.yml).

### Fork pull requests

**A pull request from a fork runs no job that executes its code,
as the workflows are written in this repository.**
Every self-hosted runner in this fleet holds the key that reaches
every node in the CI mesh, and opening a fork pull request needs no
permission at all, so each job that would build or test the head
carries a job-level condition that is false when the head repository
is not this one: `Lint`, `Build and test`, `cargo audit`, `cargo deny`
and CodeQL's `Analyze`. Those jobs skip, which the gates accept as
success, so the guard wedges nothing -- but the pull request arrives
untested. **Push a fork's branch to this repository to test it**, and
only enqueue a fork pull request after reading its code: the merge
tier runs on the queue's own commit and cannot be guarded this way.

What does run for a fork is the jobs that execute nothing from the
head. `Check paths`, in both `ci.yml` and `codeql-analysis.yml`, asks
the pull request API for the changed-file list and checks out no tree
on a `pull_request`. `Can see status` and `Can enqueue` run a shell
builtin and a `jq` expression over the `needs` context. `gitleaks`
checks the head out but reads it as data, running a scanner installed
from the distribution. A clean `gitleaks` result on a fork branch is
advisory only: a scanned tree may carry its own rules (`.gitleaks.toml`),
ignore file (`.gitleaksignore`) or inline `gitleaks:allow` annotations --
this repository carries none, but a fork's branch can -- so no invocation
can make it authoritative. Each of those jobs carries an
`audit-ok: fork-guards` comment on the line above its `runs-on:`, or above
its `needs:` for a job with no `runs-on:`, repeating the reason, so
dropping one is a decision rather than an omission.
`Automated reviewer` is guarded by dependency instead: all four of its
`needs` jobs skip for a fork, a skipped dependency skips a job that has
no `always()`, and the shared reviewer workflow restricts forks too.
It carries the same comment.

The job-level guards are defence in depth, not the control that
holds. For a `pull_request` event GitHub runs the workflow files from
the pull request's own merge commit, so a fork controls the file the
guards live in and can delete a guard, or add a step to an exempt job,
on its own branch; so can a colleague with write access, where branch
protection rather than CI is the cover. What stops that reaching a
runner is the repository's Actions setting **Require approval for all
external contributors** (Settings > Actions > General > Fork pull
request workflows from outside collaborators), which is set to
`all_external_contributors` here. GitHub's default covers first-time
contributors only, so one merged trivial pull request would clear the
gate for good; do not relax this setting. Approving a fork's workflow
run is running its code on the fleet, so read the diff, including
`.github/`, first.
[`.github/fork-posture.json`](https://github.com/shakenfist/andris/blob/develop/.github/fork-posture.json)
records the posture as `both`, which is [the fork-guards
audit](https://github.com/shakenfist/development/blob/main/docs/audits/fork-guards.md)'s
word for approval and guards together. Beside it,
[`.github/fork-exposure.json`](https://github.com/shakenfist/andris/blob/develop/.github/fork-exposure.json)
says, for each job a fork's `pull_request` event starts, what that job does with the checkout and why. `exposure` is one of
`NO_CHECKOUT` (no tree reaches the runner), `READS_PR_CODE` (the tree is
checked out and read as data by tooling that comes from elsewhere) or
`RUNS_PR_CODE` (something the branch supplies executes). The merge tier
(`merge-build`, `e2e`, `e2e-kerbside`, `wheel`, and the `can_merge`
gate over them, which has no checkout) is deliberately out of scope: it
runs on `merge_group`, unguarded by construction, and the control there
is reading the diff before enqueueing. Read that file before approving
an external run: the approval screen names none of those jobs. An entry
is a sentence somebody wrote, not a verdict anything checks, so a job
added to a workflow a fork's `pull_request` event starts needs its entry
written with it. The `issue_comment` lane below is out of scope too.

`pr-retest.yml` and `pr-re-review.yml` are a third lane: they fire on
`issue_comment`, which anyone can produce on their own pull request.
They are guarded by `pr-bot-trigger`'s same-repository check, which
they re-check, not by a head-repository `if:`. They are verbatim copies
of fleet templates, so they carry no `audit-ok` comment and must not
grow one. `codeql-analysis.yml` is also a template copy, but its
`Check paths` job carries the marker, so it is a documented
per-repository copy until the marker is added to the template
(shakenfist/development tracks that); a re-sync must keep the line.

Whatever is added to a fork-reachable workflow next has to meet this:
a guard, or an `audit-ok: fork-guards` comment saying why the job
cannot reach the head's code. The pre-commit hooks do not check this;
the fork-guards audit in shakenfist/development does, after the push.
The `all_external_contributors` setting is verified by eye only, last
on 2026-12-22.

### The smoke tier

Runs on `pull_request` and on `workflow_dispatch`, and gates the
`Can enqueue` status:

| Job | What it does |
|-----|--------------|
| `Lint` | `pre-commit run --all-files`, so every hook above |
| `Build and test` | `make build test`, then `make test FEATURES=qemu` |
| `cargo audit` | RustSec advisory check with the `cargo audit` CLI: fails on a vulnerability, prints unmaintained and unsound warnings without failing. It does not use `rustsec/audit-check`, whose check-run update fails intermittently ([rustsec/audit-check#56](https://github.com/rustsec/audit-check/issues/56)) |
| `cargo deny` | Licence, ban, source and advisory policy |

An `Automated reviewer` job runs after these four through the shared
workflow in shakenfist/actions and posts a review on the pull
request. It does not gate anything.

None of the four runs for a pull request from a fork; see [Fork pull
requests](#fork-pull-requests) above.

### The merge tier

Runs only on `merge_group` and gates `Can merge`. Four jobs run.
`Build and test the merge commit` runs `make release test`, then
`make test FEATURES=qemu`, against the commit the queue has built
from the pull request and the current tip of `develop`. The smoke
tier's jobs do not run on `merge_group`.

The other three also run on `workflow_dispatch`, and `Can merge`
requires each of them. A retest of a branch dispatches them, so they
can be tried before the branch is enqueued; nothing gates on that run.

- `End to end` runs `make e2e`. It is in the merge tier because
  building ryll would add over a minute to every push; its cargo cache
  has a key prefix of its own, so that only a new ryll pin pays for
  the build, and so that the offline jobs never restore a cache the
  networked ryll build wrote.
- `Through kerbside` runs `make e2e-kerbside` (see
  [the kerbside lane](#the-kerbside-lane)), and uploads its redacted
  logs.
- `Build the wheel` runs `make wheel ARCH=x86_64` and then
  `scripts/wheel-smoke.sh` (see [the wheel](#the-wheel)), and uploads
  the wheel. Only the x86_64 wheel is built on a merge; the release
  workflow builds both.

### Gates and path filtering

Three jobs are the required status checks on `develop`:

| Gate | Runs on | Passes when |
|------|---------|-------------|
| `Can see status` | every event | always; it only proves status reporting works |
| `Can enqueue` | not `merge_group` | every smoke job succeeded or was skipped |
| `Can merge` | `merge_group` | all four merge-tier jobs succeeded or were skipped |

A `Check paths` job skips the jobs of both tiers when a pull
request, or a merge-queue entry, changes only `docs/**`, `LICENSE`
or the review state: `REVIEWS.md` and the weAudit marks under
`.vscode/` (see [Reviewing andris](#reviewing-andris)). Other
Markdown, such as `AGENTS.md`, is not skipped, since the `skillsaw`
hook lints it, and nor is `.vscode/review-scope.toml`, which decides
what is reviewed at all. The filter is applied per job and not with
a `paths-ignore:` on the trigger: a required check in a workflow
that never started never reports, and would block the merge forever.
The gates treat a skipped job as success for the same reason, and
since `Check paths` is itself a dependency of both gates, a failure
of the filter fails them.

### Other workflows

| Workflow | When | What it does |
|----------|------|--------------|
| `secret-scan.yml` | every pull request, pushes to `develop` | gitleaks over full history; not path-filtered, because a credential lands in documentation as easily as in code |
| `supply-chain.yml` | Mondays 09:00 UTC, and on demand | `cargo audit` and `cargo deny` against `develop`, so a newly published advisory is noticed without waiting for a pull request |
| `codeql-analysis.yml` | pull requests, pushes to `main` and `develop`, Tuesdays 17:00 UTC | CodeQL; skipped for changes to documentation and review state alone |
| `prune-reviews.yml` | pushes to `develop`, daily, and on demand | drops review marks whose file has changed since it was reviewed, imports marks for files identical to ones reviewed in shakenfist/development, and commits the result to `develop` as the bot; see [Reviewing andris](#reviewing-andris) |
| `release.yml` | a pushed `vX.Y.Z` tag; a manual dispatch builds and tests both wheels without publishing | checks that `ci.yml` passed on the tagged commit, builds the x86_64 and aarch64 wheels, signs the tag, creates the GitHub release and publishes to PyPI; see [releasing.md](/components/andris/releasing/) |
| `export-repo-config.yml` | nightly | exports repository settings into the repository |
| `pr-re-review.yml`, `pr-retest.yml` | comments on a pull request | the bot phrases below |

The CI jobs that compile restore the cargo download cache through
the
[`cargo-cache`](https://github.com/shakenfist/andris/blob/develop/.github/actions/cargo-cache/action.yml)
action. It must come after `actions/checkout`, whose clean step
would otherwise delete `.cargo-cache`.

### Dependency updates

Renovate does not run from a workflow in this repository. It runs
centrally, from `shakenfist/development`'s fleet runner, over every
repository in the organisation, and `renovate.json` extends that
repository's `renovate-fleet` preset, which holds the shared policy: the
schedule, the 3-day `minimumReleaseAge`, automerge off, the pre-commit
manager and SHA pins for third-party actions. [The Renovate
audit](https://github.com/shakenfist/development/blob/main/docs/audits/renovate.md)
describes the runner, its cadence and the preset. `renovate.json`
carries nothing beyond the preset. Do not add a per-repository Renovate
workflow back: two Renovate instances over one repository race on branch
creation.

### The merge queue

Pull requests land through the merge queue, not by a direct merge.
The `Develop branch` ruleset requires a merge queue and requires the
three gates, `Can see status`, `Can enqueue` and `Can merge`, to
pass. The sequence is:

1. The pull request's smoke tier passes, so `Can enqueue` is green.
2. The pull request is added to the queue.
3. The queue builds a merge commit and runs `ci.yml` on
   `merge_group`. `Build and test the merge commit`, `End to end`,
   `Through kerbside`, `Build the wheel` and `Can merge` run against
   it.
4. If they pass, the queue merges. If not, the pull request is
   ejected and the failure is in the `merge_group` run's log.

A failure on the merge tier is not necessarily the pull request's
fault: a flaky runner can cause one, so re-enqueue before assuming
otherwise. A semantic conflict with something merged to `develop`
since the smoke tier ran fails it too, and needs a rebase.

The queue's `ci.yml` run on the commit it merges is the CI result a
release requires: the release workflow refuses to publish a commit
that has none (see [releasing.md](/components/andris/releasing/#the-ci-gate)). So a
change merged around the queue, by an administrator bypassing it,
cannot be released until a later commit has gone through the queue.

The queue builds one entry at a time (`max_entries_to_build: 1` in the
`Develop branch` ruleset). The merge tier's concurrency groups depend
on that: a queue run shares a group with whatever the queue builds
next, so that a superseded run is cancelled. Raising the setting would
make each entry cancel the one ahead of it, so revisit those groups
first.

## Retesting and re-reviewing a pull request

Comment on the pull request with one of these phrases. The comment
must contain the phrase `@shakenfist-bot` followed by the words:

| Comment | Effect |
|---------|--------|
| `@shakenfist-bot please retest` | dispatches `ci.yml` on the pull request's branch, which runs the smoke tier and the end-to-end test again; the repository variable `RETEST_WORKFLOW` names the workflow |
| `@shakenfist-bot please re-review` | runs the automated reviewer again over the pull request, even if it has already reviewed this head |

Only a user with write or admin permission on the repository may use
them, the comment must not come from a bot, and the pull request
must come from a branch in this repository: requests on fork pull
requests are refused. The bot reacts to the comment with a rocket
when it accepts it. A retest posts a comment linking the workflow
runs, or a comment saying it could not dispatch.

When a job fails for a reason unrelated to the change, such as a
runner outage, re-running the failed job from the Actions tab is
cheaper than a full retest.

## Reviewing andris

Andris is in the Shaken Fist ecosystem's review tracking, which
records which files a person has read and when. The mechanism is
described in
[development's code-review-tracking.md](https://github.com/shakenfist/development/blob/main/docs/code-review-tracking.md).
The files in scope are listed in `.vscode/review-scope.toml`, and
`REVIEWS.md` is generated from the review state, never edited by hand.

`./tools/review-tracking.sh next` offers the next unreviewed in-scope
file: the top-level documents first, then source and tests in path
order. [The reading guide](/components/andris/reading-guide/) says what each file is for
and what to look at. Review sessions land as pull requests
from a `reviews` branch. The `review-coverage` audit keeps an issue
open while five or more in-scope files need review.
