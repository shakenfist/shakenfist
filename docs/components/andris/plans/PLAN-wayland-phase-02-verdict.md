# Wayland phase 2: the session source, and the verdict

Phase 2 of [`PLAN-wayland.md`](/components/andris/plans/PLAN-wayland/). Phase 1 merged as
9093e4c (#222); its findings are [`docs/wayland.md`](/components/andris/wayland/).

**Planning effort:** high. The master plan asks for high effort on
anything turning on a design decision, and this phase produces the
decision the whole plan exists to make -- including the product
question of whether andris on Wayland shares the operator's desktop
or serves a parallel one. The master plan's gate 5 reserves that
question for Mikal.

**Review effort:** the master plan specifies none for this phase.

## Scope

**In scope:**

- Opening gate 1, a GNOME Wayland login at `seat0`, and measuring
  the physical-monitor damage case that phase 1 left untested.
- Opening gate 4, a host reboot, and answering the half of open
  question 4 that phase 1 could not.
- A recommendation on the session source, with the product
  consequence stated plainly.
- The verdict: ship, decline, or ship with a named limitation --
  which is also the Wayland verdict
  [`PLAN-cross-platform.md`](/components/andris/plans/PLAN-cross-platform/) needs at its
  `:408-420` and `:503-507`.
- If the verdict is to decline, the written refusal in `docs/` with
  the condition that would reverse it.
- The consequence of the verdict for the Execution table, including
  renumbering phases 3 to 7 if the verdict removes any of them.
- Phase 1's four unanswered questions, named in the verdict as
  limitations rather than left in a "Still unverified" list.

**Out of scope, explicitly:**

- **Any code under `andris/`.** No backend, no trait
  implementation, no feature flag. The seam this plan will
  eventually need does not exist -- cross-platform phase 1's code
  never landed, #173 having merged only its four planning commits
  -- and creating it is phase 3's or that plan's, not this one's.
- **Fixing the clipboard `Invalid state`.** Phase 1 narrowed it to
  an untested frontend impl-version guard
  (`docs/wayland.md:626-695`). `Clipboard` is a declinable trait,
  so this bounds the product rather than blocking it; see decision
  4.
- **Fixing the cursor shape or lock-state gaps.** Phase 5's and
  phase 4's respectively. The lock-state gap is now recorded in the
  master plan's *Future work* because it outlives this phase.
- **Building a second cost instrument.** If step 2e runs, it uses
  `scripts/desktop-cost.sh`, which multi-client phase 4 landed.
- **A second compositor.** KDE and wlroots stay in *Future work*.

## What the survey found

Two agents checked this phase's premises against the tree at
`ba0a22d`. The headline: phase 2's own section made almost no
factual claims of its own and the few it made were true, but it
rested on a `## Situation` written before phase 1 ran, and that had
gone stale in ways that would have misdirected this phase. Every
correction below has been **made at its source** in
`PLAN-wayland.md` and `docs/plans/index.md` as part of this phase's
planning commit; they are listed here so a reader can check the
corrections rather than rediscover the faults.

**Corrected as false:**

- The candidate table offered `gnome-remote-desktop` headless as a
  source that "creates a *virtual monitor* session", and the
  paragraph below it concluded "the recommendation is
  `gnome-remote-desktop` headless". Phase 1 eliminated it: its
  daemon is itself a client of Mutter's private
  `org.gnome.Mutter.ScreenCast`, so it consumes a session rather
  than creating one (`docs/wayland.md:218`). Open question 3 had
  already been corrected; the `## Situation` text had not, so the
  plan recommended, in one place, the candidate it ruled out in
  another.
- The trait table said "three of them may be declined" above a
  table marking four `Yes`. Four is right.
- The phase 1 section said the spike would run "against each of the
  three session sources". It ran against one.

**Corrected as stale:**

- `mutter --headless --virtual-monitor` was listed as needing `apt
  install mutter`. It does not: phase 1 used `gnome-shell --wayland
  --headless --no-x11 --virtual-monitor`, served by the installed
  `gnome-shell`. Gate 3 was therefore never opened and is now
  struck out as redundant.
- Line citations had drifted: the traits are at
  `platform/mod.rs:612-905`, not `:579-880`; `Clipboard` is at
  `:766`, not `:723`; `pub mod x11;` is at `:67`, not `:66`.
- `docs/plans/index.md` still said "still no Wayland session exists
  on the host and the portal exports no ScreenCast or RemoteDesktop
  interface at all until one does", which phase 1 disproved by
  creating one.

**Confirmed true, and load-bearing:**

- All seven traits exist as `pub trait` in
  `andris/src/platform/mod.rs`: `DisplayGeometry:612`,
  `ScreenSource:627`, `InputSink:653`, `CursorSource:715`,
  `DisplayControl:737`, `Clipboard:766`, `AudioSource:896`. Only
  `clipboard` and `audio` are `Option` *fields* on `Platform`
  (`:916`, `:919`); `CursorSource` is declinable through its
  receiver's `Option` and `DisplayControl` through
  `Resize::Refused`, which the table now says.
- `server/inputs.rs` really does support server mouse mode
  (`:420-421`, `:434`, `:482`), so a `CursorSource` that reports
  `None` for ever is a scope question and not a blocker.
- `InputSink::lock_state` is `mod.rs:672` and is read at
  `server/inputs.rs:89`, which is why phase 1's lock-state gap
  matters.
- The dogfood host is unchanged from the master plan's survey.
  `mutter` is still `un`, `xdg-desktop-portal-gnome.service` is
  still `inactive`, the three `gnome-remote-desktop` user units are
  still `disabled`, and `pipewire` and `wireplumber` are `active`.
  Phase 1's session was torn down, so there is again no Wayland
  session.
- No Wayland code exists under `andris/`. `README.md:24` and
  `docs/reading-guide.md:85` still say andris does not support
  Wayland, and they are still true.

**Found by this planning session, and new:**

- **Gate 1 is arrangeable, not impossible.** The master plan's open
  question 3 and the phase 1 progress note both recorded that Mikal
  reaches this host over XRDP and Kasm and that a console Wayland
  login might not be arrangeable at all. Checked on 2026-12-23:
  `lightdm` offers `gnome-wayland.desktop`
  (`/usr/share/wayland-sessions/`), and `card0-HDMI-A-1` reports
  `connected` with a 256-byte EDID advertising 3440x1440. What the
  gate costs is Mikal being at the machine, not different hardware.
  This is the finding that changed the phase: it is why phase 2
  measures before deciding rather than deciding on what phase 1
  happened to reach.
- **The physical measurement needs no new spike code.**
  `scripts/wayland-spike/src/main.rs:55-57` already takes `--source
  monitor|window|virtual`, and the `capture`, `persist`, `clipboard`
  and `cursor` subcommands all exist. What the spike lacks is a way
  to attach to a session it did not create: `session.sh` only ever
  *starts* a headless shell. That is an environment and runbook
  problem, which is step 2a.
- **The monitor source reported whole-screen damage even on a
  headless virtual monitor** -- a flat 1.0000 against the virtual
  source's 0.72 mean (`docs/wayland.md:416`). The asymmetry is
  therefore about the *source kind*, not about physical versus
  virtual hardware, which is a sharper reading of #4380 than the
  master plan carried and is what makes step 2e conditional.

## Decisions

1. **Gate 1 is opened, and the verdict waits for it.** Mikal chose
   this over deciding on measured evidence alone. The reason it is
   the right call: the untested row is the only one that answers
   the product question. Phase 1 measured a session andris would
   have to *create*, and a recommendation drawn only from that
   cannot distinguish "sharing the operator's desktop is worse"
   from "sharing the operator's desktop was never tried". The
   master plan's central commitment, inherited from
   `PLAN-x11-desktop.md`, is that the desktop exists already and
   andris attaches to it. Declining that commitment on untested
   evidence would be the most consequential thing this plan could
   get wrong.

2. **Mikal's time at the console is the scarce resource, so
   everything is prepared before he is asked for it.** Step 2a
   makes the runbook a script he starts and walks away from, built
   and staged before the gate is requested. His console time is a
   login, one command, and answering the portal consent dialog --
   which, unlike phase 1, he can actually see, because he is at the
   screen. Phase 1 had to run `gnome-remote-desktop` as an RDP
   viewer purely to put the dialog in front of him; that workaround
   is not needed here, and the credential residue it left
   (`~/.local/share/gnome-remote-desktop/credentials.ini`) is not
   recreated.

3. **The reboot (gate 4) is taken on the same trip as gate 1, not
   deferred again.** Phase 1 recorded the reboot half as "tracked
   outside this repository", which is how a question stops being
   answered. The verdict turns on it: open question 4 is what
   separates a dogfood path from a demo, because a consent dialog
   that must be answered after every reboot is not something a
   remote desktop can be built on. Mikal is at the machine anyway.
   It is one trip and two sessions: andris is developed on the host
   that gate 4 reboots, so the session that stores the token does
   not survive to replay it, and `console.sh replay` is the second
   session's entry point.

4. **The clipboard and cursor gaps become named limitations, not
   phase 2 work.** Neither changes the session-source
   recommendation, which is what this phase is for, and each costs
   another consent cycle to settle. A verdict of "ship with a named
   limitation" that names them is more honest than a phase that
   quietly answers two of five questions and calls the set closed.
   `Clipboard` and `CursorSource` are both declinable, so a backend
   that ships without them is a backend, not a broken one.

5. **The verdict is appended to `docs/wayland.md` rather than
   given its own page.** Phase 1's plan already commits to this,
   and the verdict is unreadable without the measurements it rests
   on. A refusal, if that is the verdict, goes on the same page
   under its own heading, because the master plan requires the
   reversal condition to be findable and the measurements *are* the
   reversal condition.

6. **If the verdict changes the phase list, the Execution table is
   rewritten in this phase's own pull request.** The master plan
   anticipates renumbering. None of phases 3 to 7 has a file yet,
   so renumbering costs nothing now and costs a round of broken
   cross-references later.

7. **The phase does not deadlock on a human.** This is the decision
   a reviewer is most likely to argue with, so the reasoning is
   stated in full below rather than here. In short: if gate 1 is
   not opened within the phase, step 2f issues the verdict on
   measured evidence and records the physical-monitor row as
   unmeasured rather than as disproved, and the plan says so in
   writing.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 2a | medium | sonnet | none | Make the spike runnable in a Wayland session it did not create, and write the console runbook. `scripts/wayland-spike/session.sh` only ever *starts* a headless `gnome-shell`; a console session already exists, so what is needed is a documented way to run the existing binary inside one. Establish by reading `scripts/wayland-spike/src/portal.rs` and `main.rs` which environment the spike actually needs -- the portal is reached over the session bus, so the likely answer is `DBUS_SESSION_BUS_ADDRESS` and `XDG_RUNTIME_DIR`, and possibly nothing else; `WAYLAND_DISPLAY` may be irrelevant. Do **not** add a new session mode if the binary already works unmodified. Deliver: a `scripts/wayland-spike/console.sh` that runs the damage, persist, clipboard and cursor measurements in sequence against the session it is launched from and writes one report, plus a README section saying exactly what Mikal types at the seat. It must be startable and then left alone, per decision 2, and it must refuse to run if it detects it is in an X11 session rather than Wayland, since that is the mistake that wastes a trip to the machine. Build it with `scripts/wayland-spike/build.sh` and stage the binary where the console session can reach it. Do not run the measurement. |
| 2b | — | — | — | **Gated on Mikal (gate 1).** He logs into `gnome-wayland` at `seat0`, runs what 2a staged, answers the portal consent dialog, and leaves it to finish. Not a sub-agent step: no agent can log in at a seat. |
| 2c | — | — | — | **Gated on Mikal (gate 4).** The host reboots, then the persist measurement replays its stored token and reports whether a dialog appeared. Same trip as 2b per decision 3, in a second session: `console.sh replay` after the reboot. |
| 2d | medium | sonnet | none | Record what 2b and 2c produced in `docs/wayland.md`, in the form phase 1 established: the three damage numbers per source (arrival, coarseness, soundness) in the existing table at `:416-421`, the restore-token answer at `:844`, and each run stamped with package versions and a date as at `:802-809`. Fill the rows phase 1 left as "not tried" rather than adding a parallel table. Update the "Still unverified" list at `:740-770` to remove what is now verified. State plainly which of the five phase 1 questions remain unanswered. Do not draw a conclusion or write a recommendation; that is 2f. |
| 2e | high | opus | none | **Conditional: run only if 2b shows the physical monitor's damage is whole-screen or unsound.** Answer the master plan's open question 2 for the chosen source -- the per-frame cost of a full-desktop capture plus tile compare at 3440x1440, against the same figure for the X11 backend. Use `scripts/desktop-cost.sh`, the instrument multi-client phase 4 landed; do not build a second one, and read `docs/performance.md` for how that plan states a measured figure and what it considers a valid run. The number decides whether a whole-screen-damage backend is worth shipping, so a figure the machine was not quiet through is worse than no figure: refuse any run you cannot validate, which is the rule multi-client phase 4 and x11-desktop phase 13 both adopted after discarding contended series. |
| 2f | high | opus | none | **The verdict.** Needs Mikal: gate 5 reserves it, including the product question. Produce, appended to `docs/wayland.md`: the session-source recommendation with the product consequence stated plainly (shares the operator's desktop, or serves a parallel headless one); the verdict of ship, decline, or ship with a named limitation; and, if declining, the refusal with its reversal condition. The named limitations must include whatever of phase 1's four gaps remain: the clipboard `Invalid state`, the cursor shape, `InputSink::lock_state` having no answer on libei, and anything 2b and 2c leave open. Do not soften a limitation into a caveat. If gate 1 was not opened, say so in the verdict and record the physical-monitor row as unmeasured rather than disproved, per decision 7. |
| 2g | medium | sonnet | none | Carry the verdict into the bookkeeping. Update `PLAN-wayland.md`'s Execution table for whatever phases the verdict leaves, renumbering phases 3 to 7 if it removes any and keeping the push audit last, per decision 6 and the `plan-push-audit-phase` shared block. Update the wayland row in `docs/plans/index.md`, and set the plan's `Status` per the vocabulary in `PLAN-TEMPLATE.md` -- note that a declining verdict leaves the plan `In progress` until the push audit, not `Abandoned`. Update `PLAN-cross-platform.md` where it cites this plan for the Wayland verdict (`:408-420`, `:503-507`), since that plan's success criteria are satisfied by citing ours. Do not touch `docs/plans/order.yml`: phase files are not registered there. |

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| The phase blocks indefinitely waiting for Mikal at the console. | Decision 7: step 2f can issue the verdict without gate 1, recording the row as unmeasured. The management session checks at each step whether the gate is still worth waiting for, and says so rather than going quiet. |
| A console Wayland login fails for a reason nobody anticipated -- the HDMI output is `disabled` today, and a 3440x1440 EDID is not proof GNOME will light it. | Step 2a's script refuses to run outside a Wayland session, so the failure is visible in seconds rather than after a measurement run. If the login itself fails, that is a finding about the dogfood host and goes in `docs/wayland.md`; it does not become a silent omission. |
| The measurement runs but the consent dialog is missed, as nearly happened in phase 1. | Mikal is physically at the screen, which is the whole point of gate 1 and removes phase 1's need for an RDP viewer. The runbook says the dialog is expected and roughly when. |
| 2b confirms whole-screen damage on the physical monitor and the phase quietly becomes a "decline" without measuring the cost. | 2e is conditional *on exactly that outcome* and is a required step when it occurs. The management session will not accept a verdict of decline-on-cost that cites no cost number. |
| The spike changes, and the figures in `docs/wayland.md` end up comparing two different programs. | 2d stamps every run with the spike's commit as well as package versions, matching phase 1's practice at `:802-809`. If 2a changed the spike, that is in the stamp. |
| The reboot loses the spike's stored token for an incidental reason -- a cleared `XDG_RUNTIME_DIR`, say -- and is read as the portal refusing to persist. | 2c reports *where the token was stored and whether the file survived* before reporting whether a dialog appeared. A missing file and a refused token are different answers. |

## Definition of done

Falsifiable items. Each is checkable by someone who was not here.

- [ ] `scripts/wayland-spike/console.sh` exists, is executable, and
      exits non-zero with a diagnostic when run from an X11
      session. Check: run it from the xrdp desktop.
- [ ] `scripts/wayland-spike/README.md` names the exact commands
      Mikal types at the seat, and no step of that sequence
      requires a second person or a second machine.
- [ ] The damage table in `docs/wayland.md` has no row reading "not
      tried" for the physical monitor, **or** the page states in
      one sentence why the row is still empty and what would fill
      it.
- [ ] Open question 4 in `PLAN-wayland.md` no longer says the
      reboot half is unanswered, **or** says why it is still open.
- [ ] `docs/wayland.md` carries a verdict of exactly one of ship,
      decline, or ship with a named limitation, and names the
      session source it recommends.
- [ ] Every limitation the verdict names appears in the master
      plan's *Future work* or as a GitHub issue -- which is the
      check phase 1 failed. Verify by reading each limitation in
      the verdict and finding its home.
- [ ] No fact about the session source is stated differently on two
      pages. Check at least `docs/wayland.md`, the `## Situation`
      candidate table, open question 3, and the
      `docs/plans/index.md` row -- the four places phase 1's
      elimination of `gnome-remote-desktop` had to be corrected.
- [ ] `git diff develop -- andris/` is empty. This phase ships no
      andris code.
- [ ] `PLAN-cross-platform.md`'s citation of this plan's verdict
      resolves to a verdict that exists.
- [ ] The Execution table's phase rows match what the verdict
      leaves, the push audit is last, and no row links a file that
      does not exist.
- [ ] `pre-commit run --all-files` passes. `make lint` and `make
      test` are not required to change, since no Rust in the cargo
      workspace changed, but they must still pass.

## Execution notes

- **2026-12-24 AEST.** Back brief answered: run step 2a now and hold
  gates 1 and 4 until Mikal is next at the machine; this session may
  push the branch and open the pull request. The pull request
  therefore covers step 2a alone, with the phase unfinished -- the
  caveat was put to him and he chose it anyway, so the pull request
  says plainly which steps remain.
- **Step 2a ran at the plan's model and effort** (sonnet, medium) and
  needed no new Rust, as the plan predicted: `--source monitor` and
  every subcommand already existed, so the step was a preflight, a
  runbook and a build.
- **Decision 3 was corrected at its source**, above: gate 4 reboots
  the machine andris is developed on, so step 2c necessarily spans
  two sessions. `console.sh replay` is the second session's entry
  point.
- **One question step 2a could not settle by reading**, and it is a
  trip-wasting one if it goes wrong: `xdg-desktop-portal` is
  long-lived and decides at its own start which interfaces to export,
  and whether it re-probes after a console login could not be
  established from the source or the unit files. The script checks
  for both interfaces in preflight and, if either is missing, prints
  `systemctl --user restart xdg-desktop-portal` as the remedy rather
  than failing later in every subcommand. It does not restart the
  service itself, that being a service change and so Mikal's.
- **`systemd --user` is per user, not per session**, so the console
  login and the xrdp desktop share one bus and one portal instance
  (pid 890494 at the time of the check). The spike needs no
  environment of its own, which is why step 2a added no session mode.
- **The stimulus differs from the earlier runs.** `gnome-terminal`
  hands its window to the terminal server already on the user's bus,
  which belongs to the xrdp desktop, so `console.sh` uses `xterm`.
  Step 2d records that beside the numbers rather than comparing the
  two as like for like.

- **2026-12-25 AEST. Gate 1 opened, and steps 2b and 2d ran.** Mikal
  logged a GNOME Wayland session in at `seat0` as a **second user
  account**, which is the detail that made it possible: a Wayland
  GNOME session does not co-exist with the X11 desktop andris is
  developed in, and phase 2 had assumed the console login would be
  the same user. It was not, and that is an improvement -- see the
  note below.
- **The spike was driven over `ssh` into that account**, not from a
  terminal inside the session, because the development session has
  to outlive the measurement and must not sit inside the display
  under test. `console.sh` needed no change to work that way, but it
  did need `$XDG_SESSION_ID` set to the console session's real id:
  over `ssh` the variable names the `ssh` session, which is
  `Remote=yes` with no seat, and the seat check rightly refuses it.
  `CONSOLE_SKIP_SEAT_CHECK=1` was deliberately *not* used -- it
  suppresses the check instead of satisfying it, and the evidence is
  the point. The id is minted at each login, so the script is worth
  teaching to look it up before the reboot run.
- **Phase 2's "the spike needs no environment of its own" is wrong
  for a second user**, and step 2a's reasoning for it has been
  corrected in `docs/wayland.md`. `systemd --user` is per user, so a
  *different* user's console session has its own bus, portal and
  `gnome-shell`. That turned out better than the same-user plan: the
  portal started after the GNOME session, so both interfaces were
  exported with no restart needed, and restarting it would disturb
  no other desktop.
- **The result that matters: damage on a real 3440x1440 head is
  sound but uninformative.** 0 changed tiles outside all reported
  damage of 118 changed over 59 comparisons, with coarseness a flat
  1.0000 across all 60 frames. The #4380 fear was that damage would
  be *wrong* on physical hardware; it is not wrong, it is
  whole-frame. Slot starvation is excluded: 32 of 32 slots
  negotiated and no `Not enough buffers` logged for the run. The
  split is therefore by source **kind**, as decision 7 anticipated,
  and now on physical hardware rather than by inference.
- **Two of the three carried limitations dissolved.** The clipboard
  `Invalid state` did not reproduce at `seat0` -- `enabled on the
  session: true`, 34 bytes written, transfer in 5 ms -- so it was an
  artefact of the headless arrangement. The cursor shape was
  exercised for the first time: 3 images, `RGBA` 24x24, hot spot
  (7, 5) inside the image. Both are recorded in `docs/wayland.md` at
  their own sections and in open question 5. Definition-of-done item
  6 shrinks accordingly: `InputSink::lock_state` is the only
  limitation still needing a home, and it already has a Future work
  entry.
- **`input` was not run**, because `console.sh`'s default mode does
  not run it, so the lock-key gap is exactly as phase 1 left it.
- **Gate 4 is the only gate still shut, and it stopped being a
  trip.** A restore token for the physical monitor is now on disk, so
  the reboot half costs a reboot of any cause, a console login and
  one `console.sh replay`. Note for whoever takes it: open question 4
  records that a monitor session's grant is keyed by **monitor
  identity**, so taking the answer against a different display -- a
  virtual machine's emulated head, for instance -- would not transfer
  to this one.
- **Reports are kept this time**, unlike phase 1's, under the
  runner's `$XDG_STATE_HOME/wayland-spike/console/` and copied off
  that account to survive the reboot.

- **2026-12-29 AEDT. Gate 4 opened, on a second physical machine,
  and step 2d ran again.** Mikal offered an otherwise idle desktop
  (`workbench`, used for electronics work) and it turned out to be a
  better instrument than the dogfood host for this gate: every
  package in the stack is the same version, the head advertises the
  same `3440x1440@59.973`, the machine can be rebooted on demand,
  and `gdm3` autologin brings `seat0` back with nobody at the
  screen. The GPU driver differs -- `nouveau` against `amdgpu` --
  which is the one difference that paid.
- **The token survived the reboot.** Fresh consent 29068 ms,
  reboot, replay in **62 ms** with the screen-cast half restored and
  the stored grant keeping its match string
  `GSM:LG ULTRAWIDE:0x00013456`, only its timestamp advanced. So a
  physical monitor's identity is stable across a reboot on this
  stack.
- **Read the gate's own warning against that result.** The note
  above says a grant is keyed by monitor identity, so an answer
  taken against a different display does not transfer. This answer
  *was* taken against a different display, on purpose, and what it
  establishes is therefore "a physical head's match string is stable
  across a reboot" and not "the dogfood host's grant will survive
  one". Both documents say so where they state the result. The
  dogfood host's own confirmation is one reboot and one
  `console.sh replay`, now with a known answer to compare against,
  and it remains Mikal's gate.
- **The reusable find is the anatomy of a grant.** The stored tuple
  is `(timestamp, device mask, clipboard, streams by match string)`,
  and a replay restores exactly what it records. One grant carrying
  mask 3, the clipboard and the match string restored all three
  silently and re-serialised intact, which means **one consent can
  cover everything a backend needs**. Four grants existed on the
  machine by the end, and the truth table they make is in
  `docs/wayland.md`.
- **Two mistakes of this session are recorded rather than tidied
  away.** A grant's screen cast was destroyed by replaying its token
  in a session built with no screen-cast half: the portal
  re-serialised it with what the session held, which was nothing.
  That is the hazard phase 1 documented, reproduced on hardware
  whose monitor never moved -- so the warning is sharper than phase
  1 could make it, and it is the client's session shape that does
  the damage. And a claim that persistence and the clipboard were
  mutually exclusive was wrong, made from a run that varied two
  things at once; isolating them showed the clipboard composing
  with everything else, and the correction is in the document rather
  than the error.
- **The inward clipboard half is a measured negative now, not an
  unmeasured half.** Three windows (60 s, 90 s, 90 s) with a person
  copying text throughout recorded no owner change at all, the last
  on a session whose grant carried the clipboard and whose outward
  half worked in the same run. Why is not diagnosed, and three
  candidates are listed. Definition-of-done item 6 therefore has one
  more limitation to find a home for than the 2026-12-25 note
  expected: `InputSink::lock_state` **and** the clipboard's inward
  half.
- **Step 2e is now unavoidable.** Its condition is that 2b shows
  whole-screen or unsound damage, and two physical heads on two GPU
  drivers both report the whole frame. `workbench` is the better
  machine to measure it on, being idle and at the same resolution.
- **Provenance, stated plainly.** `console.sh`'s reports were kept
  and pulled off the machine, and they carry `spike commit: unknown`
  for the same reason as the console run -- the binary was staged
  outside a checkout, so the revision (`1e1c4da`) is recorded in the
  document instead. The last two clipboard runs were driven by hand
  without `--json`, so they are evidenced by terminal output and by
  the permission-store entry they left, which the document marks.
- **Step 2d was written inline rather than by a sub-agent at the
  plan's sonnet/medium.** The measurements existed only in the
  measuring session's own context and scratchpad, so briefing an
  agent would have meant restating all of them; said here rather
  than left as a silent substitution.

## Back brief

Before executing any step, back brief Mikal on the understanding of
this plan and how the intended work aligns with it.

**Two gates in this plan need his go-ahead at the time, and
approving this plan is not approving them:** gate 1, a
`gnome-wayland` login at `seat0`, and gate 4, a reboot of the host.
Steps 2b and 2c are those gates. Step 2a is deliberately everything
that can be done before either is requested.

**One decision gate.** Step 2f is the verdict, which the master
plan's gate 5 reserves for Mikal, including the product question.
Do not write a recommendation and present it as settled; bring the
measurements and the options.

**One shape gate.** If step 2b's measurement points toward
declining, stop before step 2g and agree the shape of the Execution
table rewrite. Renumbering phases is cheap to propose and expensive
to redo once other plans cite the numbers.
