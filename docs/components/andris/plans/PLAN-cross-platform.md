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

!!! note "Wayland moved to its own plan on 2026-12-13"

    The Wayland half of this plan is now
    [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/), which supersedes this
    plan's phases 2 and 3. The two have different missions: this
    plan's deliverable is verdicts, and a Wayland backend is
    several phases of implementation. This plan keeps the
    portability groundwork, the macOS and Windows verdicts, and
    the documentation consistency, and it *cites* the Wayland
    verdict rather than producing it.

    That plan's own survey, on 2026-12-13, corrected two things
    recorded below. The clipboard row of the platform table is
    wrong: `xdg-desktop-portal` 1.20.3 carries an
    `org.freedesktop.portal.Clipboard` interface designed to be
    composed onto a RemoteDesktop session, and
    `xdg-desktop-portal-gnome` 48.0 on the dogfood host
    implements it, so the `wlr-data-control` route is not the
    only one. And the damage row needs a caveat: Mutter may
    report whole-screen damage for a physical monitor. Both are
    carried properly, with their provenance, in
    [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/); they are flagged here
    so that nobody reads the table below and believes it.

Andris serves one kind of desktop: an X11 display, on Linux,
normally the one `xorgxrdp` created for an xrdp session.
`README.md:24` says so plainly, and so does the crate
description. Everything else about andris -- SPICE, the channels,
the encoders, TLS, the agent, the multi-client registry -- is
indifferent to where the pixels came from.

### What the seam already gives us

The X11 desktop plan built the platform boundary deliberately, and
the qemu backend proved it holds. A backend supplies seven things
(`platform/mod.rs:579-880`):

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
backend is 4,554 lines and supplies four of the seven. The
synthetic backend is 2,277 lines and supplies all of them badly on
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
  no `cfg` or feature gate. The qemu backend shows the pattern to
  copy: an optional dependency behind a cargo feature, though the
  polarity has to be inverted, since andris's default build must
  keep the X11 backend.

  Corrected 2026-12-13: this entry used to say that a target
  without X11 headers could not build andris at all. That was
  wrong. `x11rb` is pure Rust here -- `Cargo.lock` carries no
  `libxcb`, and x11rb depends only on `gethostname`, `rustix` and
  `x11rb-protocol` (`Cargo.lock:2312-2323`) -- so the X11 backend
  does not stop andris compiling for another target. What the gate
  buys is the seam being checked by the compiler rather than
  asserted in `ARCHITECTURE.md`, the test suite losing its
  dependence on a display, and the genuinely non-portable code
  becoming visible instead of being hidden behind the backend.
  Phase 1 is still worth doing, for those reasons rather than this
  one.
- **`config.rs:577-581` reads `/proc/self/status`** for the
  effective uid, to refuse a world-readable ticket. Linux-only,
  and a few lines. A second read of `/proc` for resident memory,
  at `server/process.rs:13-62`, is already behind
  `#[cfg(target_os = "linux")]` with `None` fallbacks, and is the
  repository's own precedent for gating one -- though not the
  right precedent for the uid, which feeds a security check and
  has no sensible absent value.
- **`install.rs` installs a systemd user unit**, embedded from
  `packaging/systemd/andris@.service`. launchd and the Windows
  service manager are different shapes, not harder ones.
- **The wheel is built in a container.**
  `scripts/build-andris-wheel-in-container.sh` produces a
  manylinux wheel. Neither other platform can use that path.
- **No CI exists off Linux.** `ci.yml` is entirely
  `[self-hosted, ...]`, split between `debian-13`,
  `debian-13-docker` and four jobs on `static`; `release.yml` adds
  `ubuntu-latest` and `ubuntu-24.04-arm`. There is no macOS or
  Windows runner in the fleet, and acquiring one is a
  fleet decision, not a code change.

What is *not* a problem, and was checked: outside `platform/`,
only `lib.rs` and `config.rs` name X11. The apparent hits in
`server/keymap.rs:278` and `server/cursor.rs:173` are hex `0x11`
literals.

The test suite is less portable than this plan first recorded.
Corrected 2026-12-13: of the 15 integration tests in
`andris/tests/`, `x11.rs` already self-skips without
`ANDRIS_TEST_DISPLAY` (`tests/x11.rs:92-110`) and `pulse.rs`
self-skips on a variable of its own, but `cli.rs` spawns the real
binary and depends on x11 being the default platform -- it passes
`--display`, sets `DISPLAY=:99`, and probes `/tmp/.X11-unix`. Unit
tests inside the crate name X11 too, in `config.rs` and `lib.rs`.
And the `x11rb` dev-dependency cannot be made optional, because
cargo has no optional dev-dependencies. Phase 1's plan has the
inventory.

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
compositor, and `xdg-desktop-portal-wlr` implements no
RemoteDesktop interface at all, so sway, river and Wayfire cannot
be given input through the portal. Scoping Wayland to GNOME, which
is what the host runs, is what makes it tractable.

This conclusion is why Wayland earned a plan of its own, and
[`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/) carries it from here. The
clause this paragraph used to end with -- that clipboard access on
GNOME has no agreed protocol -- was withdrawn on 2026-12-13: there
is a portal interface for it, and the GNOME backend on the dogfood
host implements it. See the note at the top of *Situation*.

## Mission and problem statement

Decide, with evidence from running code rather than from
documentation, which non-X11 desktops andris should serve; then
serve the ones that earn it.

The problem is not that a backend is hard to write -- the seam is
built, and a partial backend is legitimate. The problem is that
three platforms present three unrelated risks, and none of them is
the Rust:

1. **Wayland:** fragmentation, whether a consented portal session
   can be durable enough for a service, and whether the
   compositor reports real damage. Carried by
   [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/) since 2026-12-13.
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
   verdicts?** Answered as of 2026-12-13, by the Wayland work
   moving out: this plan commits only to verdicts and to phase 1's
   groundwork. Phases 2 and 3 each end in a decision the operator
   makes, and a platform may end `Abandoned` with its reasons
   recorded. No phase of this plan ships a backend;
   [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/) is where a backend would
   ship.
2. *(Which Wayland compositors are in scope?)* Moved to
   [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/) on 2026-12-13. Answered
   there: GNOME and Mutter only.
3. *(Where does the Wayland session come from?)* Moved to
   [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/), where it is open question
   3 and still open -- its survey found the `mutter` binary is not
   installed and that `gnome-remote-desktop`'s headless unit is,
   which changes what the candidates cost.
4. *(Does a portal consent survive a restart?)* Moved to
   [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/), where it is open question
   4 and still open.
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
as each phase comes up. Phases 2 and 3 are feasibility work whose
output is a verdict and a document; only phase 1 changes how
andris runs.

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. Build without X11 | [PLAN-cross-platform-phase-01-gating.md](/components/andris/plans/PLAN-cross-platform-phase-01-gating/) | In progress | |
| 2. macOS feasibility | PLAN-cross-platform-phase-02-macos-spike.md | Not started | |
| 3. Windows feasibility | PLAN-cross-platform-phase-03-windows.md | Not started | |
| 4. Push audit | This file, below | Not started | |

Wayland was phases 2 and 3 of this table until 2026-12-13. Both
are `Superseded` by [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/), and the
remaining phases were renumbered rather than left with gaps, since
nothing had started and no phase file existed to rename.

### Phase 1: Build without X11

Planned in
[`PLAN-cross-platform-phase-01-gating.md`](/components/andris/plans/PLAN-cross-platform-phase-01-gating/).

Gate `platform/x11` and the `x11rb` dependency with a cargo
feature, so that a build can omit them; replace the
`/proc/self/status` read at `config.rs:577-581` with something
portable; and reshape the platform validation in `config.rs`,
which open question 7 turns out to need. Prove it by building and
testing with the X11 backend excluded, and by keeping the default
build and the wheel byte-identical in behaviour.

This phase is worth doing even if every other phase ends in a
refusal: it is the difference between "andris is a Linux program"
and "andris has a Linux backend", and it is where the test suite
stops silently depending on a display. That justification is now
the whole of the phase's justification, the survey having
retired the other one -- see the correction under *What is not
portable yet*, where the claim that andris could not build
without X11 headers is withdrawn.

The phase plan's survey changed three things about this phase's
scope. The feature must be default-on rather than opt-in like
`qemu`, or the default build and the wheel change. The uid read
wants `rustix`, which means promoting it to a non-optional
dependency, rather than the few lines this plan assumed. And the
test work is larger than `tests/x11.rs`: `tests/cli.rs` depends on
x11 being the default platform, and unit tests in `config.rs` and
`lib.rs` name X11 directly.

Definition of done includes: `make test` passes with X11 excluded,
and `tests/x11.rs` is skipped rather than broken -- the latter
already true today, so what the phase adds is that it does not
compile when the backend is gated out.

### Wayland: moved out, 2026-12-13

What were phases 2 and 3 -- the GNOME spike and the first non-X11
backend -- are now [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/), whose
phases 1 and 2 carry the spike and the verdict and whose later
phases carry the backend. This plan's open questions 2, 3 and 4
went with them, and so did the judgement that Wayland is the right
first target.

What stays here is the dependency: this plan's success criteria
require a Wayland verdict, and it is satisfied by citing that
plan's rather than by running a spike here. If that plan declines
Wayland, this one cites the refusal and is no less complete for
it.

### Phase 2: macOS feasibility

The same shape as the Wayland spike, on the operator's Mac:
ScreenCaptureKit
capture with dirty rects, `CGEventPost` injection, and the
questions that actually decide it -- whether an unsigned binary is
workable day to day, what a launchd agent needs to hold a TCC
grant, and what happens at the lock screen. Answers open question
5 with a cost rather than an opinion.

Ordered after the Wayland work because its verdict cannot change
that plan's target: if Wayland is feasible it ships first
regardless, being on the fleet.

### Phase 3: Windows feasibility

Mostly a paper study plus a hardware decision (open question 6).
Confirm from documentation what Desktop Duplication, `SendInput`
and WASAPI loopback offer, then decide whether a KVM guest is
worth standing up as a test target and a runner. If the answer is
no, this phase's product is a written refusal with its reasons and
the conditions that would reverse it.

### Phase 4: Push audit

`PUSH-AUDIT.md` over what every phase landed, taken together and
read from the recorded landings, per the `plan-push-audit-phase`
block in `PLAN-TEMPLATE.md`. Each phase records its merge commit
in the `Merged` column above as it lands.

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

This master plan was written at high effort. Every phase it has
left can be planned at medium effort: phase 1 is groundwork
following the `qemu` feature's established pattern, and phases 2
and 3 are a paper study and a hardware decision. The phases that
needed high effort -- the ones carrying the restore-token and
damage questions -- went to
[`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/), which says so in its own
*Planning effort*.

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
  stated reason no spike was attempted. Wayland's is produced by
  [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/) and cited here.
* Every platform this plan declines is declined in writing, with
  the condition that would reverse the decision.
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

- **A second Wayland compositor**, and the rest of the Wayland
  follow-on work, moved to
  [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/)'s own *Future work* on
  2026-12-13.
- **Client-driven resize on Windows**, the one platform whose API
  makes it genuinely possible.
- **#15, splitting the X11 clipboard thread's module.** A second
  clipboard implementation is the reason to do it: at 1,362 lines
  `x11/clipboard.rs` is the backend's largest file, and the shape
  a second one wants is not the shape it has.
- **A cross-platform capture conformance test.** The synthetic
  platform tests the server against a backend; nothing tests a
  backend against the traits' contract. Three backends was
  tolerable, five is not. Also carried by
  [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/), whichever gets there
  first.

### Bugs fixed during this work

None yet. The open issue list was scanned on 2026-11-30: of 14
open issues, none is a portability bug. #15 (splitting the X11
clipboard module) is related but is a refactor, and is recorded
under *Future work* rather than adopted here.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
