# Phase 1: A baseline on the shaped link

Measure andris where the defect was found, before changing
anything, so that phases 2 and 3 have a number to beat and phase 4
has something to compare against. The rig already exists in
kerbside; what does not exist is a baseline recorded in andris, a
way to read andris's own figures out of a run, and a counter for
the thing this plan is actually about.

Master plan:
[PLAN-flow-control.md](/components/andris/plans/PLAN-flow-control/), phase 1 of five.

**Planning effort: medium.** The master plan assigns medium effort
to phases 1 and 4, "since the rig and the procedure both exist".
That held up: the survey found the rig, its inputs and its outputs
all as documented. What it also found is that one step of this
phase is not mechanical, and step 1d carries it.

## Scope

In scope:

- **A baseline doc**, `docs/performance/flow-control-baseline.md`,
  with the figures, the exact invocation, and every version that
  could move them.
- **A measure of what the ack window makes andris wait**, because
  the quantity this plan is about is not currently counted by
  anything. See decision 2; this is the one item that departs from
  the master plan's "no andris behaviour change in this phase".
- **A parser** that turns a rig case directory into the row the
  doc shows, committed so that phase 4 reads the same figures the
  same way.
- **Seven cells**, as one matrix invocation: the four the spike
  found failing, 150 ms / 2 Mbit heavy, and two controls.

Out of scope, explicitly:

- **Any change to pacing or stream detection.** Those are phases 2
  and 3. If a sub-agent sees the fix, it writes it down and stops.
- **A CI lane.** See decision 8.
- **Vendoring the rig into andris.** See decision 1.
- **Changing what the periodic summary prints**, beyond the one
  field decision 2 adds.
- **#157**, the JPEG fringe. Recorded in the master plan's Future
  work.

## What the survey found

A read-only survey ran against the tree before this plan was
written. It confirmed every line reference in the master plan's
Situation section except two, which have been corrected at source
in that file, along with four of the claims below -- so a reader
of the master plan now sees the corrected version and does not
need to reconcile it with this section.

The survey missed two more, both in `display.rs`: the citations
for `server_drop`'s early return and for `frame()`'s lossy-draw
region named the wrong lines. Review round 2 found them. They are
now cited by function name in the master plan, and that section
says why.

### 1. The rig runs andris, but only as a cross-product

`DISPLAYS`' third field is `streaming_video`, and `helper` is what
puts andris in front of qemu (`run-matrix.sh:105-108`, validated
at `:208-215`, launched at `:392-407` as
`andris --platform qemu --qmp <sock> --ticket-file ...
--listen 127.0.0.1:5910 --no-audio`). The default `DISPLAYS` is a
single `default:...` entry (`:136-137`), so andris is never
selected unless asked for, and `ANDRIS_BIN` is required when it
is (`:211`).

What the master plan implied and the rig does not offer is
per-cell selection. The loop is
`REPEATS x PROFILES x ACTIVITIES x DISPLAYS x CONFIGS`
(`:683-707`), so the same activities run on every profile.
`ACTIVITIES` is `name:fps:noise_bits`, and it defaults to
`idle:0:0 busy:30:3` -- **`heavy` is `heavy:30:8` and is not a
default**, so it must be passed explicitly. Decision 4 settles the
invocation.

### 2. Two of the rig's inputs no sibling script builds

`build-andris.sh`, `build-ryll.sh` and `build-guest.sh` cover
three inputs. Two are not covered and neither exists on this host:

- **`PROXY_BIN`**, a kerbside-proxy release build
  (`make -C rust/kerbside-proxy release`, in kerbside's own Docker
  image).
- **`MOCK_PYTHON`**, a Python with `grpcio` and `kerbside`
  importable. Kerbside's own default is `.tox/py3/bin/python`,
  which is absent here, so this is a venv to create -- and under
  PEP 668 it has to be a venv rather than a host install.

`GUEST_DIR` is the pleasant surprise: `build-guest.sh` reuses
`/boot/vmlinuz-$(uname -r)`, copies a handful of modules and
compiles `guest/keydraw.c` statically. It is seconds, not a kernel
build.

The rig also reaches into `tools/direct-qemu/` for TLS material
and the mock control plane (`run-matrix.sh:128-129`, `:314-320`),
which is what decision 1 turns on.

### 3. The rig captures andris's log and reads nothing from it

Each case directory keeps `andris.log` at
`RUST_LOG=warn,andris=info` (`run-matrix.sh:398`), and
`summarise.py` reads only `keydraw.csv`, the proxy's `/metrics`,
`ss.txt` and `proc.txt`. The spike's `dbus-helper/andris-sessions.txt`
was produced by hand; no script for it is in the rig.

Andris has no control socket and no metrics endpoint. Its
counters reach the outside world only as log lines: a one-line
summary every `STATS_INTERVAL` of 10 s when a frame was sent
(`stats.rs:37`, emitted from `main_channel.rs:189-191`), and a
session-end line on drop (`main_channel.rs:136-150`). The summary
text (`stats.rs:520-560`, sampled in `docs/running.md:973`)
carries `display N kbit/s`, `ack lag N ms`, `jpeg=`, `lz4=`,
`streams created=N destroyed=N`, `stream frames N at N kbit/s` and
`server drops N`.

It does **not** carry `bytes_sent`. That counter exists per
channel (`stats.rs:238`, fed from `channel.rs:337-339`) but the
per-channel byte counters are deliberately left out of the line
(`stats.rs:650-660`). Decision 3 settles what to do.

### 4. `server drops` is zero in exactly the cells that fail

This is the finding that changed the phase most. `server_drop`
sets `next_drop` and then returns early unless a stream is live
(`server_drop` in `display.rs`); only after that does it reach
`stream_server_drop()`. So the counter measures stream-rate
backoff, and in a cell where no stream ever starts -- which is
every failing cell in the spike's table -- it is zero by
construction.

Nothing in andris counts a frame the `room` test suppressed. The
loop knows it happened: `stream_blocked` at `display.rs:243-245`
is precisely that condition, but it is gated on
`stream_frame_due()` as well, so it too is silent with no stream.
The quantity the whole plan turns on is unmeasured. Decision 2.

A second mechanism, found while checking step 1a's brief rather
than by the survey itself, decides how it can be counted at all.
When a frame is due and the window is full the loop does not come
round again: `await_room` is true, so `next_incoming` awaits
`wait_for_room` (`display.rs:330-342`, `channel.rs:578-599`),
which reads the client until an `ACK` opens the window and only
then returns `Incoming::Room`. So `!room` is seen once per
blocking episode, not once per wake, and the loop never spins.
Gating a count on `frame_interval`, which this plan first
specified as its central constraint, would therefore undercount
one long block as a single event rather than guard against
over-counting. What the code can observe directly is the episode
and its length, so that is what is measured.

### 5. One cell was not expected to produce a figure

At 150 ms / 2 Mbit the spike's helper timed out on every repeat,
busy and heavy, and a rerun with `ACTIVITY_DELAY=12 WARMUP=14`
failed the same way (`dbus-helper-measurements.md:507-512`); the
summary shows `nan` (`dbus-helper/summary.md:31,34`). The relay
with streaming off also failed on 150:2 heavy, which is why the
spike's table says "not shown" there
(`dbus-display-spike.md:36,77`). Decision 6.

**This did not hold when it was run.** At 150 ms / 2 Mbit busy
the run took 40 samples from each of two repeats with no
timeouts, p50 6139 ms. Only the heavy cell timed out. The
mechanism of the old failure turned out to be specific:
`keydraw-latency.py` gives up if its one unmeasured probe press
draws nothing within 15 s, and this run's probe got through.
Decision 6 and the definition of done are corrected below.

### 6. `build-andris.sh` defaults to the spike's commit

`ANDRIS_REF` defaults to `440b782`, the sha the spike measured
(`build-andris.sh:33`), and the script clones `ANDRIS_SRC` and
checks out that ref before `make release FEATURES=qemu`
(`:45-62`). It builds committed refs only: there is no
uncommitted-tree option, and the plan branch's own HEAD is a
plan-only commit. Decision 5.

### 7. `docs/performance/` is new, and the ratchet does not mind

`docs/performance/` does not exist. `docs/index.md` is a flat
bullet list of `- [Title](/components/andris/plans/file/) - description`, with no mkdocs
nav to update.

The source-size ratchet (`.pre-commit-config.yaml:30-48`,
`tools/source-size-ratchet.py`) counts only files whose extension
is in `SOURCE_EXTENSIONS`, and `.md` is not among them -- so the
doc is free. A new script in `tools/` is not: it is counted, and
the ratchet also rejects a run of more than 15 consecutive comment
lines. Kerbside's `run-matrix.sh` has a header comment far longer
than that, so a copied header would trip it. Decision 9.

### 8. Andris has no performance rig or lane today

Nothing in the `Makefile`, `.github/workflows/` or `andris/tests/`
shapes a link or measures latency. `make e2e-kerbside` runs andris
through kerbside's demo stack unshaped, at `KERBSIDE_REV` 2d9ee91
(`Makefile:31-33`). `make ryll-headless` builds the ryll that
`Cargo.lock` pins, which is **not** the rig's pinned ryll
(`0d140b3`, with `ryll-surface-drawn-rect.patch` applied). Two
ryll revisions will be in play, and the doc has to say which
produced the figures.

## Decisions

1. **The rig is driven from a kerbside checkout, not copied into
   andris.** It depends on `tools/direct-qemu/` for TLS and the
   mock control plane, so `tools/shaped-link/` is not
   self-contained, and a vendored copy would drift from the
   kerbside numbers this baseline is meant to be comparable with.
   Andris gets a runbook that names a kerbside sha, not a copy.

2. **This phase adds one measurement: how often a due frame waits
   for the ack window, and how long.** The master plan says phase
   1 changes no andris behaviour. This is the exception, and it is
   deliberate.

   The reasoning, because this is the decision most likely to be
   argued with: the purpose of a baseline is to give phase 4 a
   "before" number for the mechanism the plan is about, and that
   number does not exist in any form. Survey finding 4 rules out
   `server drops` as a stand-in -- it is zero in exactly the cells
   that matter. The alternative is to add it in phase 2, as part
   of the change, which means phase 4 compares an "after" against
   nothing and the plan's central claim stays unmeasured on its
   own terms.

   What is counted is the wait, not a synthesised number of frames
   that did not happen. Finding 4's second half is why: the loop
   blocks in `wait_for_room` until an `ACK` arrives, so an episode
   is the unit the code can see, and a frame count could only ever
   be that episode's length divided by `frame_interval`. The pair
   of figures -- how many times a due frame waited, and how long
   in all -- carries everything a suppressed-frame count would,
   against an interval the reader can compare it to directly:
   "4.2 s of this 10 s interval" is the finding, and the frame
   count is that over the cap. `Timing` (`stats.rs:115-138`)
   already records this shape, a total and a count, and the
   summary already diffs one of them per interval.

   What makes the exception safe is that it is observability only:
   one `Timing` recorded in the display loop, one field in a log
   line that already exists, no new message, no new config, no
   change to what the loop decides. Nothing on the wire moves, and
   in particular no arm is added to the `select!`: a measurement
   that woke the loop in order to count would be the behaviour
   change this decision claims not to make. The scope is held to
   that, and a sub-agent that finds itself changing a decision has
   left the step.

3. **Bytes are derived and labelled as derived.** The summary
   prints a display rate, not `bytes_sent`, and exposing the
   per-channel counters would mean re-litigating `stats.rs`'s
   `LEFT_OUT` list, which is a deliberate design and not this
   phase's business. The doc records `display kbit/s` and
   `kB written in all` as the rig reports them, and any byte
   figure it quotes says it is rate times elapsed.

4. **One matrix invocation, not seven runs.**

   ```
   PROFILES='20:50 80:10 80:5 150:2' \
   ACTIVITIES='busy:30:3 heavy:30:8' \
   DISPLAYS='helper:qemu-system-x86_64:helper:$GUEST_DIR' \
   CONFIGS='relay:0:0' REPEATS=2 \
   tools/shaped-link/run-matrix.sh
   ```

   That is eight cells for the seven wanted; 20 ms / 50 Mbit heavy
   comes along free and is kept rather than excluded, since
   kerbside has a figure for it to check against. Roughly 1 to
   1.5 hours at two repeats.

5. **The baseline sha is on `develop`.** `build-andris.sh` builds
   committed refs only, and a baseline nobody can rebuild from a
   public ref is not a baseline. Pin `origin/develop`'s head at
   the time of the run, record the sha, and do not pin the plan
   branch.

6. **150 ms / 2 Mbit is run and recorded for whatever it gives.**
   Not skipped. This decision originally said both its cells would
   be recorded as timeouts, because that is what the earlier
   measurement found and reproducing it meant timing out too.
   Corrected after the run: busy gave 80 samples with no timeouts
   at a p50 of 6139 ms, and only heavy timed out. The page records
   each cell as it came, says which earlier result it is being
   compared with, and distinguishes a cell that timed out from one
   whose repeat never cleared the sampler's probe press.

7. **The doc is `docs/performance/flow-control-baseline.md`**,
   linked from `docs/index.md` in the same commit. A measurement
   nobody can find gets taken twice.

8. **No CI lane.** The rig wants qemu, Docker, a user namespace
   and 1.5 hours. It is run by hand, and the runbook is the
   deliverable instead. Revisit only if phase 4 wants a regression
   guard, and then as its own decision.

9. **The parser is a short script with its prose in the doc.**
   `tools/` is inside the source-size ratchet and the comment-block
   limit is 15 lines, so the explanation lives in
   `docs/performance/flow-control-baseline.md` and the script
   carries a few lines pointing at it. This also satisfies the
   standing rule against long scripts embedded elsewhere.

## Step plan

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 1a | medium | sonnet | none | **Measure the wait the ack window imposes.** Read decision 2 and survey finding 4 first, both halves of it. Add one `Timing` field to `Stats` in `andris/src/server/stats.rs` beside `ack_lag` (`:200`), following exactly how `ack_lag` is declared, recorded (`:270-272`), snapshotted (`:371`, `:431`) and listed in the `timings:` macro call at `:508`, so that the summary diffs it per interval as it does the others. Record it in `andris/src/server/display.rs`'s loop at the one point that observes the wait: the `select!` arm `incoming = next_incoming(&mut display.conn, await_room)` yields `Incoming::Room` (`:271-274`) only once `wait_for_room` has blocked for an `ACK`, so record `now.elapsed()` there, `now` being the `Instant` taken at the top of that iteration (`:230`). **Non-obvious constraints:** add no `select!` arm, no deadline field and nothing else that changes when the loop wakes -- the arm already exists and `await_room` is already `wanted && cap_open`; do not reuse or touch `next_drop`, which `server_drop` owns; and `wanted` is `damage_pending || refresh_due`, so a refresh waiting on the window is counted too, which is correct and is what the doc comment should say. Render it in the periodic summary (`stats.rs:520-560`) as one field, `window waits {count} for {total} ms`, immediately after `server drops {}`, and update the sample at `docs/running.md:973` and the bullet list under it to match. Add or remove no other field, and do not touch the `LEFT_OUT` list. Add a unit test in `stats.rs`'s test module that the count and the total are what was recorded and that the interval diff is per-interval, following the existing summary tests near `:920-940`. Do not touch `updates/`, `channel.rs` or any pacing decision. Commit subject: "Measure the wait the ack window imposes." |
| 1b | medium | sonnet | none | **Parse andris's figures out of a rig run.** Write `tools/parse-andris-session.py`, taking one rig case directory and emitting one row: the case name, `display kbit/s`, `ack lag ms`, `jpeg=`, `lz4=`, `streams created`, `server drops`, the new window-wait count and total, and `kB written in all`. The input is `andris.log`, whose two relevant line shapes are the periodic summary (`stats.rs:520-560`) and the session-end line (`main_channel.rs:136-150`); read those two functions for the exact text rather than guessing, and prefer the session-end line where both carry a figure. A case with no session (the 150 ms / 2 Mbit timeouts) must emit a row saying so rather than failing. Keep comment runs under 15 lines (survey finding 7) and put the explanation in the doc instead. Add a test with a captured sample log fixture. Commit subject: "Parse andris's session figures from a rig run." |
| 1c | medium | sonnet | none | **Bring the rig up, and prove it on one cell.** Read decisions 1, 4 and 5. Produce the five inputs: `build-guest.sh`, `build-ryll.sh` and `build-andris.sh` (pass `ANDRIS_REF=<the develop sha the management session gives you>`) from `kerbside/tools/shaped-link/`, plus the two nothing builds -- `make -C rust/kerbside-proxy release` in kerbside, and a venv with `grpcio` and kerbside installed (a venv, not a host pip: PEP 668). Then run **one** smoke cell, `PROFILES='80:10' ACTIVITIES='busy:30:3' REPEATS=1`, under `timeout 45m`, and check it against kerbside's figure for that cell (helper p50 106 ms, `dbus-helper/summary.md`). Write `docs/performance/flow-control-baseline.md` as far as the runbook: every command, every version, the host, and the directory layout the rig produced. Leave the results table empty with a note that 1d fills it. **Stop and report before the full matrix** -- see the back brief's gate. If the rig will not come up, report what failed and stop; do not improvise around it. Commit subject: "Add a shaped-link runbook for andris." |
| 1d | high | opus | none | **Run the matrix and interpret it.** Read every decision, and survey findings 3 to 6. Run decision 4's invocation under `timeout 3h`, then `summarise.py` and 1b's parser over the results. Fill the table in `docs/performance/flow-control-baseline.md`: p50, p95 and max per cell, andris's own figures beside them, and "no sample, timed out" where that is the answer. High effort because the judgement is in reading it: a cell that timed out as the spike's did is a reproduction, a cell that failed because the rig broke is not, and the markers to tell them apart are `andris-died` and `setup-failed` (`run-matrix.sh:174-197`) plus `summarise.py`'s exclusion of those repeats. Record the variables that could move the figures against the spike's: this host's qemu version against the spike's, the ryll pin (`0d140b3`) against `Cargo.lock`'s, and the kerbside sha. State plainly where the baseline does not reproduce the spike and what you think accounts for it. Do not fix anything you find. Commit subject: "Record a shaped-link baseline for andris." |

## Execution notes

- **Departure from this plan, 2026-12-11, before any step ran.**
  Step 1a was specified as a counter gated once per
  `frame_interval`, mirroring `next_drop`. Checking that brief
  against the tree showed its premise was wrong: the loop blocks
  in `wait_for_room` rather than coming round again, so the gate
  would have undercounted a long block instead of guarding
  against over-counting. Survey finding 4, decision 2, step 1a,
  1b's figure list, one risk row and the done criteria were
  rewritten to measure the wait itself. The second half of
  finding 4 records the mechanism.
- **Second departure from step 1a, 2026-12-11, after the matrix
  ran, and this one makes the baseline's figures a lower bound.**
  Step 1a named one recording point -- the display loop's
  `Incoming::Room` arm -- and told the step not to touch
  `channel.rs`. That brief was wrong, and the matrix ran on it:
  `Display::send` and `send_msg` call `wait_for_room` before
  *every* message, so a frame that began with room and ran out of
  it between its own draws waited unrecorded, and the slow cells
  are exactly the cells where a frame's messages outnumber the
  window's room. The counter now lives in
  `ChannelConn::wait_for_room`, which marks the wait, and in the
  `ACK` handler, which records it: every call site is covered,
  including the cursor channel, and a new one cannot forget.
  Timing it at the `ACK` rather than before the `select!` also
  disposes of the question step 1a's brief raised about which
  `Instant` to start from -- there is no longer a separate one --
  and keeps a wait a `select!` arm cancels and the next pass
  resumes as one episode. Two tests came with it: an integration
  test that a wait taken between a frame's draws is recorded, and
  a unit test that one wait is one episode however often it is
  cancelled and whichever `ACK` ends it. The baseline page and the
  master plan's phase 2 section both now say the matrix's totals
  are a floor, and phase 2 re-measures before resting on them.
- **Step 1b ran before 1c, not beside it.** This plan's order note
  allows either. Both steps run `pre-commit` in the one worktree,
  and the execution model's warning about two steps tripping over
  each other's half-finished work applies. 1b's row was also
  extended twice in review: the parser takes more than one case
  directory and emits JSON lines, so that 1d needs one invocation
  rather than eight, and each record carries a count of periodic
  metrics lines, so that a cell which never served a frame can be
  told from one whose session-end line was lost. The rig stops
  ryll before andris and andris handles SIGTERM, so a cell that
  served a client does log the session end the parser reads.
- **Step 1d ran a second control cell that its row did not ask
  for, and the plan is the better for it.** The smoke cell's
  mismatch against the earlier figures was attributed, in the
  commit that recorded it, to andris having changed between the
  two commits. Building `440b782` and running the identical cell
  disproved that, and building the proxy at October's `177fb7e`
  disproved the next suspect too, leaving the host kernel as the
  only variable not excluded. An unexplained mismatch is escalated
  rather than averaged away, which is what this plan's risk table
  asked for.
- **The matrix took 48 minutes, not the 90 estimated** in decision
  4, at two repeats over eight cells.
- **Processes.** Every rig run goes under `timeout`, one per run.
  The rig starts qemu, ryll, a proxy and andris inside a user
  namespace, and a Bash-tool timeout kills the shell and not the
  children. Before any step reports done, nothing it started is
  still running.
- **The scratch directory.** `WORKDIR` goes under the session
  scratchpad, not in the repo and not in `/tmp`. The results are
  large; the doc keeps the figures and the repo keeps no raw
  output except 1b's test fixture.
- **Cargo.** `make`, in Docker, never on the host. Both
  `build-andris.sh` and `build-ryll.sh` already do this.
- **Order.** 1a before 1d, because the counter has to be in the
  binary the matrix measures. That makes decision 5 slightly
  awkward and it is not a contradiction: the baseline sha is a
  `develop` sha *plus* 1a, and the doc says so, naming the branch
  sha it actually built. Phase 4 rebuilds from the same two
  points.
- 1b can run in parallel with 1c.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| The rig does not come up on this host: a different qemu, a user namespace that will not nest, a missing `tc`. | 1c is a single smoke cell before 1.5 hours are committed, and the back brief gates on it. The survey checked the host's `unshare -rn`, `/usr/sbin/tc`, `ethtool`, `/dev/kvm`, qemu 10.0.13 with `-display dbus`, and the `andris-dev` and `ryll-dev` images, so the known unknowns are the proxy build and the grpc venv. |
| The baseline does not reproduce the spike, and nobody can say why. | 1d records the versions that differ before it interprets anything, and "does not reproduce, and here is the variable I suspect" is an acceptable result. An unexplained mismatch is escalated, not averaged away. |
| 1a measures something other than what it claims: a wait charged to the window that belonged to the frame cap, or a total counted twice. | The record goes at the one point reachable only by a completed `wait_for_room`, where `cap_open` is already true. The brief says so and asks for the test; the management session reads the test, not just the field. |
| The new summary field breaks something that parses the line. | Only 1b's parser and `docs/running.md:973` read it; both are updated in the same phase. Grep for other readers before 1a commits. |
| Step 1d grows into fixing the pacing once the numbers are in front of it. | The brief says do not fix. Phases 2 and 3 exist, and a finding goes in the doc. |
| The 150 ms / 2 Mbit cells burn their timeouts and extend the run past its budget. | Decision 6 accepts them; `timeout 3h` bounds the whole matrix. |

## Definition of done

- `docs/performance/flow-control-baseline.md` exists and is linked
  from `docs/index.md`.
- That page names: the andris sha built, the ryll sha
  (`0d140b3`) and patch, the kerbside sha, the qemu version, the
  host, and the date. A reader can rebuild every binary from it.
- The exact `run-matrix.sh` invocation is in the page, and the
  directory layout the page cites matches what that invocation
  produced.
- The page carries p50, p95 and max for every cell that yields
  them, with the earlier result cited beside it, and says for each
  cell whether that is a figure, a timeout, a repeat whose probe
  press drew nothing, or a session that served no frame. (Revised:
  this criterion asserted that 150 ms / 2 Mbit busy and heavy would
  both read "no sample, timed out". Busy produced a figure.)
- For each cell the page states whether it reproduces the spike's
  helper figure, and for each that does not, what differed.
- Andris's periodic summary carries how many times a due frame
  waited for the ack window and how long it waited in all, and
  `docs/running.md:973`'s sample shows it.
- A test fails if that field's count or total is not what was
  recorded, or if the summary stops diffing it per interval.
- The display loop gained no `select!` arm and no new deadline:
  `git diff origin/develop...HEAD -- andris/src/server/display.rs`
  adds no `sleep_until`.
- `tools/parse-andris-session.py` turns one case directory into one
  row, has a test with a fixture log, and emits a row rather than
  an error for a case with no session.
- `git diff origin/develop...HEAD --stat` shows no change under
  `andris/src/server/updates/`. `channel.rs` does change, which the
  step 1a brief had forbidden: see *Second departure from step 1a*
  above. The counter had to move into `ChannelConn::wait_for_room`
  and the `ACK` handler to cover every call site, and the baseline's
  figures are a lower bound because the matrix ran before it did.
- `pre-commit run --all-files` passes, and the source-size ratchet
  needs no new baseline entry -- or the entry is in the diff with
  a sentence saying why.
- `make lint` and `make test` pass, in Docker.
- Nothing the phase started is still running.

## Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.

**A gate at 1c.** Stop after the smoke cell and report, before
starting the full matrix. The management session decides whether
to proceed. The reason is that a rig whose control cell does not
land near kerbside's 106 ms makes every later figure in this plan
uninterpretable, and finding that out costs five minutes at 1c and
ninety at 1d.
