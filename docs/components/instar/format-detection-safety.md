# Format Auto-Detection Safety in Instar

This document explains why instar considers format auto-detection to be safe,
despite the risks of format probing that QEMU's own documentation describes.
Understanding this requires examining both the original security concerns and
how instar's architecture mitigates them.

## Background: The Risks of Format Auto-Detection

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

### 1. Format Confusion Attacks (CVE-2008-2004)

[CVE-2008-2004](https://nvd.nist.gov/vuln/detail/CVE-2008-2004): "The
drive_init function in QEMU 0.9.1 determines the format of a raw disk image
based on the header, which allows local guest users to read arbitrary files on
the host by modifying the header to identify a different format, which is used
when the guest is restarted." A header naming a format with backing files can
name any host file as the backing file.

### 2. Parser Selection Based on Untrusted Input

Auto-detection means an attacker chooses which parser runs by crafting magic
bytes. If one parser has vulnerabilities, the attacker can trigger it.

### 3. Metadata Exposure via Backing Files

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

### 4. The Parser Paradox

Even if you detect "this is format X", you still need to parse format X to
validate it. The parsing step is where vulnerabilities live, so detection
alone doesn't prevent exploitation.

## How Instar Mitigates These Concerns

Instar's architecture addresses each of these concerns through **KVM sandbox
isolation**:

### KVM Sandbox Model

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

### Mitigation Analysis

| Security Concern | Instar Mitigation |
|-----------------|------------------|
| Backing file path traversal | **ALLOWLIST** - The guest cannot open files; the host opens a backing file only after checking it against the backing path allowlist |
| External data file attacks | **ALLOWLIST** - As for backing files |
| VMDK descriptor exploitation | **ALLOWLIST** - As for backing files: each extent is checked before the host opens it |
| Parser memory corruption | **CONTAINED** - Exploit confined to sandbox |
| Resource exhaustion DoS | **CONTROLLED** - Fixed 32MB guest memory |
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

### Parser Vulnerability Containment

If a malicious image exploits a parser bug in the guest:

1. **Memory corruption stays in guest**: The guest has its own address space
   (32MB), completely isolated from the host via EPT (Extended Page Tables)

2. **No escape paths**: The guest can only:
   - Read/write to virtio-block devices (which are files the VMM already opened)
   - Write to a serial port (for status messages)
   - Execute HLT to shut down

3. **No syscalls**: The guest runs in `no_std` Rust with no operating system.
   There is literally no mechanism to request host services.

4. **Worst case**: The guest crashes, hangs, or produces garbage output. The
   host terminates it via timeout and reports an error.

## When Auto-Detection is Safe

Based on this analysis, instar's auto-detection is safe when:

1. **Format parsing runs in the sandbox**: All header parsing, magic number
   checking, and metadata extraction happens inside the KVM guest.

2. **Results are treated as untrusted data**: The information returned (format
   type, backing file paths, etc.) comes from an untrusted source. The host
   acts on a path only after checking it against the backing path allowlist.

3. **No guest filesystem access**: The guest never opens files by path.
   The VMM opens the input and output files, and any allowlisted chain
   member, and presents them as block devices.

## What We Report vs. What We Trust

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

## Explicit Formats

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

## Conclusion

Instar's KVM sandbox architecture fundamentally changes the security model for
image processing. By isolating all format parsing and operations inside a
hardware-enforced virtual machine:

1. **Backing files are followed only within the allowlist**: We report what
   the image claims its backing file is, and open it only if the reference
   passes the backing path allowlist.

2. **Parser vulnerabilities are contained**: Even a complete compromise of the
   guest cannot affect the host system.

3. **Auto-detection becomes safe**: The attacker can choose which parser runs,
   but all parsers run in the sandbox.

This is why instar enables format auto-detection by default, while providing
clear documentation of what information came from untrusted sources.

---

## Related Documents

- [security.md](/components/instar/security/) - Comprehensive CVE analysis
- [ARCHITECTURE.md](https://github.com/shakenfist/instar/blob/develop/ARCHITECTURE.md#security-model) - Overall security architecture
- [qcow2/qcow2-format.md](/components/instar/qcow2/qcow2-format/) - QCOW2 format details
- [vmdk/vmdk-format.md](/components/instar/vmdk/vmdk-format/) - VMDK format details

---

*Document created: January 2026*
