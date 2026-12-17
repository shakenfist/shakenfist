# Flow control phase 4: re-measure, and the spike's verdict

Planning effort: medium, as the master plan's *Planning effort*
section sets for this phase. The rig and the procedure both exist;
what this phase adds is a reference configuration nobody has run on
it, and the judgement about what the numbers mean.

Review effort: high. The master plan is explicit that the
measurement phases "get reviewed harder, not more softly: a figure
nobody checked is worse than no figure", and that the management
session reads the raw results rather than the summary.

## Scope

In scope:

* Re-running the cells the D-Bus display spike's conditional no-go
  rests on, at a known andris commit, on a named host, on a stated
  date, with `streaming-video=off` and `streaming-video=all`
  measured in the same run as the helper.
* Recording the figures in `docs/performance/flow-control-baseline.md`.
* Recording the verdict in kerbside's
  `docs/performance/dbus-display-spike.md`, either way, and
  correcting what phases 2 and 3 made stale in kerbside's two spike
  pages.
* Deciding the fate of `--display-byte-budget`, which open question
  8 left to this phase.
* A second run with the budget turned off, so that phase 2's
  contribution can be separated from phase 3's.

Out of scope:

* Any change to pacing or stream detection. If the numbers show
  something is still wrong, this phase records it and files it; it
  does not fix it. Phase 5 is the push audit, and anything this
  phase finds is a candidate for Future work or an issue, not for a
  tenth commit here.
* The `80 ms / 50 Mbit` profile. The spike measured it, phase 1 did
  not adopt it, and neither of its cells is one the criterion turns
  on.
* Splitting `andris/src/platform/damage.rs`. It is 9 lines under the
  ratchet and is already in the master plan's Future work. This
  phase must not touch that file; if a step needs to, stop and
  raise it.
* The unshaped and idle rows of the spike's table. The rig shapes
  the link by construction.

## What the survey found

Checked against `545ace9`, with every claim located. The management
session verified the four load-bearing ones itself; the rest are the
survey's with references given so a reader can check them.

**The flag does turn phase 2 fully off, and that is worth knowing
precisely.** `--display-byte-budget` is defined at
`andris/src/config.rs:201-215` with its default at `:37-40`
(256 KiB), and `0` becomes `None` at `:505-506`. With no budget,
`DisplayOptions::ack_window()` (`andris/src/server/display.rs:218-230`)
returns `ACK_WINDOW` = 20 (`andris/src/server/channel.rs:38`) rather
than `BUDGET_ACK_WINDOW` = 4 (`display.rs:180`), and the message
ceiling is a window-independent constant,
`MAX_UNACKED_MESSAGES` = 41 (`channel.rs:44`), which is what the old
`2W+1` came to at W=20. So `--display-byte-budget 0` reproduces
pre-phase-2 display pacing exactly, and `budget waits` reads 0
(`docs/running.md:1161-1168`).

**But the flag isolates phase 2 only.** Phase 3's counting is
unconditional -- `heat.rs` has no flag -- so budget-off still carries
it. The comparison the flag buys is phase 2 + phase 3 against phase 3
alone, not new against old. Recovering the pre-plan condition needs an
older sha through `ANDRIS_REF`, which `build-andris.sh:41` supports
and defaults to a now-stale `440b782`. The master plan's phase 4
section (`:551-552`) does not say this, and phase 2's plan
(`PLAN-flow-control-phase-02-pacing.md:367-368`) says the opposite --
that phase 4 measures old against new "in one matrix run". It cannot:
`ANDRIS_ARGS` is read once per invocation
(`kerbside/tools/shaped-link/run-matrix.sh:190`) and applies to every
helper display in it. Both ways is two runs. Both claims are
corrected at source in this planning commit.

**The rig already supports the references, and no andris run has
used them.** `run-matrix.sh:215-229` accepts a display whose
`streaming_video` is `off`, `all`, `filter`, `default` or `helper`,
and several displays can run in one invocation. Every andris run
recorded on the rig -- phase 1's matrix
(`flow-control-baseline.md:140-150`), phase 2's two cells (`:606-619`)
and phase 3's one cell (`:721-726`) -- passed `DISPLAYS` a helper and
nothing else. So the `streaming-video=off` figures the spike's
criterion is stated against have only ever been measured in October,
in kerbside's own run
(`kerbside/docs/performance/dbus-helper/summary.md:19-64`, table at
`dbus-display-spike.md:60-75`), under a host load average the spike
records as 5 to 21.

**The criterion, verbatim.** `dbus-display-spike.md:34`: level with
or better than the better of `off` and `all` in most cells, "and
never worse than `streaming-video=off`". Its pass condition
(`:213-220`) names the four cells that failed plus 150 ms / 2 Mbit
heavy, and says a projection is not a pass. The failing cells, from
`:60-75`: 80/10 heavy (off 2039 ms, helper 3492), 80/5 busy
(371, 3263), 80/5 heavy (4952, 6931) and 150/2 busy (869, over 15 s).
At 150/2 heavy both sides read "over 15 s", so that cell has no
usable `off` figure at all.

**Two of the corrections the master plan asks for are wrong.**
`transcoding-spike.md:303-306` is quoted correctly and is still
there verbatim. But `:42`, `:165` and `:333` do not describe andris
as paced on the socket: `:42` is the transcoder, `:165` compares the
transcoder against the relay, and `:333` is a recommendation made to
the D-Bus spike. The real second target is `:460`, "Andris: socket
pacing, and the JPEG fringe". The survey also found three statements
the master plan misses, all in `dbus-display-spike.md` and all stale
after phases 2 and 3: `:42-45`, `:166-179` (heat recorded on send,
citing `heat.rs` at `440b782`) and `:181-189` (andris paces on a
message-counted window of 20).

**Cost.** Phase 1's eight cells at two repeats took 48 minutes
(`flow-control-baseline.md:374-377`) against the page's own 90-minute
estimate, with one helper display. Three displays is roughly three
times that. The guest, ryll, the venv and the proxy binary are
reusable as phase 3 reused them (`:712`); only andris needs building,
which is minutes in Docker.

**Also already shipped:** `flow-control-baseline.md:606-675` records
post-phase-2 figures for two cells and `:694-803` post-phase-3
figures for 150/2 busy, including that the JPEG warm-up was 8 to 12
draws rather than the 20 the spike feared (`:743`). Nothing is
recorded in kerbside. `:777-783` states the separation problem this
phase closes. Nothing in ryll's documentation states andris's ack
window or pacing, so the master plan's claim that ryll needs no
change holds.

## Decisions

### 1. `off` and `all` are measured in the same run as the helper

The criterion compares the helper against `streaming-video=off` in
the same cell. Every figure we hold for `off` was taken in October
under a host load average of 5 to 21, and
`flow-control-baseline.md:369-372` permits a latency comparison
against October while refusing one for anything else. So comparing
against October is defensible, and this phase does not do it.

Three reasons. The margins at 80/10 heavy are the kind a load
average of 5 to 21 can manufacture -- off 2039 ms against a helper
that phases 2 and 3 may well land near 1800 -- and a verdict turned
on that margin is not a verdict. The 150/2 heavy cell has no `off`
figure at all, only "over 15 s", so the criterion cannot be
evaluated there without running it. And the rig does this for free:
`off` and `all` need qemu and the guest, not an andris build, so
the cost is wall clock and nothing else.

The cost is real: three displays rather than one, so roughly 2.5
hours rather than 48 minutes. That is the decision most likely to be
argued with, and the argument against it is good -- the baseline
sanctions the October latency comparison, so this is extra work the
letter of the plan does not demand. It is still right. The whole
phase exists to turn a verdict that a previous measurement left
conditional, and the master plan's own standard is that a projection
is not a pass. Paying two hours of a host that is otherwise idle to
remove the last confound from the comparison is the cheapest part of
this phase.

### 2. Both ways on the flag is two runs, and it isolates phase 2

Stated because phase 2's plan says otherwise and a reader will
otherwise try to do it in one. Run B carries
`ANDRIS_ARGS='--display-byte-budget 0'`, which is pre-phase-2 display
pacing with phase 3's counting still in place. What it answers is
"how much of the improvement is the budget", not "old against new".

### 3. All eight phase 1 cells, not the spike's five

The spike's pass condition names five. The master plan's review
checklist requires the phase 1 control cells to be unmoved or the
regression argued, and the controls are 20/50 busy, 20/50 heavy and
80/10 busy (`flow-control-baseline.md:447-451`). Running the five
and asserting the controls from phase 1's figures would be the same
mistake as decision 1 refuses. Eight cells it is, and the
three-display configuration applies to all of them, which also gives
the controls a same-run reference they have never had.

### 4. The fourth corner comes from phase 2's figures, not a third run

With run A (budget on, heat on) and run B (budget off, heat on), and
phase 1's baseline (neither), three corners of the 2x2 are covered.
The fourth -- budget on, heat off -- is `22c9f8d`, which phase 2
already measured for two cells (`flow-control-baseline.md:606-619`).
A third full run at `ANDRIS_REF=22c9f8d` is not scheduled.

It becomes scheduled under one pre-committed condition: if run B
shows the budget off is *better* than the budget on in any criterion
cell, the attribution matters and the third run happens for the cells
where it differs. Otherwise the budget is a win or neutral, phase 2
and phase 3 compose, and two runs have said everything.

### 5. The verdict is recorded in kerbside, and the PR is staged, not sent

The verdict lives in kerbside, so this phase produces a kerbside
branch with the verdict and the corrections. Kerbside is Mikal's own
project, so the upstream rule does not apply to it, but opening the
pull request is still a separate ask, and the back brief gates it.
Nothing is pushed to kerbside without his word in the session.

### 6. The flag's fate is decided by the numbers, by a rule set now

Open question 8 says a flag that outlives its measurement is debt,
and leaves the decision here. The rule, pre-committed so that the
numbers decide it rather than the other way round:

* If the budget on is no worse than the budget off in every cell,
  `--display-byte-budget` is removed and the budget becomes
  unconditional. The flag existed to measure; the measurement is
  this phase.
* If any cell is better with the budget off, the flag stays, that
  cell is named in `docs/running.md`, and why it is better is
  recorded as an open finding.

"No worse" means within 10% or 5 ms, whichever is larger, on the
pooled p50.

### 7. The verdict rule, also set now

The latency criterion passes if, in each of the five cells the
spike's pass condition names, the helper's pooled p50 is no greater
than `streaming-video=off`'s pooled p50 in the same cell of the same
run. A cell where either side fails to draw within the rig's limit
counts as a failure for that side. If the criterion passes, the
verdict becomes go, the other two criteria having passed already --
"narrowly" for reachable sources (`dbus-display-spike.md:36`), which
is worth repeating rather than smoothing over. If it does not pass,
the phase records which cells are left and what is unexplained, and
the plan is still Complete: the master plan says so at `:669-673`.

### 8. Controls: 10% or 5 ms, whichever is larger

Same threshold as decision 6, for the same reason -- the rig's own
repeat-to-repeat spread is a few milliseconds on the fast cells, and
a percentage alone would flag noise at 41 ms.

## Step plan

Steps run in sequence; each depends on the one before it. 4b and 4c
are rig runs on Mikal's host and are gated in the back brief.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | medium | opus | none | Confirm the rig's prerequisites and prove the three-display configuration before anything long runs. Read `docs/performance/flow-control-baseline.md:57-150` for the build and invocation recipe. Reuse the guest, ryll binary, venv and proxy binary from phase 3 if they are still present under this session's scratchpad; rebuild only what is missing, and say which. Build andris with `ANDRIS_REF=<phase 4 head sha>` (never a branch name; `build-andris.sh:41` defaults to a stale `440b782`). Then run the smoke cell -- one profile, one repeat -- with `DISPLAYS` naming three displays, `off`, `all` and `helper`, to prove the configuration works. Run under `timeout 45m`. Report the andris sha the build printed, which artifacts were reused, and the smoke cell's three figures. Commit subject: "Prove the rig's reference displays." |
| 4b | medium | opus | none | The verdict run. Eight cells, two repeats, three displays, budget at its default. `PROFILES='20:50 80:10 80:5 150:2' ACTIVITIES='busy:30:3 heavy:30:8' CONFIGS='relay:0:0' REPEATS=2`, `DISPLAYS` as 4a proved, under `timeout 4h`. Do not change andris. Report the raw results directory path, the per-cell p50/p95/max for all three displays, and `parse-andris-session.py --tsv` output for every helper case. Report any `andris-died` or `setup-failed` marker. Do not interpret the figures against the criterion; that is the management session's. Commit subject: "Measure the shaped link with references." |
| 4c | medium | opus | none | The isolation run. Same eight cells and repeats, helper display only, `ANDRIS_ARGS='--display-byte-budget 0'`, same andris binary as 4b, under `timeout 2h`. Confirm from the run log that the argument reached andris and that `budget waits` is 0 in every session, which is how you know the flag took effect. Report the same figures as 4b. Commit subject: "Measure the link with the budget off." |
| 4d | medium | opus | none | Write the results into `docs/performance/flow-control-baseline.md` as a new section, following the shape of the phase 2 (`:606`) and phase 3 (`:694`) sections: differing version rows, the invocation, the figures tables, what the run shows, limits and anomalies. Append only; do not edit the phase 1, 2 or 3 sections. State the host, the date with its timezone, the andris sha, and the cells not run with the reason. Commit subject: "Record the re-measurement." |
| 4e | medium | opus | none | On a branch in the kerbside checkout, update `docs/performance/dbus-display-spike.md`: the verdict at `:26-36` and its latency row, the figures table at `:60-75` gaining the new measurement, and the pass condition at `:213-220` recorded as met or not met. Also correct what phases 2 and 3 made stale: `:42-45`, `:166-179` (heat recorded on send, citing `heat.rs` at `440b782`) and `:181-189` (message-counted window of 20). Leave the work uncommitted and report the diff; do not push and do not open a pull request. Commit subject: "Record the spike's verdict." |
| 4f | medium | opus | none | Same kerbside branch: `docs/performance/transcoding-spike.md:303-306` ("A narrower window would only add round trips", which phase 2 contradicts) and `:460` ("Andris: socket pacing"). Check the whole file for any other statement of andris's window or pacing before you finish, and report what you found rather than assuming the list is complete. Do not touch `:42`, `:165` or `:333`: they are about the transcoder and a recommendation to the spike, not about andris, and the master plan's claim that they describe andris has been corrected. Commit subject: "Correct what andris's pacing is said to be." |
| 4g | medium | opus | none | Apply decision 6's rule to the measured numbers, which the management session will have decided by then and will state in the brief. Either remove `--display-byte-budget` and make the budget unconditional -- `config.rs:201-215`, `:37-40`, `:505-506`, the plumbing to `DisplayOptions`, and `docs/running.md` -- or keep it and document the cell that justified it. Removing it means the budget is no longer `Option`; prefer the correct shape over the smaller diff. Run `make lint`, `make test`, and `make test FEATURES=qemu`, which compiles the qemu platform the plain target does not. Commit subject: "Settle the byte budget's flag." |
| 4h | medium | opus | none | Close the plan out as far as this phase can: the master plan's success criteria checked one by one against the tree and the new figures, `docs/plans/index.md`'s row and description, and the Future work entries this phase's findings add. Do not mark the plan Complete -- phase 5 is the push audit. Report each success criterion as satisfied, not satisfied, or satisfied by phase 5. Commit subject: "Take stock before the push audit." |

## Risks and mitigations

* **The three-display run takes longer than estimated and is
  interrupted.** 4a's smoke cell proves the configuration first, and
  every run is under `timeout`. If 4b is interrupted, its partial
  results directory is reported rather than discarded, and the
  management session decides whether to re-run whole or in parts.
* **A rig run leaves qemu, ryll, the proxy or andris alive.** The
  baseline warns that stopping the shell does not stop them. Every
  step runs under `timeout`, and the management session checks for
  survivors with `ps` -- never with a `pgrep -f` whose pattern
  matches its own command line, which cost this plan time in phase 3.
* **The figures disagree with phase 3's single-cell run.** That is a
  finding, not an error: phase 3 measured one cell with one
  configuration. The management session reconciles them in 4d rather
  than quietly preferring the newer.
* **A control cell regresses.** Decision 8 sets the threshold, and
  the master plan requires the regression be argued rather than
  noted. If one regresses, 4d states it and 4h files it.
* **The verdict is still no-go.** Decision 7 covers it, and the plan
  is Complete either way. The failure mode to avoid is a phase that
  ends "the numbers should improve".
* **4g's removal touches the config plumbing late in the phase.**
  It is the only code change in the phase, and it lands after every
  measurement, so nothing measured depends on it. `make test
  FEATURES=qemu` is in its brief because `make test` alone compiles
  none of the qemu platform.

## Definition of done

Falsifiable, and each checked by the management session rather than
reported by a step:

- [x] `pre-commit run --all-files` passes on the phase branch.
- [x] `make lint`, `make test` and `make test FEATURES=qemu` pass,
      cargo in Docker and never on the host.
- [x] `docs/performance/flow-control-baseline.md` gains a section
      naming the host, the date with its timezone, the andris sha
      the build printed, and the cells not run with the reason.
- [x] That section reports eight cells for the helper and, for each,
      a same-run `streaming-video=off` figure.
- [x] Every figure in it is reproducible from a results directory
      whose path the section gives.
- [x] The three phase 1 control cells are each within 10% or 5 ms of
      their phase 1 figure, or the regression is stated with the
      reason it was accepted.
- [x] `kerbside/docs/performance/dbus-display-spike.md`'s latency
      row says whether the criterion passed, with the figures, and
      its pass condition at `:213-220` is marked met or not met.
- [x] `kerbside/docs/performance/transcoding-spike.md` no longer
      says a narrower ack window would only add round trips, and no
      longer describes andris as paced on the socket at `:460`.
- [x] No fact about andris's pacing is stated differently in andris
      and in kerbside. Check by grepping both repositories for
      `ACK_WINDOW`, "ack window" and "socket pacing".
- [x] `--display-byte-budget` is either gone from `config.rs`,
      `docs/running.md` and `--help`, or still present with the cell
      that justifies it named in `docs/running.md`.
- [x] Decision 6's rule was applied to the measured numbers, and the
      Execution notes say which branch of it was taken and on what
      figures.
- [ ] The master plan's success criteria are each marked satisfied,
      not satisfied, or satisfied by phase 5.
- [x] `andris/src/platform/damage.rs` is byte-identical to its state
      at `545ace9`: `git diff 545ace9 -- andris/src/platform/damage.rs`
      is empty.
- [x] Every touched `.rs` file is under the 1500-line ratchet.
- [x] The Execution notes record the date, the runs' wall-clock
      times, and any departure from this plan.
- [x] No process started by a rig run is still alive, verified with
      `ps` and reported.
- [x] The kerbside branch exists with its diff, and whether it was
      pushed or opened as a pull request is recorded.

Sixteen of the seventeen were verified by the management session on
2026-12-16 and are ticked above. The item on the master plan's
success criteria is not: each criterion was checked and reported in
the session, but no mark was ever written into the master plan, so
the tree does not carry the result. Phase 5's step 5g records a
verdict with evidence for each of the eleven. The item on pacing
facts stated consistently across the two repositories passed on a
stated judgement rather than on a clean grep: kerbside's
`dbus-helper-measurements.md` still gives andris's ack window as 20,
left alone deliberately because it is dated 2026-10-29 at andris
`440b782` and records a measured configuration rather than current
behaviour.

## Execution notes

**Back brief answered, 2026-12-16, AEDT (UTC+1100).** All four
questions put in one call before any step ran.

* The rig runs on this host are approved, both of them, without a
  further check-in before each.
* Decision 1 stands: `off` and `all` are measured beside the helper,
  at roughly two and a half hours for the verdict run rather than
  48 minutes.
* **Decision 5 is overridden.** The plan staged the kerbside branch
  and left pushing it to a later ask; the answer was to push it and
  open the pull request. That permission is for this session and for
  kerbside only, which is Mikal's own project rather than an upstream
  one. Steps 4e and 4f still report their diff first.
* Decision 6 stands: the flag goes if the budget is no worse
  everywhere, by the 10% or 5 ms rule.

**Rebased before starting.** The branch was planned at `545ace9` and
`develop` had moved five commits, so it was rebased onto `9e09301`.
Two of those commits re-sync `tools/source-size-ratchet.py` from
shakenfist/development; `THRESHOLD` is still 1500 and
`BLOCK_THRESHOLD` still 15, so the ratchet criteria in the definition
of done are unaffected. The change classifies a `////` ruler as a
comment, which the re-sync's own baseline edit accounted for.

**The measured binary is `9e09301`, not the phase branch's head.**
Phase 4's two commits are documentation only, so the code is
identical, and `9e09301` is a pushed commit a reader can fetch while
a local-only sha is not. The flag change in 4g lands after every
measurement, so nothing measured depends on it.

**4a, 2026-12-16.** The three-display configuration works, and the
smoke cell at 80 ms / 10 Mbit busy gave `off` 185 ms, `all` 103 ms
and `helper` 108 ms at the p50 over 40 samples each. The management
session recomputed all three from the raw `keydraw.csv` files and got
the same figures. `build-andris.sh` printed `[build-andris] andris
9e09301`. All four rig artifacts from phases 2 and 3 were reused and
none rebuilt.

**A reference display that streams needs `ACTIVITY_DELAY=8
WARMUP=10`, and that is the rig's own instruction, not an
improvisation.** `run-matrix.sh:112-119` says to set the delay "when
a display streams, because spice-server segfaults when a client
states a codec preference at connect while streams exist, as ryll
does -- every released version and master", and to keep the warmup
past it. At the defaults the `all` case died: it produced no
`keydraw.csv` and carries a `qemu-died` marker reading "qemu exited
during the case", with an empty `qemu.log`. The segfault itself was
not observed, so it is the rig's documented failure mode rather than
something this phase saw.

Phases 1 to 3 never met this because they ran a helper display and
nothing else. It means the figures from 4b are taken at settings no
earlier andris run used, which is a confound for the control
comparison decision 8 asks for, though not for the verdict: every
display in a run shares the settings, so `helper` against `off` is
still like for like. The smoke's one piece of evidence is reassuring
-- the helper measured 107 ms at the defaults and 108 ms with the
delay, and phase 1's figure for that cell was 107 ms -- but it is one
cell where a stream starts easily, and the slow cells are where an
extra five seconds before the first key press could flatter the
helper. The control comparison in 4d therefore decides it: if the
three control cells land within decision 8's threshold of their phase
1 figures, the confound is empirically absent and nothing more is
needed. If they do not, a helper-only arm at the defaults is the
bridge, and it is an extra fifty minutes on the host to be asked for
rather than assumed.

**The rig writes three markers, not two**: `qemu-died`,
`andris-died` and `setup-failed` (`run-matrix.sh:467`, `:650`,
`:654`). A step that checks only the andris one will call a dead qemu
a clean run.

**4b, the verdict run, 2026-12-16, 15:16:59 to 16:18:03 AEDT
(UTC+1100).** Forty-eight cases in 1 h 01 m against an estimate of two
and a half hours; `timeout 4h` did not fire. The estimate was wrong by
an hour and a half because it priced three displays at the cost of the
slowest, and the helper finishes the slow cells in a fifth of a second
where `off` takes five seconds a sample. Results in
`/srv/nobackups/claude-tmp/claude-1000/s/795910338709/scratchpad/step-4b/results`,
with the invocation in `run.sh` beside it. Host load averaged 1.93 over
sixty-three one-minute samples, from 0.35 to 13.04, with the two spikes
to 13 being another session's cargo build at the start and something
inside the 150 ms cells at the end.

Pooled p50 / p95 / max in milliseconds, 80 samples a cell, recomputed by
the management session from the raw `keydraw.csv` files rather than
taken from `summarise.py`:

| Cell | `off` | `all` | helper |
|---|---|---|---|
| 20 ms / 50 Mbit busy | 128.0 / 168.8 / 205.6 | 34.8 / 50.0 / 52.1 | 42.5 / 56.4 / 57.7 |
| 20 ms / 50 Mbit heavy | 250.4 / 319.7 / 365.4 | 40.1 / 56.0 / 58.0 | 43.7 / 54.6 / 57.9 |
| 80 ms / 10 Mbit busy | 183.5 / 225.8 / 249.9 | 101.1 / 112.5 / 120.2 | 106.4 / 121.0 / 122.9 |
| 80 ms / 10 Mbit heavy | 2072.8 / 2431.0 / 2456.3 | 120.8 / 295.8 / 359.0 | 105.9 / 122.0 / 217.3 |
| 80 ms / 5 Mbit busy | 369.4 / 458.3 / 466.9 | 115.2 / 134.0 / 155.5 | 108.5 / 124.3 / 125.9 |
| 80 ms / 5 Mbit heavy | 4964.6 / 5283.4 / 5343.5 | 110.4 / 681.1 / 1521.9 | 104.3 / 123.3 / 145.2 |
| 150 ms / 2 Mbit busy | 836.0 / 1156.1 / 1222.0 | 187.8 / 272.7 / 340.4 | 192.2 / 207.9 / 209.5 |
| 150 ms / 2 Mbit heavy | no draw | 7299.4 / 7874.8 / 8036.0 | 194.9 / 431.0 / 658.4 |

**The latency criterion passes, so the verdict becomes go.** Decision
7's rule, applied by the management session to the five cells the
spike's pass condition names:

| Cell | `off` p50 | helper p50 | |
|---|---|---|---|
| 80 ms / 10 Mbit heavy | 2072.8 | 105.9 | helper 19.6x faster |
| 80 ms / 5 Mbit busy | 369.4 | 108.5 | 3.4x |
| 80 ms / 5 Mbit heavy | 4964.6 | 104.3 | 47.6x |
| 150 ms / 2 Mbit busy | 836.0 | 192.2 | 4.3x |
| 150 ms / 2 Mbit heavy | no draw | 194.9 | `off` fails, helper draws |

These are not narrow margins, and four of the five cells had the helper
*losing* in October -- 3492, 3263, 6931 ms and no draw at all. The two
criteria the spike already passed are unchanged by anything measured
here, so the verdict is go, and "narrowly" still belongs to reachable
sources: Shaken Fist can attach a helper, Nova and oVirt cannot.

**The spice-server figures reproduce October's almost exactly, which
settles decision 1 against its own premise.** Neither reference display
runs andris, so the fourteen `off` and `all` figures are a control on
the rig and the host rather than a measurement of this plan:

| Cell | `off` Oct / now | `all` Oct / now |
|---|---|---|
| 20 ms / 50 Mbit busy | 135 / 128 | 38 / 35 |
| 20 ms / 50 Mbit heavy | 250 / 250 | 39 / 40 |
| 80 ms / 10 Mbit busy | 184 / 184 | 101 / 101 |
| 80 ms / 10 Mbit heavy | 2039 / 2073 | 113 / 121 |
| 80 ms / 5 Mbit busy | 371 / 369 | 118 / 115 |
| 80 ms / 5 Mbit heavy | 4952 / 4965 | 112 / 110 |
| 150 ms / 2 Mbit busy | 869 / 836 | 185 / 188 |
| 150 ms / 2 Mbit heavy | over 15 s / no draw | 7315 / 7299 |

Every pair agrees within a few per cent, including 7315 against 7299 on
the slowest cell in the matrix, taken five weeks apart under load
averages of 5 to 21 and of 1.93. Decision 1 refused to compare against
October on the grounds that those margins were the kind a load average
of 5 to 21 can manufacture. They are not: this rig's spice-server
figures are stable to a few per cent across hosts' moods. So the two
hours bought a confirmation rather than a correction, and the honest
record is that the comparison against October would have been sound.
What it did buy that nothing else could is a same-run pair in every
cell, and a resolution of 150 ms / 2 Mbit heavy, which October could
not call because both sides failed to draw.

**The controls are unmoved, so the delay confound 4a flagged is
empirically absent.** The helper at 20 ms / 50 Mbit busy is 42.5 ms
against phase 1's 42, at 20 ms / 50 Mbit heavy 43.7 against 41, and at
80 ms / 10 Mbit busy 106.4 against 107: +1.2%, +6.6% and -0.6%, each
inside decision 8's 10%-or-5 ms threshold. The helper-only arm at the
rig's default delays that 4a's notes held in reserve as a bridge is
therefore unnecessary, and the fifty minutes was not asked for.

**`150 ms / 2 Mbit heavy` with streaming off produced no sample, and
wrote no marker.** Both repeats ended with `keydraw-latency.py` exiting
1 on "the probe key press drew nothing in the key box within 15s",
which `summarise.py` counts as *failed* rather than *died*. Nothing
crashed, so none of the three marker files appears anywhere in the
results and a step that checked markers alone would call the run wholly
clean. The per-case sample counts are what catch it. Decision 7
anticipated exactly this: a side that fails to draw counts as a failure
for that side.

**spice-server's own streaming is now the slower of the two on the
hardest cells, by a wide margin.** `all` is 7299 ms at 150 ms / 2 Mbit
heavy against the helper's 195, and at 80 ms / 5 Mbit heavy its p95 is
681 ms and its worst sample 1522 ms against the helper's 123 and 145.
The helper is still a few milliseconds behind `all` at the fast end --
7.7 ms at 20 ms / 50 Mbit busy, 3 to 5 ms in three other cells, the
same shape phase 1 found -- so what changed is the bottom end, not the
top. Phases 1 to 3 touched nothing inside spice-server, so this is a
property of the two designs under a starved link rather than a
regression anywhere, and 4d records it as a finding rather than
explaining it.

**The counters say what the two changes each contributed.** All
sixteen helper cases created exactly one video stream and sent zero
bitmap draws, which is phase 3: the stream starts on every link, where
in October it did not start at all on the slow ones. None recorded a
single window wait, while `budget waits` runs from 1 to 12 a case and
`budget_wait_ms` from 12 ms to 7713 ms, which is phase 2: the byte
budget, not the message window, is what the display channel now blocks
on. `server drops` -- a stream frame not captured because the window was
full or the budget had no room (`display.rs:1090-1104`) -- scales
straight with how starved the link is: 0 at 20 ms / 50 Mbit busy, 20 and
47 at 80 ms / 5 Mbit, 147 at 150 ms / 2 Mbit heavy. Dropping those
frames rather than queueing them is the mechanism behind the whole
result. It is also what 4c tests, since with the budget off the drops
have only the window to come from. Each case's measured `ping_ms` tracks the profile's shaped RTT,
so the shaping took. Repeat agreement is tight: every helper
pair's two medians agree within 4.1 ms, and the pairs that spread are
all `off` on a slow cell -- 79 ms at 80 ms / 10 Mbit heavy and 52 ms at
80 ms / 5 Mbit heavy, which are 3.8% and 1.0% of their cells, and 15 ms
at 20 ms / 50 Mbit busy, which is 12% of a 128 ms cell and the widest
proportional gap in the matrix.

`summarise.py` reports the helper's ack window as `other` in all eight
cells, because the window is andris's rather than spice-server's 20 or
40, so its `2W+1`, ceiling and in-flight columns read `nan` on helper
rows. The display Mbit/s taken from `/metrics` is `nan` in the 150 ms
cells. Neither is a failure of the run.

**4c, the isolation run, 2026-12-16, 16:22:15 to 16:36:47 AEDT
(UTC+1100).** Sixteen cases in 14 m 32 s; `timeout 2h` did not fire.
The same eight cells and the same binary as 4b, helper display alone,
with `ANDRIS_ARGS='--display-byte-budget 0'`. Results in
`/srv/nobackups/claude-tmp/claude-1000/s/795910338709/scratchpad/step-4c/results`.
The flag took effect on both checks the plan asked for: `host.txt:11`
ends `(andris 0.2.0, commit 9e09301) args --display-byte-budget 0`,
and `budget waits` is 0 with `budget_wait_ms` 0 in all sixteen
sessions, against 1 to 12 waits a case in 4b. `window waits` is now
non-zero in fourteen of the sixteen, which is the window moving from
4 to 20 and the ceiling to 41. No marker of any kind, every case 80
samples, no survivors.

The budget on is run A, 4b's helper figures; the budget off is run B.
Pooled p50 in milliseconds, both recomputed by the management session
from the raw `keydraw.csv` files:

| Cell | budget on | budget off | difference |
|---|---|---|---|
| 20 ms / 50 Mbit busy | 42.5 | 41.8 | on +0.7 |
| 20 ms / 50 Mbit heavy | 43.7 | 40.9 | on +2.8 |
| 80 ms / 10 Mbit busy | 106.4 | 105.4 | on +1.0 |
| 80 ms / 10 Mbit heavy | 105.9 | 103.8 | on +2.1 |
| 80 ms / 5 Mbit busy | 108.5 | 110.7 | on -2.2 |
| 80 ms / 5 Mbit heavy | 104.3 | 108.2 | on -3.9 |
| 150 ms / 2 Mbit busy | 192.2 | 193.0 | on -0.8 |
| 150 ms / 2 Mbit heavy | 194.9 | 193.1 | on +1.8 |

**Decision 6's first branch is taken: the flag goes and the budget
becomes unconditional.** Every difference is inside 10% or 5 ms,
whichever is larger, so the budget on is no worse than the budget off
in every cell. The largest is 3.9 ms, in the budget's favour, and the
rig's own repeat-to-repeat spread in this run reaches 8.6 ms, so none
of these differences is a figure the rig can resolve. Step 4g removes
`--display-byte-budget`.

**Decision 4's third run is not scheduled, and that reading needs
stating.** Taken literally, decision 4 schedules a run at `22c9f8d`
if the budget off is "better than the budget on in any criterion
cell", and it is nominally better in two of the five, by 2.1 ms and
1.8 ms. Both are a third of decision 6's 5 ms floor and a quarter of
this run's own repeat spread. The two decisions were written to work
together -- decision 6 defines "no worse" precisely because a bare
comparison would flag noise -- so "better" is read through that
threshold rather than as any arithmetic difference, and no criterion
cell is better with the budget off at a resolution this rig can
distinguish. A reviewer may fairly say decision 4 should have said so
itself. Three corners of the 2x2 are covered; the fourth is not, and
the reason is now that the comparison does not turn on it.

**The byte budget is invisible in the keypress median and large in
the backlog, which is the result worth keeping.** A reader of the
table above alone would conclude phase 2 bought nothing. The display
channel's own counters say otherwise: at the three heavy slow cells
the ack lag is five to six times worse with the budget off -- 2646 ms
against 442 ms at 150 ms / 2 Mbit heavy, 852 ms against 173 ms at
80 ms / 5 Mbit heavy, 511 ms against 97 ms at 80 ms / 10 Mbit heavy --
and the worst keypress follows it: 2940 ms and 2715 ms against 658 ms
and 624 ms at 150 ms / 2 Mbit heavy, in both repeats, and roughly
double at 80 ms / 5 Mbit heavy. The p95 at 80 ms / 5 Mbit heavy is
180 ms against 123 ms.

So phase 2 bounds the backlog, as it was built to, and phase 3 is
what moves the median: with the budget off and heat counting still in
place the helper is still at 193 ms on the slowest cell, where in
October it did not draw at all. The two compose rather than overlap,
and the reason the budget does not show in the median is that the
stream the heat map starts carries the common case before the budget
has anything to bound. That is the attribution decision 2 said this
run would buy, and it is the opposite of what the medians alone
suggest.

**A tail at 150 ms / 2 Mbit heavy, reproducible across both
repeats.** The worst sample is 2.9 s and 2.7 s against a 193 ms p50,
with 8.0 s of accumulated window wait and 2.6 s of ack lag. It is the
budget-off configuration doing what phase 2 predicted an unbounded
message window would do on a starved link, so it is evidence for the
budget rather than an anomaly needing its own explanation. It does
not appear with the budget on, where the same cell's worst sample is
658 ms.

`server drops` falls with the budget off, from 147 to 88 at 150 ms /
2 Mbit heavy and from 47 to 0 at 80 ms / 5 Mbit heavy, which is the
same fact from the other side: with no byte budget the stream is
allowed to hand frames to a channel that then holds them, instead of
dropping them and staying current. Fewer drops, worse latency.

**4d to 4h, 2026-12-16.** The step table says the steps run in
sequence, and four of them did not. Once both rig runs were done,
nothing was left that the rig could interfere with, so 4d and 4e ran
together and 4f and 4g after them, each pair touching a different
repository: 4d and 4g edit andris, 4e and 4f edit kerbside. 4h ran
alone because it reads the whole tree. The sequencing the plan
specified was about the rig reading kerbside's checkout while a
measurement was in flight, which stopped applying at 16:37.

**The kerbside branch is `dbus-display-verdict-2026-12-16`, cut from
`origin/develop` at `fa4cce8`, with 4e as `8c5ee24` and 4f as
`0fd6522`. It is pushed, and its pull request is
[kerbside#830](https://github.com/shakenfist/kerbside/pull/830).** The
management session cut the branch rather than the step, because the
local clone was 65 commits behind and a branch taken from its head
would have needed a rebase before anyone could read it. Neither spike
page was touched by those 65 commits, so the plan's line references
still held.

**The same wrong claim reached three documents and had to be caught
three times.** A step reported that the JPEG warm-up "measured 8 to 12
draws rather than the 20 feared", and two later steps built on it. It
is not what the counters say: `jpeg_draws` is a session total, and
what the figures support is a bound rather than a measurement -- the
metrics interval in which the stream was created carried 3 to 12 JPEG
draws across the five criterion cells, some of which may have followed
the stream rather than preceded it. Corrected in kerbside's spike page,
in the master plan's phase 4 section, and in the Future work entry that
had been deleted on the strength of it. That entry is restored, saying
the trigger did not fire and that the warm-up is still unmeasured.

**A constant's rename crossed between the repositories mid-phase.**
4g renamed `BUDGET_ACK_WINDOW` to `DISPLAY_ACK_WINDOW`, and 4f, working
from andris at `9e09301`, cited the old name correctly and would have
left kerbside naming a constant that stops existing when this branch
lands. kerbside now carries the new name with the measured commit
attached to the behaviour rather than to the spelling. Two steps
editing two repositories against one moving tree is how that happens;
the lesson for a later phase is that a rename and a cross-repository
citation want to be in the same step or in a stated order.

**One fact is stated differently in andris and in kerbside, and it is
correct that it is.** `dbus-helper-measurements.md` gives andris's ack
window as 20, at `:83` and `:444`. That page is dated 2026-10-29 at
`:15` and names andris `440b782` at `:455` and `:529`, so both
statements are a dated record of a measured configuration rather than a
claim about andris today. It was left alone: editing a measurements
record to match a later andris would be the same mistake this phase
refused when it kept October's figures in the spike page.

**The flow-control-baseline's own reference to the removed flag was
corrected outside the append-only rule.** Its phase 1 section had a
sentence orienting the reader to current behaviour -- "a display
channel paced by `--display-byte-budget` now asks for four instead" --
whose whole purpose was to describe today rather than to record what
was measured. It is corrected in 4g's commit; every other mention of
the flag in that file is inside a run command or a statement about the
measurement, and those are correct as they stand.

## Back brief

Questions for Mikal before any step runs:

1. **The rig runs on your host.** 4b is about two and a half hours
   of qemu, ryll, a proxy and andris inside a network namespace, and
   4c another fifty minutes or so. Both are gated on your yes.
2. **Decision 1 is the one to argue with.** It triples the verdict
   run to measure `off` and `all` beside the helper, when the
   baseline already permits comparing latency against October's
   figures. If you would rather have the 48-minute run and the
   October comparison, say so and decision 1 is reversed -- the
   plan's shape does not change, only its cost and the strength of
   the verdict.
3. **The kerbside pull request.** 4e and 4f stage a branch in your
   kerbside checkout. Pushing it and opening the pull request needs
   your word; the plan assumes neither.
4. **Decision 6 removes `--display-byte-budget` if the budget wins
   everywhere.** That is a user-visible flag disappearing one
   release after it appeared. Confirm that is what you want, or the
   flag stays regardless of the numbers.
