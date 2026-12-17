# X11 desktop phase 13: the two numbers

Planning effort: **high**. The phase is not hard to implement -- it is
a shell script and a runbook -- but it is easy to get wrong silently.
A measurement rig that reports a plausible number for the wrong thing
is worse than no rig, because the plan would close on it. The
judgement is in what the two figures are measurements *of*, and that
is what this plan spends its decisions on.

## Scope

In scope:

- A repeatable rig, `scripts/desktop-cost.sh` behind
  `make desktop-cost`, that produces both figures against its own
  Xvfb: andris's CPU with the desktop still, and the frame rate of a
  scrolling full-screen terminal.
- One operator pass on the real rig -- ryll's GUI on the laptop, over
  the LAN, against the xrdp session on the development host -- so the
  two success criteria are met as they are written, not as the rig
  can reach them.
- The figures written into `docs/performance.md`, with
  `docs/running.md`'s *High CPU use* pointing at them.
- The 30 fps criterion reworded to say what the default frame cap
  makes it: a cap-bound figure, measured at both the default and the
  minimum interval.
- Correcting the stale claims the survey found, at their source.
  **Done in this phase's planning commit, not in a step** -- see the
  end of *What the survey found*.
- One unit test for clipboard text that is not valid UTF-8, the last
  push-audit case left untested, whose tracking issue has since been
  closed (decision 9).
- Closing the plan: both criteria answered, completion condition 2
  discharged, and the Execution table and `docs/plans/index.md` taken
  to `Complete` -- or, if a figure misses, the outcome of decision 10.

Out of scope, deliberately:

- **Making either number better.** This phase measures. If the static
  figure comes in over 2% of a core, the fix is a separate piece of
  work with its own issue; decision 10 says so in advance, before the
  number is known. It does add one piece of production code -- the
  `--scrub-period` flag of step 13b, which decision 2's amendment
  explains -- because the scrub attribution cannot be measured without
  it. A flag that exposes an existing constant is not an
  optimisation.
- **Running the rig in CI.** CPU figures from a shared runner are
  noise, which is why `make client-cost` is local-only
  (`Makefile:359-361`). `make desktop-cost` inherits that.
- **A Prometheus exporter.** `andris/src/server/stats.rs:764` promises
  metrics that do not exist, tracked as #172. The rig reads
  `/proc` and ryll's control socket, so it needs nothing from an
  exporter, and #172 is not this plan's to fix.
- **Splitting `andris/src/platform/x11/clipboard.rs`** (#15, open, the
  file now 1,509 lines against the ratchet's 1,500). Decision 9 adds
  a test to that file's own test module and nothing else; the split
  stays #15's.
- **The whole `client-cost.sh` matrix.** It answers a different
  question and is not re-run here.
- **Scroll detection** (`COPY_BITS`), which the master plan's Future
  work carries. The scroll figure may well argue for it; arguing is
  not implementing.

## What the survey found

Two sub-agents checked this phase's premises against the tree. The
completion check confirmed phase 12 is genuinely finished: the
Execution table and `docs/plans/index.md` agree, and #95 (`3e60a748`),
#96 (`9a3b9f98`), #110 (`ae7d03ae`), #122 (`11d6ae85`), #135
(`b37390a4`) and #152 (`4cc26ad3`, which closed issue #140) are all
ancestors of `develop`. Finding X1 is fixed in code, not just in an
issue: `andris/src/server/agent.rs:846-867` takes a `ClipboardLease`
only after the ticket is presented and the client announces
`takes_clipboard_grabs()`, `start_following`
(`andris/src/platform/x11/clipboard.rs:757`) returns early unless
`followers.held()`, and `stop_following` (`:788`) runs when the last
lease goes. No phase-12 branch or worktree survives.

The survey then checked this phase's own premises. **Four claims in
the plan files are stale, and this phase corrects them at source:**

1. `docs/plans/PLAN-x11-desktop.md:382-383` says "Headless ryll has no
   frame rate or byte counts that a test can read (ryll#512). So the
   30 fps criterion is measured with ryll's GUI." **ryll#512 is
   closed.** Ryll's control socket gained a `stats` method in protocol
   1.4, and `display.marks_received` is documented in ryll's
   `docs/control-socket-protocol.md:853-882` as exactly this measure:
   "The GUI's frame rate is the rate of these, so the difference
   between two polls divided by the time between them is the same
   measure." This is the premise the whole rig rests on, and it is the
   one the plan got wrong.
2. `docs/plans/PLAN-x11-desktop-phase-05-damage.md:126` carries the
   same dead premise: "Its control socket has no statistics method."
   **Left alone deliberately**: it sits inside that phase's *What the
   survey found*, which is a dated record of what was true when phase
   5 ran, and ryll#512 was open then. Correcting it would falsify the
   record rather than the claim. The master plan's copy is the one
   that had to go, because it is forward-looking -- it told a later
   phase how to measure.
3. `docs/plans/index.md:20` says the plan "stays in progress because
   four of its 32 findings are unresolved and two of its nine success
   criteria are short", and names #13 and #14 as what is left. All 32
   findings are fixed (master plan `:755-775`, and condition 1 at
   `:818` is struck through as discharged). Only the success-criteria
   half is still true.
4. `docs/plans/index.md:20` also says phase 10 ran "a week's soak
   through kerbside". It did not: the soak went over an SSH tunnel
   (`PLAN-x11-desktop-phase-10-packaging.md:1152`), and the kerbside
   requirement was dropped from the criterion on 2026-11-28.

A fifth, `docs/plans/index.md:21` on the multi-client plan ("andris
cannot read its own CPU or memory at all, has no bench, soak harness
or control socket"), is that plan's own history of what *its* survey
found and is left alone, for the same reason as finding 2.

**Every one of these except finding 2 is corrected in this phase's
planning commit**, along with two more the completion check turned
up: the Future work entry for ryll#738, which is closed COMPLETED as
of 2026-12-04, and the master plan's claim that #13 "stays open" when
it closed on 2026-11-30. No step repeats that work; 13g and 13h
assume it is done.

What the rig can build on, all of it verified:

- **`scripts/client-cost.sh`** (658 lines) is a real rig with the
  right instincts: it starts its own Xvfb, drops `DISPLAY`,
  `XAUTHORITY` and `PULSE_SERVER`, never touches a display it did not
  start (`:54-57`), and cross-checks andris's own CPU figure against
  `/proc` for the same pid, failing the pass when they disagree
  (`:508-519`). `proc_cpu_us` is at `:305-307`.
- **`scripts/e2e-lib.sh`** (280 lines) holds the shared process
  plumbing: `start_xvfb` (`:182`), `start` (`:63`), `wait_until`
  (`:74`), `stop` (`:101`), `cleanup` (`:141`), `make_ticket`
  (`:262`), `write_vv` (`:278`).
- **`scripts/e2e-drive.py`** already speaks ryll's control socket:
  `display_stats(control)` at `:939` is `control.call('stats')
  ['display']`, which is where `marks_received` lives. The protocol
  version gate for `stats` is at `:152`.
- **`make ryll-headless`** (`Makefile:293`) builds the ryll binary the
  rig drives; `make client-cost` (`:365`) is the invocation pattern to
  mirror, devcontainer and all.
- Andris's own frame rate: `mark_frame()`
  (`andris/src/server/display.rs:628-632`) sends `Mark` and calls
  `counters().frame_sent(refresh)` in the same function, so the `fps`
  field in the metrics line is a server-side reading of the same MARK
  rate.
- `xdotool` is **not** on the host. `Xvfb` and `xterm` are. The
  devcontainer and the xrdp testbed
  (`scripts/xrdp-testbed/Dockerfile:17,37`) have `xdotool`.

What the rig must work around:

- **There is no static case, and no zero.** The scrub re-reads the
  whole desktop at least every four seconds, one slice of tile rows
  every 250 ms (`SCRUB_PERIOD`/`SCRUB_SLICES`,
  `andris/src/server/display.rs:161,164`), and "runs even on a still
  desktop, where it sends nothing but still costs a slice's capture
  and comparison each tick" (`docs/running.md:618-625`). The still
  figure is a scrub-floor figure by construction.
- **An idle interval logs no metrics line at all**, pinned by
  `an_idle_interval_logs_nothing`
  (`andris/src/server/stats.rs:1211`) and documented at
  `docs/running.md:1219-1221`. So the still figure cannot come from
  the metrics line that `client-cost.sh` is built to parse. It has to
  come from `/proc`.
- **30 fps is the default cap.** `DEFAULT_FRAME_INTERVAL_MS` is 33
  (`andris/src/config.rs:34`), `MIN_FRAME_INTERVAL_MS` is 20 (`:31`).
  A scroll measured at the default can only read at or just under 30.
  Decision 4.
- **No page under `docs/` states either figure today.**
  `docs/performance.md` carries CPU figures for one to three clients
  (`:63`, `:67`, `:164`) and no idle figure and no fps;
  `docs/running.md:1193-1225` says "very little" for a still desktop
  with no number.

One discrepancy the completion check found, which this phase resolves
rather than records: **#13 is closed, and the plan says it is open.**
See decision 9.

## Decisions

### 1. A new script, not a mode of `client-cost.sh`

`scripts/desktop-cost.sh`, not `--workload static` on the existing
rig. Three reasons, in order of weight:

The decisive one is that `client-cost.sh` reads its CPU figure out of
andris's metrics lines and cross-checks it against `/proc`
(`:508-519`). With a still desktop there are no metrics lines
(`stats.rs:1211`), so the figure it is built to produce does not
exist, and the cross-check has nothing to check. The still figure is
a `/proc` figure and only a `/proc` figure.

Second, `client-cost.sh` measures a *marginal* cost by subtraction
across one, two and three clients, and its pass-validity rules exist
to keep those passes comparable: every session on the same encoder
path, bitrates agreeing within `SPREAD_FACTOR`. Neither rule means
anything on a still screen, where nothing is sent, or on a scroll,
where one client is the whole point. Rules that cannot fire are worse
than absent -- a reader believes they are guarding something.

Third, it is 658 lines against the ratchet's 1,500
(`tools/source-size-ratchet.py:134`), and the two workloads plus a
second measurement source would be most of the remaining room.

The new script is not a fresh start: it reuses `scripts/e2e-lib.sh`
wholesale, and `proc_cpu_us` **moves** from `client-cost.sh:305-307`
into `e2e-lib.sh` so there is one copy of it rather than two.

### 2. The still figure is measured with a client connected, and the scrub is named as its floor

With no session there is no capture at all: the scrub runs inside the
display channel's own loop (`display.rs:245,279`), so an andris with
no client is an andris doing nothing, and a figure from it would be a
figure about nothing. The criterion says "andris uses under 2% of one
core", which is a statement about andris in use, so the measurement is
one client connected, the desktop still, no input.

And the figure is reported with the scrub named: a still desktop costs
a slice's capture and comparison every 250 ms, by design, so there is
a floor and 2% is being tested against it rather than against zero. If
the figure comes in close to 2%, the interesting number is not whether
it passed but what share of it the scrub is -- so the rig also records
the figure with the scrub period raised, as a second row, to say how
much of the floor is scrub. That is one extra pass and it is the
difference between a number and an explanation.

**Amended 2026-12-17.** This decision was written asserting a
`--scrub-period` flag. There is none: `scrub_period` is a field on the
display config, defaulting to the `SCRUB_PERIOD` constant
(`andris/src/server/display.rs:193,213`), reachable only from code.
Michael's call is to add the flag for real, in step 13b, rather than
drop the second pass -- it turns the scrub attribution from an
argument into a measurement, and a knob on the one thing that costs
CPU on an idle desktop is worth having for anyone diagnosing that
later. A flag is not an optimisation, so this does not breach the
phase's measure-don't-optimise rule, but it is the one piece of
production code this phase adds and it should be reviewed as such.

### 3. Three readings of the frame rate, with the criterion's own one decisive

The criterion names "ryll's GUI ... its FPS is the rate of `MARK`
messages". There are three places that rate can be read, and the rig
records all three because they check each other:

- `stats.display.marks_received` over ryll's control socket, polled
  twice and differenced -- the headless equivalent, documented by ryll
  as the same measure (`docs/control-socket-protocol.md:853-882`);
- andris's own `fps` field in its metrics line, from `mark_frame()`
  (`display.rs:628-632`) -- the server's count of the same messages;
- the GUI's own display, in the operator pass.

The rig's number is the first. The second is a cross-check in the
spirit of `client-cost.sh`'s `/proc` check: if the server says it sent
40 marks a second and the client says it received 12, the rig is
measuring the link or the client, not the desktop, and the pass is
reported as failed rather than averaged. The third is what the
criterion literally asks for and is why decision 7 exists.

Ryll's counters trail the wire by at most one batch, and with more
than one display channel `channel_id` can change between polls; the
rig polls one channel and checks the id is unchanged.

### 4. Both frame caps, and the criterion reworded

Measure the scroll twice: at the shipped default of 33 ms and at the
20 ms minimum. Then reword the criterion to say what it is actually
testing.

As written, "sustains at least 30 frames per second" measured at a
33 ms cap is a tautology with a failure mode: the best possible result
is 30.3 fps, any jitter or ack-window stall reads 28-29, and a pass
and a fail would differ by scheduling noise rather than by anything
about andris. Measuring at 20 ms as well separates the two questions
that the single number was conflating -- can the pipeline carry a
scrolling full-screen terminal faster than 30 fps, and does the
shipped default hold it at 30 -- and both answers are worth having.
The reworded criterion asserts the first and names the second as the
reason the default reads as it does.

This changes a success criterion of a plan that is nearly closed, and
that is a thing to do deliberately and in the open rather than
quietly: the kerbside drop on 2026-11-28 is the precedent, and it is
recorded in the criterion itself with its reasoning. This rewording
follows that form -- the old wording stays, struck through, with why
it moved.

### 5. The scroll workload sets its own rate

An `xterm` running `yes` or `cat` of a large file is the obvious
workload and the wrong one. A terminal asked to scroll faster than it
can draw coalesces, so the desktop's change rate becomes a property of
xterm's scheduling under load, and the measured fps becomes a
measurement of xterm. `client-cost.sh:11-15` already learned this
lesson for the video workload -- "the workload drives the desktop, not
the clients ... paints a moving picture at a fixed rate on its own
schedule" -- and the scroll workload follows it: a writer that emits a
line at a fixed rate, fast enough to keep the terminal redrawing
continuously, with the rate as a stated option rather than "as fast as
it goes".

The workload is a small python script beside `scripts/e2e-video.py`,
driving a full-screen `xterm` on the rig's own Xvfb. No `xdotool`: it
is absent from the host, and a key-driven pager would reintroduce the
scheduling dependency the fixed rate exists to remove.

**Amended 2026-12-17.** `xterm` is not in the devcontainer image
either -- `.devcontainer/Dockerfile:42` installs `xvfb` and `xauth`
and no X client -- and that image is where `make desktop-cost` runs,
as `make client-cost` does. The alternative was to draw the scrolling
text directly with `python3-xlib`, which the image does have and which
`scripts/e2e-keylogger.py` already does for a full-screen text window.
Michael's call is to add `xterm` to the image instead, and the reason
is decision 10: the operator pass wins on disagreement, so the rig and
the operator pass must be measuring the same thing. A synthetic scroll
against a real terminal would make a disagreement uninterpretable --
it could be the link, the desktop, or the fact that one of them is not
a terminal. The fixed-rate *writer* is unchanged, and is still the
whole of decision 5's point: the writer sets the rate, xterm draws it.

### 6. The geometry is stated, never inherited

The criterion says "at the session's native size", which on the
development host is 2,212x1,308
(`PLAN-x11-desktop-phase-10-packaging.md:1038`). The rig's default
geometry is its own statement, as `client-cost.sh`'s `--geometry`
is, and the operator pass records the real one. A figure whose
geometry is unrecorded cannot be compared with a later figure, and
comparing is the only reason to keep one.

### 7. The operator pass gets a runbook, not an instruction

The operator pass is step 13f, and what it produces is not "go and
measure" but a written procedure in `docs/performance.md`: the exact
commands, which fields to read, and what to record. Two reasons. A
pass that goes wrong should be distinguishable from a figure that
came in low -- without a procedure it is not. And the pass will want
repeating after some later change, by which time nobody remembers how
it was run; the soak has exactly this problem now, which is why
section 3 of the survey could reconstruct its method only by
inference.

### 8. The numbers live in `docs/performance.md`, and the plan cites them

A new section there, beside *Headline* (`:107`) and *The curve*
(`:155`), carrying both figures, the rig, the geometry, the caps and
the scrub floor. `docs/running.md`'s *High CPU use* (`:1193-1225`)
replaces "very little" with the figure and a link.

The plan's success criteria then *cite* that section rather than
carrying the numbers themselves. A number in a plan file is a number
nobody maintains: plans are retired, which is the expected end. The doc is the home; the plan
records that the criterion was met and where to look.

### 9. The last untested push-audit case is closed here, with a test

The plan says (`PLAN-x11-desktop.md:770-772`) that "#13 itself stays
open rather than closed with its findings ... leaving clipboard text
that is not valid UTF-8 untested". **#13 was closed COMPLETED on
2026-11-30.** The behaviour exists and is documented -- "UTF-8 that
does not decode is repaired, not refused"
(`andris/src/platform/x11/clipboard.rs:253`), implemented with
`from_utf8_lossy` at `:258`.

**Corrected 2026-12-17, at step 13i.** This decision said nothing
tested that behaviour, having looked only at the file's utf8-named
test (`:1347`, which is about target preference). It missed
`properties_decode_by_type`, which already asserted
`decode(&atoms, 303, b"bad \xff")` repairs to `Some("bad \u{fffd}")`.
So the `utf8_string` path was covered and the gap was narrower than
this decision claimed: what nothing covered was the `text_plain` path
and a truncated multi-byte sequence on either. The test is still worth
having for those, but the case for it is coverage of two untested
paths rather than of an untested behaviour.

So one of the 32 push-audit findings has an untested case, tracked by
nothing. A plan cannot go `Complete` while asserting that gap is held
by an open issue that is closed. Of the two honest resolutions --
reopen #13, or write the test -- the test is cheaper than the issue:
it is a unit test in a test module that already exists, against
behaviour that already works and is already documented, and filing an
issue to ask someone later to write ten lines is process for its own
sake.

This is the decision a reviewer is most likely to argue with, and the
argument is a fair one: a measurement phase should not be carrying a
clipboard test, and the skill's own guidance is that a survey finding
gets recorded and filed, not fixed. The reason to fix it here is that
it is not an incidental finding -- it is a false statement in the
*completion accounting* of the plan this phase exists to close, and
this phase is where that accounting is settled. If the reviewer
prefers the issue, the swap is one step and one sentence.

### 10. What happens if a figure misses, decided now

Deciding after seeing a number is how a criterion gets quietly
reworded to fit it. So, in advance:

- **The still figure over 2% of a core.** The phase records it, does
  not optimise, and files an issue with the measurement attached. The
  plan does not then close on a reworded criterion: it closes with the
  criterion recorded as *missed*, the figure stated, and the issue
  cited -- or stays open on Michael's judgement. That is his call and
  the back brief gates it.
- **The scroll under 30 fps at the 20 ms cap.** Same: record, file,
  cite, do not optimise. A pipeline that cannot exceed 30 fps on a
  scroll is a real finding and the plan should say so rather than
  retire quietly.
- **The rig disagrees with the operator pass.** The operator pass
  wins, because it is the criterion; the disagreement is itself
  recorded in `docs/performance.md` under *Limits of these figures*
  (`:283`), since a rig that does not predict the real case is a rig
  whose future results need that caveat attached.

Decision 4's rewording is not an instance of this: it is decided
before any measurement, on the arithmetic of the cap, which is why it
is a separate decision and not an escape hatch.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 13a | medium | sonnet | none | Move `proc_cpu_us` from `scripts/client-cost.sh:299-307` (the function plus its comment block, which explains `/proc/<pid>/stat` fields 14 and 15 and `USER_HZ`) into `scripts/e2e-lib.sh`, and have `client-cost.sh` use it from there. `e2e-lib.sh` is sourced by `e2e.sh`, `e2e-kerbside.sh`, `e2e-xrdp.sh` and `client-cost.sh`; check each still works by running `make e2e` and `make client-cost CLIENT_COST_ARGS="--clients 1 --duration 20"`. Pure move: no behaviour change, no signature change. Do not touch the `CPU_TOLERANCE_*` constants or the pass-validity logic at `client-cost.sh:508-519`. |
| 13b | high | opus | none | The two things the rig needs that do not exist yet; read the amendments to decisions 2 and 5 first. **One:** add `--scrub-period` as a real command-line flag, taking a duration in seconds or milliseconds in whatever form andris's other interval flags take (`--frame-interval-ms` is the near neighbour; see `andris/src/config.rs:30-34` for the constants and the surrounding file for the clap surface). It sets `scrub_period` on the display config, which today only ever takes `SCRUB_PERIOD` (`andris/src/server/display.rs:193,213`). Validate it as the other interval flags are validated, document it in `docs/running.md` beside the scrub's own description (`:618-625`), and test it. This is production code in a phase that otherwise only measures, so hold it to that standard. **Two:** add `xterm` to `.devcontainer/Dockerfile`, whose package list is at `:42` and whose comment block above it (`:27-28`) explains each package one per line -- follow that form and say what xterm is for, which is the scroll workload the rig drives. Two commits, one per change, staged by path. |
| 13c | medium | sonnet | none | Write the scroll workload as `scripts/e2e-scroll.py`, beside `scripts/e2e-video.py` whose structure and option style it mirrors. It opens a full-screen `xterm` on `$DISPLAY` at the geometry it is given and writes lines into it at a fixed rate, continuing until told to stop. Read decision 5, as amended, first: the rate is the script's statement, never "as fast as the terminal goes", because a terminal asked to scroll faster than it draws coalesces and the measurement becomes a measurement of xterm. Options: `--geometry WxH`, `--rate LINES_PER_SEC`, `--duration SECS`. Each line must be wide enough and varied enough that the whole row really changes -- a line of identical characters would let tile comparison see less change than a scroll produces. No `xdotool`: it is in neither the host nor the devcontainer image, and decision 5 says why a key-driven pager would be wrong anyway. 13b has added xterm to the image; if it is missing, stop rather than falling back to drawing the text yourself, because the amendment to decision 5 explains why a synthetic scroll is not an acceptable substitute here. |
| 13d | high | opus | none | Write `scripts/desktop-cost.sh`, the rig. Read decisions 1, 2, 3 and 6 in full, with their amendments, before starting. It starts its own Xvfb and andris and one headless ryll, using `scripts/e2e-lib.sh` (`start_xvfb:182`, `start:63`, `wait_until:74`, `stop:101`, `cleanup:141`, `make_ticket:262`, `write_vv:278`, and `proc_cpu_us` as 13a moved it there), drops `DISPLAY`/`XAUTHORITY`/`PULSE_SERVER` and never touches a display it did not start -- `client-cost.sh:1-60` is the model for all of this, and its `--help` block (`:66-95`) for the option style. Two measurements. **Still:** no workload, no input, one connected client; CPU from `proc_cpu_us` across the window, because an idle interval logs no metrics line at all (`andris/src/server/stats.rs:1211`); a second pass with the scrub period raised through 13b's new flag, per decision 2, to say how much of the floor is the scrub. **Scroll:** `scripts/e2e-scroll.py` from 13c as the workload, fps from ryll's control socket `stats.display.marks_received` polled twice and differenced -- `scripts/e2e-drive.py:939` (`display_stats`) is the call and `:248-310` the client; check `channel_id` is unchanged between polls. Cross-check that against andris's own `fps` field per decision 3 and **fail the pass** when they disagree beyond a stated tolerance, in the spirit of `client-cost.sh:508-519`. Run the scroll at both frame caps, 33 ms and 20 ms (`andris/src/config.rs:31,34`). Every figure it prints is a total over a stated window with the geometry and the caps beside it. A pass that cannot be validated is reported as failed, never averaged. |
| 13e | medium | sonnet | none | Wire the rig into `make` and the docs. Add a `desktop-cost` target to the `Makefile` mirroring `client-cost` (`:359-372`) exactly: release build plus `ryll-headless`, devcontainer, offline, checkout read-only, args in `DESKTOP_COST_ARGS`. Copy the comment's local-only warning -- CPU figures from a shared runner are noise -- and do **not** add it to any CI workflow. Add it to `make help` (`Makefile:174`) and to `docs/development.md` beside `client-cost` (`:280-364`), including the quiet-machine caveat at `:280-283`. |
| 13f | high | opus | none | **Gated: do not start until the management session says the machine is quiet.** Run the rig and record what it says. `make desktop-cost` with the defaults, then whatever passes decisions 2 and 4 need: still, still with the scrub period raised, scroll at 33 ms, scroll at 20 ms. Say in the report what else was running on the machine. Write the results into a new section of `docs/performance.md`, beside *Headline* (`:107`) and *The curve* (`:155`), in that file's existing style: the figures, the rig, the geometry, both caps, the scrub floor, and what the server-side `fps` cross-check said. Do not write the success criteria yet: 13h does that, after the operator pass. If a figure misses its target, follow decision 10 -- record it, do not optimise, and say so plainly in the report. |
| 13g | — | — | — | **Operator pass (Michael, not a sub-agent).** Write the runbook into `docs/performance.md` per decision 7 -- exact commands, fields to read, what to record -- then Michael runs it: ryll's GUI on the laptop, over the LAN, against the xrdp session on the development host at its native 2,212x1,308. He records the GUI's fps on a scrolling full-screen terminal, and andris's CPU from the systemd unit with the session still. This step is a gate: the plan cannot close without it. |
| 13h | high | opus | none | Close the plan out. The planning commit already corrected the stale premises, the ryll#738 Future work entry and the #13 state, so do not revisit those -- read the end of *What the survey found* first. What is left is the outcome. In `docs/plans/PLAN-x11-desktop.md`: rewrite both unmeasured success criteria (search for `**Not measured.**`, two hits) to cite `docs/performance.md`'s new section per decision 8, with the 30 fps one reworded per decision 4 -- old wording struck through with its reason, in the form the kerbside drop in that same criterion already uses. Strike completion condition 2 (`**Two success criteria are short.**`) as discharged; conditions 1 and 3 beside it show the form. Set phase 13's Execution row and the `docs/plans/index.md` row to `Complete`, and make that row's phase-13 parenthetical say what the figures turned out to be rather than what the phase set out to do. If decision 10's miss case applies, do not set `Complete`: report and stop. |
| 13i | medium | sonnet | none | The clipboard test, per decision 9. In `andris/src/platform/x11/clipboard.rs`'s existing test module, test that clipboard bytes which are not valid UTF-8 are repaired rather than refused: the behaviour at `:258` (`from_utf8_lossy`), documented at `:253`. The function under test is the one at `:253-259`; `:1311-1350` shows the module's atom-stub style. The file is 1,509 lines against the ratchet's 1,500, so it is already over and **must not grow further than the test needs** -- if the test cannot be added without pushing it further, say so and stop rather than inventing a split, which is #15's work. The planning commit has already corrected the plan's text about #13's state, so this step adds the test and nothing else. |
| 13k | high | opus | none | **Management session, after 13f's first series.** The rig takes a figure about andris only if andris could have a core when it wanted one, so sample how many cores the machine has idle while each window is open and refuse the pass below `--min-idle-cores`, default 2. The least and the mean belong beside every figure the rig prints, so a marginal run is visible rather than silent. This is the same shape as the five validity checks already in `scripts/desktop-cost.sh`, and it exists because the first series was taken on a machine that was not as quiet as the write-up said. Prove the refusal fires against real contention, not only against an absurd threshold, and then re-run the still series. |
| 13j | medium | sonnet | none | Verify and prepare the landing. `pre-commit run --all-files`, `make lint`, `make test`, and `make e2e` since 13a touched the shared shell library every e2e lane sources. Run the `mutation-check` helper over 13d's two pass-validity checks -- the server-versus-client fps disagreement and the `/proc` cross-check -- breaking each and proving the rig reports a failed pass. A rig whose validity checks do not fire is the failure mode this whole phase is guarding against, so this is the step that proves the guard. Draft the PR body. Do not file anything or open anything. |

Steps run in sequence. 13d depends on 13a, 13b and 13c; 13e depends on
13d; 13f is gated on a quiet machine and 13h depends on 13f **and
13g**, and 13g is Michael's.

13i is independent of the measurement chain and can run at any point.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| The rig reports a plausible number for the wrong thing, and the plan closes on it | The whole point of decisions 2, 3 and 5. Three readings of the frame rate that must agree (13d), a `/proc` cross-check, a stated geometry and cap on every figure, and 13j mutation-tests that the validity checks actually fire. |
| The scroll figure measures xterm's scheduling rather than andris | Decision 5: the workload sets its own rate. If the fps tracks the workload's rate rather than the cap, the workload is the bottleneck and the pass is not a measurement of andris -- 13d must say so rather than report the number. |
| The still figure is dismissed as "obviously the scrub" without a number for the scrub | Decision 2's second pass with the scrub stretched, which turns the floor from an explanation into a measurement. |
| 30 fps at a 33 ms cap passes or fails on scheduling noise | Decision 4: both caps measured, criterion reworded to say which question each answers. |
| The operator pass never happens and the plan stalls one step from done | 13f is a named step with a runbook (decision 7) rather than an aspiration, and the back brief gates the close on it. If it stalls, the honest outcome is that the plan stays In progress -- which is where it is now, so nothing is lost. |
| A figure misses and the criterion gets reworded to fit it | Decision 10, written before any number exists. 13h refuses to set `Complete` in that case and hands the judgement to Michael. |
| `clipboard.rs` grows further past the ratchet | 13i is told to stop rather than split; the split is #15's. |
| `proc_cpu_us` moves and quietly breaks a lane that sources `e2e-lib.sh` | 13a runs `make e2e` and `make client-cost`; 13i runs `make e2e` again after everything. |

## Definition of done

- [x] `--scrub-period` is a documented, validated command-line flag
      with a test, and setting it demonstrably changes how often the
      scrub runs.
- [x] `make desktop-cost` exists, is local-only, and is in `make help`
      and `docs/development.md`.
- [x] The rig fails a pass -- visibly, with a reason, rather than
      averaging it -- when andris's own `fps` and ryll's
      `marks_received` disagree, and when andris's CPU figure and
      `/proc` disagree. Proved by mutation in 13j, with the failure
      text recorded in the execution notes.
- [x] `docs/performance.md` states a static-screen CPU figure for
      andris, with its geometry, its window, and a second figure
      showing how much of it is the scrub.
- [x] `docs/performance.md` states a scrolling frame rate at both the
      33 ms default and the 20 ms minimum cap, with the geometry and
      the workload's line rate.
- [x] `docs/running.md`'s *High CPU use* no longer says "very little"
      with no number: it gives the figure or links the section that
      does.
- [x] The operator pass is recorded: the GUI's fps and the unit's CPU
      from the development host, beside the rig's figures, with any
      disagreement noted under *Limits of these figures*.
- [x] No fact about either figure is stated differently on two pages:
      `grep -rn "2% of \(a\|one\) core\|30 \(fps\|frames\)" docs/ |
      grep -v docs/plans/` returns only the performance page and
      whatever links to it.
- [x] The stale claims are corrected: the master plan no longer says
      headless ryll has no readable frame rate, `docs/plans/index.md`
      no longer says four findings are unresolved or that the soak ran
      through kerbside, the Future work entry for ryll#738 is gone,
      and the plan no longer says #13 is open. All in the planning
      commit. `PLAN-x11-desktop-phase-05-damage.md:126` keeps its
      dated record, per finding 2.
- [x] Clipboard bytes that are not valid UTF-8 have a test.
- [x] Completion condition 2 is struck through as discharged, or
      decision 10 was followed and the plan is explicitly not
      `Complete` with the reason recorded.
- [x] `pre-commit run --all-files`, `make lint`, `make test` and
      `make e2e` all pass.

## Execution notes

**2026-12-17 (AEDT), before any step ran: two premises in this plan
were wrong, and the back brief settled both.** Checking the briefs
before sending them, as the implement skill requires, found that
neither thing decision 2 and decision 5 rest on exists:

- `--scrub-period` is not a flag. `scrub_period` is a field on the
  display config defaulting to the `SCRUB_PERIOD` constant
  (`andris/src/server/display.rs:193,213`), reachable only from code.
- `xterm` is not in the devcontainer image
  (`.devcontainer/Dockerfile:42` installs `xvfb` and `xauth` only),
  and that image is where `make desktop-cost` runs.

Michael's answers: add the flag for real, and add xterm to the image,
rather than dropping the scrub attribution or substituting a synthetic
scroll. Both decisions carry the reasoning as amendments. The
consequence for the step table is a new step 13b holding both
prerequisites, which pushed every later step down one letter -- what
was 13c is now 13d, and so on. That renumbering is the only reason
this plan's steps do not match the version first committed.

**The other two back-brief answers.** Step 13f, the rig run, waits for
Michael to say the machine is quiet; the management session asks
before starting it rather than running it when it gets there. And this
session may push the branch and open the pull request once the
definition of done passes.

**2026-12-17, step 13d: decision 2 was wrong about what the still
floor is made of, and the shipped documentation was wrong with it.**
The decision framed the idle figure as a scrub-floor figure and had
the rig price the scrub by differencing two scrub periods. That gave a
scrub share swinging between 7% and 46% across four runs, which looked
like noise and was not. A connected client opens a playback channel,
and capturing the run's own silent null sink costs more than the scrub
does, so the subtraction was hiding a third term. A third still pass
with `--no-audio` prices it: across two runs the sound capture was 85%
and 90% of the floor, against the scrub's 10% and 1%. Those figures
reconcile with the audio-free measurement step 13b took while proving
the flag works, which found 0.77% falling to 0.00% as the scrub was
stretched.

The rig therefore reports the floor as its terms -- the scrub, the
sound capture, and what is neither -- rather than as one difference,
and says which dominates. Decision 2 stands as to why the floor is
measured at all; what it got wrong is the assumption that the scrub is
the whole of it.

This falsified four shipped claims: the `--scrub-period` help text in
`andris/src/config.rs`, which reaches users through `andris --help`,
its row in `docs/running.md`'s options table, and the *High CPU use*
section twice, one of which told a reader that raising
`--scrub-period` is what lowers an idle session's CPU. Two of the four
were written by step 13b, so the phase corrected its own work; the
other two predate it. All four are corrected without quoting a figure,
since every figure so far comes from a busy machine at a geometry the
criteria do not name. What is stated is the ordering, which held in
every run.

**2026-12-17 (AEDT), reviewing 13f: the first series was measured on a
machine that was not quiet, so it was re-run.** Every figure in 13f's
write-up traced correctly to a line in a saved run log -- all twelve
still figures, all twenty-four frame-rate rows, the ranges, the
medians, the counts. The conditions did not. The write-up said 75 to
98% of the CPU was idle through the still windows; 13f's own load
sampler recorded repeated bursts to 0% idle at load 13 to 20, inside
the still windows of at least four of the twelve runs, and a backup
running again inside another, where the write-up said it had finished
before the first run. This host was carrying two other Claude sessions
at the time.

The direction of the error is what made it worth acting on. Contention
does not inflate andris's CPU figure, it starves it: the quiet windows
measured *high* (2.96, 2.81, 2.80) and the contended ones *low* (1.03,
0.83, 1.37), consistently. So the threefold spread the write-up
presented as a property of andris was substantially the host's other
work, and "read it as one to three points, not as its median" was the
wrong lesson to publish.

The fix is step 13k, in the rig rather than in the prose: a window is
refused if the machine was short of idle cores while it was open, on
the same principle the rig already applies to a desktop that was not
still. A caveat in `docs/performance.md` would have described one
afternoon; a check makes the figure reproducible for whoever runs it
next. Michael chose the check and offered to keep the machine quiet
while the series re-ran.

**2026-12-17 (AEDT), the rig's validity checks, proved by mutation.**
Each break was made on a copy, run under `timeout`, and the script
restored from the copy rather than with `git checkout`. The three
refusals and the text each printed:

- *The client's frame rate against andris's own.* Halving ryll's count:
  `FAIL: andris marked 29.15 frames a second and ryll received 14.56
  marks a second, 14.59 apart, where 4.37 is the most allowed`.
- *Andris's CPU figure against `/proc`.* Halving the `/proc` figure:
  `FAIL: andris reported 17.10% of a core and /proc says 8.51%, 8.59
  points apart, where 2.00 is the most allowed`.
- *The machine being quiet enough to measure on* (step 13k). Fifteen
  cores loaded: `FAIL: the machine had 0.75 cores idle at its busiest
  point in the window, under the 2 a figure is measured with here, so
  something other than this run was taking the cores and andris's
  figure reads low`. The same invocation on a quiet machine passes and
  reports 15.63 cores idle, so the check was proved in both directions
  rather than only in the direction that fails.

The done criterion about two pages stating a figure differently passes
with two hits to explain rather than none. `docs/running.md:65` says a
33 ms cap is "about 30 frames a second", which is the same arithmetic
decision 4 rests on and predates this phase; and
`docs/performance/flow-control-baseline.md:774` matches only because it
mentions "about 1230 frames". Neither restates a figure this phase
measured.

**One consequence worth flagging for review.** Decision 2's amendment
means this phase now adds production code -- a command-line flag --
which the scope section had ruled out. It is still not an
optimisation, so the measure-don't-optimise rule holds, but a reviewer
who reads the scope section first will find the flag surprising, and
it should be read as production code rather than as rig plumbing.

## Back brief

Phase 13 closes the x11-desktop plan by producing the two numbers it
has never had, and it is the phase most likely to produce a number
that is wrong in a way nobody notices. So the shape is: build a rig
that refuses to report an unvalidatable pass, run it, have Michael
confirm it against the real thing, then write the criteria against
the document rather than the plan.

Two gates for Michael, and they are different in kind:

1. **Before 13d is written** -- the rig's design, decisions 1, 2 and
   3 in particular. A rig is cheap to propose and expensive to redo
   once figures have been published from it, and the question of what
   the still figure is a measurement *of* is the one worth settling
   on paper. *Answered 2026-12-17; see Execution notes.*
2. **13g, the operator pass.** Nothing in the plan can substitute for
   it, and 13h will not set the plan `Complete` without it.
3. **13f, the rig run**, which needs the machine quiet. Michael says
   when.

Two things I decided that a reviewer could reasonably take the other
way. The first is decision 4, rewording the 30 fps criterion so late
in a plan's life -- Michael chose this, and the arithmetic of the
33 ms cap makes the original unmeasurable as written, but reworking a
criterion near the finish is a thing to be uncomfortable about and
the old wording stays visible for that reason. The second is decision
9, carrying a clipboard unit test inside a measurement phase; the
case for it is that the false statement is in this plan's completion
accounting, which is exactly what this phase settles, but a reviewer
who wants it filed as an issue instead is not wrong and the swap is
one step.
