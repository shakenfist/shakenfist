# Security model and image-handling vulnerabilities

This page describes instar's security model: what it trusts, what it
treats as hostile, and how format auto-detection and references to other
files are handled. It then lists disclosed CVEs related to image handling
and qemu-img across major virtualization platforms: oVirt, Proxmox VE, and
OpenStack, as well as general qemu-img vulnerabilities. The oVirt and
Proxmox VE sections also list vulnerabilities in those platforms'
management layers that do not involve image handling, such as
authorisation and authentication bypasses. Each CVE ID links to its
National Vulnerability Database record.

## Table of Contents

1. [Threat model](#threat-model)
   - [The KVM sandbox](#the-kvm-sandbox)
   - [Parser vulnerability containment](#parser-vulnerability-containment)
   - [The host/fetcher partition](#the-hostfetcher-partition)
   - [What a path may name](#what-a-path-may-name)
   - [Concurrent writers](#concurrent-writers)
2. [Format auto-detection](#format-auto-detection)
3. [Disclosed vulnerabilities](#disclosed-vulnerabilities)
4. [Cross-Platform qemu-img Vulnerabilities](#cross-platform-qemu-img-vulnerabilities)
5. [OpenStack Vulnerabilities](#openstack-vulnerabilities)
6. [oVirt Vulnerabilities](#ovirt-vulnerabilities)
7. [Proxmox VE Vulnerabilities](#proxmox-ve-vulnerabilities)
8. [Image Format Specific Issues](#image-format-specific-issues)
9. [Recommendations](#recommendations)
10. [References](#references)

---

## Threat model

Every disk image instar is given is treated as hostile, and so is
everything read from it: headers, the paths of backing files, external
data files and VMDK extents, and any string the guest reports back. Format
parsing runs inside a minimal KVM guest, so a parser exploited by a
crafted image is confined to that guest. The host process does as little
parsing as it can; the bounded header reads it does make before the guest
starts are listed in
[ARCHITECTURE.md](https://github.com/shakenfist/instar/blob/develop/ARCHITECTURE.md#security-model).
A path an image names is opened only after it passes the backing path
allowlist ([chain-discovery.md](/components/instar/chain-discovery/#path-validation)). An
input read over the network adds a second confined process, whose
boundary and what it does and does not guarantee are described in
[The host/fetcher partition](#the-hostfetcher-partition).


### The KVM sandbox

```mermaid
flowchart LR
    subgraph host["Host system"]
        infile[("Input file")]
        outfile[("Output file")]
        vmm["instar (VMM)<br/>File I/O<br/>KVM setup<br/>Virtio"]
        subgraph sandbox["KVM sandbox"]
            guest["Guest (no_std Rust)<br/>Format parsing<br/>Image operations<br/>NO filesystem access<br/>NO network access"]
        end
    end
    infile --> vmm
    vmm --> outfile
    vmm -- "virtio-block: guest reads" --> guest
    guest -- "virtio-block: guest writes" --> vmm
```

### Parser vulnerability containment

If a malicious image exploits a parser bug in the guest:

1. **Memory corruption stays in guest**: The guest has its own address space
   (32 MiB by default, raised by `--max-guest-memory` for Argon2id; see [convert](/components/instar/convert/)), completely isolated from the host via EPT (Extended Page Tables)

2. **No escape paths**: The guest can only:
   - Read/write to virtio-block devices (which are files the VMM already opened)
   - Write to a serial port (for status messages)
   - Execute HLT to shut down

3. **No syscalls**: The guest runs in `no_std` Rust with no operating system.
   There is literally no mechanism to request host services.

4. **Worst case**: The guest crashes, hangs, or produces garbage output. The
   host terminates it via timeout and reports an error.

### The host/fetcher partition

An input given as a URL is read by two processes, not one. The privileged
process is instar itself: it holds `/dev/kvm` and the files the user named,
it resolves the host name, screens every address the name resolves to, pins
one and connects to it. The fetcher, `instar-fetch`, is a separate executable
the privileged process starts, and it is the one that speaks HTTP and TLS to
the server. It is assumed hostile from the first byte it reads, because what
it reads is chosen by a server instar does not control. It never holds
`/dev/kvm`: the privileged process starts it before it opens that device, so
there is no descriptor for the fetcher to inherit.

What crosses between them is one `AF_UNIX` / `SOCK_SEQPACKET` socket, and
nothing else: no shared memory, no path both can open, no serialisation
library. The protocol on it is a fixed-layout, offset-addressed byte
protocol. The privileged side asks for a length of bytes at an offset, and
the fetcher answers with a fixed-size header followed by opaque bytes; a
failure is a number from a closed set, never text the server chose. The
messages and their bounds are in
[fetch-protocol.md](/components/instar/crates/fetch-protocol/#wire-format).

The boundary is described by what the fetcher holds, and it is not empty. A
fetcher holds its standard descriptors, which are `/dev/null` or stderr
rather than the user's stdout, and its end of the host socket. For a remote
input it then receives one more over that socket: the connected network
socket the privileged side dialled after screening the address and pinning
it. That connected socket, to one address, is the one capability the
fetcher has that matters, with a single exception: under `--spool` it is
also passed a second descriptor, to a file the privileged side created,
named and will remove, in the directory the user named. The fetcher cannot name, reopen, shorten
or grow it, and the kernel stops it writing past `RLIMIT_FSIZE`. It can
rewrite bytes already in the copy, for instance through a shared mapping;
that gains it nothing, since the bytes are its own remote body either way. The descriptors it is started with and the way
they are placed are in the
[Lifecycle section of fetch-protocol.md](/components/instar/crates/fetch-protocol/#lifecycle).

From that follows what a fetcher cannot do. It cannot resolve a name, so
a server cannot steer it, or DNS rebinding steer the run, to a different
host. It cannot open a path, and so cannot read a trust store, a
configuration file, or any of the user's files beyond the ones it was handed
-- for an input named as a `file://` URL that is the input itself, opened
by the privileged side and passed in, and under `--spool` that file
as well. It cannot make a second connection or
dial any address: a replacement connection to the same pinned address is a
request to the privileged side, which makes it or refuses. It cannot create
a process, and it cannot make a system call its backend's policy does not
list, which ends the process; that list is the calls the backend was
measured making plus a small margin of calls it never made. Each of these
that a kernel layer enforces holds only where the running kernel provides
that layer; on a kernel that does not, the fetcher runs without it and
`--verbose` says so. How each layer works, and what each backend's policy
lists, is in the
[Lifecycle section of fetch-protocol.md](/components/instar/crates/fetch-protocol/#lifecycle).
The address classes the privileged side refuses to dial are in
[info.md](/components/instar/info/#which-addresses-instar-will-not-dial), and what it refuses
in the URL itself is in
[info.md](/components/instar/info/#what-is-refused-in-the-url-itself).

None of this makes a compromised fetcher harmless, and the design does not
need it to. A fetcher that a hostile server has taken over can return
different bytes than the server holds, report a different size, refuse to
answer or answer slowly. That degrades to the attacker controlling the
image, which is the assumption instar already makes about every input:
the bytes go to the guest, which parses them as hostile and is confined
for that reason
(see [Parser vulnerability containment](#parser-vulnerability-containment)).
So the partition is cheap, because all it has to do is confine a
compromised fetcher to being a source of image bytes. It does not have to
make those bytes trustworthy. A fetcher that stalls is bounded by the
privileged side's deadlines, which are in
[remote-input.md](/components/instar/remote-input/#deadlines-and-retries). This is an
argument and not a test, and it is worth being plain about that: no test
can hold a property of the form "nothing worse than this can happen". What
the denial tests below supply is the premise it needs, that bytes are the
only thing a compromised fetcher can reach the rest of the system with.
Three residues are worth naming, because "nothing but bytes" is not quite
true. Under `--spool` a compromised fetcher can fill the spool file up to
its cap, which is the smaller of a fixed ceiling and the free space on the
spool directory; the file is the privileged side's to measure and remove.
Under `--verbose` the fetcher's standard error is the user's
terminal rather than `/dev/null`, so it can write what it likes there,
terminal escape sequences included; and it chooses its own exit status.
Neither of those reaches an image or a file, but a threat model that claimed
"nothing but bytes" without saying so would be overclaiming.

The claims differ in how well they are evidenced, and a reader citing this
page should know which is which. Some are demonstrated by a test that
performs the forbidden act and watches it fail, with a control showing the
same act succeeds when the layer is not applied: opening a path is denied
while a descriptor the fetcher was handed keeps reading; a system call off
the allowlist ends the process with `SIGSYS`, for each backend; `socket`,
`socketpair`, `connect` and `bind` each end the same way, so the fetcher's
network access is exactly the descriptor it was passed; and a fork is
refused by a process limit the privileged side sets on it between the
fork and the exec, which is the only point at which it can be set. That
last one holds only for an unprivileged fetcher, because the kernel
exempts root and the `CAP_SYS_RESOURCE` and `CAP_SYS_ADMIN` capabilities
from that limit, and the test that shows it skips on a privileged harness
unless it is told it must not. A privileged fetcher is still stopped from
creating a process by the allowlist, which holds no such call, but it is
the allowlist and not the limit doing it.
Others rest on state read back from `/proc`, which shows a policy is in
force and not what the policy prevents: the set of descriptors a live
fetcher holds, the lowered resource limits, the installed filter and
`no_new_privs`. And some rest on the absence of code, which no test can
demonstrate. That the fetcher is started before the VM it serves opens
`/dev/kvm` is an ordering the code keeps and the descriptor read-back is
consistent with, but nothing asserts the ordering itself -- and it is the
whole guarantee only for a subcommand that resolves one input. `compare`
resolves two, so its second fetcher starts after a `/dev/kvm` has been
opened and closed, and there the close-on-exec default in the KVM crate is
what prevents inheritance. That a hostile response header cannot
reach the privileged process is an argument of the same kind: that process
never parses an HTTP response, so there is no parser for a header to
exploit, and every message it does parse from the fetcher is a fixed-size
header, carrying bytes it does not interpret where it carries any. The
same holds for the privileged binary gaining no HTTP, TLS or
async-runtime dependency. These
are among the strongest claims here, because an absent parser cannot be
exploited, but they are strong by construction and not by measurement.

The partition does not cover three things. There is no deadline on a whole
operation, no cap on the bytes or requests a run may use, and no limit on
the memory or processor time the fetcher itself may consume, so a server
that answers every block slowly but correctly is indistinguishable from a
slow disk; the limits that do exist are in
[remote-input.md](/components/instar/remote-input/#deadlines-and-retries). A pin detects a
change to the source only as well as the validator it was given: instar
refuses a source with no strong entity tag and no modification date, and a
source pinned by date can be rewritten inside that date's one-second
resolution without anything noticing (see
[info.md](/components/instar/info/#known-limitation-a-source-pinned-by-its-modification-date-has-one-second-resolution)).
And the partition says nothing about what the guest does with the bytes,
which is the previous section's subject.

### What a path may name

Every path instar opens is either one the operator typed or one it read out
of an image, and the two are trusted differently.

**An argument must name something instar can read.** A path naming a FIFO or
a Unix socket is refused before anything is opened:

```
Error: "info: instar cannot read 'image.vmdk', because it is a named pipe: it holds no image, and opening one for reading waits for a writer with no timeout, so the command would hang rather than fail; pass a regular file or a device node"
```

The refusal is at the same gate that decides [which arguments accept a
URL](/components/instar/remote-input/#which-arguments-accept-a-url), for the same reason and
in the same place: before the first open. It is there rather than at any one
open because a local input is opened three times over before a line of
format code runs -- to measure it, to attach it, and to ask whether it is a
VMDK descriptor -- and a read-only open of a FIFO waits for a writer with no
timeout, so `instar info` on one used to hang with no output at all. A
regular file and a device node both pass: `instar info /dev/sda` is a
supported thing to do, and a device carries no length in its stat, which is
why instar measures one by seeking it.

Only the arguments an operation *reads* are tested. A FIFO named as an
output is not refused here, because a read-write open of one returns rather
than waiting: `create -f raw` on a FIFO fails at its `ftruncate` and leaves
the node alone, which is behaviour the tests pin.

A relative `-b` is tested where the operation will open it. `create`,
`rebase` and `commit` each join one onto the directory of the image they
work on, as `qemu-img` does, so the gate joins it the same way rather than
stat'ing the cwd -- a file of that name in the cwd is not the file that will
be opened, and the file beside the image is. Skipping the reference instead
left `instar rebase -b base.qcow2 overlay.qcow2` hanging on a FIFO beside
the overlay.

**A path read out of an image is opened as the walk proved it.** The
allowlist walk establishes that every component of a backing path is
symlink-free and inside the allowlist, and returns the physical path it
proved. The open that follows is a second resolution of that name, so
instar makes it with `openat2(RESOLVE_NO_SYMLINKS)`: a component that is a
symlink by the time of the open fails the open instead of being followed
out of the allowlist. The length the guest is given comes from that same
descriptor rather than from another look at the path, so the geometry
describes the file the guest reads. The default allowlist is the directory
holding the image the operator pointed at, which in the "inspect an image
someone sent me" case is a directory that whoever sent it may be able to
write.

The rule covers the chain's attachments, a VMDK descriptor read while the
chain is discovered, the sparse extent headers a descriptor names, and the
open `commit` writes a backing file through when it read the file out
of the overlay rather than from `-b`. The
rule's exception is the operator's own argument, which is opened as typed so
that a symlinked image path keeps working. A kernel or sandbox policy that
provides no `openat2` fails the open with an error saying so.

**Which code the two rules land in.** The file type a decision rests on
is read from the descriptor just opened, never from a `stat` of the path
before it: two resolutions of one name are two files if anything replaced
it in between. A path `stat` is allowed only as a pre-open refusal that
gives the operator a better sentence, which is what `fetch::scope`'s
argument gate above does. `PathOrigin` is how the second rule is carried:
it says which paths were read out of an image rather than typed, and
`backing`'s `open_input`, `open_writable` and `BackingStore::open_proved`
are the opens that honour it. A function that walks or opens such a path
takes the origin as a parameter rather than deriving it from where it
sits, so a new call site has to say which it is rather than inherit an
assumption.

### Concurrent writers

The sandbox protects the host from an image's contents. It does not
protect an image from a second writer, so every subcommand that writes
an image -- `resize`, `rebase`, `commit`, `amend`, `snapshot` (when it
changes the image), `bitmap`, `check --repair`, `copy`, `bench -w`,
`create`, `convert`'s output and `dd`'s output -- takes an advisory
write lock on it, as `qemu-img` does, and refuses to run when another
process holds a conflicting lock:

```
Error: "Failed to get \"write\" lock on 'disk.qcow2': is another process using the image?"
```

The quotes around the message, and the backslashes inside it, are how
every fatal error leaves instar: it is printed escaped so that a name
taken from an image cannot drive the terminal (see
[output-formats.md](/components/instar/output-formats/)). qemu-img's own wording has the
`"write"` in it, which is what the backslashes are escaping.

The lock is an open file description lock (`fcntl(F_OFD_SETLK)`, not
blocking, so the refusal is immediate) over the whole file. A running
QEMU holds exclusive locks on the permission bytes of its disk (and
takes read locks on them when it checks another process's), both of
which conflict with it, so `instar resize` against a running VM's disk is
refused, and a QEMU started while an instar command is writing is
refused in turn. `create` and `convert` take the lock before truncating
an output that already exists, so a refusal leaves its contents untouched (a split
output's earlier extents have their timestamps moved by the
extendability probe). A split
VMDK output is locked in full before any of its extent files is emptied,
for the same reason: a refusal on the last extent must not arrive with
the first already destroyed.

The list above is the set of subcommands that reach one of the five
places the lock is taken, rather than a list maintained beside the code:
`BackingStore::open` in write mode, `BackingStore::open_rw_file`
(behind `open_rw_existing`, and called by `commit` with the descriptor
its writability check opened),
`BackingStore::open_concatenated_rw`, `CreatedOutputFiles::open_with`
(behind `open` and `open_read_write`), and `run_resize_raw`, which
resizes a raw image through its own descriptor because it preallocates
and syncs through the same one. A subcommand that opens an image for
writing goes through one of them and is locked; one that does not, is
not.

That enumeration is checked rather than trusted:
`tools/ci/check-image-lock-sites.py`, run by pre-commit and in CI, finds
every call of the locking helpers in the vmm crate and fails unless this
section and
[security-audits.md](/components/instar/security-audits/#standing-security-properties)
both name each of them and agree on how many there are. A sixth site
cannot be added without updating both.

What the lock does not do:

* The read-only subcommands (`info`, `check` without `--repair`,
  `compare`, `map`, `measure`) take no lock, so a writer is not
  detected underneath a reader, and `qemu-img`'s `-U`/`--force-share`
  has no equivalent because there is nothing to share past.
* It is advisory. It stops QEMU, `qemu-img` and other instar runs; it
  does not stop a process that never asks.
* The lock is one write lock over the whole file, not qemu's
  per-permission byte ranges, so qemu-img's distinction between a
  writer and a reader that tolerates one is not reproduced. A
  concurrent `qemu-img info` against an output during a long conversion
  is refused, where it would be allowed beside `qemu-img convert`.
* A filesystem that cannot lock (some network and FUSE filesystems)
  gets no lock and no refusal. Refusing there would make every output
  on such a filesystem unwritable, so the command goes on, and says so
  at warning level: the image is not protected from a second writer and
  an operator relying on the refusal has no other way to find out.
* The descriptor of a split or flat VMDK is written after its extents
  and is not itself locked; the extents are, so a running VM using the
  image is still refused.

## Format auto-detection

instar detects an image's format from its contents by default. This
section explains why that is safe in instar's design, given the risks of
format probing that QEMU's own documentation describes.

### Background: The Risks of Format Auto-Detection

QEMU's documentation at 10.0.0
([`docs/about/removed-features.rst`](https://gitlab.com/qemu-project/qemu/-/blob/v10.0.0/docs/about/removed-features.rst),
"`qemu-img` backing file without format (removed in 6.1)") explains why
qemu-img now requires an explicit backing format:

> This is for safety: if QEMU probes a different format than what you
> thought, the data presented to the guest will be corrupt; similarly,
> presenting a raw image to a guest allows a potential security exploit if
> a future probe sees a non-raw image based on guest writes.

and warns that "there are already potential security risks to blindly using
`qemu-img info` to probe the format of an untrusted backing image". The
concerns below are each documented in a CVE.

#### 1. Format Confusion Attacks (CVE-2008-2004)

[CVE-2008-2004](https://nvd.nist.gov/vuln/detail/CVE-2008-2004): "The
drive_init function in QEMU 0.9.1 determines the format of a raw disk image
based on the header, which allows local guest users to read arbitrary files on
the host by modifying the header to identify a different format, which is used
when the guest is restarted." A header naming a format with backing files can
name any host file as the backing file.

#### 2. Parser Selection Based on Untrusted Input

Auto-detection means an attacker chooses which parser runs by crafting magic
bytes. If one parser has vulnerabilities, the attacker can trigger it.

#### 3. Metadata Exposure via Backing Files

Some formats (QCOW2, VMDK) support features that reference external files:
- **Backing files**: Parent images for copy-on-write
  ([CVE-2015-5163](https://nvd.nist.gov/vuln/detail/CVE-2015-5163), Glance)
- **External data files**: Separate data storage
  ([CVE-2024-32498](https://nvd.nist.gov/vuln/detail/CVE-2024-32498), Cinder,
  Glance and Nova)
- **Descriptor files**: VMDK metadata files pointing to arbitrary paths
  ([CVE-2022-47951](https://nvd.nist.gov/vuln/detail/CVE-2022-47951), Cinder,
  Glance and Nova)

Each of these is an OpenStack service that processed a user-supplied image on
a server. CVE-2024-32498's record, for example, says that "by supplying a
crafted QCOW2 image that references a specific data file path, an
authenticated user may convince systems to return a copy of that file's
contents from the server".

#### 4. The Parser Paradox

Even if you detect "this is format X", you still need to parse format X to
validate it. The parsing step is where vulnerabilities live, so detection
alone doesn't prevent exploitation.

### How instar mitigates these concerns

| Security Concern | Instar Mitigation |
|-----------------|------------------|
| Backing file path traversal | **ALLOWLIST** - The guest cannot open files; the host opens a backing file only after checking it against the backing path allowlist |
| External data file attacks | **ALLOWLIST** - As for backing files |
| VMDK descriptor exploitation | **ALLOWLIST** - As for backing files: each extent is checked before the host opens it |
| Parser memory corruption | **CONTAINED** - Exploit confined to sandbox |
| Resource exhaustion DoS | **CONTROLLED** - Guest memory bounded by the operation's limit (32 MiB default, `--max-guest-memory` to raise) |
| Format confusion | **CONTAINED** - Whichever parser is selected runs in the sandbox |

### How Backing File References Are Handled

The guest parses a header and reports the references it finds, such as
`backing_file="/etc/shadow"`. It cannot act on them: it has no system calls,
cannot reach host memory (EPT isolation), and can read only the virtio-block
devices the host gives it.

What happens next is decided on the host:

- `instar info` without `--chain` opens only the image it was given, and
  reports the reference as text. The one exception is a VMDK descriptor:
  `info` resolves its extents through the allowlist and reads each
  sparse extent's header, with or without `--chain`
  (`vmdk_flat_preflight`). `check` does the same for a descriptor,
  because a descriptor and its extent are two devices either way. Both
  are [chain discovery's one exception](/components/instar/chain-discovery/#how-it-works).
- `instar info --chain`, `check --chain`, and the operations that read
  through a chain (`convert`, `dd`, `compare`, `bench`, `rebase` and
  `commit`) follow backing files, QCOW2 external data files and VMDK
  extents. The host checks each reference against the backing path
  allowlist, which by default is the image's own directory, before it opens
  the file, and refuses a reference outside it. A file it opens reaches the
  guest as another virtio-block device. See
  [chain-discovery.md](/components/instar/chain-discovery/#path-validation).

So the defence against backing-file disclosure is the allowlist, applied on
the host, not the sandbox alone. For comparison, run on 2026-12-11,
qemu-img 10.0.13 (Debian 13) did not open the backing file of a qcow2
image for `qemu-img info`, and did open it, outside the image's
directory, for `qemu-img info --backing-chain`.

### When Auto-Detection is Safe

Based on this analysis, instar's auto-detection is safe when:

1. **Format parsing runs in the sandbox**: All header parsing, magic number
   checking, and metadata extraction happens inside the KVM guest.

2. **Results are treated as untrusted data**: The information returned (format
   type, backing file paths, etc.) comes from an untrusted source. The host
   acts on a path only after checking it against the backing path allowlist.

3. **No guest filesystem access**: The guest never opens files by path.
   The VMM opens the input and output files, and any allowlisted chain
   member, and presents them as block devices.

### What We Report vs. What We Trust

Instar's info operation will **report** information found in image headers:
- Format type (QCOW2, VMDK, RAW, etc.)
- Virtual size
- Backing file paths (if present)
- External data file paths (if present)
- Encryption status
- Compression settings

The VMM opens a referenced file only when an operation needs it, as
described under
[How Backing File References Are Handled](#how-backing-file-references-are-handled),
and only after the allowlist check. `instar info` prints a reference in the
same `backing file:` and `data file:` lines qemu-img uses, with no extra
warning, escaped for the terminal as described in
[output-formats.md](/components/instar/output-formats/).

### Explicit Formats

QEMU requires an explicit backing format when qemu-img writes a backing
reference, for the reasons quoted [above](#background-the-risks-of-format-auto-detection).
In instar, auto-detection and an explicit `-f` both select a parser that
runs inside the sandbox:

| Approach | instar |
|----------|-------|
| Auto-detect format | Parser chosen by the image's magic bytes, run in the sandbox |
| Explicit format | Parser chosen by `-f`, run in the sandbox |
| Benefit of explicit | Slightly faster (skips detection) |

Users can still specify format explicitly if they prefer. Under instar's
model an attacker who chooses the parser still reaches only the sandbox.

---

## Disclosed vulnerabilities

Image handling represents a critical attack surface in virtualization platforms.
The vulnerabilities documented here fall into several categories:

1. **Arbitrary File Access** - Exploiting image format features (backing files,
   external data files, VMDK descriptors) to read arbitrary files from servers
2. **Denial of Service** - Resource exhaustion through maliciously crafted images
3. **Privilege Escalation** - Bypassing authorization or escalating to root
4. **Code Execution** - Memory corruption leading to arbitrary code execution

---

## Cross-Platform qemu-img Vulnerabilities

These vulnerabilities affect qemu-img directly and impact all platforms using it.

### CVE-2024-4467 - qemu-img 'info' Command Vulnerability

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2024-4467](https://nvd.nist.gov/vuln/detail/CVE-2024-4467) |
| **CVSS Score** | 7.8 (High) |
| **CWE** | CWE-400: Uncontrolled Resource Consumption |
| **Affected Versions** | qemu < 7.2.12, < 8.2.5, < 9.0.1 |

**Description:** From the NVD record: "A specially crafted image file
containing a `json:{}` value describing block devices in QMP could cause the
qemu-img process on the host to consume large amounts of memory or CPU time,
leading to denial of service or read/write to an existing external file."

**Impact:**
- Denial of Service through resource exhaustion
- Unauthorized read/write to external files on the host

**Mitigation:** Update to qemu 7.2.12, 8.2.5, or 9.0.1+.

---

### CVE-2014-0144 - Block Driver Input Validation Failure

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2014-0144](https://nvd.nist.gov/vuln/detail/CVE-2014-0144) |
| **Severity** | High |
| **Affected Versions** | qemu < 2.0.0 |

**Description:** qemu block drivers for CLOOP, QCOW2 v2, and other formats are
vulnerable to memory corruptions, integer/buffer overflows due to missing input
validations.

**Impact:** Remote code execution on host with qemu process privileges.

---

### CVE-2014-0222 & CVE-2014-0223 - QCOW1 Integer Overflows

| Attribute | Value |
|-----------|-------|
| **CVE IDs** | [CVE-2014-0222](https://nvd.nist.gov/vuln/detail/CVE-2014-0222), [CVE-2014-0223](https://nvd.nist.gov/vuln/detail/CVE-2014-0223) |
| **CVSS Score** | 7.5 (High) |
| **Affected Versions** | qemu < 1.7.2 |

**Description:** Integer overflow flaws in QCOW version 1 handling allow
memory corruption and potential code execution.

---

### CVE-2008-2004 - RAW Image Format Probe Vulnerability

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2008-2004](https://nvd.nist.gov/vuln/detail/CVE-2008-2004) |
| **Severity** | Moderate |

**Description:** When image format is not explicitly specified, qemu probes the
image header to guess format. A malicious guest can write a crafted header to
trick qemu into using a different format, enabling arbitrary file access.

**Key Lesson:** Always explicitly specify image format with `--format` flag.

---

## OpenStack Vulnerabilities

### CVE-2024-32498 (OSSA-2024-001) - QCOW2 External Data File Access

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2024-32498](https://nvd.nist.gov/vuln/detail/CVE-2024-32498) |
| **CVSS Score** | 8.8 (High) |
| **Affected Services** | Cinder, Glance, Nova |
| **Published** | July 2024 |

**Affected Versions:**
- Cinder: <22.1.3, >=23.0.0 <23.1.1, ==24.0.0
- Glance: <26.0.1, ==27.0.0, >=28.0.0 <28.0.2
- Nova: <27.3.1, >=28.0.0 <28.1.1, >=29.0.0 <29.0.3

**Description:** QCOW2 images have two mechanisms to read external files:
backing files (fixed in 2015) and external data files (newly discovered).
Attackers can craft images referencing sensitive files on the target server.

**Impact:** Unauthorized read access to `/etc/passwd`, configuration files,
private keys, etc.

---

### CVE-2024-40767 (OSSA-2024-002) - Incomplete Fix Regression

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2024-40767](https://nvd.nist.gov/vuln/detail/CVE-2024-40767) |
| **Affected Services** | Nova |
| **Published** | July 2024 |

**Description:** Incomplete fix for CVE-2024-32498 and regression of
CVE-2022-47951. Raw format images that are actually QCOW2/VMDK with backing
file references can bypass protections.

**Warning:** These fixes cannot block malicious images already in Nova's cache.

---

### CVE-2022-47951 (OSSA-2023-002) - VMDK Flat Descriptor File Access

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2022-47951](https://nvd.nist.gov/vuln/detail/CVE-2022-47951) |
| **CVSS Score** | 5.7 (Medium) |
| **Affected Services** | Cinder, Glance, Nova |
| **Published** | January 2023 |

**Description:** VMDK flat images can reference backing files through
descriptor files, enabling unauthorized file access.

**Impact:** All Cinder and Nova deployments affected; Glance only if image
conversion is enabled.

---

### CVE-2024-44082 (OSSA-2024-003) - Ironic Image Processing

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2024-44082](https://nvd.nist.gov/vuln/detail/CVE-2024-44082) |
| **CVSS Score** | 4.3 (Medium) |
| **Affected Services** | Ironic, Ironic-Python-Agent |
| **Published** | September 2024 |

**Description:** Running qemu-img on untrusted images without format
pre-specification allows exploitation of unsafe format features.

**New Configuration Options:**
- `conductor_always_validates_images = True`
- `permitted_image_formats = raw,qcow2`

---

### CVE-2015-5162 (OSSA-2016-012) - Resource Exhaustion DoS

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2015-5162](https://nvd.nist.gov/vuln/detail/CVE-2015-5162) |
| **CVSS Score** | 5.5 (Medium) |
| **Affected Services** | Cinder, Glance, Nova |

**Description:** Maliciously crafted disk images cause excessive RAM and CPU
consumption. Fix ensures qemu-img runs with resource limits (2s CPU, 1GB RAM).

---

### CVE-2015-1851 - Cinder Format Guessing Exploit

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2015-1851](https://nvd.nist.gov/vuln/detail/CVE-2015-1851) |
| **Affected Services** | Cinder |

**Description:** Cinder didn't specify input format to qemu-img convert.
Attackers could create volumes with QCOW2 signatures containing base file
references, causing Cinder (running as root) to embed arbitrary file contents.

**Exploitation:**
1. Create volume and attach to VM
2. Write QCOW2 signature with base-file reference from within VM
3. Trigger upload with `cinder upload-to-image --disk-type qcow2`
4. Uploaded image contains contents of referenced files

---

## oVirt Vulnerabilities

### CVE-2018-10908 - VDSM qemu-img Resource Exhaustion

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2018-10908](https://nvd.nist.gov/vuln/detail/CVE-2018-10908) |
| **CVSS Score** | 6.3-6.5 (Medium) |
| **Affected Versions** | VDSM < 4.20.37 |

**Description:** VDSM invokes qemu-img on untrusted inputs without resource
limits. Specially crafted images cause unbounded memory/CPU consumption.

**Mitigation:** Upgrade VDSM to 4.20.37+.

---

### CVE-2019-3831 - VDSM Privilege Escalation

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2019-3831](https://nvd.nist.gov/vuln/detail/CVE-2019-3831) |
| **CVSS Score** | 6.4-9.0 (Medium-High) |
| **Affected Versions** | VDSM 4.19 - 4.30.8 |

**Description:** The `systemd_run` function exposed to vdsm user can be abused
to execute arbitrary commands as root.

---

### CVE-2019-3879 - oVirt REST API Authorization Bypass

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2019-3879](https://nvd.nist.gov/vuln/detail/CVE-2019-3879) |
| **CVSS Score** | 6.5-8.1 (Medium-High) |
| **Affected Versions** | oVirt < 4.3.2.1 |

**Description:** RemoveDiskCommand is triggered as internal command, skipping
permission validation. Users with Basic Operations role can delete disks.

---

### CVE-2015-3456 (VENOM) - qemu FDC Buffer Overflow

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2015-3456](https://nvd.nist.gov/vuln/detail/CVE-2015-3456) |
| **Severity** | Important |

**Description:** Buffer overflow in qemu's Floppy Disk Controller emulation
allows guest-to-host escape. Exploitable even without explicit floppy
configuration.

---

## Proxmox VE Vulnerabilities

### CVE-2024-21545 - API Arbitrary File Read

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2024-21545](https://nvd.nist.gov/vuln/detail/CVE-2024-21545) |
| **CVSS Score** | 8.2 (High) |
| **Affected Versions** | Proxmox VE <= 8.2.2 |

**Description:** Insufficient safeguards against malicious API response values
allow authenticated attackers with 'Sys.Audit' or 'VM.Monitor' privileges to
download arbitrary host files including `/etc/shadow` and authentication keys.

**Impact:** Session token forgery and complete system takeover.

---

### CVE-2022-35508 - SSRF and File Disclosure

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2022-35508](https://nvd.nist.gov/vuln/detail/CVE-2022-35508) |
| **CVSS Score** | 9.8 (Critical) |
| **Affected Products** | Proxmox VE, Proxmox Mail Gateway |

**Description:** SSRF vulnerability when proxying HTTP requests between
pve(pmg)proxy and pve(pmg)daemon. Unprivileged accounts can achieve SSRF and
file disclosure.

**Verification:**
```bash
pveversion -v | grep libpve-http-server-perl
```

---

### CVE-2023-43320 - Two-Factor Authentication Bypass

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2023-43320](https://nvd.nist.gov/vuln/detail/CVE-2023-43320) |
| **Severity** | High |
| **Affected Versions** | PVE 5.4-8.0, PBS 1.1-3.0, PMG 7.1-8.0 |

**Description:** Privilege escalation by bypassing 2FA component.

**Mitigation:** Upgrade to Proxmox VE 8.1+.

---

### CVE-2024-9486 - Kubernetes Image Builder Default Credentials

| Attribute | Value |
|-----------|-------|
| **CVE ID** | [CVE-2024-9486](https://nvd.nist.gov/vuln/detail/CVE-2024-9486) |
| **CVSS Score** | 9.8 (Critical) |
| **Affected Product** | Kubernetes Image Builder (Proxmox provider) |

**Description:** VM images built with Kubernetes Image Builder retain default
credentials from the build process.

**Mitigation:**
```bash
usermod -L builder
```

---

## Image Format Specific Issues

### QCOW/QCOW2 Encryption Weakness

QEMU's documentation of the qcow2 `encrypt.format=aes` option, at 10.0.0
([`docs/system/qemu-block-drivers.rst.inc`](https://gitlab.com/qemu-project/qemu/-/blob/v10.0.0/docs/system/qemu-block-drivers.rst.inc)),
says: "This encryption format is considered to be flawed by modern
cryptography standards". The problems it lists:
- "The AES-CBC cipher is used with predictable initialization vectors based
  on the sector number. This makes it vulnerable to chosen plaintext attacks
  which can reveal the existence of encrypted data."
- "The user passphrase is directly used as the encryption key."
- "In the event of the passphrase being compromised there is no way to
  change the passphrase to protect data in any qcow images."

It goes on: "The `luks` format should be used instead."

### Recurring Vulnerability Patterns

| Pattern | Examples |
|---------|----------|
| Format auto-detection abuse | CVE-2008-2004, CVE-2015-1851, CVE-2024-44082 |
| Backing file exploitation | CVE-2015-5163, CVE-2024-32498, CVE-2024-40767 |
| VMDK descriptor exploitation | CVE-2022-47951, CVE-2024-40767 |
| External data file exploitation | CVE-2024-32498 |
| Resource exhaustion | CVE-2015-5162, CVE-2018-10908, CVE-2024-4467 |

### RAW as Fallback Format

qemu-img treats any file that does not match a known format as a "raw" disk
image. In the backing-file attacks above, that is what lets an arbitrary host
file be read as image data.

When qemu-img follows a backing file reference to `/etc/shadow`:

1. It opens the file and attempts format detection
2. `/etc/shadow` has no QCOW2/VMDK/VHD magic number
3. qemu-img treats it as a "raw" disk image (the fallback)
4. The file contents are read as disk data

Requiring either a known format magic number (QCOW2, VMDK, VHD, etc.) or a
valid partition table (MBR/GPT) distinguishes a raw disk image from an
arbitrary file. oslo.utils `format_inspector` (10.3.0) checks MBR and GPT
partition tables in its `GPTInspector`. See
[quirks/detection.md](/components/instar/quirks/detection/#raw-as-fallback-format) for details.

**What instar does with that distinction.** instar's secure-mode `info` makes
the same one: a file with no recognised header and no partition table is
*named* `unknown` rather than `raw`. The name is a statement about
identification, and what each operation does with it is that operation's
decision -- `instar bench` declines such a file when it is the image named on
the command line. It is not what stops the attack above, and the raw fallback
is not the attack's only ingredient: the crafted header must also name the
file, and something must open it. In backing position
instar reads an unidentified chain member as raw, as qemu-img does, so a chain
instar reads is a chain qemu-img reads; what stops a backing reference reaching
`/etc/shadow` is that the reference never resolves, because every backing,
data-file and extent reference is checked against the backing-path allowlist
before anything on disk is opened. See
[chain-discovery.md](/components/instar/chain-discovery/#path-validation) for the allowlist.

---

## Recommendations

The advice below is each project's own, quoted from its documentation or
advisory. instar's own design is described under
[Format auto-detection](#format-auto-detection) and in
[chain-discovery.md](/components/instar/chain-discovery/).

### QEMU

QEMU 10.0.0's
[`docs/about/removed-features.rst`](https://gitlab.com/qemu-project/qemu/-/blob/v10.0.0/docs/about/removed-features.rst)
explains why qemu-img requires an explicit backing format: "if QEMU probes a
different format than what you thought, the data presented to the guest will
be corrupt; similarly, presenting a raw image to a guest allows a potential
security exploit if a future probe sees a non-raw image based on guest
writes." Its qcow2 documentation says of AES encryption that "The `luks`
format should be used instead" (see
[QCOW/QCOW2 Encryption Weakness](#qcowqcow2-encryption-weakness)).

### OpenStack

[OSSA-2024-003](https://security.openstack.org/ossa/OSSA-2024-003.html)
(CVE-2024-44082) says its patches "contain code allowing Ironic and the
Ironic-Python-Agent (IPA) to pre-screen images before passing them to
qemu-img", and that where IPA cannot be patched, "there is a new configuration
option, `[conductor]conductor_always_validates_images`". It also adds
`[conductor]permitted_image_formats`.

For CVE-2024-32498 the NVD record says "only Glance deployments with image
conversion enabled are affected."

---

## Vulnerability Timeline

```
2008: CVE-2008-2004    - Format probing vulnerability (qemu-img)

2014: CVE-2014-0143    - Multiple block driver integer overflows
      CVE-2014-0144    - Block driver input validation
      CVE-2014-0145    - Block driver logic errors
      CVE-2014-0146    - QCOW2 NULL pointer dereference
      CVE-2014-0147    - QCOW2 snapshot crash
      CVE-2014-0148    - VHDX BAT entry flaw
      CVE-2014-0222/3  - QCOW1 integer overflows

2015: CVE-2015-1851    - Cinder format guessing
      CVE-2015-3456    - VENOM (qemu FDC buffer overflow)
      CVE-2015-5162    - Resource exhaustion DoS
      CVE-2015-5163    - QCOW2 backing file disclosure

2018: CVE-2018-10908   - VDSM qemu-img resource exhaustion

2019: CVE-2019-3831    - VDSM privilege escalation
      CVE-2019-3879    - oVirt API authorization bypass

2022: CVE-2022-35507   - Proxmox CRLF injection
      CVE-2022-35508   - Proxmox SSRF
      CVE-2022-47951   - VMDK flat descriptor file access

2023: CVE-2023-43320   - Proxmox 2FA bypass

2024: CVE-2024-4467    - qemu-img info json:{} vulnerability
      CVE-2024-21545   - Proxmox API file read
      CVE-2024-32498   - QCOW2 external data file access
      CVE-2024-40767   - Incomplete fix regression
      CVE-2024-44082   - Ironic image processing
      CVE-2024-9486    - K8s Image Builder default credentials
```

---

## References

### General Resources
- [qemu Security Process](https://www.qemu.org/contribute/security-process/)
- [NVD - National Vulnerability Database](https://nvd.nist.gov/)
- [CVE Details - qemu](https://www.cvedetails.com/vulnerability-list/vendor_id-7506/Qemu.html)

### OpenStack
- [OpenStack Security Advisories](https://security.openstack.org/)
- [OSSA-2024-001](https://security.openstack.org/ossa/OSSA-2024-001.html)
- [OSSA-2024-002](https://security.openstack.org/ossa/OSSA-2024-002.html)
- [OSSA-2024-003](https://security.openstack.org/ossa/OSSA-2024-003.html)
- [OSSA-2023-002](https://security.openstack.org/ossa/OSSA-2023-002.html)

### oVirt
- [oVirt Security Page](https://www.ovirt.org/community/security.html)
- [Red Hat CVE Database](https://access.redhat.com/security/security-updates/cve)
- [CVE Details - oVirt](https://www.cvedetails.com/vulnerability-list/vendor_id-12202/Ovirt.html)

### Proxmox
- [Proxmox Security Advisories](https://forum.proxmox.com/forums/security-advisories.26/)
- [Proxmox Security Reporting](https://pve.proxmox.com/wiki/Security_Reporting)
- [CVE Details - Proxmox](https://www.cvedetails.com/vulnerability-list/vendor_id-13186/Proxmox.html)

---

*Document compiled: January 2026*
