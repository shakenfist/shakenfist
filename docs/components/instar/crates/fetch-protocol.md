# Fetch Protocol Crate

The `fetch-protocol` crate defines the channel between instar's privileged
host process and a separate, untrusted fetcher process that serves image
bytes to it.

## Overview

The host process holds `/dev/kvm` and the user's credentials. The fetcher
holds whatever it takes to produce bytes, and is assumed hostile. The two are
joined by one `AF_UNIX` / `SOCK_SEQPACKET` socket and nothing else: no shared
memory, no filesystem path, no serialisation library. The crate is designed
for:

- **A small parse surface**: every message the privileged side parses is a
  fixed-size header followed by opaque bytes, and nothing more. The one
  variable-length message travels the other way — the privileged side builds
  it and the fetcher parses it
- **Bounds checking before reading**: every decode checks the datagram's
  length against the header's own size before it reads a single field
- **Offset-addressed reads**: capacity is discovered at init, then the host
  asks for `length` bytes at `offset`
- **A closed error vocabulary**: a failure is a number from a fixed set, never
  text from the peer
- **Descriptors rather than addresses**: a fetcher serving a source over the
  network is handed an already-connected socket, so it never learns an
  address and never makes a socket of its own

The only thing that speaks this protocol is `instar-fetch`, which serves
either one already-open file or one source reached over HTTP or HTTPS.
Every operation that reads a URL starts it for an input given as a
`file://`, `http://` or `https://` URL, and each one that writes refuses a URL
before it starts anything. Which operations and arguments those are is in
[remote-input.md](/components/instar/remote-input/). What a user sees of the fetch itself —
what is refused, and what the disk size column reports — is in
[info.md](/components/instar/info/), and what the two environment variables do is in
[remote-input.md](/components/instar/remote-input/#two-environment-variables); how the suite exercises it
is "Remote inputs" in
[testing/harness.md](/components/instar/testing/harness/#remote-inputs-test_info_httppy).

## Location

```
crates/fetch-protocol/
├── Cargo.toml
└── src/
    ├── lib.rs            # Crate overview and re-exports
    ├── wire.rs           # The fixed headers, Status, block-size negotiation
    ├── wire/
    │   ├── remote.rs     # OpenRequest, ReconnectRequest/Reply, DrainRequest/Reply, Scheme
    │   └── tests.rs      # The layout, decode and status tests
    ├── socket.rs         # The SOCK_SEQPACKET socketpair and descriptor passing
    ├── reconnect.rs      # The Reconnector seam and the shared attempt bound
    └── client.rs         # FetchClient: the host side's reader
fetch/                    # The instar-fetch binary (package instar-fetch)
├── Cargo.toml
└── src/
    ├── main.rs           # Argument parsing and the serving loop
    ├── source.rs         # The Source seam: capacity, identity, read_at
    ├── confine.rs        # Landlock and the per-backend syscall policies
    ├── report.rs         # The bounded stderr diagnostics
    ├── remote.rs         # The HTTP source: probe, pinning, ranged reads
    └── remote/
        ├── headers.rs    # Content-Range, and choosing a validator
        └── link.rs       # The transport over an inherited descriptor
```

## Wire Format

Every multi-byte field is **little-endian**, written with `to_le_bytes` and
read with `from_le_bytes`. Each header is `#[repr(C)]` with no implicit
padding. No datagram is ever reinterpreted as one of these structs: decoding
reads one field at a time and validates as it goes, which is what lets the
status field be a real enum rather than an arbitrary integer.

| Message | Size | Fields (offset in bytes) |
|---------|------|--------------------------|
| InitRequest | 16 | magic 0, version 4, max_datagram 8, flags 12 |
| InitReply | 32 | magic 0, version 4, status 8, block_size 12, capacity 16, flags 24 |
| ReadRequest | 32 | opcode 0, length 4, id 8, offset 16, flags 24 |
| ReadReply | 24 | opcode 0, status 4, id 8, length 16, flags 20 |
| OpenRequest | 24 + body | magic 0, version 4, scheme 8, host_len 12, target_len 14, anchor_len 16, flags 20 |
| ReconnectRequest | 24 | opcode 0, attempt 4, id 8, flags 16 |
| ReconnectReply | 24 | opcode 0, status 4, id 8, flags 16 |
| DrainRequest | 16 | opcode 0, flags 4, id 8 |
| DrainReply | 32 | opcode 0, status 4, id 8, written 16, flags 24 |

All fields are `u32` except `capacity`, `written`, `flags` (InitReply,
ReadRequest, ReconnectRequest, ReconnectReply and DrainReply), `id` and
`offset`, which are `u64`, and OpenRequest's `host_len` and `target_len`,
which are `u16`. A DrainRequest's `flags` is a `u32` and sits beside the
opcode rather than last, as every other message's does: the request carries
only an opcode and an id, so putting it last would mean either four bytes of
implicit padding or a filler field and a larger header around the same twelve
bytes of content.

**The layout tests in the `wire` module are the authority.** They assert
`size_of` and the offset of every field of every header against these
numbers, so a reordering that would change the wire format breaks a test. If
this table and those tests ever disagree, the tests are right.

Further rules that apply to every message:

- The **magic** is the little-endian encoding of the bytes `INFT`, so that it
  reads as text in a hexdump of the datagram. It is on both init messages and
  on OpenRequest.
- **`flags` is reserved and must be zero** in every message but one. An
  OpenRequest's may carry the one bit this build defines, which says the
  source is to be drained whole (see below). A peer that sets a bit this build
  does not know is refused rather than guessed at.
- **Trailing bytes are an error.** InitRequest, InitReply, ReadRequest,
  ReconnectRequest, ReconnectReply, DrainRequest and DrainReply are exactly
  their header length. A ReadReply is its 24-byte header followed by exactly
  `length` bytes of payload in the same datagram. An OpenRequest is its
  24-byte header followed by its `Host`, its request target and its trust
  anchor, in that order and with exactly the lengths the header declares.

### The variable-length message, and its bounds

OpenRequest is the only message whose size is not fixed, and it is the only
one the *fetcher* parses rather than the privileged side. It travels before
the init exchange, so there is no negotiated block size to bound it against;
the bound is therefore the three constants, and a compile-time assertion
keeps their total inside the 65536-byte default block, which is the datagram
the socket buffers on both ends are already sized to carry.

| Field | Bound | Why |
|-------|-------|-----|
| `Host` | 255 bytes | A DNS name's presentation form cannot be longer, so anything longer is something else wearing the field |
| Request target | 8192 bytes | What a real HTTP server will accept in a request line, so the refusal is a sentence here rather than a status code to map |
| Trust anchor | 16384 bytes | One DER certificate, generously. The field exists so a test or an operator can supply an anchor the fetcher cannot open, not so a whole trust store can be shipped through it |

`scheme` is a number and not a string: `1` is `http`, `2` is `https`, and
zero is deliberately not a scheme, so a zero-filled datagram is refused
rather than read as `http`.

### Descriptors

Three messages carry a descriptor as `SCM_RIGHTS` ancillary data rather than
in their payload: an OpenRequest carries the connected socket the fetcher is
to speak over, a successful ReconnectReply carries its replacement, and a
DrainRequest carries the file a whole body is to be appended to. A refusing
ReconnectReply carries none, and a DrainReply carries none. That zero is
checked like the others, and the receive that reads a DrainReply accepts
descriptors only so that a fetcher which attached one is refused by the count
it sent rather than having it discarded by the kernel unseen.

**The descriptor count is part of each message's definition and is checked
against it.** The count is chosen by the sender, so a receiver that adopted
whatever arrived would be letting the sender decide how many descriptors it
installs — including none, which would leave a field of the message missing,
and including several, which would leak every one that was not used. Both are
refused, by the message rather than by the socket. A received descriptor is
set close-on-exec as it is adopted.

## Message Types

### Host to fetcher

| Message | Purpose | Fields |
|---------|---------|--------|
| OpenRequest | Opens a source reached over a network: what to ask for, and the connected socket to ask over | magic, version, scheme, host_len, target_len, anchor_len, flags, then the three bodies, plus one descriptor |
| InitRequest | Says who is speaking and what the host can carry | magic, version, max_datagram, flags |
| ReadRequest | Asks for a range of the source | opcode, length, id, offset, flags |
| ReconnectReply | Answers a request for a replacement connection, matched by id | opcode, status, id, flags, plus one descriptor when it succeeds |
| DrainRequest | Asks the fetcher to read the whole body of an already-open source into a file | opcode, flags, id, plus one descriptor |

### Fetcher to host

| Message | Purpose | Fields |
|---------|---------|--------|
| InitReply | Accepts or refuses the init; settles block size and reports capacity | magic, version, status, block_size, capacity, flags |
| ReadReply | Answers one request, matched by id | opcode, status, id, length, flags, then payload |
| ReconnectRequest | Asks for a replacement connection to the pinned address | opcode, attempt, id, flags |
| DrainReply | Answers a drain, matched by id | opcode, status, id, written, flags |

Opcode `1` is read, used in both ReadRequest and ReadReply. Opcode `4` is
reconnect, used in both ReconnectRequest and ReconnectReply; it is `4` rather
than `2` because 2 and 3 were already reserved for a future flush and a
capacity re-query, and a number documented as meaning something else is worse
than a gap. A request carrying 2 or 3 is refused today. Opcode `5` is drain,
used in both DrainRequest and DrainReply, and it is `5` for the same reason
`4` is not `2`.

### Status vocabulary

The status is a closed set owned by the privileged side. It is rich enough to
act on, and it cannot carry a payload: the sentence a user reads is written by
the host, from a number.

| Value | Name | Meaning |
|-------|------|---------|
| 0 | Ok | The request was satisfied in full |
| 1 | BadRequest | The request was malformed: a reserved field set, a length past the negotiated maximum, an offset and length that overflow |
| 2 | Unsupported | Well formed, but asks for something the fetcher does not implement, such as an unknown opcode |
| 3 | OutOfRange | The range lies outside the capacity the fetcher advertised |
| 4 | ShortRead | The source ended before the requested length; the reply carries the bytes that did exist |
| 5 | IoError | Reading the source failed |
| 6 | NotFound | The remote end answered that there is nothing at the target |
| 7 | Forbidden | The source exists but access to it was refused |
| 8 | RangeUnsupported | The source cannot serve a byte range, and answered a ranged request with its whole body |
| 9 | SourceChanged | The source changed while it was being read, so the bytes already read and the bytes still to come are not one image |
| 10 | Network | Reaching the source failed, and retrying did not fix it |
| 11 | Timeout | The source did not answer inside the time it was given |
| 12 | NotPinnable | The source offers nothing to pin it to, so it is refused when it is opened |
| 13 | Redirected | The source answered with a redirect, which is never followed, so it is refused when it is opened |
| 14 | Overloaded | The source asked to be asked again later: it is rate-limiting requests (`429`) or is temporarily unable to serve them (`503`) |
| 15 | NoContentLength | The source did not say how large the object is, so there is nothing to check a copy of it against, and a drain of it is refused with nothing written |

Values 6 to 11 were reserved, in that order, for a fetcher that speaks to
something further away than a file, and all six are now defined. 12 to 15
were defined after them, without having been reserved first, because four
further things a remote source can do turned out to need a sentence each.

**The reserved range is now empty**: there is nothing between the last
defined status and the first value a peer may not send. The two
range constants are kept rather than deleted, because the range is the
mechanism — reserving the next batch is a change to those numbers and to the
enum, and the test that walks the range keeps working whether it is empty or
not. Adding a status is a deliberate change to three things: the enum, its
decode, and the sentence the privileged side renders from the number.

Ten of the sixteen describe a remote source, and **none of them carries
anything the source said**. A server's status line, its reason phrase, its
headers and its body all stop at the fetcher; what crosses the socket is one
of these numbers.

Three pairs are worth telling apart, because one status for either would mean
one sentence for both:

- `RangeUnsupported` against `Unsupported`. The second is this fetcher
  declining something it does not implement; the first is the fetcher working
  and the *source* being unable to do what reading an image a block at a time
  requires.
- `Overloaded` against `SourceChanged`, `Timeout` and `Network`. Every read
  after the opening probe is conditional on the validator the probe pinned,
  and a `429` mid-read used to be reported as `SourceChanged`, which told a
  user their image had been replaced when a server had only declined to be
  read that fast. Here the source answered promptly and said "not now", which
  is neither a silence (`Timeout`) nor a failed connection (`Network`). A
  `Retry-After` header is not honoured: the delay a limiter asks for is longer
  than the time a read has, and the next read would meet the same limit, so
  the answer is returned at once for the user to read again later.
- `NoContentLength` against `RangeUnsupported`. The second is a source that
  will not serve a window of a body whose size it did state; the first is a
  source that never stated the size. A source can be either, both or neither,
  and they are answered differently: the second is lifted by `--spool`, the
  first never is, because a copy of a body of unknown length cannot be told
  from a truncated one and reading it would mean decoding a chunked transfer
  inside the confined process.
- `Redirected` against `NotPinnable`. Both are refused at open and they have
  nothing else in common. `Redirected` had been `Unsupported`, which it
  shared with a version mismatch and an unknown opcode, so nothing told the
  user a redirect was what happened or what to do about one.

The client maps each non-Ok status to an `io::ErrorKind` chosen by this crate:
BadRequest and OutOfRange to `InvalidInput`, Unsupported, RangeUnsupported,
NotPinnable, Redirected and NoContentLength to `Unsupported`, ShortRead to
`UnexpectedEof`, IoError and SourceChanged to `Other`, NotFound to `NotFound`, Forbidden to
`PermissionDenied`, Network to `ConnectionAborted`, Timeout to `TimedOut`,
and Overloaded to `Other`, because nothing above the client acts on it and
none of the kinds that describe this side's own sockets would be true of a
reply the source sent promptly. A reply that cannot be decoded, or that
names an unknown status or id, is `InvalidData`.

## Opening a Remote Source

For a file backend the host sends an InitRequest first. For a source reached
over a network it sends an **OpenRequest** before it, and the ordering is the
reason the message exists: the capacity of an HTTP source is only knowable
after a round trip to the server, that round trip cannot happen before the
fetcher holds a connection, and the fetcher confines itself before it reads
its first byte from the peer. So the open exchange is what hands over the
connection and the request to make over it, and the capacity the probe
measured then arrives on the InitReply as it always did.

**The target never enters the fetcher's argv.** `/proc/<pid>/cmdline` is
readable by any process of the same user and a signed URL belongs in no such
place, so the scheme, the `Host` value, the request target and any extra
trust anchor all arrive over the socket, after confinement. The side effect
is that the fetcher cannot be run by hand against a URL, which is a small
loss worth taking.

The fetcher composes no part of its request line. The `Host` value and the
request target are built in the privileged process and sent as finished
strings, so a fetcher a server has taken over cannot choose what the next
request asks for. The fetcher re-parses them as a check rather than a
normalisation: if the parts do not come back out exactly as they went in, the
open is refused.

**A replacement connection is a request to the host.** When a connection
fails, the fetcher closes it and sends a ReconnectRequest; the host connects
again, to the address it pinned when the input was opened, and never
re-resolves the name. Both ends bound it with the same number — four
connections in a row with no request answered over any of them — because two
bounds chosen separately would compete, and whichever was smaller would be
the real one while the other was a comment. The fetcher gives one read that
many attempts, each over at most one new connection; the host refuses a
connection past that many with no answer between them, which makes it
exactly the limit on a fetcher that does not keep to its own. A reply that
the client has checked, carrying the bytes it asked for, is what starts the
count again — a connection merely being established is not progress, or a
server that accepts and hangs up would be retried for ever.

**A source that cannot serve ranges is opened with a bit saying so.** A
source that answers a ranged request with its whole body is refused when it
is opened, and a fetcher that refuses it never reaches the one thing that can
be done with it. The OpenRequest's `flags` therefore carries one defined bit,
`OPEN_FLAG_DRAIN`, which says the privileged side will read this source whole
and once. It lifts both refusals a range-less source meets: the status where a
range was asked for, and the absence of a validator. One request is made, so
the copy is what pins the object and there is nothing left for a validator to
protect. Any other bit is refused.

**A drain is a request the host sends after the init exchange.** The host
sends a DrainRequest carrying the file to write, and the fetcher reads the
body of the request it opened with in block-sized pieces, writes each to the
descriptor, and answers with a DrainReply carrying the count that reached the
file. The count is the fetcher's belief and the host does not act on it alone:
it checks it against the length the source declared and against its own
`fstat` of the file, and a disagreement is a failure. A source that stated no
length opens with a capacity of zero and its drain is answered
`NoContentLength` with nothing written. The reply does not arrive until the
last byte has been written, so the host gives this exchange a deadline of its
own, described under "How the reply timeout is derived". A fetcher can be
drained once: the body is consumed by the first, and a second is refused.

**The file is the host's, and the fetcher is not given a way to do more than write
into it.** The host creates, names, bounds and removes the file; the fetcher
receives a descriptor to it. The fetcher has no call that could open a path,
seek, shorten or grow a file cheaply, so it appends from where it was left. It
can still rewrite bytes already in the copy, for instance through a shared
mapping (`mmap` is allowed); that gains it nothing, since the bytes are its own
remote body, and the host reaps it before measuring the copy. That is why the
confinement does not move for this: a descriptor that arrives over a socket
was never opened by the fetcher and is outside a path-based Landlock ruleset
by construction, `write` is on the allowlist for diagnostics, and `recvmsg`
was already there for the connection. The size limit is the kernel's,
`RLIMIT_FSIZE`, and not something the fetcher counts.

**A file source cannot be drained, and does not receive the descriptor.** Its
measured syscall list has `recvfrom` and no `recvmsg`, because no message it
can be sent carries anything but a header. It therefore keeps the plain
receive, and a descriptor sent to it is closed by the kernel as the datagram
is delivered, so the drain it is asked for arrives with no file and is
refused as a bad request. Nothing a file source could be sent would have used
the descriptor had it survived, which is a narrower outcome than any check in
the loop could produce.

## Init Negotiation

The host sends an InitRequest. It carries the protocol version and
`max_datagram`, the largest single datagram the host's end can send or
receive. The fetcher replies with an InitReply carrying its own version, a
status, the settled `block_size` (the most payload one ReadReply may carry),
and `capacity`, the size of the source in bytes.

The version is **2**. It must match exactly; a mismatch is fatal and names
both versions, because a development build talking to a packaged fetcher is a
mistake that will happen. The fetcher and `instar` ship in the same package
and are always the same build, so the version is a tripwire rather than a
compatibility surface, and bumping it is cheap: it went from 1 to 2 when the
open exchange was added, and a version-1 peer is refused on the existing
mismatch path. The magic is checked on both init messages and on OpenRequest.

**The capacity is bounded where it crosses into the privileged process.** A
figure above `MAX_SOURCE_CAPACITY`, which is `i64::MAX`, refuses the init:
nothing with more bytes than a file offset can name is a source, and a
capacity near `u64::MAX` wraps to zero when the privileged side rounds it up
to a whole sector, so an unreadable source would be reported as an empty
image. The fetcher applies the same bound to the size a server states in a
`Content-Range`, which is where the better message comes from, but the
fetcher is the untrusted half of the partition: a bound only it applied would
bound a hostile server and not a hostile fetcher.

**What a side can offer comes from the socket buffer the kernel actually
granted, not from a constant or a sysctl.** Creating a socket pair asks the
kernel for buffers large enough to carry the largest block the protocol
permits, on both ends, and the fetcher asks again for its own end in case it
was handed a socket it did not create. Each side then reads back what it was
given. The kernel clamps a request to `wmem_max` and *then* doubles it, and
charges 32 bytes of overhead per datagram, so the largest datagram a side can
manage is `granted - 32` -- a figure that cannot be derived from the sysctl by
inspection, which is why it is measured rather than assumed. A caller that
wants a smaller buffer shrinks it after creating the pair, and nothing puts it
back.

The fetcher then settles the block size:

1. take the smaller of the two sides' maximum datagram sizes,
2. deduct the 24-byte ReadReply header,
3. cap the result at the 65536-byte default block, and
4. round down to a multiple of 512 so a split read stays sector-aligned.

Anything below 512 bytes is refused rather than used.

The cap is the default block rather than the 262144-byte maximum the wire
format allows, so a well-provisioned pair settles on 65536 rather than on the
largest block it could carry. A larger block buys nothing while a guest's own
request is at most that size: it would only change how a larger read is
divided, and would hold a receive buffer four times the size for payloads
that never arrive. Reading ahead is a matter of several requests being in
flight, not of one request being bigger. The 262144-byte maximum is what the
headers and the requested socket buffers are built to reach, so raising the
default later is a change to one constant rather than to the protocol.

As a measured example: on the host this was developed on, a pair is granted
425984 bytes an end, which is a 425952-byte datagram ceiling -- comfortably
more than the default block needs, so the negotiation settles on 65536. A
socket deliberately shrunk to ask for only 4096 is granted 8192, which is an
8160-byte ceiling and a 7680-byte block, and reads larger than that are split.
The client accepts the fetcher's proposed block only if it satisfies every
rule the negotiation itself follows: at least 512, a multiple of 512, and no
larger than what this side could carry -- which, being capped at the default
block, is the figure a refusal names. The alignment is checked rather than
assumed, because it is what keeps a split read on sector boundaries and the
fetcher is the untrusted side: a peer proposing 513 would otherwise impose
both a misaligned split and a round trip for every 513 bytes.

A read larger than the negotiated block is split by the client into several
requests. **The timeout bounds the whole `read_at`, not each datagram.** A
split read is several round trips, and a peer answering each one just inside
a per-datagram timeout could hold the privileged process indefinitely
without ever tripping it, which is the hang the partition exists to prevent.
Each block is given what remains of the call's deadline, and a deadline that
runs out is `TimedOut` naming the offset the peer stopped at.

The deadline covers both directions of each round trip. A peer that stops
answering blocks the reply, and a peer that stops reading blocks the request
itself once its receive buffer is full, which is the same hang reached from
the other end; `SO_SNDTIMEO` and `SO_RCVTIMEO` are both set from what remains
of the deadline. Below one microsecond a `timeval` rounds to zero, which the
kernel reads as no timeout at all, so the socket refuses such a value rather
than quietly removing the bound -- and the client refuses a whole-read
deadline shorter than the window one round trip is given, which would fail
every read before sending anything.

## Framing

`SOCK_SEQPACKET` preserves message boundaries in the kernel, so there is no
length prefix: one `recv` is one message, or an error. The host never has to
reassemble a stream or recover from a framing desynchronisation, which is the
failure a byte-stream channel would add to a protocol whose peer is hostile.

Rust's standard library cannot create such a socket. `UnixStream`'s
constructors hardcode `SOCK_STREAM`, `UnixDatagram`'s hardcode `SOCK_DGRAM`,
and nothing takes a socket type. The choice was a third-party socket crate in
the process that holds `/dev/kvm`, or a few `libc` calls behind a type that
owns its descriptor. This crate does the latter: `SeqPacketSocket::pair()` is
a `libc::socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0)` behind a safe
wrapper that closes on drop, in the same shape as the VMM's ioeventfd
wrapper.

It is a socketpair rather than a socket bound to a path because the host is
the fetcher's parent: there is no name for anything else to connect to, no
directory to choose, and nothing for a filesystem sandbox to have to permit.

## No Free-Form Text

There is no free-form text anywhere on the wire. A failure is a value from
`Status`, and the sentence a user eventually reads is written by the host from
that value. A reason string from the untrusted side would be
attacker-influenced text heading for a terminal, and would need sanitising,
length bounds and encoding validation in the one process that can least afford
a parsing mistake. Every `ProtocolError` carries numbers this side computed or
read, never bytes from the peer. The fetcher's own stderr remains available
for diagnostics that never become part of the protocol.

**That stderr is bounded by failure class, not by occurrence.** Every line
the serving loop writes is caused by something a peer did — a request the
privileged side got wrong, a reply a server got wrong, a connection that
dropped — so a line per occurrence would be a volume the peer chooses, and
once the bytes come from a server that peer is somebody else. Each *kind* of
failure is therefore reported once, the first time it happens, and never
again for the life of the process; the kinds are a closed list, so the bound
is a number that can be read off the source. Each line says so, in words, so
a reader is not left wondering whether the failure happened once:

```
instar-fetch: the connection to the source failed; asking for a replacement (UnexpectedEof); this is reported once, however often it happens
```

A line may contain a sentence from the fetcher's own source and numbers, and
nothing else. Never text a peer supplied: not a reason phrase, not a header
value, not a response body, and not the rendering of an error from the HTTP
or TLS library either, because those can quote the peer — a certificate error
names the names the certificate presented. A dedicated type keeps it so.

The fetcher's stderr reaches the user only when the operation was run with
`--verbose`; otherwise it is discarded. Every line the serving loop writes is
composed in full and written with one call, because stderr is unbuffered and
the privileged side shares the descriptor — fragments from the two processes
would interleave into a line neither of them wrote — and the write discards
its own error, because a diagnostic about a failed request is not worth
turning that request into a dead process. Only the argument parsing, which
runs before anything is served, writes in a way that can fail loudly.

## Usage

### Host side

```rust
use fetch_protocol::{FetchClient, SeqPacketSocket};

let (host_end, fetcher_end) = SeqPacketSocket::pair()?;
// ... hand fetcher_end and an open file to instar-fetch as descriptor numbers ...
let mut client = FetchClient::new(host_end)?;   // performs the init exchange
let mut buf = vec![0u8; 4096];
client.read_at(0, &mut buf)?;                    // fills buf or returns an error
```

`read_at` has the same signature and contract as the VMM's local backing
store: fill the whole buffer or return an error. That includes the end of the
source. A block device's capacity is its image's length rounded up to a whole
sector, so a guest reading the last sector of an image that is not a sector
multiple legitimately reads past the end of the file; both stores answer the
overhang with zeros, and the client produces those zeros itself rather than
asking the fetcher for bytes it would refuse as `OutOfRange`. A read starting
past the capacity is zeros and no round trip at all.

The capacity is the size the fetcher advertised at init, and it is not
re-read. A source that *grows* afterwards therefore reads back as zeros past
the advertised size rather than as the new bytes, and a source that *shrinks*
fails with `UnexpectedEof` from the fetcher's `ShortRead`. Both are what the
VMM's local backing store does with a file that changes under it, which is
the point: the two stores answer a changing source alike, so whatever sits
above them cannot tell which one it has. The client matches each
reply to its request by id rather than assuming order, and a reply for an id
it did not ask for is an error. The first failure ends the client, because the socket
cannot be resynchronised without knowing how many answers are outstanding.

### Fetcher side

```
instar-fetch [--confine=<layers>] <socket-fd> <file-fd>
instar-fetch [--confine=<layers>] --remote <socket-fd>
```

`--confine` names what the fetcher applies to itself once it is running, as a
comma-separated list of `landlock` and `seccomp`, or `none` when nothing is
asked for; see Confinement under Lifecycle. An unknown name, an empty one,
`none` alongside a layer, or the flag given twice is refused. Run without the
flag, the fetcher applies nothing: choosing a policy is the privileged side's
job, not a default the fetcher picks for itself.

`--remote` serves a source reached over a connection instead of a file.
Nothing about the source is named on the command line: what to ask for, and
the already-connected socket to ask over, arrive on `socket-fd` once the
process has confined itself.

Every descriptor argument is a number the parent has already opened. **The
fetcher takes no paths and no addresses, opens nothing and connects to
nothing** — in either mode. It is single-threaded, and never panics on
anything the peer sends: a malformed request is answered with a status, or
noted on stderr. It exits 0 when the peer closes the socket and for `--help`,
2 for a usage error, and 1 for anything else — including a descriptor that is
not a regular file, which is refused before the init reply rather than
failing every request.

The file backend answers each read with `pread`. The remote backend answers
it from a block cache, and on a miss with a ranged GET conditional on the
validator the source was pinned to when it was opened; the HTTP and TLS client
is in the fetcher's own crate and is not a dependency of `instar`. See "The
Block Cache and Readahead" below.

A datagram longer than the fetcher's request buffer is refused by its id like
any other malformed request. `MSG_TRUNC` reports the length that was really
sent while the kernel keeps only the head of it, and the head is where the id
lives, so the remainder being gone is no reason to leave the peer without an
answer.

One malformed shape is answered with silence: a datagram too short to carry a
request id. A reply is addressed by the id it carries back, so there is
nothing to address, and an invented id could be matched by a peer that had
lost framing to a request that really is outstanding. The client's read
deadline is what covers it, and no correct client can produce the shape,
since the request header is fixed-size.

## Lifecycle

The fetcher is a child of the host process, started and stopped by it. The
code is in the VMM's `fetch` module, with the probe of what the kernel can
confine and the limits set before `exec` in `fetch/confine.rs`; a
`RemoteSource` owns the child process and the `FetchClient` together, because
they are one lifetime.

**Spawning.** The host resolves `instar-fetch` from the directory it loads its
guest binaries from (`INSTAR_BIN_DIR`, then the executable's own directory,
then `/usr/lib/instar/`). For a file input it opens the input read-only and
refuses anything that is not a regular file itself, in terms of the path the
user gave, so a bad input is reported as a sentence and never as a dead
socket. For a remote input it parses the URL, resolves the host name, screens
every address the name resolves to, pins one and connects to it — all before
the child exists, and all in terms the user can act on. It then
creates the socketpair and spawns the child, **before it opens the
`/dev/kvm` of the VM that child will serve**. A child cannot inherit a
descriptor its parent has not opened yet, so the order is a guarantee that
holds whatever flags anyone else's `open` uses. It is the second protection
and not the only one: kvm-ioctls opens `/dev/kvm` with `O_CLOEXEC`, but that
is a default in a dependency, and the ordering is the part instar keeps
itself.

One subcommand does not get the ordering. `compare` resolves two inputs, and
resolving the first runs an info VM, so the second input's fetcher is spawned
after a `/dev/kvm` has been opened and closed. Nothing crosses that `exec` --
the handle is a local that drops, and the `O_CLOEXEC` default holds -- but
for that fetcher the dependency's default is what carries it, which is the
reverse of the order of protections above.

**What crosses the `exec`.** For a file input the child holds exactly
descriptors 0, 1, 2, 3 and 4, and a test reads `/proc/<pid>/fd` of a live
fetcher and asserts that whole set rather than the absence of one descriptor:

| Descriptor | What it is |
|------------|------------|
| 0 | `/dev/null` |
| 1 | `/dev/null`; instar's stdout is the document the user parses, so a hostile child must not hold it |
| 2 | stderr, inherited under `--verbose` and `/dev/null` otherwise |
| 3 | the child's end of the socket |
| 4 | the open input file |

For a remote input, four cross the `exec` — there is no file — and the fifth
is the connection, which arrives over the socket afterwards rather than
across the `exec`. So the high-water mark is five for an ordinary read of
either backend, and **six while a `--spool` drain is in flight**, because the
spool file arrives over the socket as well and is held alongside the
connection. `RLIMIT_NOFILE` stays at 8 for both backends and covers both
cases: a failed connection is closed *before* a replacement is asked for, so
two network descriptors never coexist, and the loader has finished before a
drain asks for the sixth. The five was measured rather than argued, by serving
every read with the limit lowered to five and to four; the sixth is counted
and not measured. Raising the limit would have loosened the sandbox for
nothing.

The socketpair and `File::open` both set close-on-exec, so the two the child
needs are placed with `dup2` in a `pre_exec` closure, which clears the flag on
the copy. That closure runs between `fork` and `exec`, in a process that may
have inherited a lock no thread is left to release, so it calls `dup2` twice
and does nothing else: no allocation, no lock, no formatting.

The two `dup2` calls cannot be given the raw descriptors, because the image is
opened first and tends to hold 3 while the socketpair holds 4 and 5. Moving
the socket onto 3 would close the image, and moving the image onto 4 would then
copy the socket a second time; no ordering of the two calls escapes it, since
each call's target is the other's source. The host therefore first duplicates
both onto numbers at or above 5 with `F_DUPFD_CLOEXEC`, which leaves the two
`dup2` calls independent of each other and lets `exec` close the staged copies
by itself. The host's own copies of all four descriptors are closed once the
fork has happened; a copy of the child's socket end left open in the host
would stop the child ever seeing the connection close.

**Reaping.** `RemoteSource` reaps the child in a `Drop`, not at each call
site, so the paths nobody writes down -- a `?` out of the middle of an
operation, a panic in the vCPU loop -- are covered. The drop closes the
socket, which makes the fetcher's `recv` return zero so that it exits 0, then
polls for up to two seconds, then sends `SIGKILL` and waits. The wait is
bounded because a `Drop` that blocks for ever is worse than a leaked process.
A fetcher that needs the `SIGKILL` is a bug, and the host says so on stderr,
naming the pid and the elapsed time.

**`std::process::exit` skips it.** A `Drop` does not run when the process calls
`exit`, so an operation that serves a remote input must return its errors
through `main` rather than exiting underneath them. `instar info` does. A
read-only operation that calls `exit` on an error path cannot be given a
remote input until it stops.

**Confinement.** The fetcher is the half of the partition that is assumed
hostile, so it is confined in two stages, by whichever side can do each part.

The host probes the running kernel once, before it spawns anything, for two
things: the Landlock ABI, and whether the kernel offers the seccomp action
that kills a process. Neither question confines the host or opens a
descriptor. It names what it found on the child's command line as
`--confine=landlock,seccomp`, or `--confine=none` when the kernel offers
neither, and the fetcher applies exactly the layers it was named. A layer that
is named and cannot be applied is a non-zero exit before the init reply, so a
layer is either not asked for or applied: the fetcher never runs with one
quietly missing. The sandbox is not reported over the wire, which has no field
for it; the host already knows the answer because it chose it.

*Between `fork` and `exec`, the host sets what only a parent can set.* The
child's `RLIMIT_NPROC`, `RLIMIT_CORE` and `RLIMIT_NOFILE` are set to 0, 0 and
8, hard limit and soft alike so the child cannot raise them, and
`PR_SET_NO_NEW_PRIVS` is set, which is also what lets an unprivileged process
install a seccomp filter on itself. These are `setrlimit` and `prctl` calls,
so the closure stays free of allocation, locks and formatting. A fourth,
`RLIMIT_FSIZE`, is set only when there is a spool file for the fetcher to
fill, and is then exactly the size limit on that copy; the host refuses a
spool directory with under 8 MiB free rather than flooring the limit, so the
figure in a message is the figure enforced. It is deliberately not set
otherwise, and not set to zero: the limit bounds the size of a file and not
the bytes a process writes, and the fetcher's stderr is whatever the caller
chose, so a regular file under a zero limit kills the fetcher on its first
diagnostic line, and under any small floor on the first append past it. There
is no value that hardens the case with nothing to spool without breaking
redirected diagnostics. At the limit a write fails and the kernel ends the
process with `SIGXFSZ`, which the host recognises and reports as the size
limit having stopped the fetcher; an unexpected fetcher death is otherwise
read as a policy violation.

The child is not made undumpable either, because that would make `/proc/<pid>`
of the child unreadable to its own parent, which is how the descriptor set
above is asserted.

*After its setup and before its first read from the peer, the fetcher applies
the rest to itself.* A Landlock ruleset that handles every filesystem access
the running kernel's ABI knows and permits none goes on first, then a seccomp
allowlist of the calls the serving loop was measured making, plus a named
margin, that kills the process on anything else. The filter goes on last,
because it denies the calls the filesystem step makes.

**The Landlock ruleset is deny-all with no rules for both backends**, and it
handles no network mask: what a network mask would deny is denied outright by
the syscall policy, which gives the fetcher no `socket` and no `connect`.
That is also why nothing in the sandbox reads `/etc/resolv.conf`,
`/etc/hosts`, `/etc/nsswitch.conf` or a trust store, and why no NSS module is
loaded — the fetcher resolves nothing, and an extra TLS trust anchor is read
by the privileged side and passed over the protocol. A backend that needed a
rule added here would be a backend whose connection it was making itself.

**Why a filesystem denial cannot precede the `exec`.** A ruleset that permits
nothing, applied before the `exec`, denies the kernel's loader the fetcher
binary itself, and the `exec` fails with `EACCES`; a seccomp filter installed
there would deny the loader's own calls for the same reason. A policy that
leaves the fetcher no path at all is therefore only reachable once the loader
has finished, which means the fetcher applies it to itself. This costs it
nothing it needs, because Landlock binds paths and not open files: the socket
and the image arrive as descriptors, `pread` and `recv` on them keep working,
and `open` of the very same image path fails.

**What the syscall allowlist is.** It is a hand-written filter with no
dependency. It checks the architecture first, which is x86_64 only and a build
error elsewhere, and kills the process on a mismatch. Each policy is a
measured list and a margin: the measured calls were read off `strace -f` of
the release binary serving real requests and misbehaving peers, and the
margin is calls that were never seen and are allowed as insurance against
another C library or allocator, kept in a separate list so a reader can tell
the two kinds of entry apart. The source gives the reason for each.

**There is one named policy per backend, and neither widens for the other.**
A `Confinement` carries which backend it is for and selects the policy from
that; adding a backend means adding a list, not loosening one. A
compile-time assertion sizes the filter buffer against the longest of an
array of every policy the file defines, so a third backend is covered without
anyone remembering to extend the check.

| | File source | Remote source |
|---|---|---|
| Measured | `recvfrom`, `pread64`, `sendto`, `write`, `close`, `exit_group`, `brk`, `mmap`, `munmap`, `gettid`, `futex` | `recvfrom`, `sendto`, `recvmsg`, `setsockopt`, `write`, `close`, `exit_group`, `brk`, `mmap`, `munmap`, `getrandom`, `rt_sigprocmask`, `clock_nanosleep`, `gettid`, `futex` |
| Filter size | 27 instructions | 31 instructions |

Each list is what that backend was *seen* making, and what is absent from
each is as much the point as what is present. The remote policy has no
`pread64`, because that backend has no file; no `openat`, because nothing is
read from a path, not a trust anchor and not a resolver's configuration; and
no `socket`, `connect` or `bind`, because every connection it speaks over was
made by somebody else and arrived as a descriptor. The file policy has none
of the remote one's additions. `recvfrom` and `sendto` are what the C library
issues for `recv` and `send` on this architecture, for the control socket and
for the connection alike, which is why the remote backend needs no `read` and
no `write` for the network; `recvmsg` is there for the descriptor hand-over,
which is the connection and, for a drain, the file, and nothing else. `write`
is for diagnostics and for appending a drained body to that file. `getrandom` is the TLS handshake's randomness, several
times per connection, and `rt_sigprocmask` sits beside it because a recent C
library's fast path for `getrandom` blocks signals while it sets up a
per-thread area in a droppable mapping — an older one issues a plain
`getrandom` and makes neither call. `clock_nanosleep` is the pause before a
retry. `gettid` and `futex` are the panic path, provoked deliberately by
handing the fetcher a stderr with no reader: without them a bug in the
fetcher would reach the privileged side as a policy violation rather than as
a panic.

`ioctl` is deliberately not on either list. It appears only when a transport
probes its socket before reusing it from a connection pool, and the remote
backend keeps one connection at a time and takes every replacement from the
privileged side, so there is no pool and nothing to probe; the transport's
own liveness answer is cached state. `setsockopt` *is* on the list, because
each request's deadline is pushed onto the connection before the request is
written, and that deadline is what turns a server that has stopped talking
into an answer rather than a silence somebody else has to time out.

Absent from both are `socket`, `socketpair`, `connect`, `bind`, `openat` and
`tgkill`, among the rest. With every call that makes a descriptor denied, the
`sendto` that is allowed can only name a socket the host passed. Without
`tgkill`, an abort or a stack overflow reaches the host as `SIGSYS`, which is
a less precise cause of death in return for the fetcher having no way to
signal the process that spawned it; a panic still ends as a panic, with its
own exit status.

**A kernel that cannot provide a layer.** The run proceeds without that layer
and says so only under `--verbose`; a default run writes nothing to stderr.
Under `--verbose` the host prints one line per layer after the init exchange:
either that the kernel provides it and the fetcher has applied it (`has left
itself no reachable path`, `has left itself only the syscalls it serves
with`), or that the kernel cannot and the fetcher runs without it (`runs
without a filesystem policy`, `runs without a syscall policy`).

**What a signal exit tells the operator.** The reap reads the status it used
to discard. A fetcher that exited by itself, with any status, is reported as
nothing, since a failure it knew about already reached the user as a sentence
the host wrote from a `Status`. A fetcher killed by a signal is reported
whatever verbosity was asked for, naming the signal and saying the input was
not read to the end: the protocol carries nothing for that case, so the signal
is the only account anyone has, and a diagnosis printed only on a second run
with another flag is one nobody gets. `SIGSYS` has its own sentence. It means
the fetcher made a system call its sandbox does not allow, which is a bug in
instar and not a fault in the input or in how it was invoked. The fetcher
inherits the caller's environment, so a library preloaded with `LD_PRELOAD`
that makes calls outside the list produces the same signal.

**Behind the VMM's backing store.** A store reading through a client answers
`read_at` with the client's own `read_at`, adding no bounds logic of its own.
It refuses a write, naming the input as read-only. A flush succeeds: a guest's
flush request reaches the store whether or not the device is read-only, a
read-only local file answers it successfully, and a remote store has nothing
buffered that a success could be lying about.

## The Block Cache and Readahead

A remote source is wrapped, inside the fetcher and nowhere else, in a cache of
the blocks it has read and a readahead that fetches several of them in one
request. Neither changes the protocol: the privileged side still sends one
read request per block and gets one reply, and does not know whether a reply
was answered from memory. A file source is not wrapped, because the kernel's
page cache already holds what a second read would want and a copy in this
process would be the same bytes twice.

The numbers below are constants in `src/fetch/src/cache.rs`. There is no flag,
environment variable or configuration key for any of them.

### What is cached

The cache unit is the **negotiated protocol block**, 65536 bytes by default,
and not a literal. Taking it from the negotiation means a cached block is
exactly a block a read request can ask for, so a read is answered from a
single block, and one that would span two is answered short at the block
boundary for the serving loop to finish. This assumes reads are block aligned,
which holds whenever the negotiated block is a power of two: the guest's
sector size is validated as a power of two in [512, 65536], so whichever of
the two is larger is a multiple of the other. The negotiation only rounds the
block down to a multiple of 512, though, so a host whose socket buffer ceiling
is 64 KiB or less settles a block that is not a power of two, and there the
client's chunking of a long read from its own offset costs one block more than
was asked for (#1075). Taking the unit from the negotiation also means it
follows the negotiation down if a small datagram ceiling settles a smaller
block (see "Init Negotiation").
A read smaller than the unit, which an explicit `--sector-size` below the
block size produces, is served from the block that holds it: the first such
read fetches the block and the rest cost nothing.

The cache holds up to 32 MiB and evicts the least recently used block beyond
that. The bound also limits what a hostile server can make the fetcher hold.
The block that has just been fetched for the outstanding read is never the one
evicted. Measured resident memory peaks at the bound plus about 7.4 MiB.

Every fetch is clamped to the source's capacity, so the last block of a source
whose length is not a whole number of blocks holds only the bytes that exist
and nothing is ever requested past the end of the object.

### The readahead window

A miss fetches a **window** of consecutive blocks as one ranged request. The
window starts at one block and doubles on each miss that continues the block
the last read came from, so it runs 1, 2, 4, 8, 16 blocks and is capped at 16
blocks (1 MiB at the default block size). Any read that does not continue from
the last one, forward or backward, puts the window back to one block.

The reset is the part that keeps the readahead honest. Instar reads over HTTP
to transfer only what the image's metadata asks for. A window that kept
growing across jumps would fetch the blocks between the ones a reader asks
for, trading bytes for round trips, and that is a regression against the
reason a remote source is worth having. So the window grows only where the
next block is the one about to be asked for anyway, and **a reader that jumps
around is not sped up**: the same blocks are fetched, and nearly the same
number of requests are made.

The cap of 16 was settled by sweeping 4 to 128 blocks against the recorded
traces. It is the smallest cap that cuts a sequential read's requests by more
than eight times, and each doubling beyond it halves what is left on a long
read while doubling the throughput a server has to sustain.

### When a window times out

One request is allowed fifteen seconds, so the throughput a server must
sustain to be read at all rises with the window: 68 KiB/s at the cap, against
4.3 KiB/s for a single block. A window that **times out** is retried once, as
the single block the outstanding read asked for, and the window then stays at
one block for the rest of that source. A slow server is therefore read slowly
rather than failing, at what it cost before there was any readahead. The
narrowing happens once, so it cannot become a retry loop.

Only a timeout narrows, and only a fetch that asked for more than one block.
Any other failure, such as a changed source or an unusable reply, is returned
as it is. The retry is also declined when the failed fetch already used
so much of the read's 45 seconds that a second request would run past it, and
the read then reports the timeout it has. The retry draws on the same budget
as the fetch it follows: one read has one 45-second deadline and one
allowance of connection attempts, charged across every call into the source
that answering it takes, so a read that narrows cannot reach the second
request with a fresh 45 seconds or a fresh four connections. A read that
fails keeps what it spent, because the failed read is the one the cache asks
again. The cost is stated plainly: one slow
patch disables the readahead for the remainder of the source, so a read that
would have taken about 260 requests can take about 4,000.

### How the reply timeout is derived

The privileged side waits **60 seconds** for a reply (`DEFAULT_REPLY_TIMEOUT`
in the client). The figure is not a round number chosen to be generous; it is
what the fetcher's own limits leave. One *read* is given 45 seconds over all
its attempts, pauses and replacement connections (`Limits::PRODUCTION`'s
`operation`), and it stops starting new work once that is spent. The
fifteen seconds above is the other limit, `attempt`, which bounds one HTTP
request rather than the read that may take several of them. The longest
thing it can then still be waiting for is one replacement connection, which
the privileged side spends at most 10 seconds making (`CONNECT_TIMEOUT`).
45 plus 10 is 55, and the remaining 5 seconds of the 60 cover the request
reaching the fetcher and the reply coming back.

That sum holds only because the budget is charged against the read and not
against each call into the source, of which one read can take several: the
cache narrows a window it could not get, and a request that crosses a cached
block's boundary comes back short for the serving loop to finish. A budget per
call would let one request spend 45 seconds for each call it took, and overrun
the timeout with nothing wrong at either end. The fetcher's serving loop is
what says where a request ended, through `Source::answered`, and it says so
only for a request it answered: a request that failed keeps its budget,
because the privileged side may ask for those bytes again.

`CONNECT_TIMEOUT` lives in this crate beside `MAX_UNANSWERED_CONNECTIONS`, and
the fetcher asserts the relation against it in a unit test, so one bound
cannot move and leave the other a comment.

The same limits give the per-attempt figures: one attempt is allowed 15
seconds, and a request whose connection breaks is retried up to three times
(one attempt, then a retry for each further connection the protocol allows),
pausing 0.1, 0.4 and 1.6 seconds, with every retry still inside the request's
45 seconds. Only a broken connection is retried. A timeout, a TLS failure and
any status the server actually answered with are returned as they are, since
asking the same question again over a connection that is working would get
the same answer.

A drain is the exception to the 60 seconds, for the reason above: its reply
comes only after the last byte, so 60 seconds ends a healthy transfer of
anything over a few dozen megabytes. The host sets its deadline from the size
limit on the copy, as the 60 seconds plus that limit divided by a floor of
1 MiB a second, which is 16444 seconds at the 16 GiB ceiling and less where
free space binds. It bounds a transfer that is moving and will not finish. A
server that has gone quiet is caught by the fetcher's own bound on each read
of the body, long before it.

### What it does for a reader

The effect depends on the image, and the cache and the readahead do different
things. Measured by replaying recorded and synthetic read traces through a
real HTTP source on loopback, excluding the one opening probe:

| Trace | Requests before | Requests after | Bytes before | Bytes after |
|---|---|---|---|---|
| 4 KiB-cluster image, 512 MiB | 1279 | 81 | 83,623,936 | 5,259,264 |
| 4 KiB-cluster image, 400 KiB, 93 reads | 93 | 7 | 5,898,240 | 409,600 |
| Sequential, 4096 reads over 256 MiB | 4096 | 260 | 268,435,456 | 268,435,456 |
| Sequential, 131 reads | 131 | 12 | 8,585,216 | 8,585,216 |
| Fragmented, 13 reads | 13 | 12 | 851,968 | 851,968 |

- **The cache alone does nothing at qemu's default cluster size.** The guest
  reads a sector at a time and its sector is 64 KiB by default, so it asks
  for 64 KiB per cluster it wants and the privileged side relays each of
  those as one read request. An image whose clusters are 64 KiB or larger
  therefore reads each block once, and nothing is read twice. The cache earns its place on images whose clusters are smaller than
  the read, where the same block is asked for about 64 KiB divided by the
  cluster size times: it removed a 15.9-fold byte amplification on the 4 KiB
  cluster image above. It also makes sub-block reads free.
- **The readahead is what helps the ordinary sequential case.** Requests fall
  by about sixteen times on a long read and by about ten on a short one, and
  the bytes transferred are unchanged.
- **A fragmented read is deliberately not sped up much.** Thirteen requests
  became twelve, with the bytes exactly equal. Transferring more than was
  asked for would undermine the reason to read over HTTP, so the readahead
  declines to.

This is a reduction in the number of requests, so it helps in proportion to
how much of a read's time is round trips. It does not reduce bytes except where
a small cluster size made the same block be fetched repeatedly.

### Pinning

The cache changes nothing about pinning. Every fetch is conditional on the
validator pinned when the source was opened, so a cached block was fetched
under the same pin as a fresh one. When a read finds the source changed, the
cache drops everything it holds and fails every later read the same way, so no
block from the old object is served after the new one has been seen.

### Ordering

The fetcher does no work while no read is outstanding. Every request it makes,
including a window, a narrowed retry and a replacement connection, happens
inside the call that answers a read, while the privileged side is blocked
waiting for the reply. A fetch issued from a thread, or after a reply had been
sent, would ask for a replacement connection from a peer that is not listening
and could mistake that peer's next read request for the reply. Anything added
to the cache has to keep every fetch inside an outstanding read.

## Dependencies

- `libc`: the `socketpair`, `setsockopt`, `sendmsg` and `recvmsg` calls. This
  is the crate's only dependency, and it stays that way, because the crate is
  linked into the process that holds `/dev/kvm`.

The `instar-fetch` binary is where the HTTP and TLS client lives, and it is
**not** a dependency of `instar`. Nothing added to the fetcher's manifest can
enter `instar`'s dependency tree, because `instar` does not depend on the
fetcher — the only references to it are its own manifest and the packaging
asset lines. That is a structural property rather than something to be
careful about, which is why the crypto provider is chosen on its own merits:
the C that a TLS stack brings lands in the confined half of the partition,
behind a deny-all filesystem policy and a syscall allowlist, and never in the
privileged process.

## Current Status

`instar-fetch` serves either one already-open file or one source reached over
HTTP or HTTPS. It is built and packaged, and `instar info` starts it for a
`file://`, `http://` or `https://` input and reads the sandbox's virtual disk
through the client, as does every other operation that may be given a URL
for an input -- including the three that write a local output from one;
see [remote-input.md](/components/instar/remote-input/) for which.

The fetcher is confined: the host limits its processes, core size and open
files and sets `no_new_privs` before the `exec`, and the fetcher then leaves
itself no reachable path and only the syscalls that backend serves with, on
every kernel that provides those layers. Landlock needs a kernel that has it,
and the syscall layer one that can kill a process for a violation; a kernel
without either runs the fetcher without that layer. There are no user or
mount namespaces, which a process that opens nothing has no use for.

Tests cover the layout, each malformed shape decoding to a typed error — a
truncated OpenRequest, one with a target past the maximum, one carrying two
descriptors, one carrying none, a non-zero reserved field — an end-to-end
comparison of the fetcher against `pread`, a set of hostile peers, a set of
misbehaving servers, a fuzz target on every decode entry point, and each
confinement layer biting for both backends: a path denied while an inherited
descriptor still reads, and each denied call ending in `SIGSYS`.

## Limitations

- **One request in flight, and one connection.** Replies are matched by id,
  so the protocol permits out-of-order replies, but the client keeps one
  request outstanding; a remote source has one connection at a time and takes
  every replacement from the privileged side.
- **Read only.** The flush and capacity re-query opcodes are reserved, not
  implemented.
- **Capacity is fixed at init.** There is no way to learn that the source
  changed size. For a remote source the capacity is what the opening probe
  measured.
- **Block size is capped at 64 KiB by the negotiation**, however much socket
  buffer the kernel grants, and at 256 KiB by the wire format. Raising the
  first is a change to one constant; raising the second is a change to the
  protocol.
- **A mid-read failure's status does not reach the default output.** The
  status itself crosses the socket and the read fails, but the sentence it
  renders is on the fetcher's own stderr, which the user sees only under
  `--verbose`; the default output is the host's generic message for an
  operation that returned no result. Every failure refused at *open* renders
  its sentence correctly, because the status travels on the init reply. See
  "Known limitation" in [info.md](/components/instar/info/).
- **No credentials of any kind.** There is no field for one, and the
  `Forbidden` sentence says so rather than suggesting a flag.

## Why Not NBD, and Why Not a Virtqueue

The model is borrowed from virtio-blk and NBD: capacity discovered at init,
offset-addressed reads, a typed status, request ids. Neither mechanism is.

**Not a virtqueue.** The repository already depends on `virtio-queue` and
`vm-memory` and has eventfd notification, and `SCM_RIGHTS` could pass a memfd
over the socket. It would work, but it would hand the untrusted fetcher a
writable mapping shared with the privileged process, where whoever controls
the ring controls indices the VMM dereferences. That is the memory-corruption
channel this partition exists to remove, and defending it means writing
adversarial-ring validation in privileged code to save a copy that does not
matter: a 256 KiB `memcpy` costs tens of microseconds.

**Not NBD.** NBD has exactly this shape, and `nbdkit` is an off-the-shelf
implementation of much of it. But speaking real NBD means parsing a negotiated,
extensible protocol (option haggling, structured replies) from an untrusted
peer in the privileged process. A few fixed-size headers are a far smaller
surface, small enough to fuzz the whole decoder. The shape is borrowed; the
protocol is not linked.

**Not protobuf, unlike the guest serial channel.** [guest-protocol](/components/instar/crates/guest-protocol/)
uses protobuf because guest results are variable-shape messages with optional
fields. This channel carries fixed-size headers and raw bytes, so a
serialisation library would add a dependency and a decoder with nothing to
offer in return.
