# Performance

What it costs andris to serve a SPICE client, measured rather than
estimated: how much CPU, memory and bandwidth each additional client
adds, how that depends on how much of the desktop is changing, and how
to use the figures to choose `--max-clients`.

## The short version

* On a real, quiet desktop a client costs about **1 to 2 points of one
  core**, and a second and third client are no more expensive than the
  first. Three clients on one desktop took about 5% of a core.
* The cost of a client tracks **how much the desktop changes**, not the
  number of clients and not which encoder is in use. A desktop that
  repaints 640x480 25 times a second costs 5.6 to 7.6 times the total CPU
  of one repainting 128x96 twice a second (5.6 times at one client,
  7.6 at three), and each client it adds costs eight to eleven times as
  much: 13 to 17 points of a core against 1.6.
* Each client adds roughly 4 to 10 MB of resident memory on a quiet or
  modest desktop, and 12 to 14 MB at 640x480 at 25 frames a second.
* A real desktop is mostly a draws-only desktop. Over 400 metrics
  intervals on one real desktop no video stream was created even once.
  Video streams matter for watching video, not for typing and reading.
* A session watching a **still** desktop still costs **about three
  points of one core**, and about nine tenths of that is the capture
  of the desktop's audio, not the scrub. With `--no-audio` the same
  session costs a third of a point. See [A still desktop, and a
  scrolling one](#a-still-desktop-and-a-scrolling-one).
* A **scrolling full-screen terminal** runs at whatever
  `--frame-interval-ms` allows: a frame under 30 a second at the 33 ms
  default, and 47 at the 20 ms minimum on a 1024x768 desktop. At
  2212x1308 the pipeline itself becomes the limit at about 40.

## Reading the figures: wall time, not CPU

**The `capture` and `encode` figures, and everything computed from
them (including the "ceiling" below), are wall time spent inside the
call, not CPU time.** Capture waits on the X server, and while it
waits it burns no CPU. On the real desktop below, three sessions'
capture wall time came to 6.9% of a core, which is *more* than the
whole process's CPU, 5.4% of a core. A ceiling computed from capture
time is therefore an upper bound on the wall time a shared capture
could remove from andris's blocking thread pool, and a looser upper
bound on the CPU it could save. Do not read it as a CPU saving.

The process CPU figure (`process cpu`, in the [metrics
line](/components/andris/running/#the-session-summary)) is real CPU: andris reads its own
`utime` and `stime` from `/proc/self/stat`. In every pass the rig reads the
same two fields for the same process from outside and fails the pass
if the two disagree. That is a check on the interval arithmetic and
on which process was measured, not an independent source, since both
readings come from the same place.

## What a real desktop does

A second andris exported a real desktop read-only (2032x1344, one
client) and its metrics were read back over 400 intervals of six hours
of ordinary use:

| | median | mean | min | max |
|---|---|---|---|---|
| frames a second | 1.4 | 2.7 | 1.3 | 21.5 |
| capture, mean a pass | 0.7 ms | 0.7 ms | 0.5 ms | 1.5 ms |
| encode, mean a pass | 0.2 ms | 0.3 ms | 0.1 ms | 1.4 ms |
| display bandwidth | 53 kbit/s | 140 kbit/s | 45 kbit/s | 2535 kbit/s |

No video stream was created in any of the 400 intervals.

Then three headless clients watched the same desktop for 45 seconds
(twelve intervals), while it was busier than its median, at about
10.9 frames a second:

* capture a session: 165 to 266 ms an interval, median about 230 ms
* encode a session: 76 to 93 ms an interval
* process CPU: 5.2 to 5.6% of a core; RSS 91 MB; no streams, no refreshes
* the three sessions' capture wall time was 6.9% of a core, above the
  process's own 5.4% of CPU (see above)

Against roughly 3% of a core recorded earlier for one client on that
desktop, three clients work out at about 1.2 points of a core more
per client. Treat that loosely: the 3% was measured from a different
release at a different screen size over eleven hours of mixed
activity, so it is not like for like. The rig's headline below, where
one, two and three clients were measured the same way in the same
minutes, is the controlled figure at about 1.6 points a client, and
the agreement between the two is the useful part.

This is the only measurement on a real desktop. It is a single
operator's desktop over one afternoon and is not a benchmark: the
rig below exists because that desktop cannot be held still.

## The rig

The rig's numbers come from **a fixed-geometry Xvfb and a synthetic
picture**, not from a real desktop. They show how cost scales and
whether a client costs the same as the one before it. They do not
predict what any particular desktop will cost.

### Machine and conditions

| | |
|---|---|
| CPU | AMD Ryzen 7 8845HS w/ Radeon 780M Graphics |
| Cores | 16 (logical) |
| Kernel | Linux 6.12.118+deb13-amd64 |
| Date | 2026-12-11 |
| Build | release, as `make client-cost` builds it, run in the devcontainer |
| Xvfb geometry | 1024x768 |
| Workload | `draws`: every client given `--no-h264`, so nothing can stream |
| Headline picture | 128x96 at 2 frames a second |
| Warm-up | 20 s, discarded |
| Window | 60 s a pass (six metrics intervals a session) |
| Clients | 1, 2 and 3, one pass each, in that order, `--max-clients 3` |

The machine was otherwise doing other work during the runs, as a
workstation does. Treat differences of a few tenths of a point as noise;
the spread below is the guide to how much.

### Headline: a picture near a real desktop

The headline picture is chosen to put the rig near the real desktop's
median, not at a default. A 128x96 picture repainted twice a second
sends about 62 kbit/s a client (the real desktop's median is 53) at
about 2 frames a second (1.4). The rig's default, 640x480 at
25 frames a second, sends about 15,800 kbit/s, three hundred times the
real median, and describes nothing anyone runs.

Three independent runs, each a full 1, 2, 3 client sequence. Each cell
is the mean of the three runs with the range in brackets.

| clients | CPU (% of a core) | RSS (MB) | display (kbit/s) | capture a session over the window (ms) | encode a session over the window (ms) |
|---|---|---|---|---|---|
| 1 | 2.7 (2.3 to 3.0) | 19 to 20 | 62 | 187 (155 to 211) | 61 (57 to 63) |
| 2 | 4.8 (4.7 to 4.9) | 29 | 125 | 208 (207 to 210) | 59 (58 to 62) |
| 3 | 5.9 (5.4 to 6.6) | 33 to 36 | 187 to 214 | 181 (163 to 210) | 56 (52 to 59) |

The marginal cost, from the difference between passes:

| step | CPU (points of a core) | RSS (MB) | display (kbit/s) |
|---|---|---|---|
| 1 to 2 clients | +2.1 (1.9 to 2.4) | +9 to +10 | +63 |
| 2 to 3 clients | +1.1 (0.6 to 1.6) | +4 to +7 | +62 to +89 |

So a client costs about 1.6 points of a core on average over the two
steps, with the individual figures anywhere from 0.6 to 2.4. That
matches the real desktop's 1.2 points a client. A single sample of
either step would have been misleading: the 2-to-3 step ranged almost
threefold between runs.

The ceiling on what a shared capture could save (see below), at three
clients, wall time:

| run | each session's capture over 60 s | ceiling |
|---|---|---|
| 1 | 210 ms | 0.70% of a core |
| 2 | 163 ms | 0.54% of a core |
| 3 | 170 ms | 0.57% of a core |

The ceiling is a figure of **wall time**, not CPU. It is well under any
level an operator would act on, and it is at most a looser bound on
the CPU involved.

Andris therefore captures the screen separately for each client rather
than once for all of them: on the evidence above the duplication is too
small to be worth removing, and sharing the capture remains unbuilt.

### The curve: cost follows change, not client count

The same rig at busier pictures. One run each (the headline's three
runs are the measure of how far one sample can be trusted: roughly
plus or minus half a point at low load), a 40 s window rather than 60 s,
and the same 20 s warm-up. Values are for 1, 2 and 3 clients.

| picture | display, 1 client (kbit/s) | CPU 1 / 2 / 3 clients (% of a core) | RSS 1 / 2 / 3 (MB) | capture a session at 3 clients (ms in 40 s) | ceiling at 3 clients (wall time) |
|---|---|---|---|---|---|
| 128x96 at 2 fps (headline, 60 s, mean of 3) | 62 | 2.7 / 4.8 / 5.9 | 20 / 29 / 35 | 181 | 0.60% |
| 160x120 at 3 fps | 168 | 1.9 / 4.1 / 7.2 | 20 / 27 / 36 | 157 | 0.78% |
| 256x192 at 5 fps | 528 | 3.5 / 6.0 / 8.5 | 20 / 30 / 37 | 235 | 1.18% |
| 320x240 at 25 fps | 4,059 | 7.6 / 14.0 / 19.4 | 21 / 30 / 39 | 808 | 4.04% |
| 640x480 at 25 fps | 15,828 | 15.1 / 27.7 / 44.8 | 29 / 41 / 55 | 1214 | 6.07% |

The marginal cost of a client is about 1.6 points at the headline,
about 2.5 points at 256x192, about 6 at 320x240 and 13 to 17 at
640x480. It rises with the bandwidth the picture generates, and a
client at each size costs roughly the same as the one before it. The
ceiling rises the same way, because capture and encode are both
proportional to how much changes. The 160x120 row's marginal cost
(2.2, then 3.1) is noisier than its neighbours' and is one sample; do
not read a trend into it.

The ceilings at the busiest two pictures are above 4% of a core of wall
time. They describe a desktop that repaints a tenth to two-fifths of the
screen 25 times a second, continuously. The real desktop's median is
about 1.4 frames a second.

### Contrast: the video stream path

One run, 640x480 at 25 fps, with the rig's `--workload stream`: every
session streaming H.264 with no draws. **This is a contrast, not a
representation of a real desktop, which did not stream once in 400
intervals.**

| clients | CPU (% of a core) | RSS (MB) | display (kbit/s) | capture a session in 40 s (ms) | stream encode a session (ms) |
|---|---|---|---|---|---|
| 1 | 14.5 | 41 | 958 | 971 | 1886 |
| 2 | 26.2 | 64 | 1917 | 1054 | 2011 |
| 3 | 36.2 | 88 | 2894 | 1204 | 2091 |

Streaming sends about a sixteenth of the bandwidth of draws for the same
picture (958 kbit/s a client against 15,828) and costs about the
same CPU a client (a marginal 10 to 12 points, against 13 to 17), and
roughly doubles the memory a client adds (23 to 24 MB, against 12 to 14).
Its ceiling at three clients, 6.02% of a core of wall time, is about the
same as the draws path's at that picture.

### A still desktop, and a scrolling one

The two figures above are about *additional* clients on a changing
desktop. Two other questions need a second rig, `scripts/desktop-cost.sh`
behind `make desktop-cost`: what one session costs when nothing on the
desktop is changing, and how fast a full-screen terminal can be made to
scroll. It starts its own Xvfb, one andris and one headless `ryll`, and
never touches a display it did not start.

| | |
|---|---|
| CPU | AMD Ryzen 7 8845HS w/ Radeon 780M Graphics |
| Cores | 16 (logical) |
| Kernel | Linux 6.12.121+deb13-amd64 |
| Date | 2026-12-17 |
| Build | release, as `make desktop-cost` builds it, run in the devcontainer |
| Versions | andris 0.2.0, ryll 0.3.0 (01016f0f) |
| Xvfb geometry | 2212x1308 and 1024x768, six runs at each |
| Window | 120 s a pass, after a 20 s warm-up that is discarded |
| Clients | one, and the still figure is a figure about that one |
| Scroll workload | `scripts/e2e-scroll.py`: a full-screen `xterm`, 245x87 cells at 2212x1308 and 113x51 at 1024x768, written 60 lines a second |

Both geometries are the rig's own statement rather than inherited.
2212x1308 is the development host's session size; 1024x768 is the
geometry everything above was measured at, and is here so the two sets
of figures can be read together.

The machine was quiet, and the rig is the thing that says so rather
than the person who ran it. It samples how many cores are idle every
five seconds while a window is open and refuses the pass below
`--min-idle-cores`, because a busy machine does not inflate andris's
figure but starves it: andris waits for a core, takes less time than
its work wanted, and the window reads low. Across the sixty passes
behind the figures below, nothing was refused, and the fewest cores
idle at any sample in any window was 9.3 of 16.

#### A still desktop: three points of a core, and nine tenths of it sound

A still desktop is one client watching, no workload and no input, and it
is not a desktop that costs nothing. Andris logs no metrics line for an
interval in which it sent nothing, so there is no line to read: the
figure is andris's whole process, read from `/proc` at each end of the
window and from nowhere else. Each pass is checked for stillness --
andris marked no frame at all in any of the thirty-six still windows
behind the table below.

"Sound on" is the shipped configuration, where the client's playback
channel is open on the run's own silent null sink. `--no-audio` offers
no playback channel at all.

| geometry | sound | scrub period | CPU over the window, % of one core, six runs |
|---|---|---|---|
| 2212x1308 | on | 4 s, the default | 2.56 to 3.05, median 2.94 |
| 2212x1308 | on | 60 s | 2.08 to 2.82, median 2.63 |
| 2212x1308 | `--no-audio` | 4 s | 0.25 to 0.36, median 0.33 |
| 1024x768 | on | 4 s, the default | 2.03 to 2.97, median 2.87 |
| 1024x768 | on | 60 s | 2.12 to 2.71, median 2.66 |
| 1024x768 | `--no-audio` | 4 s | 0.22 to 0.27, median 0.27 |

**In the shipped configuration a session watching a still desktop cost
about three points of one core -- a median of 2.94% at 2212x1308 and
2.87% at 1024x768, and over 2% in every one of the twelve windows.**
Started `--no-audio` the same session cost about a third of a point,
and the whole of the difference is the capture of a silent sink.

Three terms make up that floor:

* **The sound capture is about nine tenths of it.** Starting andris
  `--no-audio` took the floor to 0.25 to 0.36% of a core at 2212x1308
  and 0.22 to 0.27% at 1024x768: 88 to 90% of the floor gone at the
  first and 89 to 91% at the second. Nothing was playing. This is what
  it costs to capture a sink that is silent, for as long as a client
  holds a playback channel open.
* **The scrub is about a tenth.** Stretching its period from 4 s to
  60 s took 0.21 to 0.48 points off at 2212x1308, in all six runs. That
  agrees with the bound the `--no-audio` pass puts on it: the whole
  non-audio floor is 0.25 to 0.36 points, so a scrub of about 0.3
  accounts for nearly all of it.
* **What is neither** -- the session's channels and the display loop's
  own tick -- is what remains, a few hundredths of a point.

Geometry barely shows in the floor, which is what the decomposition
predicts: nearly three times the pixels moved the median by 0.07 points
with sound on, and left the term that dominates untouched.

Two cautions on reading the table. At 1024x768 the scrub subtraction
does not work: two of the six runs there reported a *lower* figure at
the 4 s period than at the 60 s one, and those same two runs are the
2.03 and the 2.10 that make that row's range so much wider than the
others. Nothing in the machine's own readings distinguishes them -- the
window was as quiet as the rest -- so the figure is reported as it came
out rather than explained. And a difference of a few hundredths of a
point is below what one window resolves either way.

The operational consequence is that on a still desktop
`--scrub-period` is not the knob. What a session watching a still
desktop mostly costs is the audio capture, and the only thing that
removes it is not capturing audio.

#### A scrolling terminal: the cap, until the geometry takes over

The frame rate is read at the far end, where a frame rate is what
somebody sees: `ryll` counts the `MARK` that ends each frame, and the
rate is the difference between two polls of its control socket over the
time between them. `--frame-interval-ms` caps that rate, so the scroll
is measured at the shipped default of 33 ms and at the 20 ms minimum
andris accepts.

The display column is the rig's `display (kbit/s)` figure converted to
Mbit/s, so a re-run's column is a thousand times the one here.

| geometry | frame cap | the cap in fps | fps at the client, six runs | CPU (% of a core) | display (Mbit/s) |
|---|---|---|---|---|---|
| 2212x1308 | 33 ms | 30.3 | 28.86 to 29.30, median 29.29 | 51.3 to 52.7 | 324 to 329 |
| 2212x1308 | 20 ms | 50.0 | 40.02 to 41.35, median 40.57 | 71.3 to 72.8 | 449 to 464 |
| 1024x768 | 33 ms | 30.3 | 29.14 to 29.32, median 29.22 | 20.7 to 22.6 | 87 |
| 1024x768 | 20 ms | 50.0 | 47.09 to 47.49, median 47.40 | 29.5 to 33.8 | 140 to 141 |

**At the shipped 33 ms cap a scrolling full-screen terminal reached 28.9
to 29.3 frames a second at both geometries: a frame short of the cap's
own ceiling of 30.3, and under 30 in every one of the twelve runs.** At
the 20 ms cap it reached 47.1 to 47.5 at 1024x768 and 40.0 to 41.4 at
2212x1308, well over 30 at both. So the pipeline carries a scrolling
full-screen terminal faster than 30 frames a second, and the default cap
is what holds it just under.

At 1024x768 the 20 ms figure is 95% of the cap's ceiling, so the cap is
still the limit. At 2212x1308 it is 81%, and the terminal is scrolling
nearly three times as many pixels at 72% of a core: there the pipeline
itself is the limit, at about 40 frames a second, not the interval.

The workload sets its own rate -- a terminal asked to scroll faster
than it can draw coalesces, and the measurement becomes a measurement
of the terminal. The rig asked for 60 lines a second, got 60.00 in
every pass, and checks in each pass that the frame rate it measured is
nearer the cap than the line rate; it was, in all twenty-four.

#### The two frame-rate readings agreed to a hundredth of a frame

`ryll`'s `marks_received` and andris's own `fps` field count the same
`MARK` messages, at the receiving and the sending end. **Across all
twenty-four scroll passes they were never more than 0.01 frames a
second apart.** What that establishes is that the link dropped nothing
and that the rig measured the desktop rather than the client or the
network; it is not a second, independent measurement of how fast the
desktop refreshed, since both counts are of the same messages. The rig
treats a disagreement beyond 2 frames or 15%, whichever is larger, as a
failed pass rather than a figure to average, and the same shape of
check holds andris's own CPU reading to `/proc`.

#### Running it again

`make desktop-cost` builds the release binary and a headless `ryll` and
runs in the devcontainer, which has the Xvfb, PulseAudio and `xterm` it
needs. It is local only and never runs in CI, because CPU figures from
a shared runner are noise. The runs above were:

    make desktop-cost DESKTOP_COST_ARGS="--geometry 2212x1308 --duration 120"
    make desktop-cost DESKTOP_COST_ARGS="--geometry 1024x768 --duration 120"

Each invocation takes about twelve minutes and does all five passes --
three still, two scroll -- printing a table for each workload with the
geometry, the window, the scrub period and the cap beside every figure,
and the idle cores it saw beside each of those. Run it more than once:
the still figure moves by a few tenths of a point between runs even on
a quiet machine, and at 1024x768 two runs in six moved by most of a
point for no reason the rig could see. If a pass is refused for the
machine being busy, quieten the machine rather than lowering
`--min-idle-cores`: the threshold is what makes the figure comparable
with the ones above.

#### The operator pass: the same two figures on the real path

Everything above is an Xvfb, a synthetic workload and a client on
loopback. The case the project actually promises is a real desktop
watched from another machine over the LAN, and the two differ in the X
server, the window manager, the content and the network. So the figures
are also taken by hand on that path, and this is the procedure, written
down so that a pass which went wrong can be told from a figure that
came in low, and so that it can be repeated after a change.

On the development host the desktop is an xrdp session on `:20` and
andris runs as the user unit `andris@20.service`. Substitute the
display number elsewhere.

**1. Record the conditions.** The session's size is set by whichever
client resized it last, so read it rather than assuming:

    DISPLAY=:20 xdpyinfo | grep dimensions
    systemctl --user show andris@20 -p ActiveEnterTimestamp -p ExecMainStartTimestamp
    uptime

**2. The still figure.** Connect the client, leave the desktop
untouched -- no typing, no mouse, no window with a clock or a blinking
cursor in view -- and read the unit's own CPU accounting across two
minutes:

    u=andris@20
    a=$(systemctl --user show -P CPUUsageNSec $u); t0=$(date +%s)
    sleep 120
    b=$(systemctl --user show -P CPUUsageNSec $u); t1=$(date +%s)
    awk -v a="$a" -v b="$b" -v s="$((t1 - t0))" \
        'BEGIN { printf "%.2f%% of a core over %ds\n", (b - a) / 1e9 / s * 100, s }'

`CPUUsageNSec` counts from the unit's current start, so check
`ActiveEnterTimestamp` has not moved between the two reads: a restart
in the middle makes the difference meaningless rather than wrong-looking.

**3. The scroll figure.** With the client still connected and its
window at the session's full size, run the same workload the rig uses,
at the geometry step 1 reported:

    DISPLAY=:20 timeout 150 scripts/e2e-scroll.py --geometry 2176x1360 --rate 60 --duration 120

The host being measured needs `xterm` and `xfonts-base` (the `9x15` bitmap
font the terminal's cell size depends on). Without xterm the script exits
before writing anything, which looks like a rig fault and is a missing
package. Without the font xterm substitutes a smaller one; the script reads
xterm's own complaint from its stderr and refuses, because a terminal that
no longer fills the screen would record a flattering figure.

It prints `READY` and then writes, and prints `STOPPED lines=... rate=...`
when the duration is up. While it is writing, read the frame rate from
`ryll`'s own display, which counts the marks it received -- the same
measure as the rig's `fps at the client` column. Record the rate it
settles on, not its first second, and record the `rate=` the workload
reports: a line rate under the 60 it was asked for means the terminal,
not andris, was the limit, and the pass is not a frame-rate figure.

The `timeout` is not belt and braces. After it stops writing the script
idles with the terminal still on screen, by design and because the rig
needs it: the rig closes its measurement window first and the terminal
afterwards, so that quieting the desktop cannot move a figure it has
already taken. Run by hand that leaves a dead terminal in front of you
until the script is sent SIGTERM or SIGINT, so either wrap it as above
or press Ctrl-C once you have the reading.

Take the scroll at the shipped cap and again with andris started
`--frame-interval-ms 20`, as the rig does, since the default cap is
itself below 30 frames a second only by a hair's breadth.

**What it reported, 2026-12-17.** The development host's session at
2176x1360, watched by `ryll` on a laptop across the LAN, andris running
as the user unit with no option touching audio or the frame cap:

| | operator pass | the rig, 2212x1308 |
|---|---|---|
| Still, % of one core | 4.77 over 120 s | 2.56 to 3.05 |
| Scroll, fps at the client | 29.3 | 28.86 to 29.30 |
| Scroll, fps andris sent | 28.9 to 29.3 | 28.86 to 29.30 |
| Workload's own line rate | 60.00 of 60 asked | 60.00 |

**The frame rate agrees, and that is the result the rig could not
produce for itself.** Its own two readings are of the same `MARK`
messages over a loopback socket, so their agreement says nothing about
delivery. Here the client's displayed rate, 29.3, sits inside the range
andris's metrics line reported sending, 28.9 to 29.3, across a real
network to a real client: the link delivered what the desktop produced,
and the rig's frame-rate figures can be read as figures about the real
path. The first attempt was discarded because the client's displayed
rate did not settle; the second settled within a few seconds and held.

**The still figure does not agree, and the reason is in the journal
rather than in the rig.** A real session is not still in the sense the
rig means. With nobody touching this one, its metrics line reports no
frames at all on the draws path but a video stream ticking over at
about 1.3 frames a second, which the rig's still pass would refuse as a
desktop that was not still: stream frames carry no `MARK`, but any
interval that sent frames logs a metrics line, and the pass fails on
one. So 4.77% is what a real, unattended desktop costs, and 2.56 to 3.05% is what a genuinely static one costs; the
difference is a stream nobody asked for rather than a rig that
mispredicts. Both are over the 2% of one core the
[master plan](/components/andris/plans/PLAN-x11-desktop/)'s success criterion asked for,
and the open playback capture described in
[#192](https://github.com/shakenfist/andris/issues/192) is the largest
single term in both.

**4. Record it**, with the geometry, the client, the network between
them and the date, beside the rig's figures here. Where the operator
pass and the rig disagree, the operator pass is the figure that counts:
it is the case the criteria are about, and a rig that does not predict
it needs that noted under *Limits of these figures*.

## Method

Everything except the still and scrolling figures is
`scripts/client-cost.sh`, run through `make client-cost`
from a checkout. It builds the release binary and a headless `ryll`,
and runs inside the devcontainer, which has the Xvfb, PulseAudio and
`python3-xlib` it needs. Options go in `CLIENT_COST_ARGS`; the runs
above were:

    make client-cost CLIENT_COST_ARGS="--video 128x96 --fps 2"
    make client-cost CLIENT_COST_ARGS="--video 160x120 --fps 3 --duration 40"
    make client-cost CLIENT_COST_ARGS="--video 256x192 --fps 5 --duration 40"
    make client-cost CLIENT_COST_ARGS="--video 320x240 --fps 25 --duration 40"
    make client-cost CLIENT_COST_ARGS="--video 640x480 --fps 25 --duration 40"
    make client-cost CLIENT_COST_ARGS="--workload stream --video 640x480 --fps 25 --duration 40"

For each client count in turn it starts its own Xvfb, a sound server
with a null sink, and a fresh andris with `--max-clients 3`, and paints
a moving picture on the desktop at a fixed rate, whatever is connected.
Because the workload drives the desktop rather than the clients, the
passes do the same work and the difference between them is the cost of
the clients. It then starts N headless ryll clients and:

1. waits for andris itself to report exactly N live sessions (a count
   of ryll processes is not enough, since ryll can leave a second
   connection behind on reconnect);
2. waits for every session to show the workload's path for a whole
   metrics interval, and discards the warm-up;
3. measures a window of whole 10 s metrics intervals from andris's own
   metrics lines: process CPU, RSS, the display bandwidth, and each
   session's capture and encode totals;
4. checks that andris's CPU figure agrees with `/proc` for the same
   pid, that every session stayed on the path and that their
   bandwidths agree within 1.5x.

A pass that fails any of these is reported as failed and the run exits
non-zero; it is not averaged. The `draws` workload gives every client
`--no-h264`, because which encoder a session lands on otherwise depends
on contention, and mixing the two in one table reports the price of an
encoder as the price of a client. Run it three or more times: single
samples of the marginal cost varied by a factor of three here.

The marginal cost of a client is the difference between consecutive
passes. Andris cannot attribute CPU to one session, because sessions
share one runtime and capture runs on a shared thread pool, so
subtraction is the only way to get it.

The "ceiling" is `(N - 1) x per-session capture time` for N clients,
as a share of one core, and is the most a capture shared between
sessions could save, since encoding cannot be shared (each client's
copy of the screen diverges by when it joined and how far behind it
is). It is wall time, as described above.

The rig never touches a display it did not start: `DISPLAY`,
`XAUTHORITY` and `PULSE_SERVER` are dropped before anything runs.

## Choosing `--max-clients`

* **Start from how much changes on your desktop, not how many
  clients.** On a desktop of typing, reading and browsing, plan on 1
  to 2 points of a core a client, and RSS of about 4 to 10 MB a client.
  On one that regularly repaints much of the screen, plan on the curve
  above: several points a client at modest rates, tens at 25 frames a
  second over a large area.
* **Measure your own desktop.** The `fps`, `display`, `process cpu`
  and `clients` fields on the
  [metrics line](/components/andris/running/#the-session-summary) give you the same numbers from the live process. Compare a quiet minute
  with a busy one, and divide the CPU difference between a busy minute
  with one client and with several.
* **The cap is a safety limit, not a tuning knob.** The default of 3
  costs a few points of a core on a typical desktop. Raising it costs
  roughly that much for each client actually connected, and clients that
  are not connected cost nothing. The risk of a higher cap is a busy
  desktop with many viewers, where each viewer costs what the curve
  says; size the cap against the busy case.
* If the CPU is too high at a given cap, raising
  `--frame-interval-ms` lowers the frame rate and with it the CPU;
  see [High CPU use](/components/andris/running/#high-cpu-use). How much it saves was
  not measured here -- the rig varied the picture and the frame rate
  together, never the frame rate alone -- so try it and read the
  metrics line.

## Limits of these figures

* The rig is a fixed-geometry Xvfb (1024x768) with a synthetic
  moving picture on a single machine. A real desktop differs in
  geometry, in what changes and in X server speed, and the capture
  cost in particular depends on the X server.
* The real-desktop figures are one desktop, one operator, one afternoon.
* The ceiling is wall time, not CPU (above).
* Curve points beyond the headline are one run each.
* A busy workstation adds noise; the headline spread shows how much.
* The still figure moves by a few tenths of a point between windows
  even on a quiet machine, and at 1024x768 two runs in six moved by
  most of a point with nothing in the machine's own readings to
  explain it. A difference of a few hundredths of a point between two
  still passes is below what this resolves.
* An earlier series of these figures was taken on a machine that was
  not as quiet as it looked, and read 30 to 60% low in the windows
  that were contended. The idle-core check exists because of it, and
  every still figure here was taken with it in force.
* The rig's still figure is for a desktop that is genuinely static,
  which a real session is not: the one the operator pass measured was
  streaming about 1.3 frames a second with nobody at it, and cost 4.77%
  of a core against the rig's 2.56 to 3.05%. Read the rig's figure as
  the floor for a session doing nothing at all rather than as a
  prediction of an unattended desktop.
* The scrolling terminal is an `xterm` on an Xvfb under software
  rendering, written to at a fixed rate. A real terminal on a real
  desktop differs in how much of each row changes and in how fast the
  X server can draw it.
