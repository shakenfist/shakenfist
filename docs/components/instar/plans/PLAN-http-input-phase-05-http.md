# HTTP input phase 5: the HTTP backend

## Status: Complete

## Planning effort

High. This phase changes a security boundary, changes the wire
protocol, and adds the plan's first third-party dependency. The
project's guidance puts security boundary changes, protocol changes
and new shared crates at high effort, and this phase is all three at
once.

Review effort: high. The master plan asks for a high-effort review of
any phase that moves the confinement, and the decision in the next
section moves where a policy is enforced rather than only what it
denies.

## Decisions already taken by the operator

**The parent resolves, pins and connects; the fetcher is handed a
connected socket.** Decided 2026-12-05, after the survey established
that phase 4's confinement permits no network at all and that an
address policy enforced inside the fetcher could not bind a
compromised fetcher. The three designs put were: the parent connects
and passes the descriptor; the parent resolves and policy-checks and
the fetcher connects to the address it is given; and the fetcher does
all of it behind a widened sandbox. The first was chosen.

What follows from it, and is therefore not reopened by this plan:

* the fetcher never holds `socket` or `connect`, so the address
  policy is not advisory -- a fetcher compromised by a hostile server
  cannot dial the metadata service, because it has no way to make a
  socket;
* Landlock stays deny-all with no rules, so the sandbox needs no
  access to `/etc/resolv.conf`, `/etc/hosts` or `/etc/nsswitch.conf`
  and no NSS module may be loaded;
* DNS rebinding is not defended against, it is structurally absent:
  the name is resolved once, an address is pinned, and every
  connection and reconnection the parent makes goes to that address;
* the privileged process gains `getaddrinfo` and `connect`. That is
  the honest cost, and it is not an HTTP client: no TLS stack, no
  header parser and no redirect follower enters `instar`.

## Scope

**In.** `instar info https://host/path` and `instar info
http://host/path`, end to end, reading only the bytes the image's own
metadata asks for. The parent resolving, policy-checking, pinning and
connecting. Descriptor passing over the existing control socket. The
fetcher's HTTP/1.1 and TLS client over an inherited socket: the
ranged-GET probe, sizing, validator pinning, ranged reads, retry and
backoff, and the mapping of every failure onto the protocol's closed
status vocabulary. A second named syscall policy for the HTTP
backend. The protocol statuses this needs. The host-side reads that
assume the input has a path. A test server that can be told to
misbehave.

**Out, and where it goes instead.** The block cache, coalescing and
readahead are phase 6. `--spool` and the whole-body fallback for a
server that cannot range are phase 8, and so is the wording of a
SIGSYS death. Every operation other than `info` is phase 7, which
owns the refusal-by-name policy across all eighteen `Kvm::new()`
sites; this phase refuses on the `info` path alone, exactly as phase
3 did. Credentials of every kind are refused for v1 by open question
7: no `.netrc`, no bearer token, no `--header`, and a URL carrying
userinfo is refused by name. Image-supplied URLs are phase 7 to
enforce and phase 10 to write up. Remote output is refused
throughout. The full fault-injection rig is phase 9; this phase
builds the minimum it needs to prove its own failure paths.

## What the survey found

Surveyed 2026-12-05 at `9fb87e8e`. The master plan's phase 5 section
was written on 2026-11-18, before any phase ran, and the survey
found it materially incomplete rather than merely stale: it describes
the HTTP client and says nothing about the three other systems the
phase has to move. Findings 6, 7, 14 and 15 are the ones that
changed the shape of the phase. The corrections named in findings 5,
6, 11, 15 and 16 were made at source in `PLAN-http-input.md` and
`docs/plans/index.md` in the same commit that added this file, so a
later step must not redo them.

**1. The fetcher and its serving loop.** Package `instar-fetch` at
`src/fetch/` (`src/fetch/Cargo.toml:2`), a workspace member
(`src/Cargo.toml:3`), depending on `fetch-protocol` and `libc` and
nothing else (`src/fetch/Cargo.toml:19-20`). `main` is at
`src/fetch/src/main.rs:135`. `serve()` at `:250` adopts the two
inherited descriptors, reads the capacity from the file's metadata at
`:278-288`, applies confinement at `:307`, does the init exchange at
`:310`, and then runs a blocking `recv` loop at `:319` calling
`answer()` at `:341`.

**2. The backend seam is a read seam and nothing more.** `trait
Source` is private to `src/fetch/src/main.rs:102` with one method,
`read_at`; `impl Source for File` is at `:108`; `answer` and
`read_source` take `&dyn Source` (`:417`, `:497`). It carries no
capacity, no identity, no error vocabulary and no construction path,
and `serve()` hard-codes `File` with the capacity computed outside
the trait and passed separately as a `u64`. The argument parser
demands exactly two descriptor numbers and refuses a non-regular file
(`:159`, `:279`). So "slot an HTTP backend in beside the file
backend" understates the work: the seam has to grow three of the four
things a remote source needs. Phase 4's own plan cites `main.rs:372`
for this trait, which is now `:417` and `:497`.

**3. No HTTP, TLS, URL or DNS code exists anywhere in the tree.** No
manifest names `ureq`, `rustls`, `reqwest`, `hyper`, `http`, `url`,
`native-tls`, `openssl`, `webpki`, `ring`, `hickory` or `trust-dns`,
and no source file mentions `TcpStream`, `ToSocketAddrs`,
`getaddrinfo`, `IpAddr`, `Range:`, `ETag`, `Last-Modified`,
`Content-Length`, `169.254`, `backoff` or `spool`. Note that
`src/Cargo.lock` is gitignored (`src/.gitignore:4`) and stale, so it
is evidence that nothing is *declared*, not proof that nothing
arrives transitively; finding 4 is the argument that matters.

**4. `cargo tree -p instar` cannot change.** `instar` is the
privileged binary at `src/vmm` (`src/vmm/Cargo.toml:2`, `[[bin]]` at
`:12-14`). `instar-fetch` is not a dependency of `instar` or of any
other crate -- the only references to it are its own manifest and the
packaging asset lines at `src/vmm/Cargo.toml:48`, `:75` and `:110`.
`instar` depends on `fetch-protocol`, which depends only on `libc`.
Adding a dependency to `src/fetch/Cargo.toml` therefore cannot enter
`instar`'s tree, which makes the master plan's verification
condition structurally satisfied rather than something to be careful
about. It is still worth running, because a careless edit could add
the crate to the wrong manifest.

**5. The master plan's "make instar builds only the VMM" finding is
stale: it has been fixed.** Phase 2's survey found that `make instar`
built the VMM package rather than the workspace, so a new binary
would not be built or packaged. `src/build.sh:340-352` now builds
`vmm` and then `fetch`, with the reason in the comment at `:344-346`;
`Makefile:237` and `:263` refuse to package when
`target/release/instar-fetch` is missing; `.github/workflows/release.yml:173`
copies it; and `tools/ci/check-glibc-floor.sh` already runs against
it (`release.yml:161`, `functional-tests.yml:689`). Open question 8
is satisfied and needs no work in this phase.

**6. Phase 4's confinement permits no network, on two independent
counts, and the Landlock half is deliberate.** The ruleset sends only
`handled_access_fs` (`src/fetch/src/confine.rs:163-167`), and the
comment at `:155-162` says why: "the network and scope policies are
not this layer's business, and what they would deny is denied
outright by the syscall policy instead". So Landlock does not forbid
connecting; the syscall filter does, and it is the only thing that
does.

**7. The syscall policy, measured.** `FILE_SOURCE_POLICY` at
`src/fetch/src/confine.rs:238`, applied unconditionally by
`apply()` at `:499` -- `Confinement` carries no backend field. The
measured list of 11 (`:252-282`) is `recvfrom`, `pread64`, `sendto`,
`write`, `close`, `exit_group`, `brk`, `mmap`, `munmap`, `gettid`,
`futex`. The margin list of 10 (`:294-328`) is `mremap`, `madvise`,
`mprotect`, `writev`, `getrandom`, `clock_gettime`, `rt_sigreturn`,
`restart_syscall`, `sigaltstack`, `rseq` -- note that `getrandom` is
already allowed, which TLS needs. Absent from both: `socket`,
`connect`, `recvmsg`, `read`, `open`, `openat`, `poll`, `epoll_*`,
`clone`, `nanosleep`, `getsockopt`, `setsockopt`. `FILTER_CAPACITY`
is 48 (`:343`) with a compile-time assertion at `:348-354` covering
the file policy's entries. Phase 4's tests assert that `socket`,
`socketpair`, `connect`, `bind` and `open` are killed
(`src/fetch/src/confine/tests.rs:106-112`, `:321-347`), so those
tests are the specification of what this phase must not quietly
undo.

**8. The parent's limits.** Set in `pre_exec`
(`src/vmm/src/fetch/mod.rs:606-628`, constants near
`src/fetch/src/confine.rs:62`): `RLIMIT_NPROC` 0, `RLIMIT_CORE` 0,
`RLIMIT_NOFILE` 8, and `PR_SET_NO_NEW_PRIVS`. `RLIMIT_NPROC` 0
forbids threads, which constrains the HTTP client choice in decision
9 and contradicts phase 6's stated design (finding 16).

**9. The protocol already reserved this phase's error vocabulary.**
`RESERVED_STATUS_FIRST` 6 to `RESERVED_STATUS_LAST` 11
(`src/crates/fetch-protocol/src/wire.rs:102-105`), documented at
`:126-131` in the order `NOT_FOUND`, `FORBIDDEN`,
`RANGE_UNSUPPORTED`, `SOURCE_CHANGED`, `NETWORK`, `TIMEOUT`, and
"documented rather than defined: adding one is a deliberate change to
this enum and to the sentence that renders it". The live `Status`
enum is `:134-151`. The same doc comment states the rule this phase
must honour: the vocabulary "is a closed set owned by the privileged
side ... the sentence a user reads is written here, from a number,
never by the peer". No HTTP status text, no server header and no
error body may reach the user.

**10. What the client already does, and will not redo.** The
advertised capacity is read once at init (`client.rs:169`, doc
`:12-14`) and never re-read. `read_at` zero-fills wholly and partly
past the advertised capacity without a round trip (`client.rs:235-244`,
doc `:219-224`). `DEFAULT_REPLY_TIMEOUT` is 60 s (`client.rs:65`),
which is the window any open-time probe and its retries sit inside.
`InitRequest` is 16 bytes (`wire.rs:INIT_REQUEST_LEN`) with no URL
field, and `InitReply`'s reserved `flags` field is rejected by every
decoder when non-zero -- so neither message can carry a target or a
validator today.

**11. The host side has no variant for an input with no path.** `enum
InputSource { Path, FileUrl }` (`src/vmm/src/fetch/mod.rs:70`) always
reduces to a path, and `run_info` binds `input_path` at
`src/vmm/src/main.rs:14451-14453`, which then feeds the VMDK
descriptor preflight (`:14544`), `std::fs::metadata` for the size and
`st_blocks` (`:14562-14566`), and `--chain` (`:14468`). The comment
at `:14553-14560` names this phase as where that stops being true.
One correction to the master plan's Future work: it lists a "LUKS
probe" among the host-side reads, and the survey could not find one
on the `info` path; grepping `luks` and `probe_luks` in `main.rs`
found nothing matching. Step 5f re-checks before accepting that the
item is wrong.

**12. The refusal machinery to edit is already in one place.**
`REFUSED_SCHEMES` at `src/vmm/src/fetch/mod.rs:85-102` names `https`,
`http`, `s3` and `nbd` with "does not accept ... yet; pass a local
path", and `classify_input` (`:174-189`) refuses any other scheme
generically. Phase 3 put the table there specifically so this phase
turns `https` on by editing it. `parse_file_url` (`:122-160`) is
hand-written and refuses a query, a fragment, a `%`, a NUL and a
non-localhost authority, with a module comment that "a real parser
belongs with the first protocol that needs one". This phase is that
protocol.

**13. Nothing of this phase's scope exists yet, in any form.** No
ranged GET, no `Content-Length` sizing, no `206` probe, no
`ETag`/`Last-Modified` handling, no retry or backoff, no redirect
handling, no scheme or address policy, no link-local or RFC1918 deny,
no address pinning. Only the refusals of finding 12.

**14. ureq's connector seam exists, and ureq calls it unstable.**
ureq 3 exposes a `Connector`/`Transport` seam -- in
`ureq::unversioned::transport`, which its own documentation describes
as unstable -- and a published third-party connector builds a
`TcpStream`, wraps it in a custom `Transport` with ureq's
`LazyBuffers`, and returns it. A connector that adopts an inherited
descriptor instead of calling `TcpStream::connect` is the same shape,
so decision 1's design is reachable through ureq rather than against
it. This is from ureq's documentation and a third-party example, not
from a build in this tree: step 5a measures it against the pinned
version before anything compiles against it, and decision 9 names the
fallback.

**15. Open question 4's reasoning for rustls is wrong, though its
conclusion survives.** The question says rustls is "memory-safe Rust"
and that "a C TLS stack would show up in the package metadata, and
rustls will not". rustls' built-in crypto providers are `aws-lc-rs`,
which is the default and wants `cmake` at build time, and `ring`,
behind a crate feature; both wrap C and assembly. A pure-Rust
provider exists only as the third-party `rustls-rustcrypto`, whose
own project describes its performance as inferior to ring's. From
rustls 0.24 the providers moved out into separate crates. So C enters
the *fetcher's* package whichever provider is chosen. The conclusion
still holds, for a better reason than the one written down: the C is
in the confined process, behind a deny-all Landlock ruleset and a
syscall allowlist, and is not in `instar`. Corrected at source.

**16. Phase 6's stated design contradicts phase 4's limits.** Open
question 3 settles cache and readahead in the fetcher with
"thread-per-outstanding-request". `RLIMIT_NPROC` 0 and an allowlist
with no `clone` forbid threads outright. Not this phase's problem to
solve, but it is this phase's problem to record, because phase 5
chooses whether the HTTP client needs a thread and would otherwise
discover the same wall by accident. Recorded in the master plan's
Future work against phase 6.

**17. What phases 1-4 deferred here.** The three host-side path reads
(`PLAN-http-input.md:1244-1255`), with the instruction that the disk
size question be *measured* against real `qemu-img` on a remote
source rather than reasoned about. The fetcher's stderr rate, which a
peer sets and whatever routes it into a log must bound or sample
(`:1267-1272`). Phase 4's plan also states the shape this phase must
take: "phase 5 adds a second policy instead of loosening this one"
(`PLAN-http-input-phase-04-confinement.md:71-74`) and "one named
policy per backend" (its decision 17, `:392-396`).

## Decisions

**1. The parent resolves, pins and connects.** The operator's, above.
Everything below is downstream of it.

**2. The target never enters the fetcher's argv.** `/proc/<pid>/cmdline`
is readable by any process of the same user, and open question 7
requires that a signed URL stay out of output. The fetcher learns its
request target, `Host` value and scheme over the control socket,
after it has confined itself, not from `argv`. This also means the
fetcher cannot be run by hand against a URL, which is a small loss
worth taking.

**3. The init exchange changes shape, and `VERSION` becomes 2.**
Today the fetcher sizes the source before confining and answers
`InitRequest` with the capacity. For HTTP the capacity is only
knowable after a network round trip, which must happen after
confinement and after the socket arrives. So the parent sends a new
variable-length `OpenRequest` -- scheme, `Host`, request target,
and the connected descriptor as `SCM_RIGHTS` -- and only then the
init exchange, whose reply carries the capacity the probe measured.
`VERSION` goes to 2. The fetcher and `instar` ship in the same
package and are always the same build, so the version is a tripwire
rather than a compatibility surface, and bumping it is cheap and
honest. A version-1 peer must be refused with the existing
mismatch path.

**4. Sizing is `206` plus `Content-Range`, and a `200` is refused by
name.** The probe is one ranged GET of `Range: bytes=0-0`. A `206`
yields the total from the `Content-Range` header, which is the size.
A `200` means the server ignored the range and is offering the whole
body, which this phase refuses as `RANGE_UNSUPPORTED` with a sentence
naming `--spool` as the phase-8 opt-in. The master plan's "sizing
from `Content-Length`" is imprecise: on a ranged reply
`Content-Length` is the length of the range, not of the source, and
sizing from it would under-report every image by the whole file.
Corrected at source.

**5. The source is pinned by validator, and anything but `206`
afterwards is `SOURCE_CHANGED`.** The probe records the `ETag`, or
`Last-Modified` when there is no `ETag`. Every subsequent ranged GET
carries `If-Range` with that validator, so a server whose object
changed answers `200` with a whole body instead of `206`; any reply
after a successful probe that is not `206` is therefore
`SOURCE_CHANGED`, and so is a `412`. A source offering neither
validator is refused at open, by name, because there is no way to
notice it changing underneath a 164,000-round-trip read. Future work
records `--no-pin` as the relaxation if anyone meets a server like
that in practice.

**6. A redirect is `Unsupported`, not a new status.** The reserved
vocabulary has no entry for a redirect, and `Unsupported` already
means "well formed but asks for something this fetcher does not
implement", which is exactly a `3xx` that is not followed. The
sentence the privileged side renders for it names redirects and says
to pass the final URL. This adds no status and no code beyond the
mapping.

**7. The address policy is a deny list, applied in the parent, and a
mixed answer refuses the name.** After resolution and before any
connection: deny loopback, link-local (`169.254.0.0/16`,
`fe80::/10`), RFC1918 (`10/8`, `172.16/12`, `192.168/16`), CGNAT
(`100.64/10`), multicast, the unspecified address, IPv4-mapped IPv6,
and IPv6 unique-local (`fc00::/7`). If *any* address a name resolves
to is denied, the name is refused rather than the surviving addresses
being tried. That is the decision a reviewer is most likely to argue
with, and the reasoning is in the risks table.

**8. One connection at a time; a reconnection is a request to the
parent, and always goes to the pinned address.** The fetcher cannot
make a socket, so when a connection fails it asks for another over
the control socket and the parent connects to the address pinned at
open, never re-resolving. Retry and backoff are the fetcher's, since
it owns the request; the socket is always the parent's. Bound the
reconnections per read and the total elapsed time, and map exhaustion
to `NETWORK`. The 60 s reply timeout of finding 10 is the outer bound
and the backoff schedule must fit inside it.

**9. ureq with rustls in the fetcher's crate, with the provider
pinned explicitly, and a named fallback.** Open question 4's choice
stands. Prefer the `ring` provider over the default `aws-lc-rs`,
because `aws-lc-rs` wants `cmake` at build time and the release image
is not known to carry it -- but measure both in the image rather than
assume, since finding 15 means the provider is now a deliberate
choice rather than a detail. Trust anchors are compiled in; nothing
is read from the filesystem, because Landlock denies it. **The
fallback, if step 5a finds the connector seam cannot adopt an
inherited descriptor or needs a thread:** rustls directly over the
inherited socket with a hand-written HTTP/1.1 ranged-GET client in the
fetcher. That is a few hundred lines against a closed surface --
ranged GET, three response headers, chunk-free bodies -- and it is
cheaper than reopening decision 1. Record the rejected alternatives
open question 4 asks for: `reqwest`, `libcurl`, and exec'ing
`curl --range` per block.

**10. Extra trust anchors are read by the parent and passed over the
protocol.** A consequence of decision 1 worth stating because it is
what makes HTTPS testable offline: the fetcher cannot open a PEM
file, so a test or an operator supplying an additional trust anchor
has the *parent* read it and pass the DER in the `OpenRequest`. The
fetcher's Landlock deny-all stays intact and the integration suite can
mint a throwaway certificate instead of reaching the public internet.

**11. The three host-side path reads, each answered rather than
deferred.** The device capacity already comes from the protocol via
`BackingStore::open_remote`. The `disk size` column has no answer over
HTTP and is rendered as a dash, not a zero and not the virtual size --
and step 5f **measures** what real `qemu-img info` prints for a remote
source before settling the rendering, because the master plan requires
that question be measured and because matching `qemu-img` is this
project's standing contract. The VMDK descriptor preflight and
`--chain` both resolve sibling paths and are refused by name for a URL
input, on the `info` path only.

**12. The misbehaving server is this phase's, and minimal.** A
`http.server` subclass in the integration suite that serves ranged
GETs and can be told to ignore `Range`, to change its `ETag`
mid-transfer, to close mid-body, to redirect, to answer `404` and
`403`, and to stall past a deadline. It goes in one module the suite
already claims so `tools/ci/check-test-partition.sh` stays green.
Phase 9 owns the full rig; this is the floor that proves this phase's
own failure paths.

## Steps

One commit per step, with the subject given in the brief. The steps
are sequential and share the worktree: every one runs
`pre-commit run --all-files` and `make test-rust`, which two
concurrent steps would trip over. On a cold `src/target` run
`make instar` before `make test-rust`, since they share one target
directory with different container images and the dev image's build
script dies in the release image. Do not run `make test-ci` or
`make test-integration` on this host; they take the machine down
through page-cache pressure. Run the touched test classes and let CI
run the suite.

**Step 5a gates the rest of the phase.** Steps 5b to 5h compile
against its answer, so it stops for the back brief before anything
else starts.

| Step | Effort | Model | Isolation | Brief for sub-agent |
|------|--------|-------|-----------|---------------------|
| 5a | high | opus | none | **Measure the dependency and the seam, and write down what you measured.** No production code in this step beyond `src/fetch/Cargo.toml`, and revert even that if it does not build. Work inside the release image (`make instar`), because the host has no Rust toolchain by policy. Establish, each with the command and its output recorded in this plan's `## Measurements` section: (i) the ureq version that builds in that image, and whether its `Connector`/`Transport` seam can adopt an **already-connected descriptor** rather than calling `TcpStream::connect` -- write the smallest connector that wraps a `TcpStream` built `from_raw_fd` and drive one plain-`http` request over a socket the test opened itself, since finding 14 is from documentation and a third-party example and not from this tree; (ii) whether that path needs a thread, which `RLIMIT_NPROC` 0 forbids (finding 8); (iii) `ring` versus `aws-lc-rs` -- which builds in the release image, whether `cmake` is present, and what each adds, since finding 15 means this is a choice and not a detail; (iv) `tools/ci/check-glibc-floor.sh` against the resulting `instar-fetch`; (v) `cargo tree -p instar -e normal,build,dev --offline` before and after, which must diff empty (finding 4), and `cargo tree -p instar-fetch` recorded for the record; (vi) the syscalls a TLS handshake and one ranged GET actually make, by running that probe under `strace -f -c` in the image -- this list is step 5e's input and guessing it is the single most expensive mistake available in this phase. If (i) or (ii) fails, say so plainly and recommend decision 9's fallback; do not start building it. Commit subject: `Measure what an HTTP fetcher costs the sandbox.` |
| 5b | medium | opus | none | **Teach the protocol to open a remote source.** In `src/crates/fetch-protocol/`: define the statuses this phase uses from the reserved range at `wire.rs:102-131`, in the documented order and no others -- `NotFound` 6, `Forbidden` 7, `RangeUnsupported` 8, `SourceChanged` 9, `Network` 10, `Timeout` 11 -- updating the `Status` enum (`wire.rs:134-151`), `from_u32` (`:~155-171`), the client's `status_error` table and its sentences (`client.rs:80-107`), the reserved-range test (`wire.rs:~1132`) and the table in the module docs. Every sentence is written here and rendered from a number: no HTTP status text, no server header and no response body may appear in it, per finding 9's closed-vocabulary rule. Add the `OpenRequest` of decision 3 -- scheme, `Host`, request target, optional extra trust anchor (decision 10), carrying one descriptor as `SCM_RIGHTS` -- and the reconnect request of decision 8. Descriptor passing goes in `socket.rs` beside the existing `libc` wrappers, following the `SeqPacketSocket` pattern at `socket.rs:65-130`; `sendmsg`/`recvmsg` with a `cmsghdr`, with the received descriptor set `CLOEXEC` and the message refused if it carries a different number of descriptors than expected. Bump `VERSION` to 2 (`wire.rs:63`) and keep the mismatch refusal working. Extend the decoder's existing fuzz target to the new messages -- this decoder is still the only untrusted parse in the privileged process. Unit tests per message and per status, including a truncated `OpenRequest`, one with a target longer than the negotiated maximum, one carrying two descriptors, one carrying none, and a non-zero reserved field. Commit subject: `Let the fetch protocol open a remote source.` |
| 5c | high | opus | none | **Resolve, police, pin and connect, in the parent.** In `src/vmm/src/fetch/`: add a real URL parser for `http` and `https` beside `parse_file_url` (`mod.rs:122-160`), whose module comment already says a real parser belongs with the first protocol that needs one. Still no crate: `cargo tree -p instar` must not move (finding 4). Refuse userinfo by name (open question 7), refuse a non-default port only if you find a reason to -- otherwise accept it -- and normalise the target so that the `Host` header and the request line are built here, not in the fetcher. Add `InputSource::Url` carrying the parsed parts and **no path**, which is the first variant without one; turn `https` and `http` on in `REFUSED_SCHEMES` (`mod.rs:85-102`), which phase 3 put there for this. Resolve with `ToSocketAddrs`, apply decision 7's deny list to **every** returned address and refuse the whole name if any is denied, with a sentence naming the address family that failed and not the address itself. Pin one address. Connect to it, and pass the descriptor with step 5b's `OpenRequest`. Add the reconnect service of decision 8: a request on the control socket makes a fresh connection **to the pinned address**, never a fresh resolution, bounded in count and elapsed time. Unit tests for the parser and for the deny list -- table-driven over every range in decision 7, in both families, including `127.0.0.1`, `169.254.169.254`, `10.0.0.1`, `100.64.0.1`, `::1`, `fe80::1`, `fc00::1`, `::ffff:10.0.0.1` and a mixed-answer name that must be refused whole. Do not reach the network in a unit test; inject the resolver. Commit subject: `Resolve, police and pin a remote input's address.` |
| 5d | high | fable | none | **The HTTP client, inside the sandbox, over a socket it was given.** In `src/fetch/`: grow the `Source` seam of finding 2 so it carries capacity and identity as well as `read_at`, keeping `File` working unchanged, then add the HTTP source. It is handed a connected descriptor and the `OpenRequest`'s parts; it never resolves, never connects and never opens a path. The probe, sizing and pinning are decisions 4 and 5: one `Range: bytes=0-0`, require `206`, size from `Content-Range`, record `ETag` or `Last-Modified`, refuse a source with neither, refuse a `200` as `RangeUnsupported`. Every later read is a ranged GET carrying `If-Range`; anything but `206` is `SourceChanged`. Map `404` to `NotFound`, `401`/`403` to `Forbidden`, `3xx` to `Unsupported` per decision 6, a timeout to `Timeout`, and a transport failure to `Network` after decision 8's bounded retry and backoff -- requesting a new socket from the parent rather than making one. Reorder `serve()` (`main.rs:250-320`) so confinement is applied **before** the first peer byte and before any network byte, which means before the probe: the capacity now comes from the probe, so it can no longer be read before `apply()`. This is the ordering claim phase 4 made and this step must not break. Keep the stderr diagnostics to one bounded line per failure class, not one per failed request -- finding 17's rate is set by the peer. Tests against a `TcpListener` the test itself opens and a hand-written server in the test, covering each mapping above and a body that stops early. Commit subject: `Serve a remote image over a socket the parent opened.` |
| 5e | high | opus | none | **A second syscall policy, measured, not guessed.** In `src/fetch/src/confine.rs`: add `HTTP_SOURCE_POLICY` beside `FILE_SOURCE_POLICY` (`:238`) and a backend field on `Confinement` selecting it, which is phase 4's decisions 15 and 17 made real -- do not widen the file policy, and do not let the file backend gain one syscall. Build the list from step 5a's measurement (vi), not from reasoning: expect `recvmsg` for the descriptor, `read` and `write` or `recvfrom` and `sendto` for the socket, `getrandom` which is already allowed, and whatever the TLS provider needs; `pread64` should be absent, since this backend has no file. Raise `FILTER_CAPACITY` (`:343`) and extend the compile-time assertion at `:348-354` to both policies. Landlock stays deny-all with no rules -- if you find yourself adding a rule, stop: the design exists to avoid that, and needing one means decision 1 was not implemented. `RLIMIT_NOFILE` 8 (`src/fetch/src/confine.rs:62`) must rise to a measured number, counting stdio, the control socket, the TCP socket and one in hand during a reconnection; `RLIMIT_NPROC` stays 0. Tests in `confine/tests.rs` beside phase 4's: the HTTP policy still kills `socket`, `socketpair`, `connect`, `bind` and `open` -- phase 4's assertions at `:106-112` and `:321-347` are the specification and must pass for both policies -- and the file policy still kills everything the HTTP policy adds. Commit subject: `Allow the HTTP fetcher only the syscalls it needs.` |
| 5f | high | opus | none | **Make `instar info` work on a URL, and answer the host-side reads.** Wire `InputSource::Url` into `run_info`, where `input_path` is bound at `src/vmm/src/main.rs:14451-14453`. Spawn the fetcher before `Kvm::new()` (`:~14232`), as phase 3 established. Then answer each of finding 17's reads: capacity from the protocol, already done; the VMDK descriptor preflight (`:14544`) and `--chain` (`:14468`) refused by name for a URL, on this path only; and the `disk size` column (`:14562-14566`). **Measure before choosing the rendering**: run real `qemu-img info` against an HTTP source and record in this plan's `## Measurements` section what it prints for the disk size, then match it or justify not matching it -- the master plan requires this be measured and the project's contract is parity with `qemu-img`. Decision 11 expects a dash. Also re-check the "LUKS probe" of finding 11: grep the `info` path for it, and if it genuinely is not there, correct the master plan's Future work entry in this step. Update the comment at `:14553-14560`, which names this phase. No plan or phase numbers in any code comment. Commit subject: `Read instar info's input over HTTP.` |
| 5g | high | opus | none | **Prove it end to end, and prove the tests bite.** Build decision 12's misbehaving server in the integration suite, in a module the suite already claims -- run `tools/ci/check-test-partition.sh` and confirm it exits 0. Tests: `instar info` over `http://` and over `https://` with a minted certificate passed per decision 10 produces stdout identical to the same image served `file://`, in both `human` and `json` output, except for the disk-size column that step 5f settled; a server that ignores `Range` is refused naming `--spool`; a server that changes its `ETag` mid-read fails as a changed source; a server with neither validator is refused at open; a `404`, a `403` and a `302` each produce their own sentence and a non-zero exit; a body that stops early and a server that stalls each fail within the bound rather than hanging; `http://127.0.0.1/x`, `http://169.254.169.254/x` and a URL with userinfo are each refused by the parent before any connection, which the test proves by the server never being reached. Then prove the tests bite, per the `mutation-check` skill: break five things in a scratch copy and confirm a **named** test fails for each -- (i) accept a `200` at probe time as if it were a `206`; (ii) drop `If-Range` from the per-read request; (iii) let the address deny list pass link-local; (iv) have the reconnect path re-resolve the name instead of using the pinned address; (v) remove `recvmsg` from `HTTP_SOURCE_POLICY`. Restore from the copy, never `git checkout <dir>`; clear `__pycache__` and bump mtimes after restoring a Python file, since CPython trusts a `.pyc` on (mtime, size) at one-second granularity. Record each mutation and its catching test in a `## Mutation results` section, and classify the run with `tools/ci/check-stestr-run.sh` rather than the totals block, recording the `Ran: N` line as read. Commit subject: `Test instar info over HTTP end to end.` |
| 5h | medium | sonnet | none | **Document it, then close the phase.** `docs/info.md` gains what an `http://` and `https://` input is, what is refused and why -- redirects, userinfo, credentials, a server that cannot range, a source with no validator, a private or link-local address -- and the disk-size column's behaviour. `docs/crates/fetch-protocol.md` gains the new statuses, the `OpenRequest`, descriptor passing, and the `VERSION` 2 bump. Add a page under `docs/` for the remote-input threat model only if phase 10 does not already own it -- check the plan before adding, and leave a summary and a link rather than prose in `ARCHITECTURE.md`. Judge whether `AGENTS.md` needs anything: the rule that the fetcher never resolves or connects is a convention an agent cannot infer from one file, so it probably does -- one line, with the detail in `docs/`. Then fold this phase's findings back into `PLAN-http-input.md`: finding 16 against phase 6, decision 5's `--no-pin` and decision 7's opt-in into Future work, and a note of what step 5a measured about the provider. Check that the corrections this phase's survey made at source are still there and still accurate. Confirm `git diff origin/develop...HEAD -- src/ docs/ tests/ .github/ ':!docs/plans' \| grep -nE 'PLAN-\|[Pp]hase [0-9]\|step 5[a-h]'` prints nothing. Confirm `cargo tree -p instar` still names no crate it does not name on `develop`. Do not change the Execution table's status for this phase; the next phase's first commit closes it out. Commit subject: `Record phase 5's findings in the master plan.` |

## Measurements

Measured 2026-12-05 on kasm (kernel 6.12.118+deb13-amd64, host glibc
2.41, 16 cores), in the worktree `instar-wt-http-p05` at base
`9fb87e8e`. Every command below was run from the worktree root. The
full outputs, the probe source, the probe driver and the traces are in
the step's scratch directory,
`/srv/nobackups/claude-tmp/claude-1000/s/101817134425/scratchpad/step-5a/`,
and each entry names the file it came from.

**How the probe was built and run, because it bounds what the numbers
mean.** This repository's permission policy forbids invoking `cargo`,
`rustc`, `docker run` and `docker build` directly: all Rust work goes
through the Makefile's container targets, and no target compiles a
crate from outside the repository tree. So the probe could not be
built as a standalone crate in the scratch directory. It was built
instead as a cargo *example* of `instar-fetch`
(`src/fetch/examples/connector_seam.rs`), which gives it a `main` of
its own with no test harness around it, is never built by
`cargo build --release` and so can never reach a package, and is
compiled by `make test-rust-one RUST_TEST_CRATE=instar-fetch`. The
file was removed from the worktree when the measuring was done; the
source of record is `connector_seam.rs` in the scratch directory. One
consequence to keep in mind: that build runs in the dev image, not the
release image, so the binary traced below was linked against the dev
image's C library. It runs against the host's glibc 2.41 either way,
which is what chooses the syscalls, and the entry for (vi) says which
of them are that glibc's choice rather than the client's.

### (i) The ureq version, and whether its connector takes a connected descriptor

**Yes, and nothing had to be worked around.** Measured against **ureq
3.5.2**, which is the current stable release
(`https://crates.io/api/v1/crates/ureq` reports
`"max_stable_version":"3.5.2"`, published 2026-11-12).

The seam is at **`ureq::unversioned::transport`**, and that is the
answer to finding 14's open point about the documentation and the
third-party example disagreeing: the traits are
`ureq::unversioned::transport::{Connector, Transport}`, with
`Buffers`, `LazyBuffers`, `Either`, `NextTimeout`,
`ConnectionDetails`, `TcpConnector` and `RustlsConnector` beside them,
and the resolver trait is at `ureq::unversioned::resolver::Resolver`.
ureq's own module documentation says the module does not follow
semver, so the version must stay pinned and a bump is a code change
until ureq stabilises it.

```
$ make test-rust-one RUST_TEST_CRATE=instar-fetch      # builds the example
$ bash <scratch>/run-probes.sh
### plain http, adopted descriptor
seam: first half connected to 127.0.0.1:18801
seam: RLIMIT_NPROC is now 0, so a thread cannot be made
seam: connector adopting fd 3, resolver offered ArrayVec { len: 1, arr: [127.0.0.1:18801] }
SEAM_RESULT ok
adopted_fd true
scheme http
status 206
content-range bytes 0-0/4096
etag "335ffe8bc68e7f09"
body_len 1
body_hex 0b
threads before 1 during 1 after 1
```

The probe plays both halves. The first half connects a `TcpStream` to
a `TcpListener` the test itself opened -- a `http.server` subclass
serving ranged GETs, `range-server.py` in the scratch directory -- and
hands on the raw descriptor. The second half installs a `Connector`
whose `connect` takes that descriptor with `TcpStream::from_raw_fd`,
wraps it in a hand-written `Transport` over `LazyBuffers`, and never
calls `TcpStream::connect`; and a `Resolver` that answers with one
pinned address without resolving anything. The agent is built with
`Agent::with_parts(config, connector, resolver)`. The full run log is
`probe-runs.txt`, and the same thing succeeds over `https://` -- see
(iii) and (vi).

The syscall trace is what proves the connector opened nothing: the
whole process makes **exactly one `socket` and one `connect`**, both
before the descriptor is handed over, and none afterwards
(`strace-full-https.txt`, and `attributed-https.txt` which splits the
trace at the hand-over).

Two things a later step needs:

* **An injected trust anchor works, and the TLS path never touches the
  filesystem.** `ureq::tls::Certificate::from_pem` plus
  `RootCerts::new_with_certs` on a `TlsConfig` passed through
  `Config::builder().tls_config(...)` is enough; the probe verifies a
  leaf signed by a throwaway CA with no public root involved. After the
  descriptor is handed over the trace contains no `openat` and no
  `statx` at all, so decision 10's claim that Landlock can stay
  deny-all is measured rather than assumed. Note that rustls refuses a
  self-signed CA offered as the end entity
  (`CaUsedAsEndEntity`), so step 5g must mint a CA **and** a leaf, not
  one `openssl req -x509`; `mint-certs.sh` in the scratch directory is
  the recipe.
* **`TcpTransport` is not part of ureq's public API.** Only
  `TcpConnector` is re-exported
  (`ureq-3.5.2/src/unversioned/transport/mod.rs:41`), so step 5d
  writes its own `Transport`, as the probe did. That is about forty
  lines: `buffers`, `transmit_output`, `await_input`, `is_open`.

### (ii) Whether that path needs a thread

**No.** Three independent measurements agree, which matters because
`RLIMIT_NPROC` 0 and an allowlist with no `clone` make a single thread
a hard requirement rather than a preference.

1. The probe lowers its own `RLIMIT_NPROC` to zero *before* the
   request (`--nproc-zero`, visible in the trace as
   `prlimit64(0, RLIMIT_NPROC, {rlim_cur=0, rlim_max=0}, NULL) = 0`)
   and the request still succeeds, over plain HTTP and over TLS.
2. `/proc/self/task` holds one entry before, during and after the
   request in every run: `threads before 1 during 1 after 1`.
3. No trace contains a `clone`, `clone3`, `fork` or `vfork`:
   `grep -cE 'clone|fork|vfork' strace-full-https.txt` prints `0`.

The one thread ureq can create is in the resolver and only there.
`grep -rn 'thread::spawn' ` over the vendored sources of ureq,
ureq-proto, rustls, rustls-webpki, rustls-pki-types, webpki-roots and
ring finds one occurrence outside a `#[cfg(test)]` module or the
`_test` feature: `ureq-3.5.2/src/unversioned/resolver.rs:147`, inside
`resolve_async`, which `DefaultResolver::resolve` reaches only when a
timeout is set ("When timeout is not set, we do not spawn any
threads"). Supplying a resolver, which decision 1 requires anyway
because the fetcher must not resolve, removes that code path
entirely. Evidence in `thread-spawn-grep.txt` and
`thread-spawn-gates.txt`.

### (iii) `ring` versus `aws-lc-rs`

**Both build in the release image, so decision 9's stated reason is
wrong -- and `ring` is still the right choice, for a better reason.**

*Is `cmake` in the release image?* No. `src/.devcontainer/build/Dockerfile`
installs exactly `build-essential`, `ca-certificates`, `curl`, `git`,
`protobuf-compiler` and `rpm`, and `cmake` is in none of them. But
that does not stop `aws-lc-rs`: with
`ureq = { features = ["rustls-no-provider", "rustls-webpki-roots"] }`
and `rustls = { features = ["aws-lc-rs", ...] }`, `make instar`
succeeded, and `aws-lc-sys` 0.47.0 built its C and assembly through
its own `cc`-based builder rather than through cmake -- 393 object
files and no `CMakeCache.txt` anywhere under
`src/target/release/build/aws-lc-sys/`. So the premise that the
release image cannot build the default provider is refuted. Logs:
`make-instar-ureq-awslc.log`, `aws-lc-sys-objects.txt`.

| | `ring` (via ureq's `rustls` feature) | `aws-lc-rs` (via `rustls-no-provider`) |
|---|---|---|
| builds in `instar-release` | yes | yes, with no cmake binary |
| `make instar` wall time | 13 s | 18 s (14.78 s in the fetch build) |
| crates cargo compiled | 23 beside `instar-fetch` | those, less `ring`/`untrusted`/`subtle`, plus `aws-lc-rs`, `aws-lc-sys`, `cmake`, `dunce`, `fs_extra`, `jobserver`, `pkg-config` |
| native objects built | 30 | 393 |
| static archive | 6.7 MB `libring_core_0_17_14_.a` | 7.0 MB `libaws_lc_0_47_0_crypto.a` |
| libc symbols its native half references | **`memset`, and nothing else** | `socket`, `connect`, `getaddrinfo`, `freeaddrinfo`, `open`, `fopen`, `read`, `write`, `recv`, `send`, `recvfrom`, `sendto`, `shutdown`, `ioctl`, `fcntl`, `getsockopt`, `setsockopt`, `nanosleep`, `madvise`, `mmap`, `munmap`, `syscall`, `sysconf`, `getauxval`, `getenv`, `tcgetattr`, `tcsetattr`, the `pthread_*` family, and the stdio family |

That last row is the reason to keep decision 9's conclusion after
losing its premise, and it is a better reason than build tooling. The
crypto provider is linked into the half of the partition an attacker
is trying to compromise. `ring`'s native code reaches for one libc
function. `aws-lc`'s reaches for `socket`, `connect`, `getaddrinfo`
and `open` -- in its BIO, socket and file helpers, which the TLS path
does not call, but they are then gadgets resident in the address space
of the process that is deliberately denied those calls. The syscall
filter still stops the call, so this is defence in depth and not a
hole; it is simply free to not have them there. Commands:
`nm --undefined-only` over each archive, output in
`native-libc-symbols.txt`.

Chosen: **`ureq 3.5` with `default-features = false` and the `rustls`
feature**, which selects `ring`
(`ureq-3.5.2/Cargo.toml`: `rustls = ["rustls-no-provider", "_ring", "rustls-webpki-roots"]`
and `_ring = ["rustls?/ring"]`). Note for the record that ureq's
*default* provider is already `ring`, not `aws-lc-rs` -- decision 9
reads as though `aws-lc-rs` had to be steered away from, and it does
not. `default-features = false` is there to drop ureq's `gzip`, which
has no business decoding a ranged read of a disk image.

### (iv) `tools/ci/check-glibc-floor.sh` on the built `instar-fetch`

```
$ tools/ci/check-glibc-floor.sh src/target/release/instar-fetch
glibc floor OK: src/target/release/instar-fetch requires at most GLIBC_2.30 (ceiling 2.31)
```

rc 0, unchanged from before the dependency was added
(`glibc-floor-fetch.before.txt`). **Read this one narrowly.** No code
in `instar-fetch` calls ureq yet, so cargo reports
`warning: unused dependency 'ureq'` and the linker does not pull it
in: the number above is the floor of the binary as it stands, not a
measurement of ureq's code. Step 5d must re-run this once the HTTP
source links. Two reasons to expect it to hold: the release image is
`debian:bullseye`, whose own glibc is 2.31, so a binary built there
structurally cannot reference a higher version; and `ring`'s native
half references only `memset`, which has been in glibc since before
any version this project supports.

### (v) `cargo tree -p instar`, before and after

**No crate enters `instar`.** The closure of the `instar` package is
116 packages before and 116 after, and the two lists are identical:

```
$ python3 -I <scratch>/lock-closure.py src/Cargo.lock instar > closure-instar.before.txt   # before
$ python3 -I <scratch>/lock-closure.py src/Cargo.lock instar > closure-instar.awslc.txt    # after
$ diff closure-instar.before.txt closure-instar.awslc.txt
$ echo $?
0
```

This is a substitute for the command the step names, and the substitution
is deliberate: `cargo tree` cannot be run here, because the repository's
permission policy denies `cargo` and `docker run` directly and no
Makefile target exposes `cargo tree`. `lock-closure.py` walks
`src/Cargo.lock` instead. A lock file's `dependencies` lists are the
union of the normal, build and dev edges with no target filtering and
with optional dependencies included whether or not a feature enables
them, so the closure it prints is a **superset** of
`cargo tree -e normal,build,dev`. That makes it the conservative test
for the question being asked: if the superset does not move, the tree
cannot have moved. A later step with `cargo tree` available should
confirm it, and the definition of done still asks for the real
command.

The `instar-fetch` closure for the record, same caveat about optional
dependencies, is in `closure-instar-fetch.ring.txt` (49 entries) and
`closure-instar-fetch.awslc.txt` (57). The crates cargo actually
compiled, which is the honest count, are in `compiled-ring.txt` and
`compiled-awslc.txt` and are summarised in (iii).

### (vi) The syscalls a TLS handshake and a ranged GET actually make

This is step 5e's input. The lists below are taken from `strace -f`
traces of the probe, split at the exact instant the descriptor is
handed over -- the probe writes a line to stderr immediately before
doing so, and that `write` is in the trace, so the boundary is
measured and not inferred. `attribute-trace.py` does the splitting and
names which of the calls after the boundary are the probe's own
(`write` for its diagnostics, and `openat`/`fstat`/`getdents64` for
its three counts of `/proc/self/task`) rather than the client's.
Everything before the boundary is process start-up and the connecting
half, all of which happens before `apply()` in the real fetcher and so
is outside the policy.

Counts: `strace-count-http.txt`, `strace-count-https.txt`,
`strace-count-https-faithful.txt`. Attributed lists:
`attributed-http.txt`, `attributed-https.txt`,
`attributed-https-faithful.txt`.

| syscall | plain HTTP, one ranged GET | + TLS | + socket deadlines and a second GET on the same connection |
|---|---|---|---|
| `sendto` | 1 | 5 | 6 |
| `recvfrom` | 2 | 4 | 9 (3 returning `EAGAIN`) |
| `mmap` | 2 | 6 | 6 |
| `munmap` | 2 | 4 | 4 |
| `close` | 1 (the socket) | 1 | 1 |
| `getrandom` | - | 7 | 7 |
| `rt_sigprocmask` | - | 2 | 2 |
| `setsockopt` | - | - | 12 |
| `ioctl` | - | - | 6 |
| `exit_group` | 1 | 1 | 1 |

Readings that matter for step 5e:

* **The socket is `sendto`/`recvfrom`, not `read`/`write` and not
  `recvmsg`.** Rust's `TcpStream` uses `send`/`recv` with
  `MSG_NOSIGNAL`, which is where phase 4's measured list already gets
  `recvfrom` and `sendto` for the control socket. So the HTTP backend
  needs no `read` and no `write` for the network. `recvmsg` is still
  required, but for step 5b's `SCM_RIGHTS` hand-over, which this probe
  does not exercise.
* **`pread64` is genuinely absent** after the boundary, as the step
  expected: the two in the trace are the dynamic loader reading libc
  before `main`.
* **`getrandom` is the TLS cost and it is already allowed** -- it is
  in phase 4's margin list. Nothing opened `/dev/urandom`.
* **Three calls are new to both of phase 4's lists:**
  `rt_sigprocmask`, `setsockopt` and `ioctl`. `rt_sigprocmask`,
  together with the `mmap(MAP_DROPPABLE)` beside it, is glibc 2.41's
  vDSO `getrandom` path setting up its per-thread state; an older
  glibc issues a bare `getrandom` syscall and makes neither call. That
  is exactly the class of difference phase 4's margin list exists for,
  so it belongs there rather than in the measured list, and the
  measured list should be re-read on a second distribution before
  release. `setsockopt` and `ioctl` are not glibc's choice but step
  5d's: they appear only when the transport pushes each deadline onto
  the socket with `set_read_timeout`/`set_write_timeout` and probes
  the socket with `set_nonblocking` before the connection pool reuses
  it, which is what ureq's own `TcpTransport` does. A transport that
  enforces its deadlines some other way needs neither. **Step 5d and
  step 5e have to agree on this**, and the cheap way to keep them
  honest is for 5d to set the deadlines and 5e to allow both calls.
* **No `clone`, `poll`, `epoll_*`, `open`, `openat`, `socket`,
  `connect`, `nanosleep` or `futex`** after the boundary in any run.
* The `close` count after the boundary is 3 in the attributed files;
  two of those close the probe's `/proc/self/task` directory handles
  and one closes the socket.

### (viii) What `qemu-img info` prints for a remote source's disk size

**`unavailable`, in words, and the JSON key is omitted entirely.** Not a
dash, which decision 11 expected, and not a zero. Measured at step 5f against
the `qemu-img` on this host, which does speak `http`:

```
$ qemu-img --version
qemu-img version 10.0.13 (Debian 1:10.0.13+ds-0+deb13u1)
$ python3 -I <scratch>/file-range-server.py --file <scratch>/disk-dd.qcow2 --port 0
READY 40639
$ qemu-img info http://127.0.0.1:40639/disk-dd.qcow2
image: http://127.0.0.1:40639/disk-dd.qcow2
file format: qcow2
virtual size: 4 MiB (4194304 bytes)
disk size: unavailable
cluster_size: 65536
Format specific information:
    compat: 1.1
    compression type: zlib
    lazy refcounts: false
    refcount bits: 16
    corrupt: false
    extended l2: false
Child node '/file':
    filename: http://127.0.0.1:40639/disk-dd.qcow2
    protocol type: http
    file length: 4.31 MiB (4521984 bytes)
    disk size: unavailable
```

and in JSON, where the whole key is absent from both the image object and its
protocol child -- the same file served from disk reports
`"actual-size": 4460544` in both:

```
$ qemu-img info --output=json http://127.0.0.1:40639/disk-dd.qcow2
{
    "children": [
        {
            "name": "file",
            "info": {
                "children": [
                ],
                "virtual-size": 4521984,
                "filename": "http://127.0.0.1:40639/disk-dd.qcow2",
                "format": "http"
            }
        }
    ],
    "virtual-size": 4194304,
    "filename": "http://127.0.0.1:40639/disk-dd.qcow2",
    "cluster-size": 65536,
    "format": "qcow2",
    "format-specific": { ... }
    "dirty-flag": false
}
```

Full outputs: `qemu-img-remote.txt` and `qemu-img-local-json.txt` in
`/srv/nobackups/claude-tmp/claude-1000/s/101817134425/scratchpad/step-5f/`.
The server is `file-range-server.py` in the same directory: a `http.server`
subclass serving one file by byte range, which is all `qemu-img`'s curl
driver needs.

**Matched, in both renderings.** `disk size: unavailable` in the human output
for the image and for the `/file` child, and no `actual-size` key in the JSON
for either. Three things that follow and are worth stating:

* Matching is cheap and the alternative is not. A dash would have been
  instar's own invention in the one column the project's contract says must
  agree, and a zero would be worse than either: an image whose allocation
  nobody knows would read as one occupying no space, which is a claim about
  sparseness that no measurement supports.
* Omitting the JSON key makes the format line's trailing comma conditional.
  `actual-size` was always emitted, so the key before it always needed a
  comma; `parallels`, `bochs`, `cloop` and `dmg` emit no `dirty-flag` and no
  format-specific section, so one of those four served over a URL would have
  ended the object on a comma. The emitter now asks whether anything follows
  before deciding, and the JSON is parsed in the step's proof.
* `--ignore-quirks` does not rescue the column. It asks for the true
  filesystem size in place of the computed one, and there is no filesystem,
  so the column stays `unavailable` whichever was asked for. The apparent
  length of a remote object is reported where it belongs, as `file length`.

**One difference from `qemu-img` left deliberately in place**, because it is
not the disk-size column and the definition of done says the rest of the
output stays as it is: `qemu-img` reports the child's `protocol type` as
`http` and its JSON `format` as `"http"`, and drops the child's
`format-specific` and `dirty-flag` members, where instar still says `file`
and keeps both. Changing that is a bundle -- the word for `https`, the JSON
child's shape, and whatever the `s3` and `nbd` schemes will want -- and it
belongs with whichever step owns the child node's rendering, not with the
column this entry measured.

## Mutation results

Measured at step 5g on 2026-12-06, on kasm. Each mutant was made in the
checkout with the pristine file kept in
`/srv/nobackups/claude-tmp/claude-1000/s/101817134425/scratchpad/step-5g/pristine/`
and restored from that copy, never with `git checkout`; the diff of each,
its build log and its test log are in the same directory as
`mutant-<n>.diff`, `mutant-<n>-build.log` and `mutant-<n>-tests.log`. After
the last restore the three files matched their pristine copies by `md5sum`
and `git status` reported no change under `src/`. Every mutant ran under
`timeout`, one per run. No Python source was mutated, so the stale-`.pyc`
hazard did not arise.

| Mutation | Caught by | Where |
|---|---|---|
| (i) accept a `200` at probe time as if it were a `206` -- `if status != 206` becomes `if status != 206 && status != 200` in `remote.rs`'s `attempt` | `test_info_http.TestInfoOverHttp.test_a_server_that_ignores_the_range_is_refused_naming_spool`, on `assertIn('cannot serve a byte range', stderr)`; also `test_a_source_that_changes_under_the_read_fails_as_a_changed_source` | killed in Python |
| (ii) drop `If-Range` from the per-read request | `test_info_http.TestInfoOverHttp.test_every_read_after_the_probe_is_conditional_on_the_pinned_validator`, and that test alone -- 13 of 14 passed | killed in Python |
| (iii) the address deny list passes IPv4 link-local -- the `is_link_local` arm removed from `screen_v4` | `test_info_http.TestInfoOverHttp.test_a_refused_address_is_never_contacted`, on `assertIn('IPv4 link-local address', stderr)` | killed in Python |
| (iv) the reconnect path re-resolves the name instead of using the pinned address -- `PinnedEndpoint` gains the host and `connect_within` resolves it again | `instar`'s `fetch::connect::tests::every_connection_goes_to_the_pinned_address_and_nothing_is_resolved_again` | killed in Rust |
| (v) remove `recvmsg` from `HTTP_SOURCE_POLICY` | `instar-fetch`'s `confine::tests::neither_policy_carries_the_other_backends_calls` and `confine::tests::the_http_policy_leaves_the_remote_serving_loop_every_call_it_makes` | already killed in Rust at step 5e |

No survivors. Four things the exercise established that the row did not
anticipate, and they are the reason it was worth running rather than
asserting:

* **Mutation (ii) is the one that justified writing a test nobody asked
  for.** The obvious test of `If-Range` is the outcome test -- a server that
  changes its validator must fail the read -- and that test *passes* under
  the mutant. A server whose object has not changed answers a conditional
  and an unconditional ranged GET with the same bytes, and the server built
  here reports a changed object by sending a different `ETag` on its `206`,
  which the fetcher notices whether or not it sent the header. So the
  conditional-read property had to be observed on the wire: the server
  records the `If-Range` of every ranged GET and
  `test_every_read_after_the_probe_is_conditional_on_the_pinned_validator`
  reads the record. Without it, mutation (ii) survives a suite that looks
  like it covers validators thoroughly.
* **Mutation (iii) demonstrates the defect rather than only failing.** The
  mutant's run shows `instar cannot connect to http://169.254.169.254:
  connection timed out` -- a real connection attempt to the cloud metadata
  address, routed via this host's default gateway, taking 11.5 s. That is
  the attack the deny list exists for, performed.
* **Mutation (iv) is the same.** The mutant's three connections went to
  `172.66.147.243`, `104.20.23.154` and `172.66.147.243` where the pinned
  address was `93.184.216.34`: the re-resolution both left the screened
  address and returned a *different* answer on the second call, which is
  the rebinding step the pinning removes. Note that the mutant run performs
  a DNS lookup -- the injected dialer connects to nothing -- and that is the
  mutant's doing, not any committed test's.
* **(v) adds nothing at the integration level and was not re-run.** Step
  5e's two failures are a named assertion that `recvmsg` is on the remote
  side of the two policies and a live sandboxed probe that takes a
  connection over its control socket; removing the call fails both. An
  integration-level repeat would have shown the fetcher dying on SIGSYS,
  which is a weaker statement about the same line, so the Rust result is
  cited instead of duplicated. Evidence:
  `.../scratchpad/step-5e/mutant-no-recvmsg.log`.

### Review round one

The round that followed the first automated review added guards of its
own, and the mutations for them are no longer kept in a scratchpad: they
are `tools/mutate/address-policy.sh`, which a later round can re-run and
add to. Ten cases, ten killed, run on kasm on 2026-12-06. Each is a
crate rebuild and one Rust test module rather than a build of `instar`
and an integration suite, because every guard the round added is
reachable from a unit test.

| Mutation | Caught by |
|---|---|
| The NAT64 arm removed from `screen_v6` -- the tree as the review found it | `every_denied_range_is_refused_under_its_own_class` |
| NAT64 narrowed to the well-known `/96`, missing RFC 8215's local-use `/48` | the same |
| The 6to4 arm removed | the same |
| Teredo widened from `2001:0000::/32` to the whole of `2001::/16` | `a_public_address_is_permitted_in_both_families`, on `2001:db8::1` |
| The special-purpose IPv4 arm removed | `every_denied_range_is_refused_under_its_own_class` |
| The benchmarking range widened from `198.18.0.0/15` to `198.0.0.0/8` | `a_public_address_is_permitted_in_both_families`, on `198.17.255.255` |
| The special-purpose arm screened before the broadcast address, so `255.255.255.255` is reported as a reserved range | `every_denied_range_is_refused_under_its_own_class` |
| Any non-empty `INSTAR_FETCH_ALLOW_LOOPBACK` read as a yes -- the reading the review found | `only_an_explicit_yes_forgives_a_loopback_denial`, on `false` |
| A value that is neither a yes nor a no ignored in silence | the same |
| The class-bit shift unchecked again | `a_class_past_the_width_of_the_word_gets_no_bit_rather_than_another_class_bit` |

Two of the ten widen a range rather than removing a check, which is the
half of a deny list's tests that is easy to leave unproven: a table of
refused addresses is satisfied by a screen that refuses everything, and
the permitted rows are the only thing that says otherwise.

### Review round two

The second round's one `fix` item asserted that nothing in
`tests/test_info_http.py` asks for JSON. That is not so --
`test_http_prints_what_a_local_file_prints` has run `--output=json`
against the loopback server since step 5g, parses it and asserts the
allocation key is absent -- but the gap underneath the claim is real and
narrower: none of the five fixtures it loops over is one of the four
formats whose JSON omits the top-level `dirty-flag`, and those four are
the only ones for which a remote source makes `format` the object's last
member. Measured on kasm on 2026-12-06, all four end locally on
`"format": "<name>",` followed by `"actual-size"`, so the branch that
drops the comma is reachable only over a URL and was never taken by a
test.

The round took that, three documentation items and four of the six
`consider` items, and the guards it added have their mutations in the
two standing harnesses rather than in a scratchpad: six cases, six
killed, run on kasm on 2026-12-06.

| Mutation | Caught by |
|---|---|
| The anchor read unbounded again, so `/dev/zero` is read to the end | `an_endless_anchor_is_refused_rather_than_read_to_the_end` |
| `MAX_TRUST_ANCHOR_LEN` not checked after the read, leaving the wire format to refuse the file in a sentence about an open-request field | `an_oversized_anchor_is_refused_by_the_variable_that_named_it` |
| An empty anchor file read as no anchor at all, leaving the public roots in place | `an_empty_anchor_is_refused_rather_than_read_as_none` |
| The notice dropped, so replacing every public root is silent | `an_anchor_that_fits_is_read_and_announced` |
| The init receive back to a bare `?`, which returns owing the peer an answer | `an_init_datagram_the_socket_refuses_is_answered_rather_than_dropped` |
| `after_format` always true, so `format` takes a comma with nothing after it | `test_json_stays_well_formed_when_format_is_the_last_member` |

The last is the round's only integration-level mutant and lives in
`tools/mutate/output-integrity.sh` rather than the address-policy
harness, because it needs a built `instar` and a server; the other five
are in `tools/mutate/address-policy.sh` beside round one's.

Two notes on the shape of the fixes rather than their content. The
`after_format` disjunction now names every key that can follow the
format line -- the format-specific section and the backing filenames
included -- rather than the three that happen to be non-empty for the
formats in the tree today; the round's own `consider` item asked for a
debug assertion instead, and a term is cheaper than an assertion that
only fires in a debug build. And the anchor bound does not cover the
`open` itself: a FIFO with no writer blocks there, which no read limit
reaches, and timing it out would be a second deadline with nothing to
measure it against. That is recorded in the function and in
`docs/info.md` rather than fixed.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| ureq's connector seam cannot adopt an inherited descriptor, or wants a thread, and the discovery arrives in step 5d with four steps built on it | Step 5a measures exactly this before anything compiles against it, and the phase stops for the back brief on its answer. Decision 9 names the fallback -- rustls over the socket plus a hand-written ranged-GET client -- so the recovery is a step's work, not a redesign |
| The deny list is enforced in the parent but the fetcher is handed a descriptor it can do anything with, and "anything" turns out to include `connect` on an already-connected socket | A connected socket cannot be redirected, and the policy of step 5e gives the fetcher no `socket` and no `connect` to make a second one. Step 5g's mutation (v) and phase 4's own kill-tests at `confine/tests.rs:106-112` are what keep that true as the policy grows |
| Refusing a whole name because one of its addresses is private breaks a real user's split-horizon DNS, and the error is baffling | This is the decision most likely to be argued with, and it is deliberate: picking the addresses that pass lets a hostile or compromised resolver decide which of its answers instar connects to, which is the rebind attack with extra steps. The mitigation is the sentence, which names what was refused and why, and a Future work entry for an explicit opt-in. If it proves wrong in practice it is one function to change, and the tests of step 5c are table-driven |
| Confinement moves later in `serve()` to accommodate a probe that needs the network, and the fetcher ends up handling server bytes unconfined -- the exact property phase 4 bought | Step 5d's brief makes the ordering explicit: `apply()` before the first network byte, which is why the capacity must come from the probe rather than before it. The management session reads that ordering in the diff, because no test fails if it is wrong. Consider making it falsifiable in 5d: assert the policy is active by attempting a denied syscall from a test seam before the probe |
| The syscall list is guessed, the fetcher dies with SIGSYS in the field on a path no test took, and the privileged side reads it as a policy violation | Step 5a measures the list under `strace -f -c`, and step 5e builds from the measurement. Phase 4 established the measured-plus-margin shape for exactly this reason; keep both lists and keep saying which is which. Note that phase 4's Future work already flags the SIGSYS wording as phase 8's |
| `aws-lc-rs` needs `cmake`, the release image lacks it, and the failure appears only in CI's fresh resolve rather than locally | Step 5a builds in the release image, which is what CI builds in, and records which provider was chosen and why. `check-glibc-floor.sh` already runs on `instar-fetch` and would catch a floor regression |
| A server-chosen failure rate turns the fetcher's stderr into a flood, which is finding 17 inherited from phase 3 | Step 5d bounds the diagnostics to one line per failure class rather than per failed request. Worth a reviewer's eye: this is the kind of bound that is easy to write and easy to regress |
| The phase is the largest so far, and a step that overruns leaves the tree half-migrated | The step boundaries are chosen so each commits a tree that builds and passes: 5b adds messages nothing sends, 5c adds a parent path nothing reaches, 5e adds a policy nothing selects until 5d and 5f meet. Only 5f turns the feature on |
| `instar info` over HTTPS cannot be tested without reaching the public internet, so the TLS path ships untested | Decision 10's consequence: the parent reads an extra trust anchor and passes it, so step 5g mints a certificate and tests TLS offline. If step 5a finds the client cannot take an injected anchor, say so in the back brief -- it changes what 5g can prove |

## Definition of done

Each item is falsifiable, and the ones needing a suite run say so.

1. `instar info https://host/path` and `instar info http://host/path`
   print stdout byte-identical to `instar info file:///path` for the
   same image, in both `human` and `json` output, except the
   `disk size` column settled by step 5f. (Integration suite.)
2. `cargo tree -p instar -e normal,build,dev --offline` diffs empty
   against `develop`, taken from the same lock state on both sides.
3. `cargo tree -p instar-fetch` names ureq and rustls and a recorded
   crypto provider, and `tools/ci/check-glibc-floor.sh` passes on the
   built `instar-fetch`.
4. The fetcher holds no `socket`, `connect`, `open` or `openat`:
   `HTTP_SOURCE_POLICY` omits them, and phase 4's existing kill-tests
   pass against both policies.
5. Landlock is still deny-all with no rules for either backend --
   `grep` finds no rule-adding call reachable from `apply()`.
6. No filesystem path is read by the fetcher for DNS, trust anchors
   or anything else; the extra trust anchor arrives over the protocol.
7. The reconnect path cannot re-resolve: no resolver call is
   reachable from it, proved by step 5g's mutation (iv) failing a
   named test.
8. `http://127.0.0.1/x`, `http://169.254.169.254/x`,
   `http://10.0.0.1/x` and a URL with userinfo are each refused
   before any connection is attempted, proved by the test server
   never being contacted.
9. A server that answers `200` to a ranged probe is refused with a
   sentence naming `--spool`; a source with neither validator is
   refused at open. A source whose validator changes mid-read is
   detected and the read fails -- but see the amendment below: the
   sentence naming it appears on the fetcher's stderr, at
   `--verbose`, and not in the default output.
10. No sentence a user sees contains text chosen by the server: every
    status renders from a number, per the closed-vocabulary rule at
    `wire.rs:126-131`.
11. `VERSION` is 2 and a version-1 peer is refused.
12. `## Measurements` records, with commands and output: the ureq
    connector result, the thread question, the provider comparison,
    the strace syscall list, and what `qemu-img info` prints for a
    remote source's disk size.
13. `## Mutation results` records all five mutations of step 5g with
    the named test that caught each, or the measurement explaining a
    survivor.
14. No code comment or commit message outside `docs/plans` cites a
    plan file, phase number or step letter.
15. `pre-commit run --all-files` passes with every new file `git
    add`ed first, since it is blind to untracked files.
16. The documentation of step 5h exists and no fact about what is
    refused is stated differently on two pages.

## Execution notes

**Back brief answered 2026-12-05 (AEDT).** Two gates settled before
step 5a ran. The operator chose to **hold the gate after 5a either
way** -- the measurements are reported and the phase stops, even when
ureq works cleanly, so the provider choice and the measured syscall
list are read before step 5b touches the protocol. And this session
**may push the branch and open the pull request** once every step is
committed and the definition of done has been run; it may not merge
it.

**Step 5a, 2026-12-05.** The gate is clear: ureq's connector takes an
already-connected descriptor and needs no thread, so decision 9's
fallback is not used and steps 5b to 5h build on ureq as planned. The
measurements are in `## Measurements`. Three things the step settled
that the plan had left open, and one it added:

* **The seam's location**, which finding 14 could not settle from
  documentation: `ureq::unversioned::transport`, with the resolver at
  `ureq::unversioned::resolver`. ureq documents that module as outside
  semver, so the dependency is pinned and a version bump is a code
  change until ureq stabilises it.
* **Decision 9's preference for `ring` was right, and its reason was
  wrong.** The release image has no `cmake`, but `aws-lc-sys` builds
  anyway through its `cc` path, so the stated reason does not hold.
  `ring` is kept for a better reason the step measured: its native
  half references one libc symbol, `memset`, where aws-lc's references
  `socket`, `connect`, `getaddrinfo`, `open` and `read` -- unreachable
  from the TLS path, but gadgets in the address space of the half the
  sandbox denies those calls to. Noted also that `ring` is already
  ureq's default, so the decision steers away from something that was
  never selected.
* **The syscall list depends on a choice step 5d has not made yet**,
  which is the one thing 5a leaves open. A minimal transport makes
  eight syscalls after the hand-over (`sendto`, `recvfrom`,
  `getrandom`, `mmap`, `munmap`, `close`, `rt_sigprocmask`,
  `exit_group`); one that sets socket deadlines and probes the socket
  before reusing it from a pool adds `setsockopt` and `ioctl`.
  **Settled here so 5d and 5e cannot disagree: 5d sets deadlines and
  does not pool.** Deadlines are how a stalled server becomes a
  `Timeout` status rather than a hang the parent's 60 s reply timeout
  has to clean up, and that is what the definition of done asks for;
  pooling is dead weight because decision 8 gives the fetcher one
  connection at a time and every replacement comes from the parent. So
  `setsockopt` is in step 5e's allowlist and `ioctl` is not -- the
  custom `Transport`'s `is_open` returns cached state rather than
  probing the socket. Phase 4's Landlock mask already handles
  `IOCTL_DEV`, which is a second reason not to want it.
* **An addition beyond the row, kept deliberately:**
  `default-features = false` on ureq, which drops its `gzip` feature.
  A content encoding applied to a ranged read of a disk image would
  break offset addressing outright, so refusing to compile the decoder
  in is better than refusing it at runtime.

Two limits of the step, recorded rather than smoothed over. The probe
was built as a cargo example inside `src/fetch` because this session's
permissions forbid compiling a crate from outside the repository tree,
so it was linked in the dev image rather than the release image; the
syscalls are the host glibc's choice either way, and the entry for
(vi) says which are the library's rather than the client's. And
`cargo tree` cannot be run from this session at all -- `docker run` is
denied and no Makefile target exposes it -- so the closure of (v) was
measured by walking `src/Cargo.lock`, a conservative superset, and
agrees with the structural argument of finding 4 that nothing added to
the fetcher can enter `instar`'s tree because `instar` does not depend
on the fetcher. Definition of done item 2 should be run with the real
command where one is available, which is CI.

### (vii) The shipped client's syscalls, measured at step 5e

The entries above record what step 5a's *probe* made, in two transport
shapes. They stay as that record. This entry is the authoritative list
for the client that actually shipped, measured at step 5e by running
the real `instar-fetch` against a loopback ranged-GET server under
`strace -f`, split at the datagram that hands over the connection: 21
traces across five server behaviours and four build generations, in
`/srv/nobackups/claude-tmp/claude-1000/s/101817134425/scratchpad/step-5e/`.

Fifteen calls after the hand-over: `recvfrom`, `sendto`, `recvmsg`,
`setsockopt`, `write`, `close`, `exit_group`, `brk`, `mmap`, `munmap`,
`getrandom`, `rt_sigprocmask`, `clock_nanosleep`, `gettid`, `futex`.

Three things that list contains and the earlier two did not:

* `brk` and `write` were in step 5d's own trace but not in its
  summary.
* `gettid` and `futex` are the **panic** path, and nobody had them.
  Step 5e measured them deliberately, by handing the fetcher a stderr
  that is a pipe with no reader. Without them a bug in the fetcher
  reaches the privileged side as a policy violation rather than as a
  panic, which is the failure mode phase 4's Future work flags as the
  worst available here.
* `rt_sigprocmask` sits in the measured list rather than the margin,
  against step 5a's advice, on the principle the file itself states:
  measured means seen. It is glibc's vDSO `getrandom` setup, and an
  older library makes neither it nor the droppable mapping.

`ioctl` did not appear in any of the 21 traces, so the decision in the
execution notes holds and the HTTP policy does not carry it.

**Step 5e, 2026-12-05.** The step measured its own inputs rather than
trusting the two earlier reports, and falsified two premises its row
had been given. Both were the management session's, and both are
corrected here rather than in the row:

* **`RLIMIT_NOFILE` does not need to rise, and has not.** The row said
  it "must rise to a measured number", counting a replacement
  connection held while the old one is still open. That does not
  happen: the fetcher closes a failed connection *before* asking for a
  replacement, so two network descriptors never coexist. The measured
  high-water mark is five descriptors in every mode, a bisect puts the
  minimum working limit at five, and the limit is already eight. It
  stays eight; raising it would have loosened the sandbox for nothing.
* **`FILTER_CAPACITY` does not need raising either.** The file filter
  is 27 instructions and the HTTP filter 31, against a capacity of 48.
  What changed instead is the compile-time assertion, which used to
  count the one policy by hand and now takes the longest of an array
  of every policy in a `const fn` -- so a third backend is covered
  without anyone remembering to extend the check. That generalisation
  was not in the row and is kept.

The authoritative syscall list is `## Measurements` (vii), which
supersedes the eight-call figure quoted in step 5a's note above: that
figure was the probe's, and the shipped client makes fifteen.

The step also ran the suite with `INSTAR_REQUIRE_SECCOMP=1` and
`INSTAR_REQUIRE_LANDLOCK=1` and confirmed no test reported itself
skipped, so the confinement tests ran in their strong form rather than
the kernel-cannot-do-this fallback. That is worth repeating in later
steps: this repository has had a green run that silently skipped the
check it existed for.

**Step 5f, 2026-12-05.** The feature is on: `instar info` reads an `http`
and an `https` URL end to end. Four things the step settled that the row had
not, two of which need the operator's agreement rather than only his
knowledge.

* **Every address a server can be bound to on this machine is on the deny
  list, so without an opt-in the happy path cannot be exercised at all.**
  `ip -o addr` on this host offers loopback, one RFC1918 address on the
  local network, three `172.x` container bridges and a dozen `fe80::`
  link-locals: private, loopback or link-local without exception, and CI is
  no different. Decision 7 refuses
  each of them, which is right, and the consequence is that step 5g's
  happy-path tests and this step's own proof have nowhere to put a server.
  The step added one escape hatch, `INSTAR_FETCH_ALLOW_LOOPBACK`, which
  forgives **a loopback denial and nothing else** -- the metadata service,
  the RFC1918 ranges and every other class stay refused whatever the
  environment says, which two table-driven tests assert over the whole deny
  list. A run that honours it prints a line saying so, at any verbosity.
  This is the Future work opt-in decision 7's risks row anticipated, arriving
  earlier than planned because the phase cannot be tested without it; whether
  it should instead be a flag, or a security-config key, is the operator's
  call and a one-function change.
* **An extra trust anchor needs a way in, and it is
  `INSTAR_FETCH_TRUST_ANCHOR`, a path to one DER certificate.** Decision 10
  says the parent reads it and passes it over the protocol, and it is what
  makes HTTPS testable offline, but nothing said how the parent learns which
  file. DER rather than PEM so the privileged process parses nothing: it
  reads bytes and sends them, and the certificate is validated inside the
  sandbox. An environment variable rather than a CLI flag because `info`'s
  flags are snapshot-tested for parity with `qemu-img`, and because
  `SSL_CERT_FILE` sets the precedent; it is listed beside the loopback
  variable for the same ratification.
* **The VMDK preflight had to move after the input is opened.** The row says
  the preflight is "refused by name for a URL", and the first implementation
  refused every URL, which is wrong: it would have made `instar info` over
  HTTP impossible for any image at all. Telling a flat descriptor from
  anything else means reading the input's first bytes, and for a remote input
  the only way to read a byte is through the fetcher, so the preflight now
  runs after `open_info_input` and reads the magic through the backing store.
  A remote input that is a descriptor is refused by name; every other remote
  input passes. Refusing on the request target's spelling was considered and
  rejected: `.vmdk` is a guess about somebody else's naming.
* **There is no LUKS probe, and the master plan now says so.** Checked as
  the row asked: the only `std::fs` read left in `run_info` after the input
  is opened is of `--luks-passphrase-file`, a path from the command line and
  not the input, and LUKS is detected and unlocked in the guest. Finding 11
  was right. The re-check turned up a read nobody had listed in its place --
  `std::fs::canonicalize` in the info printer -- which falls back to the name
  it was given, so a URL prints as itself. Both corrections are in
  `PLAN-http-input.md`'s Future work.

Two things the step found that were nobody's row, and fixed because the
alternative was shipping them:

* **Three descriptors in the VMM were not close-on-exec**, and the fetcher
  inherited them. `IoEvent::new` and `IoEventWithMatch::new` created their
  eventfds with `EFD_NONBLOCK` alone, a test helper in `io_thread` used
  `pipe` rather than `pipe2`, and an `output_finish` test opened a FIFO
  without `O_CLOEXEC`. Found by phase 4's own assertion that the child holds
  exactly five descriptors, which failed intermittently under the load of a
  full `make test-rust` with the child holding two extra -- twice in five
  runs, and never when the crate was run alone. Production is saved by
  ordering rather than by flags today, because every operation starts its
  fetcher before the first `IoEvent`, so this is defence in depth; what it
  stops being is a property that depends on nobody reordering two lines. All
  four sites now carry the flag, and three consecutive full runs are clean.
  Worth saying plainly: the flake was real evidence of a real leak, and the
  tempting reading -- that a test asserting a process-wide property is simply
  flaky under load -- would have buried it.
* **`src/vmm/src/fetch/mod.rs` was going to cross the source-size ratchet**,
  so the fetcher-starting half moved to `src/vmm/src/fetch/spawn.rs`: the
  child's descriptor numbers, the staging, the local-file open, the `fork`
  with its limits, and both `spawn_*` entry points. mod.rs went from 1,415
  lines to 1,123 and holds what it is named for, telling an input apart and
  owning the child's lifetime. Removing the `#[allow(dead_code)]` that
  phase 5c put on `mod address` and `mod connect` -- stale now that `info`
  reaches both -- then exposed two accessors only the tests use, which are
  `#[cfg(test)]` rather than allowed.

One limit, recorded rather than smoothed over: the step's end-to-end proof is
by hand against a loopback server and in Rust tests, because this host cannot
run the integration suite. Step 5g owns the suite, and it inherits two things
to document in 5h that did not exist when the rows were written -- the two
environment variables above.

**The two environment variables, ratified 2026-12-05.** Step 5f found
that the happy path could not be tested at all: every address a server
can be bound to on this host and in CI -- loopback, the host's own
RFC1918 address, three bridge networks and a dozen link-locals -- is on
decision 7's deny list, so there was no address a test server could
listen on that the policy would permit. Decision 7 had deferred any
opt-in to Future work, so `INSTAR_FETCH_ALLOW_LOOPBACK` and
`INSTAR_FETCH_TRUST_ANCHOR` arrive earlier than the plan intended. The
operator ratified them on 2026-12-05 as environment variables rather
than flags, to be documented with the feature at step 5h.

What makes the first one acceptable rather than a hole: it forgives a
loopback denial and nothing else -- the metadata service, RFC1918 and
every other class stay refused whatever the environment says, which a
table-driven test asserts over the whole deny list -- and a run that
honours it prints a line saying so at any verbosity, because a run that
reached a loopback address because of an environment variable is one
whose output should admit it. The second carries a path to a single DER
certificate, DER so that the privileged side parses no PEM, and
`SSL_CERT_FILE` is the precedent for its being an environment variable.
Flags were weighed and declined for a specific reason: `info`'s flag
surface is snapshot-tested for `qemu-img` parity, so adding two flags
there moves those snapshots for a reason unrelated to parity.

**Decision 11 was overruled by its own measurement, which is why the
plan demanded one.** It expected the `disk size` column to render as a
dash for a remote source. Real `qemu-img` 10.0.13 prints
`disk size: unavailable` and omits the `actual-size` key from its JSON
entirely, so that is what instar now does. A dash would have been
instar's invention in the one column the project's contract says must
agree. See `## Measurements` (viii). One consequence worth knowing,
because it is the kind of thing that breaks only on an unusual format:
omitting a JSON key made a trailing comma conditional, and the formats
that emit no format-specific section would otherwise have ended the
object on a comma.

**Step 5g, 2026-12-06.** The suite now proves the feature end to end and
the mutations prove the suite. `## Mutation results` records all five. Five
things the step settled or found that the row had not. Two of those were
defects rather than decisions; the operator read both and chose to fix one
of them here, which the bullet on decision 6 records.

* **A new test module, `tests/test_info_http.py`, rather than growing
  `test_info_safe.py`.** Decision 12 asked for a module the suite already
  claims, to keep `check-test-partition.sh` green. Both routes keep it green
  -- `test-container-core`'s selector is exclude-based, so it claims any new
  module -- and the deciding fact was elsewhere: `test_info_safe.py` is 1,014
  lines and the tests needed about 580, which would have put a 1,600-line
  module across the 1,500-line source-size ratchet and bought a baseline
  entry for nothing. `check-test-partition.sh` exits 0 and reports
  `test-container-core` claiming 2,890 of 3,261 ids, the matrix halves
  covering their baseline exactly, and every environment-variable pairing
  travelling with its claim; log `partition-02.log`. Two entries were added
  to that script's `ENV_REQUIRED_BY` for the new class, because a fetcher
  serving a URL runs under its own syscall policy: a build that confined one
  backend and not the other would be reported by the `file://` entry and not
  by anything else.
* **The `file://` class's REFUSED_SCHEMES still named `http` and `https`,
  and that was a test about to reach the public internet.** Step 5c turned
  both schemes on and nothing updated the list, so
  `test_a_scheme_instar_does_not_serve_is_refused_by_name` was still running
  `instar info https://example.com/disk.qcow2`. It would have *passed*: the
  assertions are that stderr names the scheme and does not say "No such
  file", and `instar cannot resolve https://example.com: ...` satisfies
  both. So the test would have resolved a public name on every CI run, and
  on a runner with egress it would have connected to somebody else's
  server, while staying green. The two schemes are out of that list and the
  comment says why.
* **A mid-read failure does not render its own status sentence.** This is
  the step's one substantive gap and it needs a decision. A source that
  changes under the read, or a body that stops early, fails inside the guest
  rather than at open, and the privileged side prints `Error: "No info
  result received from guest"` -- the status's sentence
  (`the source changed while it was being read ...`,
  `the connection to the source failed and could not be re-established`) is
  on the fetcher's own bounded stderr, which is inherited only under
  `--verbose`. Definition of done item 9 is met at that level and the tests
  assert it there, naming why in their docstrings. What is not met is the
  spirit of finding 9: the user of a default run learns that something went
  wrong and not what. Every failure refused *at open* -- `404`, `403`, a
  redirect, a `200` to the probe, an unpinnable source, a stall -- renders
  its sentence correctly, because the status travels on the init reply. The
  fix belongs with whoever owns how a guest read failure's cause reaches
  `run_info`, and it is not a test's to invent.
* **Decision 6's sentence was not what shipped, and the operator chose to
  fix it rather than relax the decision.** As first committed, a refused
  redirect rendered `Status::Unsupported`, whose sentence is the generic
  "the fetcher does not support the request" -- a sentence it shares with a
  protocol version mismatch and an unknown opcode, so nothing told the user
  a redirect was what happened and nothing said what to do about one. The
  row's own requirement was met (a `404`, a `403` and a `302` produce three
  distinct sentences) and the decision's was not. Fixed the way step 5d
  fixed the unpinnable case: `Status::Redirected` is its own value at 13,
  `RESERVED_STATUS_FIRST` moves to 14 and `RESERVED_STATUS_LAST` to 13, and
  the sentence is

  > the source answered with a redirect, and instar does not follow one --
  > the address a redirect names was never resolved or screened -- so pass
  > the URL the redirect leads to instead

  which names a redirect and names the remedy, and is still a literal
  chosen by a number: the `Location` header reaches neither it nor the
  privileged process, which the Python test asserts. `Unsupported` keeps
  its meaning and its other uses; the redirect case left it rather than
  replacing it. Touched `wire.rs` (the variant, `from_u32`, the two reserved
  constants and three doc comments), `client.rs` (the status table, the
  arm, the sentence and three tests), `wire/tests.rs` (the round-trip list
  and the follows-the-reserved-six test, now covering both added statuses),
  `remote.rs`'s `refusal_at_open`, and the two fetcher test tables that
  pinned a `3xx` to `Unsupported`. The fuzz target needed no change: its
  status round-trip reads `Status::from_u32` and asserts the discriminant
  agrees, so it covers a new status the day one is added -- which is the
  property it was written for. `docs/crates/fetch-protocol.md` and
  `docs/info.md` are untouched and now have one more status to describe at
  step 5h.
* **The only differences between a remote report and a local one, measured
  rather than assumed.** Over five fixtures, one per format, in both output
  forms: the name (the URL, as `qemu-img` prints it) and the disk-size
  column, and nothing else. In human form the two `disk size:` lines -- the
  image's and the `/file` child's -- read `unavailable`; in JSON the
  `actual-size` key is absent from the image and from every child. The
  comparison substitutes the URL for the path and then asserts that every
  differing line is a disk-size line and that no other line, and no line
  count, moved. `vmdk-flat-1m` is not in that list because a descriptor is
  refused over a URL, which has its own test together with the proof that
  the refusal is on the bytes and not on the target's spelling.

Two limits recorded rather than smoothed over. The suite was run selectively
-- `stestr run '(test_info_http\.|test_info_safe\.)'` with
`INSTAR_REQUIRE_LANDLOCK=1 INSTAR_REQUIRE_SECCOMP=1`, classified by
`tools/ci/check-stestr-run.sh` at `Ran: 1185 tests`, 0 skipped, no worker
lost -- because this host cannot run the whole Python suite; CI runs the
rest. And `tests/helpers/confinement.py` is new: the two sentences
`--verbose` prints for each confinement layer, and the assertion that reads
them, moved out of `test_info_safe.py` so that the `file://` class and the
`http://` class share one copy. Two copies of a sentence a test asserts the
presence of is a pair that can drift into asserting nothing, which is the
failure mode the suite has already met once in `INSTAR_REQUIRE_ZSTD`.

**Two sentences are vaguer than this plan promised, found at step 5g,
and the operator settled them on 2026-12-05.**

*Amended: definition of done item 9.* A mid-read failure -- a changed
validator, or a body that stops early -- happens while the guest is
reading, so the operation fails with the generic sentence the host
prints when no result arrives from the guest, and the status that
explains it reaches the user only on the fetcher's bounded stderr at
`--verbose`, where step 5g's tests assert it. Every *open-time*
refusal renders its own sentence correctly. Rendering a mid-read
status in the default output means teaching the host to prefer a
backing-store failure over its generic guest-failure message, which
is an error path shared with every other operation; that is phase 8's
business -- it is the phase named for failure semantics and UX -- and
it is recorded in the master plan's Future work against it. Item 9 is
amended above to claim only what holds, rather than keeping a tick
that overclaims.

*Fixed rather than deferred: decision 6's wording.* A refused
redirect was rendering `Unsupported`'s generic sentence, which it
shares with a version mismatch and an unknown opcode, so nothing told
the user a redirect was what happened. That is the same defect the
unpinnable case had, and it is fixed the same way -- its own status
and its own sentence -- because decision 6 states in terms that the
sentence names redirects, and a plan saying one thing while the code
does another is worse than either.

**A third sentence is ugly rather than wrong, measured 2026-12-06.** An
unreadable trust anchor renders as
`Error: Custom { kind: NotFound, error: "instar cannot read the trust
anchor named by ..." }` -- the correct sentence inside an `io::Error`'s
Debug scaffolding, because the anchor is read on a path that returns
`io::Result` while every sibling refusal returns a `String`, and the
runtime prints a fatal error with `{:?}`.

The management session measured the thing that would have made this
urgent and found it is not: the property that convention exists to
protect still holds. `main.rs` explains that a `String`'s Debug form
escapes control characters so a name quoted in an error cannot drive
the terminal, and an `io::Error` wrapping a `String` escapes it too --
a hostile anchor path containing an ANSI sequence and a bell came out
as `\u{1b}[31m\u{7}`, not as raw bytes. So this is cosmetic, and the
fix is to report a configuration refusal as the string type its
siblings use rather than as an I/O failure, which means touching how
the open path reports configuration errors generally. That is phase
8's subject and it is recorded there. It is deliberately recorded as
cosmetic: a later reader who sees only the shape of the message could
easily over-rate it.

**The exact `ureq` pin does not pin what `ureq` depends on, found
while running the definition of done on 2026-12-06.** This repository
gitignores `**/Cargo.lock` and tracks no lock file, so every build
resolves the dependency graph fresh. The `=3.5.2` pin therefore fixes
`ureq` itself -- which is what decision 3 needed, because the
connector seam lives in `ureq::unversioned`, outside its semver
promise -- but `rustls`, `ring` and the rest of the TLS stack float
within their own ranges from one build to the next.

That is a pre-existing project decision and not this phase's to
reverse. It is recorded because part of this phase's safety argument
is about which TLS stack runs inside the sandbox, and a reader could
reasonably assume the exact pin covers more than it does. Items 2 and
3 of the definition of done were written expecting a lock "taken from
the same lock state on both sides"; with no tracked lock, those two
items can only be settled in CI, where the container runs `cargo
tree`.

## Back brief

**Gate after step 5a, before 5b.** Step 5a's answer decides whether
the phase builds on ureq or on decision 9's fallback, and steps 5b to
5h all compile against that choice. Report: the ureq version and
whether its connector adopts an inherited descriptor; whether a
thread is needed; which crypto provider was chosen and what it costs;
the measured syscall list; and the `cargo tree` diff. If the
connector seam does not work, recommend the fallback and stop -- do
not begin building it without the gate clearing.

**Second gate, informational rather than blocking, after step 5c.**
The address deny list of decision 7 and its refuse-the-whole-name
rule is the decision most likely to be wrong. When 5c lands, say in
one paragraph what the list refuses and what sentence a user sees, so
it can be argued with before three more steps depend on its shape.

Everything else runs to the step table. The management session
reviews each step's diff before committing it, and reads two things
no test will catch: the ordering of confinement against the first
network byte in step 5d, and whether any sentence rendered to a user
could contain server-chosen text.
