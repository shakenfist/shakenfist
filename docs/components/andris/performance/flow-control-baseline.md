# Flow-control baseline on a shaped link

How andris behaves when the link between it and a client has a long
round trip and a narrow pipe, measured with the shaped-link rig from the
[kerbside](https://github.com/shakenfist/kerbside) repository. This page
is the runbook: it says how to build every input, how to run the rig, how
to read andris's own figures out of a run, and what each run recorded.

The rig is driven from a kerbside checkout rather than copied here. It
depends on kerbside's `tools/direct-qemu/` for TLS material and the mock
control plane, so a copy would not stand alone and would drift from the
kerbside figures this page is meant to be comparable with.

## What the rig does

`tools/shaped-link/run-matrix.sh` re-executes itself inside an
unprivileged user and network namespace. It starts qemu with a guest that
draws on a timer and reacts to key presses, kerbside's mock control
plane, a kerbside-proxy, and, for the helper display, andris attached to
qemu's D-Bus display through its QMP socket. A headless ryll client in a
second network namespace connects through the proxy. Only the veth pair
between the client and the proxy is shaped, with netem delay and rate in
both directions:

```
ryll --(veth, shaped)--> kerbside-proxy --(loopback)--> andris --(D-Bus)--> qemu
```

The measurement is keypress-to-draw latency: ryll presses a key, and the
rig times how long the guest's response takes to appear in ryll's
display. Each case presses 40 keys. The header comment of
`run-matrix.sh` documents every input variable.

## Host and versions

Everything here can move the figures.

| Item | Value |
|---|---|
| Date | 2026-12-11 |
| Host | kasm: 16 CPUs (AMD), 28 GiB, Debian 13, kernel 6.12.118+deb13-amd64, KVM available |
| qemu | 10.0.13 (Debian 1:10.0.13+ds-0+deb13u1), accel kvm |
| Docker | 29.9.3 |
| kerbside | `83cb949` (`develop`) |
| andris | `3cd90ad` (the flow-control branch: `develop` at `1e473f9` plus the ack-window wait counter and the session parser); reports `andris 0.2.0`. This is the binary the matrix measures. Its wait counter was the first, incomplete version: see the note under *Read the results* |
| andris, control only | `440b782`, the commit the October measurements used, an ancestor of `develop`; reports `andris 0.1.0`. Built into its own directory and used for one control cell, never for the matrix |
| ryll | `0d140b3` with `ryll-surface-drawn-rect.patch` applied, as `build-ryll.sh` pins it. This is not the ryll that andris's `Cargo.lock` pins |
| kerbside-proxy | built from the kerbside checkout above (`kerbside-proxy 0.9.1.dev86`) |
| kerbside-proxy, control only | built from kerbside `177fb7e`, the sha the October measurements used, in a scratch clone. Used for one control cell, never for the matrix |
| Python mock control plane | Python 3.13 venv, `grpcio` 1.85.4, `protobuf` 7.36.2, kerbside `0.9.1.dev83+g83cb949` |
| Guest | the host's own kernel, `/boot/vmlinuz-6.12.118+deb13-amd64`, with `keydraw` as `/init` |
| Congestion control | the kernel default, cubic |

The rig writes the same facts for each run to `host.txt` in the results
directory.

## Build the inputs

Set a scratch directory and the kerbside checkout, then build five
things. Nothing needs a Rust toolchain on the host: the Rust builds run in
Docker.

```
SCRATCH=/path/to/scratch
KERBSIDE=/path/to/kerbside          # a checkout at 83cb949
GUEST="$SCRATCH/guest"              # where step 1 below puts the guest
mkdir -p "$SCRATCH"
cd "$KERBSIDE"
```

1. **The guest** (kernel plus initrd, seconds):

   ```
   tools/shaped-link/build-guest.sh "$SCRATCH/guest"
   ```

2. **ryll** (clones, patches and builds in the `ryll-dev` image):

   ```
   tools/shaped-link/build-ryll.sh "$SCRATCH/ryll"
   ```

   The binary is `$SCRATCH/ryll/ryll/target/release/ryll`.

3. **andris**, from a sha, never a branch name. The script fetches heads
   into `refs/remotes/origin/*`, so a bare branch name is ambiguous:

   ```
   ANDRIS_REF=<the sha to measure> tools/shaped-link/build-andris.sh "$SCRATCH/andris"
   ```

   Put the sha you mean there. Each run recorded below names the one it
   built, and they differ: following this runbook with another run's sha
   measures that run's code rather than yours. Reproducing the
   2026-12-16 figures with the 2026-12-11 run's sha, say, measures a
   build from before the byte budget existed.

   `ANDRIS_SRC` defaults to `../andris` beside the kerbside checkout. The
   script prints `[build-andris] andris <sha>`, which is the sha to
   record. The binary is `$SCRATCH/andris/andris/target/release/andris`.

4. **kerbside-proxy** (builds in kerbside's own container image):

   ```
   make -C rust/kerbside-proxy release
   ```

   The binary is `rust/kerbside-proxy/target/release/kerbside-proxy` in
   the kerbside checkout.

5. **The mock control plane's Python**. Debian forbids installing into
   the system Python, so use a venv, and install kerbside non-editable so
   the checkout gains no build artefacts:

   ```
   python3 -m venv "$SCRATCH/venv"
   "$SCRATCH/venv/bin/pip" install "$KERBSIDE" grpcio==1.85.4
   ```

   `run-matrix.sh` puts the checkout on `PYTHONPATH` as well, so the
   checkout's generated protobuf modules are the ones used.

## Run the rig

The smoke cell, one link and one repeat, takes about four minutes:

```
cd "$KERBSIDE"
WORKDIR="$SCRATCH/results" \
PROXY_BIN="$KERBSIDE/rust/kerbside-proxy/target/release/kerbside-proxy" \
RYLL_BIN="$SCRATCH/ryll/ryll/target/release/ryll" \
MOCK_PYTHON="$SCRATCH/venv/bin/python" \
ANDRIS_BIN="$SCRATCH/andris/andris/target/release/andris" \
PROFILES='80:10' ACTIVITIES='busy:30:3' \
DISPLAYS="helper:qemu-system-x86_64:helper:$SCRATCH/guest" \
CONFIGS='relay:0:0' REPEATS=1 \
timeout 45m tools/shaped-link/run-matrix.sh
```

`PROFILES` is `rtt_ms:rate_mbit`. `ACTIVITIES` is `name:fps:noise_bits`;
`heavy` is `heavy:30:8` and is not a default. The display
`streaming_video` field `helper` is what puts andris in front of qemu,
and it requires `ANDRIS_BIN`. Always run under `timeout`: stopping the
shell that started the rig does not stop qemu, ryll, the proxy or andris,
which the rig runs inside the namespace.

For the full matrix, change only `PROFILES`, `ACTIVITIES` and `REPEATS`:

```
PROFILES='20:50 80:10 80:5 150:2' \
ACTIVITIES='busy:30:3 heavy:30:8' \
CONFIGS='relay:0:0' REPEATS=2
```

with the same other variables, under `timeout 3h`. That is eight cells,
one more than the seven this page records (20 ms / 50 Mbit heavy comes
along), and takes roughly an hour and a half.

## Read the results

```
tools/shaped-link/summarise.py "$SCRATCH/results"     # in kerbside
tools/parse-andris-session.py CASE_DIR [CASE_DIR ...] # in andris
```

`summarise.py` gives the latency percentiles (`p50`, `p95`, `max`, with
the sample count and timeouts), the display rate seen by `ss` and by the
proxy, queue depths, and CPU and memory. It excludes repeats marked
`andris-died` or `setup-failed`.

`parse-andris-session.py` reads each case's `andris.log` and prints one
JSON record per case: the session-end line's `display kbit/s`, `ack lag`,
`ping`, `jpeg=`, `lz4=`, `bitmap=`, `streams created`, `server drops`,
the ack-window wait count and total (`window waits N for M ms`),
`kB written in all`, and a count of periodic metrics lines. A case in
which andris logged no session end gets `status: no-session` rather than
an error. `ping` is there so a later run can repeat this one's check
that the shaped RTT is what was asked for, and `bitmap=` so that draws
sent uncompressed can be told from LZ4 and JPEG ones, which matters on a
byte-starved link. Four things to keep in mind when reading it:

- `server drops` counts stream-rate backoff and is zero by construction
  in any cell where no stream ever starts, which is every failing cell.
  `window waits` is the figure for time spent waiting on the client's
  ack window: how many times andris had to wait, and for how long in
  all.
- **The `window waits` totals on this page are a lower bound.** The
  build this matrix ran recorded only the waits a frame or a refresh was
  held up by *before it started*, in the display loop's `select!`. A
  frame that began with room and then ran out of it part way through
  waited unrecorded -- `Display::send` waits for room before each of a
  frame's draws and before its `MARK` -- and on a link carrying 150 KiB
  messages that is plausibly where most of the blocking is. The counter
  moved into `ChannelConn::wait_for_room`, where every wait is counted
  whoever takes it, *after* this matrix ran. Any conclusion below that
  rests on the size of a `window waits` total is provisional until it is
  re-measured; the counts are sound as a floor, since a cell that
  recorded 52 waits did wait at least 52 times.
- **Three smaller properties of the figure**, which hold for the
  current counter as well. The total sums the session's channels, and
  the display and cursor channels can wait at once, so it is not bounded
  by the session's elapsed time -- in these cells the cursor channel
  never filled its window, so the totals here are effectively the
  display channel's. An episode ends when the `ACK` is read rather than
  when it arrived, so a little time the channel spent elsewhere with an
  `ACK` already in the socket is counted as waiting; that runs the
  opposite way to the lower bound above and is far smaller. And the
  count is times the window was found full, which includes an episode of
  about zero when an `ACK` was already buffered, so count and total are
  not the same kind of quantity.
- Andris does not report bytes sent in its summary. Any byte figure
  derived from `display kbit/s` is a rate multiplied by elapsed time and
  should be labelled so; `kB written in all` is the session-end total.

## Directory layout

A run writes:

```
WORKDIR/
  host.txt            kernel, sysctls, qemu, ryll, proxy and andris builds
  console.vv          the connection file ryll was given
  mock-grpc.log       the mock control plane
  tls/                generated certificates
  <rtt>ms-<rate>mbit/<activity>/<display>-<config>-r<N>/
    andris.log        andris's log (RUST_LOG=warn,andris=info)
    keydraw.csv       one row per key press: latency or timeout
    keydraw.json      the samples and draw counts
    keydraw.log       the sampler's own log
    metrics-0.txt, metrics-1.txt   proxy /metrics before and after
    ackwin.txt        the proxy's ack-window metrics, every 0.5 s
    ss.txt            ss -tinm on the server side, every 0.5 s
    proc.txt          CPU time and RSS of the proxy, qemu and andris
    tc.txt            qdisc statistics after the run
    proxy.log, qemu.log, ryll.out, ryll.err, serial.log, start-proxy.log
    t0, t1, proxy.pid
    andris-died, setup-failed   markers, present only on failure
```

For the smoke cell above the case directory is
`80ms-10mbit/busy/helper-relay-r1`.

## Smoke cell, 2026-12-11

One repeat of 80 ms / 10 Mbit, busy, andris behind the relay, built as
above. Kerbside's own pooled figure for the same cell, from
`docs/performance/dbus-helper/summary.md` in the kerbside repository, is
p50 106 ms, p95 119 ms, max 121 ms over 80 samples (two repeats) with no
timeouts, and 0.9 Mbit/s of display.

| Run | n (timeouts) | p50 ms | p95 ms | max ms | Display Mbit/s (ss) |
|---|---|---|---|---|---|
| kerbside, two repeats | 80 (0) | 106 | 119 | 121 | 0.9 |
| this run, one repeat | 40 (0) | 104 | 119 | 121 | 1.8 |

Andris's own figures for that case, from `parse-andris-session.py`:

```
{"case": "helper-relay-r1", "status": "ok", "sessions": 1, "duration_s": 42.0, "display_kbit_s": 1748, "ack_lag_ms": 203.9, "jpeg_draws": 56, "lz4_draws": 45, "streams_created": 1, "server_drops": 0, "window_waits": 3, "window_wait_ms": 445, "kb_written": 9170, "metrics_lines": 4}
```

The earlier measurement recorded andris's own figures for the same
case too, in `docs/performance/dbus-helper/andris-sessions.txt` in the
kerbside repository:

```
main-a/80ms-10mbit/busy/helper-relay-r1 jpeg=20 lz4=45 kbit=1045 ack_lag=97.3 streams=1 stream_kbit=544
```

The latency reproduces. The work andris does to earn it does not:

| | earlier, `440b782` | this run, `3cd90ad` |
|---|---|---|
| lz4 draws | 45 | 45 |
| jpeg draws | 20 | 56 |
| display kbit/s | 1045 | 1748 |
| ack lag ms | 97.3 | 203.9 |
| streams created | 1 | 1 |
| p50 / p95 / max ms | 106 / 119 / 121 | 104 / 119 / 121 |

The latency is within the rig's own repeatability and the lz4 draw
count is identical, so the rig reproduces. Three figures did not: the
jpeg draws, the display rate and the ack lag. The obvious suspect was
andris, since that is what moved between the two measurements, and the
next section tests it directly.

At 80 ms / 10 Mbit the extra traffic costs nothing, because 1.7 Mbit/s
has nine tenths of the pipe spare. It would not be free on the cells
that had no headroom.

## Control cell: the earlier commit, measured again

`440b782` is the commit the earlier measurement used, and it is an
ancestor of `develop`, so it can still be built. It was built into its
own directory and run through the identical smoke cell -- same host,
same guest, same pinned ryll, same proxy, same invocation, the andris
binary the only difference:

```
ANDRIS_REF=440b782 tools/shaped-link/build-andris.sh "$SCRATCH/control"
```

It reports `andris 0.1.0`, and it predates the ack-window wait
counter, so `parse-andris-session.py` reads `window_waits: null` for
it. That is the field being absent from the log line, not a measured
zero.

| | earlier, `440b782`, October | `440b782`, today | `3cd90ad`, today |
|---|---|---|---|
| lz4 draws | 45 | 45 | 45 |
| jpeg draws | 20 | 56 | 56 |
| display kbit/s | 1045 | 1696 | 1748 |
| ack lag ms | 97.3 | 201.4 | 203.9 |
| streams created | 1 | 1 | 1 |
| stream kbit/s | 544 | 550 | - |
| p50 / p95 / max ms | 106 / 119 / 121 | 102 / 116 / 125 | 104 / 119 / 121 |
| n (timeouts) | 80 (0) | 40 (0) | 40 (0) |

**The two commits are indistinguishable, and neither matches October.**
So andris is not what moved. The difference lies in something the two
measurements share and that changed underneath them both, and the
display rate, the jpeg count and the ack lag move together as one
quantity: 36 extra jpeg draws over 43 s account for the extra
650 kbit/s, and the extra bytes in flight account for the ack lag,
which `ss` corroborates -- a client Send-Q p95 of 588 KiB against
October's 16 KiB. andris's own `ping 80.4 ms` matches the shaped RTT,
so the link itself is as asked for.

Two variables were left. The first was the kerbside-proxy build:
October's came from kerbside `177fb7e` and this one from `83cb949`, and
between those the proxy's `caps.rs`, `ackwindow.rs`, `backend.rs` and
`relay.rs` all changed. That matters in principle, because the proxy
forwards a client's channel capabilities to the backend verbatim and
the capability set is what andris chooses an encoding from.

So the proxy was built at `177fb7e` as well, in a scratch clone so the
working checkout kept its own build, and the same cell was run again
with it -- current rig, current andris, October's proxy:

```
git clone --no-checkout "$KERBSIDE" "$SCRATCH/oldproxy/kerbside"
git -C "$SCRATCH/oldproxy/kerbside" checkout 177fb7e
make -C "$SCRATCH/oldproxy/kerbside/rust/kerbside-proxy" release
```

| | October's proxy, today | current proxy, today | October |
|---|---|---|---|
| jpeg draws | 56 | 56 | 20 |
| lz4 draws | 45 | 45 | 45 |
| display kbit/s | 1731 | 1748 | 1045 |
| ack lag ms | 205.3 | 203.9 | 97.3 |
| p50 / p95 / max ms | 104 / 119 / 121 | 104 / 119 / 121 | 106 / 119 / 121 |

**The proxy is not it either.** One variable is left:

- **The kernel: 6.12.113 in October, 6.12.118 now.**
  `build-guest.sh` reuses the host's own kernel and takes the guest's
  modules from the matching `/lib/modules`, so this single variable
  moves the host and the guest together. The guest's drm behaviour
  decides the damage rectangles andris is handed, and how many separate
  regions those are decides how many draws it sends.

Ruled out by inspection as well: the rig's shaping and its workload.
Between those two kerbside shas `build-guest.sh` did not change at all,
the only change to the guest's `keydraw.c` is a comment, and
`run-matrix.sh` gained packet loss as a profile field plus a liveness
check while waiting for a port, neither of which acts when the loss
term is absent, as it is here.

What would settle it is a guest built on 6.12.113. `build-guest.sh`
takes `KVER` and `KERNEL`, so that is a five-minute run -- except that
`/boot` no longer holds that kernel. It has 6.12.118 and 6.12.121 only,
while `/lib/modules` still has 6.12.113's modules, so the image would
have to be fetched from the Debian archive first.

Either way it does not weaken this baseline, which is taken against the
current code on today's host and is what a later measurement should be
compared with. It does mean the October figures are not a like-for-like
"before" for anything but latency.

## Results, 2026-12-11

The full matrix, two repeats of eight cells, run as the invocation above
between 09:37 and 10:25 -- 48 minutes, not the 90 estimated. p50, p95
and max are `summarise.py`'s, pooled over the repeats it accepted;
andris's figures are `parse-andris-session.py`'s, averaged over the same
repeats. The "reproduces" column compares against the `helper-relay`
rows of `docs/performance/dbus-helper/summary.md` in the kerbside
repository, whose figure is in brackets.

| Link | Activity | n (timeouts) | p50 ms | p95 ms | max ms | Display kbit/s | Ack lag ms | Window waits (count, ms) | Reproduces kerbside? |
|---|---|---|---|---|---|---|---|---|---|
| 20 ms / 50 Mbit | busy | 80 (0) | 42 | 55 | 58 | 1613 | 25.7 | 0, 0 | yes (40 / 56 / 58) |
| 20 ms / 50 Mbit | heavy | 80 (0) | 41 | 58 | 67 | 2401 | 99.1 | 1, 86 | yes (43 / 56 / 58) |
| 80 ms / 10 Mbit | busy | 80 (0) | 107 | 120 | 122 | 1728 | 203.1 | 3, 440 | yes (106 / 119 / 121) |
| 80 ms / 10 Mbit | heavy | 80 (0) | 2824 | 5013 | 6223 | 9767 | 4755 | 27, 3723 | yes (3492 / 4238 / 4396) |
| 80 ms / 5 Mbit | busy | 80 (0) | 1829 | 7421 | 7454 | 4863 | 3490 | 46, 6790 | yes (3263 / 7313 / 7521) |
| 80 ms / 5 Mbit | heavy | 40 (1), one repeat drew nothing | 8892 | 9588 | 10196 | 4831 | 9244 | 52, 6491 | yes (6931 / 8586 / 8882) |
| 150 ms / 2 Mbit | busy | 80 (0) | 6139 | 14074 | 14117 | 1947 | 9152 | 40, 4783 | **no**: a figure where there was none |
| 150 ms / 2 Mbit | heavy | 3 of 80 (22) | 14803 | 14866 | 14873 | 1983 | 20301 | 14, 1648 | yes in substance: no usable sample |

The window-wait count and total are cumulative over a session, and the
sessions are not the same length: a case lasts as long as 40 key presses
take, which on the slow links is minutes. The session lengths, and what
andris chose to encode, are the other half of the table. Both repeats'
figures are given, in order, because several of these pairs disagree:

| Link | Activity | Streams created | jpeg draws | lz4 draws | Session s |
|---|---|---|---|---|---|
| 20 ms / 50 Mbit | busy | 1, 1 | 20, 20 | 44, 44 | 41.3, 39.4 |
| 20 ms / 50 Mbit | heavy | 1, 1 | 20, 20 | 44, 44 | 38.7, 38.2 |
| 80 ms / 10 Mbit | busy | 1, 1 | 56, 56 | 45, 45 | 41.8, 42.2 |
| 80 ms / 10 Mbit | heavy | 0, 0 | 657, 396 | 73, 65 | 185.5, 115.9 |
| 80 ms / 5 Mbit | busy | 0, 0 | 863, 910 | 88, 95 | 171.0, 187.5 |
| 80 ms / 5 Mbit | heavy | 0, 0 | 717, 41 | 63, 5 | 384.3, 20.1 |
| 150 ms / 2 Mbit | busy | 0, 0 | 758, 758 | 82, 82 | 380.9, 380.5 |
| 150 ms / 2 Mbit | heavy | 0, 0 | 260, 252 | 26, 24 | 362.4, 349.3 |

`server drops` is 0 in every cell, as expected: it counts stream-rate
backoff, and no stream exists in any of the five slow cells.

### What the table says

**The split is where a video stream starts.** The three cells in which
andris created a stream -- 20 ms / 50 Mbit busy and heavy, and
80 ms / 10 Mbit busy -- are the three that are fast, and their p50s are
within 2 ms of the earlier figures. In the five cells where no stream
started, p50 runs from 1.8 s to over 14 s. There is nothing in between.
It is not a gradient, it is a switch, and the stream is on one side of
it. The window waits follow the same split: 0 to 3 waits where a stream
exists, 14 to 52 where none does.

**The waits that begin before a frame are small against the cell's
duration, and that is as much as this run can say.** At 150 ms / 2 Mbit
busy, 40 such waits totalling 4.8 s over a 381 s session is 1.3% of the
time -- and yet p50 is 6.1 s. On this measurement the ack window is not
holding andris still for most of the latency; what it does instead is
space the frames far enough apart that no region qualifies as a stream,
and the cost then lands as jpeg draws: 758 of them in 381 s, against 20
in 40 s on the fast link. The window wait counts the block; the jpeg
count is what the block decided.

That reading has a hole in it, and it is the one named under *Read the
results*: this build could not see a wait taken between the draws of one
frame, and the cells where a message is 150 KiB are exactly the cells
where a frame has more draws than the window has room for. So "the ack
window is not holding andris still" is not established. What is
established is the jpeg count and the ack lag, neither of which depends
on the wait counter, and the byte arithmetic below, which explains the
ack lag without needing the wait figure at all. The question is not
settled, and re-measuring one fast cell and one slow one with the
complete counter is the cheapest way to close it.

**Three figures for the good cells that nobody had written down.**
20 ms / 50 Mbit busy at 42 ms p50, 20 ms / 50 Mbit heavy at 41 ms, and
80 ms / 10 Mbit busy at 107 ms are where andris is already good, each
with a stream and 0 to 3 window waits. A change to pacing touches every
link, so these three are what a regression there would show up against.

### Cells that need reading, not just quoting

**150 ms / 2 Mbit busy does not reproduce, and in the better
direction.** The earlier run lost all four of its repeats at this cell,
and a rerun with longer delays lost them the same way, so its recorded
result is `nan` over `0 (0, 4)` repeats. This run took 40 samples from
each of two repeats with no timeouts, at a p50 of 6139 ms. That is still
an unusable console, but it is a figure, and "no sample, timed out" is
not the right entry for it.

The earlier failure's mechanism is specific. `keydraw-latency.py` sends
one unmeasured probe press before it starts sampling and gives up with
"the probe key press drew nothing in the key box within 15s" if nothing
comes back. That leaves no `keydraw.csv`, which is why `summarise.py`
counts the repeat under `failed` -- and this is *not* a `setup-failed`
marker, because nothing in the rig's own setup failed and the rig writes
none. This run cleared the probe. The display rate is the plausible
reason: 1947 kbit/s here against 2330 earlier at the same cell, so less
was queued ahead of the probe's draw. That is the same unexplained
difference as the control cell's, pointing the other way.

**150 ms / 2 Mbit heavy reproduces, and its three samples are not a
result.** Both repeats cleared the probe, drew 1 or 2 of their 40
presses, then took 11 timeouts each and gave up -- the sampler stops
once timeouts exceed a quarter of the samples asked for. All three
pooled samples sit within 130 ms of the sampler's own 15 s limit, so
14803 ms measures the limit, not the console. Read this cell as "no
usable sample", which is what the earlier `0 (0, 4)` says too.

**80 ms / 5 Mbit heavy lost one repeat the way 150 ms / 2 Mbit used
to.** Repeat 2's probe drew nothing within 15 s, so it has no
`keydraw.csv` and `summarise.py` reports `1 (0, 1)`. This was not a rig
fault: andris logged a 20.1 s session with 2 periodic metrics lines, so
it had a client and was sending frames, and no `andris-died` or
`setup-failed` marker was written. The cell's figures are repeat 1's
alone, and repeat 1 also took one sample timeout of its own -- one press
that drew nothing inside an otherwise complete repeat, which is a fourth
thing again. This cell's p50 rests on half the data the others do and is
the least trustworthy number in the table.

Those outcomes must not be pooled, and the markers alone do not tell
them apart:

| What happened | How it shows | Cells here |
|---|---|---|
| The rig failed to start something | a `setup-failed` or `andris-died` marker; `summarise.py` excludes the repeat | none |
| andris served frames, but the link never delivered the probe draw | no `keydraw.csv` and no marker; `summarise.py` counts the repeat `failed`; the parser still reports a session with `metrics_lines` above 0 | 80 ms / 5 Mbit heavy r2 |
| The link delivered a few draws and timed out on the rest | `keydraw.json` with a low `samples` and a high `timeouts`; the repeat counts as good | 150 ms / 2 Mbit heavy, both repeats |

A fourth case, a session that never served a frame, would show as a
parsed record with `metrics_lines: 0`. None occurred.

**The slow cells are noisier than the earlier run, in both
directions.** 80 ms / 10 Mbit heavy came in at p50 2824 ms against 3492,
but with a max of 6223 ms against 4396; 80 ms / 5 Mbit busy at p50
1829 ms against 3263, but with p95 and max within 2%. Those cells are
bimodal -- a press either catches a gap or waits behind a queue -- so
the p50 moves with where the samples happen to fall and is not stable at
80 samples. The p95s are, and they agree with the earlier run to within
2% at 80 ms / 5 Mbit busy and 18% at 80 ms / 10 Mbit heavy. Read the
slow cells on p95, not p50.

### Host load during the run

This host is shared, and the earlier measurements noted that load moved
their figures. One-minute load average was 6.86 as the matrix started
and 1.70 as it finished; sampled every 30 s through the run it had a
median of 3.35 and a maximum of 12.29, on 16 CPUs, and part of that is
the rig itself. The maximum fell at 09:45:43, the boundary between
80 ms / 5 Mbit busy repeat 1 and heavy repeat 1. Those two cells' own
repeats agree closely with each other -- 4842 against 4884 kbit/s, 3428
against 3551 ms of ack lag -- and repeat 2 ran at a load of 3.5 to 6, so
the spike does not appear to have moved them. The repeat that drew
nothing, 80 ms / 5 Mbit heavy repeat 2, also ran at a load of 3.5 to 6,
so load does not explain that either.

### What a window of twenty messages weighs

Twenty is the window every measurement on this page was taken at, it
being what andris asked for on every channel at the time. The display
channel asks for four now, so read the arithmetic below as the state
these figures came from rather than as andris's behaviour today.

`summarise.py` also reports the proxy's view of the ack window. In every
cell the window spent 0% of its time at the threshold, with no stalls
recorded, and andris sent 4 display messages a second where the window
allowed 8, 7 where it allowed 15, and 11 where it allowed 20 -- which
reads as andris not queueing up against the window at all. It is worth
being careful about what that figure is before resting on it.

The two stall figures are `kerbside_proxy_ack_window_stalls_total` and
`kerbside_proxy_ack_window_stalled_seconds_total`, both labelled
`channel="display"`. They are the proxy's *reconstruction of andris's
own* window -- the one window there is on that channel -- counting a
message when the proxy has read it off the backend leg and an `ACK` when
it has relayed it from the client leg. They are not a separate window of
the proxy's own.

So the proxy's 0% and andris's 46 and 52 waits are the same window seen
from two places, and they do not contradict: the proxy's share is a
lower bound by construction, as kerbside's own `summarise.py` docstring
says, because the proxy drains the backend leg eagerly while the client
leg is the slow one. Everything andris has written but the proxy has not
yet read is counted by andris against the window and not by the proxy --
which is exactly what that table's "In flight p50: proxy / with backlog"
column measures. **Where the two disagree about andris, andris's counter
is the one to believe**, and the proxy's 0% says only that the proxy
never saw the threshold from where it stands. It is not evidence that
andris did not reach it. So "andris is not queueing up against the
window" is open, not settled -- and the one measurement that could
settle it, andris's own, was itself incomplete in this run. Both halves
of the question are open together, and closing one without the other
settles nothing.

What changes between the fast cells and the slow ones is what a message
weighs. The mean display message is 2.6 KiB at 80 ms / 10 Mbit busy,
where a stream exists, and 155.9 KiB at 80 ms / 10 Mbit heavy, where
none does. The window is a count of messages, so `may_send` permits 41
in flight either way: 0.10 MiB in the first case and 6.24 MiB in the
second. The same permission, sixty times the bytes.

That is measurable, and it accounts for the ack lag almost exactly. Take
41 messages of each cell's own mean size, and ask how long that cell's
link needs to carry them:

| Cell | Mean message | 41 messages | At the link rate | Measured ack lag | Ratio |
|---|---|---|---|---|---|
| 20 ms / 50 Mbit busy | 4.2 KiB | 0.17 MiB | 28 ms | 26 ms | 0.91 |
| 20 ms / 50 Mbit heavy | 14.6 KiB | 0.58 MiB | 98 ms | 99 ms | 1.01 |
| 80 ms / 10 Mbit busy | 2.6 KiB | 0.10 MiB | 87 ms | 203 ms | 2.33 |
| 80 ms / 10 Mbit heavy | 155.9 KiB | 6.24 MiB | 5236 ms | 4755 ms | 0.91 |
| 80 ms / 5 Mbit busy | 54.9 KiB | 2.20 MiB | 3688 ms | 3490 ms | 0.95 |
| 80 ms / 5 Mbit heavy | 149.3 KiB | 5.98 MiB | 10029 ms | 9244 ms | 0.92 |
| 150 ms / 2 Mbit busy | 54.5 KiB | 2.18 MiB | 9153 ms | 9152 ms | 1.00 |
| 150 ms / 2 Mbit heavy | 155.0 KiB | 6.21 MiB | 26030 ms | 20301 ms | 0.78 |

This is a prediction rather than an identity: the window size and the
link rate are the rig's settings, the mean message size is the proxy's
measurement and the ack lag is andris's own. Six cells come within 10%,
and 150 ms / 2 Mbit busy predicts 9153 ms against 9152 measured. The two
that do not are accounted for. At 80 ms / 10 Mbit busy the window holds
only 0.10 MiB, so the 80 ms round trip the `ACK` itself must make
dominates the drain time rather than the other way round -- 87 plus 80
against 203 measured. And 150 ms / 2 Mbit heavy never completed, so its
figures average two sessions that spent most of their length failing.

So andris's ack lag is, to within the rig's noise, one ack window of its
own messages sitting in a link that charges by the byte. The window
bounds a count, the link bills for bytes, and nothing in andris converts
between the two. That is the quantity to design against, and these are
the figures to beat.

## Re-measurement with the complete counter, 2026-12-13

The figures above were taken with a counter that recorded only waits
which *began before a frame*. The complete counter -- which moved into
`ChannelConn::wait_for_room` and the `ACK` handler so that every call
site is covered -- landed in `22e6df7` and `b923cbb`, after the matrix
had run. The byte-budget work re-measured two cells with it, built at
`22c9f8d`, on the same rig at the same kerbside sha (`83cb949`), two
repeats each:

| Link | Activity | Window waits (count, ms) | Session s | Wait as % of session | Mean ms per episode | p50 ms |
|---|---|---|---|---|---|---|
| 80 ms / 10 Mbit | busy | 5, 2859 / 5, 2862 | 44.8, 40.5 | 6.4%, 7.1% | 572 | 105 |
| 150 ms / 2 Mbit | busy | 80, 353137 / 80, 353247 | 380.6, 380.6 | 92.8%, 92.8% | 4414 | 6157 |

**The counter is the only thing that moved.** Both cells reproduce the
earlier keypress figures almost exactly -- 105 ms against 107, and
6157 ms against 6139, with session lengths of 380.6 s against 380.9 s --
so the link, the guest and the activity are all behaving as they did on
2026-12-11. What changed is the measurement: on 150 ms / 2 Mbit busy the
wait total goes from 4783 ms to 353137 ms, a factor of 74, and the
episode count doubles from 40 to 80. On 80 ms / 10 Mbit busy it goes
from 440 ms to 2859 ms, a factor of 6.5. Identical latency with a
seventy-fold different wait figure is what isolates the counter as the
variable rather than the run.

**The wait is the display channel's alone, not a sum.**
`Stats::window_wait` is one session-wide `Timing` and the counter lives
in the generic `ChannelConn`, so display and cursor both record into it,
and the total could in principle exceed the wall clock. It does not
here: the proxy's `kerbside_proxy_ack_window_messages_total` ends the
slow-cell session at 1614 messages for `display` and **2** for `cursor`.
A twenty-message window cannot fill on two messages, so the cursor
channel contributed no waits at all, and 92.8% is a true single-channel
share of wall-clock time.

**So the display channel spends 93% of a slow session waiting for the
ack window**, in episodes averaging 4.4 seconds, with an ack lag of
9.15 s. Two further figures corroborate it: andris's own `PING`/`PONG`
measured 281-287 ms against a link shaped for 150 ms, the excess being
queueing delay behind its own backlog, and `streams_created` is 0, which
is the self-reinforcing loop the master plan describes -- spaced sends
prevent the stream, and the absence of a stream keeps the sends spaced.

### The verdict against the byte budget's gate

The commitment, made before these figures were known, was to build a
byte budget only if the slow cell showed window waits over 10% of
wall-clock session time, or a mean wait per episode above 33 ms.
Measured: **92.8% and 4414 ms**. Both limbs are met, by factors of nine
and of a hundred and thirty, so the gate opens and the budget gets
built.

The figures also fix the budget's size, which the plan had set at 1 MiB
before the mean message size was known. At 57 KB a message, 41 messages
in flight is 2.34 MB and takes 9.4 s to drain at 2 Mbit, against a
measured ack lag of 9.15 s -- so the model predicts this link to within
3%, and can be run forward. A 1 MiB budget is 4.2 s of backlog at
2 Mbit, which would have left the slow cell near 3 to 4 s: an
improvement, and still a failure. The budget is therefore 256 KiB,
about 1.05 s, which is also just above the 228 KB floor a window of
four leaves in a busy cell.

**This refutes the "0% of the time" reading above, and the page's own
caveat was right.** The proxy's
`kerbside_proxy_ack_window_stalled_seconds_total` put the display
channel at its threshold 0% of the time in all eight cells. That is
because the proxy counts a message once it has read it off the backend
leg, and it drains andris promptly, so it never observes the queue
andris is holding. Where the two disagree, andris's counter is the one
to believe.

## Found and not fixed

Two things were noticed while reading these results and deliberately
left alone:

- **Stream creation is the switch, and the ack window is what holds it
  shut.** Where the window spaces frames beyond the rate a region has to
  change at to qualify, no stream ever starts, and andris sends the same
  desktop as hundreds of jpeg draws instead. Every slow cell is a cell
  with no stream. Both halves of that -- how frames are paced, and how
  the stream decision is made -- are someone else's change to make.
- **A probe failure is indistinguishable from a rig fault by the output
  directory alone.** `keydraw-latency.py` leaves no marker when its
  probe press draws nothing, so a reader has to open `keydraw.log` to
  tell a link too slow to answer from a rig that never came up. That one
  belongs to the rig, in the kerbside repository, not to andris.

## Heat counted at the platform's rate, 2026-12-14

This change alters what makes a tile hot: changes are counted at the
platform's rate rather than at the rate the ack window lets frames be
sent. The claim under test is the loop named above. The baseline matrix
measured `streams_created` of 0 on 150 ms / 2 Mbit busy because sends
were spaced too far apart for any tile to reach the hot threshold, and
the absence of a stream kept the sends spaced. This run asks whether a
stream now starts on that cell, and what keypress-to-draw latency does
when it does.

Rows that differ from the *Host and versions* table above; everything
else there is as before.

| Item | Value |
|---|---|
| Date | 2026-12-14, 12:20 to 12:28 AEDT |
| Host kernel | 6.12.121+deb13-amd64 (the table above says 6.12.118) |
| andris | `5b56837` (`flow-control-phase-03-heat`), built by `build-andris.sh` from the primary clone with `ANDRIS_REF=5b56837`; the clone's `git rev-parse --short HEAD` reported `5b56837` and the binary reports `andris 0.2.0`. It carries the byte budget (`4a5489e`) as well as the heat change itself; the 2026-12-13 re-measurement's `22c9f8d` had neither |
| kerbside, ryll, kerbside-proxy, qemu, guest, mock control plane | as in the table above; the guest, ryll, venv and proxy binaries were the ones the 2026-12-13 re-measurement built |

The invocation mirrors the one on this page, with only the profile and
repeats changed. `ACTIVITY_DELAY` and `WARMUP` were left at the rig's
defaults (0 and 5): this page gives no value for helper runs, and the
2026-12-13 re-measurement used the defaults too. The segfault the
header comment warns of belongs to spice-server and does not apply to
andris.

```
PROFILES='150:2' ACTIVITIES='busy:30:3' \
DISPLAYS="helper:qemu-system-x86_64:helper:$SCRATCH/guest" \
CONFIGS='relay:0:0' REPEATS=2 \
timeout 3h tools/shaped-link/run-matrix.sh
```

### Figures

Per-repeat figures come from `keydraw.csv` and
`parse-andris-session.py`; `summarise.py` pools the two repeats. The
before column is the 2026-12-13 re-measurement at `22c9f8d` (both
repeats agreed to within 2 ms on ack lag).

| Figure | Before | r1 | r2 |
|---|---|---|---|
| `streams_created` | 0 | **1** | **1** |
| Keypress-to-draw, mean ms (sd) | not recorded (p50 6157) | 188.9 (9.9) | 194.8 (9.6) |
| Keypress-to-draw p50 / min / max ms | 6157 / - / - | 186 / 174 / 206 | 197 / 177 / 208 |
| Samples, timeouts | 40, 0 | 40, 0 | 40, 0 |
| andris `PING` ms | 281-287 | 151.3 | 166.8 |
| Ack lag ms | 9153-9155 | 184.5 | 195.3 |
| jpeg / lz4 draws | 758 / 82 | 8 / 53 | 12 / 57 |
| Server drops | 0 | 7 | 17 |
| Session s | 380.6 | 46.7 | 46.7 |
| Display kbit/s | 1948 | 790 | 768 |

Pooled by `summarise.py`: p50 191 ms, p95 206 ms, max 208 ms over 80
samples, no timeouts, client sRTT 170 ms.

The task brief quoted the baseline as 281-287 ms; that figure is andris's
own `PING`/`PONG` on this cell, not keypress latency, which was p50
6157 ms. The two are compared like for like above. The two repeats
agree to within 6 ms of mean, so there is no disagreement to hide.

### Ack-window figures

| | Before (r1, r2) | r1 | r2 |
|---|---|---|---|
| `window waits` (count, ms) | 80, 353137 / 80, 353247 | 0, 0 | 0, 0 |
| `budget waits` (count, ms) | not counted | 3, 2966 | 4, 3606 |
| Wait as % of session | 92.8% | 6.4% (budget) | 7.7% (budget) |

The ack window never held the display channel at all here, and the only
waiting is on the byte budget: three or four episodes of about
0.9 s each.

### What this run shows

**A stream started, in both repeats, and keypress-to-draw latency fell
from seconds to about 190 ms.** That is about 40 ms above the 150 ms the
link is shaped for, and the ack lag fell from 9.15 s to 0.18-0.20 s.
The display went from 758 jpeg draws to about 55 lz4 draws, a few jpeg
draws and a video stream of about 1230 frames, and the mean display
message dropped from 54.5 KiB to 2.8 KiB.

**This run cannot separate the heat change from the byte budget.** The
binary has both, and no run isolated either: the only earlier figures
for this cell are from before the budget existed. What is established
is the combination. Whether the budget alone would have started a
stream is untested, and the budget's own design does not obviously
cause one, since it paces bytes and says nothing about how a tile's
heat is counted; but that is reasoning, not measurement.

**Server drops are no longer zero.** 7 and 17 drops are the stream's rate
backoff, which exists only where a stream does. The stream target was
1081 kbit/s at the end of r1 on a 2 Mbit link, so the backoff is active
on a link only a little larger than the stream.

**What one cell at two repeats does not support.** This is one link
profile with one activity on a shared host, and it was the worst cell.
It says nothing about the other seven, in particular the heavy activity,
where messages are 150 KiB, or the cells that already had a stream and
were fast. Two repeats show that they agree with each other, not what
the distribution is. Session length is 46.7 s here against 380 s before
only because 40 key presses now take 41 s instead of 380 s, so
per-session totals are not comparable without dividing by it.

### Anomalies

No `andris-died` or `setup-failed` marker in either case directory.
`andris.log` has only INFO lines: periodic metrics, the session end and a
SIGTERM from the rig's own teardown. No warnings, errors or panics.

## The helper measured beside spice-server's own streaming, 2026-12-16

The runs above all put a single display in front of the rig: andris's
helper, and nothing to compare it against in the same conditions. The
D-Bus display spike's latency criterion is stated against
`streaming-video=off` in the same cell, and the only figures anyone held
for `off` were taken in October on a host whose load average that run
records as 5 to 21. This run measured three displays side by side --
`streaming-video=off`, `streaming-video=all` and the helper -- across all
eight cells of the matrix, and then measured the helper a second time
with the display byte budget turned off, so that the byte budget's
contribution could be separated from the heat change's.

Rows that differ from the *Host and versions* table above; everything
else there is as before.

| Item | Value |
|---|---|
| Date | 2026-12-16, 15:16:59 to 16:18:03 AEDT (UTC+1100) for the three-display run, 16:22:15 to 16:36:47 AEDT for the budget-off run |
| Host kernel | 6.12.121+deb13-amd64 (the table above says 6.12.118) |
| andris | `9e09301` (`develop`), built by `build-andris.sh` with `ANDRIS_REF=9e09301`; the script printed `[build-andris] andris 9e09301` and the binary reports `andris 0.2.0`. It carries both the byte budget and heat counting at the platform's rate. The same binary measured both runs |
| kerbside | the runs read `tools/shaped-link/` from the checkout as it stood at `83cb949`. That tree is byte-identical to `fa4cce8`, 65 commits later, under `tools/shaped-link/`, so either sha reproduces the rig; the proxy binary predates both |
| ryll, kerbside-proxy, qemu, guest, mock control plane | as in the table above; the guest, ryll, venv and proxy binaries were the ones the 2026-12-13 re-measurement built, reused again here |
| Displays | three in the first run (`off`, `all`, `helper`), the helper alone in the second |
| `ACTIVITY_DELAY`, `WARMUP` | 8 and 10, in both runs, rather than the rig's defaults of 0 and 5 |

**A reference display that streams needs the delay and the longer
warm-up**, and that is `run-matrix.sh`'s own instruction rather than an
improvisation: spice-server segfaults when a client states a codec
preference at connect while streams already exist, as ryll does. At the
defaults the `all` case died, producing no `keydraw.csv` and a
`qemu-died` marker. No earlier run met this, because each ran a helper
display and nothing else, so these figures are taken at settings no
earlier andris run used. The controls below are what settle whether
that matters.

### The invocations

The verdict run, eight cells, two repeats, three displays, the byte
budget at its default. The `step-4a` and `step-2a` paths below are
where that session happened to build each input, and the `WORKDIR` is
where it wrote the results; both were session scratch and neither
survives. Read them as the shape of the invocation -- one directory per
binary, a fresh `WORKDIR` per run -- and substitute the paths from
*Build the inputs* above:

```
WORKDIR="$SCRATCH/step-4b/results" \
PROXY_BIN="$KERBSIDE/rust/kerbside-proxy/target/release/kerbside-proxy" \
RYLL_BIN="$SCRATCH/step-2a/ryll/ryll/target/release/ryll" \
MOCK_PYTHON="$SCRATCH/step-2a/venv/bin/python" \
ANDRIS_BIN="$SCRATCH/step-4a/andris/andris/target/release/andris" \
PROFILES='20:50 80:10 80:5 150:2' \
ACTIVITIES='busy:30:3 heavy:30:8' \
CONFIGS='relay:0:0' REPEATS=2 \
ACTIVITY_DELAY=8 WARMUP=10 \
DISPLAYS="off:qemu-system-x86_64:off:$GUEST all:qemu-system-x86_64:all:$GUEST helper:qemu-system-x86_64:helper:$GUEST" \
timeout 4h tools/shaped-link/run-matrix.sh
```

The isolation run differs only in its displays and in one argument
passed through to andris:

```
ANDRIS_ARGS='--display-byte-budget 0' \
DISPLAYS="helper:qemu-system-x86_64:helper:$GUEST" \
timeout 2h tools/shaped-link/run-matrix.sh
```

`--display-byte-budget` no longer exists; it was removed in this change,
so this invocation runs only against `9e09301` or earlier.

Forty-eight cases took 1 h 01 m and sixteen took 14 m 32 s; neither
`timeout` fired. The estimate for the first was two and a half hours,
and it was wrong by an hour and a half because it priced three displays
at the cost of the slowest: the helper finishes the slow cells in a
fifth of a second where `off` takes five seconds a sample. Host load
averaged 1.93 over sixty-three one-minute samples, from 0.35 to 13.04.

The scripts that produced these runs are
`/srv/nobackups/claude-tmp/claude-1000/s/795910338709/scratchpad/step-4b/run.sh`
and
`/srv/nobackups/claude-tmp/claude-1000/s/795910338709/scratchpad/step-4c/run.sh`,
and their results directories are
`/srv/nobackups/claude-tmp/claude-1000/s/795910338709/scratchpad/step-4b/results`
and
`/srv/nobackups/claude-tmp/claude-1000/s/795910338709/scratchpad/step-4c/results`.
Those paths are a provenance record, not something a later reader can
open: the scratchpad is scoped to the session that produced it and is
reaped. Every figure below was recomputed from the raw `keydraw.csv`
files in those directories rather than taken from `summarise.py`, and
the paths are given so that what was recomputed, and from where, is on
the record. Reproducing them means re-running the invocations above at
`9e09301`.

### Figures: the three displays

Pooled p50 / p95 / max in milliseconds, 80 samples a cell.

| Cell | `off` | `all` | helper |
|---|---|---|---|
| 20 ms / 50 Mbit busy | 128.0 / 168.8 / 205.6 | 34.8 / 50.0 / 52.1 | 42.5 / 56.4 / 57.7 |
| 20 ms / 50 Mbit heavy | 250.4 / 319.7 / 365.4 | 40.1 / 56.0 / 58.0 | 43.7 / 54.6 / 57.9 |
| 80 ms / 10 Mbit busy | 183.5 / 225.8 / 249.9 | 101.1 / 112.5 / 120.2 | 106.4 / 121.0 / 122.9 |
| 80 ms / 10 Mbit heavy | 2072.8 / 2431.0 / 2456.3 | 120.8 / 295.8 / 359.0 | 105.9 / 122.0 / 217.3 |
| 80 ms / 5 Mbit busy | 369.4 / 458.3 / 466.9 | 115.2 / 134.0 / 155.5 | 108.5 / 124.3 / 125.9 |
| 80 ms / 5 Mbit heavy | 4964.6 / 5283.4 / 5343.5 | 110.4 / 681.1 / 1521.9 | 104.3 / 123.3 / 145.2 |
| 150 ms / 2 Mbit busy | 836.0 / 1156.1 / 1222.0 | 187.8 / 272.7 / 340.4 | 192.2 / 207.9 / 209.5 |
| 150 ms / 2 Mbit heavy | no draw | 7299.4 / 7874.8 / 8036.0 | 194.9 / 431.0 / 658.4 |

**`150 ms / 2 Mbit heavy` with streaming off is the one cell with no
`off` figure, and it wrote no marker.** Both repeats ended with
`keydraw-latency.py` exiting 1 on "the probe key press drew nothing in
the key box within 15s", which `summarise.py` counts as *failed* rather
than *died*. Nothing crashed, so none of the rig's three markers --
`qemu-died`, `andris-died`, `setup-failed` -- appears anywhere in either
run, and a reader who checked markers alone would call both wholly clean.
The per-case sample counts are what catch it. This is the same gap the
*Found and not fixed* section above describes, met again.

### The latency criterion, and the spike's verdict

The criterion the D-Bus display spike left conditional is that the
helper is level with or better than the better of `off` and `all` in
most cells, and never worse than `streaming-video=off`. Its pass
condition names five cells: the four that failed in October, plus
150 ms / 2 Mbit heavy, where neither side drew and so no comparison was
possible at all.

| Cell | `off` p50 | helper p50 | |
|---|---|---|---|
| 80 ms / 10 Mbit heavy | 2072.8 | 105.9 | helper 19.6x faster |
| 80 ms / 5 Mbit busy | 369.4 | 108.5 | 3.4x |
| 80 ms / 5 Mbit heavy | 4964.6 | 104.3 | 47.6x |
| 150 ms / 2 Mbit busy | 836.0 | 192.2 | 4.3x |
| 150 ms / 2 Mbit heavy | no draw | 194.9 | `off` fails, helper draws |

The criterion passes, and the conditional no-go becomes a go. These are
not margins that need arguing over: the narrowest of the five is a
factor of 3.4, and the widest is a factor of 48. What makes the result
worth stating plainly rather than tabulating is where it comes from.
Four of these five cells had the helper *losing* in October, and losing
badly -- 3492 ms against 2039, 3263 against 371, 6931 against 4952, and
at 150 ms / 2 Mbit heavy no draw from either side -- and on the hardest
cell in the matrix the helper is now the only one of the three displays
that draws usefully: `streaming-video=off` does not draw at all there,
and spice-server's own streaming takes 7299 ms against the helper's
195. Nothing about the criterion changed between the two
measurements; what changed is that the display channel stopped queueing
bytes it could not deliver, and that tiles are now counted hot at the
rate the platform produces changes rather than at the rate an ack window
permits sends. The spike's other two criteria are untouched by anything
measured here, so "narrowly" still belongs where the spike put it, on
reachable sources: Shaken Fist can attach a helper, Nova and oVirt
cannot.

### The spice-server references against October's figures

Neither reference display runs andris, so these fourteen figures are a
control on the rig and the host rather than a measurement of the byte
budget or the heat counting.

| Cell | `off` Oct / now | `all` Oct / now |
|---|---|---|
| 20 ms / 50 Mbit busy | 135 / 128 | 38 / 35 |
| 20 ms / 50 Mbit heavy | 250 / 250 | 39 / 40 |
| 80 ms / 10 Mbit busy | 184 / 184 | 101 / 101 |
| 80 ms / 10 Mbit heavy | 2039 / 2073 | 113 / 121 |
| 80 ms / 5 Mbit busy | 371 / 369 | 118 / 115 |
| 80 ms / 5 Mbit heavy | 4952 / 4965 | 112 / 110 |
| 150 ms / 2 Mbit busy | 869 / 836 | 185 / 188 |
| 150 ms / 2 Mbit heavy | over 15 s / no draw | 7315 / 7299 |

Every pair agrees within a few per cent, including 7315 ms against
7299 ms on the slowest cell in the matrix, taken five weeks apart under
load averages of 5 to 21 and of 1.93. This run measured the references
alongside the helper on the grounds that October's margins were
the kind a load average of 5 to 21 can manufacture, and so could not be
trusted. That premise was wrong: this rig's spice-server figures are
stable to a few per cent across the host's moods, and a comparison
against October would have been sound. The two hours bought a
confirmation rather than a correction. What it bought that nothing else
could is a same-run pair in every cell, and a resolution of
150 ms / 2 Mbit heavy, which October could not call because both sides
failed to draw. A later reader deciding whether to pay for reference
displays again should weigh it that way: the references are cheap
insurance against a confound that, on this rig, has not once appeared.

### The three control cells

The three cells where andris was already good are what a regression in
pacing would show up against, and they are also what decides whether the
delay and warm-up settings the reference displays forced have flattered
the helper. The threshold set before the run was 10% or 5 ms, whichever
is larger.

| Cell | Baseline matrix | Now | Change |
|---|---|---|---|
| 20 ms / 50 Mbit busy | 42 | 42.5 | +1.2% |
| 20 ms / 50 Mbit heavy | 41 | 43.7 | +6.6%, 2.7 ms |
| 80 ms / 10 Mbit busy | 107 | 106.4 | -0.6% |

All three are inside the threshold, the largest absolute move being
2.7 ms against a 5 ms floor. So the controls are unmoved, no regression
needs arguing, and the delay confound is empirically absent: a
helper-only arm at the rig's default delays, held in reserve as a
bridge, was not needed.

### Reconciling with the heat change's single cell

The heat change was measured on 150 ms / 2 Mbit busy and nothing else,
with a helper display alone, at the rig's default delays, and pooled a
p50 of 191 ms
over 80 samples. This run measures the same cell at 192.2 ms. The two
figures agree to within 1.2 ms, which is inside the repeat-to-repeat
spread of either run, and the agreement spans both of the differences
between them -- three displays rather than one, and a delay and warm-up
the earlier run did not use. Neither figure supersedes the other: they
are the same measurement taken twice, and the newer one is preferred
here only because the rest of this section is drawn from the same run.
That run's per-repeat detail -- the stream that started, the jpeg draws
that stopped, the ack lag that fell from 9.15 s to 0.18-0.20 s -- is still
the fuller account of what happened in that cell.

### Figures: the byte budget off

The second run is the same eight cells, the same repeats and the same
binary, with the helper alone and `--display-byte-budget 0`. That
reproduces pre-byte-budget display pacing -- an ack window of 20 and a
ceiling of 41 messages -- while keeping the heat change's counting,
which has no flag. So it isolates the byte budget, and does not
recover the state of the tree before the byte budget and the heat
counting landed. The argument reached andris on both checks: `host.txt` ends `(andris 0.2.0, commit
9e09301) args --display-byte-budget 0`, and `budget waits` is 0 with
`budget_wait_ms` 0 in all sixteen sessions, against 1 to 12 waits a
case with the budget on. `window waits` is now non-zero in fourteen of
the sixteen, which is the window moving from 4 back to 20.

| Cell | Budget on | Budget off | Difference |
|---|---|---|---|
| 20 ms / 50 Mbit busy | 42.5 | 41.8 | on +0.7 |
| 20 ms / 50 Mbit heavy | 43.7 | 40.9 | on +2.8 |
| 80 ms / 10 Mbit busy | 106.4 | 105.4 | on +1.0 |
| 80 ms / 10 Mbit heavy | 105.9 | 103.8 | on +2.1 |
| 80 ms / 5 Mbit busy | 108.5 | 110.7 | on -2.2 |
| 80 ms / 5 Mbit heavy | 104.3 | 108.2 | on -3.9 |
| 150 ms / 2 Mbit busy | 192.2 | 193.0 | on -0.8 |
| 150 ms / 2 Mbit heavy | 194.9 | 193.1 | on +1.8 |

**The byte budget is invisible in the keypress median and large in the
backlog, and that is the result worth keeping.** A reader of the table
above on its own would conclude the budget bought nothing: every
difference is under 4 ms, the sign changes from cell to cell, and the
rig's own repeat-to-repeat spread in this run reaches 8.6 ms, so none of
these differences is a quantity this rig can resolve. The display
channel's own counters say something quite different. At the three heavy
slow cells the ack lag is five to six times worse with the budget off --
2646 ms against 442 ms at 150 ms / 2 Mbit heavy, 852 ms against 173 ms
at 80 ms / 5 Mbit heavy, and 511 ms against 97 ms at 80 ms / 10 Mbit
heavy -- and the worst keypress follows the backlog rather than the
median: at 150 ms / 2 Mbit heavy it is 2940 ms and 2715 ms in the two
repeats with the budget off, against 658 ms and 624 ms with it, and
about half as much again at 80 ms / 5 Mbit heavy, where the p95 is 180 ms
against 123 ms. `server drops` moves the same way from the other side, falling
from 147 to 88 at 150 ms / 2 Mbit heavy and from 47 to 0 at
80 ms / 5 Mbit heavy: with no byte budget the stream is allowed to hand
frames to a channel that then holds them, instead of dropping them and
staying current. Fewer drops, worse latency.

So the two changes compose rather than overlap. The byte budget bounds
the backlog, which is what it was built to do and what the tail figures
show; the heat change is what moves the median, because with the budget
off and heat counting still in place the helper is still at 193 ms on
the cell
where in October it did not draw at all. The reason the budget does not
appear in the median is that the stream the heat map starts carries the
common case before the budget has anything to bound. Anyone reading only
the p50 table will draw the opposite conclusion from the right numbers,
which is why the counters are recorded here beside it.

Because the budget on is no worse than the budget off in every cell by
the 10%-or-5 ms rule -- the largest difference being 3.9 ms, and in the
budget's favour -- `--display-byte-budget` has served its purpose and
the budget becomes unconditional.

**A tail at 150 ms / 2 Mbit heavy, reproducible across both repeats.**
With the budget off, the worst sample is 2.9 s and 2.7 s against a
193 ms p50, with 8.0 s of accumulated window wait and 2.6 s of ack lag.
That is an unbounded message window doing on a starved link exactly what
the byte budget was built to stop, so it is evidence for the budget
rather than an anomaly wanting its own explanation. It does not appear
with the budget on, where the same cell's worst sample is 658 ms.

### What the counters attribute

All sixteen helper cases in the three-display run created exactly one
video stream and sent zero bitmap draws. In October the stream did not
start at all on the slow cells; it now starts on every link. None
recorded a single window wait, while `budget waits` runs from 1 to 12 a
case and `budget_wait_ms` from 12 ms to 7713 ms -- so the byte budget,
not the message window, is what the display channel blocks on. `server
drops`, a stream frame not captured because the window was full or the
budget had no room, scales straight with how starved the link is: 0 at
20 ms / 50 Mbit busy, 20 and 47 at the two 80 ms / 5 Mbit cells, and 147
at 150 ms / 2 Mbit heavy. Dropping those frames rather than queueing
them is what keeps the tail short; the stream existing at all is what
moves the median. Each case's measured
`ping_ms` tracks its profile's shaped round trip, so the shaping took.
Repeat agreement is tight: every helper pair's two medians agree within
4.1 ms, and the pairs that spread are all `off` on a slow cell -- 79 ms
at 80 ms / 10 Mbit heavy and 52 ms at 80 ms / 5 Mbit heavy, which are
3.8% and 1.0% of their cells, and 15 ms at 20 ms / 50 Mbit busy, which
is 12% of a 128 ms cell and the widest proportional gap in the matrix.

**The first of the two things the baseline matrix found and left alone
is now closed.** *Found and not fixed* above says that stream creation
is the switch, that the ack window is what holds it shut, and that
every slow cell is a cell with no stream. That is no longer true of
any cell in this matrix: every case started a stream, on every link,
with the budget on and with it off. The second of the two, a probe
failure being indistinguishable from a rig fault by the output
directory alone, stands and bit this run exactly as written.

### spice-server's own streaming is now the slower of the two

`streaming-video=all` is 7299 ms at 150 ms / 2 Mbit heavy against the
helper's 195, and at 80 ms / 5 Mbit heavy its p95 is 681 ms and its
worst sample 1522 ms against the helper's 123 ms and 145 ms. At the fast
end the helper is still a few milliseconds behind it -- 7.7 ms at
20 ms / 50 Mbit busy and 3 to 5 ms in three other cells, the same shape
the baseline matrix found -- so what has changed is the bottom end of
the range and not the top.

This is recorded as a finding and deliberately not explained. Nothing in
this work touched anything inside spice-server: the two displays differ
only in which process decides what to encode and when to send it, and
the figures above say which of them now copes with a starved link. Why
spice-server's own streaming degrades the way it does on these cells is
not something these counters can evidence -- they are andris's, and
andris is not in that path -- and a mechanism asserted without evidence
would be speculation dressed as a measurement. It is a property of two
designs under a starved link rather than a regression in either. The
question of what spice-server is doing there is open, and it is not this
work's to close.

### Cells not run

* **The `80 ms / 50 Mbit` profile.** The D-Bus display spike measured
  it, the baseline matrix did not adopt it, and neither of its cells is
  one the criterion turns on, so it is out of this comparison's scope.
* **The spike's unshaped and idle rows.** The rig shapes the link by
  construction, so it cannot produce them.

### Limits and anomalies

Neither run wrote a `qemu-died`, `andris-died` or `setup-failed` marker
anywhere, and no process started by either run was left alive. The one
failure in the matrix, `150 ms / 2 Mbit heavy` with streaming off, is a
probe that drew nothing rather than anything that crashed, and it is
invisible in the markers.

`summarise.py` reports the helper's ack window as `other` in all eight
cells, because the window is andris's rather than spice-server's 20 or
40, so its `2W+1`, ceiling and in-flight columns read `nan` on every
helper row. The display Mbit/s taken from `/metrics` is `nan` in the
150 ms cells. Neither is a failure of the run.

The fourth corner of the comparison -- the byte budget on with heat
counting off -- was not run. Two cells of it were measured on
2026-12-13, and with the budget and the heat counting shown here to
compose rather than to overlap, nothing in this run's conclusions
turns on the missing corner.
