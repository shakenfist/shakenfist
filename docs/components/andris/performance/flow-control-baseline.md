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
   ANDRIS_REF=3cd90ad tools/shaped-link/build-andris.sh "$SCRATCH/andris"
   ```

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
being what andris asked for on every channel at the time. A display
channel paced by `--display-byte-budget` now asks for four instead, so
read the arithmetic below as the state these figures came from rather
than as andris's behaviour today.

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

Phase 1's figures above were taken with a counter that recorded only
waits which *began before a frame*. The complete counter -- which moved
into `ChannelConn::wait_for_room` and the `ACK` handler so that every
call site is covered -- landed in `22e6df7` and `b923cbb`, after the
matrix had run. Phase 2 re-measured two cells with it, built at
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

### The verdict against phase 2's gate

Phase 2's decision 1 committed, before these figures were known, to
building a byte budget only if the slow cell showed window waits over
10% of wall-clock session time, or a mean wait per episode above 33 ms.
Measured: **92.8% and 4414 ms**. Both limbs are met, by factors of nine
and of a hundred and thirty, so the gate opens and the phase proceeds.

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

## Phase 3: heat counted at the platform's rate, 2026-12-14

Phase 3 changes what makes a tile hot: changes are counted at the
platform's rate rather than at the rate the ack window lets frames be
sent. The claim under test is the loop named above. Phase 1 measured
`streams_created` of 0 on 150 ms / 2 Mbit busy because sends were spaced
too far apart for any tile to reach the hot threshold, and the absence of
a stream kept the sends spaced. This run asks whether a stream now starts
on that cell, and what keypress-to-draw latency does when it does.

Rows that differ from the *Host and versions* table above; everything
else there is as before.

| Item | Value |
|---|---|
| Date | 2026-12-14, 12:20 to 12:28 AEDT |
| Host kernel | 6.12.121+deb13-amd64 (the table above says 6.12.118) |
| andris | `5b56837` (`flow-control-phase-03-heat`), built by `build-andris.sh` from the primary clone with `ANDRIS_REF=5b56837`; the clone's `git rev-parse --short HEAD` reported `5b56837` and the binary reports `andris 0.2.0`. It carries phase 2's byte budget (`4a5489e`) as well as phase 3's change; the 2026-12-13 re-measurement's `22c9f8d` had neither |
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
waiting is on phase 2's byte budget: three or four episodes of about
0.9 s each.

### What this run shows

**A stream started, in both repeats, and keypress-to-draw latency fell
from seconds to about 190 ms.** That is about 40 ms above the 150 ms the
link is shaped for, and the ack lag fell from 9.15 s to 0.18-0.20 s.
The display went from 758 jpeg draws to about 55 lz4 draws, a few jpeg
draws and a video stream of about 1230 frames, and the mean display
message dropped from 54.5 KiB to 2.8 KiB.

**This run cannot separate phase 3 from phase 2.** The binary has both,
and no run isolated either: the only earlier figures for this cell are
from before the budget existed. What is established is the combination.
Whether the budget alone would have started a stream is untested, and
the budget's own design does not obviously cause one, since it paces
bytes and says nothing about how a tile's heat is counted; but that is
reasoning, not measurement.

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
