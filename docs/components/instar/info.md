# Info

`instar info` displays image format information, as a drop-in
replacement for `qemu-img info`.

```bash
# Display image format information (matches qemu-img info output)
instar info image.qcow2

# Discover and display the complete backing file chain
instar info --chain image.qcow2

# Inspect LUKS container with inner format detection
instar info --luks-passphrase 'secret' encrypted.luks
```

The `--chain` flag iteratively runs the sandboxed info operation on each image
in the backing chain, validating paths against a security allowlist to prevent
directory traversal attacks. See [chain-discovery.md](/components/instar/chain-discovery/) for
the full chain discovery design.

## A `file://` input

An input that starts with a scheme and `://` is a URL rather than a path.
`instar info file:///srv/images/disk.qcow2` reads the same image as
`instar info /srv/images/disk.qcow2` and prints the same bytes on stdout, in
both `human` and `json` output. The difference is how the image is read: the
host starts a separate, untrusted `instar-fetch` process and the sandbox's
virtual disk is served from what that process sends back, rather than from a
file the host opens itself. See [fetch-protocol.md](/components/instar/crates/fetch-protocol/)
for how the two are joined and for the process's lifetime.

```bash
instar info file:///srv/images/disk.qcow2
instar info file://localhost/srv/images/disk.qcow2
```

What is accepted is deliberately narrow. After `file://` comes either nothing
or `localhost`, then an absolute path. These are refused, each with a message
saying why:

- another host (`file://other.example/x`), since instar reads local files only
- a relative path (`file://disk.qcow2`) or no path at all (`file://localhost`)
- a query (`?`) or a fragment (`#`), which would mean something other than
  the file name the user typed
- a `%` escape, since instar does not decode them, so the path it opens is
  always the text that was typed
- a NUL byte

**`file:/path`, with one slash, is a path and not a URL.** A URL is
recognised by `scheme://`, so `file:/srv/images/disk.qcow2` is taken as a
relative path whose first component is a directory called `file:`, and
reports `No such file or directory`. Write three slashes.

`http` and `https` are served too, and have a section of their own below.
Every remaining scheme is refused by name: `s3` and `nbd` each have a message
saying that instar does not accept that scheme yet, and any other scheme gets
a generic one. An argument with no `://`, such as `weird:name`, is a path
exactly as it always was.

`--chain` is refused over a URL. It would not fail to work -- chain discovery
opens the image and each of its parents directly, so over `file://` it would
succeed without ever reading a byte through the fetcher, and look like a
feature that is supported when it is not.

The fetcher's own stderr is shown only with `--verbose`. It reports what it
is serving and that its peer closed the socket, even on a run that goes well,
so a default run is silent on stderr for a URL exactly as it is for a path.
Nothing is lost on a failure: the message the user reads is written by instar
from the fetcher's status, not taken from its output.

The fetcher is confined before it reads anything from its peer: it can open no
path and make only the system calls it serves with. `--verbose` prints one
line per layer saying either that the kernel provides it and the fetcher has
applied it, or that the kernel cannot and the fetcher runs without it, so on a
kernel without Landlock or without the seccomp kill action the run still goes
ahead and tells you which layer it lacked. If the fetcher is killed by a
signal, instar reports it on stderr whatever verbosity was asked for, naming
the signal and saying the input was not read to the end. `SIGSYS` means the
fetcher made a system call its sandbox does not allow. That is a bug in
instar, not a fault in your image or in how you ran the command, and worth
reporting with the pid and the command line.

The virtual disk's size comes from the capacity the fetcher advertises. The
`disk size` figure still comes from the host's `stat` of the file, because
the fetcher reports an apparent size and nothing for how much of it is
allocated. That is only possible because a `file://` input has a local path;
an `http://` input has none, and reports no disk size at all.

## An `http://` or `https://` input

`instar info` reads an image straight from a web server, fetching only the
bytes the image's own metadata asks for rather than downloading the file.
`info` is one of ten operations that accept a URL, and which operations and
arguments those are is in [remote-input.md](/components/instar/remote-input/); this section
describes the transport they all share, and what is particular to `info`.

```bash
instar info https://images.example.com/cloud/disk.qcow2
instar info http://images.example.com/cloud/disk.qcow2
instar info --output json https://images.example.com/cloud/disk.qcow2
```

**The report is the same report.** For the same image, `instar info` over
`http://` or `https://` prints what it prints for a local path, line for
line, in both `human` and `json` form, except for the two things that cannot
be the same: the name, which is the URL, and the `disk size` column,
described below.

### How it is read, and which process does what

The privileged process resolves the host name, screens every address the name
resolves to, pins one of them, connects to it, and passes the connected
socket to `instar-fetch` over the control socket. The fetcher speaks HTTP and
TLS over the socket it was handed and does nothing else: **it resolves
nothing, connects to nothing and opens no path.** Its sandbox gives it no way
to make a socket at all, which is what makes the address policy below a
boundary rather than advice — a fetcher that a hostile server took over still
cannot dial anything, because it has no means to.

DNS rebinding therefore does not arise. The name is resolved once, one
address is pinned, and every connection and replacement connection goes to
that address; the fetcher cannot ask for a different one.

What instar reads, it reads with ranged GETs. The first request is a one-byte
`Range: bytes=0-0` probe, which sizes the source from its `Content-Range`
and records the validator the source is pinned to. Every later read is a
ranged GET carrying `If-Range` with that validator, so a source replaced
under the read is noticed rather than silently stitched together out of two
images. A ranged read of this kind writes nothing to disk and keeps no part
of the image between runs; `--spool`, described below, is the exception, and
it writes a copy you asked for to a directory you named.

### How fast it is

Within one run the fetcher keeps up to 32 MiB of what it has read in memory,
and when it sees a read continue where the last one ended it fetches ahead,
up to 1 MiB in one request. What that buys depends on the image, and there is
nothing to configure:

- **A sequential read makes far fewer requests.** Reading a source straight
  through took 4096 requests for 256 MiB before and takes 260 now, with the
  same bytes transferred. This helps in proportion to how much of the time is
  spent waiting on round trips.
- **An image with small clusters stops being read repeatedly.** The image is
  read in 64 KiB pieces, so an image whose clusters are smaller than that
  asks for the same piece many times. The memory removes the repeats: one
  image went from 15.9 times its size transferred to its size.
- **An image at qemu's default 64 KiB cluster size gains nothing from the
  memory alone,** because nothing is read twice there. Only the fetching ahead
  helps it.
- **A scattered read is not sped up much.** Fetching ahead only happens where
  the next read is the next piece of the source, because transferring pieces
  nobody asked for would defeat the point of reading over HTTP. A trace of
  thirteen scattered reads went from 13 requests to 12, with exactly the same
  bytes.

A server too slow to deliver a 1 MiB read inside the fifteen seconds one
request is given is read in single 64 KiB pieces from then on rather than
failing, so fetching ahead cannot make a source unreadable that would
otherwise have been read. The floor is unchanged by it: a server that cannot
sustain about 4 KiB/s fails now as it did before. Only a remote input is held
in memory this way; a local file is not, because the kernel already does it.

### Which addresses instar will not dial

After resolution and before any connection, each address is screened, and a
name is refused **whole** if any one of its addresses is refused. That is
deliberate: letting instar connect to whichever of a name's answers happens
to pass would let whoever controls the answers choose, which is the attack
the screening is for.

Refused, by class: loopback, link-local (`169.254.0.0/16` and `fe80::/10`,
which is where a cloud metadata service lives), the private ranges (`10/8`,
`172.16/12`, `192.168/16`), carrier-grade NAT (`100.64/10`), IPv6
unique-local (`fc00::/7`) and the deprecated site-local range (`fec0::/10`),
multicast, broadcast, the unspecified address, an IPv4 address written as an
IPv6 one in any of its embeddings (`::ffff:0:0/96`, `::/96`, the NAT64
prefixes `64:ff9b::/96` and `64:ff9b:1::/48`, 6to4 `2002::/16` and Teredo
`2001::/32`), and the IANA special-purpose IPv4 ranges that mean what the
classes above mean (`0.0.0.0/8`, which some stacks route to the local host,
`192.0.0.0/24`, which holds the `192.0.0.170` NAT64 discovery address,
`192.88.99.0/24`, the 6to4 relay anycast address, `198.18.0.0/15`, reserved
for benchmarking and used inside networks for service addresses, and
`240.0.0.0/4`, reserved and used privately inside some clouds). Everything
else is permitted, which is the honest default for a program whose job is to
read a file from a web server.

The embeddings are refused for the embedding and not for what they wrap,
because an IPv4 address arriving in one of these forms is an IPv4 address the
rules above would never have seen. The NAT64 prefixes are the ones that
matter today: an IPv6-only network with a NAT64 gateway — the ordinary
arrangement in an IPv6-only cloud — carries `64:ff9b::169.254.169.254` to the
IPv4 metadata service, so a resolver answering with an address in that prefix
would otherwise reach exactly what the link-local class is there to refuse.

The message names the family and the class and never the address, because the
address came from the resolver and a resolver is the thing being defended
against:

```
Error: "instar will not read http://169.254.169.254: the host resolves to an IPv4 link-local address, which instar refuses for a remote input. A name is refused whole when any one of its addresses is refused, so that a resolver cannot choose which of its answers instar connects to"
```

### What is refused in the URL itself

Parsed before anything is resolved or connected to, each with a message of
its own:

- a user name or password (`http://user:pass@host/x`), since instar sends no
  credentials of any kind — there is no `.netrc`, no bearer token and no
  way to add a header
- a fragment (`#`), which never leaves a client, so instar refuses one rather
  than dropping it silently
- whitespace, a NUL, or any byte outside printable ASCII; an
  internationalised host name has to be given in its punycode form
- a host that is not letters, digits, dots and hyphens, or an IPv6 literal in
  brackets
- an empty port, a port of `0`, or one that is not a number from 1 to 65535
- a host over 255 bytes, or a request target over 8192

A query string is kept and sent as typed, because it is how a signed URL
carries its signature. Nothing is percent-decoded: the request target is sent
byte for byte as it was written, so instar and the server cannot disagree
about an escape.

### What is refused when the source is opened

Each of these ends the run non-zero with its own sentence, before any image
data is read:

- **A server that cannot serve a byte range**, which answers the probe `200`
  with its whole body: *"the source cannot serve a byte range and offered its
  whole body instead; pass --spool DIRECTORY to read it once into a copy in
  DIRECTORY and work from that copy"*. `--spool` copies the whole object before
  anything is read from it, so on `info` it costs the size of the object to read
  a header; see [a source that cannot serve byte
  ranges](/components/instar/remote-input/#a-source-that-cannot-serve-byte-ranges).
- **A source with nothing to pin it to** — no strong `ETag` and no
  `Last-Modified`: *"so a change to it part-way through a read could not be
  detected, and instar will not read it"*. A weak entity tag does not count,
  because `If-Range` compares strongly, so a weak tag sent back would never
  match and every read would look like a changed source.
  `--spool` lifts this refusal too: a spooled source is requested once, so
  the copy is what pins it.
- **A redirect**, which is never followed: *"the address a redirect names was
  never resolved or screened — so pass the URL the redirect leads to
  instead"*. Following one would mean requesting from a host the privileged
  process never screened, which is the whole of what the screening is for.
  The `Location` header reaches neither the message nor the privileged
  process.
- **`404` or `410`**, as *"the source does not exist at the address it was
  asked for"*, and **`401` or `403`** as *"the source refused access, and
  instar sends no credentials"*. **`429` or `503`**, which are a server
  saying it is rate-limiting requests or cannot serve them now, are reported
  as *"the source asked instar to slow down ... so this is a source to read
  again when it is not"*, straight away and without retrying: the run does not
  wait out a `Retry-After` header, and mid-read the same answer says the same
  thing rather than claiming the image changed. Any other status instar has no
  use for is reported as a failed read of the source.
- **A source that stalls.** One request is given fifteen seconds and one read
  forty-five, over all its attempts and pauses, so a server that says nothing
  fails inside the bound rather than hanging. A `408` or a `504`, which is a
  server or a gateway saying it gave up waiting, is reported the same way.
- **A connection that keeps failing.** A failed connection is replaced by
  asking the privileged process for another to the pinned address, up to four
  connections in a row with no answer over any of them and thirty seconds of
  reconnecting; past either, the read fails. Each failed connection prints one
  line on stderr naming the attempt, at any verbosity, so a read that
  recovered from one still says that it happened.

No sentence a user sees contains text the server chose. Every one of them is
written by instar and selected by a number that crosses the socket; a status
line, a reason phrase, a header value and a response body all stop at the
fetcher.

### TLS

The trust anchors are compiled into `instar-fetch`. Nothing is read from the
filesystem — not a trust store, not `/etc/resolv.conf`, not `/etc/hosts` —
because the fetcher's sandbox denies it every path.

`INSTAR_FETCH_TRUST_ANCHOR` names a file holding **one DER-encoded
certificate** to use instead. The privileged process reads the file and sends
the bytes to the fetcher over the control socket, because the fetcher can
open no path; DER rather than PEM so that the privileged process parses
nothing and only the sandbox validates the certificate.

**It replaces the compiled-in anchors; it does not add to them.** A run that
sets it trusts that one certificate and no public root, so a URL served by a
publicly-trusted certificate will fail while it is set. It exists so that a
private certificate authority, or a test with a throwaway one, can be used
without a public trust store. Because narrowing what instar trusts deserves
the same visibility as widening what it dials, a run that reads an anchor
says so on stderr at any verbosity:

```
instar: INSTAR_FETCH_TRUST_ANCHOR is set, so this run trusts only the certificate in /path/to/anchor.der and none of the compiled-in public roots
```

That line is what explains a public source failing verification months after
somebody left the variable in an environment file.

**A file that is not a single DER certificate is not diagnosed as one.** The
privileged process parses nothing — that is what DER is for here — so a PEM
file, which is the form most people have on hand, or a truncated certificate,
is passed to the fetcher and refused there as an anchor no TLS session can be
built on. What a user sees is the generic refusal that the TLS session could
not be established or verified, with nothing in it naming the variable. A path
that cannot be **read** is different, and ends the run naming both the
variable and the file. So if a URL fails to connect while this is set,
suspect the anchor: `openssl x509 -in anchor.pem -outform der -out
anchor.der` converts the file most people have into the one this wants.

**Two shapes are refused by name rather than passed on**, because for both
the generic TLS refusal would be the wrong sentence. A file longer than
16 KiB cannot be the single certificate this takes, and is refused as such
before anything is sent; the read itself stops one byte past that bound, so a
variable naming `/dev/zero` or a pipe something keeps writing to ends the run
instead of filling memory. A FIFO with no writer still blocks in `open`, which
no read limit reaches and which instar does not time out: a path the operator
named that nothing will answer is the same problem as one on a dead NFS mount.
An **empty** file is refused too: empty is how the
protocol spells "no anchor", so passing one on would leave the compiled-in
roots in place while the run believed it had replaced them — the one
misreading of this variable that would otherwise fail silently.

### Two environment variables

`INSTAR_FETCH_ALLOW_LOOPBACK` and `INSTAR_FETCH_TRUST_ANCHOR` apply to every
operation that reads a URL, not to `info` alone, and are described in
[remote-input.md](/components/instar/remote-input/#two-environment-variables).

### The `disk size` column

`disk size: unavailable`, and in `--output json` the `actual-size` key is
omitted altogether — from the image and from every child. That is what real
`qemu-img` prints for a remote source, measured rather than guessed, and
matching it is the point: the alternative was instar inventing a rendering in
the one column the project's contract says must agree with `qemu-img`, and a
zero would have been worse than either, since an image whose allocation
nobody knows would read as one occupying no space.

The length of the object is still reported, where it belongs, as the `/file`
child's `file length`. `--ignore-quirks` does not change the column: it asks
for the true filesystem size in place of the computed one, and there is no
filesystem.

### Sector rounding

Where a format's protocol length is rounded up to a 512-byte sector (raw
and unknown images, a VMDK flat descriptor, and the parallels, bochs,
cloop, dmg and qcow formats), a length within 511 bytes of `u64::MAX`
cannot be rounded without wrapping to zero. `info` refuses it with "cannot
be rounded up to a whole 512-byte sector" rather than print a wrong
figure. A qcow2's `file length` keeps the exact protocol length and is
not rounded.

### `--chain`

Refused over a URL, as it is over `file://`, with
`instar cannot discover a backing chain over a URL yet; pass a local path`.
Chain discovery opens the image and each of its parents itself, so it would
need a second remote object and a policy for which remote objects may be
read.

### A failure part-way through a read names the read

A failure at **open** — any of the refusals listed above — renders its own
sentence, because the status travels back on the reply that opens the source.
A failure **part-way through a read** is named too: where the backing
store recorded a reason, `info` reports that reason in place of the generic
no-result message.

The generic

```
Error: "No info result received from guest"
```

is reported only for the narrower case it describes: a guest that sent no
result and a backing store with no recorded reason to offer.

The fetcher's own account of a changed or truncated source stays on its
stderr, which is inherited only under `--verbose`, and carries detail the
host's sentence does not:

```
instar-fetch: the source is no longer the one that was pinned when it was opened (HTTP status 200); this is reported once, however often it happens
```

A run whose parse *did* produce a result is covered by the same rule. The
recorded reason is consulted at the result rather than after the run loop, so
a source whose later reads fail exits non-zero and prints nothing, instead of
describing the image and exiting 0. That matters because the guest can reach
a complete-looking description over a failed read: it bails only on a failed
read of sector zero, and the VHD footer and DMG trailer probes both fall
through when their read fails, so a result can describe a truncated tail as
`file format: raw`.

### Known limitation: a source pinned by its modification date has one-second resolution

A source is pinned to a strong `ETag` when it offers one and to its
`Last-Modified` date when it does not, and every later read carries the pinned
value back as `If-Range`, so a source that changes under a read is detected
and the read fails. A date is only as precise as HTTP writes one, which is a
second: a source rewritten inside the same second as the date that was pinned
answers the conditional question with a yes, and the reads after it would
stitch bytes from two different images together with nothing noticing. Every
other inconsistency on this path is detected and fails as a changed source.

This is HTTP's own weakness rather than instar's, and it applies only to a
server that offers no entity tag at all — a strong tag has no such window.
Refusing every source that offers only a date would refuse a large share of
real object stores, which is why it is written down here instead.

### Known limitation: the `/file` child is still described as a file

`qemu-img` reports a remote child's `protocol type` as `http` and its JSON
`format` as `"http"`, and omits the child's `format-specific` and
`dirty-flag` members. instar still says `file` and keeps both. Everything
else about the child, including the `file length` and the absent disk size,
matches.

## Version compatibility

Different qemu-img versions produce slightly different output formats:

- **qemu-img 6.0-7.2** (Debian 12 bookworm): No "Child node '/file'" section
- **qemu-img 8.0+** (Debian 13 trixie): Includes "Child node '/file'" section

By default, instar detects the installed qemu-img version and emits matching
output. This ensures true drop-in replacement compatibility.

To explicitly specify which qemu-img version's output format to use:

```bash
# Emit output compatible with qemu-img 7.2 (no Child node section)
instar info --qemu-version 7.2 image.qcow2

# Emit output compatible with qemu-img 10.0 (includes Child node section)
instar info --qemu-version 10.0 image.qcow2
```

See [output-formats.md](/components/instar/output-formats/) for detailed documentation on
output format profiles.

## A qcow2 v2 header's extensions

qemu writes header extensions into a `compat=0.10` (v2) header as well
as a v3 one, starting at offset 72 where the v2 header ends, and
`info` reads them from either version. The visible case is a v2
overlay: `qemu-img create -o compat=0.10 -b base -F qcow2 ovl` records
the backing format there, and `info` reports it as `qemu-img info`
does.

Three records mean something different in a v2 header, because v2 has
no feature words. What `info` does with each matches what qemu-img
10.0.13 was measured to do:

| Record | v3 | v2 |
|---|---|---|
| Backing format (`0xe2792aca`) | Reported | Reported |
| LUKS header pointer (`0x0537be77`) | Read | Read -- `qemu-img create -o compat=0.10,encrypt.format=luks` writes one, and `crypt_method` is at offset 32 in both versions |
| External data file (`DATA`) | Reported | Not reported: honouring one needs the `INCOMPAT_EXTERNAL_DATA` bit, which a v2 header has nowhere to carry, so qemu refuses to create the shape and reports no data file for a crafted one |
| Dirty bitmaps (`0x23852875`) | Usable only with autoclear bit 0 set | Always inconsistent: offset 88 is *inside* a v2 header's extension area, so there is no autoclear word to consult. qemu refuses to create bitmaps in a v2 image ("Cannot store dirty bitmaps in qcow2 v2 files") and warns that a crafted one's bitmaps "must all be considered inconsistent" |

`info` read extensions only from a v3 header until
[issue #987](https://github.com/shakenfist/instar/issues/987), so a v2
overlay's "backing file format" line was missing.

The table is about `info`. The decrypting read path the other
operations share (`convert`, `dd`, `compare`) still scans for the
LUKS extension only when the header is v3, so for a v2 encrypted
image `info` can report the pointer while those cannot find it.
Widening that scan is a change to the read path rather than to the
header parser, and belongs with the operations that use it.

## VHDX sizes

A VHDX's virtual size and block size (reported as the cluster size)
are read from the File Parameters and Virtual Disk Size metadata
items, which `info` finds by GUID in the metadata table. SPEC(VHDX)
2.6.1.2 gives metadata items no fixed order or position, so `info`
never assumes one. If the metadata cannot be parsed (a missing
required item, an item outside the file, or a block size that is not
a power of two between 1 MiB and 256 MiB), `info` reports the file's
size as the virtual size and no cluster size, rather than a value it
could not trust.

## Split VMDK sizes

A `twoGbMaxExtentSparse` descriptor names one sparse extent file per
extent, and each of those files carries its own capacity in its VMDK4
header. `info` reports each extent's virtual size, and sums them for the
image's, from those header capacities, as `qemu-img info` does, and not
from the span the descriptor's extent line declares (issue #1116). A
well-formed image has the same number in both places. Where they differ,
which is damage or hand-editing, `info` reports qemu-img's figure and
does not say that the two disagree; the operations that read the image
refuse the extent. A sparse extent whose header cannot be read is
reported at its line's span. See
[vmdk/vmdk-extents.md](/components/instar/vmdk/vmdk-extents/#instar-support).

The figure is not only `info`'s. It becomes the descriptor's declared
virtual size in the chain config, so it is also the size `convert`,
`compare` and `bench` work from, while the device the guest reads
through is still laid out from each extent line's span. For a
disagreeing descriptor the host therefore sizes the operation from the
headers while the guest routes reads by the lines, which is harmless
only because the guest refuses such an extent before any read of it
completes.

## Differencing images

A differencing VHD (`disk_type == 4`) or differencing VHDX (`HasParent`
set) has its parent reported as a backing file, in both human
(`backing file: ...`) and `--output json` (`backing-filename` /
`full-backing-filename`) forms — the same fields qcow2's backing file
already uses. `convert`, `dd`, `compare`, `bench` and `rebase` compose a
differencing source against its parent; `measure` and `check` still
refuse one outright, like `map`. `instar info` composes no sector data
either way, so it has no wrong answer to give regardless of which of
those applies, and it is what a user reaches for when an operation that
does refuse declines to read the image. See the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page for the full per-op record.

A VMDK whose descriptor carries a `parentFileNameHint` is reported the
same way, in both subformats: a monolithicSparse image's descriptor is
embedded in its binary header, a monolithicFlat image's descriptor is the
file, and either names its parent with that line. `create` writes it and
`rebase` rewrites it, so reading it back is what lets every subcommand
answer "what is this image's parent" the same way. `commit` is the
caller that depends on it: with no recorded parent to compare against, it
refused every vmdk commit that did not name the parent with `-b`.

Reporting the parent also composes it. A sparse vmdk overlay's unallocated
grains now read through the parent, as `qemu-img` does, where they used to
read as zeros, for every caller that reads the chain. And an unresolvable
recorded parent (missing, outside the backing allowlist, or in Windows
convention) is a hard error for a vmdk hop as it is for a qcow2 one, so
`info --chain` on such an overlay exits 1 with `error discovering backing
chain` where it used to list the one image.

`backing-filename-format` reports `vpc`, `vhdx` or `vmdk` to match the
child, not the `qcow2` that field defaults to when no backing format is
recorded. A differencing image records no backing-format field of its
own, but SPEC(VHD), SPEC(VHDX) and SPEC(VMDK) all require a parent to be
the same format as its child, so the format is known without one; qemu's
own vmdk driver fills the field in the same way.

instar's human output for a reported parent carries the resolved path
(`backing file: base.vmdk (actual path: /images/base.vmdk)`) and no
`backing file format:` line, for all three of these formats. qemu-img
prints a format line for a vmdk parent and prints nothing at all for a
VHD or VHDX one, because its drivers for those formats do not expose the
parent as a backing file. Reporting a parent instar can see is the
deliberate choice described above; the rendering follows the VHD arm that
established it rather than qemu-img.

**A reported parent is not a resolved parent.** `info` on its own
decodes a parent reference from the image's own header and prints what it
finds; it does not open the result. For VHD that reference is the parent
unicode name in the dynamic header, and only that -- the eight parent
locator entries beside it are parsed by the `vhd` crate but no read path
consults them, so a differencing VHD whose name field is blank reports no
parent even when its locator table names one. For VHDX, which has no name
field, it is the parent locator item.
`--chain` does resolve a VHD or VHDX parent and walk into it, under the
same allowlist and depth checks a qcow2 backing file gets — but only
when it can: whenever a parent cannot be resolved, the walk ends at the
last image it did resolve, and that image's own unresolved reference is
reported rather than the command erroring (see
[chain-discovery.md](/components/instar/chain-discovery/) for the reasons and the exact
stderr line). A parent locator is attacker-controlled
data — it can name an absolute path, a relative traversal, a UNC share
or a URL — so treat `backing-filename` on a differencing image as a
string the image claims, not a file instar has validated.

## Known limitations

### A read that fails during the parse fails the command

If a read fails while `instar info` parses an image, the command fails and
names the read, even when the parse still produced a result. `qemu-img info`
may print what it could read from a damaged but parsable file.

A failure discovered after the description was written leaves that
description on stdout, complete, and still exits non-zero (under
`--output json` too). Scripted callers must test the exit status, not the
presence of output.

### A Windows-convention parent has no "actual path"

`info` shows where a relative backing reference resolves, joined onto
the image's directory, as qemu-img does. A parent recorded as a Windows
absolute path -- a drive letter (`C:\images\parent.vhdx`) or anything
rooted at `\\` (a UNC share, or a `\\?\Volume{...}` path) -- is
absolute in its own convention and names no file on this host, so it
is treated as a POSIX absolute reference is: reported exactly as the
image records it, with no "actual path", and JSON's
`full-backing-filename` repeats it verbatim.

```
backing file: \\attacker\share\probe
```

It used to be joined onto the image's directory, producing an "actual
path" such as `/images/\\attacker\share\probe` that cannot exist
([issue #658](https://github.com/shakenfist/instar/issues/658)). This
applies to both differencing formats: a VHD parent unicode name and a
VHDX `absolute_win32_path` or `volume_path` locator key are all
reported as stored. A relative VHDX locator is rendered back into POSIX
convention, so `create -f vhdx -b parent.vhdx` followed by `info`
reports `parent.vhdx` and resolves correctly. A *relative* reference
already in Windows convention, such as a VHD parent name of
`..\parent.vhd`, is still joined onto the image directory without
being normalised. The full account, including which locator key `info`
prefers and why the relative case is rendered back, is the [VHD and VHDX differencing](/components/instar/quirks/differencing/) page.

This holds for a qcow2 or VMDK backing reference too, and `info` and
the reading operations agree about it. A name such as
`C:\images\base.qcow2` is also a legal POSIX file name, and chain
discovery used to join it onto the image's directory: a file of exactly
that name sitting beside the image was opened as the backing file,
while `info` reported the reference with no "actual path" and so showed
nothing of the kind. Discovery now refuses such a reference, naming it,
and the reading operations open nothing for it -- which is also what
`qemu-img` does, for its own reason: it reads everything before the
first colon as a protocol name and reports `Unknown protocol 'C'`.
Every drive-letter spelling counts -- `C:\images\base.qcow2`,
`C:/images/base.qcow2` and the drive-relative `C:base.qcow2`, which
qemu-img refuses for the same reason whatever follows the colon -- as
does a `\\server\share` root.

Plain `info` still describes such an image and exits zero, printing the
reference as recorded with no "actual path": it reports what the header
says and refuses nothing. `info --chain` on a qcow2 or VMDK overlay now
exits non-zero instead, because a qcow2 chain is not fail-soft -- a
listing that cannot be completed is an error rather than a short
listing. A VHD or VHDX reporting walk still ends its listing at the
child that records the reference, prints the reason on stderr, and
exits zero, which is the fail-soft behaviour differencing parents have
always had.
