# VMDK Extent Types and Descriptor Format

VMDK images can consist of multiple extent files, each with different
characteristics. The descriptor file ties them together.

## Extent Types

### Descriptor Line Types

| Type | Description | Metadata |
|------|-------------|----------|
| FLAT | Raw/unallocated extent | No grain tables |
| SPARSE | Sparse with grain tables | L1/L2 tables |
| VMFS | VMFS flat extent | No grain tables |
| VMFSSPARSE | VMFS sparse (COWD) | L1/L2 tables |
| SESPARSE | ESXi SE Sparse | Extended L1/L2 |

### Flat vs Sparse

**Flat Extents:**
- All sectors pre-allocated
- No L1/L2 grain tables
- Direct linear mapping: `offset = flat_start_offset + sector * 512`
- Faster access (no table lookups)
- Larger file size

**Sparse Extents:**
- Only allocated grains stored
- Two-level grain table indirection
- Supports copy-on-write
- Smaller file size
- Can have backing files

## Descriptor File Format

The descriptor is a text file containing metadata and extent references.

### Structure

```
# Disk DescriptorFile
version=1
CID=<hex_value>
parentCID=<hex_value>
createType="<type>"
[parentFileNameHint="<path>"]

# Extent description
<access> <sectors> <type> "<filename>" [<offset>]
...

# The Disk Data Base
#DDB

ddb.virtualHWVersion = "<version>"
ddb.geometry.cylinders = "<value>"
ddb.geometry.heads = "<value>"
ddb.geometry.sectors = "<value>"
ddb.adapterType = "<type>"
ddb.toolsVersion = "<version>"
```

### Key Fields

| Field | Description |
|-------|-------------|
| version | Descriptor version (1, 2, or 3) |
| CID | 32-bit content ID (hex), updated on modification |
| parentCID | Parent CID (0xffffffff = no parent) |
| createType | Disk type (monolithicSparse, etc.) |
| parentFileNameHint | Path to parent image (snapshots) |

### DDB Fields

| Field | Description |
|-------|-------------|
| virtualHWVersion | Hardware version (4, 6, 7, etc.) |
| geometry.cylinders | Virtual disk cylinders |
| geometry.heads | Heads (16 for IDE, 255 for SCSI) |
| geometry.sectors | Sectors per track (usually 63) |
| adapterType | ide, lsilogic, buslogic, pvscsi |
| toolsVersion | VMware Tools version |

## Extent Line Syntax

```
<access> <sectors> <type> "<filename>" [<offset>]
```

### Access Modes

| Mode | Description |
|------|-------------|
| RW | Read-Write (required by qemu) |
| RDONLY | Read-only |
| NOACCESS | No access |

**Note:** qemu only supports RW access mode.

### Examples

```
# Flat extent starting at sector 0
RW 4194304 FLAT "disk-flat.vmdk" 0

# Sparse extent
RW 4194304 SPARSE "disk-s001.vmdk"

# Multiple split extents
RW 4194304 SPARSE "disk-s001.vmdk"
RW 4194304 SPARSE "disk-s002.vmdk"
RW 2097152 SPARSE "disk-s003.vmdk"
```

## Multi-Extent Organization

Extents are stored in an array ordered by virtual address:

```c
typedef struct VmdkExtent {
    BdrvChild *file;           // File reference
    bool flat;                 // Flat or sparse?
    bool compressed;           // Compression enabled?
    int64_t sectors;           // Sectors in this extent
    int64_t end_sector;        // Cumulative end sector
    int64_t flat_start_offset; // Offset for flat extents
    // ... grain table metadata for sparse
} VmdkExtent;
```

### Sector Mapping

To find the extent containing a sector:

```c
for (int i = 0; i < num_extents; i++) {
    if (sector_num < extents[i].end_sector) {
        // Found extent
        offset_in_extent = sector_num -
            (extents[i].end_sector - extents[i].sectors);
        return &extents[i];
    }
}
```

### Split Image Layout

For `twoGbMaxExtentSparse` with a 6GB disk:

```
disk.vmdk          (descriptor)
disk-s001.vmdk     sectors 0-4194303      (2GB)
disk-s002.vmdk     sectors 4194304-8388607 (2GB)
disk-s003.vmdk     sectors 8388608-12582911 (2GB)
```

Every extent holds 4194304 sectors (2 GiB) except the last, which
holds the remainder. A virtual size that is an exact multiple of 2 GiB
produces a whole number of full extents and no zero-length trailing
extent, so a 2 GiB disk is one extent and not two.

#### Extent file names

qemu derives each extent's name from the output path alone, never from
any string in an input descriptor. It takes the basename after the last
`/`, splits it at its last `.`, and writes
`<prefix>-s<NNN><postfix>` for a sparse split image or
`<prefix>-f<NNN><postfix>` for a flat one, in the output's own
directory. The descriptor records the bare name, not a path. A name
with no dot gets the suffix appended, and a leading dot is the split
point, so `.hid` splits into an empty prefix and the postfix `.hid`
and yields `-s001.hid`.

`<NNN>` is the one-based extent number zero-padded to **at least**
three digits. Three is a floor and not a cap: at a thousand extents
qemu writes `RW 4194304 SPARSE "image-s1000.vmdk"` verbatim, and there
is no ceiling on the count — probed at 1 PiB, qemu-img was still
writing extents when a timeout stopped it at 70168 of 524288.

#### Extent paths for `instar create`

`instar create -o subformat=twoGbMaxExtentFlat` derives the extent paths
by the rule above: `<stem>-f001<ext>` through `-f064<ext>`, from the
output path, in the output's own directory, and
`-o subformat=twoGbMaxExtentSparse` does the same with `-s001` through
`-s064`. Both refuse, before opening any
file, a size needing more than 64 extents (128 GiB; the limit is instar's
own, as the guest's extent table is a fixed 64-entry array), a zero size,
and a derived extent path that already exists. qemu-img truncates a
pre-existing extent instead; see
[create.md](/components/instar/create/#twogbmaxextentflat) and
[create.md](/components/instar/create/#twogbmaxextentsparse).

#### Geometry the descriptor records

The CHS triple in the `ddb.geometry.*` lines is a pure function of the
virtual size:

| Field | Value |
|-------|-------|
| `heads` | always 16 |
| `sectors` | always 63 |
| `cylinders` | `total_sectors / (16 * 63)`, truncated |

`cylinders` is **not** clamped to the 65535 a 16-bit CHS geometry
allows. A 33 GiB split image records 68656, and the corresponding
fixture in the test corpus is qemu-written proof of it.

Each extent of a split *sparse* image reserves 20 sectors for a
descriptor of its own, at sector 1, and qemu leaves all of them zero.
instar's own split sparse writer leaves them zero too. The standalone
descriptor file is the only descriptor text a split image contains.

## Extent Permissions

Extents have different child roles:

**Flat extents:**
```c
BDRV_CHILD_DATA  // Data only, no metadata
```

**Sparse extents:**
```c
BDRV_CHILD_DATA | BDRV_CHILD_METADATA  // Both data and metadata
```

## SESparse Extents

ESXi SE Sparse is an advanced format with:
- 64-bit L1/L2 entries
- Fixed 4KB grain size (8 sectors)
- Fixed 64 entries per grain table
- State bits in L2 entries

### SESparse Header

```c
typedef struct VMDKSESparseConstHeader {
    uint64_t magic;              // 0x00000000cafebabe
    uint64_t version;            // 0x0000000200000001
    uint64_t capacity;           // Virtual size in sectors
    uint64_t grain_size;         // Must be 8
    uint64_t grain_table_size;   // Must be 64
    uint64_t flags;              // Must be 0
    // ... offsets for various structures
    uint64_t grain_dir_offset;
    uint64_t grain_tables_offset;
    uint64_t grains_offset;
} qemu_PACKED;
```

### SESparse L2 Entry States

| State | Bits [63:60] | Meaning |
|-------|--------------|---------|
| Unallocated | 0x0 | Not allocated |
| Unmapped | 0x1 | SCSI unmapped |
| Zero | 0x2 | Reads as zeros |
| Allocated | 0x3 | Data present |

## Version Support

### Descriptor Versions

| Version | Features |
|---------|----------|
| 1 | Basic descriptor |
| 2 | Extended features |
| 3 | Change block tracking |

### Header Versions (VMDK4)

| Version | Features |
|---------|----------|
| 1 | 32-bit grain references |
| 2 | Similar to v1 |
| 3 | 64-bit references, RGD, CBT |

**Note:** Version 3 must be opened read-only in qemu.

## Creating VMDK Images

```bash
# Create sparse VMDK
qemu-img create -f vmdk disk.vmdk 20G

# Create specific subformat
qemu-img create -f vmdk -o subformat=monolithicFlat disk.vmdk 20G
qemu-img create -f vmdk -o subformat=twoGbMaxExtentSparse disk.vmdk 20G
qemu-img create -f vmdk -o subformat=streamOptimized disk.vmdk 20G
```

## instar support

instar recognises these VMDK input variants:

- **monolithicSparse / streamOptimized** (single-file,
  binary KDMV header at offset 0): parsed entirely in the
  guest via the grain directory / grain table two-level
  lookup in `crates/vmdk`.
- **monolithicFlat, twoGbMaxExtentFlat and twoGbMaxExtentSparse**
  (text descriptor plus one or more extent files, flat or sparse):
  the descriptor has no binary magic and starts with
  `# Disk DescriptorFile`. The VMM detects the prefix on the host
  and resolves it with `resolve_vmdk_flat_descriptor` in
  `src/vmm/src/chain.rs`: it parses the extent lines with
  `vmdk::parse_descriptor_extents`, requires every extent to be
  `FLAT` or `SPARSE` with offset 0, and validates each extent path
  against the backing-file allowlist. The descriptor and its
  extents are then attached as one virtio-block device, the files
  laid end to end, and `ChainConfig` carries `format =
  VmdkDescriptor` and an extent table recording where each extent
  begins, how long its file is, how much of the disk it covers and
  whether it is flat or sparse. The guest reads through
  `qcow2::read_chain_virtual_cluster`, which finds the extent
  covering the wanted offset in that table. A descriptor may name
  at most 64 extents: that is the table's size, instar's own bound,
  and qemu-img has none. See [chain-config.md](/components/instar/chain-config/).

  A descriptor's text is also bounded, at 65536 bytes, and one longer
  than that is **refused with exit 1 rather than read as far as the
  bound**. qemu-img bounds its descriptor read too, at 1 MiB - 1
  (`vmdk_read_desc()`), but instar's bound is 16 times smaller, so
  instar either reads the descriptor qemu reads or refuses it: for a
  descriptor between the two bounds instar exits 1 where `qemu-img
  convert` converts, and past 1 MiB qemu reads a prefix of its own.
  Refusing is what makes that divergence loud, because an extent line
  beyond the bound would otherwise not be seen at all, and the image
  would be accepted and described as the extents before the cut --
  `convert` writing that much and exiting 0 while `qemu-img convert`
  wrote the whole disk. The bound is set so the 64-extent limit
  bites first: a split descriptor whose 64 extent names are single
  filenames at `NAME_MAX` is about 20 KB. Extent names may carry
  directory components, resolved against the descriptor's directory,
  so 64 names under a long relative prefix can still reach the cap
  and be refused where qemu-img converts -- it needs about 1 KB of
  path per extent, and the refusal is the safe direction either way.
  The five guards -- the comparison, its direction, the cap's own
  value, the refusal of a path that is not a regular file, and the byte
  read past the bound to tell "longer" from "exactly on it" -- are
  mutated by `tools/mutate/descriptor-bound.sh`.

  The host also reads the first 79 bytes of each *sparse* extent,
  for the grain size `info` reports as the image's and the extent's
  cluster size -- a descriptor is text and declares none of its own
  -- and for the length of metadata the header declares
  (`overheadSectors`). Attaching the descriptor refuses, with exit 1
  and the extent named, a sparse extent whose magic is not the VMDK4
  magic, whose header cannot be read or parsed, whose grain size is
  zero, or whose file is shorter than its metadata, which is the
  open-time refusal `qemu-img` makes of the same files. The length
  test compares whole sectors, so a file one byte into the last
  metadata sector is accepted, as `qemu-img` does (measured: an
  extent declaring 640 sectors is refused at 327,168 bytes and opens
  at 327,169). A file longer than its metadata needs is never an
  error. An extent file that is absent is reported as an extent
  file, not a backing file. `info` still describes an image whose
  sparse extent fails these tests, without a cluster size, and does
  not refuse it; `qemu-img info` refuses the same file, because its
  block layer opens the extents to describe them and instar resolves
  a descriptor without attaching one. That difference is deliberate
  here and is the only place these tests do not follow qemu-img.

  That is the one place chain discovery parses a binary format
  structure rather than descriptor text, so it is bounded on
  purpose (the in-place operations' header probes are the other
  host-side parses, listed in
  [ARCHITECTURE.md](https://github.com/shakenfist/instar/blob/develop/ARCHITECTURE.md#instars-approach)):
  a fixed-size stack array, `read_exact` so a short file is a failure
  rather than a partial parse, the VMDK4 magic checked before anything
  is decoded, a parser that is safe Rust over a slice, and a result
  that is only ever printed or compared with the file's length --
  never an offset or a length the host lays anything out with. Only a
  regular file is read, and the open carries `O_NONBLOCK`, so a path
  the descriptor named cannot block the host. The file type comes from
  an `fstat` of the descriptor the read uses, not from a `stat` of the
  path before it, so the file examined is the file read.
  `read_sparse_extent_header` in `src/vmm/src/chain.rs` is the whole
  of it.
  The record of this as a deviation from "all format parsing runs
  inside the guest" is in
  [security-audits.md](/components/instar/security-audits/#standing-security-properties).

  That header read is also where `info` gets each sparse extent's
  capacity. `info` reports that capacity as the extent's virtual size
  and sums the capacities for the image's, as `qemu-img info` does,
  rather than the span the descriptor line declares (issue #1116). The two
  are the same number in every image a well-formed writer produces
  and differ only through damage or hand-editing. Measured on
  qemu-img 10.0.13, halving extent 1's line in a 3 GiB split-sparse
  descriptor and leaving its header alone gives 3 GiB, with extents
  of 2 GiB and 1 GiB, from `qemu-img info`; the line would have
  given 2 GiB, 1 GiB each. A sparse extent whose header cannot be
  read keeps its line's span in `info`, as there is nothing else to
  report. The extent table the guest reads through still carries the
  line's span, so every operation that reads the image goes on
  refusing such an extent as `docs/convert.md` describes; `info` is
  the describing view, and does not say that the descriptor and the
  header disagree.
- **A flat descriptor with `parentFileNameHint=`** is followed as
  a backing chain: the hint is validated against the allowlist
  like any backing path, and chain discovery continues with the
  parent, whose device follows the descriptor's own. The extents
  take no device slots of their own, so there is nothing between
  the two.

`info`, `check`, `compare` and `convert` read all three. `check`
walks the grain metadata of every sparse extent, not only the first;
what it validates, and what its report does not say, is in
[check.md](/components/instar/check/#vmdk-validation). `map` and
`measure` refuse every descriptor-driven source; see
[map.md](/components/instar/map/#vmdk-multi-extent-sources-are-refused).

## Writing a multi-extent VMDK

**`create` and `convert` ask for one.** `instar create -o
subformat=twoGbMaxExtentFlat` writes a descriptor plus flat extents
entirely on the host, with no guest and no extent table, because a flat
extent's file is its sectors byte for byte. `instar create -o
subformat=twoGbMaxExtentSparse` is the first caller of the machinery
described in the rest of this section: the host lays out the extent
table, opens the extent files as one device, publishes the table, and
routes each guest write to the extent whose run contains it, and the
guest resolves each extent from that table and writes its header and
its two grain directories. `convert -O vmdk --subformat
twoGbMaxExtentFlat` runs the guest against a Raw target over the same
concatenated extent store, with the extent table published, so the only
thing the guest does not write is VMDK metadata, and
`--subformat twoGbMaxExtentSparse` drives the same extent table with a
per-extent writer that places grains the way qemu-img does, so the
output is byte-identical to qemu-img 10.0.13's apart from the
descriptor's length. Both write the descriptor last, refuse `-c` and
`--no-create`, and stop at 64 extents; both also refuse a LUKS input,
as does monolithicFlat. See
[convert.md](/components/instar/convert/#split-vmdk-output). `measure`
predicts both subformats as an output target.

The on-disk layout a sparse extent must have, identical across all 80
pinned qemu-img versions, is documented in
[vmdk-format.md](/components/instar/vmdk/vmdk-format/#sparse-extent-geometry), which is also
where the host's half of the table lives. `create`'s per-extent writer
is what that layout is for; the monolithic metadata planner still
refuses the subformat, because one of its plans describes one file and
a 64-extent image needs one per extent.

The design is one virtio-block device whose address space is its
extent files laid end to end. Each guest write goes to the extent file
whose reserved run contains it, and one that would span two of those
runs is refused rather than divided between their files. The
boundaries are published to the guest as an `OutputConfig` structure
at a fixed guest-physical address, holding up to `MAX_OUTPUT_EXTENTS`
entries.

Each entry states a **reserved length**, a budget for a file that
does not exist yet, rather than a measured length: an output extent's
file has not been created when the guest is told about it, and a
sparse extent's final length is not known until the guest has
finished writing it. A reserved length is a whole number of 512-byte
sectors, as every extent boundary on the read side is, because the
guest writes in sector units and a boundary inside a sector would
leave a sector of the device that no write could reach. That is the
table's own floor; the sector the host actually rounds to is the
output device's, which is larger, and
[vmdk-format.md](/components/instar/vmdk/vmdk-format/) states that rule where the host side
is described. A write that would run past an extent's reserved run is
**refused, never clamped and never allowed to spill**. Clamping would
report success for bytes it did not write; spilling would put them in
the next extent's file, producing a set of files that all exist with
plausible lengths and the wrong contents.

The output cap is `MAX_OUTPUT_EXTENTS`, the same number as the input
cap above and the same constant under another name. Both are the size
of one extent table, so anything instar writes can be read back by
instar. It is not a second, separate limit.

## References

- qemu source: `block/vmdk.c`
- VMware VDDK 5.0 Technical Note
