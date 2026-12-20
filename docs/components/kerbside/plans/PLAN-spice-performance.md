# SPICE session performance, in Kerbside and upstream

## Prompt

Before acting on this plan, read the kerbside proxy relay
(`rust/kerbside-proxy/src/relay.rs`, `listen.rs`,
`backend.rs`), the latency loadtest (`loadtests/latency/`)
and the direct-qemu harness (`docs/direct-qemu-harness.md`).
The upstream claims below cite the reference clones under
`/srv/src-reference/` (qemu, spice, libvirt, the kernel) at
the commits named in the Situation section. Re-check a
citation before you build on it: these trees move, and a
line number is only a pointer. Ground every claim in the
code rather than in this document, and flag uncertainty
rather than guessing.

## Situation

On 2026-09-23 we asked: if we could change anything in qemu,
spice-server, libvirt or the Linux kernel, what would most
improve the performance or quality of SPICE sessions for
Kerbside and Ryll? Four research agents surveyed the display
pipeline, the transport and authentication model, the kernel,
and the pain points already recorded in Kerbside, Ryll and
kerbside-patches. The sources read were qemu 30e8a06b64
(2026-06-29), spice 91d42c4d (2026-06-30) and linux
c537e12daeec. The management session spot-checked the main
claims against source. What follows is the result, ranked.

### The findings that shape this plan

1. **Kerbside hides congestion from spice-server.** The proxy
   sets only `TCP_NODELAY` and keepalive
   (`rust/kerbside-proxy/src/listen.rs:100,169`). The relay
   pump reads, forwards each message with `write_all` and
   flushes (`relay.rs:211-352`). Backpressure therefore reaches
   spice-server only after two things fill: the client leg's
   autotuned send buffer and the backend leg's receive buffer.
   Both can reach megabytes, which is seconds of stale frames
   at WAN rates. spice-server's own defences, the channel
   "blocked" state and pipe frame dropping
   (`red-channel-client.cpp:665,685`, `video-stream.cpp:354`),
   rely on its socket stalling, and the proxy prevents that.
   The kernel already has the fix, `TCP_NOTSENT_LOWAT` plus
   capped socket buffers, through `socket2`, which we already
   depend on. No upstream change is needed.
2. **qemu's non-GL SPICE display path defeats spice-server's
   video detection.** This path serves virtio-gpu, std-vga and
   qxl in VGA mode.
   - `ui/spice-display.c:375-391` unions all damage into a
     single bounding box.
   - `qemu_spice_create_update` (`:194-258`) diffs that box
     against a mirror in 32-pixel columns and emits one
     `DRAW_COPY` per column run.
   - Each update is copied twice.
   - Updates wait for a fixed 30 ms timer
     (`include/ui/console.h:39`).
   - spice-server starts a stream only after 20 consecutive
     same-geometry copies of at least 96x96
     (`server/video-stream.h:32-38`). Column-shaped drawables
     rarely qualify, so video on virtio-gpu falls back to
     bitmaps. That explains Ryll's unmeasured OPEN-QUESTIONS Q3
     and undercuts "move off QXL" as a standalone answer. The
     move is still right, because QXL's command ring exhaustion
     and resolution cliff are structural, but it only pays off
     once this path is fixed.
3. **spice-server's authentication model is the main
   constraint on brokering.**
   - There is one password per VM (`reds.cpp:3931-3961`).
   - It is re-checked with `strcmp` against one global expiry
     on every channel link (`reds.cpp:2087-2110`).
   - It is carried in RSA-1024 OAEP with SHA-1 and limited to
     60 bytes.

   Minting a second ticket revokes the first viewer.
   `PLAN-proxmox-source.md` meets this directly, and it puts a
   ticket lifetime floor under every late-opened channel. Fixing
   it upstream means spice-server, qemu QMP, libvirt and every
   platform adopting the change: years.
4. **qemu already offers a supported out-of-process display
   interface, and there is precedent for a Rust server on it.**
   - `-display dbus` (`ui/dbus-display1.xml`) exports:
     - scanout, and per-rectangle `Update`s;
     - shared-memory `ScanoutMap`/`UpdateMap`, and DMABUF;
     - cursor, keyboard, mouse and multitouch;
     - clipboard;
     - audio in and out;
     - chardevs, which covers vdagent and usbredir.
   - libvirt supports `<graphics type='dbus'/>` (since 8.4).
     Since 11.1 it launches an external Rust `qemu-rdp` helper
     against it (`docs/formatdomain.rst:6898`).
   - A SPICE server built the same way, as a per-VM helper
     reusing Ryll's `shakenfist-spice-protocol` server
     primitives, would sidestep findings 2 and 3 together:
     - it takes damage without going through
       `spice-display.c`;
     - it chooses its own codecs, including hardware H.264
       from the dmabuf;
     - it defines its own ticketing.
   - qemu's SPICE modules (`ui/meson.build:176-188`) are not an
     alternative plug point. `util/module.c:176-186` refuses
     modules from any other build.
   - A drop-in `libspice-server.so` is possible, since it is a
     stable ABI of about 99 symbols. It would still receive
     drawables that qemu has already mangled in finding 2.

### What the first measurements changed

The findings above are the research as written on 2026-09-23.
Measurement the same day overturned two of them and sharpened a
third. They are left in place so that the correction stays
visible.

- **Finding 1 does not hold. Phase 1's result is null.** At
  80 ms / 10 Mbit with a busy display, a keypress takes about
  2.1 s to draw, so the symptom is real. But capping the
  proxy's buffers made no measurable difference to latency or
  throughput. The reason is spice-server's per-channel ACK
  window: it stops sending once twice its window (20 messages,
  or 40 in low-bandwidth mode) is unacknowledged
  (`red-channel-client.cpp:636-641,1142`). The acknowledgements
  come end to end from the client, so the proxy's buffers only
  change *where* the roughly 2.5 MiB backlog sits (proxy or
  qemu), not how large it is. Frame dropping also engages while
  waiting for an ACK, so no socket stall is needed for it. The
  window also caps throughput on high-BDP links: 80 ms / 50 Mbit
  carried only 17.9 Mbit/s of an activity that fills the link at
  20 ms. The lever that could matter is the size of that window:
  byte- or RTT-aware ACK pacing, either in Kerbside (which
  relays the client's ACKs) or upstream. See
  `docs/performance/proxy-backpressure.md`.
  - *Observed 2026-10-28* (phase 3 step 2,
    `docs/performance/ack-window.md`): the relay now follows the
    window. The backlog bound holds exactly, with the relay's
    in-flight count peaking at 81 (2W+1, W=40) and never higher.
    The throughput cap does not: at 80 ms / 50 Mbit the busy
    activity delivers about 93% of the messages the guest offers,
    and is at the window's limit only about a third of the time.
    What keeps the bitrate low is small JPEG draws, because
    spice-server judges any 80 ms link slow, which also sets W to
    40.
- **Finding 2 was right about fragmentation and wrong about
  its shape.**
  - `RED_STREAM_MIN_SIZE` is an *area* (96x96 pixels), not a
    per-dimension minimum. So qemu's 32x360 columns do become
    streams, just 18-19 separate 32-pixel-wide ones rather than
    none.
  - qemu also defaults to `streaming-video=off`
    (`ui/spice-core.c:811`). Out of the box nothing streams, so
    deployments should set `filter`.
  - The phase 2 prototype replaced those 19 slivers with a single
    480x360 stream. It cut display bytes about 4x, halved qemu's
    CPU use, and took damage-to-command latency inside qemu from
    a 14 ms p50 to 0.2 ms.
- **A kernel bug sits underneath finding 2.**
  - From 6.8 onwards, Linux virtio-gpu guests report the whole
    plane as damage on every commit. `virtgpu_plane.c:119` sets
    `ignore_damage_clips` whenever the framebuffer changes, the
    duplicate-state helper copies it forward
    (`drm_atomic_state_helper.c:353`), and nothing clears it.
  - vmwgfx has the same pattern (`vmwgfx_kms.c:121`).
  - A one-line fix was verified with a rebuilt module.
  - This, not qxl damage clips (ranked item 5), is the kernel
    change that matters.
- **Most of the 2.1 s was qemu's default configuration**
  (re-baseline, 2026-09-24,
  `docs/performance/streaming-rebaseline.md`).
  - With `streaming-video=all`, stock qemu draws a keypress at
    80 ms / 10 Mbit under heavy activity in 166 ms p50 (389 ms
    p95), against 2136 ms with streaming off. At 80 ms / 50 Mbit
    and 20 ms / 50 Mbit it reaches the idle floor.
  - `filter` does not help. It never streams the pure-noise
    activity, and on the smoother one at 80 ms / 10 Mbit it was
    worse than streaming off (399 ms against 183 ms).
  - The qemu v2 series regresses whenever content is not
    streamed. Its whole-region drawables are about 1.2 MB each,
    and spice-server's ACK window counts messages, not bytes, so
    the backlog grows about twentyfold: about 5 s at the start of
    every stream at 80 ms / 10 Mbit, and 8 s in steady state for
    non-streamable content. That is the most direct evidence yet
    for phase 1's ACK-window explanation.
  - The kernel fix made no difference to this DIRTYFB-based
    guest.

### The wider ranked list

These are not all phases of this plan; see Execution and
Future work for what is scheduled.

| # | Change | Where | Upstream odds |
|---|--------|-------|---------------|
| 0 | Proxy socket backpressure (disproven by phase 1) | Kerbside | Ours |
| 1 | Rect-list damage, damage-driven pacing, no column slicing, one copy | qemu `ui/spice-display.c` | Good |
| 2 | Per-session, scoped, one-time tickets; secondary channels authenticate by `connection_id` | spice-server, qemu, libvirt | Medium |
| 3 | Lossless refinement when idle, and real damage for remote `gl=on` | spice-server, qemu | Plausible |
| 4 | Vendor-neutral hardware encode, enable the dormant H.265 path, 60 fps ceilings, faster bitrate ramp | spice-server `gstreamer-encoder.c` | Very plausible |
| 5 | Atomic `FB_DAMAGE_CLIPS` in the guest qxl driver | Linux `drivers/gpu/drm/qxl` | Slow (dormant driver) |
| 6 | Link-quality hint from the proxy; client-initiated RTT ping | spice-server, spice-protocol | Medium-high |
| 7 | Disconnect reasons, ticket id and per-channel stats in QMP events | spice-server, qemu, libvirt | High |
| 8 | Token auth inside TLS replacing RSA-1024/SHA-1 | spice-protocol, spice-server | Medium-high |
| 9 | `NUM_TRACE_ITEMS` 8 to 64; GLZ invalidations in the zlib fallback (GLZ half withdrawn 2026-10-30: not a server defect, see phase 5) | spice-server | High |

Ruled out: kTLS, splice, `MSG_ZEROCOPY` and io_uring
zero-copy in the proxy. Kerbside must parse plaintext and
re-encrypt each leg, and SPICE runs at tens of Mbit/s, so
copies are not the bottleneck. A virtio-gpu "this region is
video" hint was also ruled out: it needs a virtio spec change
plus compositor cooperation, and precise damage gets most of
the benefit.

Things that already work and we do not use:
- remote `gl=on` with hardware H.264 (spice-server 0.15.3 or
  later);
- `virDomainOpenGraphicsFD` with skipauth, for a co-located
  proxy. It is blocked only because `reds_security_check`
  treats AF_UNIX as insecure (`reds.cpp:2193`);
- TLS session resumption on the backend leg.

## Mission

Make SPICE sessions through Kerbside measurably faster and
better looking, in three horizons:

- **now**, in our own code (the proxy);
- **soon**, through small upstream patches to the in-qemu
  SPICE path that existing Nova and oVirt deployments will run
  for years, and by having Kerbside re-encode the display for
  clients on slow links, which works against any qemu;
- **later**, by testing whether a Rust SPICE server on qemu's
  D-Bus display is a better foundation than spice-server, and
  whether carrying a session's channels over one QUIC
  connection between ryll and Kerbside beats a TCP connection
  per channel.

Every change is measured before and after; Kerbside has no
recorded latency figures today (the latency loadtest only
uploads CI artifacts), so producing a baseline is part of the
first phase.

## Open questions

1. **How do we measure a WAN link?** Answered by phase 1: see
   `tools/shaped-link/`. The rig runs entirely inside an
   unprivileged user network namespace, with netem on both ends
   of a veth pair. It also needs `gso_max_size 1500
   gso_max_segs 1`, or netem counts 64 KiB GSO packets as
   single packets. Running it in CI is still an open choice.
2. **Where do upstream patch series live?** Decided on
   2026-09-23: in shakenfist/kerbside-patches, next to the
   patches we already carry.
   - That repository's tooling is shaped around OpenStack and
     discovers projects as `./<project>/config.yaml`. The
     series therefore live one level deeper, under
     `upstream/qemu/` and `upstream/linux/`, where none of it
     looks. A `release` value of their own was considered and
     rejected, because not every tool filters on release.
   - Those projects also need a non-OpenStack test path
     (build, then the measurement rig) and a mailing-list
     submission path (`git send-email`/b4, not Gerrit).
   - Adapting kerbside-patches is planned in that repository.
   - The son-of-SPICE helper, being a program rather than a
     patch series, will still want its own repository if phase 4
     says go.
     - *Superseded 2026-10-29 by phase 4:* the helper is a
       `qemu` platform in andris (shakenfist/andris#56), so it
       needs no repository of its own.
3. **Does Kerbside's role change if phase 4 succeeds?** Partly
   decided on 2026-09-24: Kerbside stays in front of any
   helper, because hypervisor ports are never exposed to
   clients. What remains open is how much of ticketing and
   firewalling moves into the helper, and that is an output of
   phase 4, not an input.
   - *Answered 2026-10-29 by phase 4*
     (`docs/performance/dbus-display-spike.md`): Kerbside
     fronted andris exactly as it fronts spice-server, with no
     proxy or firewall change. Ticketing stays a ticket the
     helper reads from a private file, which whatever launches
     the helper must share with Kerbside's source.
4. **Transcode or relay: who decides, and when?** Phase 3's
   question. Once Kerbside re-encodes a display channel it owns
   the client's cache state (pixmap cache, GLZ dictionary,
   stream IDs). The plan does not yet know whether a session
   can move back to relay mid-flight: reconnecting the backend
   display channel, plus `INVAL_ALL_PIXMAPS` and a surface
   destroy and recreate on the client, might do it. If it
   cannot, the choice is made per session at connect, from
   measured RTT, a client hint, operator policy per source, or
   some mix, and a session that moves from office Wi-Fi to LTE
   keeps its first choice for its lifetime. The alternative,
   always transcoding with a near-lossless LAN mode, removes
   the choice at the cost of CPU on every session.
   - *Answered 2026-10-28 by phase 3*
     (`docs/performance/transcoding-spike.md`): once, at
     connect. A session can move between modes (all 56 switches
     in the final runs completed, the proxy ready in 22 to
     37 ms), but only against a relay without GLZ or streams,
     with clients that restart their ACK count on `SET_ACK`,
     and at the price of a full redraw per switch (1.3 s at
     80 ms / 10 Mbit). GLZ is out because spice-gtk's GLZ
     window outlives the channel; streams because spice-server
     0.15.2 crashes when a display channel connects while
     streams exist. Always-transcode is ruled out: 0.27 to 0.29
     cores per busy session on a LAN, for no visible gain. With
     phase 3's no-go every session is relayed, so the choice
     that matters is qemu's `streaming-video`, per hypervisor.
     If transcoding is revisited, the mode belongs to operator
     policy per source, carried in the authorisation reply.

## Execution

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. Proxy backpressure and a WAN baseline | [PLAN-spice-performance-phase-01-proxy-backpressure.md](/components/kerbside/plans/PLAN-spice-performance-phase-01-proxy-backpressure/) | Complete | 52046167f8 (#478) |
| 2. qemu damage path: prototype and measure; carry qemu, submit the kernel fix | | Complete | kerbside-patches b53aa39c7e (#1748), kerbside-patches b54ff4f4fc (#2170) |
| 3. Display transcoding in Kerbside: feasibility spike (verdict: no-go) | [PLAN-spice-performance-phase-03-transcoding.md](/components/kerbside/plans/PLAN-spice-performance-phase-03-transcoding/) | Complete | 2e19d737aa (#489), ryll fdb5ead5b4 (#406), eab2c572cf (#494), 9d1b64deae (#505), 13e9e2eb (#581), bba71155 (#616), 7919eadf73 (#630) |
| 4. Son of SPICE: D-Bus display feasibility spike (verdict: no-go, as measured) | [PLAN-spice-performance-phase-04-dbus-spike.md](/components/kerbside/plans/PLAN-spice-performance-phase-04-dbus-spike/) | Complete | andris 9a997a3 (#56), a90f17ff90 (#637) |
| 5. spice-server patches, measured: codec choice, the connect crash, trace ring, 60 fps, hardware probing | [PLAN-spice-performance-phase-05-spice-server.md](/components/kerbside/plans/PLAN-spice-performance-phase-05-spice-server/) | Complete | 46c3e9857c (#654), kerbside-patches 2d7b626422 (#2024) |
| 6. Push audit of phases 1-5 (kerbside, kerbside-patches and ryll #406) | [PLAN-spice-performance-phase-06-push-audit.md](/components/kerbside/plans/PLAN-spice-performance-phase-06-push-audit/) | Complete | 2a34fe7ea9 (#668), 17a31ebf75 (#701) |
| 7. QUIC client leg: experiments (verdict: no-go, as measured) | [PLAN-spice-performance-phase-07-quic-experiments.md](/components/kerbside/plans/PLAN-spice-performance-phase-07-quic-experiments/) | Complete | e0f53fb04a (#716) |
| 8. QUIC client leg: implementation (abandoned: phase 7's gate said no-go) | | Abandoned | |
| 9. Push audit of phases 6 and 7 (kerbside) | [PLAN-spice-performance-phase-09-push-audit.md](/components/kerbside/plans/PLAN-spice-performance-phase-09-push-audit/) | Complete | 163c56c663 (#720), 8a9e6ff6dd (#723) |

**Phase 1** sets `TCP_NOTSENT_LOWAT` on the client leg and caps
the backend leg's receive buffer, with the values made
configurable. It measures keypress-to-draw latency over a shaped
link, before and after, which produces Kerbside's first recorded
latency figures.
- The result is null (see "What the first measurements
  changed"). The options ship defaulted off.
- The lasting outputs are the shaped-link rig and
  `docs/performance/proxy-backpressure.md`.
- BBR was not measured: the host has no `tcp_bbr` module, and
  an unprivileged namespace cannot load one.
  - *Corrected 2026-11-12 by phase 7:* the module is present, at
    `/lib/modules/6.12.115+deb13.1-amd64/kernel/net/ipv4/tcp_bbr.ko.xz`;
    it was simply not loaded, so
    `tcp_available_congestion_control` offered only reno and
    cubic. The second half of the note holds — an unprivileged
    namespace cannot load it — but root on the host can, which
    is what the rig's own `CC` variable documents. Phase 7 loads
    it to run a BBR arm.

**Phase 2** started on 2026-09-23 as an out-of-tree prototype.
It is a patch series against qemu `ui/spice-display.c`,
measured with Ryll in headless mode against a virtio-gpu guest.
The prototype, its v2 and a companion kernel patch for the
virtio-gpu damage-clip bug have all reported (below). Both
series and their rigs were imported into kerbside-patches
(`upstream/`), which merged on 2026-09-24 as b53aa39c7e (#1748).
What remains is the dri-devel submission of the kernel fix;
qemu is carried downstream, not submitted (below).
  - *Outcome:* the kernel fix went to dri-devel on 2026-11-30, as
    a single patch with no cover letter, which closes the phase.
    The send was recorded in kerbside-patches as b54ff4f4fc
    (#2170), and the `submitted` block in that repository's
    `upstream/linux/config.yaml` is the authority for where and
    when it went. The phase delivered the submission rather than
    the landing, so its `Merged` cell names that pull request
    instead of a `linux <sha>`. The dri-devel review is upstream's
    to give, and anything it asks for is staged from
    `upstream/linux/` in kerbside-patches (see Future work).

Its `Merged` cell records `kerbside-patches <sha> (#pr)` for the
import, and `linux <sha>` once the kernel fix lands. The push
audit cites the dri-devel review for the kernel fix. The carried
qemu series has no upstream review, so its audit is
kerbside-patches' own.
  - *Corrected 2026-10-31 by phase 6's survey:* kerbside-patches
    has no `PUSH-AUDIT.md`, and its upstream-series push audit
    has not run, so there is no audit of the import to cite.
    Phase 6 applies the shared block's floor checklist to it
    instead, and reviews the carried qemu series itself.

Both have now reported, and each upstream has its own
contribution rule.

- **qemu v2 is finished, but it cannot go upstream as written.**
  - What v2 contains:
    - four patches, with the damage list split out into
      `ui/spice-damage.c`;
    - a 12-case unit test;
    - pacing through the existing `max-refresh-rate` option;
    - a new split on column gaps.
  - How it performs:
    - it is as fast as or faster than upstream's column diff in
      every worst case benchmarked;
    - it improves std-vga, qxl-VGA and two-head virtio, with no
      regressions.
  - The blocker is policy. qemu's
    `docs/devel/code-provenance.rst:293-297` declines any
    contribution believed to include or derive from AI-generated
    content, and names Claude. Research use is explicitly
    allowed.
  - The routes open are:
    - send the problem statement and measurements, and let a
      human write the code;
    - rewrite the series by hand, using this as a reference;
    - ask qemu-devel for an exception.
  - Decided 2026-09-24: carry the series downstream in
    kerbside-patches (`upstream/qemu/`, per its
    `docs/plans/upstream-series.md`) while Michael gets familiar
    with qemu. A hand rewrite for upstream stays possible later,
    and phase 4 may make it moot: a D-Bus helper bypasses
    `ui/spice-display.c` entirely, although Nova and oVirt
    deployments would keep running in-qemu SPICE.
  - The SPICE section of qemu's MAINTAINERS is orphaned. The only
    recipient `get_maintainer.pl` returns is Marc-André Lureau,
    as Graphics "odd fixer".
- **The kernel accepts AI-assisted patches under conditions.**
  - `Documentation/process/coding-assistants.rst` accepts them
    with an `Assisted-by:` tag, provided the human adds their own
    `Signed-off-by`.
  - drm-misc-next already fixes virtio-gpu: a9cc9905ddb7, which
    depends on 730f8554f35c. Neither commit is tagged for stable,
    so 6.8-7.3 stay broken, and vmwgfx is still affected.
  - The drafted patch is a one-line core fix: clear the flag in
    `__drm_atomic_helper_plane_duplicate_state`, as that helper
    already does for `fb_damage_clips`. It is tagged Fixes
    35ed38d58257 and Cc stable v6.8+.
  - It was verified on 6.12.101 with a rebuilt
    `drm_kms_helper.ko`. With the fix, the plane flushes 480x360
    and 80x28 regions instead of the full 1280x800.
  - Maintainers may prefer a vmwgfx-only patch plus a stable
    backport request for the misc-next pair.

**The v2 series needs a size cap before anyone runs it on a
slow link.** The re-baseline showed it regressing badly whenever
a large region is sent as a bitmap rather than a stream (see
"What the first measurements changed"). Splitting damage larger
than some byte budget into bands would keep v2's single stream
while bounding what one ACK-window message can carry. This
applies to the series carried in kerbside-patches.

The prototype also turned up these problems:
- spice-server 0.15.2 crashes in `VideoStreamClipItem`'s
  destructor when a client connects while streams already
  exist. The re-baseline hit it on every streaming case until
  the rig delayed the guest's activity past the connect. In
  production it means a user reconnecting to a VM that is
  playing video crashes that VM's qemu, which matters more now
  that streaming is the main lever (Future work).
  - *Narrowed 2026-10-30 by phase 5:* only a client that sends
    its codec preference before spice-server has handled
    `SPICE_MSGC_DISPLAY_INIT` triggers it, as Ryll does.
    remote-viewer does not.
- Ryll has three issues: H.264 streams from spice-server never
  decode (ryll#398, openh264 `dsNoParamSets`); `--capture`
  panics outside a runtime (ryll#399); and `display.pcap` loses
  message alignment (ryll#400).

**Phase 3** (added 2026-09-24) is a time-boxed spike in which
Kerbside re-encodes the display channel for clients on slow
links, instead of relaying it unchanged. It comes before the
Son of SPICE spike for three reasons:

- **It works against the qemu that is already deployed.** Nova
  and oVirt run in-qemu SPICE and will for years; this helps
  them with no hypervisor change.
- **It fixes what phase 1 found.** Today spice-server's ACK
  window spans the client's link, so a long, fat link caps the
  server and the pipe fills with stale frames. If Kerbside
  terminates the display channel, it acknowledges spice-server
  at LAN speed. It then sends the client the latest screen
  state whenever the client socket can take more, dropping what
  the link cannot carry. `TCP_NOTSENT_LOWAT`, which did nothing
  in relay mode, becomes the pacing signal. Frame dropping moves
  to the one component that sees both links. For transcoded
  sessions this replaces the ACK-pacing item in Future work.
- **It builds the output half of Son of SPICE.** The component
  that turns screen state into an encoded stream suited to the
  link is the same one a D-Bus helper needs. With it in hand,
  phase 4 reduces to swapping the input side: D-Bus scanouts
  instead of a SPICE display channel.

**Re-scoped on 2026-09-24** after step 0's re-baseline
(`docs/performance/streaming-rebaseline.md`). The second reason
above is much weaker than it was written: `streaming-video=all`
on stock qemu already takes the 2.1 s case to 166 ms p50, leaving
transcoding about 70-100 ms of p50 and 200-300 ms of p95 to win
on the worst link measured. The phase stays, argued instead on:
- **image quality:** `all` streams animated text lossily, while
  a transcoder can send text losslessly and video lossily;
- **codec choice that does not depend on what spice-server and
  the client negotiate,** including when the client cannot
  decode what the server would pick (ryll#398, #477);
- **links slower than 10 Mbit,** which the rig has not measured
  yet;
- the second half of Son of SPICE, unchanged.

Cheaper work comes first, because the re-baseline showed where
it pays: fixing #477; a band-size cap for the carried v2 qemu
series; reproducing the spice-server 0.15.2 connect crash on
spice-server master; and a `streaming-video` recommendation for
operators (Future work). The spike's measurements add a
sub-10 Mbit profile and an image-quality score for `all` against
transcoding, since those are now its case.

Most of the pieces exist in Ryll:
- `shakenfist-spice-renderer` keeps SPICE surfaces current (its
  `display/` and `surface_mirror.rs`), and headless mode already
  runs it without a window;
- `encoder/` has an openh264 encoder task behind a `FrameSource`
  trait;
- `shakenfist-spice-webrtc` is the browser bridge `ryll --web`
  uses.

Kerbside already depends on Ryll's protocol crate, and the two
legs are already negotiated separately, but not usefully. The
client leg answers with fixed caps (`session.rs`), and the
backend leg always advertises Ryll's `DEFAULT_DISPLAY`
(`shakenfist-spice-protocol/src/link.rs:596`), whatever the real
client said. That is a bug in today's product (#477), and every
measurement so far used Ryll's capabilities. Transcoding needs
the same fix: capabilities chosen per connection, which the ryll
crate cannot take today. The new code beyond that is the half
that emits a SPICE display channel to the client.

Output modes, in the order to build them:

1. **Relay** (today's behaviour), for LAN clients. No added
   latency.
2. **SPICE out, re-encoded.** Kerbside emits its own display
   channel. It streams the busy region in whichever codec the
   client advertises (MJPEG, VP8 or H.264), uses lossy JPEG for
   static drawing, and drops frames the link cannot absorb.
   - Stock remote-viewer works unchanged.
   - Only display channels are terminated. Cursor, inputs,
     audio and USB stay plain relays, so this is much smaller
     than `ryll --web`.
   - On the backend leg Kerbside advertises `MULTI_CODEC` with
     no `CODEC_*` bits, so spice-server has no stream encoder to
     pick and the picture is compressed lossily only once. This
     has to be precise: a client without `MULTI_CODEC` still
     gets MJPEG (`server/video-stream.cpp:801-835`). What
     spice-server does when no encoder is available, which is
     presumably to keep sending plain drawing, is not yet
     verified. It also sidesteps ryll#398, the broken H.264
     decode.
3. **WebRTC out,** for browsers: `ryll --web` moved into
   Kerbside. It brings UDP and loss handling, but Kerbside
   would have to terminate every channel, so it is a later
   step and is not in this spike. It raises the same UDP
   exposure question as phase 4's QUIC design input (ports,
   NAT and TURN, firewall operations). That is one transport
   decision for Kerbside, to be made once for both phases.

The spike:
0. **Validate the premise and build a fair baseline** before
   building anything.
   - Phase 1's 2.1 s p50 (80 ms / 10 Mbit, heavy activity) was
     measured with qemu's `streaming-video` at its default, off
     (`docs/performance/proxy-backpressure.md:112`). Without
     streams nothing is droppable: spice-server's frame dropping
     while it waits for an ACK applies only to stream frames.
     Re-measure the rig with `streaming-video=filter`, and again
     with the phase 2 qemu series and the kernel fix. If those
     close most of the gap, the case for transcoding is
     re-argued before continuing.
   - **Done 2026-09-24**
     (`docs/performance/streaming-rebaseline.md`). They close
     most of it: `streaming-video=all` on stock qemu takes heavy
     activity at 80 ms / 10 Mbit from 2136 ms to 166 ms p50.
     What remains for transcoding is about 70-100 ms above the
     97 ms idle floor at p50 and 200-300 ms at p95, on that
     profile only. Transcoding's remaining case is image quality
     (`all` makes animated text lossy), codec control that does
     not depend on the client, and links worse than 10 Mbit,
     rather than latency on the links measured here.
   - Phase 1 attributes the throughput cap to spice-server's ACK
     window from reading the code, not from observing it.
     Confirm it directly, either by tracing `waiting_for_ack` or
     by having Kerbside acknowledge on the client's behalf in
     relay mode on the rig. That cap lifting at 80 ms / 50 Mbit
     would confirm the mechanism transcoding depends on.
1. make capabilities per connection (#477), in the ryll crate
   and in Kerbside;
2. terminate one display channel in the proxy with Ryll's
   renderer, and re-emit it as SPICE: an MJPEG stream (which
   remote-viewer decodes without GStreamer) for the busy region
   plus JPEG drawing, paced by the client socket;
3. measure it against step 0's baseline matrix. Record per
   session:
   - keypress-to-draw latency;
   - CPU on the Kerbside host, including on an unshaped LAN
     link, which is the cost of the always-transcode option in
     Open question 4;
   - image quality as SSIM and PSNR against a lossless capture
     of the same run, plus a check that text stays legible;
   - the guest's damage path (atomic damage clips or DIRTYFB),
     because of the kernel bug in finding 2.
   H.264 output cannot be measured this way until ryll#398 is
   fixed, and remote-viewer reports no timings, so the spike
   measures MJPEG only;
4. check that remote-viewer and Ryll both render the result
   correctly;
5. test whether a session can move between relay and
   transcoding mid-flight (Open question 4).

Out of scope for the spike, and each needs an answer before a
productising plan:
- multiple monitors, meaning several display channels;
- remote `gl=on`, where spice-server sends only a video
  stream, so Kerbside would have to decode H.264 (ryll#398) and
  the picture would be compressed lossily twice;
- QXL off-screen surfaces;
- seamless migration. Kerbside's allowlist relays the
  `MIGRATE*` messages, and a transcoder that holds state must
  either handle them or refuse them;
- how the firewall policy's L0 size and rate caps apply once
  the display channel is terminated rather than relayed, and to
  which leg.

Risks the spike must report on:

- **Mode switching.** Once Kerbside re-encodes, the client's
  pixmap cache, GLZ dictionary and stream IDs belong to
  Kerbside. Whether a session can go back to relay is step 5's
  question, not an assumption. The spike proposes how the mode
  is chosen (Open question 4). Adapting codec, quality and frame
  rate within a transcoded session is unaffected either way.
- **CPU and capacity.** Software H.264 at 1080p30 costs about a
  core per busy session. Idle desktops cost almost nothing,
  because the encoder only runs on damage. Kerbside nodes are
  not hypervisors, so a GPU for VA-API or NVENC there is an
  easier ask than in the compute fleet. Either way, Kerbside
  would need capacity planning per node for the first time. That
  includes what happens on a saturated node (refuse the session,
  or fall back to relay at connect) and how a multi-node
  deployment places sessions by CPU.
- **Security.** It suits the inspection-first firewall: the
  client receives only pixels Kerbside produced, which is
  content disarm by re-rendering. In exchange, Kerbside decodes
  compressed images (LZ, GLZ, QUIC, JPEG, LZ4) from
  spice-server, whose content the guest influences. Fuzzing is
  necessary but not sufficient. The decoders would otherwise run
  in the process that holds every session and the TLS keys, so a
  productised design runs one sandboxed transcoder worker per
  session: a separate process under seccomp, which also gives
  CPU accounting and a clean kill on overload. Kerbside already
  sees plaintext traffic, so it learns nothing new.
- **H.264 patent licensing.** Cisco's openh264 licence covers
  only Cisco's own binary. A build from source, shipped in the
  kerbside-proxy wheels on PyPI, would have no such cover. MJPEG
  and VP8 avoid the question. The spike can use openh264, but
  shipping H.264 output needs a licensing decision first.
- **Rendering accuracy.** A bug in Ryll's renderer becomes a
  visible artefact for every transcoded user, not only for Ryll
  users.

Its output is a go or no-go recommendation, with phase plans
for productising the SPICE-out mode, and WebRTC out, if the
answer is go. The phase 2 qemu series still pays off under
transcoding, because fewer, larger draws are cheaper to decode.

The phase plan
([PLAN-spice-performance-phase-03-transcoding.md](/components/kerbside/plans/PLAN-spice-performance-phase-03-transcoding/),
2026-09-26) grounds this sketch in the code and changes it in
four places:
- the first output is JPEG and lossless draws rather than an
  MJPEG stream. spice-gtk schedules stream frames against a
  multimedia clock that spice-server 0.16 no longer offsets, and
  a queued frame can paint over a later draw;
- MULTI_CODEC with no CODEC_* bits suppresses streams but not
  lossy draws. The backend also needs PREFERRED_COMPRESSION set
  to LZ4 to be lossless;
- the client-leg link reply is sent before authorisation and
  before the backend is dialled, so #477's fix can forward the
  client's caps to the backend but not the backend's to the
  client;
- the renderer builds openh264 from source, so the transcoder
  sits behind a build feature that the release wheels do not
  enable.

**Re-surveyed on 2026-10-28**, when ryll's RDP phase 1
unblocked step 3b (the phase plan's *Re-survey* section has
the detail). Two claims above no longer hold:
- "The new code beyond that is the half that emits a SPICE
  display channel to the client" is mostly built. shakenfist/andris,
  a Rust SPICE server exporting an X11 desktop, has a
  damage-driven, paced display output with JPEG and a lossless
  refresh. Step 3b adapts it rather than writing one.
- Step 3a is complete without a pull request of its own.
  Andris's phases 2 and 3 put server-role wire types and the
  LZ4 and JPEG encoders into ryll, and ryll's RDP phase 1
  added the slim renderer and its damage accumulator.

Steps 2 and 3b landed in #616. Steps 4 (measure), 5 (mode
switching) and 6 (the write-up) followed.

**Verdict, 2026-10-28: no-go** on productising transcoding for
SPICE clients (`docs/performance/transcoding-spike.md`).
- Transcoding wins clearly only on incompressible activity with
  streaming off on links of 10 Mbit or less (heavy activity at
  80 ms / 10 Mbit: 335 ms p50 against 2047 ms), and beats
  streaming relay only at 150 ms / 2 Mbit heavy (1459 against
  7328 ms).
- Relay with `streaming-video=all` is level with it or two to
  five times faster in every other cell, and costs the proxy
  0.011 to 0.025 cores against 0.27 to 0.29 on a LAN.
- The image-quality case did not hold: during motion the
  transcoder's JPEG spills onto text next to the activity
  (53248 pixels at about 28 dB, against streaming's 7680).
  Both end exact once motion stops.
- Switching mid-session works, but only against a relay
  without GLZ or streams (Open question 4).

The transcoder stays behind its build feature as an experiment.
The effort moves to making `streaming-video=all` safe to
recommend, whose obstacle is spice-server 0.15.2's connect crash
(Future work). Nothing from the spike is extracted into a shared
crate: andris's copy of the update pipeline stays the maintained
one.

**Phase 4** is a time-boxed spike, with three steps:
1. confirm that D-Bus `Update` rectangles for virtio-gpu
   arrive promptly and precisely, which is not yet traced
   through every device's refresh path;
2. build a minimal helper (main, display, inputs, cursor,
   LZ4, one client) on Ryll's protocol crate;
3. compare it against in-qemu SPICE on the phase 2 workload.

Phase 3 said no-go, so Kerbside contributes no output half; the
helper's is andris's own, which phase 3 measured on qemu's
display: it converges to the exact picture, and pacing on the
client socket beat pacing on an ACK window by up to two times
where the link was the limit. Step 2 is largely done
already, outside this plan: andris (2026-10-28) is a Rust
SPICE server on Ryll's protocol crate with main, display,
inputs, cursor, LZ4, JPEG, H.264 streams, an agent and audio.
Its input is an X11 display rather than D-Bus, so phase 4's
planning should start by asking whether the helper is andris
with a D-Bus input. Its output is a go or
no-go recommendation, with a proposal for a separate master
plan if the answer is go.

The phase plan
([PLAN-spice-performance-phase-04-dbus-spike.md](/components/kerbside/plans/PLAN-spice-performance-phase-04-dbus-spike/),
2026-10-29) grounds this sketch in the code and changes it in
these places:
- Step 1's trace "through every device's refresh path" is
  answered by reading qemu. virtio-gpu 2D hands the guest's
  flush rectangle to the listener with no timer. std-vga is
  polled every 30 ms in full-width scanline bands. QXL exists
  only with SPICE. The D-Bus listener neither merges nor splits
  rectangles. What remains is runtime promptness, which needs a
  listener, so step 1 now builds the helper's picture half and
  measures with it, as a gate on the rest.
- Step 2's "minimal helper" is a `qemu` platform backend in
  andris, not a new program. andris already separates its
  source from its SPICE output behind seven platform traits.
- Upstream is building helpers on this interface in other
  protocols: qemu 11.1 ships `tools/qemu-vnc`, and libvirt runs
  qemu-rdp for `<graphics type='rdp'>`. No SPICE helper exists.
- Nova and oVirt cannot configure a D-Bus display, so a go
  helps the sources we control first. The verdict must name
  which sources could attach a helper.
- No component (andris, qemu-display's servers) handles a GPU
  frame. The design inputs below need a second pipeline
  whatever the spike finds.

The helper landed in andris as shakenfist/andris#56 (merged as
9a997a3), and the shaped-link rig gained a `helper` config to
measure it (`docs/performance/dbus-helper-measurements.md`).

**Verdict, 2026-10-29: no-go, as measured**
(`docs/performance/dbus-display-spike.md`). Go needed all three
of the phase plan's criteria (decision 8):
- **Latency fails.** The helper was level with or better than
  the better spice-server config in 9 of 14 cells, within 5 ms
  of `streaming-video=all` wherever andris streamed. But it was
  worse than streaming off in four: 3492 against 2039 ms at
  80 ms / 10 Mbit heavy, 3263 against 371 ms and 6931 against
  4952 ms at 80 ms / 5 Mbit, and over 15 s against 869 ms at
  150 ms / 2 Mbit busy.
- **Cost passes.** qemu plus andris used at most 1.27 times the
  cheaper spice-server config, idle and with heavy activity
  (1.8 times with busy activity, six times on std-vga).
- **Reachability passes, narrowly.** Shaken Fist could attach a
  helper with work only in Shaken Fist and andris. Nova and
  oVirt need upstream changes, and Proxmox only an unsupported
  raw `args:` plus a hookscript. Every libvirt source also needs
  an andris attach mode that does not use QMP.

The latency failure is andris's, not the D-Bus display's. qemu
delivered every flush in 0.2 ms and its CPU and memory were flat
on every link, while andris's ACK lag reached 3 to 11 s. The
five cells it lost are exactly those where andris never
streamed: its heat map (`server/updates/heat.rs`) counts frames it has
*sent*, and on a slow link its ACK window spaced them more than
200 ms apart, so no tile ever qualified. Counting heat from what
qemu delivers, plus socket pacing, would plausibly turn the
verdict; a re-measure of the failing cells decides (Future
work). With no go, there is no proposal for a separate master
plan yet.

Design inputs for phase 4, from the low-latency streaming
stacks: NVIDIA GameStream and its open reimplementation
Sunshine/Moonlight, Amazon DCV, PCoIP and Parsec. The spike
does not build these, but it must not make choices that rule
them out:

- **The frame stays on the GPU.** Capture scanout as a dmabuf
  (D-Bus `ScanoutDMABUF`, or udmabuf for a 2D guest), convert
  RGB to YUV on the GPU, and encode in hardware (NVENC, VA-API,
  V4L2 m2m). There is no CPU readback.
- **Encoder tuned for latency, not efficiency.** That means:
  - no B-frames;
  - an infinite GOP with intra-refresh;
  - a VBV of about one frame;
  - slice output, so the first slices are sent before the frame
    finishes encoding;
  - HEVC or AV1 4:4:4 (or lossless refinement when idle) so
    that text stays sharp.
- **Loss recovery without keyframes.** The client acknowledges
  frames, and on loss the encoder invalidates reference frames
  (NVENC `nvEncInvalidateRefFrames`) and falls back to the last
  acknowledged one.
- **A UDP transport.** QUIC or DTLS-SRTP, with FEC and
  congestion control driven by continuous RTT and loss feedback.
  This avoids TCP head-of-line blocking. It is the biggest
  departure from SPICE, and it means Kerbside would need a
  QUIC-terminating relay path next to its TCP one. Kerbside
  still fronts the helper either way: hypervisor ports are
  never exposed to clients.
- **Frame pacing.** Frames are paced to the client's display
  rather than to a server timer. The cursor stays client-side.
  Input travels on its own low-latency path.

**Phase 5** takes the upstream items that are cheap and
server-internal, in two parts:
- **Item 9, a larger stream trace ring and GLZ
  invalidations,** does not depend on either spike. Relay
  sessions keep using spice-server, and under transcoding
  spice-server still encodes the LAN leg. It can start
  whenever there is capacity.
- **Item 4, vendor-neutral hardware encoder probing, H.265
  and 60 fps ceilings,** waits for phase 4, because a go there
  moves encoding for slow links out of spice-server and reduces
  its value. Phase 3's no-go leaves spice-server's streams as
  the slow-link lever for relayed sessions, which raises item
  4's value. Phase 4's no-go (2026-10-29) means it no longer
  waits; even a later go would leave Nova and oVirt on
  spice-server's encoder.

The phase plan
([PLAN-spice-performance-phase-05-spice-server.md](/components/kerbside/plans/PLAN-spice-performance-phase-05-spice-server/),
2026-10-30) grounds this sketch in spice-server master
(adeb620a04) and changes it in these places:
- spice-server takes AI-assisted patches. 55 commits since
  2026-02-09 carry a `Co-Authored-By: Claude` trailer, 54 of them
  the maintainer's. So unlike the qemu series, this one is
  `submit`, and Mikal sends it.
- Item 9's GLZ half is withdrawn. Every GLZ image carries its
  window-head distance, which is how the server tells the client
  what to drop, and Ryll has honoured it since April. The ~30 MiB/s
  growth behind the item was Ryll's own image cache.
- Item 4 splits. Hardware encoding is gated on an Intel GPU,
  though GStreamer's `va` plugin is vendor-neutral, and this host
  has an AMD GPU that can measure a vendor-neutral probe. The
  60 fps ceiling is `MAX_FPS`. H.265 and a faster bitrate ramp
  cannot be measured on the rig, so they go to Future work.
- The phase takes in the connect crash and the codec question
  from Future work. The crash is a spice-server patch, or a named
  upstream fix. The codec question decides what the other
  measurements measure: qemu 10.0.13 has no codec option, so the
  codec spice-server uses depends on the client's preference
  reaching it.
- Every patch is kept only if the rig shows it helps and
  regresses nowhere, measured against master with a 0.15.2 row
  for what deployments run today.

Phase 5's outcome (2026-10-30), written up in
`docs/performance/spice-server-patches.md`, with the series in
kerbside-patches' `upstream/spice/`:
- **The codec was Ryll's choice.** The proxy relays the client's
  preference correctly. Ryll 50a9cc0, which the re-baseline used,
  asked for H.264 first; 15cd776, in the 0d140b3 every later page
  used, asks for MJPEG first. The ACK-window, transcoding
  measurement and transcoding spike pages sent MJPEG, and are
  corrected at source.
- **Every released spice-server crashes.** 0.15.2, 0.16.0 and
  master adeb620a04 each crashed in 20 of 20 connects to a
  streaming guest; a 16-line patch takes master to 0 of 20. Only
  a client that sends its codec preference before spice-server
  has handled `SPICE_MSGC_DISPLAY_INIT` triggers it. Ryll does.
  spice-gtk sends one only when the application asks, and
  remote-viewer never does.
- **Hardware probing on any GPU is kept,** split into a software
  fallback and the broader probe. vah264enc engaged on every
  H.264 stream, qemu's CPU fell from 0.15 to 0.13 cores, and at
  80 ms / 10 Mbit heavy p50 fell from 186 to 107 ms and p95 from
  1262 to 275 ms. qemu's RSS grows 56 to 64 MiB, but only once a
  GStreamer encoder is built, which makes it conditional enough
  to keep.
- **The trace ring and the 60 fps ceiling are dropped,** each with
  no measurable effect. Under the 60 fps ceiling streams start at
  60 fps, but the client still received 4 to 12 display messages
  a second.
- **Upgrading 0.15.2 to master helps** in 9 of 15 cells (qemu CPU
  and, with `all`, latency and bandwidth), and regresses in 2 by
  just over the spread. It does not fix the crash.
- Series v1 is the crash fix plus the two hardware patches,
  `disposition: submit`, for Mikal to send. A recount of
  spice-server's history finds 56 commits with a Claude
  `Co-Authored-By` trailer since 2026-02-09, not 55: one spells
  it `Co-authored-by`.

**Phase 6** is the push audit for the plan as first written,
phases 1-5, run before the QUIC work starts so that the two
bodies of work are audited separately. It follows the shared
block below over the ranges recorded in phases 1-5's `Merged`
cells.
- *Corrected 2026-10-31 by its survey:* there are no
  kerbside-patches audits to cite. That repository has no
  `PUSH-AUDIT.md`, so phase 6 applies the block's floor
  checklist to #1748 and #2024 itself. ryll #406 was never
  audited either, so phase 6 runs ryll's runbook over it.
  andris #56 carries its own audit, which phase 6 cites. The
  phase plan
  ([PLAN-spice-performance-phase-06-push-audit.md](/components/kerbside/plans/PLAN-spice-performance-phase-06-push-audit/))
  has the full survey.
- *Outcome:* the audit merged as 2a34fe7ea9 (#668) on 2026-10-31.
  Nothing critical or medium anywhere; one high, an out-of-bounds read
  in the carried qemu v2 series, which is in no image
  (kerbside-patches#2032). Its decision 7 follow-ups closed the phase
  out on 2026-11-05: all 14 kerbside items fixed bar the
  capability-masking half of item 6, which is declined with its
  reasoning in the phase plan's *Follow-up outcome*, and the six
  kerbside-patches items in that repository's own pull request. The
  plan stays `In progress` for phase 2 and phases 7 to 9.

**Phases 7 and 8** (added 2026-09-27) put the ryll-to-Kerbside
client leg on QUIC, so that one UDP connection carries every
SPICE channel of a session. They are deliberately loosely
worded; phase 7's plan is where they get grounded in the code.

The case, as argued on 2026-09-27, is more operational than
it is about throughput:
- **One connection is one session.** Behind a load balancer
  the channels of one session can land on different proxy
  nodes today (`docs/proxy-architecture.md`, "The
  distributed-deployment constraint"), which is why session
  termination is a DB-mediated intent every node acts on. A
  QUIC session lands on one node.
- **Streams without head-of-line blocking.** Multiplexing
  SPICE's channels over one TCP stream would make a keystroke
  wait behind a retransmitted display frame, on exactly the
  lossy links where the other benefits matter. QUIC streams are
  independent, with per-stream flow control.
  - *Corrected 2026-11-11 by phase 7's survey:* this is a
    benefit over a TCP multiplex that nobody proposed, not over
    today's code. The client leg is already one TCP connection
    per channel (`listen.rs:179`, `session.rs:159`), so inputs
    and display already have independent loss recovery. What is
    left of the latency case is whether quinn's userspace loss
    recovery and congestion control beat the kernel's for this
    traffic shape, and whether one congestion controller per
    session is better than N. Phase 7's plan reframes the phase
    around the operational benefits, with latency as a floor.
- **Faster connects.** One 1-RTT (or 0-RTT on resume)
  handshake, instead of TCP, TLS, link and ticket per channel,
  in at least two serial rounds (main, then the rest).
- **Connection migration.** A client moving from Wi-Fi to LTE
  keeps its session instead of tearing down every channel.
- **One authentication on the client leg.** The per-channel
  ticket re-check and the late-channel ticket lifetime floor
  (finding 3) stay on the backend leg, which Kerbside controls.
- **Room for datagrams.** RFC 9221 unreliable datagrams are
  available later for display frames not worth retransmitting,
  which lines up with phase 3's transcoder and phase 4's UDP
  design input.

The shape, as agreed:
- **Client leg only.** The backend leg stays stock SPICE over
  TCP, so no hypervisor, qemu or spice-server changes. Inside
  the proxy each QUIC stream becomes an ordinary SPICE channel
  before the firewall inspects it.
- **Opt-in through the `.vv` file.** Kerbside advertises the
  QUIC endpoint in a new ryll extension key
  (`docs/spice/console-vv-extensions.md`). remote-viewer and
  other clients ignore it.
- **The fallback is today's code.** If QUIC cannot establish
  on a path (UDP blocked, say), ryll connects exactly as it
  does now, one TCP connection per channel. There is no TCP
  multiplex.
- Both ends are ours, Kerbside and ryll, so nothing waits on
  an upstream.

**Phase 7** is a time-boxed experiment. It should answer at
least:
- whether QUIC ties or beats per-channel TCP on
  input-to-echo latency under packet loss while the display
  is busy, on the shaped-link rig's profiles plus 1-2% loss.
  This is the measurement that decides the phase;
  - *Corrected 2026-11-11 by phase 7's survey:* the rig cannot
    inject loss. `PROFILES` parses as `rtt_ms:rate_mbit`
    (`tools/shaped-link/run-matrix.sh:138`) and the qdisc it
    builds carries `delay`, `rate` and `limit` only (line 322),
    so teaching it a loss term is the phase's first step. The
    measurement also no longer decides the phase on its own, for
    the reason given against the head-of-line-blocking bullet
    above; it is a floor, and the decision rests on the
    operational benefits and the cost.
  - *Answered 2026-11-12 by phase 7's bench:* QUIC loses, and
    the floor fails. At 80 ms / 10 Mbit with 1% loss the
    interactive p95 is 144.3 ms over one QUIC connection with
    five streams against 82.8 ms over five TCP connections, with
    run-to-run spreads of 0.9 ms and 0.1 ms. The mechanism is
    the shared congestion window: one connection is one window,
    the saturating stream keeps it full, and the interactive
    stream's bytes wait for an acknowledgement to open window
    rather than for a turn. It shows at the median (p50 101.1
    against 80.4 ms) and not only in the tail, and a quinn
    per-stream send priority on the interactive stream moved its
    p95 by 0.2 ms, because priority orders what is sent when the
    window allows and does not create window.
- connect time, and behaviour across a path change;
- how ryll decides QUIC has failed and how long the fallback
  costs;
- how SPICE channel identity (`connection_id`, channel type
  and id) maps onto QUIC streams, and what that does to the
  firewall and the audit trail;
- the operational cost: a UDP port, load balancer and NAT
  behaviour, and whether this is the same UDP exposure
  decision phase 3's WebRTC output and phase 4's transport
  input raise. Phase 3 already says that decision should be
  made once for Kerbside; phase 7 should make it or defer to
  whichever of those comes first;
- whether a Rust QUIC stack (`quinn` is the obvious
  candidate) fits the proxy's runtime and packaging.

Its output is a go or no-go recommendation, and if go, a
phase plan for phase 8.

**Verdict, 2026-11-12: no-go, as measured**
(`docs/performance/quic-experiment.md`), decided at the phase's
step 2 gate. Go needed all three of the phase plan's criteria
(decision 1):
- **The latency floor fails**, as recorded against the latency
  bullet above and in `docs/performance/quic-transport-bench.md`:
  61.6 ms of interactive p95 against a 0.9 ms spread at 80 ms /
  10 Mbit with 1% loss, 75.0 ms at 2% loss on the same profile
  (unresolved on its own, one TCP repeat in five at 383 ms), and
  145.2 ms at 2% loss on 150 ms / 2 Mbit. Throughput is equal
  within a few percent everywhere, and the no-loss cells are a
  wash.
- **The operational benefits were never priced.** They are what
  the case rested on, and only an end-to-end prototype could
  have measured them. The gate stopped the phase before one was
  built, so nothing here says one connection per session is not
  worth having — only that the entry price is 60 to 75 ms of the
  p95 a user feels, which is more than it can be expected to
  earn back. Connect time came out as a by-product of the bench
  (84.3 against 401.4 ms at 80 ms / 10 Mbit), but its TCP arm
  has no TLS, link message or ticket check, so the ratio
  understates the real difference and is not a result. The path
  change and the fallback cost were not measured at all.
- **The cost was never priced either**, for the same reason. The
  UDP exposure recommendation is made anyway, because the phase
  owed it (decision 8): do not open a UDP port, for this or
  speculatively. Kerbside has no UDP listener anywhere today and
  this phase shipped nothing that would want one, so there is no
  exposure to document.

Steps 3 to 7's integration work was never funded: no QUIC
listener exists in the proxy, no `quic` feature in its
`Cargo.toml`, and no `SpiceStream` variant or dialer in ryll. The
two architectural findings that survive the no-go are recorded
in the write-up rather than lost — the proxy's single seam means
a QUIC stream would reach the firewall as an ordinary channel
with nothing downstream changed, and the audit trail would gain
one client port per session instead of one per channel, stale
after a migration, which an implementation would have to fix by
recording the QUIC connection id. quinn 0.11.12 did build in the
proxy's own dev image with its default features off, but the
proxy itself was never built with it, so the packaging half of
that question stays reasoned rather than measured.

One finding survives that has nothing to do with QUIC and is
worth its own investigation: on these shaped links the kernel's
BBR beats its Cubic badly — 9.27 Mbit against 1.64 at 1% loss on
80 ms / 10 Mbit, and an interactive p95 of 104 ms against 171 ms
at no loss. That is a `net.ipv4.tcp_congestion_control` change on
the proxy host and it applies to today's TCP client leg. It is
recorded in phase 7's plan under *Future work*.

**Phase 8** was to build what phase 7 recommended, in Kerbside
and ryll. Phase 7 is a no-go, so phase 8 is `Abandoned`: there
is nothing to implement. The transport-only gate found one QUIC
connection per session materially worse than today's connection
per channel on the interactive round trip under loss, and the
mechanism — a congestion window shared across a session's
channels — is structural rather than a tuning mistake, so an
implementation would ship the regression. *What would change the
answer* in `docs/performance/quic-experiment.md` names the
conditions under which this would be worth reopening, and each
of them needs the bench re-run before any code.

**Phase 9** is the push audit for phases 6 and 7, since phase 8
is abandoned. It audits two landings, each read as a merge commit
against its first parent: phase 6's follow-up, 17a31ebf75 (#701),
and phase 7, e0f53fb04a (#716). All of it is in Kerbside, as
phase 7 landed nothing in ryll. Phases 1-5 are cited from phase
6's audit rather than re-audited, as are the kerbside-patches
landings and ryll #406.
- *Corrected 2026-11-12 by phase 9's survey:* this section said
  the phase audits phase 7 alone. Phase 6's audit merged as #668
  on 2026-10-31, and the follow-up pull request it called for
  merged as #701 on 2026-11-07, seven days later, so nothing
  audited those 736 insertions — most of them in the shipped
  proxy, including 135 lines in `caps.rs`, which parses a
  client's link message. The shared block's accumulated-diff
  rule exists to catch exactly that, so #701 is in range.

<!-- shared-block: plan-push-audit-phase v5 -->
Push audit phase (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-push-audit-phase.md`):

- Every master plan ends with a phase that runs the repository's
  `PUSH-AUDIT.md` over the whole plan's work. It is the last row of
  the Execution table and it is not optional. The rule binds every
  plan that carries the phase, which is decidable from the plan file
  alone: a plan that is already `Complete`, `Abandoned` or
  `Superseded` and does not carry the phase is not reopened to
  acquire one, and a plan that has the phase runs it even if it
  reaches `Complete` before the phase does.
- That phase audits the accumulated diff of every phase in the plan
  against the default branch, not the diff of the last phase alone.
  Auditing one phase at a time would miss what the phases did to
  each other -- the duplicated helper that only exists once phases
  three and six have both landed, the doc page that phase two made
  wrong and phase five never revisited.
- Once the plan's phases have merged, a diff against the default
  branch is empty and would read as a clean audit. The range is not
  reliably derivable after the fact either: unrelated work lands on
  the default branch between phases, so anything anchored on "since
  the plan file appeared" is far too wide. It has to be recorded. As
  each phase lands, what put it on the default branch goes into the
  plan: the merge commit of its pull request, whose diff against its
  first parent is the whole of what landed, or -- where the phase
  landed directly -- every commit of the phase, or its `first..last`
  range. A single commit is only ever enough when it is a merge
  commit. `first..last` is the label, not the range to diff: `A..B`
  excludes `A`, so a direct landing is read as `<first>^..<last>`.
  Drop the caret and the first commit of the phase falls out of the
  diff silently, which is where a version bump or a column addition
  tends to live.
- Where the Execution phases are a table, that record is a `Merged`
  column, added last so that a row which omits it still reaches
  `Status`; where they are prose sections it is a `Merged:` line in
  the phase's own section. The `Status` column keeps its single
  vocabulary term and nothing else (see `plan-status-vocabulary`).
  A phase that landed in another repository records `<repo> <sha>
  (#pr)` and is audited against that repository's default branch, as
  part of the pull request that lands it; the plan's own push-audit
  phase cites that audit rather than re-running it.
- Phases that landed before the plan started recording them are
  reconstructed rather than left blank. Recover what you can from
  `gh pr list --state merged` and `git rev-list --first-parent`, and
  say in the plan that the range was reconstructed. Do not trust a
  path-filtered `git log` on its own: it lists the commits that
  touched a path without saying which arrived directly and which
  arrived inside a pull request, and recording a commit that came in
  under a merge audits one commit of that pull request rather than
  the pull request. A reconstructed record may be a summary table in
  the audit phase's own section rather than a column or a line in
  the Execution table, which keeps retrospective archaeology out of
  a table that tracks live status. Where a phase accreted over
  months of unrelated commits and no range is recoverable, say that
  instead and name the paths the audit read -- an audit that says
  what it could not scope is a result; one that silently audits
  nothing is not.
- Findings land as their own pull request against the default
  branch, and the plan is not complete until they are resolved or
  explicitly declined in writing. A finding that is declined says
  why, in the plan, where the next reader will find it.
- Where the audit finds nothing, record that in the plan in one
  sentence. It is a real result, and a run of them is the evidence
  for making the phase conditional rather than mandatory.
- A repository with no `PUSH-AUDIT.md` still carries the phase, and
  the phase says that the runbook does not exist yet and what was
  done instead. Silently omitting it is what let the audit go
  untriggered for as long as it did. What is done instead is at
  least the checklist below, applied to the recorded ranges: it is
  a floor, not a substitute for a runbook, and a plan adds the
  questions its own repository's blast radius raises. Each item
  gets a verdict, or a sentence saying why it does not apply.
  Do not borrow another repository's runbook instead: a runbook is
  written for one repository's blast radius.
  1. Every recorded landing takes one of the forms above: a merge
     commit with two parents, whose diff is read against its first
     parent; every commit of a direct landing, or its `first..last`
     range read as `<first>^..<last>`; a landing in another
     repository, whose own audit is cited; or a statement that no
     range is recoverable, naming the paths the audit read.
  2. Anything the diff added that runs unattended -- cron, a timer,
     a scheduled workflow, a self-update -- reports its own failure
     somewhere a human sees, or is named as not doing so.
  3. No secret or token entered any repository, and no private
     hostname or IP address entered a repository more public than
     the one it came from.
  4. Anything the diff removed or renamed has no consumer left,
     checked by grep across every repository that could consume it
     rather than by assumption, with the greps stated.
  5. Where the repository publishes something -- an image, a
     release, a package -- a broken change fails closed: one that
     publishes nothing is recoverable, one that publishes something
     wrong is not.
<!-- shared-block-end -->

## Agent guidance

Phases follow `PLAN-TEMPLATE.md`'s sub-agent execution model:
implementation by sub-agents, review and commits in the
management session. Phases 2, 3 and 4 involve protocol and
upstream-codebase judgement and are planned at high effort;
phase 1 at medium. Phase 5 was planned at high, once its survey
widened it. Rust builds run in Docker, per
the proxy's Makefile, never with a native toolchain on the
host.

## Future work

These upstream items from the ranked list are deliberately not
scheduled. Items 2, 6, 7 and 8 all depend on phase 4's
verdict: if a Rust helper owns the SPICE server, we define
ticketing, link hints and observability ourselves and never
need spice-server to change. If phase 4 is a no-go, they
become the next plan:

- per-session, scoped, one-time tickets (item 2);
- a proxy link-quality hint and a client RTT ping (item 6);
- richer QMP session events (item 7);
- token authentication inside TLS (item 8). This would also
  unpin Ryll from SHA-1-era RustCrypto crates (ryll #93).

Phase 4 said no-go on 2026-10-29, so by the paragraph above
these four become the next plan. They should, without waiting
for the re-measure below: even a go would help only the sources
that can run a helper (Shaken Fist first), and Nova and oVirt
deployments keep in-qemu SPICE until their own upstreams can
configure a D-Bus display. Items 2 and 8 are spice-server
changes, item 7 a qemu change, and item 6's proxy hint is
Kerbside's own and would serve andris as well. If a later go
puts a helper in front of some sources, Kerbside defines the
same four there itself.

Other deferred items:

- lossless refinement for remote `gl=on` (item 3);
- `FB_DAMAGE_CLIPS` for the guest qxl driver (item 5). It is
  only worth doing if QXL guests stay common;
- treating AF_UNIX as secure in `reds_security_check`, which
  would unlock fd-passed backend attachment for a per-hypervisor
  Kerbside;
- TLS session resumption on the proxy's backend leg, which
  needs no upstream change.
- **ACK pacing, the lever phase 1 found.** Kerbside relays the
  client's display-channel ACKs, so it could hold them back
  against its measured client-leg backlog and effectively shrink
  spice-server's message window on slow links. The upstream
  equivalent is a byte- or RTT-aware ACK window in
  spice-server. Either needs measuring on the shaped-link rig
  before it is believed, and throughput on high-BDP links is
  the trade-off to watch. Phase 3's no-go means every session
  stays relayed, but its step 2 narrowed the case: the window
  bounds the backlog but does not cap throughput, and with
  `streaming-video=all` the backlog is already near the idle
  floor. ACK pacing therefore matters only for relay with
  streaming off on slow links.
- Recommend a `streaming-video` setting in the use-case pages
  and Ryll's libvirt recommendations, since qemu defaults it to
  off. The re-baseline favours `all` over `filter` for latency,
  but `all` makes animated text lossy and needs the spice-server
  0.15.2 connect crash fixed or avoided first, so the
  recommendation should state both. Phase 3's no-go makes this
  the main slow-link lever. Before recommending `all`, measure it
  with a client that decodes the streams: every `all` run so far
  sent H.264 that Ryll did not decode (ryll#398), so
  spice-server's stream rate control ran on reports from a client
  that drew nothing.
  - *Partly answered 2026-10-29 by phase 4:* its `all` runs sent
    MJPEG, not H.264, with the same Ryll and proxy, and Ryll
    decoded 16 of each repeat's 21 streams. `all`'s latency was
    much as before (113 against 118 ms at 80 ms / 10 Mbit heavy).
    Why the codec changed is the next item.
  - *Phase 5's facts (2026-10-30):* the runs after the re-baseline
    all sent MJPEG, which Ryll decodes, so their rate control ran
    on real reports; H.264 still waits on ryll#398. Every released
    spice-server (0.15.2 and 0.16.0) and master crash on connect
    to a streaming guest when the client sends its codec
    preference early, as Ryll does; remote-viewer does not. The
    fix is in kerbside-patches' spice-server series, not upstream
    yet. Upgrading 0.15.2 to master helps latency and qemu CPU
    with `all`, but does not fix the crash. The recommendation
    should say which clients are safe on which versions, and
    wait for the fix to land for the rest.
- Upstream the rig's small Ryll patch, which adds a `rect` to the
  control socket's `surface_drawn` event
  (`tools/shaped-link/ryll-surface-drawn-rect.patch`). Until
  then the rig carries it as a patch. Filed in ryll#673.
- *Answered by phase 5 (2026-10-30).* Report spice-server 0.15.2's
  crash when a client connects while streams already exist, once it has been reproduced
  against spice-server's current master. Since phase 3's no-go
  this is the main obstacle to recommending
  `streaming-video=all`; it crashed qemu twice in phase 3's
  measurements.
  - *Outcome:* it reproduces on 0.15.2, 0.16.0 and master, 20 of
    20 each, for a client that sends its codec preference before
    `SPICE_MSGC_DISPLAY_INIT` is handled. Patch 1 of
    kerbside-patches' `upstream/spice/series/v1/` takes master to
    0 of 20; it is ready to send, not sent.
- **RDP out.** `PLAN-rdp-gateway.md` (proposed 2026-09-27) is
  superseded by ryll's `PLAN-rdp-frontend.md` (2026-10-19),
  which builds RDP out as `ryll --rdp` first and moves it here
  once proven. Its case is reachability, not latency, so it
  does not wait for phase 3. Its phase 1 takes over step 3a's
  slim renderer feature set and adds a damage accumulator to
  ryll's renderer, both of which step 3b then builds on.
  Phase 3's write-up answers it
  (`docs/performance/transcoding-spike.md`, "RDP out"): the
  renderer is accurate enough for virtio-gpu and std-vga guests
  (every transcoded repeat converged to the lossless reference)
  but not for QXL guests, and about a quarter of a core per busy
  session suits an opt-in gateway chosen by client protocol at
  connect, not a default. The move inherits phase 3's
  productising list: a shared crate for the update pipeline, the
  openh264 split (ryll#499), a sandboxed worker per session, and
  capacity planning per node.
- **Ryll: restart the ACK count on `SET_ACK`** (phase 3 step 5).
  Ryll counts ACKs from the last one it sent, so after a display
  channel reconnect its first ACK comes early and spice-server's
  unsigned count wraps, freezing the channel. The one-line fix,
  `self.last_ack = self.message_count.saturating_sub(1);` in the
  `SET_ACK` handler, was confirmed on ryll 0d140b3; display and
  cursor channels both need it. It belongs in a ryll pull
  request. Filed in ryll#673.
- **Ryll: the display-socket stall.** In 18 of 184 phase 3
  repeats Ryll stopped reading its display socket, relay and
  transcode alike. The cause is not established. Filed in
  ryll#673.
- **Andris: socket pacing and the JPEG fringe.** Phase 3 found
  socket pacing beating an ACK window of 40 by up to two times
  where the link was the limit (andris paces on a window of 20),
  and that 64-pixel tiles which moving content only partly
  covers send their text as JPEG. Both are andris's behaviour.
  Phase 4 adds a second reason for socket pacing: with no
  stream, andris's message-counted window held seconds of JPEG
  tiles on slow links (3263 ms p50 at 80 ms / 5 Mbit busy,
  against 371 ms for spice-server with streaming off). Filed,
  with the other andris items below, as andris#62.
- *Answered by phase 5 (2026-10-30).* **Find out which codec
  spice-server chooses for `streaming-video=all`, and why.** Phase 4's 28 `all` repeats
  sent MJPEG (codec 1); the re-baseline, ACK-window,
  transcoding measurement and transcoding spike pages report
  H.264 with the same Ryll (0d140b3) and an unchanged proxy.
  Those pages are left as written until this is understood. The
  host's gstreamer x264 plugin is installed, so that is not
  the obvious cause.
  - *Answered by phase 5:* the client's preference decides it, and
    Ryll changed its order (50a9cc0 asked for H.264 first, 15cd776
    in 0d140b3 asks for MJPEG first). The proxy relayed it
    correctly. Only the re-baseline saw H.264; the other pages are
    corrected at source.
- **Andris: count stream heat from what the platform delivers,
  not from frames sent** (phase 4). `HeatMap::record` is called
  from the display channel's `detect`, once per frame *sent*, so
  on a link where the ACK window spaces sends over
  `HOT_MAX_GAP` (200 ms) no tile reaches `HOT_FRAMES` (20) and
  no stream starts; the activity then goes as JPEG tiles that
  keep the sends spaced. spice-server counts the drawing
  commands qemu hands it, independent of the link. For the qemu
  platform, diff each update against its screen as it is copied
  in (the rig's guest flushes its whole plane, so damage alone
  does not say which tiles changed) and record those tiles at
  qemu's rate. It would help the X11 platform on slow links too.
  This is an andris issue to propose; it is the change most
  likely to reverse phase 4's verdict.
- **Re-measure the helper's failing cells** once the heat change
  and socket pacing land: 80 ms / 10 Mbit heavy, 80 ms / 5 Mbit
  busy and heavy, and 150 ms / 2 Mbit busy and heavy, with the
  rig's `helper` config at the new `ANDRIS_REF`. If the helper
  is no longer worse than streaming off anywhere, phase 4's
  criteria all pass, and the go proposal for a separate master
  plan follows: own bindings, a lag watchdog, a libvirt attach
  mode, Shaken Fist first, and a libvirt helper-launch path for
  Nova.
- **Andris: a lag watchdog for the qemu platform.** qemu queues
  display messages to a stalled listener without bound on
  std-vga and page-flipping guests (184 to 262 MiB/s in phase 4's
  trace). Re-registering the listener frees the queue, so the
  helper should do that when it falls behind.
- **Andris: an attach mode for libvirt.** andris attaches only
  through QMP, which libvirt owns. It needs either an inherited
  descriptor (`<graphics type='dbus' p2p='yes'/>` with
  `virDomainOpenGraphicsFD`) or a bus-address mode (non-p2p, the
  mode libvirt runs qemu-rdp on).
- **Andris: D-Bus bindings of its own** for a productised helper.
  The qemu-display crate is pinned at git 6ffedb9 because its
  0.2.1 release links libusb unconditionally, and its zbus 5
  brings RUSTSEC-2026-0370/0371/0372, which andris ignores in
  `deny.toml` and `.cargo/audit.toml`. Proxies generated from
  qemu's `ui/dbus-display1.xml` on zbus 6 would remove both.
- **H.265 in spice-server** (item 4, deferred by phase 5).
  spice-server's codec table names it, but `gstreamer_encoder_new`
  rejects it and `get_gst_codec_name` has no case for it. The rig
  cannot measure it: Ryll has no H.265 decoder, and remote-viewer
  reports no timings.
- **Ryll: send the codec preference after `SPICE_MSGC_DISPLAY_INIT`**
  (phase 5). spice-server's connect crash needs the preference to
  arrive before the init message is handled, which Ryll's link-up
  send does. Waiting until after it would keep Ryll users safe on
  every released spice-server while the fix goes upstream. It
  belongs in a ryll pull request. Filed in ryll#673.
- **kerbside-patches: `upstream/qemu/rig/sysroot/build.sh` cannot
  extract what it downloads** (found in phase 5). `apt-get download`
  writes to the current directory and ignores
  `Dir::Cache::archives`, so the `.deb` files never reach `$WORK`.
  Filed as kerbside-patches#2033 (2026-10-31).
- **A faster bitrate ramp in spice-server** (item 4, deferred by
  phase 5). The lead: spice-server rate control holds delivered
  display messages to 4 to 12 per second on these links whatever the
  frame-rate ceiling (phase 5's 60 fps measurement). Whether a
  faster ramp would raise that, and at what cost on the slow
  links, needs a client that decodes the codec measured.
- **The `transcode` feature's CI steps.** The Rust proxy job runs
  clippy and the tests with `--features transcode` while the
  experiment is kept; drop them if the experiment is removed. A
  productised transcoder would need no separate lane once ryll#499
  lets it build without openh264.
- **The kernel's BBR on the proxy host** (phase 7, "worth its own
  plan"). On the shaped links the kernel's BBR carried 9.27 Mbit
  against Cubic's 1.64 at 1% loss on 80 ms / 10 Mbit, and cut the
  no-loss interactive p95 from 171 ms to 104 ms. It is a
  `net.ipv4.tcp_congestion_control` change and it applies to
  today's per-channel TCP client leg. Two caveats a recommendation
  has to carry: `tcp_bbr` ships with the kernel but is not loaded
  by default, so the recommendation must say how the module gets
  loaded as well as which sysctl to set; and the trade is not
  uniform, since on 150 ms / 2 Mbit BBR's p95 under loss sits
  above Cubic's. `tools/quic-bench/` is the bench to re-run it
  with. Filed in #766 (2026-11-25).
- **The `.vv` file does not emit `ticket-valid-until`** (phase 7,
  "worth an issue"), although
  `docs/spice/console-vv-extensions.md` defines the key and
  recommends it for Kerbside specifically, and the API knows the
  lifetime: the proxy `.vv`'s token row carries the unix timestamp
  Kerbside enforces on the token. Phase 9 recorded #411, the `.vv`
  construction being duplicated three times, as a dependency; that
  has since landed, so there is one renderer and one key list to
  change. The direct `.vv` is the harder half, its expiry being
  the source's rather than ours. Filed in #767 (2026-11-25).
- **The kernel fix's dri-devel review** (phase 2). The patch went
  out on 2026-11-30 and had no replies when #2170 merged. A v2, a
  vmwgfx-only variant or a stable backport request for the
  drm-misc-next pair would be staged as a new series under
  kerbside-patches `upstream/linux/`, whose `config.yaml` and
  README carry the sending mechanics; it needs no phase here.

## Bugs fixed during this work

- #477: the proxy advertised Ryll's capabilities to spice-server
  rather than the client's. Fixed in phase 3 (#494, #505): client
  caps now reach the backend, and the client-leg reply is per
  channel type.

## Back brief

Before executing any step of this plan, back brief the
operator on your understanding of the plan and how the work
you intend to do aligns with it.
