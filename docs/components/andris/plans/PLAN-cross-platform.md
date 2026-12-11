# Serve desktops that are not X11

## Prompt

Before responding to questions or discussion points in this
document, explore the andris repository and the ryll crates it
builds on. Read the relevant source and ground your answers in
what the code actually does today. Do not speculate about either
codebase when you could read it instead. Where a question touches
an external platform -- Wayland's portals and PipeWire,
ScreenCaptureKit and Quartz on macOS, DXGI Desktop Duplication on
Windows -- research it rather than recalling it, and say which
claims are read from documentation and which are not yet checked
against a running system. Flag uncertainty explicitly rather than
guessing. This plan's whole product is the quality of its
feasibility verdicts, and a verdict built on a remembered API is
worth nothing.

Andris is a SPICE *server*. Ryll (`shakenfist/ryll`) is the SPICE
client whose shared crates andris depends on, and kerbside
(`shakenfist/kerbside`) is the SPICE proxy between them. Key
references:

- `andris/src/platform/mod.rs`: the seven traits every backend
  implements, and the `Platform` struct that bundles them. This is
  the whole interface this plan is about.
- `andris/src/platform/qemu/`: the newest backend, and the proof
  that a partial one is useful -- it has no resize, clipboard or
  sound. `qemu/qnums.rs` is the precedent for translating the
  evdev key codes that cross the seam into another platform's
  numbering.
- `andris/src/platform/x11/`: what a complete backend costs, at
  6,235 lines.
- `andris/src/platform/pulse/`: the audio backend, which is *not*
  X11-specific and which a Wayland session gets for free.
- `andris/src/lib.rs` and `andris/src/config.rs`: the only two
  files outside `platform/` that mention X11 at all.

`ARCHITECTURE.md` carries the shape of the repository and already
says the traits exist "so that a Wayland backend can be" added;
`AGENTS.md` the conventions; `docs/plans/PLAN-x11-desktop.md` the
design commitments, one of which -- that the desktop andris
exports already exists and andris merely attaches to it -- this
plan has to re-examine for each platform. Andris is built with
`make`, which runs cargo inside a Docker devcontainer; cargo is
never run on the host.

## Situation

Andris serves one kind of desktop: an X11 display, on Linux,
normally the one `xorgxrdp` created for an xrdp session.
`README.md:24` says so plainly, and so does the crate
description. Everything else about andris -- SPICE, the channels,
the encoders, TLS, the agent, the multi-client registry -- is
indifferent to where the pixels came from.

### What the seam already gives us

The X11 desktop plan built the platform boundary deliberately, and
the qemu backend proved it holds. A backend supplies seven things
(`platform/mod.rs:578-760`):

| Trait | What it must do | Optional? |
|-------|-----------------|-----------|
| `DisplayGeometry` | The desktop's size | No |
| `ScreenSource` | Capture rectangles or all, and report damage | No |
| `InputSink` | Inject key and pointer events, read lock state | No |
| `CursorSource` | Yield the cursor shape as it changes | Effectively: the receiver is `Option<Arc<CursorShape>>`, so a backend may report `None` forever |
| `DisplayControl` | Resize the desktop, or refuse | Refusing is a valid answer; the qemu backend refuses |
| `Clipboard` | The desktop's clipboard text | Yes -- `Option`, absent under `--no-clipboard` |
| `AudioSource` | 10 ms frames of 48 kHz stereo | Yes -- `Option`, absent under `--no-audio` |

Three of the seven can be declined outright, which means **a
useful backend is much smaller than a complete one**. The qemu
backend is 3,230 lines and supplies four of the seven. The
synthetic backend is 2,026 lines and supplies all of them badly on
purpose.

Two further pieces of good news, both checked rather than assumed:

- **Damage, resize decisions and the input queue are already
  platform-independent.** `platform/damage.rs` (1,296 lines),
  `platform/resize.rs` and `platform/input.rs` sit beside the
  traits precisely so no backend carries its own copy. A new
  backend feeds `DamageHub` and is done.
- **Audio is not X11-specific.** `platform/pulse/` speaks the
  PulseAudio protocol through `libpulse` loaded at run time, and
  `pipewire-pulse` serves that protocol. On a PipeWire host the
  existing backend works unchanged, whatever is drawing the
  desktop. The dogfood host has `pipewire-pulse` 1.4.2 and
  `libpulse0` 17.0 installed today.

### What is not portable yet

Small, and all of it mechanical:

- **`x11rb` and `platform/x11` compile unconditionally.** There is
  no `cfg` or feature gate. A target without X11 headers cannot
  build andris at all today. The qemu backend shows the pattern to
  copy: an optional dependency behind a cargo feature.
- **`config.rs:452-458` reads `/proc/self/status`** for the
  effective uid, to refuse a world-readable ticket. Linux-only,
  and a few lines.
- **`install.rs` installs a systemd user unit**, embedded from
  `packaging/systemd/andris@.service`. launchd and the Windows
  service manager are different shapes, not harder ones.
- **The wheel is built in a container.**
  `scripts/build-andris-wheel-in-container.sh` produces a
  manylinux wheel. Neither other platform can use that path.
- **No CI exists off Linux.** `ci.yml` is entirely
  `[self-hosted, ...]` Debian 13; `release.yml` adds
  `ubuntu-latest` and `ubuntu-24.04-arm`. There is no macOS or
  Windows runner in the fleet, and acquiring one is a
  fleet decision, not a code change.

What is *not* a problem, and was checked: outside `platform/`,
only `lib.rs` and `config.rs` name X11, and of the 15 integration
tests in `andris/tests/` only `x11.rs` needs a display. The rest
run against the synthetic platform, so the test suite is already
portable.

### Where the dogfood host actually is

Surveyed 2026-11-30 on the development host, because the Wayland
question turns entirely on what is installed and what session
exists:

| Component | Version |
|-----------|---------|
| GNOME Shell / Mutter | 48.7 |
| `xdg-desktop-portal` | 1.20.3 |
| `xdg-desktop-portal-gnome` | 48.0 |
| `libei` / `libeis` | 1.3.901 |
| `gnome-remote-desktop` | 48.1 |
| `pipewire-pulse` | 1.4.2 |

Wayland sessions offered include `gnome-wayland` and
`xfce-wayland`. GNOME is the only compositor installed:
`kwin_wayland`, `sway`, `labwc`, `weston`, `wayfire`, `river` and
`niri` are all absent.

This matters more than any API detail, for two reasons.

**First, the portal input path is present and new enough.** Input
injection on Wayland goes through the RemoteDesktop portal and
libei, which needs GNOME 46 or newer; this host has 48.7, and
libei 1.3.901. So the hardest part of a Wayland backend is
available on the machine andris would serve.

**Second, there is no Wayland session for andris to attach to.**
The dogfood desktop today is created by xrdp, and xrdp is X11:
`xorgxrdp` is an Xorg driver and has no Wayland equivalent. The X11
desktop plan's central commitment -- that the desktop exists
already and andris merely attaches -- has no subject on Wayland
until something creates a Wayland session. The candidates are a
real logged-in GNOME session on the console, `gnome-remote-desktop`
in its headless mode, or `mutter --headless --virtual-monitor`.
Choosing among them is open question 3, and it is a bigger
decision than the backend's code.

### The three platforms, side by side

Read from documentation and from the host survey; nothing here has
been run yet, which is what the feasibility phases are for.

| | Wayland (GNOME) | macOS | Windows |
|---|---|---|---|
| Capture | RemoteDesktop/ScreenCast portal into a PipeWire stream | ScreenCaptureKit `SCStream` | DXGI Desktop Duplication |
| Pixel format | PipeWire negotiates; BGRx available | BGRA | BGRA |
| Damage | `SPA_META_VideoDamage` regions | `SCStreamFrameInfoDirtyRects` | Dirty *and* move rects, documented |
| Cursor | Portal cursor metadata carries a bitmap and hotspot | **No out-of-process API** | `GetFramePointerShape` |
| Input | Portal RemoteDesktop + libei | `CGEventPost` | `SendInput` |
| Clipboard | `wlr-data-control` / `ext-data-control`, neither on GNOME | `NSPasteboard`, polled | Win32 + `AddClipboardFormatListener` |
| Resize | Mutter's `DisplayConfig` D-Bus | Only advertised modes | `ChangeDisplaySettingsEx` |
| Audio | **Free** -- existing PulseAudio backend over `pipewire-pulse` | `SCStream` `capturesAudio` | WASAPI loopback |
| Consent | One portal dialog per session; restore tokens | TCC grant per code-signed identity | None |
| Hardware | On the fleet | Operator's laptop | **None** |
| CI runner | Existing Debian fleet | None in fleet | None in fleet |
| Vendor cost | None | Developer ID, ~$99/yr, for a stable TCC identity | None |

Three conclusions this table forces, two of them uncomfortable.

**Windows has the best capture API of the three and is still last.**
Desktop Duplication reports dirty rectangles *and* move rectangles,
hands over the pointer shape, and needs no permission grant;
WASAPI loopback is the cleanest audio of the three; and
`ChangeDisplaySettingsEx` means Windows is the only platform where
client-driven resize could actually work. The cost is entirely
logistical: no machine, no runner, no wheel path, an MSVC
toolchain, and a service-vs-session-0 problem to understand. The
operator's reason for ranking it last is sound, but the reason is
hardware, not difficulty -- and a Windows 11 guest under KVM on the
development host is a real option, since `/dev/kvm` is already
available. That is open question 6.

**macOS's problem is identity, not capability.** ScreenCaptureKit
gives damage, cursor-composited frames and 48 kHz stereo system
audio from one API. What it costs is a code-signed identity: TCC
grants Screen Recording and Accessibility per signed binary, an
unsigned binary is re-prompted as its hash changes, and a launchd
agent needs its own grant rather than inheriting a terminal's.
Add that capture needs a logged-in, unlocked Aqua session, and the
macOS story is one coherent API behind a wall of platform policy.
The cursor is the one real API gap: there is no public way to read
the system cursor image out of process, so the answer is to
capture with the cursor composited into the frame, report `None`
from `CursorSource`, and keep clients in server mouse mode -- both
mouse modes already exist in `server/inputs.rs`.

**Wayland is the right first target, but not for the reason it
looks like.** It is not that Wayland's security model is kinder
than macOS's: a portal consent dialog that must be clicked after
every restart would be *worse* than a one-time TCC grant for a
service meant to come up with the host. Wayland wins because it
runs on hardware and CI the project already has, because audio and
the whole test suite come free, and because it is the only one of
the three that closes a gap in andris's *existing* use -- a Debian
desktop that moves to Wayland is a desktop andris can no longer
serve. Against that, Wayland is the only one of the three that is
not a single platform: the input and clipboard answers differ per
compositor, `xdg-desktop-portal-wlr` implements no RemoteDesktop
interface at all, so sway, river and Wayfire cannot be given input
through the portal, and clipboard access on GNOME has no agreed
protocol. Scoping Wayland to GNOME, which is what the host runs,
is what makes it tractable, and is open question 2.

## Mission and problem statement

Decide, with evidence from running code rather than from
documentation, which non-X11 desktops andris should serve; then
serve the ones that earn it.

The problem is not that a backend is hard to write -- the seam is
built, and a partial backend is legitimate. The problem is that
three platforms present three unrelated risks, and none of them is
the Rust:

1. **Wayland:** fragmentation, and whether a consented portal
   session can be durable enough for a service.
2. **macOS:** whether a signed, TCC-granted identity can be
   maintained at acceptable cost.
3. **Windows:** whether a test machine exists at all.

So the deliverable of this plan is, first, three verdicts, each
backed by a spike that captured real pixels from a real desktop or
by a stated reason none was attempted. Implementation is gated on
those verdicts rather than assumed by them. A plan that promised
three backends would be a plan that shipped one and lied about the
other two.

A platform this plan declines is declined *in writing*, in
`docs/`, with the reason and the date, so that the next person to
ask does not re-derive it.

## Open questions

1. **Does this plan commit to shipping a backend, or only to
   verdicts?** Proposed: the verdicts bind, the implementation is
   gated. Phases 2, 4 and 5 each end in a decision the operator
   makes, and a platform may end `Abandoned` with its reasons
   recorded. Only phase 3 ships code, and which platform it ships
   is decided by phase 2.
2. **Which Wayland compositors are in scope?** Proposed: GNOME and
   Mutter only, because that is what the fleet runs and because
   `xdg-desktop-portal-wlr` offers no input path at all. A backend
   that works on GNOME and says so is worth more than one that
   half-works on four compositors.
3. **Where does the Wayland session come from?** A console GNOME
   session, `gnome-remote-desktop`'s headless mode, or
   `mutter --headless --virtual-monitor`. This decides whether
   andris is still "attaching to a desktop that exists" or has
   become responsible for creating one, which is a different
   product. Deferred to phase 2 by the operator on 2026-11-30:
   the spike investigates all three and returns a recommendation,
   rather than the choice being made before anything has been
   run.
4. **Does a portal consent survive a restart?** The portal offers
   restore tokens; whether they survive a systemd user unit
   restarting, and a reboot, is the single question that decides
   whether Wayland is a dogfood path or a demo. Phase 2 must
   answer it by restarting things, not by reading about them.
5. **macOS: signed identity or not?** A Developer ID at ~$99/yr
   buys a stable TCC grant and a notarisable wheel; a locally
   signed binary is free and re-prompts. Needs the operator, and
   it is a money question, not a technical one.
6. **Windows: is a KVM guest an acceptable test target?** The
   development host has `/dev/kvm`. A Windows 11 guest would give
   a machine and, with a self-hosted runner inside it, a CI lane.
   Whether Desktop Duplication behaves acceptably against a
   virtual display adapter is part of the question.
7. **Does `--display` survive?** The CLI's platform selection
   (`config.rs`) names an X display. A third and fourth platform
   may want the validation reshaped rather than extended; phase 1
   should say which.

## Execution

Phases land in andris. Phase plans are written with `/next-phase`
as each phase comes up. Phases 2, 4 and 5 are feasibility work
whose output is a verdict and a document; only phases 1 and 3
change how andris runs.

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. Build without X11 | PLAN-cross-platform-phase-01-gating.md | Not started | |
| 2. Wayland feasibility, on GNOME | PLAN-cross-platform-phase-02-wayland-spike.md | Not started | |
| 3. The first non-X11 backend | PLAN-cross-platform-phase-03-backend.md | Not started | |
| 4. macOS feasibility | PLAN-cross-platform-phase-04-macos-spike.md | Not started | |
| 5. Windows feasibility | PLAN-cross-platform-phase-05-windows.md | Not started | |
| 6. Push audit | This file, below | Not started | |

### Phase 1: Build without X11

Gate `platform/x11` and the `x11rb` dependency the way the qemu
backend is gated, so that a build can omit them; replace the
`/proc/self/status` read in `config.rs:452-458` with something
portable; and reshape the platform validation in `config.rs` if
open question 7 says it needs it. Prove it by building and testing
with the X11 backend excluded, and by keeping the default build
and the wheel byte-identical in behaviour.

This phase is worth doing even if every other phase ends in a
refusal: it is the difference between "andris is a Linux program"
and "andris has a Linux backend", and it is where the test suite
stops silently depending on a display.

Definition of done includes: `make test` passes with X11 excluded,
and `tests/x11.rs` is skipped rather than broken.

### Phase 2: Wayland feasibility, on GNOME

A spike, not a backend. Open the RemoteDesktop and ScreenCast
portals against the host's GNOME 48 session, take a PipeWire
stream, and answer, with a running program:

- Do `SPA_META_VideoDamage` regions arrive, and are they usable as
  `DamageHub` input? KWin requests at most sixteen regions and KDE
  bug 510561 reports frames dropped in a way that breaks damage
  tracking, so the failure mode to look for is a stale screen, not
  an error.
- Does the portal's cursor metadata carry a usable bitmap and
  hotspot?
- Does libei injection through the portal land keys and pointer
  events in the session?
- **Does a restore token survive a restart of the capturing
  process, and a reboot?** (Open question 4.)
- What does the clipboard answer look like on GNOME, where
  `wlr-data-control` is not available?
- **Which of the three session sources should andris use?** Per
  open question 3, the spike tries a console GNOME session,
  `gnome-remote-desktop`'s headless mode and
  `mutter --headless --virtual-monitor`, and recommends one. The
  restore-token question above is asked of whichever it
  recommends, because a token that survives in one may not in
  another.

Output: a document in `docs/` and a verdict. The spike's code is
allowed to be throwaway and is not required to merge; what merges
is the finding.

### Phase 3: The first non-X11 backend

Implement whichever platform phase 2 or 4 shows is worth it,
against the seven traits, declining the ones it cannot serve.
Expected to be Wayland on GNOME; expected to decline resize at
first and to inherit audio unchanged from `platform/pulse/`.

Not planned until its predecessor's verdict exists. A phase plan
written now would be fiction.

### Phase 4: macOS feasibility

The same shape as phase 2, on the operator's Mac: ScreenCaptureKit
capture with dirty rects, `CGEventPost` injection, and the
questions that actually decide it -- whether an unsigned binary is
workable day to day, what a launchd agent needs to hold a TCC
grant, and what happens at the lock screen. Answers open question
5 with a cost rather than an opinion.

Ordered after phase 2 because its verdict cannot change phase 3's
target: if Wayland is feasible it ships first regardless, being on
the fleet.

### Phase 5: Windows feasibility

Mostly a paper study plus a hardware decision (open question 6).
Confirm from documentation what Desktop Duplication, `SendInput`
and WASAPI loopback offer, then decide whether a KVM guest is
worth standing up as a test target and a runner. If the answer is
no, this phase's product is a written refusal with its reasons and
the conditions that would reverse it.

### Phase 6: Push audit

`PUSH-AUDIT.md` over the accumulated diff of every phase that
landed, against `develop`, per the `plan-push-audit-phase` block
in `PLAN-TEMPLATE.md`. Each phase records its merge commit in the
`Merged` column above as it lands.

## Agent guidance

### Execution model

All implementation is done by sub-agents briefed from the phase
plans, never in the management session. The management session
plans, reviews the actual diffs and commits.

The feasibility phases are an exception worth stating: a spike
that is not going to merge still gets reviewed, because its
*finding* is the artefact and a finding nobody checked is worse
than no finding. The management session reads the spike's output
against the questions the phase asked.

### Planning effort

This master plan was written at high effort. Phase 2 should be
planned at high effort: it carries the restore-token and damage
questions, which are the ones that can quietly be answered wrong.
Phase 3 at high effort when its target is known. Phases 1, 4 and 5
can be planned at medium effort.

### Management session review checklist

- [ ] `pre-commit run --all-files` passes.
- [ ] `make lint` and `make test` pass (cargo runs in Docker,
      never on the host).
- [ ] A feasibility phase's verdict names what was run, on what
      version, on what date -- not what the documentation says.
- [ ] Andris emits no message type absent from ryll's
      `logging::message_names` tables.
- [ ] No code was translated from x11spice or spice-server.
- [ ] The default Linux build and the published wheel behave as
      they did before the phase.

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* The code passes `pre-commit run --all-files`.
* `make lint` and `make test` pass. Cargo runs inside Docker,
  never on the host.
* `make test` passes on a build with no X11 backend compiled in,
  and the default build is unchanged.
* Each of Wayland, macOS and Windows has a verdict recorded in
  `docs/`, with a date, the versions it was tested against, and
  either the evidence of a spike that captured real pixels or the
  stated reason no spike was attempted.
* Every platform this plan declines is declined in writing, with
  the condition that would reverse the decision.
* Where a backend shipped, a ryll client holds that desktop
  through kerbside's allowlist with damage-driven updates and
  working input, and the operator has used it for a week.
* No page of documentation says andris requires X11 while another
  says it does not. `README.md:24` is the first one to revisit.
* Every SPICE message type andris sends is named in ryll's
  `logging::message_names`, so kerbside will accept it.
* No code was translated from x11spice or spice-server.

### Documentation index maintenance

This plan has a row in the *Master plans* table of
`docs/plans/index.md`, added when it was created. Each phase plan
is linked from that row as it is written, and the status column
reaches `Complete` when every phase has, including the push audit
and every finding it raises.

A plan that ends with two platforms declined and one shipped is
`Complete`, not `Abandoned`: the verdicts were the deliverable.

### Future work

- **A second Wayland compositor.** If GNOME ships and KDE is
  wanted, Plasma 6 has the same portal interfaces and a different
  clipboard answer. wlroots needs an input path that is not the
  portal, which probably means `virtual-keyboard-v1` and
  `virtual-pointer-v1` directly, or uinput.
- **Client-driven resize on Windows**, the one platform whose API
  makes it genuinely possible.
- **#15, splitting the X11 clipboard thread's module.** A second
  clipboard implementation is the reason to do it: at 1,362 lines
  `x11/clipboard.rs` is the backend's largest file, and the shape
  a second one wants is not the shape it has.
- **A cross-platform capture conformance test.** The synthetic
  platform tests the server against a backend; nothing tests a
  backend against the traits' contract. Three backends was
  tolerable, five is not.

### Bugs fixed during this work

None yet. The open issue list was scanned on 2026-11-30: of 14
open issues, none is a portability bug. #15 (splitting the X11
clipboard module) is related but is a refactor, and is recorded
under *Future work* rather than adopted here.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
