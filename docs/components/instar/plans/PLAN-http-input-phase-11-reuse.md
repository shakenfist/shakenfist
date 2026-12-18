# HTTP input phase 11: chain fetcher reuse

## Status: In progress

## Planning effort

High. The master plan's section for this phase
(`PLAN-http-input.md:1467-1488`) was written on 2026-12-10, before phases
8, 9 and 10 ran, and the survey found its central sentence wrong in both
halves: the second open is not chain discovery's, and the operations that
make it are not the ones named. Rescoping it meant reading the ownership
path from `BackingStore` through `VirtioBlockDevice`, `DeviceSet` and the
I/O thread end to end, because that path -- and not the fetcher -- is
what makes reuse hard. It also meant re-arguing why the phase is worth
running at all, because the survey found a correctness defect the section
does not mention and which the reuse removes by construction.

## Scope

**In scope.**

* One fetcher per standalone remote input instead of two, achieved in
  `describe_standalone_image` (`src/vmm/src/main.rs:10373`) and nowhere
  else.
* The measurement that says whether that is worth doing, built first and
  reported before the change is written.
* A test for the property the second open silently breaks today: that one
  operation reads one version of one object.
* Folding what the phase found back into the master plan.

**Out of scope.**

* **The fetcher.** It gets no change. It cannot serve a second source --
  `serve` opens one (`src/fetch/src/main.rs:417-431`) and then loops,
  `HttpSource` holds one pinned validator, and `CachingSource` is built
  once per process with no URL in its key (`:427`) -- and teaching it to
  would undo phase 4's confinement for a performance feature. Phase 7
  argued this at `PLAN-http-input-phase-07-scope.md:190-205` and the
  argument still holds.
* **`check`, `info`, `measure`, `copy`, `map` and `snapshot list`.** Each
  already opens exactly once. The master plan named `check`; it is wrong,
  and this plan's commit corrects it.
* **Chain discovery over a URL.** `info --chain` (`main.rs:17105`) and
  `check --chain` (`:18284-18293`) refuse a URL by name. Nothing here
  widens that.
* **Any sharing between processes**, any fetcher-side cache shared across
  sources, and any change to the protocol.
* **Fixing the two-pin defect by any route other than removing the second
  open.** A size or validator cross-check between two opens is the
  alternative, and it is the worse one: it keeps the cost this phase
  exists to remove and adds a comparison that can only ever report a
  problem it could have prevented.

## What the survey found

The section's two framing sentences are both wrong, and one of its
justifications belongs to a different phase. More usefully, the second
open is not only a cost.

### The double open is in `describe_standalone_image`, not chain discovery

The section says `convert`, `check` and `compare` "open a remote level 0
twice, once for chain discovery's probe and once for the operation's own
VM". Chain discovery is never involved. `resolve_image_input`
(`main.rs:10558`) sends `InputSource::Path` to `discover_backing_chain`
(`:10568`) and sends `FileUrl` and `Url` to `describe_standalone_image`
(`:10578`), so a URL never reaches discovery at all. The two opens are
both inside `describe_standalone_image`: the probe at `:10379` and the
operation's own at `:10439`, under a comment at `:10437` that says in so
many words "A second fetcher, for the operation's own VM". The probe's
store is moved into `execute_info_operation_on` at `:10395` and dropped
with that VM's device set, which is what reaps the first fetcher.

### `check` does not open twice; `dd` and `bench` do

`run_check` opens through `open_check_input` (`:18080`), which makes a
single `fetch::open_info_input` call (`:18108`) and runs no probe VM. The
operations that reach the double open are the four that call
`resolve_image_input`: `run_bench` (`:10962`), `compare_images` (`:19197`
and `:19201`, once per input, so a two-URL compare opens four times),
`run_convert` (`:20244`) and `run_dd` (`:22688`). `run_measure` opens
once (`:23089`), as do `info` (`:17177`), `copy` (`:17644`), `map`
(`:23632`) and `snapshot list` (`:24443`).

### The two opens pin two different objects, and nothing compares them

This is the finding that changes what the phase is for. Each
`open_info_input` on a URL spawns its own fetcher
(`src/vmm/src/fetch/input.rs:233`), which resolves and screens the
address again (`pin_target`, `src/vmm/src/fetch/connect.rs:271-296`, run
from `spawn_remote_fetcher` at `:442-451`), performs its own TLS
handshake inside the fetcher, and pins its own HTTP validator at
`HttpSource::open` (`src/fetch/src/remote.rs:696`). The validator is what
makes a single source safe: a mid-read change to the object is caught,
because every subsequent read carries it.

Across two sources there is no such check. `describe_standalone_image`
takes the format and the cluster size from the probe -- that is, from
whatever version the first fetcher pinned -- and then returns a
`StandaloneImage` whose `opened` field, and therefore every byte the
operation reads, comes from the second fetcher's pin. For a raw or
unknown image the reported `virtual_size` is computed from the *second*
open's `apparent_size` (`:10444`) while the format deciding that branch
came from the first. `probe_length` is read at `:10380`, passed to the
probe VM at `:10395`, and never used again: the two opens' measurements
of the same object are never compared with each other.

So a server that changes the object between the two opens -- or a round
robin of backends serving different objects under one name -- gets
`instar` to describe one version and convert another, with no error. The
operation that is most exposed is `compare`, which opens four times for
two URLs and whose entire purpose is to answer whether two objects are
the same.

### Neither measurement tool named can measure what this phase saves

The section wants phase 6's replay harness and phase 9's fault-injection
rig "to show whether it saves anything measurable". Both exist; neither
can. `src/fetch/src/remote/replay.rs` counts HTTP requests and requested
bytes for a read trace with and without the cache (`measure` at `:432`),
over a plain-TCP loopback `TcpListener`, against a single in-process
`HttpSource` it constructs itself (`:332-335`). It never spawns a
fetcher, never performs a handshake and never reads a clock. Phase 9's
rig is `tests/helpers/range_server.py`, which counts requests (`:208`
and `:224`, exposed as the `requests` property at `:456`) and can serve
TLS (`:402`) but times nothing and counts no connections.
Both are correctness instruments. The measurement this phase needs does
not exist yet, which is why building it is step 11a rather than an
assumption.

### What a second open actually costs

The section says "a TLS handshake, the pin and a cold cache, not the
single ranged GET that `HttpSource::open` issues". The last clause is
right: `HttpSource::open` (`remote.rs:696`) makes exactly one
`wire.exchange(0, ...)`, a one-byte read at offset zero that sizes and
pins, and there is no `HEAD`. The rest is right as far as it goes and
misses three items. A second open also pays a fetcher process spawn, the
confinement setup that process performs, and the protocol init exchange
(`spawn::start_fetcher` and `open_and_init`, `connect.rs:465-507`); and
"the pin" is two things, a host-side DNS resolution plus address
screening that is not cached across opens, and the HTTP validator
discussed above.

### Phase 6 declined something else

The section says widening the fetcher to serve a second source is what
"phase 6 already declined once for the same reason". Phase 6 declined
widening the sandbox for *concurrency* -- a second connection or a second
thread (`PLAN-http-input-phase-06-prefetch.md:40`, `:136`, `:216`). The
shared principle, not widening the fetcher for performance, does carry;
the subject does not. The argument this section wants is phase 7's, at
`PLAN-http-input-phase-07-scope.md:190-205`.

### The device is already shared, and that is a trap rather than a shortcut

`execute_info_operation_on` takes the store by value (`:4333`), builds a
`VirtioBlockDevice` (`:4412`), and immediately wraps it in an
`Arc<Mutex<_>>` (`:4423`) to put in the `DeviceSet` (`:4425`, and
`SharedDevice` at `src/vmm/src/io_thread.rs:255`). It is tempting to keep
that `Arc` alive and hand the same device to the second VM. Decision 1
rejects that: see there.

### Two stale references in phase 7's plan

Phase 7 cites `main.rs:14709` for the move into the VM; it is now
`:10654-10661`, in `open_standalone_device` at `:10640`. It cites
`src/vmm/src/fetch/mod.rs:394` for `impl Drop for RemoteSource`; it is
now `:447`. Landed plans are not rewritten -- phase 7 set that precedent
-- so these are recorded here rather than corrected there.

### Corrections made at source in this phase's planning commit

The master plan's phase 11 section is corrected to say where the two
opens are, to name `convert`, `compare`, `dd` and `bench` rather than
`convert`, `check` and `compare`, to attribute the second-source argument
to phase 7 rather than phase 6, to say that neither named instrument can
measure a saving, and to record the two-pin defect. The `docs/plans/index.md`
row for this plan carries the same. Later steps must not redo any of it.

### Nothing else was wrong

Every other claim in the section checked out: the fetcher genuinely
cannot serve a second source, the store is genuinely moved by value into
the VM, `HttpSource::open` genuinely issues one ranged GET, no earlier
phase shipped any part of the reuse, and phase 7 did not widen the
operation set after writing this section.

## Decisions

**1. Reuse means handing the store back, not sharing the device.**
The probe VM's `VirtioBlockDevice` carries state that belongs to one
guest: `state: MmioState` and `last_io_error`
(`src/vmm/src/virtio/block.rs:99-117`). A device that has completed one
guest's feature negotiation and may be carrying that guest's first I/O
error is not a device the next guest may be handed, and nothing in the
virtio seam resets it. So the change reclaims the `BackingStore` when the
probe VM finishes and builds a fresh device around it, leaving every
VM's device state as fresh as it is today.

Two alternatives were rejected. Sharing the store as
`Arc<Mutex<BackingStore>>` between the two VMs puts a lock acquisition on
every virtio read in order to save one handshake, which is the wrong
trade in a project whose read path is the thing it is for. Giving
`VirtioBlockDevice` a lifetime so that it borrows the store infects
`DeviceSet`, `SharedDevice` and the I/O thread with that lifetime -- a
wide, invasive change to the hottest structure in the VMM, for an
optimisation.

**2. The store comes back only on the success path, after the I/O thread
is joined.**
`thread.stop()` (`main.rs:4565`) joins (`io_thread.rs:450-455`) and
`Drop` calls `stop` (`:458-461`), so once that line has run no other
thread holds a clone of the device; `device_set` still does, and must
release it before the store can be reclaimed. The function also has three
early `return Err` arms inside the vCPU loop (`:4555`, `:4558`, `:4561`)
that never reach `stop()` and rely on `Drop`. A signature returning the
store alongside the result cannot express those arms, and should not try:
an error there ends the operation, so the second open never happens and
dropping the store is correct. **A reclaim that fails must be an error,
never a fall back to opening again.** A silent fallback would make this
phase a no-op that measures as a success and leaves the two-pin defect in
place.

**3. The whole change lands in `describe_standalone_image`.**
All four affected operations reach the double open through
`resolve_image_input` (`:10558`), so one function serves `convert`,
`compare`, `dd` and `bench` with no call-site changes and no new
argument threaded through four signatures. This is also why `check` needs
no work: it is not on that path.

**4. Measure before building, and let the measurement decide.**
The section asks for this and the survey found nothing that can do it, so
step 11a builds the instrument and reports before step 11b writes any of
the change. If the saving on an injected-latency run is under about ten
per cent of a representative `convert`, the optimisation half is not
worth its risk, and the phase reduces to the correctness half -- which
stands on its own, because decision 6's defect is real whatever the
timings say. The gate is in the back brief.

**5. The measurement reports two figures, loopback and injected.**
A loopback TLS handshake costs tens of microseconds; the same handshake
across a network costs a round trip, and a second open pays DNS, TCP,
TLS and a one-byte ranged GET before any data moves. Measuring only on
loopback would understate the saving by orders of magnitude and would
likely conclude, wrongly, that the phase is pointless. Measuring only
with injected latency would overstate how much of a real conversion it
is. So report both, with the injected figure modelling a plausible
round trip and saying which figure it used.

**6. The two-pin defect is fixed here, by removal, and recorded rather
than filed.**
It is in scope because this phase's work eliminates it by construction:
one open is one pin. Filing it as an issue as well would be filing a bug
against code that the next pull request deletes. If the phase is deferred
or the measurement kills its optimisation half, the defect needs an issue
of its own instead, and the back brief asks about exactly that.

**7. The single-pin property gets the phase's acceptance test.**
Phase 9 step 9c gave `tests/helpers/range_server.py` the ability to
consume a sequence of behaviours, one per request. Use it to serve one
object to the first request and a different one afterwards, and assert
that the operation either reads one version throughout or fails naming
the problem -- never silently describes one version while converting
another. Written against `develop` this test fails; after step 11b it
passes. That makes the phase's deliverable a regression test for a
correctness property rather than a benchmark, which is the right thing
for an optimisation to leave behind.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 11a | high | opus | none | **Measure what the second open costs, before anything is changed.** Read decisions 4 and 5 of this plan first; the two-figure requirement is not optional and a single loopback number is a wrong answer. Neither existing instrument can do this: `src/fetch/src/remote/replay.rs` counts requests and bytes for one in-process `HttpSource` over plain TCP (`measure` at `:432`, the source constructed at `:332-335`) and reads no clock, and `tests/helpers/range_server.py` counts requests (`:208` and `:224`, exposed as the `requests` property at `:456`) and serves TLS (`:402`) but counts no connections and times nothing. Extend `range_server.py` -- do not write a second server -- to count accepted connections and completed TLS handshakes separately from requests, and to delay a configurable number of milliseconds before accepting a connection and before answering a request, so a round trip can be modelled. Keep every existing constructor and caller working untouched: `tests/test_info_http.py`, `test_scope_http.py`, `test_remote_progress.py`, `test_remote_redaction.py` and `test_http_faults.py` all use this fixture. Then measure `instar convert` of a representative remote qcow2 -- pick one from `tests/manifest.json` and say which and why -- against that server over TLS, reporting for each run: connections accepted, TLS handshakes, HTTP requests, and wall time, at zero injected latency and at an injected latency you choose and justify. Run each measurement enough times to state a spread rather than a single number, and run everything under `timeout`. Python style here: single quotes except docstrings, never triple-single quotes, wrap at 120 columns, no trailing whitespace. **Report the figures as measurements, including any that argue against the phase** -- a result that says the saving is negligible is the most valuable thing this step can produce and must not be smoothed over. Change no Rust. Commit subject: "Measure what a second fetcher costs." |
| 11b | high | opus | none | **Open the remote input once.** Do not start until the operator has cleared the gate in the back brief, which depends on 11a's figures. Read decisions 1, 2 and 3 first: the shape is chosen, and the three rejected alternatives are rejected for reasons. Today `describe_standalone_image` (`src/vmm/src/main.rs:10373`) opens twice, at `:10379` and `:10439`, the second under a comment at `:10437` that this change makes false and must rewrite rather than leave. Make `execute_info_operation_on` (`:4332`, taking `input_backing: BackingStore` at `:4333`) give the store back on success, and have `describe_standalone_image` build the operation's device from the store the probe returned instead of calling `fetch::open_info_input` a second time. The ownership path is the whole difficulty: the store goes into a `VirtioBlockDevice` (`:4412`), which is wrapped in an `Arc<Mutex<_>>` (`:4423`) and cloned into the `DeviceSet` (`:4425`) and into the I/O thread's `IoDevice` entries; `thread.stop()` (`:4565`) joins (`src/vmm/src/io_thread.rs:450-455`) so no other thread holds a clone past that point, but `device_set` does, and the final `device_set.io_error_for(true)` (`:4573`) reads it on the no-result path. Per decision 2 the store returns only on the success path -- the three early `return Err` arms at `:4555`, `:4558` and `:4561` keep dropping it -- and **a reclaim that cannot happen is an error, never a second open**: no fallback, because a fallback would leave the defect in place while measuring as a success. Keep the probe's VMDK-descriptor refusal (`:10386`) working; it reads from the probe's store before the probe VM runs. Note that the operation's VM now starts with the probe's cache warm, so any test asserting a request count may legitimately change -- grep `tests/` and `src/fetch/src/remote/replay*` for such assertions, say which you found, and update them with the new number and a reason rather than loosening the assertion. Do not touch `src/fetch/` or `src/crates/fetch-protocol/`: the fetcher gets no change in this phase. Verify with `make instar`, `make lint`, `make test-rust` and the integration classes that drive a URL; classify every `stestr` run with `tools/ci/check-stestr-run.sh` and never by reading its totals block, which prints `Failed: 0` for a run that lost a worker. **Never run `make test-ci` or `make test-integration` on this host.** Commit subject: "Open a remote input once, not twice." |
| 11c | medium | sonnet | none | **Prove one operation reads one object.** Read decision 7. The property is that an operation never describes one version of a remote object while converting another; today it can, because the two opens pin independently -- the format and cluster size come from the probe's pin and every byte read comes from the second's, with `probe_length` (`main.rs:10380`) never compared against the second open's `apparent_size`. Write the test using the per-request behaviour sequences phase 9 step 9c added to `tests/helpers/range_server.py` (the behaviour constants are at `:45-97`): serve one object to the first request and a materially different one -- a different format and a different length, so the mix is unmistakable -- to every request after it, then assert the operation either reports one version consistently or fails with a message naming the problem. Assert on the message, not just the exit code. Use `fetch_environment(allow_loopback=True)` (`:570`) as every existing test in this family does. **Run the test against `develop` first and record that it fails, and how**, then against this branch and record that it passes: a test for a defect that was never seen failing is a test of nothing. Put both runs in this plan's execution notes verbatim. If step 11b has not landed when you start, write the test, record the `develop` failure, and say so. Python style: single quotes except docstrings, never triple-single quotes, wrap at 120 columns, no trailing whitespace. Commit subject: "Refuse to read two versions of one object." |
| 11d | medium | sonnet | none | **Record what phase 11 found.** Add to `docs/plans/PLAN-http-input.md`'s phase 11 section what the implementation discovered that this plan did not predict, in the style of the phase 5 to 10 sections. **The survey's corrections are already made** in this phase's planning commit -- the section already says the two opens are in `describe_standalone_image` rather than chain discovery, already names `convert`, `compare`, `dd` and `bench` rather than `convert`, `check` and `compare`, already attributes the second-source argument to phase 7, already says neither named instrument can measure a saving, and already records the two-pin defect, and `docs/plans/index.md`'s row carries the same. Do not redo any of that. Leave landed phase plans alone, including phase 7's two stale line references, which this plan records in its survey section instead -- phase 7 set the precedent of not rewriting a landed plan's lineage. Put step 11a's figures in the master plan's phase section, not only in this plan, because the next reader deciding whether a similar optimisation is worth it needs the numbers and will not read a closed phase plan. Do not set this phase's Execution status or `Merged` cell: phase 12's first commit closes it out. Commit subject: "Record what phase 11 found." |

Step 11a runs first and alone, because decision 4 makes 11b conditional
on its result. 11c may be written in parallel with 11b -- it touches only
`tests/` and must see the `develop` failure before 11b lands -- but its
passing run has to wait for 11b. 11d runs last, because it reports 11a's
figures and 11b's outcome.

## Risks and mitigations

* **The measurement measures loopback and concludes the phase is
  pointless.** This is the most likely way for the phase to reach a wrong
  answer confidently. Decision 5 requires two figures and step 11a's
  brief says a single loopback number is a wrong answer; the management
  session re-runs one injected-latency measurement itself rather than
  taking the report's word for it.
* **The reclaim silently falls back to a second open.** Then every test
  passes, the measurement shows the expected saving on the paths that
  work, and the two-pin defect stays. Decision 2 forbids the fallback and
  step 11c's test is the independent check: it fails if a second pin
  still exists, whatever the code reads like.
* **The warm cache changes a test that asserts a request count, and the
  change is made by loosening the assertion.** That would discard a real
  signal. Step 11b's brief requires the new count and a reason, not a
  weaker predicate; the management session reads the diff for
  relaxed assertions specifically.
* **Reclaiming the store from the `Arc` races the I/O thread.** It cannot
  past `thread.stop()`, which joins -- but a future change that moves the
  reclaim above that line would reintroduce it silently. The comment the
  change leaves must say that the join is what makes the reclaim sound,
  not merely that the reclaim happens after it.
* **The phase grows into fixing the two-pin defect for the chain case
  too.** Chain discovery does not accept a URL, so there is no chain case;
  if the implementation finds one, that is a survey error worth stopping
  for rather than a scope extension.

## Definition of done

Each item is checked by running the command named, and the result goes in
the execution notes.

1. `awk '/^fn describe_standalone_image/,/^}/' src/vmm/src/main.rs | grep -c open_info_input` returns `1`. It returns `2` on `develop`.
2. A `convert` of a remote image accepts exactly one TLS connection at
   the test server, measured by the fixture's own connection counter
   rather than by reading the code.
3. Step 11c's test fails on `develop` and passes on this branch, and both
   runs are quoted in the execution notes.
4. `git diff develop...HEAD -- src/fetch/src/confine.rs src/crates/fetch-protocol/src/` is empty: the fetcher's confinement and the protocol are untouched.
5. The master plan's phase 11 section contains neither the phrase
   "chain discovery's probe" nor `check` among the operations it says
   open twice, and does name `dd` and `bench`. Checked by reading the
   section, because a grep for a phrase cannot tell a corrected sentence
   from one that describes the correction.
6. Step 11a's figures appear in both this plan's execution notes and the
   master plan's phase 11 section, each with the command that produced
   them and the injected latency used.
7. `make instar` builds, `make lint` is clean, `make test-rust` passes,
   and every `stestr` run is classified with
   `tools/ci/check-stestr-run.sh`.
8. `pre-commit run --all-files` passes.
9. No plan phase, step or decision number appears in any file outside
   `docs/plans/`.

## Execution notes

Implementation began on 2026-12-18 (AEDT). The back brief's three points
were put to the operator before any step ran, and all three were answered
as this plan proposed: the measurement gate stays at about ten per cent
of a representative remote `convert` on an injected-latency run, the
two-pin defect is not filed as an issue because this phase's removal of
the second open closes it, and the correctness half alone justifies the
phase if the figures disappoint, so steps 11b and 11c run either way.

Five references in this plan were wrong when it was written and are
corrected above, found while checking step 11a's brief against the tree
before sending it. `range_server.py` counts requests at `:208` and
`:224`, exposed as the `requests` property at `:456`, not at `:385`,
which is inside the behaviour sequence. Its behaviour constants run
`:45-97`, not `:40-80`. `fetch_environment` is at `:570`; `:499-513` is
inside `mint_trust_chain`. And the fixture has five callers, not four:
`tests/test_http_faults.py` uses it with per-request sequences and must
keep working alongside the four this plan named.

### What a second open costs, measured

Step 11a extended `tests/helpers/range_server.py` to count accepted
connections and completed TLS handshakes apart from requests, and to wait a
configurable number of milliseconds before taking up a connection and before
answering a request. Every figure below is `instar convert -O raw <url>
<file>` against that server over TLS on kasm, timed around the subprocess and
read from the fixture's own counters, seven repeats for `cirros-qcow2` and
three for `debian-12-sfagent`. The injected latency is 25 ms, a moderate
same-continent round trip, with 100 ms run as well to show what distance does
and does not change. The fixture takes its accept wait before the handshake
begins, so one wait covers the connect and the handshake together where a
network charges each its own: every injected figure is a floor.

`cirros-qcow2`, 20.7 MB on disk and 112 MiB virtual:

| Run | Conn | TLS | Requests | Repeated ranges | Median | Range |
|-----|------|-----|----------|-----------------|--------|-------|
| convert, no injected latency | 2 | 2 | 28 | 2 | 1.204 s | 1.032-1.246 |
| convert, 25 ms | 2 | 2 | 28 | 2 | 1.732 s | 1.577-1.869 |
| convert, 100 ms | 2 | 2 | 28 | 2 | 3.852 s | 3.705-4.064 |
| convert, 25 ms on the accept only | 2 | 2 | 28 | 2 | 1.257 s | 1.136-1.419 |
| convert, 25 ms on the replies only | 2 | 2 | 28 | 2 | 1.809 s | 1.631-1.999 |
| convert, 1000 ms on the accept only | 2 | 2 | 28 | 2 | 2.947 s | 2.756-3.168 |
| `info` over the URL | 1 | 1 | 2 | 0 | 0.271 s | 0.255-0.309 |
| `info` over a `file://` URL | 0 | 0 | 0 | 0 | 0.157 s | 0.152-0.166 |
| convert from a local path | 0 | 0 | 0 | 0 | 0.398 s | 0.375-0.413 |

`debian-12-sfagent`, 467 MB on disk and 2.76 GiB virtual:

| Run | Conn | TLS | Requests | Repeated ranges | Median | Range |
|-----|------|-----|----------|-----------------|--------|-------|
| convert, no injected latency | 2 | 2 | 483 | 2 | 12.579 s | 12.560-15.327 |
| convert, 25 ms | 2 | 2 | 483 | 2 | 28.705 s | 27.904-30.023 |
| `info` over the URL | 1 | 1 | 2 | 0 | 0.270 s | 0.260-0.276 |
| `info` over a `file://` URL | 0 | 0 | 0 | 0 | 0.187 s | 0.181-0.190 |

The counters settle what the second open is on the wire: two connections and
two handshakes for one convert, and exactly two repeated byte ranges, the
`bytes=0-0` pin and the first 64 KiB block, which the second fetcher asks for
again because its cache is empty. Nothing else is duplicated, because the
probe reads only those two.

What it costs divides into a fixed part and a per-round-trip part. The fixed
part is 0.113 s for the smaller image and 0.082 s for the larger, taken as
`info` over the URL minus `info` over a `file://` URL -- the same fetcher
spawn and confinement on both sides of that subtraction, so what is left is
the resolution, the screening, the connect, the handshake and the pinning
GET. The per-round-trip part is one accept, measured at 0.87 of an injected
wait from the 1000 ms run, and two repeated requests at 0.86 each from the
replies-only run, so 2.59 waits. That puts the second open at 0.178 s of a
1.732 s convert at 25 ms (10.3 per cent) for `cirros-qcow2`, and 0.147 s of
28.705 s (0.5 per cent) for `debian-12-sfagent`. Because the cost is fixed
while the conversion is not, 20.7 MB is roughly where the saving stops being
a tenth of the run: a convert that takes longer than about 1.8 s at 25 ms
saves less than ten per cent of itself.

The 25 ms `cirros-qcow2` figure was re-run independently by the managing
session, with its own driver rather than the step's, because a measurement
that decides a gate should not be taken on one report's word: three repeats
gave a median of 1.670 s over 1.615-1.794, and the counters agreed exactly at
two connections, two handshakes and 28 requests. The script is
`/srv/nobackups/claude-tmp/claude-1000/s/457097791573/scratchpad/p11/review-11a/recheck.py`.

**The gate is not met for a representative convert, and the phase continues
anyway.** Ten point three per cent is the share for a 20.7 MB image, and the
share falls as the image grows, to half a per cent at 467 MB; remote inputs
worth converting are cloud images of that size and larger, so the saving is
below the threshold decision 4 set. The operator's answer to back brief point
3 governs what follows: the correctness half justifies the phase on its own,
so steps 11b and 11c run, and the optimisation is what the change also
happens to do rather than the reason it lands.

### The tests that one operation reads one object, run both ways

`tests/test_http_one_object.py` serves `cirros-qcow2` on the first connection
and a different object on every later connection under the same URL
(`later_path=` on `tests/helpers/range_server.py`), then runs `convert -O raw`.
The switch is on the connection, not the request count: the probe makes two
requests and the convert twenty-odd, so a count has no fixed boundary, while the
second open is always a second connection. Two cases:

* an unrecognised 3 MiB object. The old binary fails loudly with only
  `convert operation failed` (`connections=2`), naming no change of object.
* a copy of the first object with 64 bytes flipped at 11/20 of its length: same
  format, same length, a different validator and content. The test first
  converts the copy on its own and requires that to succeed and differ. Offsets
  at 55, 65 and 75 per cent did; 85 per cent did not convert at all. The old
  binary **succeeds silently** (`rc=0`, `connections=2`, `requests=28`) with an
  output whose digest is neither object's: this is the defect.

Both runs below are of the file as committed, and both were run twice, once by
the step and once again by the managing session, which reproduced every figure
quoted here. The quotes keep the result line and the assertion that fired; the
traceback frames between them say only where in the file the assertion is.

Old binary (`instar-pre-11b`, named through `INSTAR_BINARY_PATH`):

```
selection contains 2 tests
{1} ...test_a_convert_never_mixes_two_versions_of_one_object [1.091s] ... FAILED
AssertionError: failed without naming a change of object:
    rc=1 connections=2 requests=4
{0} ...test_a_convert_of_a_changed_but_valid_object_is_not_silently_mixed [2.297s] ... FAILED
AssertionError: reported success on an output that is not the first object:
    rc=0 connections=2 requests=28
Ran: 2 tests -- Passed: 0, Failed: 2
```

This branch's binary, one connection in each case and output identical to the
first object's conversion:

```
selection contains 2 tests
{1} ...test_a_convert_never_mixes_two_versions_of_one_object [1.442s] ... ok
{0} ...test_a_convert_of_a_changed_but_valid_object_is_not_silently_mixed [2.085s] ... ok
Ran: 2 tests -- Passed: 2, Failed: 0
```

Both runs were classified with `tools/ci/check-stestr-run.sh` ("2 of 2 tests
executed, 0 skipped, against 2 discovered; no worker lost" each time); the five
sibling classes that use the fixture pass unchanged (90 tests with these two,
also classified clean against a discovered count of 90).

### What the one open changed, measured directly

The reuse landed, and the managing session measured it as an A and B rather
than as a decomposition: the same driver, the same server and the same five
repeats against a binary built before the change and one built after, in one
sitting so that host load is shared. `cirros-qcow2` convert over TLS goes from
two connections, two handshakes and 28 requests to one, one and 26, and the
two repeated byte ranges are gone. Wall time goes from a median 0.959 s to
0.838 s with no injected latency, and from 1.686 s to 1.540 s at 25 ms: a
saving of 0.121 s and 0.146 s, which is 12.6 and 8.7 per cent of the run.

That confirms the fixed cost step 11a derived by subtraction, 0.113 s, rather
than correcting it, and it leaves the gate verdict where it was. Two separate
runs of the same measurement minutes apart differ by more than the saving
does, which is why the A and B had to share a sitting: an earlier comparison
across sittings appeared to show a 0.386 s saving and was host noise.

## Future work

* **The two opens' measurements are never compared.** Removing the second
  open settles it here, but the same shape -- two independent pins of one
  remote object with no cross-check -- is available to anything that opens
  a URL twice in future. Nothing enforces one pin per operation; this
  phase removes the only place that broke it.
* **`compare` opens once per input and pins each independently.** That is
  correct, because they are two objects. Worth stating because the
  single-pin property is per input, not per operation, and a future
  reader of step 11c's test could reasonably infer the stronger claim.

## Back brief

Before any step runs, back brief the operator on the understanding of
this plan. Three points need an answer first, because each is cheap to
settle now and expensive to redo later:

1. **The measurement gate (decision 4).** Step 11a measures, and the
   figures decide whether step 11b is worth its risk. The threshold
   written here is about ten per cent of a representative `convert` on an
   injected-latency run, which is a judgement rather than a derived
   number. The operator should either accept it or replace it before 11a
   runs, because a threshold agreed after the measurement is not a
   threshold.
2. **Whether the two-pin defect gets an issue (decision 6).** The plan
   fixes it by removing the second open and records it rather than filing
   it, on the grounds that filing a bug against code the next pull request
   deletes is noise. That reasoning fails if the phase is deferred or if
   the gate in point 1 kills step 11b, at which point the defect is real,
   unfixed and untracked. The operator's call: file it now and let the
   phase close it, or accept that deferring the phase means filing it
   then.
3. **Whether the correctness half alone would justify the phase.** If
   11a's figures show the saving is negligible, this plan's position is
   that the phase still runs for decision 6's defect, reduced to steps
   11b and 11c. The alternative reading is that a correctness fix should
   not arrive inside an optimisation phase at all, and should instead be
   its own change with its own argument. Both are defensible and the
   choice shapes what lands.

Step 11a then runs alone; 11c may be written alongside 11b and must see
its `develop` failure before 11b lands; 11d runs last, because it reports
11a's figures and 11b's outcome.
