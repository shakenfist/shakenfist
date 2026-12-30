# Serving a Wayland desktop

Andris exports an X11 display. This page records what has been
established about serving a Wayland desktop instead: each finding
with what was run or read, the versions it was established against,
and the date.

## What Mutter's source says

**This is a source reading, not a measurement.** Nothing was built,
no session was started and no pixels were captured. It predicts what
a PipeWire client should see; it does not report what one saw.

Read on 2026-12-22, from the source package for the Mutter actually
installed on the dogfood host:

| What | Version | How it was obtained |
|------|---------|---------------------|
| `mutter` source | 48.7-0+deb13u1 | `apt-get source mutter`, which resolved to the same version as the installed `libmutter-16-0` |
| `pipewire` source | 1.4.2-1 | `apt-get source pipewire`, for the `SPA_META_VideoDamage` contract; the SPA headers are not installed on the host |

Debian applies seven patches to Mutter 48.7. None touches
`src/backends/`: the only one whose name mentions screencast,
`debian/tests-Do-not-run-screencast-tests.patch`, edits
`src/tests/meson.build` alone. So the code below is upstream 48.7 as
shipped, and every Mutter citation below links the commit the upstream 48.7 tag
names, whose `src/backends/` is byte-identical to the package that was read.

### Damage is written in one place, from one field

Mutter has four screen-cast stream sources, one per [D-Bus record
method][mutter-record-methods]: monitor, window, area and virtual.
All four subclass `MetaScreenCastStreamSrc`, and all four get their
damage metadata from the same function,
[`maybe_add_damaged_regions_metadata()`][mutter-damage-meta]. It reads
one field, `priv->redraw_clip`, which is accumulated by [unioning
whatever each subclass hands up][mutter-clip-union] and [cleared once
written][mutter-clip-cleared].

So the whole question is what each subclass passes as its
`redraw_clip` argument.

### What each path passes

| Source | D-Bus method | What it passes | Where |
|--------|--------------|----------------|-------|
| Virtual | `RecordVirtual` | `redraw_clip`, unchanged | [`on_after_paint()`][mutter-virtual-after-paint], [`on_skipped_paint()`][mutter-virtual-skipped-paint] |
| Monitor | `RecordMonitor` | `NULL`, on every path | [`stage_painted()`][mutter-monitor-stage-painted], [`before_stage_painted()`][mutter-monitor-before-painted], [`maybe_record_frame_on_idle()`][mutter-monitor-idle], [`sync_cursor_state()`][mutter-monitor-cursor] |
| Window | `RecordWindow` | `NULL`, on every path | [`screen_cast_window_damaged()`][mutter-window-damaged], [`sync_cursor_state()`][mutter-window-cursor], [`meta_screen_cast_window_stream_src_enable()`][mutter-window-enable] |
| Area | `RecordArea` | `NULL`, on every path | [`sync_cursor_state()`][mutter-area-cursor], [`maybe_record_frame_on_idle()`][mutter-area-idle] |

The monitor source is handed the clip and discards it. Its
`stage_painted()` [takes `const MtkRegion *redraw_clip` as its third
parameter][mutter-monitor-painted-param], never reads it, and [passes
`NULL`][mutter-monitor-stage-painted]; `before_stage_painted()`
[takes it][mutter-monitor-before-param] and [passes `NULL`
too][mutter-monitor-before-painted]. The virtual source's
`on_after_paint()` [takes the same
parameter][mutter-virtual-painted-param] and [passes it
through][mutter-virtual-after-paint].

The area source is the one partial case: it reads the clip to decide
*whether* to record, [testing it against the requested
area][mutter-area-clip-test], then defers to an idle callback that
passes `NULL`.

This confirms a claim recovered from a pull request on another
project, which reported for GNOME 48 that the virtual source passes
`redraw_clip` through while the physical-monitor source supplies
`NULL`. That claim is a secondary source, marked as such; the code
above is the primary one. Two details the claim does not carry: the
monitor source passes `NULL` on *every* one of its four call sites,
not just the painted one, and window and area behave like monitor
rather than like virtual. The real division is virtual against
everything else, not physical against virtual.

### What the metadata then contains

`maybe_add_damaged_regions_metadata()`:

- [Returns without writing anything][mutter-damage-negotiated] if the
  client did not negotiate `SPA_META_VideoDamage`. On that path
  `priv->redraw_clip` is also left uncleared.
- With no clip -- `priv->redraw_clip == NULL` -- [writes exactly one
  region][mutter-damage-whole-frame], `SPA_REGION (0, 0,
  video_format.size.width, video_format.size.height)`, and breaks.
  Note that is the negotiated stream size, not the logical monitor
  size.
- With a clip, [writes one region per
  rectangle][mutter-damage-per-rect], up to the rectangle count. If
  the negotiated array has fewer slots than there are rectangles it
  [falls back to a single whole-frame region][mutter-damage-overflow]
  and logs `Not enough buffers (%d) to accommodate damaged regions
  (%d)`.

The array is [advertised for every stream][mutter-damage-param-added]
by [`add_video_damage_meta_param()`][mutter-damage-param], as a choice
range from [`NUM_DAMAGED_RECTS` -- 32][mutter-damage-slots] -- down to
1. A client that negotiates 1 slot therefore gets whole-frame damage
from any source, including virtual.

That artefact is distinguishable from a genuine whole-frame report,
which matters for anything measuring this: the starvation path logs
`Not enough buffers (%d) to accommodate damaged regions (%d)` as a
[`g_warning`][mutter-damage-warning] before it collapses the array, so a client
seeing one rectangle covering the frame can tell slot starvation from
a source that never had a clip by whether that warning was emitted.

### The prediction

For a client that negotiates `SPA_META_VideoDamage` with enough
slots:

| | Monitor, window, area | Virtual |
|---|---|---|
| Is `SPA_META_VideoDamage` populated? | Yes, on every recorded frame | Yes, on every recorded frame |
| Rectangles reported | Exactly one | One per rectangle in the compositor's accumulated redraw clip, up to 32 |
| Damage area over screen area | Exactly 1.0, on every frame, whatever changed | Tracks what the compositor repainted |
| Changed tiles outside all reported damage | Zero by construction -- the reported rectangle is the whole frame | Not predictable from this reading; see below |

So on a monitor stream a blinking terminal cursor and a full-screen
video are reported identically: one rectangle, the whole frame. The
cost is a full capture and a full tile compare per frame, but no
region can be missed, because none is excluded.

### What complicates it

Five things a measurement has to allow for.

**Arrival cannot distinguish the two paths.** Both populate the
metadata. The difference is the rectangle's size, not its presence,
so counting buffers that carried damage metadata says nothing about
which path produced them. Only the geometry does.

**Buffer type does not change the answer.** On the monitor path both
the [DMA-BUF branch of `stage_painted`][mutter-monitor-dmabuf] and the
[idle fallback that runs when that branch recorded
nothing][mutter-monitor-idle] pass `NULL`. DMA-BUF against memfd is
not the variable.

**Cursor mode does not change it either.** The cursor-mode switches
in each subclass govern cursor-overlay inhibition and cursor
metadata, not the clip.

**A cursor-only frame carries no fresh damage metadata.**
`maybe_add_damaged_regions_metadata()` is [called only for a frame
that is not `META_SCREEN_CAST_RECORD_FLAG_CURSOR_ONLY`][mutter-cursor-only-gate]
and whose `do_record_frame()` succeeded. A cursor-only frame [sets
`chunk->size` to 0 and
`SPA_CHUNK_FLAG_CORRUPTED`][mutter-corrupted-chunk] and leaves the
buffer's damage array holding whatever the previous
frame on that buffer wrote. A measurement that does not skip
corrupted chunks will attribute a stale damage array to a frame that
carries no pixels.

**Stale rectangles can survive in the tail of the array.** Mutter
writes the first *n* regions and neither zeroes nor terminates the
rest. PipeWire 1.4.2's contract is that the array runs to ["an invalid
entry or end-of-array"][pw-damage-contract], where [valid means
`width != 0 && height != 0`][pw-region-valid], and buffer memory is
[`calloc`'d once at allocation][pw-buffer-calloc] and not cleared
between uses.
So on the virtual path, a frame reporting fewer rectangles than an
earlier frame on the same buffer leaves the earlier frame's
rectangles readable in the slots behind it, and a client iterating to
the first invalid entry will read them as current. That over-reports, and
over-reporting is not harmless: it inflates the damage-area ratio, and
a stale rectangle can also cover a region the compositor omitted from
this frame, which biases the soundness number toward zero. The spike
records, per frame, how many reported rectangles equal the same slot of
the previous frame on that buffer
(`rectangles_repeated_from_buffer`), so a reader can see how much of
the coverage may be stale. That field was added after the two rows
below were measured, so neither of them reports it; the measurement
section says what follows from that.

### Unverified

- **Whether the virtual path's damage is sound** -- whether the
  compositor's redraw clip covers every pixel that actually changed
  -- cannot be answered from these files. The clip arrives from the
  stage, and this reading did not follow it into Clutter's actor
  invalidation. The prediction above says what Mutter *reports*, not
  whether the report is complete.
- **Which record method a given session source drives.** Mutter shows
  only that [`RecordVirtual` creates the virtual
  source][mutter-virtual-create-src] and [`RecordMonitor` the monitor
  one][mutter-monitor-create-src].
  Which one `gnome-remote-desktop` headless, a console session or
  `mutter --headless --virtual-monitor` asks for is the client's
  choice and was not established here.
- **How many damage slots a client ends up with.** The range is 32
  down to 1 and the negotiated value depends on the client and on
  PipeWire, so the "not enough slots" fallback to whole-frame damage
  is reachable without any fault in Mutter.

## What the spike measured: a headless GNOME Shell session

**This is a measurement, not a source reading.** The damage numbers
the section above predicts were obtained against a headless virtual
monitor, once the consent gate that had blocked the portal was
opened. What was not measured: a *physical* monitor, a window
source, and the clipboard round trip (see "The master plan's open
questions"). Nothing below is an estimate.

Run on 2026-12-22 (UTC) against:

| Package | Version |
|---------|---------|
| `gnome-shell` | 48.7-0+deb13u2 |
| `libmutter-16-0` | 48.7-0+deb13u1 |
| `xdg-desktop-portal` | 1.20.3+ds-1 |
| `xdg-desktop-portal-gnome` | 48.0-2 |
| `pipewire` | 1.4.2-1 |
| `wireplumber` | 0.5.8-2 |
| `gnome-text-editor` | 48.3-3 |

### The session the measurement ran against

No Wayland session existed on this host, and `gnome-remote-desktop`
turned out not to create one: its daemon is a client of Mutter's
private `org.gnome.Mutter.ScreenCast`, so it attaches to a running
Mutter exactly as a SPICE server would. It is a consumer, not a
session source, and it was not exercised for that reason.

What was used instead needed no package installed and no unit
enabled:

```
scripts/wayland-spike/session.sh
```

which runs

```
env -u DISPLAY -u XAUTHORITY \
    gnome-shell --wayland --headless --no-x11 \
    --virtual-monitor 1920x1080 --wayland-display wayland-spike
```

**Start it through the script, not by hand.** Cleared `DISPLAY` and
`XAUTHORITY` are not tidiness: GNOME Shell starts an `ibus-daemon` of
its own, and ibus keys its published bus address file on the display
name. A compositor started from an ordinary shell inherits `DISPLAY`,
so that daemon rewrites the address file belonging to the inherited X
display -- a real desktop, if one is being exported -- and then dies
with the spike. The desktop's own ibus keeps running but is no longer
the published one, so every GTK application there hands each
keystroke to an input method nobody is answering for. The desktop
silently stops taking typing while its picture, its pointer and its
window manager go on working. That happened twice on 2026-12-22, to
the xfce desktop andris was exporting on `:20`, and took two
debugging sessions to attribute. `--no-x11` is not a substitute: it
stops Xwayland being started, not `DISPLAY` being inherited.

The state it leaves behind is what andris now warns about as an
inputs channel opens (andris#217): `XIM_SERVERS` still advertising
`@server=ibus` on the root window, with nothing owning that
selection. To repair a desktop it has already caught, start a
replacement with `ibus-daemon --xim --replace --daemonize` in the
desktop's own environment, confirm `ibus address` resolves and the
selection has an owner, and only then kill the orphaned daemon --
whose exit would otherwise unlink the address file the replacement
just published.

That logs `Added virtual monitor Meta-0` and claims
`org.gnome.Shell`, `org.gnome.Mutter.ScreenCast` and
`org.gnome.Mutter.RemoteDesktop`. `org.gnome.Mutter.DisplayConfig`
reports one logical monitor, `('Meta-0', 'MetaVendor',
'MetaVirtualMonitor', '0x00')` at 1920x1080.

The GNOME portal backend will not start under systemd here -- its
unit has `Requisite=graphical-session.target`, which
`RefuseManualStart` blocks -- so it was run as a plain user process
with `XDG_SESSION_TYPE=wayland`, `XDG_CURRENT_DESKTOP=GNOME` and
`WAYLAND_DISPLAY=wayland-spike`. With it running the frontend
exports `ScreenCast`, `RemoteDesktop` and `Clipboard`, and reports
`AvailableSourceTypes` 7 (monitor, window, virtual),
`AvailableCursorModes` 7 and `AvailableDeviceTypes` 7. Without it
the frontend exports none of them, which is what this host looked
like before.

A nested session -- `gnome-shell --nested --wayland`, which would
put the portal's dialog on a desktop a person can see -- dumped core
after about three minutes, with `Xwayland glamor: GBM Wayland
interfaces not available`, `_amdgpu_device_initialize:
amdgpu_query_info(ACCEL_WORKING) failed (-13)` and then `(EE) failed
to read Wayland events: Broken pipe`. Headless with `--no-x11` ran
for half an hour at a time without trouble. Whether `--nested
--no-x11` avoids the crash, by leaving out the Xwayland that failed
first, was **not tried**.

### What consent costs, and how a grant is lost

`RemoteDesktop.Start` on a session that is not being restored puts a
consent dialog in front of the user, and on a headless session
nobody can see it. Each attempt hangs until the client gives up, and
the backend logs `Failed to associate portal window with parent
window` at the moment of the call -- 17:31:57 (backend journal local time, a run before the measurement window below) for a `capture
--source virtual` run started at that time, for instance. That is the
dialog being realised with no parent to attach to.

A consent given earlier in the day, by hand, in the nested session
before it crashed, produced a restore token
(`RemoteDesktop.SelectDevices` with `persist_mode` 2) that replayed
without a dialog. Three things were then established about what such
a token is worth, and the third held the measurement up for a day.

**A restored session brings back input devices and not the
screen cast.** Replaying the token returned `DeviceType(3)` -- the
keyboard and pointer -- and zero screen-cast streams, so
`RemoteDesktop.Start` answered with no stream to read. `--source
monitor`, `--source window` and `--source virtual` all behaved the
same way. The spike reported it as:

```
RemoteDesktop.Start returned no screen-cast streams. SelectSources
was called on the same session, so either the compositor shared
input devices only, or it has no source of the requested type to
share.
```

The reason is visible in the stored grant. The permission store
entry for the token held
`('GNOME', uint32 1, <(int64 0, int64 1797919390088347, uint32 3, false, @a(uuv) [])>)`,
read with `org.freedesktop.impl.portal.PermissionStore.Lookup` on
table `remote-desktop`. The `uint32 3` is the device-type mask and
the empty `a(uuv)` is the screen-cast stream list.
`xdg-desktop-portal-gnome` 48.0 [serialises each restorable monitor
stream][xdpg-serialize-streams] by its [*match string*,
`vendor:product:serial`][xdpg-match-string], and on restore looks that
string up among the monitors the compositor currently has
([`find_monitor_by_string()`][xdpg-find-monitor]); a stored monitor it
cannot find [makes `restore_screen_cast_streams()` return
`NULL`][xdpg-restore-streams], and the session then starts with
input devices alone. Worse, the session is re-serialised when it
closes, with whatever streams it ended up with -- so a replay that
lost the screen cast writes the loss back, and no later replay can
recover it. By the time this was understood the stored grant held
an empty stream list and nothing could restore pixels from it.

**A replayed token is deleted at the moment it is replayed.**
`xdg-desktop-portal` 1.20.3 removes the permission-store entry as
soon as `SelectDevices` consumes the token and only writes one back
when the session is closed -- [the comment in
`xdp_session_persistence_replace_restore_token_with_data()`][xdp-token-delete]
says so in those words ("Immediately delete them now as a safety
measure, since they'll be stored again when the session is closed").
A client that is killed,
or whose handshake fails, between those two points loses the grant
for good and the next run gets a dialog. That is how this
measurement finally ran out of consent: a clipboard run replayed the
token, failed in `RequestClipboard`, exited without closing the
session, and left table `remote-desktop` empty.

So **a question that mattered for the measurement also answers
itself for a backend**: a Wayland backend must close its portal
session cleanly on every exit path, including a crash, or the user
is asked again; and token replay is not a recovery mechanism after
an unclean stop.

**A virtual stream persists; a monitor stream may not.** Once both
kinds of session had been consented to, the two grants could be read
side by side out of the permission store, and they are not stored
the same way:

```
virtual session  <(int64 0, int64 ..., uint32 3, false, [(uint32 0, uint32 4, <true>)])>
monitor session  <(int64 0, int64 ..., uint32 3, false, @a(uuv) [])>
```

The virtual session stored one stream as `(0, 4, true)`, where 4 is
`SCREEN_CAST_SOURCE_TYPE_VIRTUAL` -- a *type tag*, with no identity
in it to resolve. The monitor session stored none. That difference
was then watched happening: a monitor token replayed silently and
returned a working stream for as long as the compositor that granted
it was alive, and returned `DeviceType(3)` with no streams once the
compositor had been restarted and its headless monitor came back
with a different identity -- whereupon, by the re-serialisation
above, the loss was written back and no later replay recovered it.
The virtual token replayed silently across the same restarts, every
time, and still does.

For a backend this is the practical shape of portal persistence.
A headless andris, which would create its own virtual display, gets
a restore token that survives restarts of both the server and the
compositor. An andris exporting a monitor that already exists gets
one that lasts only as long as that monitor's identity does, and
loses it permanently rather than failing loudly. Whether a *physical*
monitor's match string is stable across a reboot cannot be answered
from a headless session at all; it was answered on 2026-12-29 on a
physical head, and it is stable -- see [a second physical head, and
the reboot](#what-the-spike-measured-a-second-physical-head-and-the-reboot),
which also records the grant being narrowed by a client's own session
shape rather than by a monitor going away.

### Damage: arrival, coarseness and soundness

Soundness diffs each dequeued buffer against the previous one, which
measures "what changed since the last frame" only if the compositor
writes every pixel of the frame into every buffer. Were it to blit
just the damaged region into a recycled buffer, the diff would be
between two buffers' histories. A non-zero soundness result must
therefore first be checked against partial buffer writes before it
is read as omitted damage. `wayland-spike capture --buffers 1`
performs that check: it negotiates a single buffer rather than the
default range of 2 to 16. Both rows below read zero, so the control
was not needed and was not run.

A second confounder applies to a non-zero result: PipeWire drops
frames when a client falls behind, and a dropped frame's damage goes
with it, so its changes are attributed to the next buffer and read as
omitted damage. The spike negotiates `SPA_META_Header` but does not
read its sequence number, so it cannot tell a dropped frame from an
omission. It does skip a short chunk and then restarts the
comparison from a fresh baseline, so a gap it caused itself never
reaches the soundness number. Both rules apply to anything that measures this.

| Session source | Record method | Arrival | Coarseness | Soundness | Slots negotiated |
|---|---|---|---|---|---|
| Headless virtual monitor, `--source monitor` | `RecordMonitor` | 64/64 | 1.0000, min and max alike | 0 outside, of 3 changed | 32 of 32 |
| Headless virtual monitor, `--source virtual` | `RecordVirtual` | 18/18 | mean 0.7247, min 0.0011, max 1.0000 | 0 outside, of 1998 changed | 32 of 32 |
| Headless virtual monitor, `--source window` | `RecordWindow` | not tried | not tried | not tried | not tried |
| Physical monitor at `seat0`, `--source monitor` | `RecordMonitor` | 60/60 | 1.0000, min and max alike | 0 outside, of 118 changed | 32 of 32 |
| Physical monitor at `seat0`, second host, `nouveau`, `--source monitor` | `RecordMonitor` | 60/60 | 1.0000, min and max alike | 0 outside, of 12,567 changed | 32 of 32 |

Every measured row had the same kind of stimulus on screen: a
terminal running `watch -n 0.2 date`, and nothing else --
`gnome-terminal` for the two headless rows, and the `xterm` that
`console.sh` starts for the two physical ones. The headless rows
differ in the session and the source:

| Row | Session | Subcommand | Stream size |
|---|---|---|---|
| `--source monitor` | `session.sh wayland-spike 1920x1080` | `wayland-spike capture --source monitor` | 1920x1080 |
| `--source virtual` | `session.sh wayland-spike none` | `wayland-spike capture --source virtual` | 1280x720 |

Those subcommands are what was run, `--frames` aside: that flag was not
noted at the time, and the figures below are the only evidence of what
it was. The default is 60, and both rows are consistent with the
default having been left alone -- the monitor row's 64 frames are one
run that measured its 60 and a second that stopped after 4, and the
virtual row's 18 is a run that ran out of deadline rather than out of
frames, the window having finished painting. **Both are inferred, not
recorded**, and the split of the monitor row's 64 into its two runs
cannot be recovered. The spike does record the figure, as
`buffers.frames_requested` in its JSON report; what was not kept is the
reports themselves, only the numbers transcribed into the tables here.
Anyone re-running these rows should keep the report, which is what
`--json PATH` is for.

One row was not tried, and it is not blocked by a gate in the
plan's list. `--source window` needs a window chosen from the
portal's own picker, and each such choice is a separate consent; the
source reading says it passes `NULL` exactly as the monitor path
does (`meta-screen-cast-window-stream-src.c`), so it is predicted to
be whole-frame and measuring it would have spent a consent to
confirm what the monitor row already shows.

The physical-monitor rows are the ones that matter. The first was
filled on 2026-12-25, once a GNOME Wayland login at `seat0` was
arranged as a second user -- see [a console GNOME session at
`seat0`](#what-the-spike-measured-a-console-gnome-session-at-seat0)
below. The second was filled on 2026-12-29 on a different machine
with a different GPU driver, which is what rules out the driver as
the variable -- see [a second physical head, and the
reboot](#what-the-spike-measured-a-second-physical-head-and-the-reboot).
Mutter issue #4380 is specifically about physical monitors, so those
rows, and only those, test the case the issue describes. Both report
the whole frame, and the second does so with no leakage across
12,567 changed tiles rather than 118.

**The prediction holds.** A monitor stream reported one whole-frame
rectangle on every one of 64 frames across two runs: minimum and
maximum coarseness are both exactly 1.0000, which is the arithmetic
signature of `maybe_add_damaged_regions_metadata()` taking the
no-clip branch and writing a single region the size of the video
format. A virtual stream never reported the whole frame when the
repaint was small, and went as tight as 0.0011 of the screen -- a
little over a thousandth -- which only the `redraw_clip` branch can
produce.

The two rows are not a like-for-like pair, and the difference
matters when reading them. Both sources saw damage metadata on every
buffer, so arrival is not where the paths differ. Coarseness is, and
decisively. But the soundness figures were taken against very
different amounts of change, 3 changed tiles against 1998, so only
the virtual row's soundness carries weight as a test. The monitor
row's zero is true and uninformative: once coarseness is 1.0000 the
reported region contains every pixel on the screen, so no change can
fall outside it and soundness cannot fail by construction. A larger
sample would not make that row say more.

Three changed tiles over at most 62 comparisons -- two of the 64 frames
were a run's first and so had nothing to be compared against -- is not
a broken measurement, and what it means is worth stating. The stimulus repaints
a clock that only ever shows whole seconds, so almost every frame the
monitor source delivered was pixel-identical to the one before it --
and reported whole-frame damage anyway. A monitor stream therefore
sends frames at its own rate rather than at the rate the screen
changes, and its damage metadata distinguishes neither. The wall-clock
span of the run was not recorded, so how many frames a second that was
cannot be stated; the ratio of frames to changes can.

So the number that was worth taking is virtual's: **1998 changed
64x64 tiles over 17 comparisons, and not one of them outside the
reported damage**, with zero changed pixels outside it. That is the
failure FreeRDP's PR #14094 reports -- damage that omits a changed
area, which a server would trust and then never repaint, leaving the
client holding stale pixels. It did not happen here. Seventeen
comparisons is a small sample and an omission that depends on a race
would not necessarily show in it, so this is evidence that the
virtual path is sound rather than proof.

The stale array tail described above is the other reason it is
evidence rather than proof, and for these two rows it is unquantified:
`rectangles_repeated_from_buffer` was added to the spike after both
were measured. The exposure is bounded on one side -- a stale slot can
only widen the region a frame is credited with, so it can hide an
omission and cannot invent one -- which means these rows' zeros are
the weaker direction of the claim, and a non-zero result would have
been trustworthy on its own. Quantifying it needs a re-run, and
whoever re-runs should read that field before quoting a zero.

Two details of the virtual row are worth keeping. Thirteen of its 18
frames did report the whole frame, which is not a contradiction: the
stimulus was a window being mapped and painted for the first time,
and Mutter's redraw clip genuinely does cover the screen then. The
cost argument therefore cannot assume tight damage on every frame,
only that tight damage is available when the repaint is small. And 4
tiles came back only partly covered, which is the 64x64 tile grid
being coarser than the damage rectangles rather than any failure:
a partly covered tile is damage that is *tighter* than the measure.

#### What it took to measure, which is itself a finding

The numbers above needed a repainting window on the screen being
captured, and on a headless session that is harder than it sounds.
The stimulus was `gnome-terminal` running `watch -n 0.2 date`, a
small text region repainting five times a second.

For the virtual row the window has to be on the virtual monitor,
and it cannot be put there by hand: that monitor exists only while
the capture runs, `gnome-remote-desktop`'s screen share confines the
pointer to the monitor it is sharing, and a window cannot be moved
to a screen the pointer cannot reach. Keyboard shortcuts do not
rescue it either, because the window manager's
`move-to-monitor-right` needs a focused window and a headless
session has none to focus.

What works is to start the session with no pre-created monitor at
all -- `gnome-shell --wayland --headless --no-x11` without
`--virtual-monitor`, which starts cleanly and reports no monitor --
so that the portal's virtual monitor is the only screen there is and
every window must open on it. That is the configuration the virtual
row was measured in: `scripts/wayland-spike/session.sh wayland-spike none`.

### The PipeWire stream, and the buffer parameter that was wrong

The stream used to negotiate a format and then stop, linked and
formatted but stuck in `Paused` with `0 dequeued, 0 measured`. A
stream in that state has agreed on pixels and not on *buffers*, and
the reason was a buffer parameter the spike was getting wrong.

Mutter [offers two buffer parameters for a screen-cast
stream][mutter-buffer-params]: the first
has three blocks and marks `SPA_META_SyncTimeline` mandatory, the
second is a plain single-block fallback. A client that does not wait
on timeline file descriptors must not accept the first, because it
would read pixels before the GPU had finished writing them. The
spike now states `SPA_PARAM_BUFFERS_blocks` is 1, which is true of
what it reads and leaves only the fallback to agree on.

**That was it.** The change was made on the strength of the source
reading alone and is now confirmed by measurement: the same
subcommand that dequeued nothing now runs
`Connecting -> Paused -> Streaming -> Paused -> Unconnected` with 4
buffers allocated and up to 60 dequeued, 0 corrupted and 0 too
short, and negotiates all 32 damage slots it asks for. Every number
in the damage table came through that path.

Two things about the stream's shape are worth recording, because
neither was obvious before it ran. A virtual stream does not share
the session's monitor: it creates its own, 1280x720 by default
against a session whose other monitor was 1920x1080, and that
monitor exists only while the capture holds the stream. And frames
arrive on repaint rather than on a clock, so a static desktop
delivers one buffer and then nothing at all -- a 200-second run
against an idle session measured a single frame. A capture deadline
is therefore not a measure of how long the stream worked; it is
mostly a measure of whether anything on screen moved.

The spike can also be pointed at a node on the user's own PipeWire
daemon, with no portal session and no consent, which is how the
plumbing is exercised when the portal will not cooperate. Against an
audio node -- the only producer this host had -- it reported
`Connecting -> Paused -> Error("no target node available") ->
Unconnected` and `0 allocated`, which is the right answer to a wrong
question.

### Input injection, and the lock keys

`wayland-spike input --toggle caps`, replaying the restore token, on
the headless session. This worked, and went through a compositor
restart on a replayed token without a dialog.

`ConnectToEIS` returned a socket; `reis` 0.7 completed the handshake
as a sender context against `mutter default seat`, negotiating
`ei_device` 2, `ei_keyboard` 1, `ei_pointer` 1,
`ei_pointer_absolute` 1, `ei_touchscreen` 2 and the rest at 1. Three
devices arrived and all three resumed: a virtual pointer (pointer,
button, scroll), a virtual keyboard (keyboard, with a keymap), and a
shared virtual absolute pointer (pointer_absolute, button, scroll)
carrying one region, 1920x1080 at the origin. A key press and
release of evdev 42 and a relative pointer motion were both accepted.

**The lock-key state cannot be read.** There is no getter in the
protocol: the state arrives, if at all, as an `ei_keyboard.modifiers`
event carrying XKB masks. Over a run that pressed Caps Lock and
waited, **no `ei_keyboard.modifiers` event arrived at all** -- the
locked mask read 0x0 before, during and after. So a backend has
neither a synchronous read nor, here, an event to latch.

The keymap the server sent is 68402 bytes of XKB text with eight
`modifier_map` entries, and resolving the lock keysyms through it
gives:

| Lock key | Modifier | Bit | Through |
|---|---|---|---|
| Caps Lock | `Lock` | 1 | `<CAPS>` |
| Num Lock | `Mod2` | 4 | `<NMLK>` |
| Scroll Lock | none | -- | not in any `modifier_map` |

Scroll Lock is bound to no real modifier in this keymap, so even a
modifiers event would carry nothing about it. The keymap binds
`Caps_Lock` and `Num_Lock` where the stock convention expects them,
which is worth knowing because the conventional bits are what a
backend would otherwise guess.

### Clipboard: refused, and narrowed to one guard

`wayland-spike clipboard` failed at the first call:

```
Clipboard.RequestClipboard before Start
  because: org.freedesktop.DBus.Error.Failed: Invalid state
```

The frontend raises that from
[`handle_request_clipboard()`][xdp-clipboard-guard] when
[`remote_desktop_session_can_request_clipboard()`][xdp-can-request-clipboard]
says no, which it does on exactly three conditions: the clipboard has
already been requested, the session is not in `INIT`, or the frontend's `version`
for the backend's `org.freedesktop.impl.portal.RemoteDesktop` reads
below 2.

**Reading 1.20.3's source eliminates the first two.** It was the
session's first such call. And the frontend's session state is an
[enum of three][xdp-session-state-enum] with no step between `INIT`
and `STARTED`: it is assigned `STARTED` only [where `Start`'s response
arrives][xdp-state-started] and `CLOSED` only [on
close][xdp-state-closed]. `SelectDevices` therefore leaves the session
in `INIT`, which is why
[`remote_desktop_session_can_select_devices()`][xdp-can-select-devices]
tests for `INIT` too, and restoring from a token is something the
backend does
inside that same call rather than a state the frontend tracks. So
neither the spike's call order -- `RequestClipboard` after
`SelectDevices` and before `Start`, both admitted by the guard --
nor the restore token can be what refused these runs. **Two earlier
hypotheses on this page are retired by that reading**: a stale
property cache for a backend restarted under the frontend, already
refuted by reproducing the refusal against a freshly started pair,
and the restored session being past `INIT`, which the enum says it
cannot be.

That leaves the version guard, and it is a guard on what the
*frontend* believes rather than on what the backend exports. The
backend [sets its impl version to 2][xdpg-impl-version]
(`xdg-desktop-portal-gnome` 48.0), but the frontend reads that from [a
proxy built once, at startup][xdp-proxy-built], and nothing re-reads
the property or emits `PropertiesChanged` for it. A frontend holding
`0` there refuses the clipboard for every session it ever serves, for
its whole life.

What would have to be true for that is narrower than it sounds, and
is the weak point of this hypothesis rather than a detail: the proxy
is built with `G_DBUS_PROXY_FLAGS_NONE`, which both activates the
name and loads its properties, and
`org.freedesktop.impl.portal.desktop.gnome.service` makes the backend
activatable. So the read fails only if the backend could not answer
at that moment -- which a headless session built by hand can produce,
the backend being a GTK program that needs a display the shell may
not have been serving yet. What it does explain, and the retired
hypotheses did not, is why restarting both daemons changed nothing:
what was never varied is the order they came up in.

That hypothesis is **untested**, and it is not testable from
outside: the cached value is private to the frontend, and the
`org.freedesktop.portal.Clipboard` interface is [exported regardless
of it][xdp-clipboard-exported], so its presence says nothing. The
test is to start the backend first, restart the frontend against it,
and re-run `clipboard` -- one run, and so one more consent. The
UTF-8 round trip in both directions remains **not answered**.

Everything in the three paragraphs above is a source reading of the
installed packages, not a measurement. What was measured is the
refusal itself, twice.

**The refusal did not reproduce at `seat0`, and the round trip
half-works.** On the console session of 2026-12-25 the same
subcommand, against the same binary and the same package versions,
reported `Clipboard v1, enabled on the session: true` and wrote 34
bytes: `SetSelection` was sent and the transfer requested 5 ms
later. So `Invalid state` was a property of the headless
arrangement, not of the portal, and none of the three guards above
is a standing obstacle.

**The inward half was then measured, three times, and never fired.**
On 2026-12-29, with a person at the keyboard copying text in another
application, `CLIPBOARD_INBOUND_SECONDS` set to 60 and then 90 and 90,
the spike recorded no `SelectionOwnerChanged` naming another owner,
no advertised MIME types and no bytes read -- the last time on a
session whose grant carried the clipboard and whose outward half
completed in the same run. That makes the inward half a **measured
negative** rather than an unmeasured half, and it is a limitation the
verdict has to name rather than a gap it can leave open. Why it does
not fire is not diagnosed; the candidates are listed with the run.

One thing a restored session gets, or does not, is the clipboard
itself. The grant records clipboard membership in the fourth field of
its stored tuple, and replaying a grant whose field is `false` --
which is every grant `persist` creates, since it never calls
`RequestClipboard` -- gets a session that refuses `SetSelection` with
`org.freedesktop.DBus.Error.AccessDenied: Clipboard not enabled`.
Replaying one whose field is `true` gets the clipboard back silently.
Persistence and the clipboard compose; a grant made without the
clipboard simply does not carry it.

### Cursor metadata

The metadata channel works and no shape was seen. `cursor --source
virtual` negotiated `CursorMode(4)`, metadata, out of
`CursorMode(7)`, and **every buffer carried the cursor metadata
block: 10 of 10**. None of them carried data, and no image arrived.

That is the expected reading rather than a failure. An update
carries a bitmap only when the shape changes, and nothing moved the
pointer: the session is headless, the stream was a virtual monitor
the pointer cannot be steered onto, and the pointer therefore never
crossed a surface that asks for a different cursor. So what is
established is that `CursorShape` can be fed from this path -- the
metadata is negotiated and present on every frame -- and what is not
is the content of an update, which needs a pointer that moves.

**A pointer moved on 2026-12-25, and shapes arrived.** On the
console session, `cursor --source monitor` negotiated the same
`CursorMode(4)` out of `CursorMode(7)` and carried metadata on
244 of 244 buffers, of which 244 carried data and **3 carried an
image**: `RGBA` 24x24, stride 96, rows packed, hot spot (7, 5)
inside the image. That settles the content question. `CursorSource`
is satisfiable from this path, the hot spot is where the trait needs
it, and the format is `RGBA` rather than the `BGRX` the screen
stream negotiates -- so a backend converts the cursor, or declines
it.

A second head on 2026-12-29 repeated it with one number changed: 52
of 52 buffers carried metadata, 52 updates carried data, 15 were
cursor-only frames, 1 carried an image, and the hot spot was (3, 1)
rather than (7, 5). The shape differed, so the hot spot did. **A
backend must read the hot spot from each image rather than learn it
once**, which is the only thing the second measurement adds and is
worth the line.

### Persistence asked for on the wrong call

`wayland-spike persist --wrong-call` puts `persist_mode` on
`ScreenCast.SelectSources` rather than on
`RemoteDesktop.SelectDevices`. The portal refused it, as quoted from
the run:

```
ScreenCast.SelectSources on the remote-desktop session
  because: org.freedesktop.portal.Error.InvalidArgument: Remote
  desktop sessions cannot persist
```

So the string is now quoted from a live refusal rather than from
`strings` on the binary. `ashpd` 0.14 offers `set_persist_mode` on
both interfaces, so asking on the wrong one compiles.

### Gates, and what was not opened

| Gate | Status |
|---|---|
| A GNOME Wayland session at `seat0` | **Opened on 2026-12-25**, as a second user logged in at the machine's own screen, which is what let it co-exist with the X11 desktop andris is developed in. The physical-monitor row of the damage table is measured. |
| `apt install mutter` | Not opened, and now redundant: the installed `gnome-shell` 48.7 offers `--headless --virtual-monitor`, so a headless virtual-monitor session needs no package. |
| Enable `gnome-remote-desktop-headless.service` | Deliberately skipped. It is a consumer of Mutter's private screen-cast API, not a session source. |
| Reboot the host | **Opened on 2026-12-29**, on a second physical machine rather than the dogfood host, since a machine that can be rebooted on demand and logged back in by `gdm3` autologin answers the question without a person at the screen. The token survived, the grant kept its match string, and the replay took 62 ms. The dogfood host's own head is still unconfirmed, which is one reboot and one `console.sh replay`. |
| Run `gnome-remote-desktop` as a viewer | **Opened, then undone.** Stored RDP credentials (`grdctl rdp set-credentials`), a self-signed certificate and `/usr/libexec/gnome-remote-desktop-daemon` run by hand in the session, authorised by the operator so that they could answer the consent dialog. See [Answering the dialog on a headless session](#answering-the-dialog-on-a-headless-session) for the exposure and the undo steps. |
| A fresh portal consent for a screen cast | **Opened.** The operator answered the dialog twice, through an RDP view onto the headless session, which is what unblocked every number above. |

### Still unverified

- **Why** the inward half of the clipboard round trip never fires.
  That it does not is now measured rather than unmeasured: three
  windows, 60 s and 90 s twice, recorded no owner change at all, the
  last of them on a session whose grant carried the clipboard and
  whose outward half worked in the same run. The three candidate
  explanations are in [a second physical head, and the
  reboot](#what-the-spike-measured-a-second-physical-head-and-the-reboot)
  and none is tested.
- Whether the **dogfood host's own** head keeps its match string
  across a reboot. A physical head does, measured on 2026-12-29, but
  the grant is keyed by monitor identity, so that transfers as a
  property of physical monitors rather than as a fact about this
  one. One reboot and one `console.sh replay` settles it.
- Soundness at scale. The largest sample is now 12,567 changed
  tiles over 59 comparisons with nothing outside reported damage, on
  top of 1,998 over 17 on the virtual source; an omission that
  depends on a race still need not appear in a sample that size.
- Whether an *identical* reported rectangle can be a stale slot.
  `rectangles_repeated_from_buffer` reads 1 on 56 of the 60 frames of
  the 2026-12-29 row and nothing on the other 4, which are the first
  use of each allocated buffer and so cannot be stale -- and they
  report the whole frame too, which is what rules out the stale tail
  as an explanation for whole-frame coarseness. On the other 56 a
  re-reported rectangle and a stale one are equal and the figure
  cannot tell them apart.
- `InputSink::lock_state`. No `ei_keyboard.modifiers` event has ever
  arrived, and `input` has not been run since; a grant that restores
  input silently now exists, so the run no longer costs a consent.
- Mutter issue #4380 itself, which was read from search results
  rather than from `gitlab.gnome.org`; that site answers an
  automated fetch with HTTP 406.

Two things this list does not ask for. `gnome-shell --nested` is not
worth testing on this host: it dumped core inside three minutes, and
an RDP view onto the headless session reached the dialog instead. How
a headless consent can be answered at all is therefore settled -- see
the note on `gnome-remote-desktop` as a viewer below.

### Answering the dialog on a headless session

The consent dialog is raised on a monitor nobody is looking at, and
every attempt to work around that is worse than the problem: a
nested session crashes here, and manufacturing a consent
programmatically is not a thing a backend may do.

What works is to let the operator see the session.
`gnome-remote-desktop` is the wrong answer as a *session source* --
it is a client of Mutter's private screen-cast API, as recorded
above -- but it is the right answer as a *viewer*. Configured with
`grdctl rdp set-credentials` and a self-signed certificate, and run
as `/usr/libexec/gnome-remote-desktop-daemon` in the session's own
environment, it shares the existing monitor and carries real pointer
and keyboard input back to it. The operator sees the dialog and
clicks it, which is an ordinary consent and not a bypass.

The daemon's RDP listener accepts connections from off-host, with
stored credentials and a self-signed certificate. Reach it over
loopback or a tunnel only, and undo it when done: `grdctl rdp
clear-credentials`, `grdctl rdp disable`, and delete the certificate
and key it was given.

Two practical notes for whoever repeats this. It binds 3390 when
3389 is taken, and says so only at debug level, so check the port
the daemon reports rather than the one `ss` shows. And in screen
sharing the pointer is confined to the monitor being shared, so a
window cannot be dragged onto a virtual monitor that the capture
created -- which is why the virtual measurement needs a session with
no pre-created monitor instead.

## What the spike measured: a console GNOME session at `seat0`

Gate 1 was opened on 2026-12-25, which is what the headless
measurements above could not reach. The numbers were taken between
`2026-12-25T06:24:23Z` and `2026-12-25T06:25:34Z` against the same
package versions as the headless runs and the same spike binary
(SHA-256 `17056e4b1283...`, recorded in full in the report). Unlike
the headless runs, **the reports were kept**: `console.sh` writes
them under `$XDG_STATE_HOME/wayland-spike/console/`, one text report
and one JSON file per subcommand.

One stamp is weaker than it should be. The report's `spike commit`
field reads `unknown`, with `spike dirty: 0 changed paths`, so the
build is identified by the binary's hash rather than by a revision.
The binary was built from the branch this console run was made from
and nothing in the spike changed between the build and the run, but a
reader cannot check that from the report alone, which is the
provenance gap the headless runs were bitten by in the other
direction.

### The session the measurement ran against

A GNOME Wayland login at the machine's own screen, as a **second
user account**. That detail is not incidental: a Wayland GNOME
session does not co-exist with the X11 desktop andris is developed
in, and a separate account is what let both run at once.

| Property | Value |
|---|---|
| `loginctl` | `Seat=seat0`, `Remote=no`, `Type=wayland`, `Service=gdm-password`, `State=active` |
| Connector | `card0-HDMI-A-1` connected; the eight other heads on `card0` disconnected |
| Monitor | `HDMI-1`, `GSM`, "LG ULTRAWIDE", `3440x1440@59.973`, `is-current` and `is-preferred` |
| Compositor | `gnome-shell` 48.7-0+deb13u2, owning `org.gnome.Mutter.ScreenCast` |
| Other screen-cast clients | None. `gnome-remote-desktop` was inactive and its RDP listener disabled for the whole run, so the spike was the only client of the monitor source. |

Two things about the arrangement contradict what the headless runs'
notes predicted, and both matter to anyone repeating it.

**A second user means a second `systemd --user`.** The headless runs
recorded that `systemd --user` is per user rather than per session, and
concluded that a console login and the RDP desktop would share one
bus and one portal instance, so the spike would need no environment
of its own. That holds only while both sessions belong to the *same*
user. A separate account gives the console session its own bus, its
own `xdg-desktop-portal` and its own `gnome-shell` -- and that turns
out to be the better arrangement. The portal starts *after* the
GNOME session exists, so it exports `ScreenCast` and `RemoteDesktop`
without the restart the runbook warns may be needed, and restarting
it disturbs no other desktop. The spike does then need an
environment of its own.

**The runner has to be told which session it is in.** `console.sh`
proves `seat0` by reading `$XDG_SESSION_ID` from its own environment
and asking `loginctl` about that session. Driven over `ssh`, as it
was here, the variable names the `ssh` session, which has no seat
and `Remote=yes`, so the check refuses. It was satisfied by passing
the console session's real id -- which `loginctl` independently
confirms as `Seat=seat0 Remote=no Type=wayland` -- and not by
`CONSOLE_SKIP_SEAT_CHECK=1`, which suppresses the check rather than
answering it. The id is minted at each login, so a script that
looked it up itself would be worth having before the reboot run.

### What it found

| Subcommand | Exit | Result |
|---|---|---|
| `persist` | 0 | Session started in 13465 ms, fresh consent, 1 stream, `DeviceType(3)`; a token returned and stored |
| `capture --source monitor` | 0 | Node 45, 3440x1440, `VideoFormat::BGRx`, `DataType::MemFd`; 4 buffers allocated, 60 dequeued, 60 measured, 0 corrupted, 0 too short |
| `cursor` | 0 | 244/244 buffers carried metadata, 244 updates with data, 3 images |
| `clipboard --no-token` | 0 | `Clipboard v1, enabled on the session: true`; 34 bytes written, transfer requested after 5 ms |

The damage numbers are the point of the run, and they are in the
table under [Damage: arrival, coarseness and
soundness](#damage-arrival-coarseness-and-soundness) with the other
sources, where they can be compared. In short: **arrival 60/60,
coarseness a flat 1.0000, soundness 0 changed tiles outside reported
damage of 118 changed over 59 comparisons, 32 of 32 slots
negotiated.**

The consent cost 13465 ms of a person's time, against the 13978 ms
the headless run's did -- two independent measurements of the same
thing, which is a human reading a dialog and clicking it.

### What the run does not establish

- **The stimulus is inferred, not observed.** `console.sh` starts
  `xterm` running `watch -n 0.2 date`, a screen that changes in one
  small place, and the operator did not have eyes on the screen for
  the capture step. That the stimulus worked is read back out of the
  numbers: 118 changed tiles over 59 comparisons is about two tiles
  per comparison, which is a small localised change rather than a
  still screen or a whole-screen repaint. A run with the stimulus
  confirmed on screen would be tidier, and would cost one consent.
- **`input` was not run.** `console.sh` in its default mode runs
  `persist`, `capture`, `cursor` and `clipboard`, so the lock-key
  gap recorded under open question 6 is untouched by this run and
  `InputSink::lock_state` is no better understood than before.
- **The inward clipboard half was off**, as it is by default.
- **`--source window` and `--source virtual` were not run against
  this session**, so the physical row covers the monitor source
  alone.

## What the spike measured: a second physical head, and the reboot

Gate 4 is the reboot, and it was taken on 2026-12-29 -- not on the
dogfood host, but on a second physical machine. The reason is the
constraint the console run established: a monitor session's grant is
keyed by monitor identity, so the answer has to be taken against a
real head, and the dogfood host's own head is behind a GNOME session
that exists only while somebody is sitting at it. A machine that can
be rebooted on demand and logged back in without a person answers the
question at a much lower price.

That machine is `workbench`, an otherwise idle desktop used for
electronics work. It is not a weaker instrument for this. Every
package checked -- those in the table below, and `glibc` -- is the
same version as the dogfood host's, and
the head advertises the same `3440x1440@59.973`, which makes its
damage row directly comparable to the console row above. What differs
is the GPU driver, and that turns out to be the useful part of the
difference.

| Property | `workbench` | Dogfood host |
|---|---|---|
| GPU and driver | GeForce GTX 1060, `nouveau` | Radeon 780M, `amdgpu` |
| CPU | Ryzen 5 3600, 12 threads | Ryzen 7 8845HS, 16 threads |
| `gnome-shell` | 48.7-0+deb13u2 | the same |
| `xdg-desktop-portal`, `-gnome` | 1.20.3+ds-1, 48.0-2 | the same |
| `pipewire`, `wireplumber`, `libei1` | 1.4.2-1, 0.5.8-2, 1.3.901-1 | the same |
| Monitor | `HDMI-1`, `GSM`, "LG ULTRAWIDE", `3440x1440@59.973` | the same vendor and model strings, and the same mode |

Whether that is literally the same panel moved between machines was
not recorded, and it does not matter to any number here: what the
grant stores is a match string, and `workbench`'s reads
`GSM:LG ULTRAWIDE:0x00013456`.

The runs were made between `2026-12-29T07:03:44Z` and
`2026-12-29T09:12:07Z`, with the reboot in the middle, against the
same spike binary as the console run (SHA-256 `17056e4b1283...`),
built from commit `1e1c4da`. The same provenance weakness applies and
for the same reason: `console.sh` reads its commit with `git -C
"$SCRIPT_DIR" rev-parse HEAD`, and the binary was staged outside a
checkout, so the reports say `spike commit: unknown` and the revision
is recorded here instead of in them.

Two of the runs below are weaker evidence than the rest, and the
difference is marked where it matters. `console.sh` keeps a report
per subcommand under `$XDG_STATE_HOME/wayland-spike/console/`, and
those were pulled off the machine. The last two clipboard runs were
driven by hand rather than through `console.sh` and were not given
`--json`, so what survives of them is the terminal output quoted
here, and the permission-store entry they left behind.

### Logging in without a person, which is what made the reboot cheap

The console run's open complaint was that `console.sh` proves `seat0`
by trusting `$XDG_SESSION_ID` from its own environment, and that the
id is minted afresh at each login -- so a reboot test driven over
`ssh` has to be told the new id. Both halves of that were hit here,
and the fix for the second is configuration rather than code.

`gdm3` was set to log the test user in automatically, by adding
`AutomaticLoginEnable=true` and `AutomaticLogin=<user>` to the
`[daemon]` section of `/etc/gdm3/daemon.conf`, and the session was
pinned to Wayland GNOME by creating
`/var/lib/AccountsService/users/<user>` with `Session=gnome` and
`SessionType=wayland`. Idle blanking and screen locking were turned
off for that user (`org.gnome.desktop.session idle-delay 0`,
`org.gnome.desktop.screensaver lock-enabled false` and
`idle-activation-enabled false`), because a locked session is not one
a capture can be driven against.

Three notes for whoever repeats it. `/etc/gdm3/daemon.conf` is a dpkg
conffile with no `.d` drop-in support, so this is an edit to a
packaged file and wants a backup taken first; it is **not** managed by
the fleet's Ansible, which touches gdm only for the no-suspend dconf
keys. The file ships the keys commented out, so an idempotency guard
that greps for `AutomaticLoginEnable = true` matches the template and
silently does nothing -- anchor it to the line start instead. And the
reverse of all of this is a file copy, a file deletion and three
`gsettings reset` calls, which is worth doing on a machine that is not
dedicated to the test.

With that in place the sequence a reboot test needs is: reboot,
wait, read the new session id out of `loginctl`, and run
`console.sh replay` against it. Nobody has to be at the screen, which
is the whole point -- the one thing that still needs a person is a
fresh consent dialog.

| Property | Value |
|---|---|
| `loginctl` after the reboot | `Seat=seat0`, `Remote=no`, `Type=wayland`, `Class=user`, `Service=gdm-autologin`, `Active=yes` |
| Connector | `card0-HDMI-A-1` connected, `enabled`, 256-byte EDID; the other three heads disconnected |
| Compositor | `gnome-shell` 48.7-0+deb13u2, owning `org.gnome.Mutter.ScreenCast` |
| Portal | `ScreenCast` v5, `RemoteDesktop` v2, `Clipboard` v1, all exported without a restart |
| Other screen-cast clients | None; `gnome-remote-desktop` was never started on this host |

### Gate 4: the reboot, answered

The token was taken with a fresh consent at `07:03:44Z`, the machine
was rebooted, and the token was replayed afterwards. The numbers:

| | Before the reboot | After |
|---|---|---|
| `start_elapsed_ms` | 29068 | **62** |
| `token_replayed` | false | true |
| `screen_cast_half_restored` | — | **true** |
| `replaced_the_replayed_token` | — | false, so the token returned is the token replayed |
| Streams | 1 | 1 |
| Devices | `DeviceType(3)` | `DeviceType(3)` |

The host's boot time moved from 06:21:06 to 18:39:29 local, the
autologin brought `seat0` back with nobody at the keyboard,
`card0-HDMI-A-1` reconnected, and the token file on disk was
byte-identical across the reboot (SHA-256 `cb275d33...`, 37 bytes).
62 ms leaves no room for a dialog, and none was raised.

The permission-store entry survived intact rather than degrading:

```
before  ts=1798527949725811 mask=3 clip=false streams=[(0, 1, <'GSM:LG ULTRAWIDE:0x00013456'>)]
after   ts=1798530006886316 mask=3 clip=false streams=[(0, 1, <'GSM:LG ULTRAWIDE:0x00013456'>)]
```

Only the timestamp moved. The match string is the same string, which
is the thing the reboot was testing: `find_monitor_by_string()` found
the monitor again, so **a physical monitor's identity is stable
across a reboot on this stack**, and a restore token for a real head
is worth something to a backend. That is the opposite of what a
headless virtual monitor does, where the identity changes with each
compositor and the grant is written back empty.

One caveat, stated rather than buried: this is `workbench`'s head, not
the dogfood host's. The keying is by monitor identity, so strictly
the result transfers as "a physical head's match string is stable
across a reboot" and not as "the dogfood host's grant will survive".
Confirming it there costs one reboot and one `console.sh replay`, now
with a known answer to compare against.

### What a grant actually contains, which explains the rest

Reading the permission store either side of several deliberate and one
accidental variation made the stored tuple legible, and it is worth
writing down because every other result on this page follows from it.
Table `remote-desktop`, read with
`org.freedesktop.impl.portal.PermissionStore.Lookup`:

```
('GNOME', uint32 1, <(int64 0, int64 <timestamp>, uint32 <device mask>,
                      <clipboard>, <streams a(uuv)>)>)
```

Four grants existed on the machine at the end of the evening, and
together they are a truth table for what a replay restores:

| Grant | Device mask | Clipboard | Streams | What a replay of it gets |
|---|---|---|---|---|
| `e8de512b` | 3 | true | the match string | Keyboard, pointer, clipboard and screen cast, silently |
| `d727d512` | 3 | false | the match string | Keyboard, pointer and screen cast; `SetSelection` refused |
| `1d4f0e0a` | **0** | true | the match string | Clipboard and screen cast, and no input devices -- *predicted; this one was never replayed* |
| `1a7ac88e` | 3 | false | **empty** | Keyboard and pointer, and no pixels, for ever |

Three of those four rows were replayed and the last column records
what came back. The `1d4f0e0a` row is read off the stored tuple
alone, and is marked because it is the one prediction in the table.

**A restored session gets exactly what its grant recorded, and
nothing else.** That is the one-line reading, and it was arrived at
by correcting a wrong one. The first attempt replayed a token created
by `persist`, which never calls `RequestClipboard`, and
`Clipboard.SetSelection` answered
`org.freedesktop.DBus.Error.AccessDenied: Clipboard not enabled`;
that was first written up here as persistence and the clipboard being
mutually exclusive. It is not. The run had varied two things at once,
and isolating them -- replaying the same grant with and without the
screen-cast half, then replaying a grant whose fourth field was
`true` -- showed the clipboard coming back enabled, outward round trip
in 2 ms, no dialog, grant re-serialised unchanged. The fourth field
of the tuple is clipboard membership, and it composes with everything
else.

`e8de512b` is the one that matters to a backend, because it is the
complete set: device mask 3, clipboard `true`, and the monitor's match
string. Replaying it restored all three at once, with no dialog, and
re-serialised intact:

```
wayland-spike clipboard, 2026-12-29T09:12:07Z
  portal        Clipboard v1, enabled on the session: true
  outward       SetSelection sent; transfer requested after 2 ms, 34 byte(s)
                written as text/plain;charset=utf-8

ts=1798535527029137 mask=3 clip=true streams=[(0, 1, <'GSM:LG ULTRAWIDE:0x00013456'>)]
```

So **one consent can cover everything a Wayland backend needs**, and
one token restores it after a reboot. A backend does not have to ask
three times or keep three grants.

### The trap in `xdg-desktop-portal-gnome`, reproduced on real hardware

Grant `1a7ac88e` is the empty-stream row, and it was emptied by this
work rather than found that way. Its token was replayed in a session
built with no screen-cast half, the portal re-serialised the grant
with what the session ended up holding -- `@a(uuv) []` -- and the
grant's screen cast was gone permanently. No later replay recovers
it.

That is exactly the re-serialisation hazard recorded from the
headless runs under [What consent costs, and how a grant is
lost](#what-consent-costs-and-how-a-grant-is-lost), and it had only
been seen there as a consequence of a monitor's identity changing.
Here it was caused by the *client's own session shape*, on hardware
whose monitor never went anywhere. For a backend that is a sharper
warning than the headless one: it is not enough to close the session
cleanly, because a clean close of a session that asked for less than
the grant holds will narrow the grant to fit. A backend that
sometimes runs without pixels must not replay the grant that carries
them.

Grant `1d4f0e0a` records a second version of the same lesson from the
other direction. It has a stream and no devices because the consent
dialog's remote-interaction element was missed while the operator was
waking a sleeping keyboard -- the screen was shared, the input was
not. A grant can be *incomplete* as well as narrowed, and nothing in
the protocol tells the client which it is holding until a call fails.
Reading the permission store is the only way to know, and a backend
that cares should read it.

### Damage, cursor and the clipboard on this head

The damage row is in the table under [Damage: arrival, coarseness and
soundness](#damage-arrival-coarseness-and-soundness) with the others.
It is the console row's shape, two orders of magnitude further out:
**arrival 60/60, coarseness a flat 1.0000, 0 changed tiles and 0
changed pixels outside all reported damage, of 12,567 tiles changed
over 59 comparisons, 32 of 32 slots negotiated.** The stream was node
63, 3440x1440, `VideoFormat::BGRx`, `DataType::MemFd`, 4 buffers
allocated and 60 of 60 measured with none corrupted or short.

Two things that gives that the console row could not. The first is
that **the driver is not the variable**: `nouveau` and `amdgpu`
report damage identically, which removes the last benign explanation
for whole-frame reporting that did not require reading Mutter's
source. The second is scale: 118 changed tiles was a thin sample to
rest "sound" on, and 12,567 with zero leakage is not thin.

It also closes the stale-tail question this page had left open.
`rectangles_repeated_from_buffer` compares each frame's damage array
against the previous frame on the *same* buffer, and across the 60
frames it reads 1 on 56 of them and nothing on 4 -- the four being the
first use of each of the 4 allocated buffers, where there is no
earlier array to compare with. Those four frames cannot be stale by
construction, and they report the whole frame too. **So whole-frame
coarseness is what the compositor writes, not an artifact of reading
a stale slot.** What the figure cannot do is discriminate on the other
56: a genuinely re-reported identical rectangle and a stale one are
equal, so they are indistinguishable by equality alone. What it does
rule out is a stale *tail*, since `reported_rectangles` is 1 on all 60
frames and an array that never shrinks leaves nothing behind it.

The cursor behaved as it did on the console run, with one new number.
`CursorMode(4)` was negotiated out of `CursorMode(7)`; metadata
arrived on 52 of 52 buffers, all 52 carried an update, 15 of them were
cursor-only frames, and **1 carried an image**: `RGBA` 24x24, stride
96, rows packed, hot spot (3, 1) inside the image, of 576 pixels 304
transparent, 182 translucent and 90 opaque. The hot spot differs from
the console run's (7, 5) because the shape does, which is the point --
the hot spot is per-image and a backend must read it per-image rather
than assume one.

The clipboard's outward half worked on every session tried here, cold
or restored: `SetSelection` sent, the transfer requested 2 to 6 ms
later, 34 bytes written as `text/plain;charset=utf-8`.

**The inward half did not work, across three attempts, and is now a
measured negative rather than an unmeasured half.** The spike waits
for `SelectionOwnerChanged` to name an owner other than itself and
then reads what is advertised. Across a 60-second window and two
90-second windows, with text copied in a GNOME text editor while the
spike waited, it recorded:

```
inward.owner_changes         []
inward.owner_changed         false
inward.mime_types_advertised []
inward.bytes_read            0
```

The third of those ran on a session whose grant carried the clipboard
and full device mask, and which reported `enabled on the session:
true` and completed its outward half in the same run, so the session
was not the problem. What this does not settle is *why*. Three
candidates are open and none is tested: that the portal announces an
owner change only to a session holding something stronger than this
one does, that `SelectionOwnerChanged` is not emitted for a selection
a non-portal application took, or that the copies landed outside the
window despite being made inside it -- of the three attempts, the
first had copies that were certainly mistimed, and in the third the
copies are the operator's report rather than something the spike can
confirm. It is a negative worth recording and not a diagnosis.

### What this run does not establish

- **`input` was not run**, so `InputSink::lock_state` and the missing
  `ei_keyboard.modifiers` event are no better understood than before.
  Grant `e8de512b` would now let that run happen with no dialog at
  all, which makes it cheaper than it has ever been.
- **The cost of a frame was not measured.** Whole-frame damage on a
  second physical head makes the master plan's open question 2
  unavoidable, and nothing here answers it.
- **Nothing was measured against the dogfood host's own head after a
  reboot**, as above.
- **`--source window` and `--source virtual` were not run** against
  this session either, so the physical rows still cover the monitor
  source alone.
- **One run failed at close** with
  `org.freedesktop.DBus.Error.UnknownMethod: Object does not exist at
  path ".../session/1_160/ashpd_JDOiecukjw"`, the session object
  having already gone. The grant survived it anyway, which is mildly
  surprising next to the rule that an unclean stop loses the token,
  and suggests the portal had already processed the close before the
  client's own call reached it. Not investigated.

## The master plan's open questions

The headless numbers below were taken between `2026-12-22T20:02Z`
and `2026-12-22T20:50Z` (the morning of 2026-12-23 in Australian
Eastern Daylight Time); the console numbers on 2026-12-25 and the
second physical head's on 2026-12-29, each dated where it is cited.
All of them ran against
`gnome-shell` 48.7-0+deb13u2, `libmutter-16-0` 48.7-0+deb13u1,
`xdg-desktop-portal` 1.20.3+ds-1, `xdg-desktop-portal-gnome` 48.0-2,
`pipewire` 1.4.2-1 and `libei1` 1.3.901-1, with the spike built on
`ashpd` 0.14.3, `pipewire` 0.10.1 and `reis` 0.7.1. The dogfood host
also carries `gnome-remote-desktop` 48.1-4, which the headless runs
used as a viewer; on the second physical host it was never started,
and whether it is installed there was not recorded.

**1. Does Mutter report real damage, and does it differ between a
physical monitor and a virtual one? Answered, and the axis was the
wrong one.** `wayland-spike capture --source monitor` and `--source
virtual` differ absolutely, 1.0000 against a minimum of 0.0011. The
console run of 2026-12-25 then measured a real 3440x1440 head and
found 1.0000 on every one of 60 frames -- identical to the headless
*monitor* source, and nothing like the virtual one. So the split is
by source **kind**, not by physical against virtual, which is a
sharper reading than #4380 invites.

What a physical monitor does report is **sound**: 0 changed tiles
outside all reported damage, of 118 changed over 59 comparisons on
the dogfood host, and of 12,567 changed over 59 comparisons on a
second physical head on 2026-12-29. The damage is not wrong, it is
uninformative. Three benign explanations are excluded -- 32 damage
slots were requested and 32 negotiated, the compositor logged no
`Not enough buffers`, and the two physical heads run different GPU
drivers (`amdgpu` and `nouveau`) and report identically -- so
whole-frame reporting is the monitor source's own behaviour, and not
slot starvation or a driver.

**2. If damage is whole-screen, is andris still worth running? Not
answered here; [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/) owns it.** It needs the per-frame
cost of a full capture and tile compare against the same figure for
the X11 backend, and andris has no instrument for that
today. No program here measured cost. What
this page contributes is the input to that sum: for a monitor
source the answer is whole-screen, every frame, with no spread to
exploit.

**3. Where does the Wayland session come from? Two of three
answered.** `gnome-remote-desktop` is withdrawn as a session source
on the evidence above -- its daemon is a client of Mutter's private
`org.gnome.Mutter.ScreenCast`, attaching to a compositor as andris
would. `mutter --headless` needs no package: the installed
`gnome-shell` 48.7 does it, and `scripts/wayland-spike/session.sh`
is the invocation every headless number here was taken against. The
console `seat0` session was tried on 2026-12-25 and works as a
source: a second user's GNOME Wayland login at the machine's own
screen, which andris attaches to rather than creates. That is the
candidate closest to "attach, do not own", and it is now the only
one of the three still standing.

**4. Does a restore token survive a user-unit restart and a reboot?
Answered, both halves.** `wayland-spike persist` restored in 10 ms
against the 13978 ms a human consent took, survived a restart of the
capturing process, and survived a compositor restart. It does not
rotate: the token returned is the token replayed, where the
specification calls it nominally single-use. What a restart reveals
is that the answer depends on the source -- a virtual session's
stream is stored as a type tag and comes back every time, a monitor
session's is stored by monitor identity and was watched degrading to
input-only once the compositor restarted.

**The reboot half was taken on 2026-12-29, on a physical head, and
the token survived it.** A fresh consent cost 29068 ms; after the
reboot the same token replayed in **62 ms** with the screen-cast half
restored, and the stored grant kept its match string
`GSM:LG ULTRAWIDE:0x00013456` with only its timestamp advanced. So a
physical monitor's identity is stable across a reboot on this stack,
and a restore token is worth something to a backend exporting a real
screen -- which is the opposite of the headless virtual case, where
the identity changes and the grant is written back empty.

Two qualifications, neither of them small. The run was made on a
second machine rather than the dogfood host, and the keying is by
monitor identity, so what transfers is "a physical head's match
string is stable", not "this host's grant will survive"; confirming
it here is one reboot and one `console.sh replay`. And the same
evening showed the other way a grant dies: replaying a grant in a
session that asks for *less* than the grant holds makes the portal
re-serialise it narrower, permanently. A backend that sometimes runs
without pixels must not replay the grant that carries them.

What the grant holds is now legible, which is the reusable part. The
stored tuple is `(timestamp, device mask, clipboard, streams by match
string)`, and a replay restores exactly what it records and nothing
else. One grant carrying device mask 3, the clipboard and the
monitor's match string restored all three silently and re-serialised
intact, so **one consent can cover everything a Wayland backend
needs**.

**5. Does the Clipboard portal work? Outward yes, inward
unmeasured.** On the headless session `RequestClipboard` was refused
with `org.freedesktop.DBus.Error.Failed: Invalid state`, reproducibly
and against a freshly started frontend and backend. On the console
session at `seat0` the same binary reported the clipboard `enabled on
the session: true` and wrote 34 bytes, with the transfer requested 5
ms later. The refusal therefore belonged to the headless
arrangement, and none of the three guards read out of 1.20.3's source
is a standing obstacle.

**Inward is now measured, and it is a negative.** Three windows on
2026-12-29 -- 60 s, 90 s, 90 s -- with a person copying text in
another application throughout, recorded no owner change, no
advertised MIME types and no bytes read, the last of them on a
session whose grant carried the clipboard and whose outward half
worked in the same run. Why is not diagnosed. So the clipboard is
half a feature on this stack as measured: a backend can put text on
the desktop's clipboard and cannot yet read text off it, and that is
a limitation to name rather than a gap to leave open. The grant also
has to be made with the clipboard in it -- a token from a session
that never called `RequestClipboard` restores without it, and
`SetSelection` is then refused `AccessDenied: Clipboard not
enabled`.

**6. Does libei inject everything andris needs? Mostly, with one
real gap.** `wayland-spike input` resumed three libei devices through
a replayed token and had both a key and a pointer motion accepted.
The expectation about scancodes holds: `reis` 0.7.1 states the evdev
contract in so many words in its generated protocol bindings,
`src/eiproto_ei.rs` ("The key codes must match the defines in
linux/input-event-codes.h"), so no
`qnums.rs`-style table is needed. The gap is the lock keys. No
`ei_keyboard.modifiers` event arrived at all, even after Caps Lock
was injected, with the mask zero throughout -- which bears directly
on `InputSink::lock_state`. The keymap itself decodes correctly:
caps resolves to `Lock` through `<CAPS>` and num to `Mod2` through
`<NMLK>`, and scroll turns out to be bound to no modifier at all.

## How andris would depend on PipeWire

The spike takes the `pipewire` crate without arguing the case,
because a spike outside the workspace can. Andris cannot: the crate
is the only dependency in the spike that needs a C toolchain, and
what it needs, it needs at build time. `libspa-sys` and
`pipewire-sys` run `pkg-config` for `libpipewire-0.3` and
`libspa-0.2`, compile glue with `cc`, and generate bindings with
`bindgen`, which wants `libclang`. `ashpd` and `reis` bring none of
that -- both are pure Rust over `zbus`, so the portal and libei
halves of a Wayland backend cost andris nothing at build time. The
whole question is PipeWire.

There are three ways to answer it.

**Take the crate, behind the Wayland feature.** The build-time
dependency lands on anyone who builds with the feature enabled and
on nobody else, which is how `andris/Cargo.toml` already gates
`qemu`. The development image gains `libpipewire-0.3-dev`,
`libspa-0.2-dev` and `clang`; so does whatever CI builds the
feature. A default build is untouched, and a machine that runs the
binary needs only `libpipewire-0.3.so.0` at run time, as it would
with any of these options.

**Speak the wire protocol.** PipeWire's protocol is not its public
interface: the client library is, and the protocol is versioned
between a client and a server that are expected to ship together.
Writing it by hand buys independence from a build dependency and
pays for it with a protocol that upstream is free to change, which
is the wrong trade for a feature whose whole value is working
against the compositor the distribution shipped.

**Dlopen `libpipewire`, as `platform/pulse/ffi.rs` dlopens
`libpulse-simple.so.0`.** This is the option that looks most like
andris's existing habits, and having used the crate it is the one I
would not take. The pulse module is 459 lines for *five* functions,
and its tests hold those declarations against `libpulse-sys` so they
cannot drift unseen. The PipeWire surface a capture backend touches
is not five functions: it is the core and context, `pw_stream` with
its connect, dequeue, queue and listener calls, and then the part
that matters -- SPA pods, for format negotiation, buffer parameters
and reading damage and cursor metadata off a buffer.

Pods are the problem. They are built and parsed through macros and
inline functions in SPA's headers, not through exported symbols:
`spa_pod_builder_add_object` is a variadic macro, and the metadata
is read by walking structs. `dlopen` reaches none of it, so taking
this option means reimplementing the pod serialiser and parser in
Rust against a binary format defined by headers -- and doing it
without the one thing that makes the pulse bindings safe, a
`*-sys` crate to test against, unless the build-time dependency is
kept for the tests anyway, which concedes the point.

So: **take the crate behind the feature.** It is least bad because
the cost is confined to builds that ask for Wayland, is paid in a
container andris already builds in, and is three package names
rather than a hand-written implementation of someone else's
serialisation format. The spike is the evidence that it works: the
crate builds and runs against this host's PipeWire with no patching,
and the one thing that had to be got right -- refusing Mutter's
first buffer parameter -- was a matter of what the client asks for,
not of how it binds.

This is an assessment, not a decision.

<!-- Upstream source citations, each pinned to the commit of the
     release that was read: Mutter 48.7, PipeWire 1.4.2,
     xdg-desktop-portal-gnome 48.0 and xdg-desktop-portal 1.20.3. A
     pinned link addresses an immutable file, so it cannot drift onto
     unrelated code the way a bare line number does; re-pin the sha
     rather than the tag if a citation is ever moved to a new
     release. -->
[mutter-record-methods]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-session.c#L803-806
[mutter-damage-meta]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L849-850
[mutter-clip-union]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L1074-1079
[mutter-clip-cleared]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L916
[mutter-damage-negotiated]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L857-860
[mutter-damage-whole-frame]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L863-871
[mutter-damage-per-rect]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L900-912
[mutter-damage-overflow]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L887-899
[mutter-damage-warning]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L891-892
[mutter-damage-param-added]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L1666
[mutter-damage-param]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L1431-1448
[mutter-damage-slots]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L66
[mutter-cursor-only-gate]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L1151-1156
[mutter-corrupted-chunk]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L1196-1200
[mutter-buffer-params]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-stream-src.c#L1591-1619
[mutter-virtual-after-paint]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-virtual-stream-src.c#L155
[mutter-virtual-skipped-paint]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-virtual-stream-src.c#L175
[mutter-virtual-painted-param]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-virtual-stream-src.c#L143
[mutter-monitor-stage-painted]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-monitor-stream-src.c#L185
[mutter-monitor-before-painted]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-monitor-stream-src.c#L229
[mutter-monitor-idle]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-monitor-stream-src.c#L152
[mutter-monitor-cursor]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-monitor-stream-src.c#L313
[mutter-monitor-painted-param]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-monitor-stream-src.c#L158
[mutter-monitor-before-param]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-monitor-stream-src.c#L201
[mutter-monitor-dmabuf]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-monitor-stream-src.c#L175-186
[mutter-window-damaged]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-window-stream-src.c#L437
[mutter-window-cursor]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-window-stream-src.c#L462
[mutter-window-enable]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-window-stream-src.c#L549
[mutter-area-cursor]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-area-stream-src.c#L184
[mutter-area-idle]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-area-stream-src.c#L258
[mutter-area-clip-test]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-area-stream-src.c#L300-310
[mutter-virtual-create-src]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-virtual-stream.c#L158-165
[mutter-monitor-create-src]: https://gitlab.gnome.org/GNOME/mutter/-/blob/f4abb824fe7c5026a109f3c5432ae2434a994f19/src/backends/meta-screen-cast-monitor-stream.c#L153-160
[pw-damage-contract]: https://gitlab.freedesktop.org/pipewire/pipewire/-/blob/d20a1523b6770dfa93a270bdda5d7c800d7ec191/spa/include/spa/buffer/meta.h#L32
[pw-region-valid]: https://gitlab.freedesktop.org/pipewire/pipewire/-/blob/d20a1523b6770dfa93a270bdda5d7c800d7ec191/spa/include/spa/buffer/meta.h#L90-92
[pw-buffer-calloc]: https://gitlab.freedesktop.org/pipewire/pipewire/-/blob/d20a1523b6770dfa93a270bdda5d7c800d7ec191/spa/include/spa/buffer/alloc.h#L317
[xdpg-serialize-streams]: https://gitlab.gnome.org/GNOME/xdg-desktop-portal-gnome/-/blob/357847a5f876947c7931d7fa2c68ce8b8d0d48ae/src/screencast.c#L117-161
[xdpg-find-monitor]: https://gitlab.gnome.org/GNOME/xdg-desktop-portal-gnome/-/blob/357847a5f876947c7931d7fa2c68ce8b8d0d48ae/src/screencast.c#L419
[xdpg-restore-streams]: https://gitlab.gnome.org/GNOME/xdg-desktop-portal-gnome/-/blob/357847a5f876947c7931d7fa2c68ce8b8d0d48ae/src/screencast.c#L530-537
[xdpg-match-string]: https://gitlab.gnome.org/GNOME/xdg-desktop-portal-gnome/-/blob/357847a5f876947c7931d7fa2c68ce8b8d0d48ae/src/displaystatetracker.c#L317
[xdpg-impl-version]: https://gitlab.gnome.org/GNOME/xdg-desktop-portal-gnome/-/blob/357847a5f876947c7931d7fa2c68ce8b8d0d48ae/src/remotedesktop.c#L1188
[xdp-token-delete]: https://github.com/flatpak/xdg-desktop-portal/blob/23a76c392170dbbd26230f85ef56c3a57e52b857/src/xdp-session-persistence.c#L205-L211
[xdp-clipboard-guard]: https://github.com/flatpak/xdg-desktop-portal/blob/23a76c392170dbbd26230f85ef56c3a57e52b857/src/clipboard.c#L92-L97
[xdp-clipboard-exported]: https://github.com/flatpak/xdg-desktop-portal/blob/23a76c392170dbbd26230f85ef56c3a57e52b857/src/clipboard.c#L533-L563
[xdp-can-request-clipboard]: https://github.com/flatpak/xdg-desktop-portal/blob/23a76c392170dbbd26230f85ef56c3a57e52b857/src/remote-desktop.c#L148-L166
[xdp-can-select-devices]: https://github.com/flatpak/xdg-desktop-portal/blob/23a76c392170dbbd26230f85ef56c3a57e52b857/src/remote-desktop.c#L130-L146
[xdp-session-state-enum]: https://github.com/flatpak/xdg-desktop-portal/blob/23a76c392170dbbd26230f85ef56c3a57e52b857/src/remote-desktop.c#L65-L70
[xdp-state-started]: https://github.com/flatpak/xdg-desktop-portal/blob/23a76c392170dbbd26230f85ef56c3a57e52b857/src/remote-desktop.c#L696
[xdp-state-closed]: https://github.com/flatpak/xdg-desktop-portal/blob/23a76c392170dbbd26230f85ef56c3a57e52b857/src/remote-desktop.c#L1642
[xdp-proxy-built]: https://github.com/flatpak/xdg-desktop-portal/blob/23a76c392170dbbd26230f85ef56c3a57e52b857/src/remote-desktop.c#L1618
