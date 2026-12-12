# Phase 4: The cost of a second client

Open question 4 asks whether a shared capture -- one capture per
frame feeding N encoders, each keeping its own shadow -- is worth
building, and answers itself with "deferred until phase 4 has
numbers". This phase produces the numbers, and then answers it.

Master plan:
[PLAN-multi-client.md](/components/andris/plans/PLAN-multi-client/), phase 4 of six.

**Planning effort: medium.** The master plan assigns medium effort
to phases 4 and 5. Nothing here turns on SPICE protocol semantics
or concurrency: the mechanism this phase adds is a gauge, and the
judgement it carries is about what to measure and what threshold
to decide on, which is in this plan rather than in the code.

## Scope

In scope:

* A process CPU and resident-size gauge on the metrics line,
  beside the live client count, so that the cost of a client is
  observable in production and not only in a rig.
* A repeatable measurement rig, `scripts/client-cost.sh`, which
  runs andris against a fixed-geometry Xvfb with a scripted
  workload and one, two and three clients, and reports CPU, RSS,
  bandwidth and the per-session capture and encode totals.
* A two-client lane in `scripts/e2e.sh`.
* `docs/performance.md`: the measured numbers, the method that
  produced them, and what they mean for an operator choosing
  `--max-clients`.
* A written answer to open question 4, with the shared-capture
  work either built or deferred to Future work on the evidence.

Out of scope, and stated here because each is a thing a reader
will expect:

* **Building the shared capture path**, unless decision 4's
  threshold is crossed. If it is crossed, it is its own phase
  rather than a step of this one: it changes the damage and
  capture seam for every session, and that is not a change to make
  at the end of a measurement phase. The phase's deliverable is
  the verdict; the build follows the verdict.
* **Per-session CPU attribution.** Decision 1 explains why andris
  cannot have it.
* **A performance lane in CI.** Decision 6.
* **Fixing ryll#810**, the two connections per reconnect attempt.
  Decision 7 works around it rather than waiting on it.
* **The documentation reversal**, which is phase 5's. This phase
  writes one new page and edits the metrics section; it does not
  go back over the seven places that promised one client.

## What the survey found

Phase 4's section in the master plan was written on 2026-11-17,
before phases 1, 2 and 3 executed. Two of its four sentences no
longer hold, and the gap it does not mention is the one that
matters most.

### 1. Andris cannot measure CPU at all, and that is the whole deliverable

The master plan's success criteria include "the cost of each
additional client is written down as a measured number, not an
estimate". Nothing in the tree can produce that number.

* There is no `getrusage` call and no read of `/proc/self/stat` or
  `/proc/self/statm` anywhere in `andris/src/`. The only `/proc`
  read is the effective uid, `andris/src/config.rs:574-580`.
* There are no criterion benches: no `benches/` directory, no
  `[[bench]]` entry, and no `criterion` dependency in
  `Cargo.toml` or `andris/Cargo.toml`.
* There is no soak harness and no CI performance lane. The `e2e`
  and `e2e-kerbside` jobs (`.github/workflows/ci.yml:370`
  and `:414`) are functional only, and neither `scripts/e2e.sh`
  nor `scripts/e2e-drive.py` measures CPU.
* Andris has no control socket. The `stats` verb that
  `scripts/e2e-drive.py` polls is ryll's, on the client side.

The ~3% of a core in open question 4
([PLAN-multi-client.md:229-237](/components/andris/plans/PLAN-multi-client/)) is
whole-process CPU from `systemd` accounting divided by wall time,
read out of a journal that is not in the repository. It is a real
number and it is not reproducible by anyone reading this plan.

What *does* exist is per-session instrumentation, and it is good.
Each `Session` owns a `Stats` (`andris/src/server/session.rs:210`)
of about a thousand lines (`andris/src/server/stats.rs`), with
`capture` and `encode` recorded as `Timing`s
(`stats.rs:117-140`) whose snapshots carry `total`, `count` and
`last` (`stats.rs:144-151`). `summary` prints only the mean
(`stats.rs:538-539`), but the total is already there. That total
is what decision 4 computes the shared-capture ceiling from, and
no new instrumentation is needed for it.

What it cannot see is CPU and memory, and nothing records how many
clients were connected when a line was logged.

### 2. "which is also what phase 3's arbitration rules need in order to be tested end to end" is stale

Phase 3 tested its arbitration rules in process, not end to end.
`andris/tests/multi_client.rs` is 930 lines of `#[tokio::test]`:
the resize refusal and its `NOTIFY` at `:332`, `:372`, `:397`,
`:420` and `:461`, the clipboard at `:556-810`, the lock keys at
`:885`. The rig holds N sessions through `start_with_max_clients`
(`andris/tests/support/mod.rs:147`).

So the two-client e2e lane is no longer the thing that lets phase
3 be tested. It is still worth building, for a different reason
(decision 5), and this plan says so rather than repeating a
justification that has expired. Corrected at source in the master
plan's phase 4 section.

### 3. `scripts/e2e.sh` exists, and nothing in it ever runs two clients at once

The file is 592 lines. Every ryll is stopped before the next
starts: the `--no-h264` client at `:476-489` begins after
`stop ryll INT` at `:434`, and the `--no-audio` client at
`:502-513` runs against a second andris on another port. The
script never passes `--max-clients`, so the shipped default of 3
would admit a concurrent client -- nothing starts one.

It does have the helpers the rig needs: `start`, `stop`,
`wait_until`, `say`, and `last_session_end` (`:425-428`), which
already parses assertions out of andris's metrics lines.

`scripts/e2e-drive.py` drives one ryll control socket per
invocation (`--socket`) and has no multi-client mode.

### 4. Several of the master plan's "What is not ready" bullets have been overtaken

Phases 1 to 3 closed them, which is what phases are for. The
Situation section narrates 2026-11-17 deliberately, so the bullets
were not rewritten; a dated note was added after the list instead,
and one stale pointer was fixed: `BadConnectionId` moved from
`server/link.rs:267` to `:337`.

For the record, what has shipped: `--max-clients`
(`andris/src/config.rs:217`), defaulting to 3 (`:40`, asserted at
`:1114`), with the cap enforced in `SessionRegistry::begin`
(`andris/src/server/session.rs:574`); `--client-timeout`
(`config.rs:231`, 90 s by default) with the deadline waited on at
`andris/src/server/mod.rs:732`; and a test rig that drives several
headless sessions at once against a synthetic 256x192 platform.

### 5. The capture and encode seam is untouched and ready to be shared

Each display channel subscribes for itself
(`andris/src/server/display.rs:189-193`), `DamageHub` gives every
subscriber its own pending region (`andris/src/platform/damage.rs:640-648`)
and fans out at `:652`, and capture runs per session through
`capture_or_skip` (`display.rs:548-557`). Nothing shared exists
and nothing is prepared for one. Phase 1 left this alone on
purpose (`PLAN-multi-client-phase-01-registry.md:363-364`).

So the design in the master plan's phase 4 section is still the
right design if the numbers call for it. Nothing has foreclosed
it.

### 6. Nothing else was wrong

The remaining claims in the section hold. The deferral target
exists in Future work (`PLAN-multi-client.md:510-511`), and
`libc = "0.2"` is already a dependency of the `andris` crate
(`andris/Cargo.toml:23`), so decision 2 adds none.

## Decisions

### 1. The measurement is differential and whole-process

Andris cannot attribute CPU to a session, and this phase does not
teach it to. Sessions are tokio tasks on a shared runtime with a
shared blocking pool; capture runs on that pool
(`andris/src/server/inputs.rs:146-152` is the pattern), so the
thread that burns the CPU is not the session's. Per-task CPU
accounting would mean instrumenting every await point, which is a
far larger change than the question justifies.

So the headline number is produced by subtraction: run the same
workload with one, two and three clients, measure whole-process
CPU each time, and report the marginal cost as the difference. The
per-session capture and encode totals from `Stats` corroborate it
and apportion it, but they are not the headline, because wall time
inside a blocking call is not CPU time and summing it across
sessions would double-count nothing in particular.

### 2. Andris reports its own CPU, RSS and client count on the metrics line

This is the decision most likely to be argued with, so the
argument against it goes first. The phase owes a measurement, not
a feature. An external sampler -- `/proc/<pid>/stat` read by the
rig, or `systemd-cgtop` -- would produce the same numbers without
touching `andris/src/` at all, and adding a gauge to a server in
order to measure it is how measurement phases turn into
instrumentation phases.

It goes in anyway, for three reasons.

The rig needs the samples aligned with the per-session stats.
Decision 4's threshold compares a process-wide CPU delta against
per-session capture totals accumulated over the same interval. An
external sampler runs on its own clock and samples a different
10 seconds, and reconciling two clocks after the fact is more
fragile than reading the counter where the other counters are
already read.

`docs/running.md` already sends the operator looking for this. Its
"High CPU use" guidance tells them what to change and gives them
nothing to compare against; a client count and a CPU figure on the
same line turns that section from advice into a diagnosis.

And the plan's success criterion is a number that stays written
down. A number in `docs/performance.md` ages the moment the
encoder changes. A gauge keeps producing it.

The scope is deliberately small: process-wide, not per session,
and no new task or lifecycle. The fields join the existing
per-session periodic line (`andris/src/server/main_channel.rs:242`),
which means that with three clients the same process figure is
printed three times. That is accepted -- each line stays
self-contained for analysis, which a separate process-level line
logged by a fourth owner would not be worth the task to arrange.

Both figures are read from `/proc`, as text: CPU from
`/proc/self/stat`'s `utime` and `stime`, RSS from
`/proc/self/status`'s `VmRSS`. Both sit behind
`#[cfg(target_os = "linux")]` and print `-` elsewhere, as
`stream target` and `opus encode` already do.

**Corrected 2026-12-11, during step 4a.** This decision first said
CPU would come from `getrusage(RUSAGE_SELF)`, "which is POSIX and
needs no `/proc`", and RSS from `/proc/self/statm`. That was
written without checking that the crate has
`#![deny(unsafe_code)]` (`andris/src/lib.rs:23`) and that the only
three modules opting out are all under `platform/`, where andris
talks to C. `getrusage`, and the `sysconf` that `statm`'s page
count needs, would together have made `server/` the first part of
the crate to contain `unsafe`. Reading `/proc` needs none:
`VmRSS` is already in kilobytes, so no page size is wanted, and
`/proc/self/stat` counts in USER_HZ, which proc(5) fixes at 100.
The cost is resolution -- one tick, 10 ms, which over a 10 s
interval quantises to 0.1% of a core -- and that is far finer than
the differences this phase measures. `ru_maxrss` stays rejected
for the original reason, which still holds: it is a peak that
never falls, so it cannot show a client leaving.

### 3. The rig runs on Xvfb at a fixed geometry; one dogfood run anchors it

The marginal cost of a client is a difference, and a difference
needs the workload held still. The dogfood display cannot hold
still: its cost depends on what the operator is doing, which is
why open question 4's two figures differ by a factor of two
(21 min 59 s over 11 h 32 m, against 1 h 25 m over 46 h) for the
same software and the same desktop.

So the reproducible rig uses Xvfb, as `scripts/e2e.sh:90` already
does, at a fixed geometry and with a scripted workload. Its
numbers are the ones this phase stands behind.

But a synthetic workload at 1024x768 does not predict a 2128x1264
desktop, and open question 4's baseline came from that desktop. So
one run on the dogfood display anchors the rig: if the rig's
one-client figure scaled for area is nowhere near 3% of a core,
the rig is measuring the wrong thing and we find that out before
publishing the number rather than after.

The anchor run is the management session's, with the operator's
go-ahead, and not a sub-agent's. It attaches three clients to the
desktop the operator is using and will refuse their resizes while
it does (phase 3's rule). That is a thing to do knowingly at a
time of the operator's choosing. There is a gate for it in the
back brief.

### 4. The shared-capture verdict is decided by a pre-committed threshold

Stating the threshold before the measurement is what stops the
phase rationalising whichever answer the numbers happen to
suggest.

Shared capture can only remove duplicate *capture* work. Encode
stays per session, because the shadows diverge by join time and
ack window -- the master plan says so
(`PLAN-multi-client.md:131-134`) and the survey confirmed the code
still works that way. So the ceiling on what the whole piece of
work could ever save is

    (N - 1) x (per-session capture time over the interval)

and the `capture` `Timing`'s `total` already holds the right-hand
factor. The rig computes the ceiling at three clients and reports
it as a percentage of a core.

**The threshold: build the shared capture path if that ceiling
exceeds 5% of a core sustained at three clients, and defer it with
the number if it does not.**

**Corrected 2026-12-11, by the anchor run, in two ways. Step 4e
decides the verdict against this corrected reading, not the one
above.**

First, the ceiling is computed from `capture`, which records **wall
time inside the capture call**, not CPU time. Decision 1 said as
much about per-session timings and this decision then compared the
result against a share of a core anyway. On the real desktop the two
cannot be reconciled: three sessions each spent about 230 ms a
10 s interval capturing, which is 6.9% of a core of wall time, while
the whole process reported 5.4% of a core of CPU. Capture wall time
exceeded the entire process's CPU, so part of it is waiting on the X
server rather than burning a core. The ceiling is therefore an upper
bound on *wall time* that sharing could remove from the blocking
pool, and a strictly looser upper bound on CPU. It cannot be compared
against a CPU threshold as though the two were the same quantity.

Second, the workload. The ceiling tracks how much of the desktop is
changing, and this decision never said at what. The operator settled
it on 2026-12-11: the anchor run measures the real desktop and
chooses the workload, and the threshold applies there. What the
anchor found is in the Execution notes; the short version is that a
real desktop is far quieter than any workload the rig runs.

Five percent is chosen as roughly the cost of one whole client at
open question 4's figure. Below it, the entire optimisation buys
less than admitting one fewer client would, and a change to the
damage and capture seam is not worth buying for that. Above it,
sharing is buying back a client's worth of machine on a
three-client desktop, which is the point at which it pays for the
risk.

Note what the threshold is *not* measured against: total process
CPU. A rig in which everything is cheap would pass any proportional
test, and one on a busy desktop would fail it; an absolute fraction
of a core is the thing an operator actually spends.

### 5. The two-client e2e lane goes in, on its own justification

Survey finding 2 retired the reason the master plan gave for this
lane. It is kept, because nothing end to end has ever had two
clients up at once: every two-client assertion this plan has made
is an in-process test against a synthetic platform, and the whole
point of the plan is two real clients on a real desktop. A lane
that starts a second ryll against the running andris, drives both,
and asserts two concurrent sessions in andris's log is the only
test in the repository that would notice the registry, the
liveness deadline and the resize refusal failing together against
a real X server.

It is cheap: the `e2e` job runs in the merge tier only
(`.github/workflows/ci.yml:357-370`), so this costs one more
client in one merge-tier run.

### 6. No performance lane in CI, and the rig is a script rather than a bench

Two parts, one reason each.

No CI lane: CPU numbers from shared GitHub runners are noise, and
a performance assertion in the merge gate is a flake generator
that teaches people to re-run the queue. The rig is a thing an
operator runs deliberately on a machine they know, and
`docs/performance.md` records what it said and on what.

A script rather than criterion: the cost being measured is a real
X server, a real encoder, a real socket and a real ryll decoding
at the other end. A criterion bench can hold none of those, and it
would measure a function this phase has no question about. The
repository has no `criterion` dependency and this would be its
only use.

### 7. Live sessions are counted from andris, not from ryll processes

ryll#810 is open: each reconnect attempt opens two connections
about a second apart, the first acking nothing before it is
displaced. With `--max-clients 3`, a run that starts three ryll
processes can easily be measuring three sessions of which one is a
zombie, or two clients in three slots -- and it would look like a
clean three-client measurement.

So the rig asserts the live session count from andris's own log
before it samples anything, and treats a mismatch as a failed run
rather than a data point. The new `clients` field from decision 2
is exactly this count, which is a second reason for it.

### 8. The numbers land in `docs/`, not only in the plan

A plan is retired; `docs/` is maintained. `docs/performance.md`
carries the measured table, the method, the machine, the date, and
the guidance an operator needs to pick `--max-clients` -- and it
is the page the "High CPU use" section of `docs/running.md` links
to. The plan records the verdict and the reasoning; the page
records the numbers.

This is a new page rather than a section of `docs/running.md`
because running.md is already 1000-plus lines and because phase 5
owes it a different new page; keeping the two separate stops this
phase and the next one editing the same prose.

## Step plan

The steps run **in sequence**. 4b measures what 4a reports, 4d
runs what 4b builds, and 4e decides on what 4d measured. 4c is
independent of all of them and runs third only because it touches
`scripts/e2e.sh`, which 4b also reads; doing 4b first means 4c
follows a file it has already seen settled.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 4a | medium | sonnet | none | The gauge. Read decisions 1 and 2 first. Add three fields to the periodic and session-end metrics lines: process CPU over the interval, process RSS, and the number of live sessions. (i) In `andris/src/server/stats.rs`, beside the `Timing` and gauge machinery (`:117-151` for the shape, `stream_target_bps` at `:510` for a gauge that prints `-` when unset), add a process sampler: CPU as the sum of `ru_utime` and `ru_stime` from `libc::getrusage(libc::RUSAGE_SELF, ...)` -- `libc = "0.2"` is already a dependency at `andris/Cargo.toml:23`, so add none -- and RSS from the second field of `/proc/self/statm` multiplied by `libc::sysconf(libc::_SC_PAGESIZE)`, behind `#[cfg(target_os = "linux")]` with a `None` fallback. Follow `andris/src/config.rs:574-580` for the house style of reading `/proc`, including the `.context(...)` message shape. CPU is a monotonic counter, so the snapshot records the cumulative value and `summary` reports the delta over `elapsed` as a percentage of a core, exactly as `display_bytes` is turned into kbit/s at `stats.rs:541`; RSS is an instantaneous gauge and is reported as read. (ii) `StatsSnapshot::summary` (`stats.rs:515-562`) gains `process cpu {:.1}% of a core, rss {} MB, clients {}` at the end of the format string, with `-` for each unavailable value. (iii) The live session count comes from the registry, which `ChannelContext` already carries as `Arc<SessionRegistry>` -- phase 3 put it there for exactly this kind of read, doc-commented as being read through `len()`; call `len()`. The periodic line is logged at `andris/src/server/main_channel.rs:242` and the session-end line at `:136-148`; both need the count passed in. Do **not** add a new tokio task, a new owner or a process-level line of its own (decision 2). Unit tests in `stats.rs`'s own test module: a snapshot difference over a known `elapsed` reports the expected percentage of a core; an unavailable RSS prints `-`; the summary names the client count it was given. Then update `docs/running.md`'s `## Metrics` section: the example line at `:1029` and the field list after it gain the three fields, with one sentence each saying that CPU and RSS are process-wide and therefore repeated on every session's line, and that `clients` is how many sessions were live when the line was written. Commit: "Report process CPU, RSS and the client count." |
| 4b | high | opus | none | The rig. Read decisions 1, 3, 4 and 7 first. Write `scripts/client-cost.sh`, which measures the marginal cost of a client and prints a table. Model it closely on `scripts/e2e.sh`: reuse its `start`, `stop`, `wait_until`, `say` and `last_session_end` helpers (`:425-428`) and its Xvfb, PulseAudio, ticket and `.vv` setup (andris starts at `:368`, the first ryll at `:375` onward, `GEOMETRY=1024x768` at `:90`), factoring the shared parts into `scripts/e2e-lib.sh` if that is cleaner than copying -- say which you chose and why in the Execution notes. The rig runs three passes over the *same* scripted workload with one, two and three concurrent headless ryll clients, andris started with `--max-clients 3` explicitly rather than relying on the default. Geometry is a variable with a default, because decision 3's anchor run needs 2128x1264. Each pass: start andris, start N clients, **assert from andris's log that exactly N sessions are live** before sampling anything and abort the pass if not (decision 7 -- ryll opens two connections per reconnect attempt, ryll#810, so a count of processes is not a count of sessions); run the workload for a fixed, configurable duration long enough for several 10 s metrics intervals (`STATS_INTERVAL` is `stats.rs:37`); then stop the clients and collect. Report per pass: process CPU as a percentage of a core, RSS, total display bytes across sessions, and per session the `capture` and `encode` totals. The capture total is not currently printed -- it is `TimingSnapshot.total` (`stats.rs:144-151`) and `summary` prints only `mean_ms()` (`:538`); get it by multiplying the mean by the count if both are on the line, and if they are not, add the count to the line in this step and say so. Then compute and print decision 4's ceiling, `(N-1) x per-session capture time`, as a percentage of a core at N=3. Finally print a marginal-cost table: the delta from one to two clients and from two to three, for CPU, RSS and bandwidth. The workload must be identical across passes and must actually make the screen change -- `scripts/e2e-drive.py` is the existing driver and reads ryll's control socket (`--socket`, the `stats` verb, header at `:140`); it drives one client per invocation, so either run one driver per client or drive the *desktop* independently of the clients, which is the better shape here because the workload should not depend on how many clients are watching. Say in the Execution notes which you did. The script is run by hand, not by CI (decision 6): give it `--help`, make its output copy-pasteable into a markdown table, and make it exit non-zero on a failed pass. Commit: "Add a rig that measures the cost of a client." |
| 4c | medium | sonnet | none | The two-client e2e lane. Read decision 5. Add a lane to `scripts/e2e.sh` in which **two** headless ryll clients hold the desktop at once -- the first script in this repository to do that; every existing client is stopped before the next starts (`:434`, `:476-489`, `:502-513`). Place it after the existing `--no-h264` lane and before the `--no-audio` andris at `:502`, so it runs against the first andris rather than needing a third. Start andris with `--max-clients 2` for this lane if a separate instance is needed, or assert on the shipped default of 3 if reusing the first -- the first instance is started at `:368` without `--max-clients`, so reusing it means the default, which is 3 and admits two clients; say which you chose in the Execution notes. Assert: two sessions are live at once in andris's log (the `clients` field step 4a adds is the cheapest way to see this -- use it); both clients receive frames, checked through each one's own control socket with `scripts/e2e-drive.py` and its `--socket`, one invocation per client, run concurrently; a resize from one client is refused while both are connected and the refusal reaches that client, which is phase 3's rule and the first end-to-end check of it (`andris/tests/multi_client.rs:332` is the in-process equivalent to read for what to expect, and `docs/running.md`'s resize prose states the rule); and when the first client stops, the second keeps its session and goes on receiving frames. Each client needs its own control socket path and its own `PULSE_SERVER` handling, following the existing clients' pattern (`:476-489`). Assert on what arrives, never on a timeout alone, and use `wait_until` with the script's existing bounds. Do not add a CI job: `e2e` already runs in the merge tier (`.github/workflows/ci.yml:357-370`) and this rides in it. Update `docs/development.md` where it describes what `make e2e` covers. Commit: "Run two clients at once in the e2e lane." |
| 4d | medium | sonnet | none | Run the rig and record what it says. No `andris/src/` changes at all; say so if you make any. Run `scripts/client-cost.sh` from step 4b at its default geometry on this machine, with one, two and three clients, and run it at least three times at each client count so that the spread is visible and the marginal numbers are not one sample each. Record: the machine (CPU model from `/proc/cpuinfo`, core count, kernel), the date, the geometry, the workload, the duration, and for each pass the CPU, RSS, bandwidth and per-session capture and encode totals, plus decision 4's ceiling at three clients. Write `docs/performance.md` with that table, the method in enough detail that a reader could re-run it, an explicit statement that the numbers are from a fixed-geometry Xvfb and a scripted workload rather than a real desktop, and guidance for an operator choosing `--max-clients`. Link it from the Documentation Index in `docs/index.md` (follow the entry style at `:23-45`) and from the "High CPU use" section of `docs/running.md` (around `:1001-1030`), which currently tells the operator what to change without giving them anything to compare against. Do **not** write the verdict on open question 4 or touch `docs/plans/` -- that is step 4e, after the operator's anchor run. Do **not** run anything against the operator's own desktop or any display other than the Xvfb the rig starts; decision 3 reserves that run for the management session. Wrap every run under `timeout`. Commit: "Measure and record the cost of a client." |
| 4e | high | opus | none | The verdict. Read decisions 3, 4 and 8, and step 4d's `docs/performance.md`, and the management session will have added the dogfood anchor run's figures to this plan's Execution notes before you start -- read those too and reconcile them with the rig's, saying plainly if they disagree. Answer open question 4 in `docs/plans/PLAN-multi-client.md` in the same shape as questions 1, 2, 3 and 5 are answered (`:182-258`): an **Answered \<date\>:** paragraph under the question, saying what the ceiling measured, whether decision 4's 5%-of-a-core threshold was crossed, and therefore whether the shared capture path is built or deferred. If it is deferred, sharpen the existing Future work entry (`:510-511`) from "if phase 4's measurements say the duplication is worth removing" into the measured number and the threshold it did not reach, so that a later reader can see what would have to change for the answer to flip. If it is crossed, say so, say that it is its own phase and not a step of this one (see this plan's Scope), and add a row to the master plan's Execution table for it, renumbering the push audit -- do not start building it. Either way, add a sentence to `docs/performance.md` recording the verdict, since that is the page that outlives the plan. Also tick the master plan's success criterion "the cost of each additional client is written down as a measured number, not an estimate" by naming where it is written down. `ARCHITECTURE.md` changes only if the verdict is to build (the shape of the system would then be about to change, and the row to touch is the one describing per-session capture); `AGENTS.md` does not change unless the rig becomes a convention an agent must follow, in which case one line pointing at `docs/performance.md` is the whole edit. Commit: "Answer whether a shared capture is worth building." |

## Execution notes

Written as the phase runs: departures from the briefs above,
premises that were checked, and anything a later step should not
re-derive. The dogfood anchor run of decision 3 is recorded here
by the management session, before step 4e.

### Back brief, 2026-12-11 (AEDT)

The operator's answers to the gates below:

* **The rig's shape:** factor out `scripts/e2e-lib.sh`, which both
  `scripts/e2e.sh` and the new `scripts/client-cost.sh` source.
  Step 4b therefore refactors `e2e.sh`, which is the merge-tier
  gate, so its existing lanes must still pass unchanged.
  `scripts/e2e-xrdp.sh` and `scripts/e2e-kerbside.sh` duplicate
  two of the same helpers each and are **left alone**: converting
  them is follow-up, not part of this phase.
* **The workload:** driven against the desktop independently of
  the clients, so that it is identical whatever the client count.
  The default geometry is 1024x768, as `scripts/e2e.sh:90` uses,
  and a pass runs 60 s, which is several `STATS_INTERVAL`s.
* **The dogfood anchor run:** held. Step 4d runs the Xvfb passes
  only; the management session asks the operator before the
  anchor, and so before step 4e.
* **Pushing and opening the pull request:** granted for this phase.

### Step 4a, 2026-12-11 (AEDT)

The rig will write under `/tmp` rather than the session's scratch
directory, because `make e2e` runs these scripts in the
devcontainer against a read-only checkout; `scripts/e2e.sh:1-6`
says so. Step 4b should not re-derive that.

Decision 2's reading of CPU and RSS was corrected at source; the
note there has the detail. In short, the crate denies `unsafe`
outside three `platform/` modules and `/proc` needs none, so the
convention was not widened: `AGENTS.md`, `ARCHITECTURE.md`,
`docs/reading-guide.md` and `andris/src/lib.rs` are untouched by
this phase.

Two defects were found by reading the diff rather than the report,
and fixed before the step was committed.

* The session-end line formatted a raw cumulative snapshot, so it
  divided the *process's* CPU since andris started by the
  *session's* lifetime. With the figures in open question 4 -- a
  process 11 h 32 m old having used 21 m 59 s -- a 60 s session
  would have reported about 2198% of a core. `SessionSummary` now
  records the process's CPU as the session begins, and the line
  reports the difference. Every other field on that line is
  per-session already and stays raw.
* The `since!` macro's new optional counter treated a missing
  earlier reading as zero, so the line after any failed read would
  have reported the cumulative total as one interval's worth. It
  now yields `None`, which prints `-`.

Incidentally fixed: the session-end line called `Session::stats()`
twice and so formatted two different snapshots in one line. It
takes one snapshot now and uses it for both the summary and the
byte total.

Step 4a also broke `make e2e`, and the management session committed
it before noticing: the script asserted on the session-end line by
matching `audio starts=1 stops=1;`, and the semicolon that followed
the audio counts became a comma once the three new fields were
appended after them. `make test`, `make lint` and `pre-commit` all
passed, because the e2e lane is the only check that reads the log's
format. The fix is re-anchored on the comma rather than dropping the
`;`, which would also have matched `stops=10`, and it was folded
into step 4a so that no commit in this branch fails the gate.
**`make e2e` is part of reviewing any step that changes the metrics
line.**

### Step 4b, 2026-12-11 (AEDT)

The rig is `scripts/client-cost.sh`, with the setup it shares with
`scripts/e2e.sh` in `scripts/e2e-lib.sh`. `scripts/e2e-xrdp.sh` and
`scripts/e2e-kerbside.sh` still carry copies of two of those
helpers each; converting them is follow-up, not this phase.

`capture` and `encode` totals, and `stream encode`, are now printed
beside their means. The brief asked only for capture and encode; the
third was added because on a streaming workload `encode` reads `-`,
which would have left the risk table's mitigation -- that a
duplicated cost which is not capture shows up in the same table --
with nothing to show it. Kept on review.

**The rig had to learn to refuse, and that is the main thing step 4b
produced.** Its first version reported a confident marginal table
over passes that were not comparable. Which encoder a session uses
is not the operator's choice: an area promotes to a stream only once
its tiles have changed in enough frames closely enough together, so
under contention one session streamed a whole picture while another
streamed part of it and drew the rest at eight times the bandwidth.
The marginal display column went negative from two clients to three.
Worse for this phase, the ceiling it computed moved with the path:
841 ms a session in one run and 423 ms in another, giving 5.61% and
4.23% of a core against a threshold of 5%. The verdict flipped
between runs of the same rig.

It now takes a `--warmup`, defaulting to 20 s and discarded, after
waiting for every session to hold the mode's path for a whole
interval; it has `--workload draws` (every client `--no-h264`, so
nothing can promote) and `--workload stream` (every session
streaming, no draws); and it fails a pass whose sessions left the
mode's path or whose bitrates spread by more than half again, and
prints no marginal table when the passes did not all take one path.
With that in place the per-session figures agree to 1.00x and the
ceiling reproduces: the management session measured 5.69% where the
sub-agent measured 5.71%.

**A finding step 4e has to reckon with.** The ceiling is a function
of how much of the desktop is changing, not of the encoder. At the
same 320x240 picture the two paths cost almost the same CPU a client
(about 6.2 and 6.3 points of a core); the draws mode's ceiling was
3.78% with that picture and 5.71% with a 640x480 one, and at 640x480
the two paths agree closely, 5.69% against 5.82%. So decision 4's
"5% of a core at three clients" is underspecified: it does not say
which workload the ceiling is measured on, and the answer straddles
the threshold across plausible ones. What the Xvfb rig can settle is
the shape; which workload stands for a real desktop is what decision
3's anchor run is for, and that makes the anchor more load-bearing
than when it was written. The management session owes the operator
this question before step 4e: sharpen decision 4 to name the
workload, with the anchor run's change rate choosing it.

Two corrections to the sub-agent's report, both found by reproducing
it. `--workload stream` at 640x480 was reported as genuinely
unmeasurable, timing out waiting for the path; with the warm-up in
place it passed here with three contending clients at a spread of
1.04x, so that claim is withdrawn and `docs/development.md` no
longer presents the mixed-path observation as a current result. And
the report's single-count runs printed an empty marginal table and a
`0.00% of a core` ceiling as though they were results; both now say
they were not measured.

Not worth an issue yet: one pass failed when a ryll ignored SIGINT
for more than 15 s mid-stream. It did not reproduce in three
standalone attempts and has not recurred in the runs since the
teardown began stopping the workload first, which leaves the clients
idle rather than mid-frame. If it returns it belongs near ryll#810.

### Step 4c, 2026-12-11 (AEDT)

The two-client lane is step 10b of `scripts/e2e.sh`, reusing the
first andris at its shipped default of three clients rather than
starting a third instance. The `10b` label breaks the script's
numbering, which was left alone: renumbering every later section
would have churned the diff for nothing.

Two scripts grew beyond the brief, both necessarily. The driver
gained a `--shared frames|resize|toggle` mode, because it had no
frames-only mode and every existing mode wants a keylog. The
keylogger gained a `y` key that flips a second square between two
colours: the existing `x` paints the same colour however often it is
pressed, and earlier clients in the same run have already pressed
it, so it cannot prove that a *new* frame arrived. Proving the
survivor still receives frames after the other client leaves needs a
change that is visible, which is the point of the lane.

The lane proved the three things in-process tests could not, against
a real X server: a periodic metrics line reporting `clients 2`; a
resize from one client refused with only that client told, the
desktop keeping 1024x768; and the survivor's square changing colour
after the first client left. It also confirmed step 4a's drop-order
invariant in a live run rather than a unit test -- the first
client's own last line reads `clients 2`, because the count includes
the session that is ending.

Metrics-line assertions are anchored on the field each one needs and
what follows it: `clients N` followed by a space or end of field for
a periodic line, and `clients N; M kB written in all` for a last
line. Nothing relies on either line ending where it does, which is
the mistake step 4a made. `EXTRA_LOGS` needed no change: the drivers
are started through the library's `start`, so `cleanup` already
dumps their logs with the other processes'.

### Reordering, 2026-12-11 (AEDT)

The operator was asked, after step 4b found the ceiling tracks how
much of the desktop is changing rather than which encoder runs, how
to resolve decision 4 being silent about the workload. **His answer:
the dogfood anchor run moves ahead of step 4d and chooses the
workload, and decision 4 is sharpened to apply its threshold at the
workload matching the real desktop's measured change rate.** He also
agreed to the anchor run proceeding immediately. So the step order
is now 4a, 4b, 4c, the anchor run, 4d, 4e, and step 4d's brief
measures the workload the anchor selects rather than a default.

### The dogfood anchor run, 2026-12-11 (AEDT)

Run by the management session with the operator's go-ahead, in two
parts. The desktop is `:20` at **2032x1344**, not the 2128x1264 this
plan and open question 4 quote: that figure is from the 2026-11-17
journal and the desktop has been resized since. The areas are within
1.5% of each other, so the comparison stands, but the number in the
master plan is stale.

A second andris exported that display read-only, with `--no-audio`
and `--no-clipboard` so that nothing could write to the operator's
session, and injected no input. The operator's own andris, pid 1670
from the pipx install, was left alone throughout; it is an older
build and has neither the new fields nor the capture totals.

**Part one: what a real desktop does.** 400 metrics intervals over
six hours of real use, one client, read from Loki rather than
generated:

| | median | mean | min | max |
|---|---|---|---|---|
| fps | 1.40 | 2.71 | 1.30 | 21.50 |
| capture (mean a pass) | 0.70 ms | 0.70 ms | 0.50 ms | 1.50 ms |
| encode (mean a pass) | 0.20 ms | 0.27 ms | 0.10 ms | 1.40 ms |
| display | 53 kbit/s | 140 kbit/s | 45 kbit/s | 2535 kbit/s |

**Streams created in all 400 intervals: zero.** A real desktop is a
draws-only desktop, and a quiet one: 1.4 fps and 53 kbit/s at the
median. Every workload the rig runs is far busier -- its `draws` mode
at 640x480 sends 15,820 kbit/s, three hundred times the median. So
the 5.69% ceiling the rig measured there says nothing about this
desktop, and the `stream` mode describes a case this desktop has
never once entered. Note also that `changed N% of captured` is a
ratio of changed area to *captured* area, not to the screen: at
1.4 fps its median is 94%, because what little is captured has
nearly all changed. It is not a measure of how much of the desktop
moves.

**Part two: three clients on the real desktop.** Three headless ryll
clients, 45 s, twelve intervals. The desktop was busier than its
median while this ran, at about 10.9 fps, because the run's own
output was scrolling in a terminal on it:

* capture a session: 165 to 266 ms an interval, median about 230 ms
* encode a session: 76 to 93 ms an interval
* process CPU: 5.2 to 5.6% of a core, RSS 91 MB, `clients 3`
* no streams, no refreshes, all lz4 draws

Two things follow. **A client on this desktop costs on the order of
one or two points of a core**, an order of magnitude below the 13 to
15 points a client the rig measured at 640x480. Treat the arithmetic
behind that loosely: subtracting the roughly 3% open question 4
records for one client from this run's 5.4% for three gives about 1.2
points, but the 3% is a systemd figure for v0.1.0 at 2128x1264 over
eleven hours of mixed activity, and the 5.4% is this build at
2032x1344 over 45 s at about 10.9 fps. The two are not like for like.
Step 4d's rig headline, where one, two and three clients were
measured the same way in the same minutes, is the better-controlled
number at about 1.6 points a client; the anchor's agreement with it is
corroboration rather than an independent measurement. And **the ceiling is 4.6% of
a core at this activity, but of wall time, which here exceeds the
whole process's CPU**: see the correction in decision 4. At the
desktop's median activity rather than this busy moment the same
arithmetic gives a few tenths of a point.

What step 4d should measure, therefore, is the `draws` path at a
picture small and slow enough to put the rig near a real desktop's
1.4 fps and tens of kbit/s, with the busier sizes kept only to show
the curve. What step 4e has to weigh is a ceiling expressed in wall
time against a process that spends 5.4% of a core serving three
clients.

### Step 4d, 2026-12-11 (AEDT)

The headline configuration is a 128x96 picture at 2 frames a second,
which sends 62 kbit/s against the real desktop's median 53, found by
probing three sizes at one client. Three runs at each client count,
because the two-to-three step varied almost threefold between them:
no marginal number here rests on one sample. The raw logs are kept
outside the repository, under this session's scratch directory, and
the management session checked each run's ceiling against its log
rather than against the report.

Two claims in `docs/performance.md` were corrected on review. It said
the process CPU figure comes from `getrusage`, which is the approach
step 4a rejected; it reads `/proc/self/stat`, and because the rig's
cross-check reads the same two fields from outside, that check tests
the interval arithmetic and the choice of process rather than being
an independent source. And it said raising `--frame-interval-ms` cuts
cost in proportion, which nothing measured: the rig varied picture
size and frame rate together, never the rate alone.

`docs/development.md` had grown its own ceiling figures while
describing the rig, and they already disagreed with
`docs/performance.md` at the third digit because the windows differed.
It now describes the rig and points at that page for numbers, so one
set of figures cannot age in two places.

### Step 4e, 2026-12-11 (AEDT)

**Deferred.** Open question 4 carries the answer and the reasoning,
Future work carries the numbers, and `docs/performance.md` states the
outcome as a fact about andris rather than a plan decision. Nothing
of the shared capture path was built, and `ARCHITECTURE.md` did not
change, the shape of the system being unaltered.

The step was briefed to give its own reading rather than ratify the
management session's, and it returned two corrections worth keeping.
The brief said "the ceiling exceeded total process CPU"; it did not.
The ceiling on the real desktop is 4.6% of a core, below the process's
5.4% of CPU. The figure that exceeds it is the *total* capture wall
time across three sessions, 6.9%. Decision 4's correction and
`docs/performance.md` both state it correctly; the error was in the
brief alone, and the answer keeps the two apart. It also pushed back
on the 1.2-points-a-client figure as less well controlled than the
rig's 1.6, which was right, and the anchor-run note above is softened
accordingly.

Its own argument is better than the arithmetic the plan asked for, and
it is recorded in the answer: three clients cost the whole process
5.4% of a core, so a 5%-of-a-core saving would mean removing nearly
everything andris does. And the 5% was calibrated as "roughly the cost
of one whole client" when a client was assumed to cost 3%; a client
measures one to two points, so as written the threshold asked sharing
to buy back three or four clients' worth of machine. On a quiet desktop
it was never a test sharing could pass. The verdict therefore rests on
the margin -- an order of magnitude at the anchor-chosen workload, more
than twenty times at the real desktop's median -- rather than on the
threshold being a sound instrument.

## Risks and mitigations

| Risk | Mitigation |
|------|------------|
| The rig's numbers are dominated by Xvfb and ryll rather than by andris, and the marginal cost looks like noise | The rig reports per-session `capture` and `encode` totals from andris's own `Stats` beside the process figure, so the share of the process that is andris's display path is visible. If the marginal CPU is within the run-to-run spread that step 4d measures across three runs per client count, the verdict in 4e says so rather than reporting a difference that is not there. Checked by the management session when it reviews 4d's diff, against the spread in the table. |
| A synthetic 1024x768 workload says nothing about a 2128x1264 desktop, and the published number misleads an operator | Decision 3's anchor run, and `docs/performance.md` stating in its own words that the numbers come from a fixed-geometry Xvfb. The management session runs the anchor and records it in Execution notes before 4e; if the scaled rig figure is nowhere near open question 4's 3%, 4e says the rig does not predict a real desktop instead of publishing a prediction. |
| Decision 4's threshold turns out to be the wrong question -- capture is cheap but something else duplicates expensively | The rig reports encode totals as well as capture, so a duplicated cost that is not capture shows up in the same table. 4e is briefed to reconcile and report, not to force the answer into the shared-capture frame; a finding that the duplication is somewhere else goes to Future work with its number. |
| Step 4a's `/proc/self/stat` or `/proc/self/status` read is wrong, and every number after it is wrong | Unit tests in 4a assert the delta arithmetic against a known `elapsed`, and 4b's rig cross-checks the process CPU it reads from andris's own line against what it can read externally for the same pid -- a disagreement of more than a few percent is a failed pass. Management session checks that cross-check exists when reviewing 4b. |
| The two-client e2e lane flakes in the merge queue, as the liveness tests did (#131) | 4c asserts on what arrives through each client's control socket with the script's existing `wait_until` bounds, never on a timeout, and the lane runs in the merge tier only. #131 is the standing example and is open; if the new lane flakes the same way it is reported against #131 rather than retried. |
| The anchor run disturbs the operator's working desktop | It is not a sub-agent's to run. The back brief gates it, the management session runs it at a time the operator picks, and the operator is told in advance that phase 3's rule will refuse resizes from all three clients while it is up. |

## Definition of done

- [ ] `pre-commit run --all-files` passes.
- [ ] `make lint` and `make test` pass, with cargo in Docker and
      never on the host.
- [ ] The periodic metrics line and the session-end line each carry
      a process CPU percentage, an RSS figure and a live client
      count, and `docs/running.md`'s `## Metrics` example line and
      field list name all three.
- [ ] `grep -c 'process cpu' andris/src/server/stats.rs` is
      non-zero and `grep -rn 'criterion' andris/Cargo.toml
      Cargo.toml` finds nothing: the measurement went in as a gauge
      and a script, not as a bench (decision 6).
- [ ] `scripts/client-cost.sh --help` runs and exits zero, and the
      script exits non-zero when a pass fails its live-session
      assertion.
- [ ] `scripts/e2e.sh` has a lane in which two sessions are live in
      andris at the same moment, asserted from andris's log rather
      than inferred from two processes existing.
- [ ] `make e2e` passes with the new lane.
- [ ] `docs/performance.md` exists and states, for a named machine
      and date: the CPU, RSS and bandwidth at one, two and three
      clients; the spread across at least three runs at each count;
      the per-session capture and encode totals; and the ceiling at
      three clients, said to be a share of a core of **wall** time
      per decision 4's correction, never quoted as CPU.
- [ ] `docs/performance.md` is linked from `docs/index.md`'s
      Documentation Index and from `docs/running.md`'s "High CPU
      use" section.
- [ ] Open question 4 in `PLAN-multi-client.md` carries an
      **Answered \<date\>:** paragraph naming the measured ceiling,
      on the anchor-chosen workload and on the real desktop, and
      whether the threshold was crossed -- and, since decision 4's
      correction means the ceiling is wall time rather than CPU,
      saying what it was weighed against instead.
- [ ] Either the shared capture path is deferred and Future work
      states the number it failed to reach, or it is accepted and
      has a row of its own in the Execution table -- and in neither
      case has any of it been built in this phase.
- [ ] The dogfood anchor run is recorded in this plan's Execution
      notes, with its geometry, duration and figures, or a sentence
      saying the operator declined it and what that leaves unproven.
- [ ] No fact about the cost of a client is stated differently in
      `docs/performance.md`, `docs/running.md` and
      `PLAN-multi-client.md`.
- [ ] No code was translated from x11spice or spice-server.

## Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.

Two gates, both cheap to agree and expensive to redo:

* **Before step 4b**, agree the rig's shape: one script or a
  shared `e2e-lib.sh`, whether the workload drives the desktop
  independently of the clients, and the default geometry and
  duration. The rig is the phase's instrument and every number
  after it inherits its shape; rebuilding it after 4d has run
  means re-running every measurement.
* **Before step 4e**, the dogfood anchor run of decision 3. It
  needs the operator's go-ahead and their choice of when, it
  attaches three clients to the desktop they are using, and it
  will refuse resizes from all three while it is up. If the
  operator declines it, 4e proceeds and the Definition of done
  records what that leaves unproven.
