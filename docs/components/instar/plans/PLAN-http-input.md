# Streaming image input over HTTP and HTTPS

## Status: Complete

## Prompt

Before responding to questions or discussion points in this
document, explore the instar codebase thoroughly. Read relevant
source files, understand existing patterns (VMM structure, guest
operation layout, shared crate conventions, call table ABI,
format parsing, test infrastructure), and ground your answers in
what the code actually does today. Do not speculate about the
codebase when you could read it instead. Where a question touches
on external concepts (QCOW2, VMDK, VHD/VHDX, LUKS, KVM, virtio,
disk image formats), research as needed to give a confident
answer. Flag any uncertainty explicitly rather than guessing.

Consult `ARCHITECTURE.md` for the overall system structure
(host VMM, KVM guest, call table, device emulation).
Consult `AGENTS.md` for build commands, project conventions,
code organisation, and the security model summary. Consult
`docs/` for format-specific documentation (`docs/qcow2/`,
`docs/raw/`, etc.) and `docs/commentary/` for architectural
decisions and design rationale.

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

instar takes every input as a local path. The host opens the file,
exposes it to the guest as a virtio-block device, and never looks
inside it; the guest parses the format. Nothing in that design
assumes the bytes come from a filesystem, and the code that would
have to change is small and already in one place.

**The I/O boundary.** `src/vmm/src/backing.rs` holds `BackingStore`:
a `File`, a capacity, and `read_at(offset, &mut [u8])` / `write_at`
/ `sync` / `size`. Every device is built on it -- 36 construction
sites and 26 `VirtioBlockDevice::new` calls -- and every one of them
already addresses bytes by offset. A second backing kind with the
same methods is invisible above `open()`.

**No network, and nothing to build a partition from.** The VMM's
dependencies are kvm-ioctls, kvm-bindings, vm-memory, virtio-queue,
virtio-bindings, vmm-sys-util, clap, libc, log, env_logger,
guest-protocol, shared, the format crates, toml, dirs, serde and
rand. There is no HTTP client, no TLS stack and no URL parser in the
process that holds `/dev/kvm`. There is also no privilege-separation
machinery: the VMM never forks a helper (`version.rs` shells out to
`qemu-img --version`, and that is all), installs no seccomp filter,
applies no Landlock ruleset, and sets no rlimits.

**What the guest actually reads.** Measured with `strace` on the
prebuilt binary running `convert -O raw`, counting reads on the
input descriptor:

| Source | Input reads | Pattern |
|--------|-------------|---------|
| 8 MiB qcow2 written by `qemu-img convert` | 131 x 64 KiB | offsets strictly ascending |
| 8 MiB qcow2, ten clusters written out of order | 13 x 64 KiB | `0 196608 262144 393216 655360 917504 524288 786432 589824 851968 458752 720896 327680` |

Three things follow. Requests are 64 KiB, because convert's
`--sector-size` defaults to 65536. Unallocated regions are never
read, so a sparse source costs only its allocated clusters. And the
order is whatever the image's own metadata dictates, including
backward jumps, which the host cannot predict because the host does
not parse the format -- that is the security model, not an
oversight. A path can still issue 512-byte requests -- an explicit
`--sector-size 512` does, and so does issue #860's `create` output
path -- but the second cannot reach a remote input, so a remote
backing store serves sub-block reads out of a cache of 64 KiB blocks
rather than being driven by them.

**The guest does not block on I/O; it spins.**
`src/core/src/virtio.rs` `do_request` submits one request, polls the
used ring for `MAX_WAIT_ITERATIONS = 100_000_000` iterations of
`spin_loop()`, and calls `send_error("timeout", ...)` if the count
runs out. Measured on this host, 100M `pause` instructions take
1.3 s. The budget is counted in iterations, not time, so a
descheduled vCPU does not consume it; what consumes it is the host
taking longer than that to answer one read. Queue depth is one.

**Unix-socket limits, measured here.** `net.core.wmem_max` is
212992, so a `SOCK_SEQPACKET` socketpair's `SO_SNDBUF` saturates at
425984 however much is requested: a single 256 KiB datagram sends,
and a single 1 MiB datagram fails. So a design that carries a block
of image data in one datagram is capped at 425952 bytes here once a
side asks for the buffer, and at 212960 if it does not -- the kernel
clamps a request to `wmem_max` and then doubles it, so neither
figure follows from the sysctl by inspection, and both move if the
user lowers it. Phase 2 measured this precisely; see open question 2,
which this paragraph used to contradict by splitting the difference
at "near 256 KiB".

**What the host already reads for itself.** Backing-chain discovery
(`src/vmm/src/chain.rs`) runs the sandboxed info operation once per
chain level, and checks each discovered path against an allowlist
(`get_backing_allowlist`, default `$IMAGE_DIR`) before touching the
filesystem. Mutating operations probe the target on the host with
plain `std::fs` before launch: `probe_resize_target`,
`probe_amend_target`, `probe_bitmap_target`,
`probe_rebase_target`. Configuration layers `/etc/instar/config`
then `~/.config/instar/config`, and the allowlist is settable in
both, so the user-writable file can widen the system one.

**Confinement available, measured on this host.** Landlock is
compiled in and present in the active LSM list, unprivileged user
namespaces are enabled (`max_user_namespaces` 114274), and
`/dev/fuse`, `fusermount3`, `bwrap` and `curl` all exist. Kernel
6.12 carries Landlock ABI v4 or later, which restricts `connect` by
TCP port as well as filesystem access. None of this is portable
across the distro matrix, so what the running kernel refuses has to
be reported rather than assumed.

## Mission and problem statement

Let read-only operations take an `https://` input, start work before
the transfer finishes, and fetch only the bytes the image's own
metadata asks for -- without putting a line of network, TLS or URL
code in the process that holds `/dev/kvm`.

**Why this is not just a download.** Spooling first already works
and needs no code: `curl -o image.qcow2 ... && instar convert ...`.
This feature earns its place only through the two things spooling
cannot do -- starting work immediately, and never transferring what
is not read. The fragmented measurement above would move 900 KiB
instead of 8 MiB.

**Why the buffer is the easy part.** A bounded block cache over
range requests is about a day's work. Three other things are not.

1. *The guest's wait is a fixed spin budget.* A cache miss that
   takes longer than about 1.3 s -- a TLS handshake, a cold origin,
   a 429 -- is reported by the guest as a hard I/O failure rather
   than retried. Nothing downstream can be made reliable until the
   guest waits properly.
2. *Latency is serialised.* Queue depth is one and the guest blocks
   per request, so 10 GiB at 64 KiB is about 164,000 sequential
   round trips: thirteen minutes of pure waiting at 5 ms each. The
   host has to fetch ahead of the guest, which means the cache must
   usually hit and each HTTP fetch must bring back more than the one
   block being asked for.
3. *Posture.* An HTTP client in the VMM puts a response parser, a
   redirect follower, a DNS resolver and a TLS stack inside the
   process that holds `/dev/kvm` -- and holds the invoking user's
   entire ambient authority, which running as a non-root user does
   not reduce. Half the objection is supply chain rather than
   memory safety: `reqwest` pulls tokio and several hundred crates
   into a binary whose dependency list is fifteen lines long and
   whose `.deb` and `.rpm` dependencies are generated from it.

**The argument that makes a cheap partition sufficient.** instar
already assumes its input bytes are hostile; that is what the
sandbox is for. A fetcher confined so that it can do nothing but
return bytes therefore degrades, when compromised, to *the attacker
controls the image* -- the baseline assumption, already handled. The
fetcher does not need to be trusted, so it does not need to be a
guest. It needs to be unable to do anything else.

**Shape.** A separate `instar-fetch` process holds every line of
network code. It is started before the VMM opens `/dev/kvm`, so it
never inherits that descriptor; it is given one socket and no other
capability; and it is confined with Landlock, seccomp, namespaces
and rlimits as far as the running kernel allows, saying so when the
kernel allows less. The VMM speaks a fixed-layout,
offset-addressed byte protocol to it and parses nothing else.

**Out of scope.** Remote output; any in-place mutation over the
network; authentication; remote backing-file references; and
protocols other than HTTP and HTTPS. Each is refused by name rather
than left to fail obscurely.

## Open questions

All nine are resolved. Question 5 was settled by measurement on
2026-11-18; the operator settled the other eight the same day,
taking the planner's recommendation in every case. Each question
keeps the reasoning that was offered for it, which is now the
rationale of record rather than an argument for a decision still to
be made -- a reviewer asking "why a framed protocol and not a
virtqueue?" should find the answer here, along with what was
rejected and on what grounds. Nothing in the phase table is waiting
on a decision; phase 2 can be planned as written.

A decision recorded here is not immovable. Questions 2 and 4 are
the two most likely to be revisited by measurement -- the datagram
ceiling and block size against phase 6's round-trip counts, and the
HTTP client if `ureq` turns out to want something the fetcher cannot
give it -- and both say so in their own text.

1. **A virtio-derived protocol over the socket, or a plain framed
   one?** *Resolved 2026-11-18: a plain framed protocol that borrows
   virtio-blk's model and not its mechanism.*

   *What virtio-blk is for does not survive the move.* A descriptor
   is a guest-physical address and a length; the ring lives in
   memory both sides map; the doorbell and the used ring exist so
   that neither side has to copy. Over a Unix socket none of that
   exists. Transliterating the structures keeps the awkward half --
   sector addressing, a status byte in its own descriptor, `F_NEXT`
   chains -- and loses the entire point.

   *Shared memory could be reintroduced, and should not be.*
   `SCM_RIGHTS` passes a `memfd` and an eventfd over the socket;
   `ioevent.rs` already does eventfd notification and `virtio-queue`
   already implements rings over `vm-memory`, so a real virtqueue
   between the VMM and the fetcher would work. It is the version
   that deserves the name, and it is still the wrong answer: it
   hands the untrusted fetcher a writable mapping shared with the
   privileged process, and whoever controls the ring controls
   indices the VMM dereferences. That is precisely the
   memory-corruption channel the partition exists to remove.
   Defending it means writing adversarial-ring validation in
   privileged code -- the same class of work as the existing virtio
   boundary audit -- to save a copy that is noise: 256 KiB of
   `memcpy` is tens of microseconds against tens of milliseconds of
   network.

   *The asymmetry that decides it.* The payload is bytes already
   assumed hostile, so copying them costs only cycles. Control
   structures are not hostile-tolerant. Pay the copy, give the
   fetcher one socket and no shared memory. Phase 10's survey
   measured the limit of that claim: the fetcher still holds four
   descriptors across the `exec` and receives the connected network
   socket afterwards, so `docs/security.md` states what it holds --
   one socket to one pinned address, and no other capability that
   matters -- rather than calling the partition total.

   *What is worth borrowing.* The model: capacity discovered at
   init, offset-addressed reads, a typed status rather than a bare
   errno, an explicit flush -- and, from the used ring,
   **out-of-order completion**. A request id with several requests
   outstanding was meant to let the fetcher prefetch without shared
   memory, and it is the one piece of virtqueue thinking the stream
   protocol genuinely needs on the wire. *Corrected by phase 6's
   survey, 2026-12-09:* the fetcher cannot use it, because it has one
   connection, no thread and no `poll`, and the VMM client sends one
   request at a time in any case; readahead is done inside the
   fetcher instead, so the ids are carried and not exercised.

   *This shape is NBD, and we should still not speak NBD.* NBD is
   offset-addressed reads over a socket with request handles and
   out-of-order replies, and `nbdkit`'s curl plugin is an
   off-the-shelf implementation of nearly this whole feature.
   Speaking real NBD means parsing a negotiated protocol with
   option haggling and structured replies from an untrusted peer in
   the privileged process, which is a far larger surface than the
   few fixed-size headers here. Steal the shape; do not link the
   protocol. Phase 2's plan should record the comparison, because a
   reviewer will ask.

   *And not protobuf, unlike `guest-protocol`.* That crate uses
   micropb because the guest's serial channel carries
   variable-shape result messages. This channel carries fixed-size
   headers and raw bytes, so it should be `#[repr(C)]` headers with
   explicit bounds checks and no serialisation library at all. It is
   the only new untrusted parse in the privileged process and it
   should be small enough to fuzz exhaustively.

2. **`SOCK_SEQPACKET` or `SOCK_STREAM`, and what block size?**
   *Resolved 2026-11-18: `SOCK_SEQPACKET`, 64 KiB default, 256 KiB
   ceiling negotiated at init.* SEQPACKET makes message boundaries
   the kernel's problem, which removes framing desynchronisation
   from the privileged parser entirely. 64 KiB matches the guest's
   own request size, and readahead happens inside the fetcher, below
   the protocol, by fetching more over HTTP than the block being
   answered.

   *Corrected by phase 2's survey, 2026-11-19.* This question
   originally said that "the measured `wmem_max` of 212992 caps a
   single datagram near 256 KiB here". It does not, in either
   direction. A fresh `SOCK_SEQPACKET` socketpair on this host gets
   `SO_SNDBUF` 212992 and caps a datagram at 212960 bytes, which is
   208 KiB and below 256 KiB; after an explicit
   `setsockopt(SO_SNDBUF, ...)` the kernel clamps the request to
   `wmem_max` and then doubles it, giving 425984 and a 425952-byte
   ceiling, which is 416 KiB and above it. Neither number follows
   from the sysctl by inspection, so phase 2 negotiates from the
   `SO_SNDBUF` the kernel actually granted on each side rather than
   from any sysctl, and 64 KiB is the default because it is the only
   size that fits everywhere without asking for anything. If phase
   6's measurement shows round-trip count
   dominating, phase 6 revisits it -- `SOCK_STREAM` with fixed
   headers, or scatter-gather across several datagrams -- rather
   than phase 2 guessing now.

   *Added by phase 6's survey, 2026-12-09.* The 256 KiB ceiling is
   not always allocatable: phase 2 saw a 416 KiB datagram fail with
   `ENOBUFS` once on a fragmented host, because it needs an order-7
   allocation and `/proc/buddyinfo` showed no free order-7 block.
   That is a further reason the negotiated block stays at the 64 KiB
   default, which fits everywhere without asking for anything.

3. **Where do the cache and the readahead live?**
   *Resolved 2026-11-18: in the fetcher.* The VMM's `read_at` stays
   one round trip, and the fetcher owns the block cache, the
   coalescing of repeated and overlapping 64 KiB requests, and the
   readahead, fetching more over HTTP than the block being answered
   without the VMM knowing. A
   compromised fetcher serving stale or wrong cached bytes is still
   only serving wrong bytes. Putting the cache in the VMM would mean
   the privileged process holding and indexing attacker-influenced
   data and scheduling the prefetch, which is more privileged code
   for no gain. Consequence: the VMM's memory does not grow, and any
   `--cache-size` control is a fetcher argument.

   *Corrected by phase 6's survey, 2026-12-09.* This answer said the
   readahead would be asynchronous and would overlap HTTP requests.
   That cannot be built, for three independent reasons: the fetcher
   cannot create a thread, it cannot multiplex without `poll`,
   `epoll`, `select` or `fcntl`, and it cannot open a second
   connection. Readahead is therefore synchronous and happens inside
   one HTTP request: on sequential access the fetcher asks for a
   window of consecutive blocks and answers the following reads from
   the cache. The place the cache lives is unchanged.

4. **What implements HTTP inside the fetcher?**
   *Resolved 2026-11-18: `ureq` with `rustls`, in the fetcher's own
   crate, never a dependency of the VMM binary.* It is blocking,
   which would suit a fetcher with a thread per outstanding request
   -- though no such fetcher can exist, because phase 4's
   `RLIMIT_NPROC` 0 forbids threads outright and phase 6 therefore
   keeps the fetcher single-threaded; it does not pull
   tokio; and rustls keeps the protocol state machine in memory-safe
   Rust, so the residual risk is low even before confinement.

   *Corrected 2026-12-05 by phase 5's survey.* This answer said
   rustls is "pure Rust" and that "a C TLS stack would show up in
   the package metadata, and rustls will not". That is wrong.
   rustls' built-in crypto providers are `aws-lc-rs`, the default,
   which also wants `cmake` at build time, and `ring` behind a crate
   feature; both wrap C and assembly. A pure-Rust provider exists
   only as the third-party `rustls-rustcrypto`, whose own project
   calls its performance inferior to ring's, and from rustls 0.24 the
   providers moved out into separate crates. The conclusion survives
   for a better reason than the one written here: the C lands in the
   *fetcher's* package, behind a deny-all Landlock ruleset and a
   syscall allowlist, and never in `instar`. Phase 5 therefore picks
   the provider deliberately and records what it costs -- including
   whether the release image has `cmake` -- rather than relying on
   there being no C to find. `cargo deb`'s `$auto` and
   `generate-rpm`'s `auto-req` still scan the packaged binaries, so
   the package metadata is worth reading after the choice.
   Phase 5's plan should record the rejected alternatives: `reqwest`
   (tokio and hundreds of crates, which still have to be audited and
   packaged even though the VMM does not link them); `libcurl` (C in
   the fetcher, but mature and distro-patched -- the reasonable
   second choice); and exec'ing `curl --range` per block (zero HTTP
   code anywhere in instar and the most auditable of all, but one
   process per cache fill, which the operator has ruled out as the
   primary design).

   *Measured 2026-12-05 by phase 5, which settles the provider.*
   **`ring`, through ureq's own `rustls` feature.** The premise this
   was going to be decided on turned out to be false: the release
   image has no `cmake`, but `aws-lc-sys` builds anyway through its
   own `cc`-based builder, 393 object files and no `CMakeCache.txt`,
   so `make instar` succeeds with either provider. The reason to keep
   `ring` is better than build tooling, and it is about the half of
   the partition an attacker is working on. `ring`'s native code
   references **one** libc symbol, `memset`. `aws-lc`'s references
   `socket`, `connect`, `getaddrinfo`, `open`, `read`, the
   `pthread_*` family and the stdio family, in BIO, socket and file
   helpers the TLS path never calls -- unreachable, but resident
   gadgets in the address space of the process that is deliberately
   denied exactly those calls. The syscall filter still stops the
   call, so this is defence in depth and not a hole; it is simply
   free not to have them there. Also worth recording because the
   question reads as though it were not so: **`ring` is already
   ureq's default**, so nothing had to be steered away from
   `aws-lc-rs`. The glibc floor of the built `instar-fetch` is
   unchanged, which follows from the release image being
   `debian:bullseye`, whose own glibc is 2.31.

5. **Does the spin budget already cause the kasm `test_convert`
   flake?** *Resolved 2026-11-18 by measurement: the mechanism is
   real, it explains one of the cluster's two messages, and the
   other was already fixed.* Injecting a single delayed `read` with
   `strace -e inject=read:delay_enter=...` into a release build of
   `develop` makes the guest declare
   `error op=timeout device=... status=57005` once the host takes
   longer than somewhere between 0.5 s and 1.0 s to answer one
   request, against the 1.3 s the budget measures on an idle host.
   It fires on output writes as well as input reads, because both
   go through the same `do_request`. `convert` then reports
   `Error: "convert operation failed"` with exit 1, says nothing
   about I/O unless `--verbose` is passed, and leaves a truncated
   output file behind -- 524288 bytes of an 8388608-byte conversion.
   That is the cluster's first message. `compare` handles the same
   timeout correctly: "compare: reading the second image, ref.raw,
   failed at virtual offset 327680 (0x50000); the images were not
   compared", exit 4, which is qemu-img's read-error code. So the
   cluster's other message, "Content mismatch at offset 0!", is not
   this. It was issue #807, fixed on 2026-11-12 by 360bfdf4: a
   pre-fix binary reproduces it under the same injection and a
   current one does not, which also means flake observations
   recorded before that date should not be assumed still live.
   Phase 1 therefore starts from a reproduction rather than a
   hypothesis, and carries two defects worth fixing with no network
   in sight: the budget itself (#923), and convert's silence about
   an I/O failure (#924).

6. **A server with no `Range` support: refuse, or spool?**
   *Resolved 2026-11-18: refuse by name, with `--spool` as an
   explicit opt-in that says what it is doing and where it is
   writing.* Silently spooling turns a streaming operation into a
   full download plus a disk write, which is what the user would
   have chosen `curl` for. Note the asymmetry: `Accept-Ranges` is
   advisory, so the only reliable probe is a ranged request checked
   for `206`, which phase 5 does once at open.

7. **Credentials.** *Resolved 2026-11-18: none in v1.* A URL
   containing userinfo is refused; no `.netrc`, no bearer token, no
   `--header`. The fetcher then never holds a secret, which is one
   fewer thing a compromise can take. Signed URLs carry their
   credential in the query string and work anyway, covering most
   object-store cases -- but they must then be kept out of verbose
   output and out of error strings, which phase 8 owns.

8. **How is the fetcher found and packaged?** *Resolved 2026-11-18:
   the same pattern as the guest `.bin` files* -- probe the
   executable's own directory first for developer builds, then
   `/usr/lib/instar/`. It is a workspace binary built by `make
   instar` and added to the `.deb` and `.rpm` asset lists at mode
   755.

9. **Remote output, and remote backing files.**
   *Resolved 2026-11-18: both out of scope, and both refused by
   name.* Output stays local because every writer seeks backwards.
   Backing files stay local as policy rather than as a limitation:
   an image-supplied URL is attacker-controlled data, and following
   one is server-side request forgery from a process the attacker is
   trying to reach. The only URL instar ever fetches is the one on
   the command line. Phase 7 enforces it; phase 10 writes it down.

## Execution

<!-- shared-block: plan-push-audit-phase v5 -->
Push audit phase (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-push-audit-phase.md`):

- Every master plan ends with a phase that runs the repository's
  `PUSH-AUDIT.md` over the whole plan's work. It is the last row of
  the Execution table and it is not optional. The rule binds every
  plan that carries the phase, which is decidable from the plan file
  alone: a plan that is already `Complete`, `Abandoned` or
  `Superseded` and does not carry the phase is not reopened to
  acquire one, and a plan that has the phase runs it even if it
  reaches `Complete` before the phase does.
- That phase audits the accumulated diff of every phase in the plan
  against the default branch, not the diff of the last phase alone.
  Auditing one phase at a time would miss what the phases did to
  each other -- the duplicated helper that only exists once phases
  three and six have both landed, the doc page that phase two made
  wrong and phase five never revisited.
- Once the plan's phases have merged, a diff against the default
  branch is empty and would read as a clean audit. The range is not
  reliably derivable after the fact either: unrelated work lands on
  the default branch between phases, so anything anchored on "since
  the plan file appeared" is far too wide. It has to be recorded. As
  each phase lands, what put it on the default branch goes into the
  plan: the merge commit of its pull request, whose diff against its
  first parent is the whole of what landed, or -- where the phase
  landed directly -- every commit of the phase, or its `first..last`
  range. A single commit is only ever enough when it is a merge
  commit. `first..last` is the label, not the range to diff: `A..B`
  excludes `A`, so a direct landing is read as `<first>^..<last>`.
  Drop the caret and the first commit of the phase falls out of the
  diff silently, which is where a version bump or a column addition
  tends to live.
- Where the Execution phases are a table, that record is a `Merged`
  column, added last so that a row which omits it still reaches
  `Status`; where they are prose sections it is a `Merged:` line in
  the phase's own section. The `Status` column keeps its single
  vocabulary term and nothing else (see `plan-status-vocabulary`).
  A phase that landed in another repository records `<repo> <sha>
  (#pr)` and is audited against that repository's default branch, as
  part of the pull request that lands it; the plan's own push-audit
  phase cites that audit rather than re-running it.
- Phases that landed before the plan started recording them are
  reconstructed rather than left blank. Recover what you can from
  `gh pr list --state merged` and `git rev-list --first-parent`, and
  say in the plan that the range was reconstructed. Do not trust a
  path-filtered `git log` on its own: it lists the commits that
  touched a path without saying which arrived directly and which
  arrived inside a pull request, and recording a commit that came in
  under a merge audits one commit of that pull request rather than
  the pull request. A reconstructed record may be a summary table in
  the audit phase's own section rather than a column or a line in
  the Execution table, which keeps retrospective archaeology out of
  a table that tracks live status. Where a phase accreted over
  months of unrelated commits and no range is recoverable, say that
  instead and name the paths the audit read -- an audit that says
  what it could not scope is a result; one that silently audits
  nothing is not.
- Findings land as their own pull request against the default
  branch, and the plan is not complete until they are resolved or
  explicitly declined in writing. A finding that is declined says
  why, in the plan, where the next reader will find it.
- Where the audit finds nothing, record that in the plan in one
  sentence. It is a real result, and a run of them is the evidence
  for making the phase conditional rather than mandatory.
- A repository with no `PUSH-AUDIT.md` still carries the phase, and
  the phase says that the runbook does not exist yet and what was
  done instead. Silently omitting it is what let the audit go
  untriggered for as long as it did. What is done instead is at
  least the checklist below, applied to the recorded ranges: it is
  a floor, not a substitute for a runbook, and a plan adds the
  questions its own repository's blast radius raises. Each item
  gets a verdict, or a sentence saying why it does not apply.
  Do not borrow another repository's runbook instead: a runbook is
  written for one repository's blast radius.
  1. Every recorded landing takes one of the forms above: a merge
     commit with two parents, whose diff is read against its first
     parent; every commit of a direct landing, or its `first..last`
     range read as `<first>^..<last>`; a landing in another
     repository, whose own audit is cited; or a statement that no
     range is recoverable, naming the paths the audit read.
  2. Anything the diff added that runs unattended -- cron, a timer,
     a scheduled workflow, a self-update -- reports its own failure
     somewhere a human sees, or is named as not doing so.
  3. No secret or token entered any repository, and no private
     hostname or IP address entered a repository more public than
     the one it came from.
  4. Anything the diff removed or renamed has no consumer left,
     checked by grep across every repository that could consume it
     rather than by assumption, with the greps stated.
  5. Where the repository publishes something -- an image, a
     release, a package -- a broken change fails closed: one that
     publishes nothing is recoverable, one that publishes something
     wrong is not.
<!-- shared-block-end -->

The phase order is chosen so that the two hard problems are solved
before the easy one is attempted. Phase 1 is first because nothing
downstream is reliable while the guest reports a slow read as a
failure, and because it is worth landing on its own merits. Phases 2
to 4 then build and confine the whole process boundary with no
network code anywhere in the tree, so that the protocol and the
sandbox are exercised where a failure cannot be blamed on a server;
they also leave a `file://` backend behind, which is the oracle
every later phase tests against. HTTP arrives only at phase 5, once
there is a confined process to put it in.

| Phase | Plan | Status | Merged |
|-------|------|--------|--------|
| 1. Guest I/O wait | [PLAN-http-input-phase-01-guest-wait.md](/components/instar/plans/PLAN-http-input-phase-01-guest-wait/) | Complete | a8387ffe |
| 2. Fetch protocol and a file-backed fetcher | [PLAN-http-input-phase-02-protocol.md](/components/instar/plans/PLAN-http-input-phase-02-protocol/) | Complete | 49d6b9b9 |
| 3. Remote backing store | [PLAN-http-input-phase-03-backing.md](/components/instar/plans/PLAN-http-input-phase-03-backing/) | Complete | c43b08f1 |
| 4. Confinement | [PLAN-http-input-phase-04-confinement.md](/components/instar/plans/PLAN-http-input-phase-04-confinement/) | Complete | ea619ceb |
| 5. HTTP backend | [PLAN-http-input-phase-05-http.md](/components/instar/plans/PLAN-http-input-phase-05-http/) | Complete | ebad6a89 |
| 6. Cache and prefetch | [PLAN-http-input-phase-06-prefetch.md](/components/instar/plans/PLAN-http-input-phase-06-prefetch/) | Complete | 4e579ebd, df33a60a |
| 7. Operation scope and the refusal policy | [PLAN-http-input-phase-07-scope.md](/components/instar/plans/PLAN-http-input-phase-07-scope/) | Complete | 6f47a250 |
| 8. Failure semantics and UX | [PLAN-http-input-phase-08-failures.md](/components/instar/plans/PLAN-http-input-phase-08-failures/) | Complete | 1159aa5a |
| 9. Tests and fuzzing | [PLAN-http-input-phase-09-tests.md](/components/instar/plans/PLAN-http-input-phase-09-tests/) | Complete | 57210d82, 98c5a483 |
| 10. Documentation and threat model | [PLAN-http-input-phase-10-docs.md](/components/instar/plans/PLAN-http-input-phase-10-docs/) | Complete | 17ee09e4 |
| 11. Chain fetcher reuse | [PLAN-http-input-phase-11-reuse.md](/components/instar/plans/PLAN-http-input-phase-11-reuse/) | Complete | 669488f6 |
| 12. Whole-body sources and `--spool` | [PLAN-http-input-phase-12-spool.md](/components/instar/plans/PLAN-http-input-phase-12-spool/) | Complete | 7f9264da |
| 13. Push audit | [PLAN-http-input-phase-13-push-audit.md](/components/instar/plans/PLAN-http-input-phase-13-push-audit/) | Complete | e3b164c1 |

A `Merged` cell naming more than one commit means the phase landed in
more than one pull request, and the push audit reads every commit it
names. Phase 6 has two: `4e579ebd` is the phase itself (#1073), and
`df33a60a` is #1076, a follow-up that corrected documentation claims
the phase's own review had questioned. The follow-up is listed because
an audit that read only the first commit would never see that diff.
Phase 9 has two for a different reason: `57210d82` is #1098, which
landed the phase plan alone, and `98c5a483` is #1112, which landed the
work. Phase 9 is the only phase whose plan did not land inside its
implementation's pull request.

**1. Guest I/O wait.** Replace the iteration-counted spin in
`src/core/src/virtio.rs` `do_request` with a wait that does not
expire because the host was slow. Open question 5 settled this as a
bug fix rather than enabling work: a single host I/O slower than
about a second already fails a local operation, with no network in
sight, and the reproduction is in that question. The phase also
carries convert reporting such a failure as a bare "convert
operation failed" with no mention of I/O outside `--verbose`.
Touches every operation's I/O path, so it lands alone.

This section said, until the phase was planned, that the deadline
should move "to the host where it can be generous and per-request".
The phase's survey found there is no host deadline to move it to --
nothing in the VMM times a request, and the 100 ms `epoll_wait`
timeout in `src/vmm/src/io_thread.rs` exists only so the loop can
re-check its `running` flag -- and that neither thread which
services a virtio queue could enforce one, because both block
inside the synchronous `read_at`. The operator therefore decided on
2026-11-18 that the guest waits indefinitely and the host enforces
no deadline at all; the phase plan argues it, and
`src/core/src/serial.rs` `read_config` is the precedent, waiting
unbounded on the host already. The truncated output file, which this
section also used to claim, is #849 and is out of the phase's scope.

**2. Fetch protocol and a file-backed fetcher.** Define the wire
protocol -- fixed-layout headers, offset-addressed reads,
out-of-order completion by request id -- and build `instar-fetch`
serving a local file over it, with no network code at all. Records
the NBD and virtqueue comparisons from open question 1.

Planned 2026-11-19. Three things the phase plan decided that this
section did not anticipate. The **VMM-side client lands in this
phase too**, as a standalone type with `BackingStore::read_at`'s
exact signature, because otherwise phase 2 can only be tested
through throwaway code and phase 3 integrates a client written for
the first time at the point of integration. The fetcher **takes
descriptor numbers rather than a path** -- the VMM opens the file and
the fetcher inherits it -- which keeps path resolution on the side
that holds the user's authority and lets phase 4 confine the file
backend to no filesystem access at all. And the **decoder's fuzz
target lands here rather than in phase 9**, because this decoder is
the only new untrusted parse the plan adds to the privileged
process and phase 9's business is HTTP and fault injection.

The survey also found that `std` cannot create a `SOCK_SEQPACKET`
socket at all -- `std::os::unix::net` offers only `SOCK_STREAM` and
`SOCK_DGRAM` -- so the socket is a `libc::socketpair` behind a safe
wrapper in the pattern of `src/vmm/src/ioevent.rs`, rather than a
new dependency in the privileged process.

**3. Remote backing store.** `BackingStore` gains a remote kind,
the read-only operations accept a URL, and the fetcher's lifecycle
is owned: started before `/dev/kvm` is opened, reaped on every exit
path. End state: `instar info file:///path` works end to end
through the socket.

Phase 2's survey sharpened two things here, and one of them has
since gone stale. It said `BackingStore` was a plain struct with no
enum, trait or indirection, so that "gains a second kind" meant
introducing the polymorphism as well as the remote implementation.
That was true on 2026-11-19 and stopped being true on 2026-11-21,
when #938 landed `b6f13211` "Let a backing store span several
files": `src/vmm/src/backing.rs` now holds a private
`enum Storage { Single(File), Concatenated(Vec<ConcatMember>) }`,
and `read_at` already dispatches on it with an early return for the
non-`Single` arm. The polymorphism is there; this phase adds a third
variant to it, which touches none of the roughly forty
`BackingStore` call sites. The second thing still holds, re-verified
2026-11-25: the VMM has never spawned a child process -- the only
`Command::new` under `src/vmm/src/` runs `qemu-img --version` -- so
there is no descriptor-passing, reaping or child signal handling to
extend. Phase
2's review round added a third thing this phase does not have to do:
the fetch client's `read_at` zero-fills past the advertised capacity,
exactly as the local store does past the end of its file, because a
device's capacity is the image's length rounded up to a whole sector
and the guest's last read of a ragged image legitimately overhangs it.
The two are interchangeable there, so nothing above has to clamp. The
second review round added two facts this phase inherits rather than
decides: the advertised capacity is read once at init and never
re-read, so a source that grows afterwards reads as zeros past the old
size and one that shrinks fails with `UnexpectedEof` -- again what the
local store does with a file that changes under it -- and the
fetcher's stderr carries one line per refused or non-`Ok` request, so
whatever routes that stderr into a log owns a rate the peer sets and
should bound or sample it. This phase was also to fix #932, the
virtqueue error the host cannot read that hangs the guest, because
it multiplies the ways the host can fail to answer a request. It
does not have to:
#945 fixed #932 on 2026-11-22 as `8ed88fc9`, giving the I/O thread
shared fatal state and a way to kick the vCPU out of `KVM_RUN`, and
the issue is closed.

Planned 2026-11-25. The phase plan narrowed the scope to `info`
alone rather than every read-only operation, because the end state
named above is `info`, because `Kvm::new()` is called at seventeen
separate sites with their own input-opening preambles, and because
phase 7 already owns the refusal-by-name policy that would edit all
seventeen again. (This said "eighteen" until phase 7's survey counted
them: the eighteenth match of a tree-wide grep is a comment at
`src/vmm/src/kvm_stats.rs:120`, and the figure has been seventeen at
every one of this plan's merge commits.) Its survey also found that the host reads the input
*path* for things that are not the device's bytes -- the apparent
size and the allocated block count behind the disk-size column, the
VMDK flat-descriptor preflight, and what it took for a LUKS probe but
which phase 5 established is not one -- all of which keep working for
a `file://` input because it still resolves to a path. That is what
makes this phase an oracle and not yet the hard problem; phase 5 is
where the path goes away.

Built 2026-11-25, with six departures from the phase plan recorded in
its execution notes. What later phases need from them: `info` is the
only operation that accepts a URL, so the "read-only operations accept
a URL" above is phase 7's to finish; a URL is recognised by `://`, so
`file:/path` with one slash is a path; `--chain` over a URL is refused
because it would succeed without the fetcher; a remote store answers a
flush successfully and refuses a write; the child's stdin and stdout
are `/dev/null` and its stderr follows `--verbose`; and the two
descriptors are staged clear of 3 and 4 before the fork, which only
the end-to-end run through the real binary can catch. Its findings for
phases 4, 5 and 7 are in Future work below.

**4. Confinement.** Landlock, seccomp-bpf, rlimits and
`PR_SET_NO_NEW_PRIVS` on the fetcher. What the running kernel refuses
is reported, not silently skipped. Still no network, so the sandbox is
tested against a fetcher that cannot be blamed for network behaviour.

This section said, until the phase was planned, that every layer is
"applied in the child before `exec`", that `RLIMIT_FSIZE` 0 and
`RLIMIT_NPROC` 0 are the cheap wins, and that the list also includes
`PR_SET_DUMPABLE` 0, user and mount namespaces, and descriptor
hygiene. Planned 2026-11-26, and measured rather than argued:

* **A deny-all Landlock ruleset cannot be applied before the `exec`.**
  With the ruleset created, `PR_SET_NO_NEW_PRIVS` set and
  `landlock_restrict_self` called, the following `execv` fails with
  `EACCES`: the policy denies the loader the binary and the libraries.
  Applied *after* startup it is exactly right -- a `pread` on an
  inherited descriptor still works and an `open` of that same path
  fails. So confinement is two-stage: the parent sets the rlimits and
  `PR_SET_NO_NEW_PRIVS` in `pre_exec`, and the fetcher applies
  Landlock and seccomp to itself after its setup and before it reads
  the first peer byte. A seccomp allowlist installed pre-`exec` has
  the same problem for the same reason.
* **`RLIMIT_FSIZE` 0 is not a cheap win.** A child with it set, whose
  stderr is a regular file, is killed by `SIGXFSZ` on its first
  diagnostic write; with stderr a pipe the write succeeds. `instar
  info --verbose file:///x 2>log` is the first case, so the limit
  would kill the fetcher for printing the line it was asked for. It is
  also redundant: once Landlock denies every path, the fetcher cannot
  create a file to grow. `RLIMIT_NPROC` 0 *is* cheap, and survives the
  `execv`, since the limit is enforced at `fork`.
* **`PR_SET_DUMPABLE` 0 blinds instar's own diagnostics.** With it
  set, the parent -- same uid, same session -- gets `EACCES` reading
  `/proc/<pid>/fd` of its own child, which is the call phase 3's
  descriptor-set test makes and the one phase 9's confinement test
  was to make. `RLIMIT_CORE` 0 gets what the dump flag was wanted for
  without that cost, and what is given up is protection from a
  same-uid process, which can attach to the privileged half just as
  easily and so is not a boundary.
* **The namespaces are one decision, not two, and the phase declines
  them.** `unshare(CLONE_NEWNS)` alone fails with `EPERM`
  unprivileged; with `CLONE_NEWUSER` in the same call it succeeds. So
  a mount namespace means entering a user namespace, which is a
  privilege transition that buys what the Landlock ruleset and the
  syscall allowlist already buy. See Future work.
* **Descriptor hygiene shipped in phase 3**, which asserts the
  fetcher's descriptor set as the whole of `{0, 1, 2, 3, 4}`.

The phase's own survey also found that the unit tests run inside a
`docker run` with no `--security-opt`, `--cap-add` or `--privileged`
anywhere in the tree, so what the daemon's default seccomp profile and
a missing `CAP_SYS_ADMIN` allow decides what can be *tested*, and that
`InitReply` has a reserved `flags` field but every decoder rejects a
non-zero `flags` as a typed error -- so reporting the sandbox over the
wire would spend a checkable invariant, and the phase does not: the
privileged side probes the kernel, names the layers it requires on the
child's command line, and the child exits non-zero rather than
silently skipping one.

Built 2026-11-26, with the departures from the phase plan recorded in
its execution notes and all five mutations caught. What later phases
need from them: the confinement is two-stage, with the parent setting
`RLIMIT_NPROC` 0, `RLIMIT_CORE` 0, `RLIMIT_NOFILE` 8 and
`PR_SET_NO_NEW_PRIVS` between the fork and the exec, and the fetcher
applying a deny-all Landlock ruleset and then a seccomp allowlist of
measured calls and a named margin to itself before it reads from the peer; the host probes the
kernel and names the layers as `--confine=`, and a named layer the
fetcher cannot apply is a non-zero exit before the init reply; the
allowlist is the file backend's own and phase 5 adds a policy for the
HTTP backend beside it rather than widening it; `sendto` and
`recvfrom` are on it, because `send` and `recv` are those syscalls on
x86_64, and `close` is on it because `serve` drops its descriptors
after the filter; a killed fetcher is reported by the privileged side
whatever verbosity was asked for, with its own sentence for `SIGSYS`;
the protocol is unchanged and `VERSION` is 1; and the sandbox is
tested against the real policy in the container tier, since
`make test-rust` measured Landlock ABI 6 and a seccomp install that
succeeds there. A kernel that cannot provide a layer runs without it
and says so under `--verbose`. `INSTAR_REQUIRE_LANDLOCK` and
`INSTAR_REQUIRE_SECCOMP` make the weaker assertion a failure, and the
`build-and-test` job sets both. Its findings for phases 5, 8 and 9 are
in Future work below.

**5. HTTP backend.** Ranged GETs, sizing from the `206` probe's
`Content-Range`, `ETag`/`Last-Modified` pinning so a source that
changes mid-transfer fails cleanly, retry with backoff, redirects
refused, scheme and address policy including a default deny for
link-local and RFC1918, and
resolve-then-connect-to-the-pinned-address so a DNS rebind cannot
walk past the policy check. Verifies that `cargo tree -p instar` is
unchanged.

Planned 2026-12-05. The survey found this section described the HTTP
client and none of the three other systems the phase has to move.
The corrections and additions below were made at source here, so a
later reader does not trip over the original.

*Sizing.* This section said "sizing from `Content-Length`". On a
ranged reply `Content-Length` is the length of the range, not of the
source, so sizing from it would under-report every image by the whole
file. The size comes from `Content-Range` on the `206`, and a server
that answers `200` to a ranged probe is refused by name with
`--spool` named as the phase-8 opt-in.

*Confinement, which is the part this section missed entirely.* Phase
4 left the fetcher with a deny-all Landlock ruleset and a syscall
allowlist -- eleven calls measured, twenty-one installed in
twenty-seven instructions -- holding no `socket`, no `connect` and no
`open`, and its Landlock layer deliberately handles no network mask
because "what they would deny is denied outright by the syscall
policy instead". So this phase is not adding a network to a sandbox
that merely lacked one; it decides where the socket comes from.
**The operator decided on 2026-12-05 that the parent resolves,
applies the address policy, pins one address, connects, and passes
the connected descriptor to the fetcher over the control socket.**
The fetcher never holds `socket` or `connect`, and that is what makes
the link-local and RFC1918 deny a boundary rather than advice: a
fetcher compromised by a hostile server has no way to make a socket
of its own. DNS rebinding becomes structurally absent rather than
defended against, because every reconnection goes to the address
pinned at open and the fetcher cannot ask for a different one. The
cost, stated plainly, is `getaddrinfo` and `connect` in the process
holding the user's authority; no TLS stack, no header parser and no
redirect follower enters `instar`. The fetcher gains a second named
syscall policy beside the file one, as phase 4's decision 17
requires, and Landlock stays deny-all with no rules -- which is why
nothing in the sandbox has to read `/etc/resolv.conf`, and why an
extra TLS trust anchor is read by the parent and passed over the
protocol.

*The protocol.* "A source that changes mid-transfer fails cleanly"
needs a status that does not exist. Phase 2 reserved values 6 to 11
for exactly this, in the order `NOT_FOUND`, `FORBIDDEN`,
`RANGE_UNSUPPORTED`, `SOURCE_CHANGED`, `NETWORK`, `TIMEOUT`,
documented rather than defined; this phase defines them, and keeps
phase 2's rule that the sentence a user reads is rendered from a
number and never written by the peer. The init exchange also changes
shape, because an HTTP capacity is only knowable after a round trip
that must happen after confinement: a new `OpenRequest` carries the
target and the descriptor, and `VERSION` becomes 2.

*The host.* This is the first input with no path, which the phase 3
section anticipated as where "the path goes away". `InputSource`
gains a variant carrying no path, and the three host-side reads
phase 3 left in Future work are each answered here rather than
deferred again.

Built 2026-12-05 and 2026-12-06, with the departures from the phase
plan recorded in its execution notes and all five mutations caught.
What later phases need from it:

* **The client is ureq 3.5 with rustls over `ring`, in the fetcher's
  crate**, built with `default-features = false` so that no content
  decoder is compiled in -- a coding applied to a ranged read would
  make the bytes something other than the bytes at the offsets asked
  for. Its connector takes the inherited descriptor and needs no
  thread, so decision 9's hand-written fallback was not used. The
  seam is in ureq's `unversioned` module, which ureq documents as
  outside semver, so **the version pin is load-bearing and a bump is
  a code change** until ureq stabilises it. The provider comparison
  is measurement (iii) of the phase plan; the short of it is that
  decision 9's stated reason was wrong and its conclusion right.
* **Two environment variables, ratified by the operator.**
  `INSTAR_FETCH_ALLOW_LOOPBACK` forgives a loopback denial and
  nothing else, and a run that honours it says so on stderr at any
  verbosity; `INSTAR_FETCH_TRUST_ANCHOR` names one DER certificate,
  read by the privileged side and passed over the protocol, which
  **replaces** the compiled-in roots rather than adding to them.
  Without the first there is no address a test server can listen on
  that the policy permits, which is why it arrived in this phase
  rather than in Future work. Whether either should instead be a flag
  or a security-config key is in Future work.
* **The protocol is at `VERSION` 2**, with `OpenRequest`,
  `ReconnectRequest` and `ReconnectReply` added, descriptor passing
  by `SCM_RIGHTS` with the count checked against each message's
  definition, and statuses 6 to 13 defined -- the six that were
  reserved, plus `NotPinnable` 12 and `Redirected` 13, which were
  not. The reserved range is now **empty**, so the next status to be
  added moves `RESERVED_STATUS_FIRST` as well as the enum.
* **There is one syscall policy per backend and neither widened for
  the other**, which was phase 4's decision made real. `RLIMIT_NOFILE`
  stays 8 and `FILTER_CAPACITY` stays 48; what changed is that the
  compile-time size assertion now takes the longest of an array of
  every policy, so a third backend is covered without anyone
  remembering to extend it. Landlock is still deny-all with no rules
  for both backends. The authoritative measured list is entry (vii)
  of the phase plan, not the probe lists above it.
* **`info`'s path is on; the other sixteen `Kvm::new()` sites are
  phase 7's**, and the refusals this phase wrote are the precedent
  for them: `--chain` and a VMDK descriptor are each refused by name
  for a URL, and the descriptor refusal is on the input's first bytes
  rather than on the request target's spelling, because `.vmdk` is a
  guess about somebody else's naming. `InputSource::Url` carries no
  path, so a site that assumes one will not compile against it.
* **One gap, deliberately left:** a failure part-way through a read
  does not render its own sentence in the default output. It is
  phase 8's, and it is in Future work below.

**6. Cache and prefetch.** The block cache, coalescing of
sub-block requests, readahead kept inside the fetcher, and the
measurement that says what the HTTP fetch granularity should be and
whether phase 2's block size was right.

Planned 2026-12-09. The survey found this section was written before
any phase ran, and that three of its claims did not survive them.

*Concurrency is not buildable, and the phase declines it rather than
widening the sandbox.* Open question 3 asked for asynchronous
readahead with HTTP requests overlapping one another. Three
independent walls stand in the way. The fetcher has no thread:
`RLIMIT_NPROC` is 0 and `clone` is on neither syscall policy. It
cannot multiplex either: neither policy allows `poll`, `ppoll`,
`epoll_*`, `select`, `pselect6` or `fcntl`, so even single-threaded
non-blocking I/O is out. And it has no second connection to put a
request on: the fetcher never dials, it adopts the one descriptor the
privileged side connected and passed over, `MAX_PASSED_FDS` is 1 and
`RLIMIT_NOFILE` is 8. Nor is moving the concurrency into the protocol
a smaller change than it sounds. The VMM client marks itself failed
before each send, sends one request and blocks, and rejects a reply
whose id is not the one in flight, so a second request in flight is a
client change, a failure-model change and a protocol change, not a
count. The phase declines all of it: widening an allowlist whose value
is that it was measured, for a performance feature, is a poor trade.
The cost is that a miss stalls the guest for the whole fetch, that
fetching never overlaps the guest's own work, and that a latency-bound
transfer gets only as much better as one larger request per miss can
make it. The guest's yield-free wait is not addressed here either and
is tracked separately.

*Three sizes were conflated.* The plan spoke of the block size as one
number. There are three: the guest's request, 64 KiB, which comes
from `--sector-size`; the protocol block, 64 KiB, which
`negotiate_block_size` caps at the default and not at the 256 KiB
maximum; and an HTTP fetch granularity, which did not exist, because
the fetcher made exactly one ranged request per protocol block. Only
the third is this phase's, and it is the lever: the protocol block
stays at 64 KiB, since a larger one only changes how a larger read is
divided, and the fetch grows underneath it.

*Issue #860 is not a driver.* The plan said twice that this phase
must account for #860, the 512-byte-per-request `create` path. #860
is `create` writing its output one sector per virtio request.
`create` accepts no URL and outputs are out of scope, so #860 cannot
produce a sub-block read of a remote input. Coalescing is still worth
having and the cache provides it, but it is not the reason for it.

**7. Operation scope and the refusal policy.** URLs accepted by the
operations that do not write to the bytes behind the argument, and
refused by name everywhere else, including every output and every
image-supplied backing reference.

Planned 2026-12-10, and **split at the operator's gate**. This section
read, until then, as though the policy existed and needed only
extending, and added "chain discovery's per-level VM launches reuse one
fetcher rather than refetching headers per launch". The phase 7 survey
found both halves misdescribed.

*There is no refusal to extend.* `classify_input`
(`src/vmm/src/fetch/mod.rs:223`) has exactly one non-test caller,
`main.rs:14624` in `run_info`. Every other operation passes an
`https://` string through to `File::open` and reports a bare `ENOENT`,
and `RemoteTarget::unsupported_here` (`fetch/url.rs:143`), which renders
the sentence a refusal would use, has no non-test caller at all. The
mechanism was built and never connected. Phase 3's plan says at
`PLAN-http-input-phase-03-backing.md:222-226` that its decision 9 "makes
every unwired operation say what is actually wrong"; it does not, it
covers `info` alone, and that claim is left in place there as phase 3's
own record rather than rewritten. Nor is the classification a lookup
that already exists: nothing in the tree distinguishes a reading
operation from a writing one, and the distinction has to be per argument
(`compare` takes two inputs) and per mode (`check --repair` writes what
plain `check` reads; `snapshot list` reads where `snapshot`'s other
modes write). An output URL is also worse than a bad error:
`BackingStore::open` (`src/vmm/src/backing.rs:114-128`) does
`create(true).truncate(true)` on the raw string, and `https://h/out.img`
is the relative path `https:/h/out.img`, so instar writes there if
`./https:/h/` happens to exist.

*The chain half is nearly free, and the reuse half is not this phase.*
Backing levels stay local by policy, and `chain.rs` is path-only with no
scheme handling anywhere in it, so no image-supplied reference can reach
the fetcher and the refusal is a test plus an explicit check rather than
new machinery. Because only level 0 can ever be remote, the per-level
refetch this section worried about cannot happen; what can is a *double*
open of level 0 for `convert`, `check` and `compare`, once by chain
discovery's probe and once by the operation's own VM. Fixing that means
the VMM keeping one `BackingStore` alive across guest VMs, where today
it is moved by value into the VM (`main.rs:14709`) and reaped by `Drop`
(`fetch/mod.rs:394`) -- a lifetime change in the privileged process, not
a fetcher change, since the fetcher cannot serve a second source at all
(`MAX_PASSED_FDS` is 1, and `serve` has no reopen path). That work is
**phase 11**.

This phase also clears the obstacle recorded in Future work below:
`run_check`, `run_compare` and `compare_images` call
`std::process::exit`, which runs no `Drop`, so until the exit codes
travel to `main` the fetcher on those paths would never be reaped.

*What it did.* The policy is one exhaustive `match` over `Commands` in
`src/vmm/src/fetch/scope.rs`, consulted once after the command line parses.
Ten operations now read a URL -- `info`, `copy`, `convert`, `dd`, `compare`,
`measure`, `map`, `bench`, `check` and `snapshot --list` -- and every write is
refused by a sentence that names the operation and ends `pass a local path`.
No refusal says "yet": instar never writes to a URL, and a backing reference
stays local whatever its origin, so a command-line `create --backing`,
`rebase` and `commit --base` refuse a URL as well. User-facing scope is in
`docs/remote-input.md`, which phase 10 extends rather than creates.

Four things changed the plan's own premises, and are recorded where they
bite:

* **`bench -w` writes in place**, and the table agreed at the gate accepted
  `bench` unconditionally. The verdict is flag-dependent, as `check
  --repair`'s is, and `bench -w` is refused at the gate. Three of the
  seventeen subcommands now have a flag-dependent verdict.
* **`dd` discovered its input's backing chain twice**, once for the window's
  virtual size and once inside `execute_convert`. It now resolves once.
  `bench`, `convert` and `dd` share one input-resolution path, so the
  double open of a remote level 0 is also `bench`'s and `dd`'s, not only
  `convert`'s, `check`'s and `compare`'s; that is phase 11's to collapse.
* **`check --chain` over a URL is refused**, following `info --chain` and for
  the same reason: a URL has no directory to resolve a backing reference
  against, and a chain check that read only the top image would look
  supported when it was not. `bench`, `convert` and `dd` read a remote image
  standalone and refuse one whose header names a backing or external data
  file, or that is a VMDK descriptor, rather than report numbers for the
  wrong image.
* **`copy --verify` is accepted and does nothing**; see Future work. Phase 7
  found it and did not change it.

The `std::process::exit` obstacle is cleared: the fetcher is reaped on every
`check` and `compare` path, measured by sampling `/proc` rather than
asserted.

**8. Failure semantics and UX.** Progress reporting, error messages
that report a failure without echoing a signed URL, and the wording of
a failure that arrives mid-read.

Planned 2026-12-12. This section listed five things, and its survey
found three of them already shipped, by phases 2, 5 and 6 rather than
by this one. The corrections are made here so that a later reader does
not plan work that exists.

*Deadlines and caps are largely done.* The protocol client carries a
60 s whole-call `DEFAULT_REPLY_TIMEOUT`
(`src/crates/fetch-protocol/src/client.rs:95`) with a 1 ms floor; the
fetcher's `Limits::PRODUCTION` (`src/fetch/src/remote.rs:125`) is a
15 s attempt, a 45 s operation and three retries with backoff; the
privileged side holds a 10 s `CONNECT_TIMEOUT` and a 30 s unanswered
budget (`src/vmm/src/fetch/connect.rs:49`, `:68`); and the caps on
headers, buffers, block size, host length and request target are all
in place. Phase 6 added a 32 MiB cache bound and a 16-block window.
What is left is not "add deadlines" but three residuals: the per-read
deadline hole filed as #1072, the absence of any handling for 429 and
503 (`refusal_at_open`, `remote.rs:228-244`, maps neither, so a 429 at
open is an unexplained status and a 429 mid-read is reported as "the
source changed"), and the value of the 60 s reply timeout, which
phase 2 recorded as a placeholder for this phase to settle
(`PLAN-http-input-phase-02-protocol.md:493`).

*Resumption is done in the sense that matters.* A lost connection
reconnects to the pinned address and the whole ranged request is
retried, up to three times (`exchange`, `remote.rs:357-404`), and a
truncated body is one of the conditions that triggers it. The pin
itself -- a strong `ETag`, else `Last-Modified` -- is captured at open
and revalidated on every read with `If-Range`, and a contradiction is
`SourceChanged`. What is absent is mid-body continuation, re-requesting
from the byte the body stopped at rather than from the start of the
block, and that is an optimisation of a 64 KiB retry rather than a
failure semantic.

*`--spool` is not a flag, and it is not this phase.* **Phase 12
measured the reasoning below false; it is kept as the record of why the
split was made, not as a description of the code.** The fetcher holds
no `open` syscall and a deny-all Landlock ruleset, so it cannot write a
spool file; and `refusal_at_open` rejects a `200` outright, so there is
no path on which a whole body is even read. Spooling therefore needs a
new sequential-stream mode in the fetcher, a protocol status for it,
and a privileged-side writer with its own size, disk-full and
temp-file-safety story. The operator split it out on 2026-12-12 as
**phase 12**, with the push audit moved to 13, on the same reasoning
that put chain reuse at 11: appending costs no renumbering, and the
promise already shipped in `client.rs` ("reading a source whole needs
`--spool`, which instar does not have yet") stays honest while it
waits.

What phase 12 found is that the fetcher cannot *open* a file but can
*write* one: `write`, `writev`, `close` and `recvmsg` are all in its
allowlist, and the Landlock ruleset governs path-based access and so
never reaches a descriptor that arrived over a socket. The body
therefore drains to a descriptor the privileged side creates, and no
sequential-stream mode was needed. See the phase 12 section.

*Progress is absent for a remote input, and nearly absent for a local
one.* The guest's call-table progress reaches the host and is rendered
by `format_message` (`src/vmm/src/main.rs:2685-2712`), but every caller
passes it to `debug!`, so it is `--verbose`-only; there is no byte
counter anywhere on the remote read path
(`src/vmm/src/backing.rs:609-610` forwards straight to the client), and
the fetcher's own reporting is failure-only and bounded to one line per
class. A 10 GiB remote input is about 164,000 serialised round trips
and prints nothing at all. The operator decided on 2026-12-12 that
progress is default-on only when stderr is a terminal, so that piped
and CI output stays byte-identical.

*The signed-URL item is the sharpest, and it is real.* No redaction
helper exists anywhere in the tree. The fetcher side is already clean
-- its diagnostics are fixed sentences, it discards `ureq` error text,
it never forwards a redirect `Location`, and the URL reaches it over
the socket rather than in argv, which `spawn.rs:258-275` does on
purpose -- and the privileged side's connect and resolve errors use
`RemoteTarget::origin()`, which omits the target. But `origin()` omits
it for length, not for secrecy (`fetch/url.rs:110-113`), and
`fetch::input_display` (`fetch/input.rs:63-68`) returns the whole URL,
query included, to about a dozen error sites in `main.rs`, including
every mid-read I/O failure. `create -o backing_file=<URL>` echoes the
typed URL twice in a path-shaped message, because `-o` is merged into
`args.backing` after the scope gate has already run.

*What it did.* A signed URL's query is now redacted at the source rather than
at each site: `input_display` itself returns the redacted form and
`input_display_unredacted` is the longer, deliberate name for the whole URL, so
that the next error site added to `main.rs` leaks only if somebody types the
long name on an error path. The scope module learned about `-o`, so `create -o
backing_file=<URL>` is refused by the existing `-b` sentence at the gate and
`main.rs` is untouched. `info` and `check` now name the recorded read failure
where they used to say "no result received from guest", which narrows but does
not close #1041: a remote read that fails mid-transfer has an error to name,
and a zero-length local file has none, so it still reports the generic sentence
and exits 1 where `qemu-img` exits 63. Reaching that exit needs the guest to
send a check result saying it detected no format, not a reworded host arm. A
remote input shows a progress line on stderr when stderr is a terminal and
nothing otherwise, so piped and CI output is byte-identical, and the same text
goes to `debug!` on a verbose run. A read now has one budget, charging time and
retry count across every attempt, which fixes #1072; 429 and 503 have a status
of their own; and the capacity a server may advertise is bounded. The
user-facing account is in `docs/remote-input.md`.

Seven things changed the plan's own premises, and are recorded where they
bite:

* **Redaction is a split, not a rule.** A result echoes the URL including its
  query and a message does not. There are four stdout sites, not the two the
  plan counted: `info`'s `image:` line and `map`'s rows are `qemu-img` parity,
  and the `filename` member that `check --output json` and `bench --output json`
  each emit is instar's own field, whose whole job is to identify the subject.
  A user piping JSON into a log should know which they are holding. Five of the
  error sites the plan listed ("error discovering backing chain") cannot carry a
  URL at all, because they are reachable only for a local path, and three leaks
  the plan did not list were found and closed, one of them `run_info`'s verbose
  line printing the argument exactly as typed.
* **429 and 503 needed a new wire status, which is the riskiest thing the phase
  did.** `Overloaded = 14` had no spare value to take, so
  `RESERVED_STATUS_FIRST` and `LAST` both moved, and both protocol ends changed
  in one commit, because a VMM and a fetcher built from different trees would
  otherwise disagree on the wire. Reusing `Network`, `Timeout` or `IoError` was
  rejected because each is already true of its own case. Before this a mid-read
  429 was reported as "the source changed", which blames the image for the
  server's rate limiting.
* **`Retry-After` is deliberately not honoured.** A limiter asks for tens of
  seconds to minutes and a read has tens of seconds, so clamping the value to
  the budget is exactly what makes honouring it worthless, and the next read
  meets the same limit anyway; the remedy is to read later, which is the
  user's call.
* **Fixing #1072 is what made the 60 s reply timeout derivable.** A read's
  budget restarted per attempt, so one read could spend about 75 s on four
  connections against a 60 s reply promise, which is why phase 2 had left the
  figure as a placeholder. With one budget per read the figure is 45 s plus the
  privileged side's 10 s connect timeout, leaving 5 s for the round trip, and
  a test asserts it. The first version of that assertion compared against a
  local copy of the connect timeout, which goes on agreeing with itself after
  the original moves, so the constant moved into `fetch-protocol` beside
  `MAX_UNANSWERED_CONNECTIONS` and the assertion reads the real one.
* **Progress has no percentage, and the reason is a measurement.** A streaming
  read pulls only the bytes the image's metadata asks for, so the denominator
  could only be the image's capacity, and the bytes read routinely exceed it:
  a cirros convert read 27.4 MiB from a 20.7 MiB image, because a format
  reader re-reads its metadata. A percentage would have passed 100, and "of a"
  read as "out of" was wrong for the same reason, so the line says "reading
  54.7 MiB from a 256 MiB image". The number is protocol reads and not wire
  bytes, since nothing in the protocol carries a received-byte count; the
  fetcher's cache makes the count run ahead of the wire and its readahead makes
  the wire run ahead of the count. No progress is drawn for any run that ends
  before the first 250 ms redraw falls due, which is every probe and also any
  input small enough to finish in that time.
* **A bound on the advertised size was needed, and the step measured why.**
  A `Content-Range` total of 2^60 was believed and reported as a one-exbibyte
  image that converts for ever. A total within 511 bytes of `u64::MAX` was
  reported as "virtual size: 0 B", because `sector_rounded_length` rounds with
  `div_ceil(512) * 512` and the multiply wraps in a release build. The bound is
  `MAX_SOURCE_LEN = i64::MAX`, refused as an unusable reply with no new status.
  The local path never had this problem, because a file length comes from the
  filesystem and cannot exceed a signed offset; the remote path was the first
  caller whose length was not filesystem-derived. Hardening
  `sector_rounded_length` itself is a separate small fix, not reachable today.
* **Carrying more in an error forced two `clippy::large_enum_variant`
  boxings**, `ImageInput::Standalone` and `Storage::Remote`, taken in preference
  to suppressing the lint. Step 8d's boxing was eight bytes over the threshold;
  8e's was checked as a difference between variants, 183 bytes before and 207
  after.

Two smaller things are worth keeping. The reason a user saw for a truncated
remote body was the poisoned-connection message rather than the root cause,
because the client marked itself failed before each send; `FetchClient.failed`
became `failure: Option<String>`, and the root cause had also been thrown away
earlier by `reads_as_vmdk_descriptor`, which asked its question with the error
discarded. And `compare`'s "no result received" arm is still generic and
untested, now the only one of the three left that way: reaching it needs a
server that fails only after N requests, which is phase 9's fault-injection
rig. Step 8g's row told it to extend a `qemu-img` usage analysis with this
feature; the session countermanded that after reading the file, which is a
parity requirement list for machine-readable progress, and this progress
deliberately carries no percentage. Two documentation claims were tightened
against the code in review: a retry follows a broken connection only, and a
timeout, a TLS failure or any status the server did answer is returned as it
is.

`src/fetch/src/remote/tests.rs` now sits at exactly the source-size ratchet's
1500-line threshold, so the next addition to it must either be paid for within
the file or justified in `tools/source-size-baseline`.

**9. Tests and fuzzing.** This section asked, until the phase was
planned, for an integration HTTP fixture; a fault-injecting server
covering no-range, truncation, an `ETag` change mid-transfer, 429 and a
stall; a confinement test that reads `/proc/<pid>/fd` and asserts the
sandbox denies what it should; and a `cargo-fuzz` target for the framing
parser, "which is the only new untrusted parse in the privileged
process". The phase 9 survey found three of those four shipped in earlier
phases, and the fourth's justification false.

What shipped, and where. The fixture is `tests/helpers/range_server.py`,
built in phase 5, whose own plan said the full rig would be phase 9; it
serves ranged replies with `If-Range` handling, serves over TLS with a
minted chain, counts requests and records the range and condition of each
read. All five named faults are injected by it today, across phases 5 and
8, each with an integration test, and each with a Rust-level analogue
against a mock. The `/proc/<pid>/fd` reads arrived in phase 4, which
declined `PR_SET_DUMPABLE 0` and so left the child's `/proc` readable by
its parent on purpose: four tests assert the exact descriptor set, the
rlimits, and that `no_new_privs` and `Seccomp` are set. The framing
parser's fuzz target arrived in phase 2, as this plan already records
where it discusses the protocol, and it is registered in the nightly
coverage-fuzz list.

What did not ship is the half those tests do not reach. Every
confinement test in `src/fetch/tests/` runs in the false-positive
direction -- it asks whether the policy lets the fetcher do its job,
and the `/proc` tests assert policy state rather than policy effect,
so `RLIMIT_NPROC 0` is never shown to prevent a fork and no denial is
ever proved in the single-threaded process an `exec` leaves, which is
what the fetcher is. A policy that was accidentally permissive in
those respects would pass every test in that directory. That is phase
9's centre.

This section first said that nothing anywhere attempts something the
policy forbids and asserts it was stopped. That was false, and the
bullets below record where the denial tests it missed have been since
phase 4.

And the framing parser is **not** the only new untrusted parse in the
privileged process. `parse_http_url` parses the URL text a user supplies,
and the resolved-address classifier parses DNS answers, which an attacker
chooses -- it is the loopback, link-local and RFC1918 deny that phase 5
turned from advice into a boundary by having the privileged side resolve,
police, pin and connect. Neither had a fuzz target. The part of the claim
that holds is that the privileged side never parses HTTP response
headers: those are in the confined half, which is the point of the
partition.

The phase therefore covers the denial tests, fuzz targets for those two
privileged parses, a fixture that can vary its behaviour per request --
which is what reaching `compare`'s untested "no result received" arm
needs -- and the `subTest` reporting decision recorded in Future work
below.

Built 2026-12-16 and 2026-12-17, with the departures from the phase plan
recorded in its execution notes. What the implementation found that the
plan did not predict:

* **The plan's central premise was partly false, and so was the survey that
  supported it.** The plan and this section said nothing asserted that the
  policy stops anything, and that greps for `EACCES`, `SIGSYS` and `EPERM`
  found no such assertion. The survey looked only in `src/fetch/tests/` and
  `src/vmm/src/fetch/mod.rs` and missed `src/fetch/src/confine/tests.rs`,
  which since phase 4 has asserted a Landlock denial as `EACCES`
  (`PROBE_DENIED_THE_PATH`) and a seccomp kill as `Ended::Killed(libc::SIGSYS)`,
  each with a control run that succeeds with no layers, and has
  `the_policy_keeps_an_inherited_descriptor_and_denies_its_path`. It also
  kills every one of `socket`, `socketpair`, `connect` and `bind` for both
  backends. Phase 9 did not write the first denial test. Anyone searching for
  existing denial coverage should start in that file, not in the integration
  tests. What phase 9 added is a denial test for `RLIMIT_NPROC 0` refusing a
  fork, which existed nowhere (`grep -rn RLIMIT_NPROC src/` finds only the
  fetcher's `spawn.rs` and the new test), and denial of all three layers
  proved in a single-threaded process reached by `exec`, as the fetcher is,
  rather than in a fork inside the threaded unit-test harness.
* **The harness fork the plan rejected is the shape the old tests use, and it
  works.** Decision 2 declined "fork inside the test harness" as liable to
  deadlock, because `apply` allocates and a forked child of a threaded process
  may not. `confine/tests.rs` does exactly that, with a child confined to
  async-signal-safe calls and a parent-side budget, and has for two phases. The
  `exec`'d helper is still the stronger evidence, since it removes the caveat
  rather than managing it, but the plan was wrong that the alternative could
  not be made to work.
* **The helper is a test-only crate, not a second binary in `instar-fetch`.**
  Changed during execution with the operator's approval, and it answers the
  back brief's question about whether a binary whose purpose is to violate the
  sandbox should live in the untrusted half's package. It is
  `src/crates/confine-probe/`, a workspace member with `publish = false` and
  `test = false` on its binary, and it includes the shipped policy by path
  (`#[path = "../../../fetch/src/confine.rs"] mod confine;`), never a copy. Its
  driving test, `tests/denials.rs`, spawns it through
  `env!("CARGO_BIN_EXE_confine-probe")`. `test = false` is load-bearing:
  building the binary under `cfg(test)` would compile the `mod tests` that
  `confine.rs` ends with, which resolves beside the policy and needs
  `instar-fetch`'s dev-dependencies.
* **All three layers held.** Measured on kernel 6.12.121+deb13-amd64: an
  `openat` of a readable path succeeds with no layers and fails `errno=13`
  under Landlock; `getpid` succeeds with no layers and is killed by signal 31
  under seccomp, for both backends; `fork` succeeds with no layers and fails
  `errno=11` under `RLIMIT_NPROC 0`. Removing each layer in turn made its test
  fail with a message naming the layer. The sandbox is therefore not weaker
  than claimed, and the ranking that keeps the fetcher-side header parsers out
  of scope stands; see this phase's Future work.
* **The allowlist is not "eleven".** Both this section and the plan said so.
  It is per backend, measured plus a margin: the file backend measures 11 and
  installs 21, the HTTP backend measures 15 and installs 25
  (`FILE_SOURCE_MEASURED` and `HTTP_SOURCE_MEASURED` in `confine.rs`). The
  sentence above is corrected at source. The type is `Confinement`, with
  `parse` and `apply`, not `Policy`.
* **The fuzz targets found nothing.** `fuzz_fetch_url` ran 2,896,195
  iterations in 121 s (coverage 392) and `fuzz_fetch_address` 5,226,829 in 121 s
  (coverage 202), both clean. The address target asserts a property rather than
  the absence of a panic: an accepted address is never in a denied class,
  checked against a second statement of the registry written as prefix
  arithmetic, so a disagreement in either direction crashes it. Both are in
  `src/fuzz/Cargo.toml`, `.github/workflows/coverage-fuzz.yml` and the fast
  tier of `tools/ci/fuzz-tier.sh`; `tools/ci/check-fuzz-targets.sh` reports 47
  targets agreeing. Three documents state the target count and all three had
  to move from 45 to 47, because the same script enforces them.
* **`compare`'s "no result received" arm is not reachable by a remote
  failure, and this section's earlier claim that it was is withdrawn.** Phase
  8 recorded the arm as generic and untested, and the plan's tenth criterion
  assumed a source failing partway through a read would reach it. It does not:
  that arm runs only when no result was received, and a flagged result returns
  the failure naming the side and the offset first. A `compare` whose source
  fails after eight good reads exits 4 with "compare: reading the first image,
  <url, query redacted>, failed at virtual offset 24117248 (0x1700000); the
  images were not compared". A sweep of N = 1 to 30 across four failure modes
  never reached the generic arm. Phase 8's comment on `input_read_failure_error`
  already said so ("compare does not use this: its guest reports a failed read
  as a flagged result that names the side and the offset"), and the plan was
  the thing that was wrong. No message changed and `src/vmm/` is untouched. The
  generic sentence that remains belongs to `check`, is issue #1041, and needs a
  guest change rather than a reworded host arm.
* **The fixture gained a `sequence=` keyword and three behaviours** in
  `tests/helpers/range_server.py`, and `tests/test_http_faults.py` holds nine
  tests, all passing: a 416, a self-contradictory `Content-Range`, and a stall
  partway through a body, plus the per-request behaviour the `compare` sweep
  needed.
* **The `subTest` decision is taken: a generated test per fixture.** Seven
  loops in `tests/test_info_http.py` and one in `tests/test_scope_http.py` were
  converted. Discovery went from 20 to 50 tests in the first and from 6 to 9 in
  the second, and 39 fixtures produce 39 generated tests. (Seven is the number
  of loops converted, not of tests.) `grep -c subTest` is 0 in both files and
  59 of 59 tests run and pass.

*Which partition claims are now evidenced.* `docs/security.md` has no
partition section yet; phase 10 writes it. These are the claims it will want to
make, as they stand after this phase, for it to use. Where a test is named it is
in `src/fetch/src/confine/tests.rs` unless stated.

Evidenced by a test that attempts the thing and asserts it was stopped:

* The fetcher cannot open a path: Landlock denies it with `EACCES`, with a
  control that the same path opens with no layers, in the new crate's
  `tests/denials.rs` and in
  `the_policy_keeps_an_inherited_descriptor_and_denies_its_path`.
* A syscall outside the allowlist kills the process with `SIGSYS`, for both
  backends, with a control that it succeeds with no layers.
* The fetcher cannot make a descriptor nobody handed it: `socket`, `socketpair`,
  `connect` and `bind` each end in `SIGSYS` for both backends, so its network
  access is exactly the connected descriptor its parent passes.
* The fetcher cannot fork: `RLIMIT_NPROC 0` refuses it with `errno=11`, provided it is unprivileged (the kernel exempts root, CAP_SYS_RESOURCE and CAP_SYS_ADMIN).
* Each backend's allowlist holds exactly the calls it lists, and no backend
  carries the other's (`the_filter_allows_exactly_the_calls_its_policy_lists`,
  `neither_policy_carries_the_other_backends_calls`), and a call made through
  another ABI is killed whatever its number.
* The address policy that makes the link-local, loopback and RFC1918 deny a
  boundary: fuzzed against an independent statement of the registry.
* The URL a user supplies is parsed without a panic (`fuzz_fetch_url`), and the
  VMM's framing parser likewise (phase 2's target).

Evidenced only by an assertion about policy state, not by its effect:

* The fetcher holds no descriptor but its socket and the ones it was handed:
  the exact set is read from `/proc/<pid>/fd` (`src/vmm/src/fetch/mod.rs`), which
  shows the descriptors held and not that none could be made, though the
  `socket` kills above are what back the second half.
* The rlimits are lowered and the filter is installed, read back from `/proc`.
* `no_new_privs` is set once the filesystem policy applies
  (`src/fetch/tests/remote_source.rs`). Those tests skip when the harness itself
  runs with it set.

Still only asserted, with no test:

* That the fetcher is started before the VMM opens `/dev/kvm`, so it never
  inherits that descriptor. The `/proc/<pid>/fd` set shows it absent from a
  running fetcher; no test asserts the ordering.
* That a compromised fetcher "degrades to the attacker controls the image". This
  is an argument from the baseline assumption, not a property a test can hold.
  What the denial tests give it is that the fetcher cannot do more than return
  bytes, which is the premise the argument needs.
* That whatever the running kernel refuses is reported rather than silently
  skipped. The tests assert the failing behaviour for a kernel without the kill
  action or Landlock, but only conditionally: they take that branch only on such
  a kernel, and the run recorded here was on one that has both.
* That `cargo tree -p instar` gains no HTTP, TLS or async-runtime dependency,
  and that the `.deb` and `.rpm` dependency lists gain no library. No test
  asserts either.
* That a hostile response header cannot hurt the privileged process: it never
  parses one, but the property is the absence of code and is not asserted.

**10. Documentation and threat model.** `docs/remote-input.md`, which
phase 7 created once nine more operations accepted a URL and there was
a cross-cutting fact with nowhere to live, so phase 10 extends it
rather than writing it; a new partition section in `docs/security.md`,
which has none -- the file's three process-model headings are the
threat model, the KVM sandbox and parser containment, every occurrence
of "partition" in it is an MBR or GPT partition table, and the string
`instar-fetch` does not appear at all -- including what the partition
does not cover, and repairing the sentence that today tells a reader
`remote-input.md` describes the second confined process, which it does
not; a row for remote input in `ARCHITECTURE.md`'s *Where the detail
lives* table, that file having no component inventory to extend and
already describing the fetcher since phase 7, so the change in the
shape of the system this expected has landed; the README's `## Security`
section, which names only the KVM sandbox where there are now two
containment boundaries; and a standing security property for the
partition in `docs/security-audits.md`, whose list has one for the KVM
sandbox and none for the process split.

**11. Chain fetcher reuse.** Split out of phase 7 on 2026-12-10, and
placed here rather than inserted at 8 for two reasons. Phases 8, 9 and
10 are referred to by number in this plan and in four landed phase
plans, while the push audit is referred to by number nowhere, so
appending costs no rewriting of history. And reuse does not falsify
phase 10's documentation, which states where the partition runs rather
than how many processes cross it.

Phase 11's planning survey on 2026-12-18 found this section wrong in
both of its framing claims and corrected them here. The two opens are
not chain discovery's: a URL never reaches chain discovery, which
`resolve_image_input` gives only a local path, and both opens are inside
`describe_standalone_image` -- the probe, and then the operation's own
VM, under a comment that says so. The operations that make them are
`convert`, `compare`, `dd` and `bench`, the four that resolve an input
through that function. `check` opens once, through `open_check_input`,
and so do `info`, `measure`, `copy`, `map` and `snapshot list`.

Collapsing the pair means the VMM holding one `BackingStore` across two
guest VMs, where it is moved by value into the VM today. The fetcher
needs no change and must not get one -- it cannot serve a second source,
and widening it to do so would undo phase 4's confinement for a
performance feature. That argument is phase 7's rather than phase 6's:
what phase 6 declined was widening the sandbox for concurrency, so only
the principle carries and not the case. What a second open costs is a
fetcher spawn and the confinement that process applies to itself, a DNS
resolution and address screening, a TLS handshake, a protocol init
exchange, a freshly pinned validator and a cold cache -- not the single
ranged GET that `HttpSource::open` issues. Neither instrument this
section expected to measure that with can: phase 6's replay harness
(`src/fetch/src/remote/replay.rs`) counts requests and bytes for one
in-process source over plain TCP and reads no clock, and phase 9's
fixture counts requests but no connections and times nothing. So the
phase builds the measurement before it builds the change.

The reuse is also not the pure optimisation this section first called
it. Each open pins its own HTTP validator and nothing compares the two:
the format and cluster size an operation reports come from the probe's
pin, while every byte it reads comes from the second's, and the length
the probe measured is never checked against the second open's. A remote
object that changes between the two opens is therefore described as one
version and converted as another, with no error, and `compare` -- four
opens for two URLs, to answer whether two objects are the same -- is the
most exposed. One open is one pin, so the phase removes that by
construction rather than by adding a cross-check.

Implementing it found three things the survey could not. First, the
saving came in below the gate the operator set. Step 11a measured
`instar convert -O raw <url> <file>` of `cirros-qcow2` (20.7 MB on
disk, 112 MiB virtual) against `tests/helpers/range_server.py` over
TLS, which it extended to count accepted connections and completed
handshakes apart from requests and to wait a set number of milliseconds
before accepting and before replying. With 25 ms injected, the run
made two connections, two handshakes and 28 requests, two of the ranges
asked for twice (the `bytes=0-0` pin and the first 64 KiB block,
which the second fetcher asks for again because its cache is cold); the
median was 1.732 s over seven runs. The cost divides into a fixed part
of 0.113 s (`info` over the URL minus `info` over a `file://` URL, which
nets out the fetcher spawn and confinement) and 2.59 injected waits for
one accept and two repeated requests, so 0.178 s, or 10.3 per cent of
that run. The share falls as the image grows, because the cost is fixed
and the conversion is not: `debian-12-sfagent` (467 MB) is 0.147 s of
28.705 s, half a per cent. The gate was about ten per cent of a
representative convert, so it was not met, and the phase landed for the
correctness property below instead; the optimisation is what the change
also happens to do. Anyone weighing a similar saving should read the
figures as a floor, since the fixture charges one wait for the connect
and the handshake together where a network charges each.

A direct before-and-after, taken once the change had landed, with both
binaries driven by one script and server in one sitting, agrees with the
decomposition rather than correcting it: median 0.959 s to 0.838 s with
no injected latency and 1.686 s to 1.540 s at 25 ms, a saving of 0.121 s
and 0.146 s, or 12.6 and 8.7 per cent. The sitting matters. Two runs of
the same measurement minutes apart differed by more than the saving
does, and a comparison across sittings appeared to show 0.386 s.

On the wire the one open is one connection and one handshake where there
were two, 26 requests where there were 28, and no repeated byte range.

Second, the two-pin defect was seen and not merely argued. Against a
binary built before the change, `tests/test_http_one_object.py` serves
`cirros-qcow2` on the first connection and a different object on every
later connection under the same URL -- keyed on the connection, because
the second open is always a second connection and a request count has no
fixed boundary. With a same-format copy of the first object that had 64
bytes flipped at 11/20 of its length, the old binary exits zero, having
made two connections and 28 requests, and writes an image whose digest
matches neither object. The test is now a regression test, and passes
against the branch's binary with one connection and an output identical
to the first object's conversion. The copy had to be chosen: converting
it alone had to succeed and differ, and flips at 55, 65 and 75 per cent
did, while 85 per cent produced an object that did not convert at all.

Third, the property is per input, not per operation. `compare` opens
once for each of its two URLs and pins each independently, correctly,
because they are two objects; the test asserts that one open reads one
object and says nothing stronger.

**12. Whole-body sources and `--spool`.** Split out of phase 8 on
2026-12-12 and appended for the same reason phase 11 was: the push
audit is referred to by number nowhere, so appending renumbers nothing.
Open question 6 resolved on 2026-11-18 that a server which cannot serve
a byte range is refused by name, "with `--spool` as an explicit opt-in
that says what it is doing and where it is writing", and phase 5
shipped the refusal naming the flag. Honouring it is not a flag. Three
things have to be built underneath it.

The fetcher cannot *open* a file: phase 4 gave it a deny-all Landlock
ruleset and a syscall allowlist with no `open`. It can nonetheless write
one, which phase 12's survey established and this paragraph originally
denied: `write`, `writev`, `close` and `recvmsg` are all in the remote
backend's allowlist (`src/fetch/src/confine.rs:393-402`, `:451`), the
Landlock ruleset adds no rule anywhere but governs path-based access and
so does not reach a descriptor that arrived over a socket, and
`SCM_RIGHTS` passing is already how the fetcher comes to hold the
connection it serves (`src/crates/fetch-protocol/src/wire.rs:49-56`). So
the body can be drained straight to a descriptor the privileged side
creates, caps and removes, without either confinement layer moving.
Either way that side gains a job it has never had -- creating a file
whose size a remote server dictates -- and with it a size cap, a
disk-full path, a cleanup path and `O_EXCL`-and-no-symlink temp-file
handling. Second, `refusal_at_open`
(`src/fetch/src/remote.rs:279-299`) refuses a `200` outright, so there is
no code path on which a whole body is read at all. Third, the client's
reads are random-access by construction, so a sequential source has to be
drained to a file before the guest starts rather than served through the
same seam -- which is also why it needs no sequential read mode once
drained, only a status for the drain's own outcome.

Phase 8's survey found the promise load-bearing in three places; phase
12's found a fourth and corrected two of the line numbers. They are
`client.rs:176`, the sentence itself; `client.rs:1010-1017`, a unit test
asserting that the sentence names the flag; `docs/info.md:229-234`; and
`tests/test_info_http.py:494-517`, whose `--spool` assertion is at
`:512`. So the alternative to building it is reversing open question 6
and rewording all four. What shipped also promises less than the question
settled on: the text says only that `--spool` is something instar "does
not have yet", and nothing about what it does or where it writes, so the
flag's contract is designed in phase 12 rather than inherited. The
operator chose on 2026-12-12 to build it, later.

!!! note "In this project"

    The Execution phases are `Phase | Plan | Status` table each
    master plan carries, so the record goes in a `Merged` column
    added after `Status` — last, so that a row which omits it still
    reaches `Status`. Most phases here land as their own pull
    request and the cell holds that one merge commit; a phase that
    landed directly on `develop` records its `first..last` range
    instead. The audit phase itself runs `PUSH-AUDIT.md` over the
    union of those ranges rather than over `git diff develop...HEAD`,
    which is empty once the phases have merged.

    The obligation starts with plans written from here on, and with
    any plan still open that carries an audit phase. Plans that were
    already `Complete` when the rule arrived are not being backfilled,
    so a `Phase | Plan | Status` table with no `Merged` column is a
    plan that predates this, not a plan that has drifted from it.

<!-- shared-block: plan-phase-landing v2 -->
Phase landing (shared block; do not edit -- the canonical copy
lives in shakenfist/development at
`templates/shared-blocks/plan-phase-landing.md`):

A plan's status and a repository's review state both live in files
that every branch would otherwise rewrite. Left alone, that turns
each of them into a merge-conflict hot spot, and it spends a pull
request and a full CI run on a change that is entirely prose.
Three rules keep them out of the way.

- **A phase is closed out in the first commit of the next phase,
  not in a pull request of its own.** By the time the next phase
  branches, the previous one has merged, so its merge commit is
  known and its `Merged` cell can record the thing the push-audit
  phase actually needs. This is the only ordering that works: a
  phase cannot record its own merge commit, and a separate
  close-out pull request buys that record at the price of a round
  trip. The close-out sets the finished phase's `Status` and
  `Merged` cells and the plan's row in `docs/plans/index.md`, and
  it is committed before the next phase's own work, so that the
  branch never claims the plan is further along than the default
  branch is.

- **The last phase closes itself out.** The push-audit phase is
  the last row of every plan, so no next phase will carry its
  close-out. Where the audit raises findings, the plan is not
  complete until they are resolved or declined. The test for who
  carries the cell is whether a pull request lands *after* the
  audit phase's own: that one is the carrier, and it can record
  the audit phase's merge commit, which by then is known.

  Two orderings leave no carrier, and neither is worth a
  follow-up pull request opened for the sake of one cell. Where
  the audit finds nothing, nothing follows the audit phase. Where
  the audit raised findings but their pull requests landed while
  the audit phase was still in review, nothing follows it either
  -- and that is the common ordering rather than the exception,
  because an audit phase that runs more than one review round is
  most of them, and a finding is usually fixed as soon as it is
  found. In both the phase sets its own `Status`, and the plan's
  index row, to `Complete` in its own pull request and records no
  `Merged` cell; where the findings landed first it names their
  pull requests in the row instead, so what the audit produced is
  still reachable from the table. The push-audit row is the only
  row permitted to omit the cell. The column exists so that the
  push-audit phase can reconstruct what to audit; the audit phase
  is last, so nothing ever reads its own row.

- **`REVIEWS.md` is not pruned or regenerated in a pull request
  that changes code or documentation.** Editing a reviewed file
  stales its mark, and adding or removing an in-scope file moves
  the header count, but neither is the landing pull request's
  business. `prune` regenerates the file whether or not it dropped
  anything, so the `prune-reviews` workflow heals both on the next
  push to the default branch. Pruning from a branch is also wrong
  more often than it is right, though not for the reason it first
  appears: `prune` compares each stamp against `HEAD`, which on a
  branch is the branch tip, so it drops the marks for the files the
  pull request itself touched while keeping marks the default
  branch has already pruned. Committing that state merges a review
  file computed from a stale tree, and can resurrect marks
  `prune-reviews` has already removed. Accumulated staleness is
  reported by the `review-coverage` audit, which recomputes
  coverage against `HEAD` and raises an issue once the backlog is
  worth a review session.

  **A review session is the exception**, and it is not optional
  tidiness: `stamp` regenerates `REVIEWS.md` as well as writing the
  marks, and the rows, the sidecars and the marks are committed
  together (see `docs/code-review-tracking.md`). Where a repository
  requires a pull request to reach its default branch, that is how
  a review session lands, so "not in a pull request" is about the
  kind of change, not the mechanism.

These rules assume phases land one after another. Where two phase
branches are open at once, each closes out only the phase it
directly follows.
<!-- shared-block-end -->

!!! note "In this project"

    instar does not track per-file human review: there is no
    `REVIEWS.md`, no `prune-reviews` workflow and no
    `docs/code-review-tracking.md`, so the third rule has nothing to
    act on here until that tracking arrives. The first two rules
    apply as written to the `Phase | Plan | Status | Merged` table
    each master plan carries: the next phase's first commit sets the
    finished phase's `Status` and `Merged` cells and its row in
    `docs/plans/index.md`, and the push-audit phase closes itself out.

<!-- shared-block: plan-status-vocabulary v1 -->
Plan status vocabulary (shared block; do not edit -- the canonical
copy lives in shakenfist/development at
`templates/shared-blocks/plan-status-vocabulary.md`):

A status cell -- in the master plan's own Execution phase table, and
in the row `docs/plans/index.md` carries for the plan -- holds
exactly one of these terms and nothing else:

- `Proposed` -- written down as a concept, not yet scheduled.
- `Not started` -- scheduled, but no work has begun.
- `In progress` -- work has begun and has not finished.
- `Blocked` -- cannot proceed until something outside the plan
  changes. Say what, in the plan.
- `Complete` -- the work is done.
- `Abandoned` -- deliberately dropped without being done.
- `Superseded` -- replaced by another plan, which the plan names.

The term is the whole cell. No dates, no phase arithmetic, no
parenthetical qualifiers, no summary of what happened: a status is
read to decide whether a plan still wants attention, and prose in
that column has repeatedly grown until it could no longer be read
either by a person scanning the table or by tooling. Detail belongs
in the plan file, and a one-line summary belongs in the index's own
Intent column.

Matching is case-insensitive, so `In Progress` is accepted, but the
spelling above is the one to write.
<!-- shared-block-end -->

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

    Phases involving deep protocol research, format-spec
    interpretation, or architectural decisions (call-table
    changes, new operations, new shared crates, security
    boundary changes) should be planned at high effort. Phases
    that are mechanical or follow well-established patterns can
    be planned at medium effort.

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

    The external references that push a step to high effort are
    format specs, the qemu-img source, and the KVM/virtio docs.
    The non-obvious constraints a brief should always state are
    memory layout, the 768KB guest binary cap, the `no_std`
    requirement of the format crates, and the call table
    boundary.

    Format-conversion work is the usual reason to need a
    large-context model: it tends to span the source format
    parser, the destination format writer, the call table, and
    the host-side glue at the same time.

    A worked brief for this codebase: instead of "add tests for
    the QCOW2 L2 parser", write "add tests for
    `parse_l2_entry()` in `src/crates/qcow2/src/lib.rs`. Use the
    adversarial fixtures in
    `instar-testdata/adversarial/qcow2/` (cluster boundary
    edges, OFLAG_COMPRESSED set with extended L2 cluster,
    refcount underflow). The function takes `(entry: u64,
    cluster_bits: u32)` and returns `Option<L2Entry>`."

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

    - [ ] `make instar` builds and `make lint` is clean.
    - [ ] Guest binaries pass `make check-binary-sizes` (768KB
          limit per operation).
    - [ ] `make test-rust` and the relevant
          `make test-integration` targets pass.
    - [ ] `pre-commit run --all-files` passes.

## Administration and logistics

### Success criteria

We will know when this plan has been successfully implemented
because the following statements will be true:

* `make instar` builds and `make lint` is clean.
* Guest binaries pass `make check-binary-sizes` (768KB limit).
* All Rust unit tests pass (`make test-rust`).
* All Python integration tests pass (`make test-integration`).
* `pre-commit run --all-files` passes.
* `cargo tree -p instar` gains no HTTP, TLS or async-runtime
  dependency, and the generated `.deb` and `.rpm` dependency lists
  gain no new shared library.
* The fetcher is started before the VMM opens `/dev/kvm` and holds
  no descriptor but its socket, asserted by a test that reads
  `/proc/<pid>/fd`.
* Confinement is applied, and whatever the running kernel refuses is
  reported rather than silently skipped.
* A read-only operation on an `https://` input produces
  byte-identical output to the same operation on the downloaded
  file, across the read-side format roster.
* A sparse source transfers materially less than its virtual size,
  measured rather than asserted.
* A URL is refused by name for mutating operations, for outputs, and
  for image-supplied backing-file references.
* The VMM's framing parser has a `cargo-fuzz` target.
* Documentation in `docs/` describes the feature, and
  `docs/security.md` states what the partition does and does not
  cover.
* `ARCHITECTURE.md`, `README.md` and `AGENTS.md` have been updated
  as needed.

### Documentation index maintenance

When creating a new master plan from this template, update
the following files in `docs/plans/`:

* **`index.md`** — add a row to the *Master plans* table
  with the creation date, a link to the plan, a one-line
  intent summary, the initial status, and links to each
  phase plan file. Keep the table in chronological order.
* **`order.yml`** — add an entry for the new master plan
  so it appears in the documentation navigation bar. Phase
  files should *not* be added to `order.yml`.

When all phases of a plan are complete, update the status
column in `index.md` to *Complete*.

<!-- shared-block: plan-closeout-sections v1 -->
Plan close-out sections (shared block; do not edit -- the
canonical copy lives in shakenfist/development at
`templates/shared-blocks/plan-closeout-sections.md`):

### Future work

We should list obvious extensions, known issues, unrelated bugs we
encountered, and anything else we should one day do but have
chosen to defer to here, so that we do not forget them.


* **Queue depth greater than one.** The real fix for serialised
  latency is for the guest to have several reads outstanding, which
  would speed up local operation too. It is much wider than this
  plan -- it changes the call table and every operation's read loop
  -- and this plan works around it with host-side readahead instead.
* **The guest's wait is a busy poll, and phase 1 made its cost
  unbounded.** `do_request` spins on `core::hint::spin_loop()` with no
  yield, so a host read that takes N seconds now burns a vCPU core for
  N seconds where the old spin budget capped it at about 1.3 s before
  failing. That is a non-issue against a local disk and exactly the
  case this plan creates: a remote backing store with multi-second
  cache misses and roughly 164,000 serialised round trips would spin
  at 100% for the whole transfer. Making the wait yield -- an `hlt`
  woken by the completion interrupt, or a notification MMIO exit --
  was addressed to phase 3 or phase 6, where the latency arrives.
  Phase 3 did not take it, and phase 6 declines it: it changes how
  every guest I/O waits, local operations included, and the failure
  of a wrong version is a guest that sleeps and is never woken. It is
  issue #1070. It pairs with the queue-depth entry above
  because both are changes to how the guest waits. Raised as a
  `consider` item on the phase 1 review.
* **Remote output**, which needs a writer that does not seek
  backwards, or a staging file, and is a different feature.
* **Authentication**, deliberately excluded by open question 7. If
  it ever arrives, the credential belongs in the fetcher and never
  in the VMM, and the error paths from phase 8 have to be revisited.
* **Remote backing chains**, which would need a URL allowlist
  analogous to the existing path allowlist, and a decision that
  open question 9 currently answers with "never".
* **The FUSE deployment pattern.** An unprivileged HTTP-to-FUSE
  mount (`httpdirfs`, `rclone mount`, or a small `instar-httpfs`)
  gives the same partition with no change to `BackingStore` at all,
  and the kernel page cache does the caching and readahead. It is
  worth documenting as a zero-code alternative even though
  `/dev/fuse` is not reliably available in containers. Phase 1 is a
  prerequisite for it too, since FUSE read latency also blocks the
  VMM's I/O thread.
* **`nbdkit` as an alternative front end**, which would deliver most
  of this feature today at the cost of speaking a negotiated
  protocol in the privileged process.
* **Issue #860**, the 512-byte-per-request `create` path. It writes
  an output, which no URL can reach, so it is not a driver for the
  cache and readahead; it is worth fixing at source for local images
  alone.
* **Redundant per-cluster reads, and a per-call fetcher budget.** Instar
  reads each 64 KiB block once per cluster it holds, over any input
  (#1071, the read-side sibling of #860); phase 6's block cache fixes
  only the remote symptom. And the fetcher's `Source` seam has no
  per-read deadline, so a retry inside a decorator starts a fresh
  budget (#1072).
* **The fetcher has no `RLIMIT_AS`, so the block cache's bound is the
  only thing holding its memory down** (#1181). Phase 6 enforced the bound in
  `CachingSource` and measured peak `VmRSS` at 35-40 MB across replays
  that evict many times, and declined `RLIMIT_AS` because it would have
  to be measured against `ureq` and `rustls` allocation first. That
  decision was recorded in phase 6's risk table as "Recorded in Future
  work" and was never actually written down here; it is now.
* **The negotiated fetch block is 512-aligned but not necessarily a
  power of two** (#1075). Reached when the socket datagram ceiling is
  64 KiB or less, it costs one unasked-for block per straddling read, so
  the over-fetch criterion phase 6 set holds by a property of the
  shipping default rather than of the protocol. The fix that removes the
  class is to round the negotiated block down to a power of two.
* **Caching across invocations**, so that chain discovery and a
  following convert do not refetch the same headers in separate
  runs.
* **The VMM installs no logger unless `--verbose` is passed**
  (`main.rs`'s single `init_verbose_logger` call), so every
  diagnostic record in the binary is discarded by default, not only
  guest I/O errors. Wider than #924 was, and filed as **#931**,
  which weighs always installing the logger at a lower level
  against documenting the current behaviour as deliberate.
* **`copy` reports a failed read as success.** Every `send_error`
  path in `src/operations/copy/src/main.rs` returns before the single
  `send_complete(..., true)` at the end, and the host's `run_copy`
  neither requires a completion nor inspects one, so a failed read
  gives exit 0, no message outside `--verbose`, and a silently short
  output file. Filed as **#930**; the host half is the one that
  matters, since `run_copy` should require a completion the way the
  other operations' hosts do.
* **Carrying the virtio status byte into the guest's I/O helpers.**
  `do_request` reduces it to `status == VIRTIO_BLK_S_OK`, and
  `read_sector`, `write_sector` and `flush` return `bool`, so
  `shared::IoFailure`'s `status` field is unused. Widening those three
  signatures would let the guest say why.
* **Issue #849** (convert and dd keep their output file when the guest
  fails) stays out of scope. The phase 1 plan's Measurements section
  records that qemu-img keeps its own output on the same failure,
  which is evidence for whoever takes it.
* **Issue #932** (fixed elsewhere: #945, 2026-11-22, `8ed88fc9`),
  a virtqueue error the host cannot read, which was never completed
  and so hung the guest once the wait became unbounded. Every
  trigger is an instar bug rather than image-supplied data, and the
  fix is shared fatal state plus a way to kick the vCPU out of
  `KVM_RUN`, so phase 1 documented the case in
  `docs/guest-architecture.md` instead of fixing it. It is the one
  real cost of removing the spin budget.
* **Issue #933**, `docs/testing.md`'s test-structure list naming 11 of
  35 test modules. Phase 1 added its own two and the shared rig, and
  marked the list as curated rather than complete; completing it, with
  a CI guard in `tools/ci/check-test-partition.py`, is the fix.
* **#932 was to be fixed in phase 3, and was fixed before it.**
  Phase 1 made the guest's wait unbounded and made the host complete
  a failed request with an error status, which is what makes a remote
  read's failure survivable; an error the host could not *read* was
  still never completed, and phase 3 multiplies the ways the host can
  fail to answer by putting a socket and another process behind every
  read. #945 fixed that on 2026-11-22 (`8ed88fc9`), so phase 3
  inherits the fix rather than carrying it, and phase 3's planning
  removed the instruction from its section above.
* **The host's own reads of the input path, for phase 5.** Phase 3's
  survey named three that are not the device's bytes:
  `std::fs::metadata` on the input for the apparent size and
  `metadata.blocks()` for the disk-size column, the VMDK flat
  descriptor preflight, and a LUKS probe. **There is no LUKS probe**,
  and the item is struck rather than carried: phase 5's survey could
  not find one and phase 5's last step re-checked, finding that the
  only `std::fs` read left in `run_info` after the input is opened is
  of the `--luks-passphrase-file` path, which is a file named on the
  command line and not the input. LUKS is detected and unlocked in the
  guest. What the re-check did find in its place is a fourth read
  nobody had listed: `std::fs::canonicalize` of the reported name in
  the info printer, which falls back to the name it was given, so a
  URL prints as itself and needed no change. A `file://` input still
  resolves to a path, so phase 3 left all of them alone and its output
  stayed byte-identical to the path case. Phase 5 is the first phase
  with no path, and each read is now routed through the client,
  derived from the protocol, or refused. What `disk size` means for a
  source with no allocated block count was **measured** against real
  `qemu-img` rather than guessed: see entry (viii) of phase 5's plan.
* **Phase 6's thread-per-request design cannot work as written.**
  Open question 3 settles the cache and readahead in the
  fetcher with a thread per outstanding request. Phase 4 set
  `RLIMIT_NPROC` 0 in the child before `exec` and left `clone` off
  the syscall allowlist, so the fetcher cannot create a thread at
  all. Found by phase 5's survey on 2026-12-05 and recorded here
  rather than resolved: phase 6 either argues for raising
  `RLIMIT_NPROC` and allowing `clone` -- which widens the sandbox for
  a performance feature, and needs to be argued as such -- or
  concurrency inside the fetcher becomes non-blocking I/O over a
  single thread, with the readahead a pipeline rather than a thread
  pool. Phase 5 then measured the same wall one phase earlier and
  **the HTTP client does not need a thread**: the probe lowered its
  own `RLIMIT_NPROC` to zero before the request and still succeeded
  over TLS, `/proc/self/task` held one entry throughout, and no trace
  contained a `clone`, `clone3`, `fork` or `vfork`. The one thread
  ureq can create is in its default resolver, and only when a timeout
  is set; supplying a resolver, which this design requires anyway
  because the fetcher must not resolve, removes that path entirely.
  So the single-thread constraint is survivable for the client, and
  phase 6's question is only about its own concurrency, which phase 6
  declines: see the phase 6 section.
* **Two of phase 5's decisions bind phase 6's, and would be easy to
  undo by accident.** The fetcher does not pool connections -- it has
  one at a time and takes every replacement from the privileged side
  -- and its transport answers its own liveness question from cached
  state rather than probing the socket. That is why `ioctl` is on
  neither syscall policy, and a pooling transport would put it back.
  The per-request deadline is pushed onto the connection with
  `setsockopt`, which *is* allowed, and is what turns a stalled
  server into a `Timeout` status rather than a silence the privileged
  side has to time out. A readahead that wants several requests in
  flight would have to reach that through the protocol rather than
  through a second connection, because the fetcher cannot make one,
  and phase 6's survey found that route closed too: the VMM client
  sends one request at a time and rejects any reply that is not for
  it.
* **`--no-pin`, for a source that offers no validator.** Phase 5's
  decision 5 refuses a source with neither a strong `ETag` nor a
  `Last-Modified`, at open, by name, because there is no way to notice
  it changing underneath a read of many thousands of round trips. A
  weak entity tag does not count either, since `If-Range` compares
  strongly. If anyone meets such a server in practice, the relaxation
  is a flag that accepts the risk explicitly rather than a silent
  fallback -- and it should say what it is giving up, because the
  failure it enables is an image stitched out of two sources rather
  than an error.
* **An explicit opt-in to the address deny list, wider than
  loopback.** Phase 5's decision 7 refuses a name whole when any one
  of its addresses is denied, which is the decision in that phase most
  likely to be argued with: it breaks a split-horizon DNS answer, and
  the reason it is right is that picking the addresses that pass lets
  a hostile or compromised resolver choose which of its answers instar
  connects to. `INSTAR_FETCH_ALLOW_LOOPBACK` arrived in phase 5
  because the feature could not otherwise be tested at all, and it
  forgives loopback and nothing else. Two questions are left. Whether
  it and `INSTAR_FETCH_TRUST_ANCHOR` should be flags or
  security-config keys rather than environment variables: flags were
  declined because `info`'s flag surface is snapshot-tested for
  `qemu-img` parity, so two new flags would move those snapshots for
  a reason unrelated to parity, but a config key has no such problem.
  And whether a private-range opt-in is wanted for somebody reading
  images off a server inside their own network, which is the real use
  the deny list gets in the way of. Both are one function to change,
  and phase 5's deny-list tests are table-driven.
* **A mid-read failure says less than it should, for phase 8.** A
  source whose validator changes under the read, or a body that stops
  early, is detected and the read fails -- but the failure happens
  while the guest is reading, so the user of a default run sees the
  host's generic "no result received from guest" and the status's own
  sentence is on the fetcher's bounded stderr, visible only under
  `--verbose`. Every failure refused *at open* renders its sentence
  correctly, because the status travels on the init reply. Fixing it
  means teaching the host to prefer a backing-store failure over its
  generic guest-failure message, which is an error path shared with
  every operation rather than anything about HTTP -- which is why it
  is phase 8's, the phase named for failure semantics and UX, and not
  phase 5's. Phase 5 amended its own definition of done to claim only
  what holds rather than keep a tick that overclaimed, and documented
  it as a known limitation.
* **The measured datagram ceiling, for phase 6's block-size
  decision.** On a stock Linux host a socket pair that asks for the
  largest buffers is granted 425984 bytes an end, giving a
  425952-byte datagram ceiling; a pair left alone gets 212992 and
  212960. The kernel clamps a request to `wmem_max` and then doubles
  it, so neither figure follows from the sysctl by inspection. The
  negotiation settles on the 64 KiB default rather than either, and
  phase 6 raising that default is a change to one constant, because
  the headers and the requested buffers are already built for the
  256 KiB maximum -- but it would buy nothing, since the guest asks
  in 64 KiB units and a larger block only changes how a larger read
  is divided, so phase 6 leaves it alone and grows the HTTP fetch
  instead. Phase 2 also saw the ceiling fail with `ENOBUFS` on a
  fragmented host.

* **Whatever routes the fetcher's stderr into a log in phase 5 owns a
  rate a peer sets.** Phase 3 did not solve this; it gated the problem.
  The child's stderr follows the caller's `--verbose` and is
  `/dev/null` otherwise, so by default nothing reads it at all. Once
  the bytes come from a server, one line per refused or non-`Ok`
  request is a volume the server chooses, and the routing that makes
  it visible needs a bound or a sample of its own.
* **kvm-ioctls 0.25.1 opens `/dev/kvm` with `O_CLOEXEC`, for phase 4.**
  Measured in the registry copy: `Kvm::new()` calls
  `open_with_cloexec(true)`, which opens with `O_RDWR | O_CLOEXEC`, and
  the crate offers `open_with_cloexec(false)` for callers who want
  otherwise. Phase 3 spawns the fetcher before `Kvm::new()`, so the
  descriptor cannot cross the `exec` for two independent reasons. The
  ordering is the one instar owns, since the flag is a default in a
  dependency that a bump could change, so phase 4's descriptor-hygiene
  test should keep asserting the whole set rather than lean on either.
* **User and mount namespaces for the fetcher, declined in phase 4.**
  Measured 2026-11-26: `unshare(CLONE_NEWNS)` alone is `EPERM`
  unprivileged and succeeds only with `CLONE_NEWUSER` in the same
  call, so the mount namespace costs a user namespace. Inside one the
  fetcher holds a full capability set over its own namespace, a
  strictly larger surface than it has now, and the layer is
  unavailable in the container tier where the unit tests run, so it
  could not be tested where it matters. What it would buy -- no
  reachable path, no reachable network -- the deny-all Landlock
  ruleset and the syscall allowlist already buy, and more precisely.
  Worth revisiting if a later backend has to open something, which is
  the case namespaces are actually for; a fetcher that opens nothing
  is not it.
* **The fetcher panics if its stderr goes away.** Its diagnostics are
  `eprintln!`, which panics on `EPIPE`, so a caller whose stderr closes
  while a fetch is in progress turns a diagnostic into a panic and a
  non-zero exit. Found while measuring the syscall policy in phase 4,
  which had to allow the panic path's own calls so that the panic
  presents as a panic rather than as a policy violation. The fix is to
  write diagnostics in a form that can fail without unwinding; it is
  not phase 4's, because the behaviour predates it.
* **The fetcher inherits the caller's environment.** A library named in
  `LD_PRELOAD` is loaded into the fetcher and can make syscalls no
  measured allowlist covers, so the fetcher dies on a policy violation
  under a preloaded library, a sanitiser or a profiler. The caller who
  set that variable already holds the authority the partition protects,
  so this is a diagnosability problem rather than a hole -- and the
  privileged side naming the signal is what makes it diagnosable.
  Clearing the environment before the `exec` is the obvious answer and
  was not taken in phase 4, because the fetcher is installed beside
  libraries a packaged layout may need a path for, and that needs
  measuring against the packages rather than asserting.
* **A failing `subTest` loses its test's result under stestr, for
  phase 9.** Found proving a mutation in phase 4 and not caused by it:
  every test in `TestInfoFileUrl` loops over fixtures inside `with
  self.subTest(...)`, and when one subtest fails the test's own result
  never arrives. The mutated run reported `Ran: 7, Passed: 3, Failed: 1`
  with three workers at `N/A`, and the one test alone under
  `--concurrency 1` reported that no tests ran, although every subtest
  failure and its message were printed in full. A regression there is
  therefore red as a truncated run, not as a named test, and
  `tools/ci/check-stestr-run.sh` is what refuses it. Phase 9 should
  decide whether the fixture loop stays a `subTest` or becomes a
  generated test per fixture.
  Phase 9 decided: a generated test per fixture, in the two remote-input
  suites only; the rest of the repository is a separate change.
* **Fuzz the fetcher-side header parsers.** `src/fetch/src/remote/headers.rs`
  parses `Content-Range`, `ETag` and `Last-Modified` from bytes a server
  chooses, and has no fuzz target. See phase 9's plan for why that is a
  ranking and not an omission, and what would reverse it.
* **A killed fetcher is reported once, in a sentence the privileged
  side writes, for phase 8.** Phase 4 made the report unconditional
  because a signal death is abnormal whatever the caller's flags, and
  put the wording in the VMM. Phase 8 owns failure semantics and
  should treat that sentence, including the claim that `SIGSYS` is
  instar's bug, as the starting point and not as settled wording.
* **`run_check` and `compare_images` called `std::process::exit`, which
  blocked phase 7; phase 7 removed it.** The fetcher is reaped by a `Drop`, and a `Drop`
  does not run on `exit`. `info` returns its errors through `main`, so
  phase 3 is unaffected, but a URL cannot be wired into `check` or
  `compare` until each returns its errors through `main` instead.
  `panic = "abort"` is set nowhere, so a panic does unwind and reap.

* **An unreadable trust anchor renders as
  `Error: Custom { kind: NotFound, ... }`.** The right sentence is in
  there, wrapped in an `io::Error`'s Debug scaffolding, because the
  anchor is read on a path that returns `io::Result` while every
  sibling refusal returns a `String`, and the runtime prints a fatal
  error with `{:?}`. It is cosmetic -- a hostile anchor path with
  control characters is still escaped -- and the fix is to report a
  configuration refusal as the string type its siblings use, which
  means touching how the open path reports configuration errors
  generally. That is phase 8's subject.
* **`ureq = "=3.5.2"` pins ureq and nothing it depends on.** No
  `Cargo.lock` is tracked, so `rustls`, `ring` and the rest of the
  TLS stack float within their own ranges from one build to the next.
  The pin is load-bearing for ureq itself, because the connector seam
  is in its `unversioned` module, but a reader could reasonably
  assume it covers which TLS stack runs inside the sandbox, and it
  does not.

* **`copy --verify` is accepted and silently does nothing.** The host
  sets `COPY_CONFIG_FLAG_VERIFY` in the guest config
  (`src/vmm/src/main.rs:15892`), and the copy operation reads
  `should_skip_zeros()` and never `should_verify()`
  (`src/operations/copy/src/main.rs:44-49`); the helper at
  `src/shared/src/lib.rs:1866` has no caller anywhere in the tree. The
  flag is written and never read, so a user who asks for the read-back
  that `--help` promises gets none and no warning. Found while wiring
  `copy`'s remote input in phase 7, unrelated to this plan and not
  fixed in it, because a read-back is the operation's own behaviour
  rather than anything to do with where its input comes from. Worth an
  issue of its own; the fix is guest-side, in the copy operation's read
  loop.

* **`copy` has no page in `docs/`.** Every other subcommand has one --
  `info`, `convert`, `dd`, `check`, `compare`, `measure`, `map`,
  `bench`, `snapshot`, `create`, `resize`, `rebase`, `commit`, `amend`
  and `bitmap` -- and `copy` has neither a page nor a row in
  `docs/index.md`. Found in phase 7 while adding a line and a link to
  each page for an operation that now accepts a URL: `copy` was the one
  operation with nowhere to put it, so it appears in
  `docs/remote-input.md`'s table without a link. Writing a command's
  first user guide is not this plan's work, which is why it is here
  rather than done.
* **The fetcher has no bound on memory or processor time.** Three
  resource limits are set on it before the `exec` -- no new process, no
  core dump, and a small descriptor ceiling -- and neither address
  space nor CPU time is among them, so a fetcher that a hostile server
  has taken over can consume as much of both as the machine will give
  it. Phase 10's audit surfaced this while checking the claim that a
  compromised fetcher can do nothing but return bytes; the threat model
  now names it alongside the absent whole-operation deadline, which is
  documentation rather than a fix. Whether to set either limit is a
  judgement about what a legitimate fetcher needs at peak, which wants
  measuring rather than guessing, and the readahead cache's own bound
  is the obvious starting point.
* **Nothing reads a remote fetcher's descriptor set** (#1182). The test that
  reads `/proc/<pid>/fd` of a live fetcher and asserts the whole set
  rather than the absence of one descriptor covers the file backend
  only. A remote fetcher receives its connection over the socket after
  the `exec`, so its descriptor set at steady state is a different set
  and is asserted nowhere. Phase 10 found this while deciding what the
  threat model may claim, and the section is written to claim only what
  the file-backed read-back supports.
* **A chunked-transfer decoder, so that a server with no
  `Content-Length` could be spooled.** Phase 12 drains a whole body
  only when it knows the length in advance; a chunked reply is refused
  rather than decoded. Deferred by phase 12 and recorded here at its
  close-out.
* **A `--spool` that copies only when the server forces it.** The flag
  as shipped is the operator asserting that a whole-body copy is
  acceptable, so it spools whenever the source needs it. A mode that
  spools only on a range-less `200`, and streams otherwise, would need
  its own flag and its own contract. Deferred by phase 12.
* **No end-to-end test of the `SIGXFSZ` backstop.** The spool writer's
  size cap is enforced twice, by the privileged side's own accounting
  and by `RLIMIT_FSIZE` on the fetcher, and only the first is covered
  by a test. The second fires as a signal, which is awkward to provoke
  from the integration harness. Deferred by phase 12.
* **The windowed tests' server rig should come out of
  `src/fetch/src/remote/tests.rs`** (#1183). Drain and window cases now
  share one file large enough that the source-size ratchet carries a
  raised baseline for it; extracting the rig would let both shrink.
  Deferred by phase 12, and phase 13's audit then found the same rig
  hand-rolled in four places across two crates, which is the same
  extraction seen from the other end and is why the two share an issue.

### Bugs fixed during this work

This section should list any bugs we encounter during development
that we fixed. You should also scan the project's issue tracker,
where one exists, for directly related issues that we should
either resolve as part of this master plan or at least be aware of
while planning it.


* **The guest spin budget**, issue #923, reproduced on
  2026-11-18 (open question 5): one host read slower than about a
  second failed the operation. Fixed in phase 1: the guest now waits
  for the host to complete the request.
* **convert's reporting of an I/O failure**, issue #924, from the
  same reproduction: a bare "convert operation failed" at exit 1,
  with no mention of I/O unless `--verbose` was passed. Fixed in
  phase 1: `convert` and `dd` now name the image, the offset in
  decimal and hex, and the errno, at exit 1. The truncated output
  file left behind is #849, not part of #924.
* **The LUKS inner-format probe**, issue #926. The `&&`-chained
  `read_input_sector` call in `convert_native_luks` was not a
  silent-zero-fill bug but a transient-failure misdetection: a failed
  read of the first payload sector looked like "no QCOW2 magic", so a
  LUKS-wrapped QCOW2 was converted as a flat payload at exit 0. Fixed
  in phase 1: a failed read of a sector that exists now fails the
  operation.
* **A host-side hang, found and fixed with no issue of its own.**
  `BlockDevice::do_read` propagated a backing-store failure without
  completing the virtio request, so once the guest's wait became
  unbounded an ordinary `EIO` hung it forever. A failed request is now
  completed with `request_status::IOERR`. This commit and the guest
  wait change are a pair for a bisect: between them, one host read
  error hangs `convert`.
* Issue #860 (`create` issues one 512-byte virtio request per
  sector) is adjacent rather than in scope: it writes `create`'s
  output, which no URL reaches, so it cannot make the remote case
  pathological and is not a driver for phase 6.
* **Three descriptors in the VMM were not close-on-exec**, found in
  phase 5 and fixed there. `IoEvent::new` and
  `IoEventWithMatch::new` created their eventfds with `EFD_NONBLOCK`
  alone, a test helper in the I/O thread used `pipe` rather than
  `pipe2`, and an output-finish test opened a FIFO without
  `O_CLOEXEC`; the fetcher inherited them. Found by phase 4's own
  assertion that the child holds exactly five descriptors, which
  failed twice in five full `make test-rust` runs with the child
  holding two extra and never when the crate was run alone.
  Production was saved by ordering rather than by flags -- every
  operation starts its fetcher before the first `IoEvent` -- so what
  this stopped being is a property that depends on nobody reordering
  two lines. Worth recording for the reading it invites: the flake
  was real evidence of a real leak, and treating a test that asserts
  a process-wide property as merely flaky under load would have
  buried it.
* **A test in the `file://` class was about to reach the public
  internet, green.** `test_info_safe.py`'s `REFUSED_SCHEMES` still
  named `http` and `https` after phase 5's third step turned both
  schemes on, so `test_a_scheme_instar_does_not_serve_is_refused_by_name`
  was running `instar info https://example.com/disk.qcow2`. It would
  have *passed*: the assertions are that stderr names the scheme and
  does not say "No such file", and a resolution failure satisfies
  both. So the test would have resolved a public name on every CI run
  and, on a runner with egress, connected to somebody else's server,
  while staying green. Fixed in phase 5, with the comment saying why
  the two schemes are not in that list. The general lesson is in
  `docs/testing.md`: a test that resolves a public name is a defect
  even when it passes.

No open issue tracks remote or streaming input; a search of the
tracker at planning time found none.

### Back brief

Before executing any step of this plan, please back brief the
operator as to your understanding of the plan and how the work you
intend to do aligns with that plan.
<!-- shared-block-end -->
