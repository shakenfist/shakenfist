# HTTP input phase 12: whole-body sources and `--spool`

## Status: In progress

## Planning effort

High. The master plan's section for this phase
(`PLAN-http-input.md:1566-1597`) was written on 2026-12-12, and the
survey found the sentence the whole design rests on to be false: the
fetcher **can** write a file, through a descriptor handed to it, without
widening either confinement layer by one syscall or one rule. Settling
what follows from that meant reading the seccomp allowlists, the Landlock
ruleset, the protocol's descriptor-passing half and the privileged side's
file-creation code against each other, because the phase's shape -- how
many new protocol messages, whether a new source mode exists at all, and
where the size cap lives -- turns entirely on that one fact.

## Scope

**In scope.**

- A whole-body (sequential, range-less) HTTP source, drained once to a
  local file before the guest starts.
- `--spool <DIRECTORY>`: the opt-in that lifts the range refusal, names
  where the copy is written, and is refused where it cannot be honoured.
- The spool file's whole life on the privileged side: exclusive
  creation that will not follow a symlink, a size cap the kernel
  enforces rather than the fetcher, the disk-full path, and removal on
  every exit this process controls.
- One new protocol message pair, carrying the spool descriptor as
  `SCM_RIGHTS` the way `OpenRequest` already carries a connected socket.
- Rewriting the refusal text, which currently promises a flag that does
  not exist, and the four places that assert it.

**Out of scope, with the reason.**

- **A chunked-transfer decoder.** A server with no `Content-Length` is
  refused by name. Decoding `Transfer-Encoding: chunked` is new HTTP
  parsing inside the confined process, which is the most expensive kind
  of code to add here and is not what the promise was about. Future work.
- **Spooling a `file://` source.** It is already a local file; copying it
  would be a slower way to read it.
- **Resuming or reusing a spool file between runs.** A cache of remote
  objects is a different feature with its own invalidation problem, and
  phase 6 already declined the general form of it.
- **Writing an *output* to a URL.** instar never has; `scope.rs:79-82`
  records that as permanent, not pending.
- **The phase 11 follow-up defect** (a probe whose read failed handing
  its store on). It is on `develop` and it is real, but it belongs to
  phase 11's pull request, not this one. Recorded under *Future work*.

## What the survey found

The master plan's section is wrong or stale in six places, and its
central architectural claim is the worst of them. All six are corrected
at source in this phase's planning commit.

### The fetcher can write a file, so "the bytes come back over the protocol" is a choice, not a constraint

The section says the fetcher "cannot write a file: phase 4 gave it a
deny-all Landlock ruleset and a syscall allowlist with no `open`, and
widening either for this would undo a confinement boundary". The first
half of that is true and the conclusion does not follow.

- `write` is in the remote backend's measured allowlist
  (`src/fetch/src/confine.rs:399`) and `writev` in its margin (`:451`),
  both for stderr diagnostics. `close` is there too (`:402`).
- `recvmsg` is there (`:393`), and the comment beside it says it is "the
  only way this process can come to hold a connection at all" -- which is
  to say the process already receives descriptors.
- The Landlock ruleset calls `landlock_add_rule` nowhere in the tree, so
  it grants nothing. But Landlock governs *path-based* access. A
  descriptor that arrives over a socket was never opened by this process
  and is outside the ruleset by construction, not by an oversight.
- `SCM_RIGHTS` passing is already the protocol's mechanism, not a new
  one: `wire.rs:49-56` says two messages carry a descriptor, the
  connected socket on an `OpenRequest` and its replacement on a
  `ReconnectReply`, and `socket.rs:245-310` owns the `sendmsg` half.

So a fetcher can be handed one append-only descriptor and fill it at wire
speed while the syscall policy and the Landlock ruleset stay byte for
byte as phase 4 left them. Decision 1 takes that route and explains why
it is not the boundary erosion the section feared.

### `refusal_at_open` has moved, and reads a whole body nowhere

`src/fetch/src/remote.rs:279-299`, not `:228-244`. The `200` arm is
`:285`, mapping to `Status::RangeUnsupported`, and it is called from
`HttpSource::open` at `:724`. `refusal_after_open` (`:314`, called at
`:771`) maps a mid-read `200` to `SourceChanged`. The section's
conclusion holds and is worth keeping: on any non-206 the body is
dropped unread, and the cache fetches ranged windows only
(`src/fetch/src/cache.rs:386`, `:494`), so no code path in the tree
reads a whole body today.

### The promise is load-bearing in four places, not three, and two of the three line numbers are wrong

- `src/crates/fetch-protocol/src/client.rs:176` -- the refusal sentence
  itself. The section says `client.rs:143`.
- `src/crates/fetch-protocol/src/client.rs:1010-1017` --
  `range_unsupported_status_names_the_opt_in`, a unit test that asserts
  the sentence names `--spool`. The section misses it entirely.
- `docs/info.md:229-234` -- the refusal bullet. The section's `:233` is
  inside it and correct.
- `tests/test_info_http.py:494-517`, with the `assertIn('--spool',
  stderr)` at `:512`. The section says `:482-500`.

### The refusal promises less than open question 6 said it would

Open question 6 settled on "`--spool` as an explicit opt-in that says
what it is doing and where it is writing", and the section says phase 5
shipped the refusal "with that promise in its text". What shipped
(`client.rs:173-177`) is "reading a source whole needs `--spool`, which
instar does not have yet" -- the flag's name and nothing about where it
writes. That matters only because it means the *flag's* contract is being
designed here for the first time rather than inherited; decision 4 is
what honours the "where it is writing" half.

### A sequential source needs no new source mode

The section says "a sequential-only source is a new mode with its own
`Status`". A new `Status` variant is needed, but for a drain's outcome,
not for a read mode. Once the body is spooled the object is an ordinary
local file, so the guest reads it through the existing local
`BackingStore` path and the `Source` trait (`src/fetch/src/source.rs:34`,
random-access by `read_at`/`capacity`) is never asked to be sequential.
The survey confirmed the trait and the seam: `FetchClient::read_at`
(`client.rs:403`), capacity fixed at init (`:361`), and the virtio device
reading through `self.backing.read_at` (`src/vmm/src/virtio/block.rs:616`).
The `Status` enum is at `wire.rs:210-300`, with 15 variants, the reserved
range now empty, and a doc saying an addition is a deliberate change.

### The privileged side's file creation is reusable; the exclusive, capped part is not

Confirmed as new work, and narrower than the section implies. What
exists: `CreatedOutputFiles::open` (`src/vmm/src/created_files.rs:75`,
with its `symlink_metadata` pre-check at `:108`), `remove_created`
(`:149`), `remove_output_file` (`src/vmm/src/main.rs:20431`) and the
Drop-armed `EmptyOutputCleanup` (`:20450`), plus disk-full reporting
through `io_failure_error`. What is absent anywhere outside tests:
`O_EXCL`, `O_NOFOLLOW`, `mkstemp` or `NamedTempFile`, and any cap on a
size a network peer dictates -- every existing creator takes its size
from a user argument or a guest-parsed header, and deliberately accepts
an existing file or a symlink at the user's chosen path.

### Nothing of this phase has shipped

No `--spool` code, no sequential mode, no spool file. Phase 6's cache and
phase 8's failure work add ranged windows only; phase 10 deferred the
documentation for this explicitly
(`PLAN-http-input-phase-10-docs.md:46`); phase 11 changed the open count
and nothing else. The one piece of support that does exist is in the test
rig: `BEHAVIOUR_IGNORE_RANGE` (`tests/helpers/range_server.py:58`,
`:268`) already answers every GET with a `200` and the whole body, which
is exactly the server this phase is for.

### Corrections made at source in this phase's planning commit

The six above, in `PLAN-http-input.md`'s phase 12 section, and the index
row's description. Step 12e does not need to redo them.

## Decisions

**1. The fetcher writes the spool file, through a descriptor the
privileged side creates and passes.** The privileged side opens the file,
names it, caps it and removes it; the fetcher receives one descriptor on
the drain request, appends the body to it with `write`, and answers with
how many bytes it wrote. No syscall is added to either allowlist, no
Landlock rule is added, and no bulk data crosses the protocol.

This reverses the master plan, so it carries the argument. The boundary
phases 4 and 6 declined to widen is *which objects the fetcher can
reach*, and that is untouched: it still has no `openat`, so it cannot
name a file; no `lseek`, so it cannot write anywhere in the one
descriptor it holds except forward from where it starts; and no
`ftruncate` or `fallocate`, so it cannot grow one cheaply. What it can do
is append attacker-controlled bytes to a file the privileged side chose --
and those bytes are attacker-controlled on either route, because they are
the remote body. The alternative costs a bulk-transfer opcode on a
protocol whose every reply is one datagram with a negotiated block size,
one round trip per block for the whole object, and a copy through the
privileged side's address space that buys no check it cannot make
afterwards by reading the file it owns.

**2. The size cap is `RLIMIT_FSIZE`, set on the fetcher at spawn.**
`spawn.rs:349-353` already sets three hard limits in the child between
fork and exec, so this is a fourth line in a pattern that exists. A
kernel-enforced cap does not depend on the fetcher counting correctly:
at the cap the write fails and the process takes `SIGXFSZ`. With
`--spool` it is the smaller of a fixed ceiling and the free space on the
spool directory, both measured by the privileged side before the spawn.

Without `--spool` the limit is left unset. The one file a fetcher
writes without a spool is the stderr its caller chose, so
`instar info --verbose file:///x 2>log` writes a regular file on every
run. `RLIMIT_FSIZE` bounds a file's size rather than the bytes a process
writes, so a zero limit kills the fetcher on its first diagnostic line,
and any small floor kills it on an append past that floor. There is no
value that hardens the non-spooling case without breaking redirected
diagnostics, so the limit is set only when there is a spool file to
bound.

**3. A spooled source becomes an ordinary local input.** The drain
finishes before the guest starts; the privileged side then opens the
spool file as a local `BackingStore` and everything downstream -- the
virtio device, the guest, the operation's own VM -- sees a local file. No
sequential mode reaches the read path, and phase 11's one-open property
is strengthened rather than threatened: one connection, drained once.

**4. `--spool` takes a directory, and has no default.** Honouring "says
where it is writing" means the user names the filesystem that will hold a
copy whose size a remote server dictates; a bare flag picking its own
directory would be the project choosing where to fill a disk. The
directory must exist and be writable at parse time, so the refusal
arrives before the network does.

**5. The spool file stays linked for the run, and is removed by a
Drop-armed guard.** Unlinking it at creation would make it self-cleaning
under `SIGKILL`, and this decision gives that up on purpose: an
unexplained 20 GB of consumed space with no file to show for it is worse
to be on the receiving end of than a leftover file with instar's name in
it. The file is `instar-spool-<pid>-<random>.tmp`, created
`O_EXCL|O_NOFOLLOW`, and removed by a guard mirroring
`EmptyOutputCleanup` (`main.rs:20450`). A `SIGKILL` leaks it; the
documentation says so and says where to look.

**6. A source with no `Content-Length` is refused by name.** The fetcher
gets no chunked decoder in this phase. Where the header is present the
privileged side compares it with its own `fstat` of the finished file,
which is the check that does not take the fetcher's word for anything.

**7. `--spool` lifts the "nothing to pin it to" refusal as well as the
range refusal.** This looks like a weakening and is the opposite. The pin
exists so that a *second* request cannot be answered from a different
object than the first; a spooled source makes exactly one request, and the
copy is the pin. A reviewer should ask about this, which is why it is a
decision and not a side effect.

**8. `--spool` is accepted wherever a URL is accepted as a read-only
input.** Including `info` and `check`, which read a header and would
spool an entire object to do it. The alternative -- a flag whose
availability depends on how much of the object an operation happens to
read -- is harder to explain and harder to predict, and the refusal it
lifts is raised at open, before anything knows how much will be read. The
cost is documented rather than designed around.

## Steps

Sequential. Every step writes to the same worktree, and each depends on
the one before it: the message pair must exist before either side can use
it, and the tests must have both sides to run against.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 12a | high | opus | none | Add the drain message pair to `src/crates/fetch-protocol/`. A `DrainRequest` (opcode 5, one descriptor as `SCM_RIGHTS`) and a `DrainReply` carrying a `Status` and a `u64` of bytes written. Put them in `wire/remote.rs` beside `OpenRequest`, which the module doc (`wire.rs:58-67`) says is where the descriptor-carrying and variable-length messages live, and re-export them from `wire.rs:78-82`. Add `Status::NoContentLength` to the enum at `wire.rs:210-300` (the reserved range is empty, so this is an append; read the doc at `:195-202` first) and give it an `io::ErrorKind` and a sentence in `status_error` (`client.rs:150-200`) naming what the user must do. Mirror `OpenRequest`'s encode/decode and its `expect_fd_count` discipline exactly -- a descriptor count is chosen by the sender and must be checked, never adopted. Unit tests go beside the existing ones in `wire/tests.rs` (see `:152`, `:173`, `:220` for the shape) and must cover: a wrong opcode, a wrong descriptor count both ways, trailing bytes, a non-zero reserved `flags`, and a round trip. Do not touch the fetcher or the vmm in this step. Commit subject: "Add a drain message to the fetch protocol." |
| 12b | high | opus | none | Teach the fetcher to drain a whole body to a passed descriptor, in `src/fetch/src/remote.rs` and the serving loop in `src/fetch/src/main.rs`. Today `refusal_at_open` (`remote.rs:279-299`) maps a `200` to `Status::RangeUnsupported` at `:285` and `attempt` (`:~590`) drops the body unread; a drain instead reads the body in block-sized pieces and `write`s each to the descriptor the request carried, answering with the byte count. Require `Content-Length`: with none, answer `Status::NoContentLength` and write nothing. **Add no syscall to `src/fetch/src/confine.rs`** -- `write` (`:399`), `writev` (`:451`), `close` (`:402`) and `recvmsg` (`:393`) are already there, and the point of this design is that the policy does not move; if you find yourself needing one, stop and report it rather than adding it. Do rewrite the comment at `:397-399`, which currently says `write` is for "every diagnostic, one piece of a line at a time, on stderr" and will be false. The process must never `lseek` the descriptor or try to reopen it. A write that fails with `EFBIG`, or a `SIGXFSZ` that kills the process, is the privileged side's cap doing its job -- do not catch it, and do not try to report a partial drain as a success. Commit subject: "Drain a range-less body to a passed descriptor." |
| 12c | xhigh | opus | none | The privileged side, in `src/vmm/`. Add `--spool <DIRECTORY>` with clap to every subcommand that accepts a URL input (the set `src/vmm/src/fetch/scope.rs` already classifies as read-only image arguments), validating at parse time that the directory exists and is writable. Create the spool file as `instar-spool-<pid>-<random>.tmp` with `O_EXCL|O_NOFOLLOW` -- neither flag is used anywhere outside tests today, so this is new; `CreatedOutputFiles::open` (`src/vmm/src/created_files.rs:75-120`) is the shape to mirror but not the behaviour, because it deliberately accepts an existing file or symlink and this must not. Set `RLIMIT_FSIZE` in the child in `src/vmm/src/fetch/spawn.rs` beside the three hard limits at `:349-353`: zero without `--spool`, and with it the smaller of a fixed ceiling and the free space on the directory. Send the drain request with the descriptor, then `fstat` the finished file and compare with both the fetcher's reported count and the `Content-Length`; a mismatch is a failure, not a warning. Open the spooled file as a local `BackingStore` (`src/vmm/src/backing.rs:229-252`) and let everything downstream see a local input. Remove the file with a Drop-armed guard mirroring `EmptyOutputCleanup` (`src/vmm/src/main.rs:20450`). Finally, rewrite the refusal in `src/crates/fetch-protocol/src/client.rs:173-177`: it currently says `--spool` is something "instar does not have yet", and it will have it. Also lift the no-pin refusal when spooling (decision 7). Commit subject: "Spool a range-less source before the guest runs." |
| 12d | high | sonnet | none | Integration tests, in a new `tests/test_http_spool.py`, against the rig that already exists: `tests/helpers/range_server.py`'s `BEHAVIOUR_IGNORE_RANGE` (`:58`, `:268`) answers every GET with a `200` and the whole body, which is the server this phase is for. Cover: a convert of such a source succeeding with `--spool` and the output matching a local conversion of the same bytes; the same run without `--spool` still refused, with the sentence now naming the flag as available rather than absent; the spool file gone after a successful run and after a failed one; an object larger than the cap refused by a sentence that names the cap and not a crash; a server that sends no `Content-Length` refused by name; and `server.connections == 1`, which is phase 11's property and must survive. Read `tests/test_http_one_object.py` first -- it is the closest model, and `tests/base.py:747` documents `INSTAR_BINARY_PATH`. Add the module to `docs/testing/harness.md`, which a pre-commit hook requires. Classify every stestr run with `tools/ci/check-stestr-run.sh` and an explicit expected count; never read stestr's own totals block. Commit subject: "Test a spooled source end to end." |
| 12e | medium | sonnet | none | Documentation. `docs/remote-input.md` gains the whole-body source, what `--spool` does, where it writes, that the copy is the pin, and that a `SIGKILL` leaves the file behind. `docs/info.md:229-234` -- the refusal bullet -- must stop saying instar "does not have" the flag. `docs/crates/fetch-protocol.md:184` and `:233` gain the new message and status. The cost of `--spool` on `info` and `check` (decision 8) is stated where a user will meet it. No plan, phase, step or decision numbers in any of it. Commit subject: "Document whole-body sources and --spool." |

## Risks and mitigations

- **`SIGXFSZ` reported as a crash.** The cap works by killing the
  fetcher, and this project treats an unexpected fetcher death as a
  policy violation. If 12c does not distinguish them, an object one byte
  over the cap reads as "the fetcher violated its syscall policy".
  *Mitigation:* 12d has a test whose assertion is the sentence, not the
  exit code, and the management session reproduces it before committing
  12c.
- **A partial drain accepted as a whole one.** The failure that matters
  is a spool file that is short and is then parsed as if complete, which
  is a corrupt-image bug wearing a network's clothes. *Mitigation:*
  decision 6's three-way comparison -- the fetcher's count, the
  `Content-Length` and the privileged side's own `fstat` -- with the
  `fstat` as the authority, and a 12d case that truncates.
- **The confinement prose going stale while the policy does not.** The
  allowlist is a *measured* policy; its comments say what was measured.
  Bulk-writing a body through `write` adds no syscall but makes the
  comment beside it false. *Mitigation:* named in 12b's brief; the
  management session greps the comment before committing.
- **A spool directory on a filesystem that cannot hold the object.** The
  free-space check happens before the spawn and the object's real size
  arrives after it. *Mitigation:* the cap is the smaller of the two
  bounds, so the failure is the cap's named refusal rather than ENOSPC;
  the disk-full path still exists underneath for a filesystem that fills
  from elsewhere mid-drain.
- **Decision 1 being wrong about the boundary.** It is the one decision
  here a reviewer could reasonably reverse, and reversing it after 12b
  and 12c lands means rewriting both sides. *Mitigation:* it is the first
  back-brief gate, answered before any step runs.

## Definition of done

Each of these is a command or a check, not a claim.

1. `grep -rl 'does not have yet' src/ docs/ --exclude-dir=plans |
   xargs -r grep -l -- '--spool'` returns nothing: no file that mentions
   the flag still says instar lacks it. The phrase alone is not the
   criterion: it also matches a sentence about a socket the fetcher has
   not been handed yet (`src/fetch/src/main.rs:406`) and one about write
   paths instar lacks (`docs/snapshot.md:165`), and `docs/info.md:233-234`
   wraps it mid-sentence.
2. `grep -rn 'spool' src/ docs/ tests/ --include='*.rs' --include='*.md'
   --include='*.py' -i --exclude-dir=plans` shows the flag documented in
   `docs/remote-input.md` and `docs/info.md`, and no file still calling it
   absent.
3. `git diff develop...HEAD -- src/fetch/src/confine.rs` shows no added
   or removed `syscall(` line, and no `landlock_add_rule` anywhere in the
   tree.
4. `tests/test_http_spool.py` passes, and the no-`--spool` case still
   fails with a sentence naming the flag.
5. A convert of a range-less source with `--spool` produces an output
   whose SHA-256 equals that of a convert of the same bytes from a local
   file.
6. `server.connections == 1` is asserted in at least one spool test, and
   `tests/test_http_one_object.py` still passes unchanged.
7. No spool file remains in the spool directory after a successful run,
   a refused run, and a run that fails mid-drain -- asserted by listing
   the directory, not by reading the code.
8. `make test-rust` passes with no `test result: FAILED`, and `make lint`
   exits zero.
9. `pre-commit run --all-files` passes with no failures.
10. `grep -rniE 'phase 1[0-9]|decision [0-9]|step 12' src/ docs/ tests/
    --exclude-dir=plans` finds no reference this phase added.
11. `docs/testing/harness.md` lists `tests/test_http_spool.py`.
12. The master plan's phase 12 section contains none of the six
    corrected claims in their old form -- in particular no sentence
    saying the fetcher cannot write a file.

## Back brief

Three things need Mikal's answer before 12a runs.

1. **Decision 1, the reversal.** The master plan says the bytes must
   come back over the protocol because the fetcher cannot write a file.
   It can: `write`, `writev`, `close` and `recvmsg` are already in its
   allowlist, the Landlock ruleset is path-based and grants nothing, and
   `SCM_RIGHTS` passing is already how it receives its connection. The
   plan takes the descriptor route, which adds no syscall and no rule but
   does let a confined process append remote bytes to a file this side
   created. Protocol-carried bytes instead would cost a bulk-transfer
   opcode and one round trip per block. This is cheap to decide now and
   expensive to redo after 12b and 12c.
2. **The cap's ceiling, and whether `--spool` takes a directory.**
   Decisions 2 and 4 say the cap is `min(ceiling, free space)` with the
   ceiling a fixed number this phase picks, and that `--spool` requires a
   directory argument rather than defaulting to one. What should the
   ceiling be, and is a required argument the right call for the "says
   where it is writing" half of the promise?
3. **Decision 7, lifting the pinning refusal.** A spooled source makes
   one request, so the copy is the pin and the `ETag`/`Last-Modified`
   requirement has nothing left to protect. Agreed, or should `--spool`
   lift only the range refusal and leave a source with no validator
   refused?

## Execution notes

Implementation began 2026-12-19, Australia/Sydney.

**The back brief was answered before 12a ran, and every answer took the
plan's recommendation.** The descriptor route stands, so the fetcher
writes the spool file and no syscall or Landlock rule is added. The
`RLIMIT_FSIZE` ceiling is **16 GiB**, which was the one number the plan
left for Mikal: the cap is `min(16 GiB, free space on the spool
directory)`, and zero without `--spool`. `--spool` takes a required
directory argument with no default. Decision 7 stands, so `--spool`
lifts the no-validator refusal as well as the range refusal.

**12a's brief was widened after checking its premises.** Three things
the step table did not say turned out to be load-bearing, and were
added before the step ran:

- Adding a status at 15 moves `RESERVED_STATUS_FIRST` to 16 and
  `RESERVED_STATUS_LAST` to 15, and the prose explaining why an empty
  reserved range is kept rather than deleted has to be rewritten with
  them. Three tests walk those constants.
- Opcode 5 is the next free value because 2 and 3 are reserved for the
  flush and capacity-requery messages, and 4 is the reconnection
  exchange. The table named 5 without saying why, and a reader meeting
  1, 4, 5 will ask.
- Three parts of `wire.rs`'s module doc go stale: the layout table, the
  descriptor count in `# Descriptors`, and `# Where the messages live`,
  whose "the three that open a source further away than a file" cannot
  be fixed by bumping a number, because a drain opens nothing.

**`DrainRequest` puts its reserved `flags` beside the opcode rather than
last.** Every other message puts it last. A drain request carries only an
opcode and an id, so flags-last would mean either four bytes of implicit
padding, which the module doc forbids by name, or an explicit filler
field and a 24-byte header for 12 bytes of content. The field's own doc
says why.

**`make test-rust` was not denied.** It was refused twice during
planning with `[Undermining Oversight]`, and ran to exit 0 here on the
same tree and the same command. The denial is contextual rather than a
standing rule against the command.

**12b reached into the protocol crate, which its row did not foresee, and
the management session sanctioned it before the step ran.** Two things
the fetcher could not be taught without it:

- The serving loop could not see a descriptor at all. It received with a
  call that supplies no control buffer, so the kernel closed and
  discarded any `SCM_RIGHTS` as it delivered the datagram; a drain
  request would have arrived having lost its file and been answered
  `Unsupported`. The existing descriptor-aware receive was no
  substitute, because it ends on an oversized datagram where the loop
  must report one and refuse it by id. A fetcher exiting unexpectedly is
  read as a policy violation here, so that was not an acceptable trade.
  The crate now has one `recvmsg` behind both calls, differing only in
  what they do with an oversized datagram.
- A range-less source is refused when it is opened, so the fetcher never
  reached a drainable source and had no way to know a drain was coming.
  An open request now carries a bit saying so, in the field the message
  reserved for exactly this, and that one bit lifts both the range
  refusal and the no-validator refusal.

**A file-backed fetcher keeps the plain receive, and that is the
confinement deciding rather than an oversight.** Its measured syscall
list has no `recvmsg`, only `recvfrom`, because no message it can be
sent carries anything but a header. A uniform loop broke two end-to-end
tests under seccomp. The syscall was not added: `serve` picks the
receive from the backend. A descriptor sent to a file fetcher is closed
by the kernel on delivery and could not be used if it survived, which is
a narrower outcome than any check in the loop could produce.

**`tools/source-size-baseline` is raised for
`src/fetch/src/remote/tests.rs`, 1628 to 1835.** The ratchet only
lowers, so a raise is deliberate. The 207 lines are nine drain cases
sharing the windowed tests' server rig; the clean alternative is
extracting that rig into a module of its own, which is a 330-line move
that would bury the step's actual change. Left as future tidying rather
than done here. The figure was checked against `wc -l`, not predicted.

**12c reversed half of decision 2, and the decision is corrected above
rather than only noted here.** `RLIMIT_FSIZE` is not set at all when
there is no spool file. The reasoning is in the decision; what matters
for the record is that the plan asserted the fetcher writes no regular
file while `spawn.rs:183` already said the opposite, and nobody caught it
until a step tried to build on it.

**The cap and the deadline came out at `min(16 GiB, free space)` and
16444 seconds.** The deadline is 60 seconds plus the cap divided by a
1 MiB/s floor, which is four and a half hours at the ceiling and less
whenever free space binds. It bounds an honest slow transfer; a server
that has gone quiet is caught by the fetcher's own per-read deadline
long before this.

**An object over the cap is refused before the pour starts, by comparing
`Content-Length` with the cap.** The kernel's `SIGXFSZ` path remains as
the backstop for a server that sends more than it declared, and the
sentence for it names the cap, the directory and the declared size and
says plainly that the limit stopped the fetcher rather than anything
being wrong with it. That was the phase's first named risk, and the
ordinary case now never reaches the kernel's enforcement at all.

**The spool file is opened once and that descriptor does everything.**
The pour, the `fstat` and the guest's reads all go through it rather
than through a second open of the path, so what is measured and what is
read are the file this run created and not whatever the name resolves to
later. The plan did not ask for that and it closes a real window.

**`tools/source-size-baseline` gains two entries and raises two**, all
measured with `wc -l`: `client.rs` at 1694 and `fetch/connect.rs` at
1523 both crossed the threshold at which the ratchet starts tracking a
file, `backing.rs` went 2638 to 2800 and `main.rs` 31624 to 31887; the baseline is the authority.

**Three things 12b settled that 12c depends on.** The drain pours the
body of the *opening* request, so there is exactly one request on one
connection. A source that states no length opens with a capacity of
zero and the drain answers `NoContentLength`, writing nothing. And --
the one that changes 12c's work -- **the privileged side's 60-second
reply timeout does not fit a drain.** `DEFAULT_REPLY_TIMEOUT` is set as
`SO_RCVTIMEO` on the client socket, and a multi-gigabyte body cannot be
poured inside it, so the drain exchange needs a deadline of its own
rather than the one every other reply gets.

**12d extended the shared server rig rather than building its own.**
`tests/helpers/range_server.py` gains four behaviours -- a range-less
server with no validator, one that states no length, one that declares
the whole length and sends half, and one that declares a tebibyte and
sends nothing. The change is additive: every existing behaviour constant
takes the same path it did before. Six other modules use that rig, so
all six were re-run rather than reasoned about: 90 tests, classified by
`tools/ci/check-stestr-run.sh` as `90 of 90 executed, 0 skipped, no
worker lost`. The new module's own 8 were classified the same way.

**The `SIGXFSZ` backstop is covered at the unit level and not end to
end.** `reaped_fetcher_note` is driven with a real `SIGXFSZ` exit status
and its sentence asserted (`src/vmm/src/fetch/mod.rs:1116`), so the
signal-to-sentence mapping cannot regress silently. What no test
reaches is the whole path: it needs a server that sends more than it
declared *and* a cap low enough to bind, and the cap is
`min(16 GiB, free space)` on filesystems here with hundreds of gigabytes
free. A filesystem small enough would need root to mount. Four
integration tests assert the complementary property -- that an ordinary
over-cap refusal, a truncated transfer and a missing length are never
reported as a fetcher death -- which is the direction the risk actually
runs.

**`--spool` copies whatever the server can do, and Mikal confirmed that
is the behaviour to keep.** 12e found the flag's help text promising
something narrower -- "whose server cannot serve byte ranges" -- while
`input.rs` spools every URL the flag is given with. The management
session first judged the conditional reading to be impossible without a
second connection, which was wrong: the bit could have meant permission
rather than instruction, with the fetcher asking for a range, reading
windows on a `206` and asking for the descriptor only on a `200`, all on
one connection. Both are buildable, so it was a genuine fork and went to
Mikal, who chose to keep the instruction semantics and fix the wording.
The help text now says the copy is made whatever the server can do, and
the documentation says to pass the flag for a source that needs it rather
than for every source.

**A spooled copy does not escape the other refusals, and the
documentation now says so.** 12e left this unchecked. The refusals for a
backing file, an external data file and a VMDK descriptor sit in the
caller of `open_info_input`, so they read the copy's bytes exactly as
they read a windowed source's. The reasoning in the message is now
slightly loose for this one case -- the copy *has* a directory, where the
URL had none -- but it is instar's own temporary one rather than the
image's origin, so resolving a sibling against it would find the wrong
object or nothing, and refusing stays right.

**The phase 11 follow-up defect listed under *Future work* has moved.**
It is no longer waiting: it is pull request #1129, which carries the
fix, a reproducer for the parse-then-fail conjunction, and a restructure
that put the check where a test can guard it.

## Future work

- **A chunked-transfer decoder**, which would let a server with no
  `Content-Length` be spooled. Out of scope above; the refusal names it.
- **A `--spool` that only copies when the server makes it necessary.**
  The flag is an instruction today: it copies every URL it is given. The
  alternative is permission -- ask for a range, read windows on a `206`,
  and ask for the spool descriptor only on a `200` -- which costs a
  protocol round trip and lazy creation of the spool file but no second
  connection. Mikal chose the instruction semantics for this phase. If
  this is built later it wants its own flag rather than a change of
  meaning for this one.
- **An end-to-end test for the `SIGXFSZ` backstop.** The classification
  is unit-tested; the whole path needs a server that sends more than it
  declared and a cap low enough to bind, which needs a filesystem small
  enough to mount as root.
- **Extracting the windowed tests' server rig** out of
  `src/fetch/src/remote/tests.rs`, so that drain cases and window cases
  do not share one file the ratchet has to be raised for.
- **The phase 11 follow-up defect**, now pull request #1129 and no
  longer outstanding. `execute_info_operation_on` in
  `src/vmm/src/main.rs` did not consult `device_set.io_error_for(true)`
  on its success path, so a probe that parsed a header but whose read
  then failed handed the operation a backing store whose fetch client is
  finished -- `src/crates/fetch-protocol/src/client.rs:237` and `:1306`
  record that a failed exchange ends the client rather than leaving it
  usable. The window was phase 11's and reached `develop`.
- **An address-space or processor-time bound on the fetcher.**
  `RLIMIT_AS` and `RLIMIT_CPU` appear nowhere in `src/`; this phase adds
  `RLIMIT_FSIZE` and leaves those two where the master plan's future work
  already has them.
