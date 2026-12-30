# instar documentation

A safe, sandboxed disk image format converter.

Instar is a replacement for `qemu-img` that moves image parsing into a
minimal KVM guest. Image format conversions are performed within a KVM
execution context, providing strong isolation from the host system.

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

This documentation describes the `develop` branch. A tagged release's own
`docs/` directory, reached from the README in that tag, describes that
release.

The pages below are arranged by who reads them: people running instar,
people deploying or securing it, and people working on its code.

## Using instar

| Document | Description |
|----------|-------------|
| [Installation](/components/instar/installation/) | Pre-built packages, system requirements, building from source |
| [Configuration](/components/instar/configuration/) | Command-line flags, the configuration file, quirk control, and `instar config` |
| [Remote input](/components/instar/remote-input/) | Which operations accept an `http://` or `https://` input, what is refused and why, and the two environment variables |

Each subcommand has a guide:

| Subcommand | Description |
|------------|-------------|
| [`info`](/components/instar/info/) | Image format information and version-profile output |
| [`info --chain`](/components/instar/chain-discovery/) | Backing chain discovery, with each path checked against an allowlist |
| [`check`](/components/instar/check/) | Structural validation and qcow2 repair |
| [`compare`](/components/instar/compare/) | Content comparison across formats |
| [`convert`](/components/instar/convert/) | Format conversion, compression, encryption |
| [`dd`](/components/instar/dd/) | Windowed block copy (qemu-img dd compatible) |
| [`measure`](/components/instar/measure/) | Predict file size for a target format |
| [`create`](/components/instar/create/) | Create a new empty disk image |
| [`resize`](/components/instar/resize/) | Change a disk image's virtual size |
| [`rebase`](/components/instar/rebase/) | Change an overlay's backing-file reference |
| [`commit`](/components/instar/commit/) | Merge an overlay's data into its backing |
| [`map`](/components/instar/map/) | Emit the allocation map of a disk image |
| [`snapshot`](/components/instar/snapshot/) | Manage internal qcow2 snapshots |
| [`amend`](/components/instar/amend/) | Change qcow2 image options (compat version, lazy_refcounts) |
| [`bitmap`](/components/instar/bitmap/) | Manage qcow2 persistent dirty bitmaps |
| [`bench`](/components/instar/bench/) | Benchmark the sandboxed I/O path |
| `copy` | Copies an image's bytes through the sandbox without parsing a format; `instar copy --help` is its reference |
| [`config`](/components/instar/configuration/) | Shows where each setting came from, and validates the configuration file |

How instar's output relates to qemu-img's:

| Document | Description |
|----------|-------------|
| [Output formats and qemu-img versions](/components/instar/output-formats/) | qemu-img output formats (human, JSON) and version profiles |
| [Differences from qemu-img](/components/instar/quirks/) | Safe and unsafe quirks, the flags that control them, and an index of every documented divergence |
| [Format coverage](/components/instar/format-coverage/) | Comparison with oslo.utils format_inspector, and the operation by format matrix against qemu-img's format drivers |

## Running instar safely

| Document | Description |
|----------|-------------|
| [Security model](/components/instar/security/) | The threat model, format auto-detection, the host/fetcher process partition, and the catalogue of image-handling CVEs |
| [Backing chains and the allowlist](/components/instar/chain-discovery/) | How backing files, external data files and VMDK extents are found and checked before anything is opened |
| [Security audits](/components/instar/security-audits/) | Audit results, unsafe code review, and standing security properties |
| [How platforms use qemu-img](/components/instar/platform-usage/) | How oVirt, Proxmox and OpenStack call qemu-img |
| [Technology primer](/components/instar/technology-primer/) | Background, from processes and containers to how instar's sandbox works |

## Working on instar

| Document | Description |
|----------|-------------|
| [Reading guide](/components/instar/reading-guide/) | Where to start reading the source, and the conventions that hold everywhere |
| [Development](/components/instar/development/) | Building, code conventions and checks, CI, and releases |
| [Testing](/components/instar/testing/) | The integration suite, test images, qemu-img baselines, and fuzzing |
| [Guest and VMM architecture](/components/instar/guest-architecture/) | The host-side VMM, the bare-metal guest, the call table and the guest memory map |
| [Chain config protocol](/components/instar/chain-config/) | Chain config structure layout and VMM-to-guest data flow |
| [Per-format implementation notes](/components/instar/format-internals/) | What each format parser supports, and the deliberate limits |

The commentary is a Lions-style annotated walkthrough of the codebase:

| Document | Description |
|----------|-------------|
| [Commentary index](/components/instar/commentary/index/) | What the commentary is and how to use it |
| [Reading order](/components/instar/commentary/reading-order/) | Which files to read, in what sequence, and what to look for |
| [Architectural decisions](/components/instar/commentary/architectural-decisions/) | The *why* behind every major design choice, including the choice of Rust |
| [How the design was reached](/components/instar/commentary/prototypes/) | The prototypes instar grew out of, what each settled, and where to find them |

### Crates

#### rust-vmm crates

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

#### Shared crates

Reusable Rust crates for the `instar` project.

| Document | Description |
|----------|-------------|
| [guest-protocol](/components/instar/crates/guest-protocol/) | Protocol Buffers messaging for guest-VMM communication |
| [fetch-protocol](/components/instar/crates/fetch-protocol/) | SOCK_SEQPACKET protocol between the host and an untrusted fetcher: fixed headers, a closed status vocabulary, and descriptor passing for a source reached over HTTP |

#### Format parsing crates (`src/crates/`)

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

## Format references

Notes on each disk image format, derived from qemu's source and
documentation.

| Document | Description |
|----------|-------------|
| [qcow2: format specification](/components/instar/qcow2/qcow2-format/) | Header structure, feature flags, constants, and implementation notes |
| [qcow2: L1 and L2 tables](/components/instar/qcow2/qcow2-l1l2-tables/) | Address translation, cluster types, extended L2 |
| [qcow2: reference counting](/components/instar/qcow2/qcow2-refcount/) | Refcount tables, variable widths, COW semantics |
| [qcow2: snapshots](/components/instar/qcow2/qcow2-snapshots/) | Snapshot table format, operations, VM state |
| [qcow2: compression](/components/instar/qcow2/qcow2-compression/) | ZLIB/ZSTD implementation, compressed entries |
| [qcow2: encryption](/components/instar/qcow2/qcow2-encryption/) | LUKS header, key slots, IV generation |
| [qcow2: write planner and executor](/components/instar/qcow2/qcow2-write-planner/) | Shared in-place write infrastructure: step-program ABI, envelope, allocate-on-write, copy-on-write, refcount growth, crash ordering |
| [raw](/components/instar/raw/raw-format/) | Structure, sparse files, tools, performance |
| [VMDK: format specification](/components/instar/vmdk/vmdk-format/) | Header structures, magic numbers, disk types |
| [VMDK: extents](/components/instar/vmdk/vmdk-extents/) | Descriptor format, flat vs sparse, multi-extent |
| [VMDK: grain tables](/components/instar/vmdk/vmdk-grain-tables/) | Address translation, GD/GT structure, COW |
| [VMDK: compression](/components/instar/vmdk/vmdk-compression/) | DEFLATE compression, streamOptimized format |

## Test image notes

[Image notes](/components/instar/image_notes/README/) records test images and the quirks
they exposed.
