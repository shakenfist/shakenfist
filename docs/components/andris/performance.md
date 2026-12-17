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
  repaints a large area 25 times a second costs ten times what a
  desktop at one or two frames a second does.
* Each client adds roughly 7 to 10 MB of resident memory.
* A real desktop is mostly a draws-only desktop. Over 400 metrics
  intervals on one real desktop no video stream was created even once.
  Video streams matter for watching video, not for typing and reading.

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

The marginal cost of a client is about 2 points at the headline, about
2.5 points at 256x192, about 6 at 320x240 and between 12 and 17 at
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

## Method

Everything is `scripts/client-cost.sh`, run through `make client-cost`
from a checkout. It builds the release binary and a headless `ryll`,
and runs inside the devcontainer, which has the Xvfb, PulseAudio and
`python3-xlib` it needs. Options go in `CLIENT_COST_ARGS`; the runs
above were:

    make client-cost CLIENT_COST_ARGS="--video 128x96 --fps 2"
    make client-cost CLIENT_COST_ARGS="--video 160x120 --fps 3 --duration 40"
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
  to 2 points of a core a client, and RSS of about 10 MB a client.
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
