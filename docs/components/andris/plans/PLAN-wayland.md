# Serve a GNOME Wayland desktop

## Prompt

Before responding to questions or discussion points in this
document, explore the andris repository and the ryll crates it
builds on. Read the relevant source and ground your answers in
what the code actually does today. Do not speculate about either
codebase when you could read it instead.

Where a question touches the Wayland stack -- the
`xdg-desktop-portal` RemoteDesktop, ScreenCast and Clipboard
interfaces, Mutter's own D-Bus screencast API, PipeWire's buffer
metadata, libei and EIS -- research it rather than recalling it,
and say which claims are read from documentation, which are read
off the binaries installed on the dogfood host, and which have
been seen working on a running system. Those three are not the
same, and this plan's whole product is the quality of its verdict.
A verdict built on a remembered API is worth nothing, and a
verdict built on a package version is worth little more.

Flag uncertainty explicitly rather than guessing. Where this file
already marks a claim as unverified, do not quietly promote it;
either verify it and say how, or leave the mark.

Andris is a SPICE *server*. Ryll (`shakenfist/ryll`) is the SPICE
client whose shared crates andris depends on, and kerbside
(`shakenfist/kerbside`) is the SPICE proxy between them. Key
references:

- `andris/src/platform/mod.rs`: the seven traits every backend
  implements, and the `Platform` struct that bundles them. This is
  the whole interface a Wayland backend has to satisfy.
- `andris/src/platform/qemu/`: the newest backend, and the proof
  that a partial one is useful -- it has no resize, clipboard or
  sound, and it is the closest precedent for this one, being also
  a backend that talks to a compositor over D-Bus and copies
  shared memory.
- `andris/src/platform/x11/`: what a complete backend costs, at
  6,527 lines.
- `andris/src/platform/damage.rs`: `DamageHub`, which a Wayland
  backend feeds and which it must not reimplement.
- `andris/src/platform/pulse/`: the audio backend, which is *not*
  X11-specific and which a Wayland session gets for free.

`ARCHITECTURE.md` carries the shape of the repository, `AGENTS.md`
the conventions, and
[`PLAN-x11-desktop.md`](/components/andris/plans/PLAN-x11-desktop/) the design
commitments -- one of which, that the desktop andris exports
already exists and andris merely attaches to it, this plan has to
re-examine rather than assume. Andris is built with `make`, which
runs cargo inside a Docker devcontainer; cargo is never run on
the host.

<!-- shared-block: plan-file-conventions v3 -->
Plan file conventions (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-file-conventions.md`):

- All planning documents live in `docs/plans/`.
- A phase is planned in detail either in a file of its own or as a
  prose section of the master plan. Both are allowed, and a
  repository that prefers sections says so once, in a paragraph
  above the table in `docs/plans/index.md`, rather than in every
  plan. A phase file is named for its master plan, sits in the same
  directory as it, and appends `-phase-NN-descriptive` before the
  `.md` extension.
- Either way the master plan tracks every phase, in order, in one
  table under its Execution section. `Merged` is last, and the push
  audit is the last row, for the reasons given in
  `plan-push-audit-phase`. The `Plan` column names the phase file,
  so it is present with phase files and absent with sections --
  there is no file to name:

  | Phase | Plan | Status | Merged |
  |-------|------|--------|--------|
  | 1. Schema migration | PLAN-thing-phase-01-schema.md | Not started | |
  | 2. Public API | PLAN-thing-phase-02-api.md | Not started | |
  | 3. Push audit | - | Not started | |

  Or, where the phases are sections and there is no file to name:

  | Phase | Status | Merged |
  |-------|--------|--------|
  | 1. Schema migration | Not started | |
  | 2. Public API | Not started | |
  | 3. Push audit | Not started | |

  A plan that tracks its phases in prose alone, with no table,
  records each landing as the `Merged:` line in that phase's own
  section, which is the form `plan-push-audit-phase` describes.
  Where `plan-phase-landing` says `Merged` cell, that line is the
  cell.

- One commit per logical change, and at minimum one commit per
  phase. Unrelated changes are not batched into a single commit.
  Each commit is self-contained: it builds, passes tests, and has
  a message explaining what changed and why.
<!-- shared-block-end -->

## Situation

Andris serves one kind of desktop: an X11 display, normally the
one `xorgxrdp` created for an xrdp session. Everything else about
it -- SPICE, the channels, the encoders, TLS, the agent, the
multi-client registry, the flow control -- is indifferent to where
the pixels came from. A Debian desktop that moves to Wayland is a
desktop andris can no longer serve, and that is the gap this plan
closes.

This plan takes over the Wayland half of
[`PLAN-cross-platform.md`](/components/andris/plans/PLAN-cross-platform/), whose phases 2
and 3 it supersedes. That plan keeps the portability groundwork
(its phase 1, which makes the X11 backend a cargo feature) and the
macOS and Windows verdicts; it records this plan as the source of
its Wayland verdict. The split is because the two have different
missions: that plan's deliverable is three verdicts, and this
one's, if the verdict goes the right way, is a backend -- which on
the evidence of [`PLAN-x11-desktop.md`](/components/andris/plans/PLAN-x11-desktop/) is
several phases of implementation, not one.

### What a backend has to supply

A backend supplies seven things
(`andris/src/platform/mod.rs:612-905`), and four of them may be
declined outright:

| Trait | What it must do | May be declined? |
|-------|-----------------|------------------|
| `DisplayGeometry` | The desktop's size | No |
| `ScreenSource` | Capture rectangles or all, and report damage | No |
| `InputSink` | Inject key and pointer events, read lock state | No |
| `CursorSource` | Yield the cursor shape as it changes | Yes -- the field is not `Option`, but the receiver is `watch::Receiver<Option<Arc<CursorShape>>>`, so a backend may report `None` forever |
| `DisplayControl` | Resize the desktop, or refuse | Yes -- `Resize::Refused` is a valid answer, and the qemu backend always gives it |
| `Clipboard` | The desktop's clipboard text | Yes -- `Option`, absent under `--no-clipboard` |
| `AudioSource` | 10 ms frames of 48 kHz stereo | Yes -- `Option`, absent under `--no-audio` |

So a first Wayland backend can be much smaller than the X11 one.
The qemu backend is 4,628 lines, excluding its tests, and
supplies five of the seven -- though one of the five,
`DisplayControl`, only ever refuses.

Three things come free, all checked rather than assumed:

- **Damage coalescing, resize decisions and the input queue
  bound.** `platform/damage.rs` (1,491 lines), `platform/resize.rs`
  and `platform/input.rs` sit beside the traits precisely so that
  no backend carries its own copy. A backend feeds `DamageHub` and
  is done.
- **Audio.** `platform/pulse/` speaks the PulseAudio protocol
  through `libpulse` loaded at run time, and `pipewire-pulse`
  serves that protocol. On the dogfood host `pipewire`,
  `pipewire-pulse` 1.4.2 and `wireplumber` 0.5.8 are all running
  right now, so a Wayland session's sound needs no new code at all.
- **The whole server.** Nothing in `andris/src/server/` changes.

### The dogfood host, surveyed 2026-12-13, re-read 2026-12-22

The Wayland question turns on what is installed and what session
exists, so this was re-surveyed rather than carried over from the
cross-platform plan's 2026-11-30 table. Package versions are from
`dpkg-query`; the interface and method names are read out of the
installed binaries with `strings`, which is why they are marked as
checked below.

| Component | Version | Note |
|-----------|---------|------|
| GNOME Shell | 48.7-0+deb13u2 | |
| `libmutter-16-0` | 48.7-0+deb13u1 | The library GNOME Shell links |
| `mutter` | **not installed** | The standalone binary. 48.7-0+deb13u1 is in `trixie/main`, so it is one `apt install` away |
| `xdg-desktop-portal` | 1.20.3+ds-1 | Running |
| `xdg-desktop-portal-gnome` | 48.0-2 | Installed and registered, but **not running** |
| `xdg-desktop-portal-gtk` | 1.15.3-1 | |
| `xdg-desktop-portal-wlr` | not installed | And irrelevant: it implements no RemoteDesktop interface |
| `libei1` / `libeis1` | 1.3.901-1 | |
| `gnome-remote-desktop` | 48.1-4 | `grdctl` present; its three user units all `disabled` |
| `pipewire` / `pipewire-pulse` | 1.4.2-1 | Both `active` |
| `wireplumber` | 0.5.8-2 | `active`; it does not share PipeWire's version |
| `libpulse0` | 17.0 | |

No compositor but GNOME is installed: `kwin_wayland`, `sway`,
`weston`, `labwc` and `wayfire` are all absent. The display
manager offers `gnome-wayland`, `gnome-classic-wayland` and
`xfce-wayland` sessions.

Four findings from that survey matter more than any version
number.

**First, the input and clipboard paths are both present, and the
clipboard one is a correction to what we believed.** Reading
`/usr/libexec/xdg-desktop-portal` shows it carries
`org.freedesktop.portal.Clipboard` alongside `RemoteDesktop` and
`ScreenCast`, with `RequestClipboard`, `SetSelection`,
`SelectionRead`, `SelectionTransfer`, `SelectionOwnerChanged` and
`clipboard_enabled`; and reading
`/usr/libexec/xdg-desktop-portal-gnome` shows it implements
`org.freedesktop.impl.portal.Clipboard`, with `RequestClipboard`,
`SelectionWrite` and `SelectionWriteDone`. The cross-platform plan
said clipboard access on GNOME had no agreed protocol and that the
answer was `wlr-data-control`, which GNOME does not have. That was
true of the protocol route and wrong about the portal route: there
is a portal interface, it is designed to be composed onto an
existing RemoteDesktop session, and the GNOME backend on this host
implements it.

It is also, as documented, a good fit for andris's existing seam.
`Clipboard` in `platform/mod.rs:766` is already a lease --
`follow` and `unfollow`, paired as a `ClipboardLease` the
session's agent holds, so the desktop's clipboard is read only
while a client is asking for it. The portal's
`SelectionOwnerChanged` plus an on-demand `SelectionRead` is that
shape rather than a polling shape, which is more than can be said
for the X11 backend's 1,518-line implementation.

**Second, persistence is spec'd and implemented, and there is a
trap in how it is asked for.** Both binaries carry
`persist_mode`; `restore_token` is in the frontend only, which is
where the token handling appears to live -- the frontend also
carries `Replacing 'restore_token' with portal-specific data`.
The documented semantics are `persist_mode`
0, 1 or 2 -- never, while the application runs, until explicitly
revoked -- with a token returned from `Start` and nominally
single-use, so a caller stores the new token each time. The trap:
for a *remote-desktop* session these options go on
`RemoteDesktop.SelectDevices`, and asking on
`ScreenCast.SelectSources` is refused -- the string
`Remote desktop sessions cannot persist` sits in
`/usr/libexec/xdg-desktop-portal` beside
`Can only select sources before starting` and the
`SCREEN_CAST_SESSION_STATE_SELECTING_SOURCES` assertion, which is
the `SelectSources` path. A ScreenCast-only session does persist
through `SelectSources`, and `ashpd` offers `set_persist_mode`
and `set_restore_token` on both interfaces, so the distinction is
the session's kind rather than the interface's capability. What a
*combined* session's restore actually replays -- one token or two
-- is unverified. GNOME's backend has supported
this since `xdg-desktop-portal-gnome` MR !88, merged 2023-08-04,
so 48.0 has it comfortably. Whether a token survives a systemd
user unit restart and a reboot on *this* version was the question
that decides whether Wayland is a dogfood path or a demo. It is
now answered on both halves and in the affirmative for a physical
head -- a 62 ms silent replay after a reboot, with the stored
grant keeping its monitor match string -- which is recorded in
[`docs/wayland.md`](/components/andris/wayland/) rather than here. What that
answer cost is a constraint of its own: the grant records exactly
what the session asked for, and replaying it from a session that
asks for less narrows it permanently.

**Third, and this is the plan's central risk: Mutter may not
report real damage.** The damage metadata andris needs is
PipeWire's `SPA_META_VideoDamage`, which the portal
documentation lists as *optional*. Mutter issue #4380, whose
canonical URL is the work-items form
`https://gitlab.gnome.org/GNOME/mutter/-/work_items/4380`,
reports that the damage reported through it is always the entire
screen for a physical monitor -- visible even with a blinking
terminal cursor -- while applications themselves report damage
correctly; that KDE appears not to have the problem; and,
curiously, that it does work when using virtual monitors. The
versions in the report are Fedora 42, gnome-shell 48.2 and
mutter 48.4. No fix appeared, and Debian trixie ships 48.7 with
no sign of having picked one up.

**That claim is still not read at source.** `gitlab.gnome.org`
answers an automated fetch with HTTP 406 on both the HTML page
and the API, so the account above was recovered from search
results on 2026-12-22 and is marked as such. It is recorded here
because of its consequence, not its provenance, and verifying it
by capturing is phase 1's first job.

**A second source gives the asymmetry a mechanism**, which is
better evidence than the issue itself: a FreeRDP-adjacent
DeskQuest pull request reports that in Mutter's GNOME 48 source
the virtual source passes `redraw_clip` through to recording
while the physical-monitor source supplies `NULL` -- precisely
full-frame damage. That is a claim about code in a package whose
source this host can fetch, so phase 1 checks it at source before
measuring anything.

**And there is a worse failure mode than coarseness.** FreeRDP
pull request #14094 reports that `SPA_META_VideoDamage`
sometimes *omits* changed areas, with no later buffer reporting
them, and works around it by comparing buffers in 64x64 tiles;
the KDE dropped-frame bug carried under *Future work* is the same
shape. This matters more than whole-screen damage does.
Whole-screen damage is a cost problem, because the shadow
comparison still finds the changed tiles. Damage that omits a
region is a correctness problem: andris would never look there,
and the client would hold stale pixels until the scrub came past.
So phase 1 measures soundness -- changed tiles falling outside
every reported rectangle -- and not only coarseness.

The consequence is large. Andris's whole display path is
damage-driven: "Damage says where to look, and comparing with what
the client was last sent says what to send"
(`ARCHITECTURE.md`). Whole-screen damage does not break andris --
the update encoder's shadow comparison would still find the
changed tiles, and the scrub already re-reads the desktop a slice
at a time for exactly this reason -- but it converts every frame
into a full-desktop capture and a full-desktop tile compare. That
is the cost the X11 backend's XDamage subscription exists to
avoid, and it lands squarely on the work the flow-control and
multi-client plans are currently doing to reduce per-frame cost.
A Wayland backend that reports whole-screen damage is usable and
expensive; one that reports real damage is a peer of the X11
backend.

**Fourth, there is still no Wayland session for andris to attach
to, and the session-source choice is coupled to the damage
question.** `XDG_SESSION_TYPE` is unset, `WAYLAND_DISPLAY` is
unset, `DISPLAY` is `:20.0`, and `xdg-desktop-portal-gnome` is
installed but not running -- because nothing is running a GNOME
Wayland session for it to serve. The dogfood desktop is created by
xrdp, and `xorgxrdp` is an Xorg driver with no Wayland equivalent.

The X11 desktop plan's central commitment -- that the desktop
exists already and andris merely attaches to it -- has no subject
on Wayland until something creates a session. Three candidates,
and the survey changes what we know about all three:

| Candidate | State on the host | Note |
|---|---|---|
| A console GNOME Wayland session | Offered by the display manager; requires a real login at the seat | Closest to "attach, do not own". Uses a *physical* monitor, which is where #4380 says damage fails |
| `gnome-remote-desktop` headless | Installed; `gnome-remote-desktop-headless.service` exists as a user unit and is `disabled` | **Not a session source at all**, which phase 1 established: its daemon is itself a client of Mutter's private `org.gnome.Mutter.ScreenCast`, so it consumes a session rather than creating one (`docs/wayland.md:218`). Phase 1 used it only as an RDP *viewer*, to put a screen in front of the consent dialog |
| A headless GNOME Shell | **Needs no package.** `gnome-shell --wayland --headless --no-x11 --virtual-monitor WxH` is served by the installed `gnome-shell`, so the `mutter` binary is not required | A virtual monitor, and the only candidate phase 1 measured. Makes andris responsible for creating a desktop, which is a different product |

The `xdg-desktop-portal-gnome` binary carries `RecordMonitor`,
`RecordVirtual` and `RecordWindow`, so Mutter distinguishes a
virtual monitor stream from a physical one at the API level, and
phase 1 measured that distinction rather than inferring it: on one
headless session the virtual source averaged 0.72 of the screen
where the monitor source reported a flat 1.0000
(`docs/wayland.md:416`). What phase 1 did *not* measure is the
physical monitor, which is the case #4380 is about, so the table
above still has one untested row and it is the row the product
question turns on. Phase 2 opens gate 1 to fill it.

But that answer costs something, and the cost should be stated
before the spike rather than discovered after it. A headless
virtual-monitor session is not the desktop Mikal is logged into.
It is a second, parallel desktop with its own applications and its
own state. Serving it is useful -- it is what a VDI deployment
wants -- but it is not "share the session I am already using",
which is what andris does on X11 today and what the dogfood use
depends on. If damage only works on virtual monitors, then the
honest reading is that Wayland support arrives as a *different
product* from X11 support, and that is a conclusion for Mikal,
not for a phase.

### What this is not

Not in scope, with reasons:

- **Compositors other than GNOME.** The fleet runs GNOME and
  nothing else, and `xdg-desktop-portal-wlr` implements no
  RemoteDesktop interface, so sway, river and Wayfire have no
  portal input path at all. A backend that works on GNOME and says
  so is worth more than one that half-works on four compositors.
  KDE is the obvious second and is carried in *Future work*; the
  KDE portal has its own bugs here, including one where dropped
  frames break damage tracking.
- **Wayland without a portal.** Talking `wlr-screencopy`,
  `virtual-keyboard-v1` and `virtual-pointer-v1` directly, or
  injecting through `uinput`, is how a wlroots backend would have
  to work. It is not how a GNOME one works, and mixing the two
  routes in one backend is how a backend ends up serving neither
  properly.
- **XWayland.** An XWayland display holds the X clients of a
  Wayland session, not the desktop, so the existing X11 backend
  attached to it would capture a subset of the screen. This is
  worth saying because it is the first thing anyone tries.

## Mission and problem statement

Decide, from a running program rather than from documentation,
whether andris can serve a GNOME Wayland desktop well enough to be
worth shipping; and if it can, serve it.

The problem is not the Rust. The seam is built, a partial backend
is legitimate, and the qemu backend is a working precedent for a
backend that talks to a compositor over D-Bus and copies its
shared memory. The problem is three risks that the code cannot
answer:

1. **Damage.** If Mutter reports whole-screen damage, andris's
   central design commitment degrades to a full-screen compare on
   every frame. Whether that is acceptable is a measurement, not
   an opinion, and the measurement has to be taken against the
   session source that will actually be used.
2. **Durability.** A portal consent dialog that must be clicked
   after every restart would make Wayland a demo rather than a
   dogfood path. A service that comes up with the host cannot
   depend on a human being present.
3. **What desktop it even is.** If the only configuration where
   damage works is a virtual monitor, then andris on Wayland
   serves a headless desktop rather than sharing the operator's
   own -- a different product with a different justification.

So the deliverable of the first two phases is a verdict, backed by
a program that captured real pixels from a real GNOME session, and
a recommendation on the session source. Implementation is gated on
that verdict rather than assumed by it. If the verdict is no, this
plan's product is a written refusal in `docs/`, with its reasons,
the versions it was tested against, the date, and the condition
that would reverse it -- and that is a complete outcome, not a
failure.

## Open questions

1. **Does Mutter 48.7 report real damage through
   `SPA_META_VideoDamage`, and does it differ between a physical
   monitor and a virtual one?** The plan's central risk, and
   phase 1's first job. Issue #4380 says whole-screen for
   physical and working for virtual, on 48.4; that is unverified
   here, and the host runs 48.7. Verify by capturing, not by
   reading the issue.
2. **If damage is whole-screen, is andris still worth running?**
   Needs a number, not a judgement: the per-frame cost of a
   full-desktop capture plus tile compare at the dogfood
   resolution, against the same figure for the X11 backend. The
   instrument for this is being built by
   [`PLAN-multi-client.md`](/components/andris/plans/PLAN-multi-client/) phase 4, which
   found andris cannot currently measure its own CPU at all. This
   plan should use that instrument rather than build a second one.
3. **Where does the Wayland session come from?** The candidates were
   a console GNOME session, `gnome-remote-desktop` headless, and
   `mutter --headless --virtual-monitor`. `gnome-remote-desktop` is
   out: its daemon is a client of Mutter's private
   `org.gnome.Mutter.ScreenCast`, not a session source (see
   [`docs/wayland.md`](/components/andris/wayland/)). What was measured is a
   headless virtual-monitor session, and the console case is
   untested. The choice decides whether andris is still "attaching
   to a desktop that exists" or has become responsible for creating
   one; phase 2 is where Mikal decides. The complication
   found on 2026-12-22 -- the only `seat0` session being the
   lightdm greeter, and Mikal reaching this host over XRDP and
   Kasm -- is a cost rather than a barrier: checked on 2026-12-23,
   `lightdm` offers `gnome-wayland.desktop` and `card0-HDMI-A-1`
   is connected with a 256-byte EDID advertising 3440x1440, so a
   console Wayland login is arrangeable by being at the machine.
   Phase 2 opens that gate rather than deciding without it.
4. **Does a restore token survive a user-unit restart and a
   reboot, on this version? Answered.** `persist_mode = 2` on
   `RemoteDesktop.SelectDevices`, the token stored and replayed:
   restarts of the capturing process and of the compositor on
   2026-12-23, and a reboot on 2026-12-29 against a physical head,
   which replayed in 62 ms with its screen cast intact. The
   answers, the anatomy of a stored grant and the two ways a grant
   is lost are in [`docs/wayland.md`](/components/andris/wayland/). Still open:
   the same reboot against the dogfood host's own head, since the
   grant is keyed by monitor identity.
5. **Does the Clipboard portal actually work on
   `xdg-desktop-portal-gnome` 48.0?** The interface is in the
   binary; that is not the same as it working. The documented flow
   is `RequestClipboard` before `Start`, then `SetSelection` and
   `SelectionRead` with `SelectionTransfer` answered by
   `SelectionWrite`. Note that a KDE bug reports only
   `text/plain` requests arriving whatever MIME types were
   advertised; andris only wants UTF-8 text, so that particular
   bug may not matter to us.
6. **Does libei 1.3.901 inject everything andris needs?** The
   inputs channel decodes set-1 scancodes to evdev codes and
   crosses the seam as evdev (`ARCHITECTURE.md`), which is what
   libei wants, so no `qnums.rs`-style translation table should be
   needed -- that is the expectation to check. Lock keys are the
   part to probe hardest: `InputSink::lock_state` must *read* the
   desktop's caps, num and scroll state, and it is not obvious
   that libei offers a read path at all. If it does not, the lock
   key contract needs an answer before phase 4.
7. **Which crates, and does andris's dependency discipline
   survive them?** `ashpd` for the portal over D-Bus, `reis` for
   libei in pure Rust, and something for PipeWire. Andris
   justifies every dependency by line in `Cargo.toml` and loads
   `libpulse` at run time rather than linking it, so a pure-Rust
   libei is a good fit and a PipeWire binding that needs
   `libpipewire` at build time is a worse one. `zbus` is already
   in the tree behind the `qemu` feature.
8. **Can the e2e lane run this in CI?** `scripts/e2e.sh` drives
   ryll against andris on Xvfb in the devcontainer. A Wayland
   equivalent needs a compositor in a container, which is a real
   question and not a small one. A backend with no CI lane is a
   backend that rots.

## Execution

Phases land in andris. Phase plans are written with `/next-phase`
as each phase comes up. Phases 1 and 2 are feasibility work whose
output is a verdict and a document; phases 3 to 6 are gated on
that verdict and are **not plannable until it exists** -- their
rows below are a sketch of the expected shape, not a commitment,
and the phase that follows the verdict may renumber them.

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. Spike: pixels, damage, input, consent | [PLAN-wayland-phase-01-spike.md](/components/andris/plans/PLAN-wayland-phase-01-spike/) | Complete | 9093e4c |
| 2. The session source, and the verdict | [PLAN-wayland-phase-02-verdict.md](/components/andris/plans/PLAN-wayland-phase-02-verdict/) | In progress | |
| 3. Capture and damage | PLAN-wayland-phase-03-capture.md | Not started | |
| 4. Input through libei | PLAN-wayland-phase-04-input.md | Not started | |
| 5. The declinable three: cursor, clipboard, resize | PLAN-wayland-phase-05-extras.md | Not started | |
| 6. Packaging, CI and the dogfood week | PLAN-wayland-phase-06-ship.md | Not started | |
| 7. Push audit | PLAN-wayland-phase-07-push-audit.md | Not started | |

### Phase 1: Spike: pixels, damage, input, consent

A spike, not a backend. Its code is allowed to be throwaway and is
not required to merge; what merges is the finding. It should be
planned at high effort, because it carries the two questions that
can quietly be answered wrong.

Open the RemoteDesktop and ScreenCast portals against a GNOME 48.7
session, take a PipeWire stream, and answer, with a running
program and against each of the three session sources in open
question 3.

**What phase 1 actually did**, recorded here because the list below
is what it set out to do: it ran against one source, a headless
`gnome-shell` virtual monitor of its own making. It eliminated
`gnome-remote-desktop` by reading it rather than by measuring it,
and never opened gate 1, so the physical monitor is untested. The
answers are [`docs/wayland.md`](/components/andris/wayland/) and the gaps are
phase 2's inputs. The questions as set:

- **Does `SPA_META_VideoDamage` arrive, are the regions real,
  and are they sound?** The test that matters is not "is the
  metadata present" but "does a single-window change report that
  window's area" -- and then "did it report *every* area that
  changed". Move one window on an otherwise still desktop and
  report three numbers: on how many buffers the metadata arrived,
  the ratio of reported damage area to screen area, and the count
  of changed tiles lying outside every reported rectangle. The
  third is the one that decides whether a backend may trust
  damage at all; the second is #4380. Do this on a physical
  monitor *and* on a virtual one, because #4380 claims they
  differ, and record the version it was run against. If the
  regions are whole-screen, measure what a full compare costs
  rather than stopping.
- **Does a restore token survive?** `persist_mode = 2` on
  `RemoteDesktop.SelectDevices` -- not on
  `ScreenCast.SelectSources`, which refuses it for a
  remote-desktop session. Store the token, restart the capturing
  process, then restart the host, and report whether a dialog
  appeared. Ask this of whichever source phase 2 is likely to
  recommend, and ideally of all three, because a token that
  survives in one may not in another.
- **Does libei injection land?** Keys and pointer events into the
  session, through the portal's `ConnectToEIS`. Report
  specifically whether the lock-key state can be *read* back, per
  open question 6.
- **Does the Clipboard portal work?** `RequestClipboard` before
  `Start`, then a round trip of UTF-8 text in both directions.
- **Does the cursor metadata carry a usable bitmap and hotspot?**
  If not, `CursorSource` returns `None` for ever and clients stay
  in server mouse mode, which `server/inputs.rs` already
  supports -- so this is a scope question, not a blocker.

Output: a document in `docs/`, and for each question an answer
that names what was run, on what version, on what date.

### Phase 2: The session source, and the verdict

The decision phase, and the one that needs Mikal. It was written
as a phase that only weighs phase 1's findings; phase 1 left the
physical-monitor case unmeasured, so phase 2 measures it first and
then decides. It takes phase 1's findings plus its own measurement
and produces three things:

1. A recommendation on the session source, with the product
   consequence stated plainly: whether andris on Wayland shares
   the operator's desktop or serves a parallel headless one.
2. The verdict -- ship, decline, or ship with a named limitation
   -- which is also the Wayland verdict that
   [`PLAN-cross-platform.md`](/components/andris/plans/PLAN-cross-platform/) needs for
   its own success criteria.
3. If the verdict is to decline, the written refusal in `docs/`
   with the condition that would reverse it, and this plan reaches
   `Complete` after the push audit rather than `Abandoned`: the
   verdict was the deliverable.

No *backend* code, and nothing under `andris/`. The phase does
run the spike again, against a session source phase 1 never
reached, which may need changes to `scripts/wayland-spike/`;
those are the spike's, not andris's. Phases 3 onwards are planned
only if this phase says to.

### Phase 3: Capture and damage

`DisplayGeometry` and `ScreenSource`: open the portal session,
take the PipeWire stream, copy each buffer into a framebuffer of
the backend's own, and feed `DamageHub`. Expected to mirror
`platform/qemu/` closely -- `framebuffer.rs` and `listener.rs` are
the precedent, including the watchdog pattern for a compositor
that queues faster than andris drains.

The pixel format negotiation is the detail to get right: andris
requires BGRX, and refuses an X server it cannot read as BGRX
(`platform/x11/checks.rs`). PipeWire negotiates, so the backend
must insist rather than assume.

### Phase 4: Input through libei

`InputSink`: evdev codes across the seam, `ConnectToEIS` from the
portal session, `reis` or equivalent on the Rust side. The input
queue bound comes from `platform/input.rs` and must not be
reimplemented, including the room kept for releases so a key
cannot stay held.

Lock-key reading is the open risk, per open question 6. If libei
offers no read path, this phase decides and documents what
`lock_state` returns instead.

### Phase 5: The declinable three: cursor, clipboard, resize

Whichever of `CursorSource`, `Clipboard` and `DisplayControl`
phase 1 found to be available, in that order of expected ease.
Declining one is a legitimate outcome and is recorded in
`docs/running.md` beside the qemu backend's own declinations.

Resize is the interesting one: Mutter's `DisplayConfig` D-Bus API
can change a monitor configuration, and a virtual monitor is more
tractable than a physical one, so this may be the first backend
where client-driven resize works -- unlike xorgxrdp, which refuses
it. It is also the least important, and it is explicitly allowed
to end as `Resize::Refused`.

### Phase 6: Packaging, CI and the dogfood week

The cargo feature (mirroring whatever
[`PLAN-cross-platform.md`](/components/andris/plans/PLAN-cross-platform/) phase 1
establishes), the wheel, `docs/running.md`, `ARCHITECTURE.md`'s
component table, and an e2e lane -- which per open question 8 may
be the hardest part of this phase rather than an afterthought.

As of 2026-12-22 there is nothing to mirror: that phase was
planned but its code never landed, PR #173 having merged only its
four planning commits, so `platform/mod.rs:67` still has
`pub mod x11;` unconditionally and `qemu` is the crate's only
feature. Either this phase waits for it or it builds the seam
itself, and whoever plans it decides which.

Then the dogfood week: a ryll client holding the Wayland desktop
through kerbside, used by the operator for a week, which is the
success criterion that cannot be faked.

### Phase 7: Push audit

`PUSH-AUDIT.md` over what every phase landed, taken together and
read from the recorded landings, per the `plan-push-audit-phase`
block in `PLAN-TEMPLATE.md`. Each phase records its merge commit
in the `Merged` column above as it lands.

<!-- shared-block: plan-push-audit-phase v6 -->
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
- That phase audits what every phase of the plan landed, taken
  together, not the last phase alone. Read it from the recorded
  landings, either in one pass per landing with the findings pooled,
  or as the union of the landings' diffs. Never read it as one span
  from the first landing to the last, which also holds unrelated
  work. Auditing one phase at a time without pooling would miss what
  the phases did to each other -- the duplicated helper that only
  exists once phases three and six have both landed, the doc page
  that phase two made wrong and phase five never revisited.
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

!!! note "In this project"

    The Execution phases are the phase table above, and `Merged` is
    its last column, after `Status`. A phase normally lands as its
    own pull request, so the cell holds one merge commit. A phase
    that lands directly on `develop` records every commit of the
    phase, and a phase that lands in ryll records
    `ryll <sha> (#pr)`. See *Two ways this runbook is invoked* in
    `PUSH-AUDIT.md` for what the push-audit phase then does with
    those commits.

    A spike phase whose code does not merge records what did merge
    -- its finding document -- and says that the spike itself was
    not landed, so the audit does not go looking for code that was
    never there.

<!-- shared-block: plan-phase-landing v2 -->
Phase landing (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-phase-landing.md`):

A plan's status and a repository's review state both live in files
that every branch would otherwise rewrite. Left alone, that turns
each of them into a merge-conflict hot spot, and it spends a pull
request and a full CI run on a change that is entirely prose.
Three rules keep them out of the way.

- **A phase is closed out in the first commit of the next phase,
  not in a pull request of its own.** By the time the next phase
  branches, the previous one has merged, so its merge commit is
  known and its `Merged` cell can record the thing the push-audit
  phase actually needs. This is the only ordering that works: a
  phase cannot record its own merge commit, and a separate
  close-out pull request buys that record at the price of a round
  trip. The close-out sets the finished phase's `Status` and
  `Merged` cells and the plan's row in `docs/plans/index.md`, and
  it is committed before the next phase's own work, so that the
  branch never claims the plan is further along than the default
  branch is.

- **The last phase closes itself out.** The push-audit phase is
  the last row of every plan, so no next phase will carry its
  close-out. Where the audit raises findings, the plan is not
  complete until they are resolved or declined. The test for who
  carries the cell is whether a pull request lands *after* the
  audit phase's own: that one is the carrier, and it can record
  the audit phase's merge commit, which by then is known.

  Two orderings leave no carrier, and neither is worth a
  follow-up pull request opened for the sake of one cell. Where
  the audit finds nothing, nothing follows the audit phase. Where
  the audit raised findings but their pull requests landed while
  the audit phase was still in review, nothing follows it either
  -- and that is the common ordering rather than the exception,
  because an audit phase that runs more than one review round is
  most of them, and a finding is usually fixed as soon as it is
  found. In both the phase sets its own `Status`, and the plan's
  index row, to `Complete` in its own pull request and records no
  `Merged` cell; where the findings landed first it names their
  pull requests in the row instead, so what the audit produced is
  still reachable from the table. The push-audit row is the only
  row permitted to omit the cell. The column exists so that the
  push-audit phase can reconstruct what to audit; the audit phase
  is last, so nothing ever reads its own row.

- **`REVIEWS.md` is not pruned or regenerated in a pull request
  that changes code or documentation.** Editing a reviewed file
  stales its mark, and adding or removing an in-scope file moves
  the header count, but neither is the landing pull request's
  business. `prune` regenerates the file whether or not it dropped
  anything, so the `prune-reviews` workflow heals both on the next
  push to the default branch. Pruning from a branch is also wrong
  more often than it is right, though not for the reason it first
  appears: `prune` compares each stamp against `HEAD`, which on a
  branch is the branch tip, so it drops the marks for the files the
  pull request itself touched while keeping marks the default
  branch has already pruned. Committing that state merges a review
  file computed from a stale tree, and can resurrect marks
  `prune-reviews` has already removed. Accumulated staleness is
  reported by the `review-coverage` audit, which recomputes
  coverage against `HEAD` and raises an issue once the backlog is
  worth a review session.

  **A review session is the exception**, and it is not optional
  tidiness: `stamp` regenerates `REVIEWS.md` as well as writing the
  marks, and the rows, the sidecars and the marks are committed
  together (see `docs/code-review-tracking.md`). Where a repository
  requires a pull request to reach its default branch, that is how
  a review session lands, so "not in a pull request" is about the
  kind of change, not the mechanism.

These rules assume phases land one after another. Where two phase
branches are open at once, each closes out only the phase it
directly follows.
<!-- shared-block-end -->

<!-- shared-block: plan-status-vocabulary v1 -->
Plan status vocabulary (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-status-vocabulary.md`):

A status cell -- in the master plan's own Execution phase table, and
in the row `docs/plans/index.md` carries for the plan -- holds
exactly one of these terms and nothing else:

- `Proposed` -- written down as a concept, not yet scheduled.
- `Not started` -- scheduled, but no work has begun.
- `In progress` -- work has begun and has not finished.
- `Blocked` -- cannot proceed until something outside the plan
  changes. Say what, in the plan.
- `Complete` -- the work is done.
- `Abandoned` -- deliberately dropped without being done.
- `Superseded` -- replaced by another plan, which the plan names.

The term is the whole cell. No dates, no phase arithmetic, no
parenthetical qualifiers, no summary of what happened: a status is
read to decide whether a plan still wants attention, and prose in
that column has repeatedly grown until it could no longer be read
either by a person scanning the table or by tooling. Detail belongs
in the plan file, and a one-line summary belongs in the index's own
Intent column.

Matching is case-insensitive, so `In Progress` is accepted, but the
spelling above is the one to write.
<!-- shared-block-end -->

## Agent guidance

### Execution model

<!-- shared-block: subagent-execution-model v1 -->
Sub-agent execution model (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-execution-model.md`):

All implementation work is done by sub-agents, never in the
management session. The management session is reserved for
planning, review, and decision-making. This keeps the management
context lean and avoids drowning it in implementation diffs.

The workflow is:

1. **Plan** at high effort in the management session.
2. **Spawn a sub-agent** for each implementation step with the
   brief from the plan, at the recommended effort level and model.
3. **Review** the sub-agent's output in the management session.
   Check the actual files -- the sub-agent's summary describes
   what it intended, not necessarily what it did.
4. **Fix or retry** if the output is wrong. Diagnose whether the
   brief was insufficient (improve it) or the model was too light
   (upgrade it), then re-run.
5. **Commit** once the management session is satisfied.

This applies to all steps, including high-effort ones. If a
sub-agent cannot succeed even with a detailed brief and the right
model, that is a signal the brief needs improving, not that the
management session should do the implementation itself.

Use `isolation: "worktree"` for sub-agents when the change is
risky or experimental; the worktree is discarded if the output is
unsatisfactory. For safe, well-understood changes, sub-agents can
work directly in the main tree.
<!-- shared-block-end -->

The feasibility phases are an exception worth stating, and it is
the same exception the cross-platform plan makes: a spike that is
not going to merge still gets reviewed, because its *finding* is
the artefact and a finding nobody checked is worse than no
finding. The management session reads the spike's output against
the questions the phase asked, and in particular against the
provenance rule in the Prompt -- a finding that says "the
documentation says" where the phase asked "what happened when you
ran it" has not answered the question.

One more thing specific to this plan: several of its questions can
only be answered by doing something to the operator's own desktop
session -- starting a GNOME Wayland session, enabling a
`gnome-remote-desktop` user unit, installing the `mutter` package,
rebooting the host to test a restore token. None of that is a
sub-agent's to do unasked. Each is a gate in the *Back brief*.

### Planning effort

<!-- shared-block: plan-planning-effort v1 -->
Planning effort (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-planning-effort.md`):

The master plan itself is always created at **high effort** -- it
requires broad codebase understanding, cross-referencing several
source files, and judgment calls about scope and sequencing.

Each phase plan states the recommended effort level for planning
that phase. Phases that turn on design decisions, cross-component
coordination, protocol changes, or subtle correctness questions
should be planned at high effort. Phases that are mechanical, or
that follow a pattern already established elsewhere in the
codebase, can be planned at medium effort.
<!-- shared-block-end -->

!!! note "In this project"

    Phases that turn on SPICE protocol semantics, concurrency, flow
    control or encoding heuristics, or that change ryll's shared
    crates, should be planned at high effort. Phases that follow an
    established pattern -- packaging, CI, a further implementation
    of an existing platform trait -- can be planned at medium
    effort.

For this plan: phase 1 at high effort, because it carries the
damage and restore-token questions, which are the ones that can
quietly be answered wrong. Phase 2 at high effort, being the
verdict. Phases 3 and 4 at high effort when their shape is known.
Phases 5 and 6 can be planned at medium effort, being further
implementations of existing traits and the packaging pattern the
repository already has.

### Step-level guidance

<!-- shared-block: subagent-step-guidance v2 -->
Sub-agent step guidance (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/subagent-step-guidance.md`):

Each phase plan includes a table like this:

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | medium | sonnet | none | One-sentence summary of what to do and which files to touch |
| 1b | high | opus | worktree | Why this needs high effort: requires understanding X to do Y |

**Effort levels**, from cheapest to most thorough:

- **low** -- Purely mechanical changes: rename, reformat, add a
  log line, regenerate generated code. The brief is a complete
  instruction.
- **medium** -- The plan provides enough context to follow a clear
  brief. The sub-agent may read a few files, but the approach is
  already decided.
- **high** -- Requires reading several files, making judgment
  calls, or understanding non-obvious invariants. The sub-agent
  needs to think about edge cases.
- **xhigh** -- The setting for hard coding and agentic steps:
  long-horizon changes, or steps where the sub-agent must both
  research and implement.
- **max** -- Correctness matters more than cost. Expect
  diminishing returns and occasional overthinking; reserve it for
  steps where a wrong answer would be expensive to detect.

**Brief for sub-agent:** this is the key field. Write it as if
briefing a colleague who has never seen the codebase. Include what
to change, which files to touch, what patterns to follow, and any
non-obvious constraints.

A good brief front-loads the research the planner already did, so
the implementing agent does not repeat it. Instead of "add storage
functions for the new object", name the functions to add, the file
they belong in, the existing equivalent to mirror (with line
numbers), and any registration the change also needs.

A brief written to prevent a failure can reintroduce it. Before
writing a verification step, name each file it tests and say why
that file is quiet when the work did nothing. A file whose bytes
the run itself changes, because it carries a timestamp or the very
data the run bumps, can never report "nothing moved" as a whole
file, so it belongs in a did-anything-change test only if the
brief says which part of it is excluded.

The better the brief, the lower the effort level needed and the
lighter the model that can succeed.
<!-- shared-block-end -->

!!! note "In this project"

    A worked brief for this codebase: instead of "handle keyboard
    input", write "in andris's inputs channel handler, read
    `KEY_DOWN` and `KEY_UP` with the readers in ryll's
    `shakenfist-spice-protocol`, map the PC scancode to an X
    keycode, and inject it through the XTEST extension using
    `x11rb`. For how a server treats key repeat and modifier
    state, read `server/inputs-channel.cpp` in
    `/srv/src-reference/spice/spice/` -- for behaviour only; do
    not translate its code."

A brief in this plan has one extra obligation: it says which of
its claims the sub-agent should treat as checked and which as
unverified. The dogfood survey in *Situation* is checked -- it was
read off the installed binaries -- and the damage claim from
Mutter issue #4380 is not. A brief that passes an unverified claim
along as fact is how a spike comes back confirming what the
planner already believed.

### Model choice

<!-- shared-block: subagent-model-roster v1 -->
Sub-agent model roster (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/subagent-model-roster.md`):

The planner recommends which model is best suited to each step.
This is a judgment call, not a rigid rule -- the right model
depends on what the step requires, not on whether it is "planning"
or "implementation". The models available to sub-agents are:

- **fable** -- The most capable model available, for the hardest
  reasoning and the longest-horizon work: multi-step changes a
  single sub-agent must carry end to end, or steps whose
  correctness depends on holding a whole subsystem in mind at
  once. It costs materially more than opus, so reserve it for
  steps that have already defeated opus or are expected to.
- **opus** -- The default for steps needing deep reasoning,
  architectural understanding, subtle correctness judgment
  (locking, state machines, migrations), or intricate
  implementation that would be costly to debug if it were wrong.
- **sonnet** -- A good default for well-briefed implementation
  work. Faster and cheaper than opus, and effective when the plan
  front-loads the research and the brief leaves no broad judgment
  calls to make.
- **haiku** -- Suitable for purely mechanical tasks:
  search-and-replace, regenerating generated code, adding log
  lines, running commands. The brief must be a near-complete
  instruction.

Model choice interacts with effort level and brief quality. A
detailed brief compensates for a lighter model -- sonnet at medium
effort with a thorough brief often matches opus at medium effort
with a vague brief. The planner's job is to write briefs good
enough that the recommended model can succeed.

The model also determines the context window: fable, opus and
sonnet have 1M tokens, haiku has 200K. A step that must hold many
files in context at once may need one of the larger-context models
for that reason alone, even when the reasoning itself is
straightforward.

**When in doubt, skew to the more capable model.** Saving money
only matters if the outcome is still acceptable. A failed or
low-quality implementation wastes more time -- and therefore more
money -- than the heavier model would have cost. Recommend a
lighter model only when you are confident the brief is detailed
enough for it to succeed.
<!-- shared-block-end -->

### Management session review checklist

<!-- shared-block: plan-review-checklist v1 -->
Management session review checklist (shared block; do not edit --
the canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-review-checklist.md`):

After a sub-agent completes, the management session verifies:

- [ ] The files that were supposed to change actually changed --
      read them, do not trust the summary.
- [ ] No unrelated files were modified.
- [ ] The changes match the intent of the brief: not merely
      syntactically correct, but semantically right.
- [ ] The project's own pre-merge checks pass, including any
      generated code that has to be regenerated and committed
      (see the project-specific checks below).
- [ ] The commit message follows project conventions, including
      the `Co-Authored-By` line recording model, context window,
      and effort level.
<!-- shared-block-end -->

!!! note "In this project"

    The project-specific checks referred to above are:

    - [ ] `pre-commit run --all-files` passes.
    - [ ] `make lint` and `make test` pass (cargo runs in Docker,
          never on the host).
    - [ ] Andris emits no SPICE message type absent from ryll's
          `logging::message_names` tables.
    - [ ] No code was translated from x11spice or spice-server.

For this plan specifically:

- [ ] A feasibility phase's verdict names what was run, on what
      version, on what date -- not what the documentation says.
- [ ] A claim this plan marks as unverified has either been
      verified, with the method stated, or is still marked.
- [ ] The default build and the published wheel behave as they did
      before the phase.
- [ ] No backend reimplements `DamageHub`, the resize decision in
      `platform/resize.rs`, or the input queue bound in
      `platform/input.rs`.
- [ ] Nothing was done to Mikal's desktop session, or to the
      host's package set, that the *Back brief* does not have a
      gate for.

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* The code passes `pre-commit run --all-files`.
* `make lint` and `make test` pass. Cargo runs inside Docker,
  never on the host.
* Each of open questions 1 to 6 has an answer recorded in `docs/`
  that names the program that was run, the versions it ran
  against, and the date -- or, where a question stopped mattering,
  the reason it was dropped.
* The session-source recommendation is recorded with its product
  consequence stated: whether andris shares the operator's own
  desktop or serves a parallel headless one.
* A Wayland verdict exists in `docs/`, and
  [`PLAN-cross-platform.md`](/components/andris/plans/PLAN-cross-platform/) cites it
  rather than carrying its own.
* If Wayland is declined, the refusal is in writing with the
  condition that would reverse it, and this plan reaches
  `Complete` rather than `Abandoned`.
* If a backend shipped: a ryll client holds the Wayland desktop
  through kerbside's allowlist, with working input, and the
  operator has used it for a week.
* If a backend shipped: it has a CI lane, and no page of
  documentation says andris requires X11 while another says it
  does not.
* Every SPICE message type andris sends is named in ryll's
  `logging::message_names`, so kerbside will accept it. This plan
  expects to add none.
* No code was translated from x11spice, spice-server,
  `gnome-remote-desktop` or FreeRDP.

### Documentation index maintenance

This plan has a row in the *Master plans* table of
[`index.md`](/components/andris/plans/index/), added when it was created. Each phase plan
is linked from that row as it is written, and the status column
reaches `Complete` when every phase has, including the push audit
and every finding it raises.

A plan that ends with Wayland declined and the reasons written
down is `Complete`, not `Abandoned`: the verdict was the
deliverable.

### Future work

- **KDE Plasma.** The same portal interfaces, a different
  clipboard answer, and its own damage bug -- a KDE report
  describes dropped frames breaking damage tracking, and KWin
  requesting at most sixteen regions. Worth doing only if someone
  runs Plasma.
- **wlroots compositors.** No RemoteDesktop portal at all, so
  input needs `virtual-keyboard-v1` and `virtual-pointer-v1`
  directly, or `uinput`. A different backend, not a flag on this
  one.
- **Client-driven resize**, if phase 5 declines it. A virtual
  monitor is the most tractable place andris has ever had to try
  it.
- **#15, splitting the X11 clipboard thread's module.** A second
  clipboard implementation is the reason to do it: at 1,518 lines
  `x11/clipboard.rs` is the X11 backend's largest file, and the
  shape a portal clipboard wants is not the shape it has. If
  phase 5 implements the Clipboard portal, this stops being
  optional.
- **A cross-platform capture conformance test.** The synthetic
  platform tests the server against a backend; nothing tests a
  backend against the traits' contract. Three backends was
  tolerable, four is not.
- **`InputSink::lock_state` has no answer on libei.** Phase 1
  injected Caps Lock and never received an `ei_keyboard.modifiers`
  event, so the mask stayed zero, and Scroll Lock is bound to no
  modifier at all (`docs/wayland.md:587`). The trait requires lock
  state to be read, not just written, and `server/inputs.rs:89`
  reads it. Whether this is a reis gap, a Mutter gap or a protocol
  one was not established. Phase 4 either answers it or the backend
  ships with lock state it cannot read, which is a named
  limitation and not a silent one.
- **Sharing a session created by something else.** If the verdict
  is that only virtual-monitor sessions give real damage, then
  "share the desktop I am logged into" stays unsolved on Wayland,
  and it is worth writing down what would change that -- a Mutter
  fix for #4380 is the obvious one.

### Bugs fixed during this work

No pre-existing issue was adopted by this plan. The open issue list was scanned for this plan on
2026-12-23, over 100 open issues: none concerns Wayland, the
portals, PipeWire, libei or the cursor, and the only clipboard
hits were #15 and three closed issues, none of them raised by
this plan. It was scanned before for
[`PLAN-cross-platform.md`](/components/andris/plans/PLAN-cross-platform/) on 2026-11-30,
when none of the then-14 open issues was a portability bug. #15 is
related and is recorded under *Future work* rather than adopted
here.

Phase 1 raised and fixed one: #217, "Nothing warns when the
desktop's input method is advertised but dead", opened 2026-12-22
while the spike was running and closed by #219
(`docs/wayland.md:239`).

Two upstream bugs are load-bearing for this plan and should be
watched rather than fixed: Mutter #4380, the whole-screen damage
report, and the KDE dropped-frame damage bug, which matters only
if KDE is ever in scope.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.

This plan has more gates than most, because most of its questions
are answered by doing something to the operator's own machine
rather than to a repository. Each of these needs Mikal's go-ahead
at the time, and none of them is implied by approval of the plan
as a whole:

1. ~~**Starting a GNOME Wayland session at `seat0`.**~~
   **Opened on 2026-12-25**, as a second user account logged in at
   the dogfood host's own screen, which is what let it co-exist
   with the X11 desktop andris is developed in. Opened a second
   time on 2026-12-29 on another physical machine, where `gdm3`
   autologin makes it repeatable with nobody at the screen. The
   display manager detail this gate was written with is stale: the
   dogfood host moved from `lightdm` to `gdm3` on 2026-12-25.
2. **Enabling `gnome-remote-desktop-headless.service`**, or any
   of the three `gnome-remote-desktop` user units, all of which
   are currently `disabled`.
3. ~~**Installing the `mutter` package**~~, which phase 1 turned
   out not to need: `gnome-shell --wayland --headless --no-x11
   --virtual-monitor` is served by the installed `gnome-shell`,
   so this gate was never opened and is now redundant.
4. ~~**Rebooting the host**~~, which was the only way to answer
   open question 4 honestly, and **was taken on 2026-12-29** -- on
   a second physical machine rather than the dogfood host, which
   answers the question for a physical head without rebooting the
   machine this work is done on. Rebooting the dogfood host, to
   confirm its own grant, is still a gate and still Mikal's.
5. **The verdict itself**, in phase 2, including the product
   question of whether a parallel headless desktop is a thing
   andris should serve at all.
