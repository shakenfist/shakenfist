# Phase 1: Spike: pixels, damage, input, consent

## Prompt

Before responding to questions or discussion points in this
document, explore the andris repository thoroughly. Read relevant
source files, understand existing patterns (the platform traits
for capture, input, cursor, clipboard and display control, how
`DamageHub` is fed, how the qemu backend talks D-Bus and maps a
memfd), and ground your answers in what the code actually does
today. Do not speculate about the codebase when you could read it
instead.

Where a question touches on something outside the repository --
the xdg-desktop-portal interfaces, PipeWire buffer metadata,
libei, Mutter's internals, GNOME's session management -- research
as needed, and then **verify by running a program rather than by
reading a document**. This phase exists because the answers it
needs cannot be read. A finding that says "the documentation
says" where the question asked "what happened when you ran it"
has not answered the question. Say explicitly which of your
claims are verified and which are not; passing an unverified
claim along as fact is how a spike comes back confirming what the
planner already believed.

Andris is a SPICE *server*. Consult `ARCHITECTURE.md` for the
shape of the repository, `AGENTS.md` for project conventions and
invariants, and [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/) for this
phase's place in its master plan. Andris is built with `make`,
which runs cargo inside a Docker devcontainer; cargo is never run
on the host.

This phase touches no SPICE code, no platform trait, and no file
under `andris/src/`. It adds a spike program outside the cargo
workspace and a findings document. If a step finds itself editing
a channel handler, a platform backend or `andris/Cargo.toml`, the
step has gone wrong.

Several of this phase's steps cannot run without doing something
to Mikal's own machine -- starting a session, enabling a unit,
installing a package, rebooting. Those are gated in the *Back
brief* and the gate is not satisfied by this plan being approved.
A sub-agent that finds itself about to change the host's package
set or session state stops and reports instead.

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

This is the first phase of [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/),
and the first of its two feasibility phases. Its deliverable is a
finding, not a backend: a document in `docs/` that answers each of
the master plan's open questions 1 to 6 by naming a program that
was run, the versions it ran against, and the date. Phase 2 turns
those findings into a verdict and a session-source recommendation,
and phases 3 onwards exist only if phase 2 says so.

No wayland phase has been planned before this one, so there is no
previous phase to close out. The master plan itself landed as
`f5c415e` in PR #173 (merge `f721d2d`) -- cross-platform phase
1's pull request rather than one of its own -- and is an ancestor
of `develop`. Nothing in this phase's scope has shipped: the tree
has no portal, PipeWire-capture, libei, `ashpd` or `reis` code
anywhere, and `README.md:24` and `docs/reading-guide.md:85` both
still say andris does not support Wayland.

### What the survey found

The master plan's host survey was taken on 2026-12-13 and read
off installed binaries. It was re-read on 2026-12-22 on the same
host, along with every claim the phase 1 section makes about
andris's own tree. Most of it held. What follows is what did not,
plus three things the survey added that the master plan did not
know. The corrections have been made at source, in
`PLAN-wayland.md` and in the `index.md` row, as part of this
phase's planning commit; they are listed here so a later step
does not redo them.

**Mutter #4380 has been read, and it says what the master plan
feared, with a mechanism.** The plan recorded the claim as
UNVERIFIED because `gitlab.gnome.org` answered an automated fetch
with HTTP 406. It still does, on both the HTML page and the API,
so the issue was recovered through search results instead, which
is weaker provenance than reading it and is marked as such. What
it reports: a TigerVNC developer found that applications report
damage correctly but PipeWire's `SPA_META_VideoDamage` always
reports the entire screen -- visible even with a blinking
terminal cursor -- on Fedora 42, gnome-shell 48.2, mutter 48.4;
that KDE appears not to have the problem; and that damage *does*
work on GNOME when using virtual monitors. The issue's canonical
URL is the work-items form,
`https://gitlab.gnome.org/GNOME/mutter/-/work_items/4380`. No fix
or resolution appeared in the results, and Debian trixie ships
48.7 with no sign of having picked one up.

A second source gives the asymmetry a mechanism rather than an
anecdote: a DeskQuest pull request reports that in Mutter's GNOME
48 source the virtual source passes `redraw_clip` through to
recording while the physical-monitor source supplies `NULL`,
which is precisely "full-frame damage". That is a claim about
code, in a package this host can fetch the source of, so step 1a
checks it at source before any measurement is taken.

**A worse failure mode exists than the one the master plan
worried about, and it changes what the spike has to measure.**
FreeRDP pull request #14094 reports that Mutter's
`SPA_META_VideoDamage` sometimes *omits* changed areas, with no
later buffer reporting them, and works around it by comparing
buffers in 64x64 tiles. The KDE bug the master plan already
carries in *Future work* is the same shape: dropped frames break
damage tracking. This matters more than coarseness. Whole-screen
damage is a **cost** problem -- andris pays for a full capture
and a full tile compare, which is expensive but correct, because
the update encoder's shadow comparison still finds the changed
tiles. Damage that omits a changed region is a **correctness**
problem: andris would never look at that region, and the client
would hold stale pixels until the scrub came past. The master
plan's phase 1 section asks only whether the regions are real.
That is not sufficient, and decision 3 below says what to measure
instead.

**The persistence trap is real, and the master plan states it
slightly too strongly.** The plan says `persist_mode` and
`restore_token` "go on `RemoteDesktop.SelectDevices`, not on
`ScreenCast.SelectSources`". `ashpd` 0.14.3 exposes
`set_persist_mode` and `set_restore_token` on *both*
`remote_desktop::SelectDevicesOptions` and
`screencast::SelectSourcesOptions`, so as written the sentence
invites a reader to conclude the plan is wrong. It is not: the
refusal is specific to a remote-desktop session. The string
`Remote desktop sessions cannot persist` sits in
`/usr/libexec/xdg-desktop-portal` immediately beside
`Can only select sources before starting` and the
`SCREEN_CAST_SESSION_STATE_SELECTING_SOURCES` assertion, which is
the `SelectSources` path. So a ScreenCast-only session persists
through `SelectSources`, a RemoteDesktop session persists through
`SelectDevices`, and a combined session that asks on the wrong
one is refused. The plan has been reworded to say that, with the
string as its evidence. Which call restores a *combined* session
is still unverified and is a spike item.

**`restore_token` is not in the GNOME backend binary.** The plan
says "both binaries carry `persist_mode` and `restore_token`".
`strings /usr/libexec/xdg-desktop-portal-gnome` has
`persist_mode` but zero hits for `restore_token`; the frontend
has two. Token handling appears to live in the frontend, which is
consistent with the frontend string
`Replacing 'restore_token' with portal-specific data`. Corrected.

**Host package versions: one is wrong.** Everything in the plan's
table held on 2026-12-22 except `wireplumber`, which is
**0.5.8-2**, not 1.4.2-1 -- the plan grouped it with `pipewire`
and `pipewire-pulse`, which are both 1.4.2-1.
`xdg-desktop-portal-gnome` is 48.0-2 where the plan says 48.0.
`mutter` is still not installed, with candidate 48.7-0+deb13u1
from `trixie/main`. `gnome-shell` 48.7-0+deb13u2,
`libmutter-16-0` 48.7-0+deb13u1, `xdg-desktop-portal` 1.20.3+ds-1,
`libei1`/`libeis1` 1.3.901-1, `gnome-remote-desktop` 48.1-4 and
`libpulse0` 17.0+dfsg1-2+b1 are all as recorded. No compositor
but GNOME is installed.

**There is still no Wayland session, and the console candidate
may be harder to reach than the plan assumes.**
`XDG_SESSION_TYPE`, `WAYLAND_DISPLAY` and `XDG_CURRENT_DESKTOP`
are all unset and `DISPLAY` is `:20.0`. `loginctl list-sessions`
shows five sessions, of which the only one on `seat0` is `c1`,
the lightdm greeter, `Type=x11`. The rest are manager sessions
and one `sshd` tty. `/usr/share/wayland-sessions/` offers
`gnome-wayland`, `gnome`, `gnome-classic-wayland`,
`gnome-classic` and `xfce-wayland`, so a GNOME Wayland session is
selectable at login -- but selecting it means logging in at
`seat0`, and Mikal reaches this host over XRDP and the Kasm web
interface, which give him the xrdp X display `:20` and not
`seat0`'s console. Whether he can drive a seat0 login at all is a
question for him, and open question 9 below records it, because
if the answer is no then the console candidate is untestable and
the product question phase 2 has to answer is pre-decided by what
can be measured rather than by what is wanted.

**The portal exports none of the interfaces this phase needs,
today.** `gdbus introspect --session --dest
org.freedesktop.portal.Desktop` succeeds and lists Inhibit,
Location, Account, Notification, Print, Settings, GameMode and
OpenURI -- and **no ScreenCast, RemoteDesktop, Clipboard or
InputCapture at all**, because the frontend exports those only
when a backend serves them and `xdg-desktop-portal-gnome` is not
running. It is not running because no GNOME session exists for it
to serve; its unit is `static` and unloaded, and the
`gnome;gtk` preference in
`/usr/share/xdg-desktop-portal/gnome-portals.conf` applies only
when `XDG_CURRENT_DESKTOP=GNOME`, which is unset. So
`AvailableDeviceTypes` and `AvailableSourceTypes` could not be
read, and no part of the portal path can be exercised until gate
1 or gate 2 is opened. This is the strongest argument for
decision 2's ordering.

**`grdctl` is RDP-only, as the plan says, and the headless unit
is one command away.** Its subcommands are `rdp` (with
`set-port`, `enable`, `disable`, `set-tls-cert`, `set-tls-key`,
`set-credentials`, `clear-credentials`, `enable-view-only`,
`disable-view-only`, `enable-port-negotiation`,
`disable-port-negotiation`) and `status`, with options
`--headless`, `--system` and `--help`. There is no VNC
subcommand. The three user units --
`gnome-remote-desktop.service`,
`gnome-remote-desktop-headless.service` and
`gnome-remote-desktop-handover.service` -- are all `disabled`
with preset `enabled`. The `--headless` option and the
`-headless` and `-handover` units together make a headless
session plausible; nothing was started to confirm it.

**The GNOME backend does implement the interfaces.** The
installed `gnome.portal` file lists `Clipboard`, `InputCapture`,
`RemoteDesktop`, `ScreenCast` and `GlobalShortcuts` among its
impl interfaces, and `strings` on the backend binary confirms
`org.freedesktop.impl.portal.Clipboard` with `RequestClipboard`,
`SelectionWrite` and `SelectionWriteDone`, and one hit each for
`RecordMonitor`, `RecordVirtual` and `RecordWindow`. The
frontend carries the full `org.freedesktop.portal.Clipboard`
surface. So the master plan's first and third findings hold.

**The crates are better than the plan hoped in two cases and
worse in one.** `ashpd` 0.14.3 (2026-11-21) is pure Rust with no
build-dependencies: zbus 6, serde, bitflags, futures-util,
getrandom, with `remote_desktop`, `screencast`, `clipboard` and
`pipewire` as separate features and `tokio` as the default
runtime. Its `RemoteDesktop` exposes `create_session`,
`select_devices`, `start`, `connect_to_eis` (which needs portal
RemoteDesktop v2 and is valid only after `start`),
`available_device_types` and the `notify_*` input methods, and it
implements `IsClipboardSession`. `reis` 0.7.1 is a pure-Rust
libei/libeis implementation with no `-sys` crate and no build
script, depending only on rustix, enumflags2, log and optional
async runtimes -- so **libei needs no C library at build or run
time**, and `libei1`/`libeis1` being installed is irrelevant if
`reis` is chosen. ashpd dev-depends on `pipewire ^0.10` and
`reis ^0.7` together, which is evidence the combination works.
The bad case is PipeWire: `pipewire` 0.10.1 pulls `libspa-sys`,
whose build-dependencies are `bindgen ^0.72`, `cc` and
`system-deps ^7`, so it needs libpipewire and libspa headers plus
libclang **at build time** and links rather than dlopens. No
pure-Rust or runtime-loaded PipeWire crate was found. That
collides with andris's dependency discipline -- `libpulse` is
dlopened through `libloading` precisely to avoid this
(`andris/src/platform/pulse/ffi.rs:1-8`) -- and decision 1
separates the spike's answer to it from the backend's.

**No working Rust example of the full path was found.** The best
lead is `bilelmoussaoui/ashpd`, whose `examples/` directory was
not retrievable; its dev-dependency set is the only evidence that
portal plus PipeWire plus libei has been done in Rust.

**On andris's own tree, the master plan's claims are accurate,
with four stale numbers.** Verified true: the crate really is at
`andris/src/` (the repo root holds a workspace `Cargo.toml` with
`members = ["andris"]`), so every path in the plan is right; the
seven traits sit at `platform/mod.rs:579` (`DisplayGeometry`),
`:594` (`ScreenSource`), `:620` (`InputSink`), `:672`
(`CursorSource`), `:694` (`DisplayControl`), `:723` (`Clipboard`)
and `:853` (`AudioSource`), bundled by `Platform` at `:865-880`;
`CursorReceiver` is `watch::Receiver<Option<Arc<CursorShape>>>`
(`:669`); `Resize::{Applied, Unchanged, Refused}` is at
`:681-691` and the qemu backend always refuses
(`platform/qemu/mod.rs:561-566`); `clipboard` and `audio` are
`Option` at `:870` and `:873`; `Clipboard` really is a lease,
with `changes()`, `follow()`, `unfollow()` and `set()` at
`:731-768` and `ClipboardLease::take`/`Drop` at `:779-795`;
`libpulse` really is dlopened, not linked
(`platform/pulse/ffi.rs:35`); `andris/src/server/` really is
backend-agnostic, with no x11rb reference anywhere under it; set-1
scancodes really are decoded to evdev before the seam
(`server/keymap.rs:1`, `ARCHITECTURE.md:30`); and
`scripts/e2e.sh` really does drive ryll against andris on Xvfb,
through `make e2e` (`Makefile:324-330`) in a merge-tier CI job.

The four stale numbers, all corrected in the master plan:
`platform/damage.rs` is **1,491** lines, not 1,296;
`x11/clipboard.rs` is **1,518**, not 1,509; the qemu backend is
**4,628** lines excluding its tests and 5,373 including them, not
4,554; and it implements **five** of the seven traits, not four
-- though one of the five, `DisplayControl`, only ever refuses,
which is presumably what "four" meant.

Two things the survey adds about the tree that the phase plan
needs. First, a new backend must also feed `Platform`'s
`gone: GoneSignal` (`platform/mod.rs:875`, sender at `:527`),
which the master plan's trait table does not mention -- not
phase 1's problem, but phase 3's, and it is recorded here so it
is not discovered then. Second, the backend-feeding damage API is
`DamageHub` (`damage.rs:653`) with `damage(&[Rectangle])` at
`:697` and `damage_with_changed(damaged, changed)` at `:707`,
the latter being flow control's heat-counting entry point: the
qemu backend diffs pixels and passes both, X11 counts events and
passes damage undiffed. That distinction is exactly the one a
Wayland backend will have to make, and it is what makes the
soundness measurement in decision 3 the measurement that matters.

**One premise of a later phase is not met.** The X11 cargo feature
seam does not exist. `platform/mod.rs:66` has `pub mod x11;`
unconditionally, `x11rb` is a non-optional dependency
(`andris/Cargo.toml:56`), and the only feature is `qemu`.
PLAN-cross-platform phase 1 was planned but its code never landed
-- PR #173 merged its four planning commits and nothing else --
so the master plan's phase 6, which says it mirrors whatever that
phase establishes, has nothing to mirror yet. This phase does not
depend on it: a spike outside the workspace needs no cargo
feature. Recorded so phase 6 is not planned against a seam that
is not there.

## Mission and problem statement

Answer the master plan's open questions 1 to 6 with a running
program, on the dogfood host, against as many of the three
session sources as Mikal's gates allow, and write the answers
down in `docs/` with their provenance.

The problem is not writing the program. `ashpd` and `reis` are
pure Rust, the portal handshake is documented, and the qemu
backend is a working precedent for a D-Bus client that maps a
file descriptor and reads pixels out of it. The problem is three
things that make a spike easy to get wrong:

1. **The host has no Wayland session**, so nothing can be
   exercised until Mikal opens a gate, and the gates differ
   enormously in cost: one `systemctl --user enable` for the
   headless unit, an `apt install` for mutter, a seat login he
   may not be able to perform at all for the console session, and
   a reboot for the token question.
2. **The interesting answer is the one that confirms the
   planner.** Both the master plan and this one expect
   whole-screen damage on a physical monitor and real damage on a
   virtual one. A spike handed that expectation will find it. The
   mitigation is to predict from Mutter's source first, then
   measure, and to report prediction and result as two separate
   claims.
3. **The right measurement is not the obvious one.** Asking
   whether the reported regions are "real" catches coarse damage
   and misses omitted damage, and omitted damage is the one that
   would ship stale pixels to a client.

## Open questions

The master plan's open questions 1 to 6 are this phase's subject
and are not repeated here. Three questions the survey added:

9. **Can Mikal log into a GNOME Wayland session at `seat0` at
   all?** He reaches this host over XRDP and Kasm, which serve
   the xrdp X display. If the console candidate cannot be tried,
   phase 2's product question is decided by what was measurable
   rather than by what is wanted, and the findings document has
   to say so in those words. Gate 1 is where this is answered.
10. **Does a combined RemoteDesktop + ScreenCast session restore
    through `SelectDevices` alone, or does the ScreenCast half
    need its own token?** The frontend refuses `persist_mode` on
    `SelectSources` for a remote-desktop session, and `ashpd`
    offers the options on both. What a restore actually replays
    is unverified. Step 1d answers it.
11. **Is `SPA_META_VideoDamage` sound, not merely coarse?** New,
    and the reason decision 3 exists. If regions are omitted, a
    Wayland backend can never feed `DamageHub::damage` directly
    and must always diff, which changes phase 3's shape and
    phase 2's verdict independently of #4380.

## Decisions

**1. The spike is a crate at `scripts/wayland-spike/`, outside
the cargo workspace, and it merges.** The master plan allows the
spike's code to be throwaway. It should not be. Phase 3 has to
perform the same portal handshake against the same compositor,
and throwing the handshake away means paying for it twice; worse,
the findings document becomes unfalsifiable, because no reader
can re-run what produced it. So the spike merges with the
findings, with a README saying how to run it.

Outside the workspace is the price of that. The root
`Cargo.toml`'s `members = ["andris"]` is not extended, the spike
has its own `Cargo.lock`, and nothing it depends on can reach
`andris/Cargo.toml`, the default build, `make test` or the
published wheel. This is the decision a reviewer is most likely
to argue with, and the argument against it is real: a crate in
the tree that CI never builds is a crate that rots. The answer is
that it rots *visibly* -- phase 3 is its only consumer and will
find it broken immediately -- whereas a spike in a scratchpad
rots invisibly and takes the provenance of the findings with it.
If phase 2's verdict is to decline, the push-audit phase deletes
`scripts/wayland-spike/` and the findings document stays. That
deletion is cheap; re-deriving the handshake is not.

**2. The spike takes the `pipewire` crate, and the dependency
question is phase 3's, stated but not answered here.** `pipewire`
0.10 needs libpipewire and libspa headers, `cc`, `system-deps`
and libclang at build time, which is exactly the shape andris
avoids by dlopening `libpulse`. For a spike that is the right
trade anyway: the question is whether damage metadata arrives,
and reimplementing the PipeWire native protocol to find out would
cost more than the whole phase. Because the spike is out of the
workspace, taking it costs andris's own dependency discipline
nothing.

What phase 3 does instead is a real decision and this phase does
not make it. It records the three options with what the spike
learned about each: accept `pipewire-sys` behind the Wayland
cargo feature and add the headers to the devcontainer and the
build images; speak the PipeWire native protocol directly, which
is a large amount of work for a protocol with no stability
promise; or dlopen `libpipewire` through `libloading` as the
pulse backend does, which the survey found nobody has packaged
and which the spike is in the best position to judge the
feasibility of. Step 1g writes that section, because the
sub-agent that built the thing knows which of the three is least
bad.

**3. The damage measurement is a soundness test, not a coarseness
test, and it reports three numbers per session source.** This is
the substantive change to the master plan's phase 1 section. For
a single-window change on an otherwise still desktop, the spike
reports:

- **Arrival**: did `SPA_META_VideoDamage` appear on the buffer at
  all, on how many of N buffers.
- **Coarseness**: the ratio of reported damage area to screen
  area. The master plan's question. A ratio at or near 1.0 on a
  single-window change is #4380.
- **Soundness**: the count of 64x64 tiles whose pixels changed
  between consecutive buffers but which lie **outside** every
  reported damage rectangle. This is the number that decides
  whether a Wayland backend may trust damage at all, and it is
  zero or it is a correctness bug. 64x64 is chosen to match
  FreeRDP's workaround so the numbers are comparable, and because
  andris's own encoder works in tiles.

A full-frame compare is needed to compute soundness, which the
spike must do anyway to compute it, so this costs the spike
almost nothing and it is the single most valuable number the
phase can produce. If soundness is non-zero, say so loudly: it
makes #4380 a secondary concern.

**4. Mutter's source is read before anything is measured.** Step
1a fetches the `mutter` source package for the installed 48.7 and
answers, from the code, whether the physical-monitor path passes
`NULL` where the virtual path passes `redraw_clip`. It needs no
gate, changes nothing on the host, and makes every later
measurement interpretable: a whole-screen result on a physical
monitor is then a confirmed prediction rather than a possible bug
in the spike's own metadata parsing, which is the most likely way
this phase produces a wrong answer. It also gives phase 2
something #4380 does not: a statement about the version actually
installed.

**5. Session sources are tried cheapest-gate-first, and the
console session is still tried.** The first source this plan named,
`gnome-remote-desktop-headless` (gate 2, one `systemctl --user
enable`), is not a session source at all: it is a client of Mutter's
private ScreenCast interface, which is what the findings establish.
What everything was measured against instead is a headless
`gnome-shell --virtual-monitor` session, with `gnome-remote-desktop`
run as a *viewer* so that the operator could answer the consent
dialog. The remaining order is the console GNOME Wayland session
(gate 1), then `mutter --headless --virtual-monitor` (gate 3, an
`apt install`).

Cost is not the only reason for that order. Nothing of the portal
path can be exercised until *some* session exists, so the cheapest
gate to open is also the one that unblocks all five questions, and
is therefore where the spike itself gets debugged.

The console session is not skipped if headless works, because it
is the only candidate that answers the product question -- it is
the one where andris shares the desktop Mikal is logged into --
and because #4380 says it is the case that fails. A finding that
only tested the configuration expected to work would be worth
much less. If open question 9 turns out to mean it cannot be
tried, that is itself the finding, and it is recorded as a gate
that could not be opened rather than a question that was
dropped.

**6. `mutter --headless` is tried last and may be dropped.** It
is a third virtual-monitor source, so if the headless unit
already gave a virtual-monitor answer it adds a data point rather
than an answer, and it costs a package installation on the
operator's machine. The step is written and gated; if gate 3 is
refused or the budget is spent, the findings document records it
as not tried with that reason, which the master plan's success
criteria explicitly permit.

**7. The findings live in one page, `docs/wayland.md`, which
phase 2 appends its verdict to.** Not a second page, and not
under `docs/performance/`: this is feasibility, not a
measurement baseline, even though it contains measurements. One
page means no fact about Wayland is stated differently in two
places, which is the done-criterion that matters. The page is
registered with a bullet in `docs/index.md`'s Documentation Index
list. `README.md:24` and `docs/reading-guide.md:85`, which both
say andris does not support Wayland, are **not** changed by this
phase: they are still true, and they change when a backend
ships, not when a spike runs.

**8. The restore-token question is split across a reboot, and the
reboot is the last thing the phase does.** Step 1d answers the
process-restart half, which needs no gate beyond the session
itself, and leaves a stored token behind. Step 1e is the reboot
half, which needs gate 4 and can only be done when Mikal is ready
to lose whatever is on his desktop. Splitting it means a refused
or deferred reboot costs the phase one row of the table rather
than the whole question.

## Execution

Each step is one commit. Steps 1d to 1f produce no code and
commit only to the findings notes they leave for 1g; where a
gate is refused, the step still commits the row saying so.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | high | opus | none | **Predict the damage behaviour from Mutter's source, before anything is measured.** Fetch the source for the *installed* mutter, 48.7-0+deb13u1, with `apt-get source mutter` into a new empty directory under the scratchpad (the host has `deb-src` or you add it only for this; do not install anything). Answer one question from the code: on the screen-cast recording path, does the physical-monitor source pass `NULL` where the virtual-monitor source passes `redraw_clip`? A DeskQuest pull request claims exactly that for GNOME 48 and it is the mechanism that would explain Mutter issue #4380. Start from `src/backends/meta-screen-cast-*.c` and the `record_to_buffer` / `record_follow_up` family, and find where `SPA_META_VideoDamage` metadata is populated -- grep for `VideoDamage`, `spa_meta_region`, `redraw_clip`. Report: the function names and file:line for both the monitor and the virtual paths, what each passes, and therefore what damage a client should expect from each. If the code says something other than the DeskQuest claim, say so plainly -- that is a more valuable finding than confirming it. Write the answer into `docs/wayland.md` under a heading "What Mutter's source says", marked as a source reading and not a measurement, naming the package version and the date. Change nothing else; touch no file under `andris/`. |
| 1b | xhigh | opus | worktree | **Build the spike: portal session, PipeWire stream, and the three damage numbers.** Create a new crate at `scripts/wayland-spike/` that is NOT a workspace member -- do not touch the root `Cargo.toml`'s `members = ["andris"]`, do not touch `andris/Cargo.toml`, and let the spike have its own `Cargo.lock`. Dependencies: `ashpd` 0.14 with features `remote_desktop,screencast,clipboard` (pure Rust, zbus 6 based), and `pipewire` 0.10. Cargo must not run on the host: add a `Dockerfile` beside the crate that builds it in a Debian 13 image with libpipewire-0.3-dev, libspa-0.2-dev, libclang and pkg-config, and a `build.sh` that runs the build in that image and drops the binary beside the crate -- do NOT change `.devcontainer/` or anything `make` uses, because that would reach the default build and CI. The resulting binary runs on the host, which is allowed; only cargo is not. What it must do, as `wayland-spike capture --frames N`: open an `org.freedesktop.portal.RemoteDesktop` session, `SelectDevices` on it, `SelectSources` on the ScreenCast side of the *same* session, `Start`, then `OpenPipeWireRemote` and consume the stream. For each buffer: read the `SPA_META_VideoDamage` metadata if present, and copy the pixels into a framebuffer of your own. Then report, as JSON on stdout and a human summary on stderr, the three numbers decision 3 defines -- arrival (on how many of N buffers metadata was present), coarseness (reported damage area over screen area), and **soundness** (the count of 64x64 tiles that differ from the previous buffer but lie outside every reported damage rectangle). Soundness is the point of the whole program: get the rectangle-to-tile containment arithmetic right, handle a buffer with no metadata as "whole screen reported", and handle stride and format properly rather than assuming tightly packed BGRx. The portal exports no ScreenCast or RemoteDesktop interface on this host today, so you CANNOT run this: it must compile, and it must fail with a clear diagnostic naming the missing interface rather than a panic. Do not start a session, enable a unit, install a package or touch Mikal's desktop -- those are gated and not yours. For a D-Bus-client precedent in this repo read `andris/src/platform/qemu/mod.rs:159-172` (a thread running `zbus::block_on`) and `qemu/shm.rs` (an mmap'd fd read in rows); for the tile and rectangle vocabulary read `andris/src/platform/damage.rs:55` (`Rectangle`) and `:203` (`Region`). Write a README.md in the crate saying how to build and run it. |
| 1c | high | opus | worktree | **Extend the spike to the other four questions.** Same crate, new subcommands, no new workspace entanglement. (i) `input`: after `Start`, call `ConnectToEIS` and drive the returned fd with `reis` 0.7 (pure Rust, no C libei needed) to inject a key and a pointer motion, and then establish whether the **lock key state can be read back** -- andris's `InputSink::lock_state` (`andris/src/platform/mod.rs:639`) must *read* the desktop's caps, num and scroll, `server/inputs.rs:86` reads it at channel init and `:462-473` runs a reconcile loop against it, so a backend with no read path breaks both. It is not obvious libei offers a read path at all; if it does not, say so explicitly and do not improvise -- that answer is what the phase needs. (ii) `clipboard`: `RequestClipboard` *before* `Start`, then a round trip of UTF-8 text in both directions, `SetSelection`/`SelectionWrite` outward and `SelectionOwnerChanged`/`SelectionRead`/`SelectionTransfer` inward. Andris's `Clipboard` trait is text-only (`Arc<str>`, `platform/mod.rs:723-768`), so do not chase other MIME types. (iii) `cursor`: request cursor metadata on the ScreenCast side and report whether a usable bitmap **and hotspot** arrive; compare against what `CursorShape` (`platform/mod.rs:446`) needs, reading its fields rather than assuming them. (iv) `persist`: `SelectDevices` with `persist_mode = 2`, store the returned token to a file, and on a later run replay it -- this is the half that answers whether a *combined* RemoteDesktop+ScreenCast session restores through `SelectDevices` alone or wants a second token for the ScreenCast half (open question 10). Note the trap: the frontend refuses `persist_mode` on `ScreenCast.SelectSources` for a remote-desktop session -- the string `Remote desktop sessions cannot persist` is in `/usr/libexec/xdg-desktop-portal` on the SelectSources path -- even though `ashpd` offers the option on both. As with 1b you cannot run any of this today; it must compile and fail cleanly. Change nothing under `andris/`, start no session, install nothing. |
| 1d | high | opus | none | **Run everything against a headless `gnome-shell --virtual-monitor` session, with `gnome-remote-desktop` as a viewer so the operator can answer the consent dialog** (`gnome-remote-desktop-headless.service` is not a session source). Run every subcommand from 1b and 1c against that session and record the results: the three damage numbers for a single-window change on an otherwise still desktop, input injection, lock-state readback, the clipboard round trip, cursor metadata, and the token stored and replayed **across a restart of the spike process** (not across a reboot -- that is 1e). Compare the damage numbers against step 1a's prediction and report agreement or disagreement as a finding in its own right; a disagreement means either the prediction or the measurement is wrong and you must say which you believe and why. Record every version (`gnome-remote-desktop`, `libmutter-16-0`, `xdg-desktop-portal`, `xdg-desktop-portal-gnome`, `pipewire`) and the date with each result, because the findings document is required to name them. If something does not work, the finding is what did not work and what the error was -- do not work around a failure by changing the session source, which is a different row of the table. Leave your notes in `docs/wayland.md` under a per-source heading; 1g shapes them. |
| 1e | medium | sonnet | none | **GATE 4 first: the reboot half of the token question.** The management session asks Mikal to reboot and tells you when the host is back; you do not reboot anything. Before the reboot, confirm a token from 1d is stored on disk and note where. After it, bring the session source back up (report anything that does not come back by itself -- it is part of the answer) and replay the stored token. Report one thing precisely: did a consent dialog appear, or did the session restore silently? That is the whole question. Record the versions and the date, add the row to `docs/wayland.md`, and change nothing else. If the reboot does not happen in this phase, write the row as not answered, naming gate 4 as the reason, and stop -- the master plan's success criteria allow a question to be recorded as dropped with its reason, and a guessed answer here would be worse than none. |
| 1f | high | opus | none | **GATES 1 and 3: the other two session sources.** Two independent attempts, each gated, each recorded separately, and neither started before the management session says the gate is open. (i) Gate 1, a console GNOME Wayland session at `seat0`: this is the physical-monitor case, the one #4380 says fails, and the only candidate where andris would share the desktop Mikal is actually logged into. It may be impossible to arrange -- he reaches this host over XRDP and Kasm, which serve the xrdp X display `:20`, not `seat0`'s console, and `loginctl` shows only the lightdm greeter on `seat0`. If it cannot be arranged, record that as a gate that could not be opened, with what was tried, and say plainly in the findings that the physical-monitor case is therefore untested -- do not substitute a different configuration and call it the console case. (ii) Gate 3, `mutter --headless --virtual-monitor`, which needs `apt install mutter` (candidate 48.7-0+deb13u1, `trixie/main`); a third virtual-monitor source, so expect it to add a data point rather than an answer, and drop it without regret if the budget is spent. For whichever sources you do reach, run the `capture` subcommand and record the three damage numbers plus the versions and date; the other four questions only need re-running where they plausibly differ by source, and say which you judged not to. |
| 1g | high | opus | none | **Write `docs/wayland.md` into its finished shape and register it.** You are the agent that built and ran the spike, so you are the one who knows which claims are solid. Shape the per-step notes into one page with: a table of the three damage numbers per session source; a section per open question 1 to 6, each naming the program run, the versions and the date; a row for every gate that was not opened, naming the gate; and a section recording what is still unverified, including that Mutter #4380 itself was read from search results rather than from `gitlab.gnome.org`, which answers automated fetches with HTTP 406. Separate "what Mutter's source predicts" from "what the spike measured" -- the reader must be able to see where they agreed. Then write the section decision 2 defers to you: the PipeWire dependency options for phase 3 -- accept `pipewire-sys` with its build-time headers behind the Wayland feature, speak the native protocol, or dlopen `libpipewire` the way `andris/src/platform/pulse/ffi.rs` dlopens `libpulse-simple.so.0` -- and your judgement, from having used the crate, of which is least bad and what it would cost. Register the page with a bullet in the Documentation Index list of `docs/index.md`, in that list's existing `- [Title](/components/andris/plans/file/) - description` form. Do NOT change `README.md:24` or `docs/reading-guide.md:85`, which say andris does not support Wayland: they remain true until a backend ships. Do not write a verdict or a session-source recommendation -- those are phase 2's, and this phase producing one would pre-empt the decision that needs Mikal. |

## Risks and mitigations

**The spike confirms what the planner already believed.** Both
this plan and the master plan expect whole-screen damage on a
physical monitor and real damage on a virtual one, and a
sub-agent handed that expectation will tend to find it. Mitigated
by decision 4: step 1a predicts from Mutter's source before any
measurement, and step 1d must report agreement or disagreement
with that prediction as a finding. The management session checks
that a result contradicting 1a is reported as a contradiction
rather than smoothed over, and that no number in the document
lacks a command and a date beside it.

**The spike mis-parses the metadata and reports whole-screen
damage that was never sent.** The most likely way this phase
produces a confidently wrong answer, because the expected result
and the bug look identical. Mitigated three ways: 1a's source
reading says what should arrive; the arrival number is reported
separately from coarseness, so "no metadata at all" cannot be
confused with "metadata saying everything changed"; and the
soundness computation requires a correct full-frame compare,
which is a second, independent reading of the same pixels. The
management session reads the containment arithmetic itself.

**Damage turns out to be unsound rather than coarse.** Not a risk
to the phase -- it is a possible finding -- but a risk to the
plan, because it would mean a Wayland backend can never trust
`SPA_META_VideoDamage` and must diff every frame regardless of
#4380. Mitigated by measuring it at all, which the master plan
did not ask for. If the number is non-zero, step 1g reports it
above the coarseness result, and phase 2 inherits a different
question.

**A gate is refused or cannot be opened, and the phase quietly
substitutes something else.** The console session is the exposed
one: it is the case that matters for the product question and may
be unreachable. Mitigated by the briefs for 1d, 1e and 1f all
saying that a refused gate is recorded as a refused gate, and by
a done-criterion that every untried source has a row naming its
gate. The management session rejects a findings document whose
table has no row for an untried source.

**A sub-agent changes the host to get unblocked.** Enabling the
unit, installing mutter, starting a session or rebooting are all
one command away and all gated. Mitigated by the Prompt and every
affected brief saying so, by the master plan's review checklist
item about the host's package set, and by the management session
opening each gate itself rather than delegating it.

**The spike's dependencies reach the default build.** `pipewire`
0.10 would pull build-time C headers and libclang into andris's
dependency tree if the crate were a workspace member. Mitigated
by decision 1 keeping it out of the workspace and by a
done-criterion that diffs `andris/Cargo.toml`, the root
`Cargo.toml` and `Cargo.lock` against `develop` and requires them
unchanged.

**The spike rots.** A crate CI never builds will stop compiling.
Accepted rather than mitigated, with the reasoning in decision 1:
phase 3 is its only consumer and finds it immediately, and the
push audit deletes it if the verdict is to decline.

## Definition of done

- [x] `docs/wayland.md` exists and is linked from the
      Documentation Index list in `docs/index.md`.
- [x] For each of the master plan's open questions 1 to 6, that
      page contains an answer naming the program that was run,
      the package versions it ran against, and the date -- or
      states the question was not answered and names what stopped
      it, which is a gate where one was not opened and otherwise
      the reason there was. Two are of the second kind: the reboot
      half of the token question, stopped by gate 4 and tracked
      outside the repository, and the clipboard round trip, which
      no gate blocks -- `RequestClipboard` is refused with
      `Invalid state`, and the one guard a source reading leaves
      standing needs a consent to test.
- [x] For every session source that was tried, the page reports
      all three numbers from decision 3: arrival (buffers with
      metadata, out of N), coarseness (damage area over screen
      area for a single-window change), and soundness (count of
      changed 64x64 tiles outside all reported damage).
- [x] For every session source that was **not** tried, the page
      has a row naming what stopped it and why: the gate where one
      was not opened, and otherwise the reason there was. The
      physical monitor is stopped by a gate; `--source window` is
      stopped by the consent each pick from the portal's own
      picker costs, against a source reading that predicts the
      monitor row's answer.
- [x] The page states, separately and in a way a reader can
      compare, what Mutter's 48.7 source predicts and what the
      spike measured.
- [x] Every claim in the page that came from an issue tracker or
      a search result is marked as such, including #4380 itself.
- [x] `scripts/wayland-spike/` is not a workspace member:
      `grep -c wayland-spike Cargo.toml` prints `0`.
- [x] `git diff develop -- Cargo.toml Cargo.lock andris/Cargo.toml`
      is empty.
- [x] `git diff develop -- andris/ .devcontainer/` is empty: this
      phase changes no andris source and no build image used by
      `make`.
- [x] The one gating file outside those paths that this phase does
      change is `.pre-commit-config.yaml`, where `rust-check` gains
      `exclude: ^scripts/wayland-spike/`. The hook runs `make lint`
      over the workspace, which this crate is not in, so without the
      exclude every commit touching a `.rs` file here would fail.
      `scripts/wayland-spike/build.sh` is what checks the crate, and
      `scripts/wayland-spike/README.md` says so.
- [x] `make lint` and `make test` report the same results as they
      do on `develop`, and the default `make test` reports the
      same test count.
- [x] `pre-commit run --all-files` passes.
- [x] `README.md` and `docs/reading-guide.md` still say andris
      does not support Wayland.
- [x] The page contains no verdict and no session-source
      recommendation; both are phase 2's.
- [x] `scripts/wayland-spike/README.md` says how to build the
      spike in Docker and how to run each subcommand, and a
      reader following it can reproduce a number in the findings
      page.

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

!!! note "In this project"

    One thing is this phase's alone: the management session opens
    every gate itself. A sub-agent is never asked to start a
    session, enable a unit, install a package or reboot, and a
    step that needs one does not begin until Mikal has said yes
    to that specific gate at that specific time. The spike's code
    steps (1a to 1c) are written in a worktree and cannot run at
    all today; the measuring steps (1d to 1f) run on the host
    because the host is the subject, and they run a binary rather
    than cargo.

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

The master plan allots this phase high planning effort, "because
it carries the two questions that can quietly be answered wrong",
and it was planned at high effort. Reviewing it needs high effort
too, which is unusual: the step briefs are not inventories, the
soundness measurement in decision 3 is a change to what the
master plan asked for, and decision 1 overrides the master plan's
permission for the spike to be throwaway. Those three are what a
reviewer should spend their attention on.

### Step-level guidance

<!-- shared-block: subagent-step-guidance v1 -->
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

Two things to watch across every step of this phase. First, a
sub-agent asked to make something work will reach for the
shortest path, and here the shortest paths all run through the
host: enabling a unit, installing a package, starting a session.
Every one of those is a gate. Second, a sub-agent asked a
question it could not answer by running a program will answer it
from documentation and present the two in the same voice. The
briefs ask for the program, the versions and the date for exactly
this reason, and a finding without those three is not a finding.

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

Six of the seven steps get opus, which is heavier than this
project's phases usually need, and the reason is uniform: every
step of this phase produces a *claim about the world* rather than
a change to code, and a wrong claim here is expensive to detect
later and would be inherited by phase 2's verdict. 1b is xhigh
because it is unfamiliar APIs, a correctness-critical containment
computation and a Docker build in one step, carried end to end.
Only 1e is sonnet: after the reboot it replays a stored token and
reports whether a dialog appeared, which is a near-complete
instruction with one observation at the end of it.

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

The master plan's own additional checks apply, in particular that
a verdict names what was run on what version on what date, that a
claim marked unverified is either verified or still marked, and
that nothing was done to Mikal's desktop or the host's package
set without a gate.

For this phase specifically:

- [ ] The containment arithmetic in the soundness computation was
      read by the management session, not taken on trust. It is
      the number the phase exists to produce and the one a bug
      would silently zero.
- [ ] Arrival, coarseness and soundness are three separate
      numbers in the output. A document that collapses them has
      lost the distinction between "no metadata" and "metadata
      saying everything changed".
- [ ] Every gate that was opened was opened by the management
      session after Mikal said yes to that gate, and the findings
      page records which gates were opened and when.
- [ ] No source was quietly substituted for another. A row for
      the console session that describes a virtual-monitor
      session has gone wrong.
- [ ] The spike did not become a workspace member and nothing it
      needs appears in `andris/Cargo.toml`, the root
      `Cargo.toml`, `Cargo.lock` or `.devcontainer/`.
- [ ] No code was translated from `gnome-remote-desktop`,
      FreeRDP, TigerVNC or Mutter. Reading Mutter's source in
      step 1a is reading for behaviour, as the project does with
      spice-server; the spike's code is andris's own.
- [ ] Step 1a's prediction and step 1d's measurement are both in
      the document and a reader can see whether they agreed.

## Administration and logistics

### Success criteria

This phase is done when the master plan's open questions 1 to 6
each have an answer in `docs/wayland.md` naming the program, the
versions and the date -- or a recorded reason, naming a gate,
for not having one -- and when the three damage numbers exist for
every session source that was reached.

It is **not** done by producing a verdict, and a document
containing one has overrun into phase 2. The distinction matters
more than it looks: the verdict depends on a product question
(whether andris should serve a parallel headless desktop at all)
that belongs to Mikal, and a phase that answers it in passing
takes that decision away from him.

Two outcomes are both complete. If the spike captures real
pixels with sound, fine-grained damage, the phase hands phase 2 a
straightforward recommendation. If it finds whole-screen or
unsound damage, or a consent dialog after every reboot, the phase
hands phase 2 the material for a refusal -- which the master plan
is explicit is a deliverable and not a failure.

### Documentation index maintenance

`docs/wayland.md` is new and is registered with a bullet in the
Documentation Index list of [`../index.md`](/components/andris/index/), in that
list's existing `- [Title](/components/andris/plans/file/) - description` form. Phase 2
appends its verdict to the same page rather than adding a second
one.

This phase's own row in the master plan's Execution table and in
[`index.md`](/components/andris/plans/index/) is set to `In progress` by the planning
commit. Per the `plan-phase-landing` convention the row reaches
`Complete`, with its merge commit in the `Merged` cell, in the
first commit of phase 2 -- not in this phase's own pull request.

`docs/plans/order.yml` is not touched: it lists master plans
only.

### Future work

- **The PipeWire dependency decision**, written up by step 1g and
  taken by phase 3. Recorded here so that it is not rediscovered
  as a surprise when phase 3 is planned.
- **`Platform::gone` is missing from the master plan's trait
  table.** A backend must feed the `GoneSignal` at
  `andris/src/platform/mod.rs:875` through the `GoneSender` at
  `:527`, and the master plan's "seven things" table does not
  list it. Phase 3's concern; noted so it is not found late.
- **Phase 6 has no seam to mirror.** It says it mirrors whatever
  PLAN-cross-platform phase 1 establishes for cargo features, and
  that phase's code has not landed -- PR #173 merged only its
  planning commits. Either phase 6 waits for it or it builds the
  seam itself, and that is a question for whoever plans phase 6.
- **Reading `gitlab.gnome.org` from this host.** Both the HTML
  and API forms answer an automated fetch with HTTP 406, which
  cost this survey the primary source for the plan's central
  risk. Worth solving once rather than working around in every
  phase that touches a GNOME bug.

### Bugs fixed during this work

None expected. This phase writes no andris code, so it is not
positioned to fix an andris bug. Two upstream bugs are
load-bearing and are watched rather than fixed: Mutter #4380, and
the omission behaviour FreeRDP PR #14094 reports, which is
arguably a second Mutter bug and which this phase may be the
first to measure. If the soundness number is non-zero, filing
that upstream is worth considering -- and under this project's
rules filing it is Mikal's to do, not a step's.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work
you intend to do aligns with that plan.

The master plan's five gates all bear on this phase, and four of
them bear on it directly. None is implied by approval of this
plan, each needs Mikal's go-ahead at the time, and the management
session opens each one itself rather than delegating it:

| Gate | Needed by | What it costs him |
|---|---|---|
| 2. Enable `gnome-remote-desktop-headless.service` | 1d, and probably again in 1e | One `systemctl --user enable`; the cheapest gate, which is why 1d is first |
| 4. Reboot the host | 1e | Whatever is open on his desktop; the only honest answer to open question 4 |
| 1. A GNOME Wayland session at `seat0` | 1f | A login he may not be able to perform at all -- see open question 9 |
| 3. `apt install mutter` | 1f | A package on his machine, for a third virtual-monitor data point |
| 5. The verdict | Phase 2, not this phase | The product question; out of scope here |

Two further gates for this phase, beyond the master plan's:

- **Before step 1b is written**, agree the spike's shape: a crate
  at `scripts/wayland-spike/` outside the workspace, built in its
  own Docker image, that merges rather than being thrown away
  (decision 1). It is cheap to propose and expensive to redo once
  three steps have built on it, and it overrides the master
  plan's permission for the spike to be throwaway.
- **Before step 1d runs**, agree that the soundness measurement
  is what the phase reports (decision 3). It changes what the
  master plan asked for, and it is the number phase 2 will lean
  on hardest.
