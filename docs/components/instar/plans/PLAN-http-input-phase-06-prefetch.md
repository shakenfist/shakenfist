# HTTP input phase 6: the cache and readahead

## Status: In progress

## Planning effort

**High.** The master plan's "In this project" note puts security
boundary changes and protocol changes at high effort, and this phase
decides a concurrency model against a sandbox two earlier phases
deliberately narrowed. The decision it turns on -- whether readahead
is allowed to be concurrent -- is not recoverable cheaply once code
is written against it, because the alternative costs new syscalls on
an allowlist whose whole value is that it was measured rather than
guessed.

The implementation, by contrast, is mostly ordinary: a decorator over
a two-method trait. The effort is in the decisions and in the
measurement, not in the code.

## Scope

**In scope.**

* A block cache inside `instar-fetch`, as a `Source` decorator over
  the HTTP source.
* Readahead: fetching more over HTTP than the protocol block being
  answered, on detected-sequential access.
* Coalescing of sub-block and repeated reads, which the cache gives
  for free.
* The measurement that says what the fetch granularity should be, on
  both a sequential and a fragmented access pattern.
* Correcting, at source, the master plan claims the survey found
  false -- including one in a `wire.rs` doc comment.

**Out of scope, each for a stated reason.**

* **Any protocol or client change.** Decision 1 makes readahead
  fetcher-internal, so `VERSION` stays 2 and no privileged code
  changes. This is a scope boundary, not an accident: see decision 1.
* **Widening either syscall policy, or raising `RLIMIT_NPROC`.**
  Decision 1 again.
* **The guest's yield-free busy poll.** Decision 10, with an issue
  filed rather than a Future work line.
* **Turning any further operation on for URLs.** Phase 7's, and
  decision 9 explains why this phase does not need it in order to
  measure.
* **A user-facing cache control.** Decision 8.
* **Caching across invocations**, which stays in Future work.

## What the survey found

A sub-agent verified the master plan's phase 6 section and the
claims elsewhere in the plan that bear on it, against `develop` at
`65e614df`. Paths below are relative to the repository root;
`F` is `src/fetch/src/`, `P` is `src/crates/fetch-protocol/src/`,
`M` is `docs/plans/PLAN-http-input.md`.

It did not find nothing. Seven findings reshaped the phase, and
three of them changed what the phase is for.

**(a) Nothing of this phase exists yet, and the seam for it is
good.** A grep for `cache`, `coalesc`, `readahead` and `prefetch`
over `F`, `P` and `V/fetch` finds nothing but a prose comment about
the kernel page cache at `src/vmm/src/backing.rs:3`. The serve loop
(`F/main.rs:427-459`) is one datagram in, one datagram out;
`read_source` (`F/main.rs:616-655`) drives `source.read_at` through
`&mut dyn Source`; and `HttpSource::read_at` (`F/remote.rs:562-587`)
makes exactly one conditional ranged GET per call. The `Source`
trait (`F/source.rs:34-52`) is three methods -- `capacity`,
`identity`, `read_at` -- so a cache is a decorator over it and
touches neither the serve loop nor the reply path. No earlier phase
shipped any part of this phase's scope.

**(b) "Several requests outstanding" is not reachable, and the
reason is three independent walls.** This is the finding that
decides the phase.

* *No thread.* `RLIMIT_NPROC` 0 is set in `pre_exec`
  (`src/vmm/src/fetch/spawn.rs:352`) and neither `clone`, `clone3`,
  `fork` nor `vfork` is on either syscall policy.
* *No multiplexing.* Neither policy allows `epoll_*`, `poll`,
  `ppoll`, `select`, `pselect6` or `fcntl`. The HTTP policy
  (`F/confine.rs:384-471`) is fifteen measured calls --
  `recvfrom`, `sendto`, `recvmsg`, `setsockopt`, `write`, `close`,
  `exit_group`, `brk`, `mmap`, `munmap`, `getrandom`,
  `rt_sigprocmask`, `clock_nanosleep`, `gettid`, `futex` -- plus a
  ten-call margin. So even single-threaded non-blocking I/O is not
  available without widening it.
* *No second connection.* The fetcher never opens a socket: it
  adopts a descriptor the privileged side connects and hands over
  (`F/remote/link.rs:112-118`, `Adopter::connect`, which returns
  `NotConnected` rather than dialling). `MAX_PASSED_FDS` is 1
  (`P/socket.rs:57`) and `RLIMIT_NOFILE` is 8
  (`src/vmm/src/fetch/confine.rs:75`).

**(c) The VMM client forbids two requests in flight, and the wire
does not.** The request id is in the header (`P/wire.rs:838`) and
the client allocates ids monotonically, but `read_block`
(`P/client.rs:398-480`) sets `self.failed = true` before the send,
sends exactly one request, then blocks; a reply whose id differs is
`InvalidData`, "fetch reply is for request {} but request {id} is
the one in flight" (`P/client.rs:455-461`, read directly and
confirmed). `fetch` splits a long read into blocks served strictly
sequentially (`P/client.rs:369-380`). So phase 2's claim that
"phase 6 needs no protocol change" and "changes only how many are
in flight" (`PLAN-http-input-phase-02-protocol.md:72-75` and
decision 11 at `:318-323`) is true only on the reading where
readahead stays inside the fetcher. On the other reading it is a
client change, a failure-model change, and a protocol change.

**(d) The master plan conflated three different sizes.** This is
the second finding that changed the phase, and the correction is
not only in the plan.

* The guest's virtio request size: 64 KiB, from `--sector-size`,
  whose default is 65536 for `info` (`src/vmm/src/main.rs:7575`) as
  for `convert`.
* The protocol block size: `DEFAULT_BLOCK_SIZE` 65536
  (`P/wire.rs:114`), with `MAX_BLOCK_SIZE` 262144 (`:122`) as the
  ceiling the wire format and socket buffers are built to reach.
  `negotiate_block_size` caps the settled value at the *default*
  rather than the maximum (`P/wire.rs:571`, read directly).
* The HTTP fetch granularity, which does not exist: today it is
  exactly the protocol block, one ranged GET per read.

Only the third is this phase's business, and `negotiate_block_size`'s
own doc comment says so in its first half and then gets its last
sentence wrong (`P/wire.rs:558-566`):

> A block above 64 KiB buys nothing while the guest's own request is
> at most that size [...] Reading ahead is a matter of having several
> requests in flight rather than of making one request bigger.

The first clause is right and this phase keeps it: the protocol block
stays 64 KiB. The last sentence was written in phase 2, before phase
4 set `RLIMIT_NPROC` 0 and phase 5 declined a second connection, and
finding (b) is what makes it false. With one connection, no thread
and no `poll`, reading ahead is *precisely* a matter of making one
request bigger -- an HTTP request, below the protocol, not a
protocol request. The doc comment is corrected as part of this
phase, because it is the sentence an implementer would read first.

**(e) `#860` cannot do what the master plan says it does.** The plan
states twice that phase 6 "must coalesce around" issue #860, "the
512-byte-per-request `create` path", and that "it makes the remote
case pathological" (`M:91-93`, `M:1340-1342`, `M:1603-1605`). #860 is
open, and it is `create` writing its *output* one 512-byte sector per
virtio request. `create` accepts no URL -- `run_info` holds the only
`InputSource::Path` gate in the tree (`src/vmm/src/main.rs:14637`) --
and outputs are out of scope by open question 9. So #860 cannot
produce a sub-block read of a remote input, and it is not a driver
for this phase. Sub-block reads of an input are reachable only
through an explicit `--sector-size 512`, which no default path uses.
Coalescing is still worth having, and the cache gives it for free;
it is just not the reason.

**(f) A reconnect hazard that the synchronous design avoids and a
concurrent one would create.** `replace_connection`
(`F/remote.rs:479-513`) sends a `ReconnectRequest` and then blocks on
`recv_with_fds` expecting the next datagram to be the
`ReconnectReply`; the client answers reconnect requests only from
inside `recv_reply` (`P/client.rs:503`). If the fetcher ever does
work while no read is outstanding, its reconnect request arrives
while the client is not listening, and if the client has since sent a
`ReadRequest` the fetcher decodes that as a `ReconnectReply` and
fails. The survey flagged this as inference from the code rather than
something it ran, and it is recorded here as a *reason for* decision
1 and as an invariant any future concurrent readahead must settle
first.

**(g) The guest's wait is still a yield-free spin.**
`src/core/src/virtio.rs:303-337`, inside `do_request`, loops on
`read_volatile` of the used index and `core::hint::spin_loop()` with
no `hlt` and no MMIO exit. Phase 1 made it unbounded; the Future work
bullet addressed to "phase 3 or phase 6" (`M:1308-1320`) was not
taken by phase 3. Decision 10 declines it here and files it.

**Two further stale things, neither this phase's work.** Phase 10's
section lists `CHANGELOG.md` as a documentation target (`M:886-890`);
the file was removed in `17a6818b` and a `no-changelog` pre-commit
hook now forbids it. And the plan calls phase 4's policy an
"eleven-syscall allowlist" (`M:718-724`, `M:829`); eleven is the
measured list, and the installed filter carries twenty-one calls in
twenty-seven instructions. Both are corrected at source here, since
they are wrong in the file this phase is already editing.

Corrections made at source in this phase's first two commits are
listed in decision 11, so that a later step does not redo them.

## Decisions

**1. Readahead is synchronous, and lives below the protocol rather
than in it.** The fetcher fetches more over HTTP than the protocol
block it is answering, inside the call that answers it. No protocol
change, no client change, no privileged code change, `VERSION` stays
2, and neither syscall policy is widened.

This is the decision the phase turns on, and it is the one most
likely to be argued with, so the reasoning is given in full.

The master plan's own text points the other way. Open question 3 has
the fetcher "issuing overlapping HTTP requests without the VMM
knowing" (`M:297-309`); open question 4 speaks of a
"thread-per-outstanding-request fetcher" (`M:314-318`); and the phase
6 section asks for "several requests outstanding". Finding (b) is
that none of this is reachable: no thread, no multiplexing syscall,
and no way to obtain a second connection. The master plan's own
Future work already half-knew this and framed the choice as "either
argues for raising `RLIMIT_NPROC` and allowing `clone` [...] or
concurrency inside the fetcher becomes non-blocking I/O over a single
thread" (`M:1410-1430`). The survey's contribution is that the second
branch is also closed: there is no `poll`, no `epoll`, no `select`
and no `fcntl`, so the non-blocking route widens the allowlist too,
just by less.

So the real choice is: widen the sandbox for a performance feature,
or get the performance another way. Three things decide it for the
second.

*The sandbox is the feature.* Phases 4 and 5 spent their effort
making the fetcher unable to do anything but return bytes, and the
argument that makes the whole partition cheap -- in the master plan's
own words, that a compromised fetcher "degrades to *the attacker
controls the image*" -- rests on it. `clone` and a raised
`RLIMIT_NPROC` are not a small concession: they are what a
compromised fetcher needs to become something other than a
single-threaded request answerer. Spending that on throughput, in
the phase *after* the one that argued the provider choice down to
which libc symbols its native code references, would be incoherent.

*The concurrency would have nothing to overlap with.* The guest's
queue depth is one and `BackingStore::read_at` is synchronous
(`M:1303-1307`), and finding (c) is that the client refuses a second
request in flight anyway. So a concurrent fetcher could only
speculate ahead of a client that is blocked waiting for it. That is
readahead -- which is exactly what decision 4 does synchronously, at
the point of the miss, for free.

*Concurrency would create finding (f)'s hazard.* A fetcher that acts
while no read is outstanding can send a `ReconnectRequest` into a
client that is not listening. The synchronous design makes that
structurally impossible rather than defended against, which is the
same shape of argument phase 5 used for DNS rebinding.

What this costs, stated plainly: one HTTP round trip's latency is
still paid at every cache miss, and nothing overlaps it with the
transfer of the next window. Decision 4 is what makes that
acceptable, by making misses rare rather than fast. If a later
measurement shows the remaining bubble dominating, the way to spend
it is through the protocol -- which Future work already records as
"a readahead that wants several requests in flight has to reach that
through the protocol rather than through a second connection"
(`M:1431-1442`) -- and not by giving the fetcher a thread.

**2. The three sizes are named, and only the third moves.** The
protocol block size stays `DEFAULT_BLOCK_SIZE` 65536 and
`negotiate_block_size` keeps capping there. The guest's request size
is not this phase's. The HTTP fetch granularity is introduced, and is
a fetcher-internal quantity with no wire representation. Finding (d)
is corrected at source, including the last sentence of
`P/wire.rs:558-566`.

A consequence worth stating because it saves a reader the arithmetic:
raising `DEFAULT_BLOCK_SIZE` is **not** this phase's lever and the
Future work bullet that frames it as "a change to one constant"
(`M:1486-1495`) is answering the wrong question. It is true that it
is one constant; it is also true that it would buy nothing, because
the guest asks in 64 KiB units and a larger protocol block only
changes how a larger read is divided. Phase 2's `ENOBUFS` finding --
a 416 KiB datagram needs an order-7 allocation and failed once on a
fragmented host (`PLAN-http-input-phase-02-protocol.md:648-655`) --
is a further reason not to, and is carried into open question 2 by
decision 11 because it was recorded nowhere a reader of that
question would find it.

**3. The cache is a `Source` decorator.** A `CachingSource<S: Source>`
in a new `F/cache.rs`, wrapping the `HttpSource` and installed only
for `Backend::Remote`. `capacity` and `identity` delegate; `read_at`
serves from the cache and fetches on a miss. Nothing in
`read_source`, `answer` or the serve loop changes, and the file
backend is untouched.

The reason to prefer this over threading a cache through `HttpSource`
is testability: `CachingSource` is generic over `Source`, so its
whole behaviour -- hit, miss, eviction, window growth, the ragged
tail -- is unit-testable over a fake `Source` that counts reads and
serves a known pattern, with no network, no TLS and no sandbox. The
cache's correctness and its performance then get tested by different
means, which is what lets the definition of done be falsifiable
about both.

**4. The cache unit is one protocol block; the fetch window grows
only on detected-sequential access.** Cached blocks are 64 KiB and
aligned to 64 KiB, matching the protocol block exactly so there is no
partial-block bookkeeping. On a miss the fetcher issues one ranged
GET for a *window* of consecutive blocks: one block when the access
pattern is unknown or scattered, doubling on each miss that continues
the previous window, capped, and resetting to one block on any
discontinuity.

This is the classic kernel readahead shape, and the reason it is not
over-engineering is that a fixed window cannot serve both of this
feature's own measured access patterns. The master plan recorded two
(`M:76-93`): an 8 MiB qcow2 read as 131 ascending 64 KiB reads, and
the same image with ten clusters written out of order read as 13
scattered ones. A fixed 1 MiB window turns the first into about 8
round trips and the second into fetching most of an 8 MiB file to
serve 832 KiB. A fixed 64 KiB window leaves the first at 131. Only a
window that grows on sequential access and collapses on a
discontinuity gets both, and the second pattern is not a corner case:
"never transferring what is not read" is one of the two things the
master plan says this feature exists for.

**5. Over-fetch is a correctness criterion, not a tuning parameter.**
Because of that justification, the definition of done requires that
the fragmented trace transfer **no more bytes** than today's
un-cached fetcher does, and the measurement reports bytes as well as
request counts on every trace. A readahead that quietly turned a
900 KiB transfer into an 8 MiB one would be a regression against the
feature's stated purpose while looking like a win on every round-trip
graph.

**6. Starting constants, to be confirmed or revised by
measurement.** Cache unit 64 KiB (fixed by decision 4, not a
tunable); window cap 16 blocks, i.e. 1 MiB; cache bound 32 MiB. The
mechanism is decided here and the numbers are an output of steps 6e
and 6g. They are stated so that the implementing steps have
something to build, and so that the measurement has a hypothesis to
refute rather than a blank to fill.

**7. The cache does not weaken validator pinning, and must be shown
not to.** Every HTTP fetch is already conditional on the validator
pinned at open (`If-Range`), so a cached block was fetched under the
same pin as a fresh one, and a validator change fails the read and
ends the client. That makes the cache safe by construction rather
than by care -- but "by construction" is a claim, so a test asserts
that no cached block is served after a `SourceChanged`, using the
existing `change-etag` behaviour of the range server.

**8. No user-facing cache control.** The cache bound and the window
cap are constants in the fetcher: not flags, not environment
variables, not security-config keys. Phase 5 declined flags because
`info`'s flag surface is snapshot-tested for `qemu-img` parity, and
the two environment variables it did add are already questioned in
Future work (`M:1444-1470`); a third control nobody has asked for
would join that queue. The fetcher's own command line is not
user-facing, so a `--cache-size` argument costs nothing in parity
terms and stays available -- Future work records it. A constant is
one line to change.

**9. The measurement replays a recorded trace through the real
fetcher, rather than waiting for an operation that reads whole
images.** `info` is the only operation that accepts a URL, and it
reads a handful of blocks; the only existing assertion about its
request count is `len(server.conditions) > 1`
(`tests/test_info_http.py:425-456`). `convert` cannot take a URL
until phase 7, and `check` and `compare` are blocked behind their
`std::process::exit` calls (`M:1540-1546`).

Three ways out, and the third is taken. Reordering so phase 7 lands
first would make phase 6's own section wrong about its place in the
sequence and delays the cache behind a phase that edits seventeen
call sites. Carrying a whole-image reader into this phase trespasses
on phase 7 and on `bench`. Instead, a test-only harness drives the
real `instar-fetch` process over the protocol against the existing
`tests/helpers/range_server.py`, replaying the two access traces the
master plan already recorded (`M:76-93`) plus a synthetic long
sequential read, and reads `server.requests` and `server.conditions`
to count HTTP requests and sum the bytes each range asked for.

This is better than measuring through an operation, not merely
cheaper: it isolates the cache from guest and VM noise, it makes both
access patterns deterministic and replayable, and it is the only
option that can measure the fragmented pattern at all, since no
operation reads one on demand. The harness is also what phase 9
inherits for its fault injection.

**10. The guest's busy poll is out of scope, and gets an issue rather
than another Future work line.** Finding (g): the wait is still a
yield-free spin, so a multi-second cache miss burns a vCPU core for
its duration, and with a network source that is most of the transfer.

It is declined here for the reason phase 1 landed alone: it changes
how every guest I/O waits, for every operation including the local
ones, and the failure mode of getting it wrong is a guest that sleeps
and is never woken -- which is #932, the worst shape of bug this
codebase has had. It is also not a cache-and-prefetch concern; it is
a guest-wait concern that this phase's work makes more visible
without making it more tractable. Decision 4 reduces its cost
incidentally, by turning many short misses into few long ones, but
does not change that one core is pegged for the transfer.

What the phase does instead is file it, so that it stops living only in a
Future work bullet addressed to a phase that has now declined it. That
issue is #1070, and it carries finding (g)'s quote, the two mechanisms the
Future work bullet names (an `hlt` woken by the completion interrupt, or a
notification MMIO exit), and the queue-depth entry it pairs with.

**12. A timed-out window narrows to the block that was asked for.**
Added 2026-12-09, after the sweep measured the cost and Michael chose to
fix it rather than record it. A window makes one HTTP attempt carry up to
sixteen times the bytes, and the attempt bound is 15 seconds start to last
byte, so the throughput a server must sustain to be read at all rises from
about 4.3 KiB/s to about 68 KiB/s. The retry asks for the same window, so a
server in that band fails rather than slows: the readahead would make instar
unable to read sources it reads today.

Three things make that unacceptable rather than merely unfortunate. It is a
*correctness* regression bought with a performance gain, which is the trade
decision 1 refused when it declined to widen the sandbox for concurrency and
decision 5 refused when it made over-fetch a criterion rather than a
parameter; accepting it here would be inconsistent with both. Decision 8
leaves the user no way out, since the window is a constant and not a flag, so
the only remedy available to someone who hits it is to stop using the
feature. And the case is ordinary rather than exotic: the sweep's argument
that such a source would need an hour for 256 MiB holds for large images, but
a 10 MiB image at 30 KiB/s succeeds today in about six minutes, and that read
is exactly what would begin to fail.

So a fetch of more than one block that times out is retried once as the
single block the read asked for. A slow server then degrades to the behaviour
it has today instead of failing, and a server that is genuinely stalled still
fails, one attempt later, because one block at 4.3 KiB/s is the same test it
faces now. The narrowing belongs in the decorator rather than the attempt
loop, because `CachingSource` is the only layer that knows a fetch was a
window rather than a block.

Two residuals remain, both reachable only by a read that was already failing:
a narrowed retry starts a fresh 45-second operation budget, so the worst case
is 30 + 45 = 75 seconds against the protocol client's 60-second reply timeout,
and one read that narrows can ask for up to eight replacement connections
against a limit of four. Both want a deadline carried through the `Source`
seam rather than a per-call one; that is issue #1072.

**11. The corrections this phase makes at source.** The first two rows
are the phase 5 close-out, which is this planning run's own first
commit because a phase cannot record its own merge commit. The rest are
step 6a's. Listed so that a later step does not redo them, and so a reviewer can check the set
is complete:

| Where | What is wrong | Correction |
|---|---|---|
| `M` phase 5 table row | `In progress`, empty `Merged` | `Complete`, `ebad6a89` (the close-out commit) |
| `docs/plans/index.md` row | phase 5 has no tick, no merge sentence | tick and sentence (the close-out commit) |
| `M:91-93`, `M:1340-1342`, `M:1603-1605` | #860 makes the remote case pathological and phase 6 must coalesce around it | #860 is a `create` output path and cannot reach a remote input; finding (e) |
| `M:297-309` (open question 3) | "issuing overlapping HTTP requests" | not buildable: one connection, no thread, no `poll`; records decision 1 |
| `M:314-318` (open question 4) | "thread-per-outstanding-request fetcher" | false in the tree |
| `M:864-867` (phase 6 section) | "several requests outstanding" | fetcher-internal readahead; decision 1 |
| `M:292-296` (open question 2) | no mention of the `ENOBUFS` ceiling | carry phase 2's finding 26 into the question |
| `M:1486-1495` (Future work) | frames the lever as raising `DEFAULT_BLOCK_SIZE` | decision 2: one constant, but it buys nothing |
| `M:1308-1320` (Future work) | addressed to "phase 3 or phase 6" | phase 3 did not take it; phase 6 declines it, issue filed |
| `M:718-724`, `M:829` | "eleven-syscall allowlist" | eleven measured, twenty-one installed |
| `M:886-890` (phase 10) | `CHANGELOG.md` as a doc target | removed in `17a6818b`; `no-changelog` hook forbids it |
| `P/wire.rs:558-566` | "reading ahead is a matter of having several requests in flight" | decision 2; the clause before it stays |
| `PLAN-http-input-phase-02-protocol.md:72-75`, `:318-323` | "phase 6 needs no protocol change" / "changes only how many are in flight" | true only for fetcher-internal readahead; finding (c) |

The last row is an edit to a completed phase's plan. It gets a
one-line note rather than a rewrite, because a finished phase plan is
a record of what was decided and not a document to keep current; the
note says which later phase found the limit.

Two gaps the completion check found, which phase 5 recorded only in
its own execution notes, are added to the master plan's Future work
in the same commit: the unreadable trust-anchor error, which phase 5
says is "recorded there" for phase 8 and is not; and that
`ureq = "=3.5.2"` pins ureq but neither rustls nor `ring`, so with no
tracked `Cargo.lock` the TLS stack floats between builds.

## Steps

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 6a | medium | sonnet | none | Make every correction in decision 11's table except the first two rows, which the close-out commit already made, at the exact locations given. These are prose edits to `docs/plans/PLAN-http-input.md`, one doc comment in `src/crates/fetch-protocol/src/wire.rs:558-566`, and a one-line note in `docs/plans/PLAN-http-input-phase-02-protocol.md`. For `wire.rs`, keep the first clause ("A block above 64 KiB buys nothing while the guest's own request is at most that size") and replace only the sentence beginning "Reading ahead is a matter of" -- the new text says readahead happens below the protocol, inside the fetcher, by fetching more over HTTP than the protocol block being answered, and that one connection, no thread and no multiplexing syscall is why. Do not change any `pub const`, any `#[repr(C)]` struct, or `negotiate_block_size`'s behaviour. Also add the two Future work bullets named at the end of decision 11. Then add the master plan's phase 6 section the three paragraphs the survey's findings (b), (d) and (e) require, in the style of the "Planned 2026-12-05" paragraphs the phase 5 section carries. Commit subject: "Correct what phase 6's survey found." |
| 6b | high | opus | none | Build the trace-replay measurement harness of decision 9 and record the baseline against today's un-cached fetcher. A Python test-only harness that starts the real `instar-fetch` over the protocol against `tests/helpers/range_server.py` and replays a list of `(offset, length)` reads. Read `src/fetch/tests/end_to_end.rs` and `remote_source.rs` for how the real process is driven, and `tests/test_info_http.py` for `INSTAR_FETCH_ALLOW_LOOPBACK`, `INSTAR_FETCH_TRUST_ANCHOR` and `_serve_and_run`. Three traces: the 131 ascending 64 KiB reads and the 13-read fragmented pattern from `docs/plans/PLAN-http-input.md:76-93`, and a synthetic 256 MiB sequential read. Report, per trace, the HTTP request count (`server.requests`) and the bytes the ranges asked for (summed from `server.conditions`). The harness is the deliverable and the numbers are its output; put the numbers in this plan under a `## Measurements` heading. **Gate: stop here and report the baseline before step 6c.** Built in Rust in the fetcher's crate rather than Python driving the process, and in the phase worktree rather than an isolated one; both departures are argued in the Measurements section. Commit subject: "Measure what a remote read costs today." |
| 6c | high | opus | none | Measure a real access trace, because the baseline showed none of the three recorded traces re-reads a block, so nothing available can show what the block cache is worth on its own. Use the method the master plan used for its original two: strace the built `src/target/release/instar` reading a local qcow2 and record the actual read offsets on the input descriptor. `make instar` is already built in this worktree and /dev/kvm is available. Capture at least `instar info` and `instar convert -O raw` over a qcow2 with enough L2 metadata to matter -- a sparse image with scattered allocated clusters, so the L2 tables are revisited -- and report, per capture, the read count, the distinct 64 KiB blocks touched, and how many reads hit a block already read. Add the trace to the harness as a fourth row with its offsets recorded exactly, the way the fragmented trace is, so it is a replay and not a reconstruction. **If it turns out real traces do not re-read either, that is the finding and it must be reported as such** -- do not manufacture a re-reading trace to justify the cache. Record the numbers under `## Measurements`. Commit subject: "Measure how a real read revisits a block." |
| 6d | high | opus | none | Add `CachingSource<S: Source>` in a new `src/fetch/src/cache.rs` per decisions 3, 4, 6 and 7, with a **one-block fetch window only** -- no growth yet. 64 KiB aligned cache units, bounded LRU at 32 MiB, `capacity` and `identity` delegating. Install it only for `Backend::Remote` where the HTTP source is built; the file backend must be untouched. Clamp every fetch to `capacity()`: a block at a ragged tail caches only the bytes that exist, and `read_source` (`src/fetch/src/main.rs:616-655`) already handles the overhang, so the decorator must not invent bytes. Unit-test the whole behaviour over a fake `Source` that counts `read_at` calls: hit, miss, repeated read, sub-block read, eviction under the bound, and the ragged tail. Add the decision 7 test that no cached block is served after a `SourceChanged`, using the range server's `change-etag` behaviour. Keep each file under the 1500-line `source-size-ratchet` threshold. Commit subject: "Cache a remote source's blocks in the fetcher." |
| 6e | medium | sonnet | none | Re-run step 6b's harness against 6d and record the numbers beside the baseline in the `## Measurements` section. The expected shape: request count roughly unchanged on the sequential traces, bytes transferred unchanged everywhere, and a fall in request count only where the trace re-reads a block. State plainly whether the re-read win alone is worth having, which is a real question -- qcow2 L2 table re-reads are the case it is for. Commit subject: "Measure the block cache." |
| 6f | high | opus | none | Add the growing fetch window of decision 4 to `CachingSource`: one block on a cold or scattered miss, doubling on each miss that continues the previous window, capped at the constant from decision 6, resetting to one block on any discontinuity. Unit-test the growth and, more importantly, the reset: a fragmented access pattern must never grow the window, which is decision 5's criterion and the easiest thing here to get subtly wrong. Test the cap holds and that a window is clamped to `capacity()`. Commit subject: "Read ahead when a remote source is read in order." |
| 6g | medium | sonnet | none | Re-run the harness against 6f, record the numbers, and pick the window cap and cache bound from what it shows rather than keeping decision 6's starting values by default. The two criteria that decide it are in decision 5: request count must fall materially on the sequential traces, and bytes transferred on the fragmented trace must not rise at all. If a cap other than 16 blocks is chosen, say why from the numbers. Commit subject: "Settle the readahead window from measurement." |
| 6h | high | opus | none | Remove the slow-server regression the window introduced, which Michael chose to fix rather than document. One attempt is bounded at 15 seconds start to last byte, so a window carrying sixteen times the bytes raises the throughput a server must sustain from about 4.3 KiB/s to about 68 KiB/s -- and because a retry asks for the same window, a server that works today at 30 KiB/s fails rather than slows. Fix it in the decorator, not in the attempt loop: `CachingSource` is the only layer that knows a fetch was a window rather than the block a read asked for, so a fetch that times out retries once as that single block. Check first whether a timed-out attempt is distinguishable from other failures at the `Source` boundary; if it is not, say so rather than narrowing on every failure, which would mask real errors. A server that never answers at all must still fail, one attempt later, so the stall detection is not weakened. The narrowing stays inside the call answering a read, as the ordering invariant in `cache.rs`'s header requires. Test that a server too slow for a windowed attempt still completes the read, that a dead server still fails, and that narrowing re-fetches nothing already held. Commit subject: "Narrow a timed-out window to the block asked for." |
| 6i | high | opus | none | Prove the phase widened nothing. Measure the syscalls a long replay actually makes, by the method phase 5 used for entry (vii) of `docs/plans/PLAN-http-input-phase-05-http.md`, and confirm no call appears outside the two policies in `src/fetch/src/confine.rs` -- the allocation pattern of a growing and evicting cache is the risk, and `madvise`, `mremap` and `mprotect` are on the margin rather than the measured list. Confirm `FILTER_CAPACITY` is still 48 and neither measured list grew. Also measure the fetcher's RSS across a replay long enough to evict many times, by reading `/proc/<pid>/status` from the parent -- which works because phase 4 declined `PR_SET_DUMPABLE` 0 for exactly this -- and confirm it stays within the cache bound plus a margin you state. Record all of it under `## Measurements`. Commit subject: "Confirm the cache widens no boundary." |
| 6j | medium | sonnet | none | Document the cache. The fetcher's behaviour belongs in `docs/crates/fetch-protocol.md`, which phase 5 already rewrote; the three sizes of decision 2 want naming there explicitly, because that document is where an implementer looks. Add to `docs/info.md`'s remote-input section only what is user-visible, which on decision 8 is nothing but performance -- so a sentence on what is fetched and why a sparse source still transfers little, not a knob. `docs/remote-input.md` is phase 10's and is not created here. No `CHANGELOG.md`: it does not exist and a hook forbids it. Check `docs-line-references` passes, since it validates line references in docs. Commit subject: "Document the remote block cache." |
| 6k | medium | sonnet | none | File the issues and record the phase. One issue for decision 10's guest busy poll, carrying the quote from `src/core/src/virtio.rs:303-337`, both mechanisms the master plan's Future work bullet names, and its pairing with the queue-depth entry; reference it from that bullet so the bullet points at the issue instead of at a phase that declined it. Then write this plan's `## Execution notes`, in the style of phase 5's: departures from the plan, and what later phases need. Phase 7 in particular inherits decision 9's harness and the fact that it is the phase that makes the cache measurable through a real operation. Commit subject: "Record phase 6's findings." |
| 6l | high | opus | none | Mutation-check the tests this phase added, using the `mutation-check` skill. The mutations that matter are the ones decision 5 turns on: break the window reset so a fragmented pattern grows the window, break the `capacity()` clamp so a tail fetch overruns, break the eviction bound, break the `SourceChanged` interlock, and break the cache-hit path so every read refetches. Each must fail a named test, and the right one. Record the results under `## Measurements`, beside the numbers they are evidence about. Commit subject: "Prove phase 6's tests bite." |

## Measurements

### Baseline: the un-cached fetcher

Measured 2026-12-09 at `db86bf29`, before any cache existed.

| Trace | Reads | HTTP requests | Bytes the ranges asked for | Distinct 64 KiB blocks | Floor, in bytes |
|---|---|---|---|---|---|
| Ascending, 131 x 64 KiB (shape reconstructed) | 131 | 131 | 8,585,216 (8.19 MiB) | 131 | 8,585,216 |
| Fragmented, 13 x 64 KiB (offsets as recorded) | 13 | 13 | 851,968 (832 KiB) | 13 | 851,968 |
| Long sequential, 4096 x 64 KiB over 256 MiB (synthetic) | 4096 | 4096 | 268,435,456 (256 MiB) | 4096 | 268,435,456 |

One request per read on every trace, with each request's range exactly the
read's: the fetcher asks for what it was asked for and nothing besides. So
the bytes asked for already equal the floor everywhere, and on these three
traces a cache can only reduce the *request* count -- there is no over-fetch
to remove, and decision 5's criterion for the fragmented trace is that
851,968 stays 851,968. None of the three re-reads a block, so none of them
can be improved by the block cache alone; that is a property of the traces
and is what step 6e has to answer honestly.

Two costs sit beside the table rather than in it. Opening a source costs one
further request, a one-byte `bytes=0-0` probe that learns the total, on every
trace. And every trace ran over the single connection the fetcher was handed,
asking for no replacement, so no request in the counts above is a retry.

### What produced the numbers, and how far they can be trusted

The instrument is a test-only Rust harness, `src/fetch/src/remote/replay.rs`,
which replays a list of `(offset, length)` reads through a real `HttpSource`
against a `TcpListener` on the loopback address that serves any byte range of
a generated image and records every range it was asked for. It opens the
source the way the fetcher does, under `Limits::PRODUCTION`, and plays the
privileged side over a real `SOCK_SEQPACKET` pair. Nothing in it reaches a
network.

Its server answers only the bytes that exist, as a real one does: a range
that reaches past the end comes back short and one entirely past it is
refused with a `416`, while the range the client asked for is what gets
recorded. That matters for the steps that add a fetch window, because it is
what makes a fetch that overran the capacity visible instead of being handed
bytes that are not there -- and since nothing the fetcher does today asks
past the end, that behaviour of the harness has a test of its own rather than
riding on the measurement.

It is Rust in the fetcher's own crate rather than the Python harness step
6b's row asked for, and that was decided before the step ran. It measures at
the `Source` layer rather than around the process because the two quantities
being measured are decided entirely by `HttpSource::read_at`: the protocol
above it carries
whole blocks and the serving loop carries whole datagrams, so neither can add
a request or widen a range. Measuring there also avoids reimplementing the
wire protocol in a second language inside the instrument the phase intends to
trust. The tie to the shipping path is a separate test,
`a_remote_read_costs_one_ranged_request_per_block_not_yet_held` in
`src/fetch/tests/remote_source.rs`, which drives the real binary through the
real protocol client and counts the server's requests: today it records one
ranged request per protocol block, including for a block already fetched,
which is the assertion the cache has to move.

**The ascending trace is a reconstruction, not a replay.** What was recorded
of it was its count and shape -- 131 strictly ascending reads of 64 KiB --
and not its offsets. The offsets cannot be recovered from the count, because
131 distinct 64 KiB blocks do not fit in the 8 MiB image it was measured on,
which holds 128: the original either re-read blocks or read beyond what the
recorded total describes, and nothing left says which. The harness therefore
reproduces the property the measurement is about, 131 ascending reads of
blocks none of which it has read before, over a source sized to hold them,
and no claim is made about individual offsets. Any number in the ascending
row is a number about that shape. The fragmented row, by contrast, is the
recorded offsets replayed exactly, backward jumps included, and the long
sequential row is synthetic and so is exactly what it says.

One consequence for later steps: because the reconstruction reads each block
once, it cannot show a re-read win even if the original trace had one. If a
re-read win matters to the case for the cache, it has to be measured on a
trace that is known to re-read -- qcow2 L2 table reads are the real case --
and not inferred from this row.

### Does a real read ever revisit a block?

The baseline above answers "not on any trace we had", which leaves the block
cache's own justification unmeasured: with no over-fetch to remove, a cache
can only save a request for a block that is read twice. So seven access
traces were captured from the shipping binary on 2026-12-09 at `2c555f73`, by
the method the master plan used for its original two -- `strace -f` over
`src/target/release/instar`, following the descriptor the guest's virtio reads
are served from.

The inputs are qcow2 images built with `qemu-img create` and written with
`qemu-io` in the scratch directory rather than taken from
`../instar-testdata`, which gives control over sparseness and cluster size
and avoids mistaking a git-LFS pointer file for an image. Each writes a
handful of clusters at offsets spread across the whole virtual size, in
shuffled order, so the allocated clusters are scattered and the L2 entries
are not in file order. Every capture ran under `timeout` and every trace was
reproduced twice byte for byte.

| Capture | Cluster size | Virtual size | File | Reads | Request sizes | Distinct 64 KiB blocks | Reads on a block already read |
|---|---|---|---|---|---|---|---|
| `info` | any of the below | any | any | 1 | 1 x 64 KiB | 1 | 0 |
| `convert -O raw` | 65536 (the default) | 64 MiB | 1.31 MiB | 19 | 19 x 64 KiB | 19 | 0 |
| `convert -O raw` | 65536, four L2 tables | 2 GiB | 1.50 MiB | 22 | 22 x 64 KiB | 22 | 0 |
| `convert -O raw` | 32768 | 64 MiB | 672 KiB | 19 | 18 x 64 KiB, 1 x 32 KiB | 11 | 8 |
| `convert -O raw` | 16384 | 64 MiB | 352 KiB | 19 | 17 x 64 KiB, 2 x 32 KiB | 6 | 13 |
| `convert -O raw` | 4096 | 64 MiB | 400 KiB | 93 | 89 x 64 KiB, 4 x 16 KiB | 7 | 86 |
| `convert -O raw` | 4096 | 512 MiB | 5.02 MiB | 1279 | 1275 x 64 KiB, 4 x 16 KiB | 81 | 1198 |

**Real traces do revisit blocks, and the cluster size alone decides whether
they do.** The mechanism is simpler than it first appears, and the simpler
version is the one the numbers support. A read is 64 KiB whatever the cluster
size, so an image with 4 KiB clusters holds sixteen clusters in every block a
read returns -- and the guest wants them one at a time, asking for the whole
block again for each cluster it looks up or reads. The amplification
therefore follows the two sizes and not the layout: a block is read about
64 KiB / cluster_size times, which the captures bear out at 1.0, 1.7, 3.2 and
15.8 reads per block for cluster sizes of 64, 32, 16 and 4 KiB. At the
default 64 KiB cluster size one cluster fills a read and nothing is fetched
twice.

It is worth being precise about this, because the obvious explanation is
wrong in a way that would mislead whoever tunes the cache next. The obvious
one is that a small cluster lets an L2 table share a block with the data
clusters around it, so the guest alternates between lookup and data and keeps
returning to that block. If that were the cause, only the blocks a metadata
table happens to share would repeat. In the 4 KiB captures *every* block
repeats, thirteen to sixteen times each, including blocks holding nothing but
data -- so the cause is the read size against the cluster size, and where the
L2 tables sit does not come into it.

The degree is worth stating because it is large. The 512 MiB image's
conversion asked for 83,623,936 bytes to read a 5,259,264-byte file: **15.9
times the file**, 1198 of its 1279 reads landing on a block already read,
nearly every block read sixteen times. Its 81 distinct blocks are 5.02 MiB,
well inside decision 6's 32 MiB bound, so a cache of that size turns 1279
HTTP requests into 81 and ends the amplification outright. The 400 KiB image
behaves the same way at smaller scale: 93 reads of 7 blocks, 5,898,240 bytes
asked for a 409,600-byte file.

**How hard this was to provoke, stated plainly.** Not hard, but it took a
geometry change rather than an access-pattern change. The first three
captures tried to provoke a revisit at the default cluster size -- scattering
allocated clusters across the file, and then forcing four L2 tables by taking
the virtual size past the 512 MiB one L2 table covers -- and both returned
zero, because `convert` needs each L2 table once and in order. What produces
a revisit is not fragmentation and not the number of L2 tables but a cluster
size below the 64 KiB read. 4096 is a supported `qemu-img create -o
cluster_size` value and not an exotic one, and the 32768 and 16384 captures
show the effect arriving smoothly rather than at one strange setting -- but
it is fair to say that an image written with qemu's defaults does not
revisit, and so that the cache earns its request-count win on images whose
cluster size is smaller than the protocol block rather than on all of them.

Two touches of block 0 are excluded from every row, and named here so the
exclusion is visible. Before the converting guest starts, `convert` reads the
first 64 bytes of the input on a descriptor of its own to detect the format,
and runs a short-lived detection guest that reads block 0 once. Those are
separate opens of the file, so for a URL input they would be separate fetcher
sessions and a per-source cache could not span them; counting them would
credit the cache with a saving it cannot make.

The fourth harness row is the 400 KiB 4 KiB-cluster capture, produced by
`instar convert -O raw scattered.qcow2 out.raw` over an image created with
`qemu-img create -f qcow2 -o cluster_size=4096 scattered.qcow2 64M` and
written by `qemu-io` at 64 scattered offsets in shuffled order. Its 93
offsets are recorded in `small_cluster_revisit_trace` exactly as
captured, so the row is a replay and not a reconstruction. It was chosen over the 1279-read capture
because the two show the same thing and the shorter one fits in the file; and
over the default-geometry captures because they show nothing, which the prose
above records instead. Its 400 KiB capacity is deliberately not a multiple of
64 KiB, so the four 16 KiB reads at offset 393,216 are the ragged tail, and
the row now exercises the clamp of definition-of-done item 9 as well as the
revisit.

| Trace | Reads | HTTP requests | Bytes the ranges asked for | Distinct 64 KiB blocks | Floor, in bytes | Reads on a block already read |
|---|---|---|---|---|---|---|
| Small-cluster revisit, 93 reads of a 400 KiB qcow2 (offsets as recorded) | 93 | 93 | 5,898,240 (5.63 MiB) | 7 | 409,600 | 86 |

The floor here is the file, not the block count times the block size: all
seven blocks are touched and the last holds 16 KiB, so `Measured::floor_bytes`
now clamps the last block to the capacity. The three baseline rows are
unaffected -- their sources are whole multiples of the block -- and the
arithmetic has its own test. The three also now assert that their revisit
count is zero, so the finding that the recorded traces cannot show a cache
win lives in the instrument rather than only in this section.

What this does **not** settle is step 6e's question. It says the cache can
collapse 93 requests to 7 on this trace and 1279 to 81 on its larger sibling,
and that it can do nothing at all on an image written with qemu's default
cluster size. Whether that is worth the code is a judgement step 6e still has
to make, and it should make it knowing that the win is conditional on the
input's geometry.

### The block cache, with a one-block fetch window

Measured 2026-12-09 at `6c78c6a4`, through the same instrument as the
baseline: `replay_through_the_cache` wraps the source the baseline replays
directly, so the before and after differ in one wrapper and nothing else.

| Trace | Requests, baseline | Requests, cached | Bytes, baseline | Bytes, cached |
|---|---|---|---|---|
| Small-cluster revisit, 93 reads of 400 KiB | 93 | **7** | 5,898,240 | **409,600** |
| Fragmented, 13 reads | 13 | 13 | 851,968 | 851,968 |
| Ascending, 131 reads | 131 | 131 | 8,585,216 | 8,585,216 |
| Long sequential, 4096 reads over 256 MiB | 4096 | 4096 | 268,435,456 | 268,435,456 |

The opening probe is one request on every row, no row asks for a replacement
connection, and every row runs over the one connection it was handed.

The revisiting trace's cached figure is the floor exactly: 409,600 bytes is
the file, so the cache does not reduce the amplification, it removes it. The
other three rows are unchanged in both columns, which is the expected result
and not a disappointment -- none of them reads a block twice, and a one-block
window cannot invent a saving. The fragmented row's bytes are asserted
against a baseline replayed inside the same test as well as against the
literal, so decision 5's requirement that they not rise is checked against a
live number rather than a remembered one.

### Is the re-read win alone worth having?

Step 6d's row asks this plainly, so it is answered plainly: **yes, but not
for the reason the plan assumed when it staged the cache first.**

The win is conditional on geometry and absent at qemu's default. On an image
whose cluster size is at or above the 64 KiB read, the cache is inert: it
changes no request count and no byte count on three of the four traces. On an
image whose clusters are smaller it removes an order-of-magnitude
amplification -- 1279 requests to 81, and 83,623,936 bytes to 5,259,264, on
the larger capture. So a reader who expects the cache to speed up a typical
`convert` over HTTP should not: the readahead window is what addresses the
default case, and that is the next step.

Three things nonetheless settle it. The cache is **inert rather than
harmful** where it does not help, which is what the unchanged rows above
establish and what decision 5 exists to keep true. It is the **substrate the
readahead needs** -- the growing window is an extension of this structure, so
the work is not optional even if its standalone win were nil, and staging it
separately bought a reviewable correctness layer rather than a detour. And it
makes **sub-block reads free**, which the phase's scope names as coalescing
and which an explicit `--sector-size 512` provokes on any geometry, not only
on a small-cluster image.

What it costs is 32 MiB of fetcher memory and about five hundred lines, no
new syscall, no protocol change, and nothing in the privileged process.

### The window cap and the cache bound, settled by sweep

Measured 2026-12-09 through `sweep_the_window_cap_across_every_trace`
(`src/fetch/src/remote/replay/sweep.rs`), which replays every trace through
the same cache with the cap injected by a test-only constructor, so the
shipping path still reads the one named constant. Requests exclude the
opening probe; each cell is requests / bytes the ranges asked for. The
baseline is 131 / 8,585,216 (ascending), 13 / 851,968 (fragmented),
4096 / 268,435,456 (long) and 93 / 5,898,240 (revisit). "Floor" is the
slowest sustained throughput at which one full window still arrives inside
`Limits::PRODUCTION`'s 15-second attempt: cap x 64 KiB / 15 s. One block,
today's cost, is 4.3 KiB/s.

| Cap (blocks) | Window | Floor | Ascending | Long sequential | Fragmented | Revisit |
|---|---|---|---|---|---|---|
| 4 | 256 KiB | 17.1 KiB/s | 34 / 8,585,216 | 1026 / 268,435,456 | 12 / 851,968 | 7 / 409,600 |
| 8 | 512 KiB | 34.1 KiB/s | 19 / 8,585,216 | 515 / 268,435,456 | 12 / 851,968 | 7 / 409,600 |
| **16** | 1 MiB | **68.3 KiB/s** | **12** / 8,585,216 | **260** / 268,435,456 | 12 / 851,968 | 7 / 409,600 |
| 32 | 2 MiB | 136.5 KiB/s | 9 / 8,585,216 | 133 / 268,435,456 | 12 / 851,968 | 7 / 409,600 |
| 64 | 4 MiB | 273.1 KiB/s | 8 / 8,585,216 | 70 / 268,435,456 | 12 / 851,968 | 7 / 409,600 |
| 128 | 8 MiB | 546.1 KiB/s | 8 / 8,585,216 | 39 / 268,435,456 | 12 / 851,968 | 7 / 409,600 |

**Decision: the cap stays at 16 blocks (1 MiB) and the bound stays at
32 MiB; the sweep confirmed the starting values rather than revising
them.** Bytes did not move at any cap: the fragmented trace asks for exactly
851,968 bytes at all six (equal to the baseline, asserted in the sweep), the
revisit trace for exactly its 409,600-byte file including the ragged last
block, and both sequential traces for exactly their baseline bytes -- so
over-fetch did not discriminate between caps, and the choice rests on the
other two criteria. Request count: 16 is the smallest cap that meets the
eight-fold fall on the sequential traces (ascending 131 to 12, 10.9x; long
4096 to 260, 15.8x), and 8 does not (131 to 19, 6.9x). Above 16 the returns
fall away: 32 takes the ascending trace from 12 to 9 and 64 and 128 stop at 8,
which is the trace running out of image (windows of 1, 2, 4, 8, 16, 32 and 64
cover 127 blocks), while the long trace's 260 requests become 133, 70 and 39
-- each doubling saves half of what remains and costs twice the throughput
floor.

That floor is the cost, and it is stated plainly: **a larger cap buys
request count with robustness.** Today a server that sustains 4.3 KiB/s
completes every read inside its attempt. At a cap of 16 a sequential read
that has grown its window to the cap needs 68.3 KiB/s (about 0.55 Mbit/s),
and a server that works today at, say, 30 KiB/s will serve the first windows
and then time out at 8 or 16 blocks; the retry asks for the same window, so
the read fails instead of slowing down. That is a real regression for a
server in that band, accepted here on the argument that a source slower than
0.55 Mbit/s would need over an hour to deliver the 256 MiB trace anyway, and
accepted at 16 and not at 32 or beyond because 136 and 273 KiB/s begin to
include links people actually use. It is not free, and a mitigation is
available if it matters: a window whose attempt timed out could be retried
as the one block that was asked for. That is not done here because it changes
the failure model the plan decided, and is recorded as the remedy rather
than assumed unnecessary.

The bound is right for the same reason of headroom, not because it was
measured against: the largest captured working set is 5.02 MiB, six times
inside 32 MiB, and the largest window swept (8 MiB at a cap of 128) would
still fit four times over, so the bound never forces a window to evict the
block it was fetched to serve at any cap considered. A smaller bound would
also suffice for those traces; 32 MiB is kept because nothing measured argues
for the saving and the bound is what limits what a hostile server can make
the fetcher hold. No existing assertion moved, because the constant did not.

### An instar inefficiency this measurement exposed, which is not this phase's

Worth recording because the measurement is the only place it is visible. The
amplification the cache removes is not created by the network: the guest
issues one 64 KiB read per cluster it wants, so a 4 KiB-cluster image is read
about sixteen times over **whatever the input is**. Locally the kernel page
cache absorbs it and nothing looks wrong, but the virtio round trips and the
copies are real, and a local `convert` of such an image does sixteen times
the I/O it needs. That is adjacent to issue #860 -- both are a mismatch
between a request size and the structure being read -- and it belongs in the
tracker rather than in this phase, which fixes the remote symptom because the
cache was already being built. It is issue #1071.

### The sandbox: what the cache added to the syscalls and to the filter

Measured 2026-12-09 at `af90e182`, with the release `instar-fetch` the tree
builds -- relinked after every source file it is built from, and shown to be
the cached binary by the shape of its requests rather than by its timestamp: a
64-read replay of a 4 MiB source makes eight ranged requests, which only a
growing window does.

**The filter fits, and a build is most of the proof.** `FILTER_CAPACITY` is 48
(`src/fetch/src/confine.rs:499`) and the file carries
`const _: () = assert!(longest_filter() <= FILTER_CAPACITY)` at `:504`, over
every policy in `EVERY_POLICY` rather than over whichever was longest when the
check was written. So a tree that compiles has already shown that no filter
this file can build overflows the array it is built in; there is nothing left
to measure about capacity. What a build does not show is whether a list grew
inside that room, and for that the clearest evidence is that there is no
change at all to compare: `git diff 65e614df -- src/fetch/src/confine.rs
src/vmm/src/fetch/` is empty. `FILE_SOURCE_MEASURED` is still `[u32; 11]`,
`FILE_SOURCE_MARGIN` `[u32; 10]`, `HTTP_SOURCE_MEASURED` `[u32; 15]`,
`HTTP_SOURCE_MARGIN` `[u32; 10]` and `EVERY_POLICY` two policies, each at the
line it occupies on `develop`. `git diff 65e614df --stat -- src/vmm/
src/crates/` names one file, the `wire.rs` doc comment of decision 2, and
nothing under `src/vmm/` -- so definition-of-done items 2 and 4 hold on the
diff and not only on a reading of it.

**The syscalls, by phase 5's method.** Entry (vii) of
`PLAN-http-input-phase-05-http.md` measured the real binary against a loopback
ranged-GET server under `strace -f`, splitting each trace at the datagram that
hands the process its connection so that nothing done before confining itself
is counted. That instrument is reused rather than rebuilt: phase 5's
`drive.py` extended to replay a long trace and to sample RSS, and its
`syscalls-after.py` taken unchanged. Six traces, chosen for the allocation
pattern of a growing and evicting cache rather than for the server behaviours
phase 5 chose, each run with `--confine=landlock` so that a call outside the
policy appears in the trace instead of killing the process:

| Trace | Scheme | Source, order | Reads | HTTP requests after open | Distinct calls |
|---|---|---|---|---|---|
| Long sequential | http | 256 MiB, ascending | 4096 | 260 | 12 |
| Long sequential | https | 256 MiB, ascending | 4096 | 260 | 12 |
| Shuffled | http | 128 MiB, a permutation of every block | 2048 | 2048 | 12 |
| Shuffled | https | 128 MiB, the same permutation | 2048 | 2048 | 12 |
| Connection closed after every reply | https | 64 MiB, ascending | 1024 | 68 over 69 connections | 12 |
| Throttled to 30 KiB/s, so a window times out | http | 2 MiB, ascending | 16 | 13 | 12 |

Every one of the six makes the same twelve calls from the control datagram to
the end: `brk`, `close`, `exit_group`, `getrandom`, `mmap`, `munmap`,
`recvfrom`, `recvmsg`, `rt_sigprocmask`, `sendto`, `setsockopt`, `write`.

**The measured list did not grow. It is a strict subset of phase 5's.** Those
twelve are twelve of the fifteen entry (vii) records. The three absent are
`clock_nanosleep`, `gettid` and `futex` -- the retry pause and the panic path,
which none of these traces provokes and which phase 5 measured on purpose by
taking a fetcher's stderr away. So no call this phase's code reaches is one
phase 5 had not already seen, and nothing phase 5 recorded has been made
unnecessary. The 32 MiB of blocks is held in `brk` and `mmap`, which were
already there for a reply buffer and a response header block.

**No margin call was reached either, which is what the risk table asked for.**
`madvise`, `mremap` and `mprotect` are the three a growing and evicting cache
was expected to risk, and none of them appears after the control datagram in
any of the six traces. `mprotect` does appear five times in each, and `gettid`,
`rseq` and `sigaltstack` once or twice, but always *before* it: the dynamic
loader and the runtime starting up, outside the window the policy governs and
outside the one phase 5 counted. `clock_gettime`, `madvise`, `mremap`,
`writev`, `nanosleep`, `rt_sigreturn` and `restart_syscall` appear nowhere in
any of the six traces at all, before the datagram or after it.

**The narrowing retry's clock costs nothing, which is the one place this phase
could have widened the policy without anybody noticing.** It reads
`Instant::now()` and `Instant::elapsed()` to decide whether a timed-out window
has left room for a narrowed attempt. Three things were checked rather than
assumed. `clock_gettime` was already on both margins before this phase
(`confine.rs:344` and `:454`), and `Instant` was already used in
`remote.rs:350` on `develop` to time a read against `Limits::operation`, so
neither the allowlist nor the filter could grow for it. And the call makes no
syscall to allow in the first place: this host's clocksource is `tsc`, so the
read resolves in the vDSO, and `clock_gettime` is absent from every trace --
including the throttled one, which is the only trace that runs the narrowing at
all. The throttled trace is worth reading for itself, because it shows the
decision 12 path working on the wire: the server was asked for
`bytes=458752-983039`, eight blocks, which ran out of the 15-second attempt;
the next request is `bytes=458752-524287`, the single block the read was
waiting for; and every request after it is one block. All sixteen reads
returned the right bytes.

**The policy was enforced as well as traced.** Five further replays ran with
`--confine=landlock,seccomp` and no `strace`, under the privileged side's own
`RLIMIT_NOFILE` 8 and `RLIMIT_NPROC` 0, including two of 16,384 reads over a
1 GiB source. Each exited 0 with every byte verified, so no call outside the
installed filter was made: had one been, the process would have died of
`SIGSYS` rather than finishing. Tracing with the filter off and running with it
on are complementary, and the claim needs both -- the trace says what the list
would have to contain, and the enforced run says the list it has is enough.

### The fetcher's memory across a replay that evicts many times

Measured the same day, from the parent, by sampling `/proc/<pid>/status` every
5 ms and at every 256th read. Reading it from the parent works because phase 4
declined `PR_SET_DUMPABLE` 0 for exactly this; the figure is `VmRSS`, and
`VmHWM` agreed with the sampled maximum in every run.

| Replay | Scheme | Reads | Multiple of the bound read | Peak `VmRSS` |
|---|---|---|---|---|
| 256 MiB ascending | http | 4096 | 8x | 38,272 kB (37.38 MiB) |
| 128 MiB shuffled | http | 2048 | 4x | 36,460 kB (35.61 MiB) |
| 1 GiB ascending | http | 16384 | 32x | 38,400 kB (37.50 MiB) |
| 1 GiB shuffled | http | 16384 | 32x | 36,316 kB (35.46 MiB) |
| 1 GiB ascending | https | 16384 | 32x | 40,312 kB (39.37 MiB) |

**The bound holds, and the curve says so more clearly than the peak does.** On
the 1 GiB ascending replay `VmRSS` is 3,448 kB (3.37 MiB) at the first read,
21,640 kB at read 256, 38,056 kB at read 512 -- and then flat to read 16,128,
never moving by more than 152 kB over the remaining 15,872 reads. Read 512 is
where 512 blocks of 64 KiB reach `CACHE_BOUND`, so the curve rises exactly as
far as the cache is allowed to fill and then stops, which is eviction working
rather than memory settling. The shuffled replay has the same shape at a
slightly lower plateau, over 16,384 single-block fetches and about 15,870
evictions.

**The margin, stated as a number.** The largest figure in the table is
39.37 MiB, against a 32 MiB bound: **the bound plus 7.4 MiB**, and this step
claims the bound plus 8 MiB. The 7.4 MiB is accounted for rather than
tolerated: 3.37 MiB is the fetcher before the cache holds anything, which is
the floor a no-cache build would also pay, and the rest is the allocator's
own slack plus rustls, which is why the TLS row is the highest of the five and
the two http ascending rows sit 2 MiB below it.

This is the one number the phase set out to raise, so it is worth saying
plainly what it is not. It is not a regression: 32 MiB of cached blocks is the
feature, and decision 6 chose the figure. What would have been a finding is
growth past it, and the flat 15,872-read tail is the evidence that there is
none.

### One thing the long replays showed that the recorded traces could not

A trace made by shuffling every block of a source asks for slightly **more**
bytes than it reads, and this is the honest place to record it. The 128 MiB
shuffled replay asked for 134,479,872 bytes to read 134,217,728: four blocks,
0.195%, too much. The cause is exact rather than statistical. A random
permutation of 2048 blocks contains, for this seed, four places where the next
block read happens to be the one after the last -- and the window cannot tell
an accidental pair from the start of a run, so at each of them it grows to two
blocks and fetches one block nobody has asked for yet. Four pairs, four
blocks. The permutation of 16,384 blocks has no such pair at all, and that
replay asked for exactly its 1,073,741,824 bytes.

This does not breach decision 5, whose criterion is the recorded fragmented
trace, where the bytes are equal to the baseline at every window cap the sweep
tried. But it is the edge of what decision 5 can promise, and the shape of it
is worth having written down: over-fetch from a mis-read pattern is bounded at
one block per accidental ascending pair and cannot compound, because a single
pair only ever reaches a window of two and the read after it resets to one.
A pattern would have to be ascending for several reads in a row -- which is a
run, not an accident -- before the window reached the cap. The 16,384-block
permutation asking for exactly its own bytes is the useful half of that: the
excess counts accidental adjacencies rather than blocks read, so it does not
grow with the transfer, and the fraction falls as the source gets bigger.

The remedy, recorded and not taken, is to require two consecutive
continuations before the first growth rather than one. A single accidental
pair would then never grow the window at all, and a genuine run would still
reach the cap one request later -- about 261 requests instead of 260 on the
long sequential trace. It is not taken here because the effect it removes is
0.195% on one seed of one synthetic pattern and nothing on the larger one,
while taking it would move every request count already recorded above,
including all twenty-four cells of the sweep. That is a poor trade for an
excess that does not scale, and it is the same judgement made about halving
the cap after a narrowing: the measured design is kept, and the refinement is
written down for whoever has a reason to want it.

### Where these numbers came from

The instrument and all 11 runs are in
`/srv/nobackups/claude-tmp/claude-1000/s/331938746211/scratchpad/step-6i/`:
`replay.py` (phase 5's `drive.py` with a long replay, a shuffled order, a
throttled server and RSS sampling added), `syscalls-after.py` taken unchanged
from phase 5, a throwaway two-level certificate chain for the TLS runs, and
one `.strace`, `.txt`, `.rss` and `.stderr` per run. Every server was a
`ThreadingHTTPServer` on `127.0.0.1` on an ephemeral port, started and stopped
by the harness; nothing reached a network, and no process or server outlived
its run.

Two limits of the measurement, recorded rather than smoothed over. The traces
are replays through the real binary over the real protocol, but the reads are
driven by a harness playing the privileged side rather than by a guest, so
they say what the fetcher does with a read pattern and not what pattern a
guest produces -- which is what the step 6c captures are for. And the six
syscall traces cover a server that answers, one that closes every connection
and one too slow for a window; a server that answers nothing was not traced
here, because phase 5 traced it and this phase's code reaches it by returning
the failure unchanged.

### Do the tests bite? Fourteen mutations of the cache

Each mutation breaks one claim `src/fetch/src/cache.rs` makes, is applied to
a copy of the tree on its own, and is killed only if a test whose name was
named in advance fails. All fourteen were killed. The expected test is the
one the row names; the count is every test that failed.

| # | What was broken | Killed by | Also failed |
|---|---|---|---|
| 1 | a discontinuity grows the window instead of resetting it | `the_fragmented_pattern_fetches_no_block_it_does_not_read` | 27 others |
| 2 | a fetch is not clamped to `capacity()`, so a ragged tail overruns | `a_window_at_a_ragged_tail_asks_only_for_the_bytes_that_exist` | 4 others |
| 3a | the eviction bound is a thousand times what it says | `the_cache_holds_no_more_than_its_bound` | 3 others |
| 3b | eviction may drop the block the outstanding read wants | `a_window_larger_than_the_bound_keeps_the_block_the_read_wants` | none |
| 3c | eviction may empty the cache altogether | `a_bound_smaller_than_one_block_keeps_the_block_just_fetched` | none |
| 4 | a changed source neither empties the cache nor latches | `no_cached_block_is_served_after_the_source_changed` | `remote::tests::the_cache_serves_no_block_after_the_source_changed` |
| 4b | the `SourceChanged` latch alone is never set | `no_cached_block_is_served_after_the_source_changed` | the same remote test |
| 5 | every read is a miss, so a hit refetches | `a_block_read_twice_is_fetched_once` | 18 others |
| 6 | any failure narrows, not only a timeout | `a_window_that_failed_for_another_reason_is_not_asked_for_again` | 1 other |
| 7 | a window narrows with none of the read's time left | `a_window_that_timed_out_with_no_time_left_is_not_narrowed` | none |
| 8 | continuity judged against the end of the last window | `the_fragmented_pattern_fetches_no_block_it_does_not_read` | the two replay fragmented-trace tests |
| A | the narrowing retry dropped altogether | `a_window_that_timed_out_is_asked_for_again_as_the_block_the_read_wants` | 4 others |
| B | the latch holding the window at one block dropped | `a_window_that_timed_out_is_asked_for_again_as_the_block_the_read_wants` | 3 others |
| C | the already-one-block clause dropped | `a_timed_out_fetch_clamped_to_the_tail_is_not_asked_for_twice` | 3 others |

Rows A to C, and row 6, are the four the narrowing step checked for itself;
they were re-run here rather than taken on trust, and each still fails the
tests that step named and no unrelated ones outside the narrowing.

**The continuity rule is the one the tests nearly missed.** Row 8 changes
the rule from "the block the last read was served from" to "the end of the
last window", which is the plausible-looking alternative, and the only three
tests in the crate that notice are the fragmented trace's -- the unit test
here and the two replay tests. Every other window test agrees with it,
because a sequential reader consumes everything a window fetches and the two
rules then coincide. On the fragmented trace they do not: the requests fall
from 12 to 5 while the bytes rise from 13 blocks to 16. So the mutation
*improves* every round-trip number in the suite and breaks the only criterion
decision 5 cares about, which is exactly the failure the over-fetch criterion
was written for. It is also the reason that test asserts the byte sum and not
only the request count: the request count does move here, but it moves the
way a win moves.

Row 3c was the one survivor on the first pass, and the missing test was
written rather than argued away. `evict()` claims it keeps the block just
fetched "however small the bound", and nothing exercised a bound below one
block: every eviction test used a bound of two blocks or more, where the
loop stops on the bound before the guard can matter. It is unreachable in the
shipping path -- 32 MiB against a 64 KiB block -- so the test reaches it
through `with_bound`, the constructor that exists for exactly that.
`a_bound_smaller_than_one_block_keeps_the_block_just_fetched` is the test;
with it, row 3c dies and nothing else changes.

Two things the run does not show. `make test-rust-one` has no
`--no-fail-fast`, and every test named above is in the crate's unit binary,
which runs first -- so a mutation caught there stops the three integration
binaries from running, and the counts above are of unit tests only. And the
mutations are all of `cache.rs`: the tests are not evidence about anything
below the `Source` seam.

The mutants file, the three runs and the two targeted runs that produced the
12-to-5 and 16-against-13-block numbers are in
`/srv/nobackups/claude-tmp/claude-1000/s/331938746211/scratchpad/step-6l/`.
The byte number needed the request-count assertion lifted out of the way in
the copy, because it fires first -- which is itself the point of that row.
Nothing ran against the phase worktree: every mutation was applied to a copy
of the tree in that directory, and the worktree was confirmed unmodified
afterwards.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Readahead over-fetches and quietly breaks the "never transfer what is not read" claim, while every round-trip number improves. | Decision 5 makes it a definition-of-done criterion with a number, not a hope: the fragmented trace's bytes must not rise at all. Step 6g checks it and step 6l mutates the window reset to prove the test bites. This is the risk the phase is most exposed to and the one with the most machinery against it. |
| A growing and evicting cache reaches an allocation syscall outside the measured allowlist, and the fetcher dies on a policy violation in the field rather than in CI. | Step 6i measures the syscalls of a long replay by phase 5's own method, rather than assuming the margin covers it. The margin has 17 instructions of headroom at `FILTER_CAPACITY` 48, so there is room to add a measured call if one appears -- but it must appear in a measurement, not in a guess. |
| The cache grows without bound in a process with no `RLIMIT_AS`, and a hostile server can drive it. | The bound is enforced in `CachingSource` and unit-tested under eviction (6d), and step 6i measures RSS from the parent across a replay that evicts many times. `RLIMIT_AS` is not added: it would have to be measured against ureq and rustls allocation first, and that is a bigger change than this phase needs. Recorded in Future work. |
| The measurement harness measures the harness. | Step 6b's gate: the baseline is reported against the *un-cached* fetcher before any cache exists, so the before and after come from one instrument. If the baseline does not reproduce the master plan's recorded 131-and-13 traces, that is a finding about the harness and the gate is where it surfaces. |
| This phase's benefit is real but unmeasurable through any shipping operation until phase 7, so a reviewer reasonably asks what it is worth. | Decision 9 is explicit that the measurement is a harness and not an operation, and step 6e asks plainly whether the re-read win alone earns its place. The honest answer belongs in the plan rather than in a defence of it later. |
| A future concurrent readahead reintroduces finding (f)'s reconnect hazard, because the invariant that makes it impossible is nowhere in the code. | Step 6d's brief puts it at the seam: the comment in `cache.rs` states that the fetcher does no work while no read is outstanding, and why. Decision 1 records it; a comment is what a later implementer will actually read. |

## Definition of done

Each item is checkable, and the commands are the ones this repository
actually has.

1. `src/fetch/src/cache.rs` exists, defines `CachingSource<S: Source>`,
   and is installed only for `Backend::Remote`: `grep -n CachingSource
   src/fetch/src/*.rs` shows no use on the file-backend path.
2. **The phase changes no privileged code.** `git diff develop --stat
   -- src/vmm/` is empty.
3. **The protocol is unchanged.** `git diff develop --
   src/crates/fetch-protocol/src/` touches no `pub const`, no
   `#[repr(C)]` struct and no function body -- only the doc comment at
   `wire.rs:558-566`. `VERSION` is still 2 and `DEFAULT_BLOCK_SIZE`
   still 65536.
4. **The sandbox is unchanged.** `FILTER_CAPACITY` is still 48, and
   neither `FILE_SOURCE_MEASURED` nor the HTTP policy's measured list
   has gained an entry. Step 6i's measurement names no syscall outside
   the two policies.
5. On the sequential traces, HTTP request count falls by at least 8x
   against step 6b's baseline.
6. On the fragmented trace, bytes transferred are **equal to** the
   baseline, not merely close to it.
7. The fetcher's RSS across a replay that evicts many times stays
   within the cache bound plus the margin step 6i states.
8. A cached block is not served after a `SourceChanged`, proved by a
   named test using the range server's `change-etag` behaviour.
9. A read of the ragged tail of a source whose length is not a
   multiple of 64 KiB returns exactly the bytes that exist, and the
   fetch asked the server for no more.
10. Every mutation in step 6l's list fails a named test, and the
    failing test is the one that should fail.
11. `pre-commit run --all-files` passes, with new files `git add`ed
    first.
12. `make test-rust-one RUST_TEST_CRATE=instar-fetch` passes, and the
    same for `fetch-protocol`.
13. Every correction in decision 11's table is made. A grep for the
    corrected phrases -- `thread-per-outstanding-request`,
    `overlapping HTTP requests`, `several requests outstanding`,
    `eleven-syscall`, `CHANGELOG.md`, and `must coalesce around` --
    finds nothing in `docs/plans/PLAN-http-input.md`, and nothing in
    `src/crates/fetch-protocol/src/wire.rs` matches `several requests
    in flight`.
14. An issue exists for the guest busy poll (#1070), and the master plan's
    Future work bullet references it.
15. No fact about the cache is stated differently in
    `docs/crates/fetch-protocol.md` and `docs/info.md`.
16. A server slow enough to time out a full window still completes its
    read, and a server that never answers still fails. Both are tested, so
    the narrowing of decision 12 is shown to remove the regression the
    sweep measured without weakening the stall detection.

Not claimed, deliberately: that the cache improves any shipping
operation's wall-clock time. `info` reads too few blocks for that to
be measurable, and the operations that would show it do not accept a
URL until phase 7. Saying so here rather than ticking a box that
overclaims follows phase 5's amendment of its own definition of done.

## Execution notes

**Back brief answered 2026-12-09 (AEDT).** Three answers. Decision 1
was **ratified**: readahead stays synchronous and below the protocol,
and the phase declines concurrency. The run was to go through the
**whole step table, pausing at both gates** and continuing unless told
otherwise. And this session **may push the branch and open the pull
request** once every step is committed and the definition of done has
been run; it may not merge it.

**Two overrides made before step 6b was briefed.** Decision 9 asked
for a Python harness driving the real process; the step was briefed to
build a **Rust harness at the `Source` layer** instead, because both
measured quantities are produced inside `HttpSource::read_at`, and
driving the real process from Python would have meant reimplementing
the wire protocol inside the instrument. Decision 9's step row also
said `isolation: worktree`; it ran in **the phase worktree**, because
a separate worktree pays a second cold Rust build that no later step
can reuse.

**Step 6c was inserted 2026-12-09, at the first gate.** The baseline
showed that none of the three recorded traces reads a block twice, so
the cache step would have measured nothing and the following step
would have had to argue its own justification. The operator chose to
measure a real trace first. It found re-reads only where the cluster
size is below the 64 KiB read -- at qemu's default, none -- and
scattering clusters and forcing four L2 tables both failed to provoke
one, because `convert` needs each L2 table once in order.

**Step 6h was inserted 2026-12-09, at the second gate.** The gate's
own condition did not fire: the fragmented trace's bytes held at every
cap the sweep tried. What the sweep did surface is that the window
raises the throughput a server must sustain from about 4.3 KiB/s to
about 68 KiB/s, so a server that works today at 30 KiB/s would fail.
The operator chose to remove that regression rather than record it,
which is decision 12. Inserting it shifted the four steps after it
down a letter; the seven prose references to them were enumerated and
moved with the rows.

**Step 6e ran in the management session**, not in a sub-agent, which
departs from the plan's execution model. The step is a table and a
judgement about whether the step before it had earned its place;
delegating that judgement and then endorsing it would have been a
worse route to the same answer. Recorded rather than hidden because
the model is otherwise followed throughout.

**What review changed, kept or declined.**

* **Kept, beyond brief:** step 6d added a latch so a source that
  reports itself changed clears the cache and fails every later read.
  The property had been true only because the client dies on first
  failure; the latch makes it true in the decorator.
* **Changed:** a test counting reconnections had its image enlarged
  from 300,007 to 1,300,007 bytes when the cache turned its count from
  per-read into per-block, leaving five connections against a bound of
  four. The window then turned twenty blocks into five windows and
  re-coupled it to the readahead cap, so it now **reads the image
  backwards**: every new block is reached from the block above, the
  window stays at one, and the count is the block count and does not
  move when the cap does.
* **Changed:** step 6h's narrowing was unbounded. `operation` is 45
  seconds but is enforced per call into the wrapped source, so the
  retry took a fresh budget and the arithmetic reached 45 plus 45
  against a privileged side that gives up at 60. The narrowing now
  declines when the failed fetch has used more than
  `operation - attempt`, derived from the limits rather than written
  as a number.
* **Corrected:** step 6a renamed a Future work heading so that a
  definition-of-done grep would be unambiguous. The rename preserves
  the meaning and was kept, but the reason was the grep rather than
  the sentence, which is worth knowing.
* **Corrected:** a sentence in `docs/crates/fetch-protocol.md`
  attributed the per-cluster 64 KiB read to the privileged side. The
  guest issues it -- `cached_read!` in `src/shared/src/lib.rs` reads a
  sector at a time -- and the privileged side only relays it. The
  error came from a management-session brief and was caught by the
  next step checking it against the code.
* **Declined, and recorded where a reader will find them:** halving
  the window cap on each narrowing instead of latching to one block;
  requiring two consecutive continuations before the first growth,
  which would remove the 0.195% over-fetch a shuffled replay showed;
  and the per-read deadline at the `Source` seam, which is issue
  #1072. Each is better in principle and none has a measurement
  behind it, and this phase has preferred measured designs
  throughout.

**Hygiene, in commits of their own.** The cache's 786 lines of tests
moved to `cache/tests.rs`, matching the module beside it and
restoring headroom against the 1500-line ratchet. Two struct fields
that were stored and never read were removed; one arrived with step
6b and one predates the phase.

**Three issues were filed where the plan anticipated one:** #1070 for
the guest busy poll decision 10 declined, #1071 for the read
amplification only this phase's measurement made visible, and #1072
for the `Source` seam's missing deadline, which carries both of step
6h's residuals under their one shared cause.

**What later phases inherit.** Phase 7 gets the trace-replay harness
in `src/fetch/src/remote/replay.rs` and the cap sweep in
`replay/sweep.rs`, and it is the phase that makes this cache
measurable through a real operation rather than through a replayed
trace -- so it is where the numbers in `## Measurements` should first
be checked against something a user would actually run. The sweep's
cap injection is `#[cfg(test)]` only, so nothing in the shipping path
has a knob to find. Phase 7 should also expect to see #1071 from the
other side: a real operation reading a small-cluster image will do
the redundant work whatever the input is, and the cache only hides it
for a remote one.

## Back brief

Before executing any step, back brief the operator on the plan as
understood, and in particular on decision 1 -- whether readahead may
be concurrent -- because every other decision follows from it and it
is the one that spends or saves the sandbox the previous two phases
built.

Two gates inside the step list:

* **After step 6b, before 6c.** The baseline numbers decide whether
  the harness is measuring the right thing. If it does not reproduce
  the master plan's recorded traces, the harness is wrong and
  everything after it would measure confidently in the wrong units.
* **After step 6g, before 6j.** If the fragmented trace's bytes rose
  at all, the window design is wrong rather than mistuned, and the
  right response is to reconsider decision 4 rather than lower the
  cap until the number looks acceptable.
