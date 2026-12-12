# Instar Documentation

A safe, sandboxed disk image format converter.

## Overview

Instar is a replacement for `qemu-img` that moves image parsing into a
minimal KVM guest. Image format conversions are performed within a KVM
execution context, providing strong isolation from the host system. You can read the
[announcement email I sent to the OpenStack mailing lists](/components/instar/openstack-announcement-email/)
if you're interested in my line of reasoning at the time.

The primary goal of `instar` is to be a safe drop in replacement for qemu-img.
It has 17 subcommands. Fifteen mirror qemu-img's: `info`, `check`, `compare`,
`convert`, `dd`, `measure`, `create`, `resize`, `rebase`, `commit`, `amend`,
`bitmap`, `bench`, `map` and `snapshot`. `copy` and `config` are instar's own.
We therefore have a test suite of images that we run against both tools,
and any difference in output that is not a documented quirk is considered a
bug to be fixed -- if you observe such a difference please report it as a
GitHub issue at
https://github.com/shakenfist/instar. Obviously, providing an image which
demonstrates your concern, even if that image would otherwise be considered
malicious, is extremely helpful in fixing the bug and ensuring that we don't
regress later.

Some `qemu-img` behaviour instar reproduces only by default, such as rounding
sizes to block boundaries, and some it deliberately does not reproduce, such
as treating any unrecognised file as raw. These are documented on
[our quirks page](/components/instar/quirks/), and you can suppress the formatting
equivalence with the `--ignore-quirks` flag to `instar`.

Confused about how `instar` does these things? Perhaps read the
[technology primer](/components/instar/technology-primer/).

---

# Main Implementation Documentation

## Getting Started

| Document | Description |
|----------|-------------|
| [Installation](/components/instar/installation/) | Pre-built packages, system requirements, building from source |
| [Development](/components/instar/development/) | Building, Makefile targets, tests, fuzzing, releases, GitHub automation |

## Per-Command Guides and Instar-Specific Features

The user guide for each qemu-img-compatible subcommand, plus instar's
configuration (which documents `instar config` too) and its backing
chain discovery. `instar copy`, which copies an image's bytes through
the sandbox without parsing a format, has no guide of its own;
`instar copy --help` is its reference.

| Document | Description |
|----------|-------------|
| [Configuration Guide](/components/instar/configuration/) | Command-line flags, config files, quirk control |
| [Chain Discovery](/components/instar/chain-discovery/) | `instar info --chain` - backing chain discovery, with each path checked against an allowlist |
| [Chain Config Protocol](/components/instar/chain-config/) | Chain config structure layout and VMM-to-guest data flow |
| [Info](/components/instar/info/) | `instar info` - image format information and version-profile output |
| [Remote Input](/components/instar/remote-input/) | Which operations accept an `http://` or `https://` input, what is refused and why, and the two environment variables |
| [Check](/components/instar/check/) | `instar check` - structural validation and qcow2 repair |
| [Compare](/components/instar/compare/) | `instar compare` - content comparison across formats |
| [Convert](/components/instar/convert/) | `instar convert` - format conversion, compression, encryption |
| [Measure](/components/instar/measure/) | `instar measure` - predict file size for a target format |
| [Create](/components/instar/create/) | `instar create` - create a new empty disk image |
| [Resize](/components/instar/resize/) | `instar resize` - change a disk image's virtual size |
| [Rebase](/components/instar/rebase/) | `instar rebase` - change an overlay's backing-file reference |
| [Commit](/components/instar/commit/) | `instar commit` - merge an overlay's data into its backing |
| [Map](/components/instar/map/) | `instar map` - emit the allocation map of a disk image |
| [Snapshot](/components/instar/snapshot/) | `instar snapshot` - manage internal qcow2 snapshots |
| [Amend](/components/instar/amend/) | `instar amend` - change qcow2 image options (compat version, lazy_refcounts) |
| [Dd](/components/instar/dd/) | `instar dd` — windowed block copy (qemu-img dd compatible) |
| [Bitmap](/components/instar/bitmap/) | `instar bitmap` - manage qcow2 persistent dirty bitmaps |
| [Bench](/components/instar/bench/) | `instar bench` - benchmark the sandboxed I/O path |

## Compatibility

| Document | Description |
|----------|-------------|
| [Output Formats](/components/instar/output-formats/) | qemu-img output formats (human, JSON) and version profiles |
| [qemu-img Quirks](/components/instar/quirks/) | Known differences between `instar` and qemu-img output |
| [Image Notes](/components/instar/image_notes/README/) | Test images and the quirks they exposed |

## Testing and Coverage

| Document | Description |
|----------|-------------|
| [Integration Testing](/components/instar/testing/) | Test suite comparing instar output against qemu-img |
| [Differential Fuzzing](/components/instar/testing/#differential-fuzzing) | Randomised instar vs qemu-img comparison |
| [Per-format Implementation Notes](/components/instar/format-internals/) | What each format parser supports, and the deliberate limits |
| [Format Coverage](/components/instar/format-coverage/) | Comparison with oslo.utils format_inspector, plus the qemu-img parity axis: a consolidated op × format matrix tracking coverage against qemu-img's real format-driver roster |

## Understanding the Codebase

| Document | Description |
|----------|-------------|
| [Guest and VMM Architecture](/components/instar/guest-architecture/) | The host-side VMM, the bare-metal guest, the call table and the guest memory map |
| [Commentary Index](/components/instar/commentary/index/) | Lions-style annotated walkthrough of the codebase |
| [Reading Order](/components/instar/commentary/reading-order/) | Which files to read, in what sequence, and what to look for |
| [Architectural Decisions](/components/instar/commentary/architectural-decisions/) | The *why* behind every major design choice |

## Design Decisions

| Document | Description |
|----------|-------------|
| [Why Rust](/components/instar/rust-rationale/) | Memory safety, bare-metal support, rust-vmm ecosystem |
| [Format Detection Safety](/components/instar/format-detection-safety/) | Why auto-detection is safe in instar's KVM sandbox |

## Platform Analysis

Analysis of how major virtualization platforms use qemu-img and handle disk images.

| Document | Description |
|----------|-------------|
| [Usage Analysis](/components/instar/usage/) | How oVirt, Proxmox, and OpenStack use qemu-img |
| [Security Vulnerabilities](/components/instar/security/) | CVE analysis for image handling across platforms |
| [Security Audits](/components/instar/security-audits/) | Audit results, unsafe code review, and standing security properties |

---

# Disk Image Format Specifications

## QCOW2 Format

Comprehensive documentation for the qemu Copy-On-Write version 2 format,
derived from qemu source code analysis.

| Document | Description |
|----------|-------------|
| [Format Specification](/components/instar/qcow2/qcow2-format/) | Header structure, feature flags, constants |
| [L1/L2 Tables](/components/instar/qcow2/qcow2-l1l2-tables/) | Address translation, cluster types, extended L2 |
| [Reference Counting](/components/instar/qcow2/qcow2-refcount/) | Refcount tables, variable widths, COW semantics |
| [Snapshots](/components/instar/qcow2/qcow2-snapshots/) | Snapshot table format, operations, VM state |
| [Write Planner and Executor](/components/instar/qcow2/qcow2-write-planner/) | Shared in-place write infrastructure: step-program ABI, envelope, allocate-on-write, copy-on-write, refcount growth, crash ordering |
| [Compression](/components/instar/qcow2/qcow2-compression/) | ZLIB/ZSTD implementation, compressed entries |
| [Encryption](/components/instar/qcow2/qcow2-encryption/) | LUKS header, key slots, IV generation |
| [Implementation Notes](/components/instar/qcow2/qcow2-implementation-notes/) | Common pitfalls, validation, external refs |

## Raw Format

Documentation for raw disk images - the simplest format with no metadata.

| Document | Description |
|----------|-------------|
| [Format Specification](/components/instar/raw/raw-format/) | Structure, sparse files, tools, performance |

## VMDK Format

Documentation for VMware Virtual Machine Disk format.

| Document | Description |
|----------|-------------|
| [Format Specification](/components/instar/vmdk/vmdk-format/) | Header structures, magic numbers, disk types |
| [Extent Types](/components/instar/vmdk/vmdk-extents/) | Descriptor format, flat vs sparse, multi-extent |
| [Grain Tables](/components/instar/vmdk/vmdk-grain-tables/) | Address translation, GD/GT structure, COW |
| [Compression](/components/instar/vmdk/vmdk-compression/) | DEFLATE compression, streamOptimized format |

---

# Prototype and Research Documentation

The content below documents the prototyping and research phase of instar
development. These documents are retained for historical context and may
be useful for understanding design decisions, but the main implementation
has evolved beyond these prototypes.

## Prototypes

Experimental implementations exploring secure isolated execution.

| Prototype | Description |
|-----------|-------------|
| [KVM Hello World](/components/instar/prototypes/kvm-hello-world/) | Minimal bare-metal KVM guest proof-of-concept |
| [KVM Hello World 2](/components/instar/prototypes/kvm-hello-world2/) | Using vm-memory crate for safer memory management |
| [Virtio-Block](/components/instar/prototypes/virtio-block/) | Virtio-block device emulation with file copy |
| [Virtio-Block2](/components/instar/prototypes/virtio-block2/) | Virtio-block with protobuf messaging |
| [Virtio-Block3](/components/instar/prototypes/virtio-block3/) | Virtio-block with configurable sector sizes |
| [Virtio-Block4](/components/instar/prototypes/virtio-block4/) | Virtio-block with performance statistics |
| [Virtio-Block5](/components/instar/prototypes/virtio-block5/) | Virtio-block with ioeventfd/irqfd optimizations |
| [Virtio-Block6](https://github.com/shakenfist/instar/blob/develop/prototypes/virtio-block6/README.md) | Sparse/dynamic output file support |
| [Pluggable](https://github.com/shakenfist/instar/blob/develop/prototypes/pluggable/README.md) | Modular operation architecture with shared infrastructure |
| [Pluggable2](https://github.com/shakenfist/instar/blob/develop/prototypes/pluggable2/README.md) | Separate binary loading for operations (minimal attack surface) |
| [Info](https://github.com/shakenfist/instar/blob/develop/prototypes/info/README.md) | Image format detection (`qemu-img info` equivalent) |

## KVM Virtualization Research

Documentation for building custom VMMs using the Linux KVM API.

| Document | Description |
|----------|-------------|
| [KVM API Guide](/components/instar/prototypes/kvm/) | KVM ioctls, memory setup, x86-64 long mode, VM exits |
| [Performance Counters](/components/instar/prototypes/performance-counters/) | KVM statistics, perf events, resource limiting |

## Guest Data Transfer Research

Methods for transferring data into and out of bare-metal KVM guests.

| Document | Description |
|----------|-------------|
| [Comparison](/components/instar/prototypes/data-transfer-comparison/) | Trade-offs, rust-vmm crates, and recommendations |
| [Direct Memory](/components/instar/prototypes/data-transfer-direct-memory/) | Shared memory regions, coalesced I/O, completion signaling |
| [Virtio-vsock](/components/instar/prototypes/data-transfer-virtio-vsock/) | Socket-based communication with CID addressing |
| [Virtio-block](/components/instar/prototypes/data-transfer-virtio-block/) | Block device interface for sector-based transfers |
| [Other Mechanisms](/components/instar/prototypes/data-transfer-other/) | Custom MMIO device, Port I/O, ioeventfd, virtio-fs, VFIO, hypercalls |

## Development Tools

| Document | Description |
|----------|-------------|
| [Building with Docker](/components/instar/prototypes/building-with-docker/) | Build prototypes using Docker CLI without VSCode |

## Rust Crate Ecosystem

The [rust-vmm](https://github.com/rust-vmm/community) project provides
virtualization components used by Firecracker, crosvm, and Cloud Hypervisor.
The VMM (`src/vmm/Cargo.toml`) uses the crates below. The guest core uses
none of them.

| Crate | Side | Purpose |
|-------|------|---------|
| [kvm-ioctls](https://crates.io/crates/kvm-ioctls) | VMM | Safe KVM API wrappers |
| [kvm-bindings](https://crates.io/crates/kvm-bindings) | VMM | KVM structure definitions |
| [vm-memory](https://crates.io/crates/vm-memory) | VMM | Guest memory abstraction |
| [virtio-queue](https://crates.io/crates/virtio-queue) | VMM | Virtqueue implementation |
| [virtio-bindings](https://crates.io/crates/virtio-bindings) | VMM | Virtio structure definitions |
| [vmm-sys-util](https://crates.io/crates/vmm-sys-util) | VMM | System utilities (eventfd and the like) |

## Shared Crates

Reusable Rust crates for the `instar` project.

| Document | Description |
|----------|-------------|
| [guest-protocol](/components/instar/crates/guest-protocol/) | Protocol Buffers messaging for guest-VMM communication |
| [fetch-protocol](/components/instar/crates/fetch-protocol/) | SOCK_SEQPACKET protocol between the host and an untrusted fetcher: fixed headers, a closed status vocabulary, and descriptor passing for a source reached over HTTP |

### Format Parsing Crates (`src/crates/`)

These `no_std` crates provide canonical format parsing implementations
shared across all guest operations, eliminating code duplication. The
"Used by" column names the operations that depend on the crate, directly
or through one of `qcow2`'s `*-input` features; `dd` shares `convert`'s
guest binary. `src/crates/` also holds the planner crates (`amend`, `bench`,
`bitmap`, `check`, `commit`, `create`, `dd`, `measure`, `rebase`, `resize`,
`snapshot`, `qcow2-write` and its executor `qcow2-write-exec`) and
`fetch-protocol`.

| Crate | Description | Used by |
|-------|-------------|---------|
| `qcow2` | QCOW2 header parsing, L1/L2 cluster lookup, decompression (feature-gated), refcount reading, backing file extraction | amend, bench, bitmap, check, commit, compare, convert, create, info, map, measure, rebase, resize, snapshot |
| `raw` | MBR/GPT partition table detection | create, info, map, measure, resize |
| `vmdk` | VMDK4 binary header parsing, descriptor I/O and text parsing, grain directory/table reading, streamOptimized footer/marker handling, write helpers | bench, check, commit, compare, convert, create, info, map, measure, rebase, resize |
| `vhd` | VHD/VPC footer and dynamic header parsing, BAT reading with sector-cached lookups, block-level data access, write helpers (footer, dynamic header, geometry) | bench, check, compare, convert, create, info, map, measure, rebase, resize |
| `vhdx` | VHDX header/region table/metadata parsing with CRC-32C validation, GUID-based metadata lookup, 64-bit BAT reading with interleaved SB entries, output builders (file identifier, headers, region table, metadata, BAT) | bench, check, compare, convert, create, info, map, measure, rebase, resize |
| `luks` | LUKS v1/v2 header parsing and key derivation | compare, convert, info |
| `qcow1` | QCOW1 (qemu `qcow` v1) parsing | bench, compare, convert, info, rebase |
| `vdi` | VDI (VirtualBox) parsing | bench, compare, convert, rebase |
| `parallels` | Parallels parsing | bench, compare, convert, rebase |
| `dmg` | DMG (Apple UDIF) parsing | bench, compare, convert, rebase |
