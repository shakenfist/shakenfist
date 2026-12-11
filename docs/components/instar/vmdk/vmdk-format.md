# VMDK Format Specification

VMware Virtual Machine Disk (VMDK) is a disk image format developed by VMware.
It supports multiple sub-formats with varying features.

## Overview

VMDK provides:
- Sparse allocation (only used clusters stored)
- Multiple extent files (split images)
- Compression (DEFLATE)
- Snapshots via delta disks
- Streaming format for OVF/OVA

**All multi-byte values are stored in Little Endian byte order.**

## Magic Numbers

| Magic | Value | Format |
|-------|-------|--------|
| VMDK3 | `0x434f5744` | "COWD" - VMFS sparse |
| VMDK4 | `0x564d444b` | "VMDK" - Standard sparse |
| SESparse | `0x00000000cafebabe` | SE Sparse constant header |
| SESparse Volatile | `0x00000000cafecafe` | SE Sparse volatile header |

## VMDK4 Header Structure (512 bytes)

```c
typedef struct VMDK4Header {
    uint32_t magic;              // 0x564d444b ("VMDK")
    uint32_t version;            // 1, 2, or 3
    uint32_t flags;              // Feature flags
    uint64_t capacity;           // Virtual disk size in sectors
    uint64_t granularity;        // Grain size in sectors
    uint64_t desc_offset;        // Descriptor offset (sectors)
    uint64_t desc_size;          // Descriptor size (sectors)
    uint32_t num_gtes_per_gt;    // Grain table entries per GT (512)
    uint64_t rgd_offset;         // Redundant grain directory offset
    uint64_t gd_offset;          // Grain directory offset
    uint64_t grain_offset;       // First grain data offset
    char filler[1];              // Padding
    char check_bytes[4];         // 0x0a, 0x20, 0x0d, 0x0a
    uint16_t compressAlgorithm;  // Compression type
} qemu_PACKED;
```

## VMDK3 Header Structure (40 bytes)

```c
typedef struct VMDK3Header {
    uint32_t version;
    uint32_t flags;
    uint32_t disk_sectors;       // Total disk sectors
    uint32_t granularity;        // Grain size in sectors
    uint32_t l1dir_offset;       // L1 directory offset (sectors)
    uint32_t l1dir_size;         // L1 directory size (entries)
    uint32_t file_sectors;       // File size in sectors
    uint32_t cylinders;          // CHS geometry
    uint32_t heads;
    uint32_t sectors_per_track;
} qemu_PACKED;
```

## Header Flags (VMDK4)

| Flag | Value | Description |
|------|-------|-------------|
| NL_DETECT | 1 << 0 | Newline detection enabled |
| RGD | 1 << 1 | Redundant grain directory present |
| ZERO_GRAIN | 1 << 2 | Zeroed-grain optimization |
| COMPRESS | 1 << 16 | Compression enabled |
| MARKER | 1 << 17 | Grain markers present |

## Compression

| Value | Algorithm |
|-------|-----------|
| 0 | None |
| 1 | DEFLATE (zlib) |

## Disk Types (createType)

| Type | Description |
|------|-------------|
| monolithicFlat | Single flat file |
| monolithicSparse | Single sparse file |
| twoGbMaxExtentFlat | Multiple flat files, max 2GB each |
| twoGbMaxExtentSparse | Multiple sparse files, max 2GB each |
| vmfs | VMFS flat extent |
| vmfsSparse | VMFS sparse (COWD) |
| streamOptimized | Compressed for streaming |
| seSparse | ESXi SE Sparse |

## Key Constants

```c
#define VMDK4_MAGIC             0x564d444b  // "VMDK"
#define VMDK3_MAGIC             0x434f5744  // "COWD"
#define VMDK4_GD_AT_END         0xffffffffffffffff
#define VMDK_GTE_ZEROED         0x00000001
#define VMDK4_COMPRESSION_DEFLATE  1

#define SECTOR_SIZE             512
#define DESC_SIZE               (20 * SECTOR_SIZE)  // 10,240 bytes
#define L2_CACHE_SIZE           16  // Cached grain tables
```

## Marker Types (StreamOptimized)

| Value | Type | Description |
|-------|------|-------------|
| 0 | END_OF_STREAM | End of file |
| 1 | GRAIN_TABLE | Grain table follows |
| 2 | GRAIN_DIRECTORY | Grain directory follows |
| 3 | FOOTER | Footer header follows |

## Size Limits

| Limit | Value |
|-------|-------|
| Max extent size | 2TB (4,294,967,296 sectors) |
| Split extent size | 2GB (for twoGbMaxExtent*) |
| Max L1 entries | 32,000,000 |

## File Layout Examples

### Monolithic Sparse

```
[Offset 0]        VMDK4_MAGIC + Header
[desc_offset]     Descriptor (text)
[rgd_offset]      Redundant Grain Directory
[gd_offset]       Grain Directory
[grain_offset]    Grain Data
```

### StreamOptimized

```
[Offset 0]        VMDK4_MAGIC + Header
[desc_offset]     Descriptor
[...]             Compressed Grains with Markers
[EOF - 1536]      Footer Marker
[EOF - 1024]      Footer Header (VMDK4_MAGIC + Header)
[EOF - 512]       End-of-Stream Marker
```

## Sparse extent geometry

Where the metadata of a sparse extent sits, as `qemu-img create` writes it.
Both of qemu's sparse subformats (`monolithicSparse` and
`twoGbMaxExtentSparse`) use this layout and set the `RGD` flag. instar's own
single-extent sparse writer does not yet produce it: it writes neither the
redundant directory nor any grain tables, which is a divergence a user can
hit today ([quirks.md](/components/instar/quirks/#vmdk-monolithicsparse-omits-the-redundant-grain-directory-and-both-copies-of-the-grain-tables),
#1082). The layout is identical
across all 80 pinned qemu-img versions, 6.0.0 through 10.2.0, and the grain
is 128 sectors (64 KiB) in every one; the descriptor text differs between
the two pin groups, the geometry does not.

```
[sector 0]        Header
[1 .. 20]         Descriptor
[rgd]             Redundant grain directory
[rgd_gt]          Redundant grain tables
[gd]              Primary grain directory
[gd_gt]           Primary grain tables
[overhead]        Grains (first grain, on a grain boundary)
```

With `C` the extent's capacity in sectors, `G` the grain size in sectors
and `E` the entries per grain table (512):

```
grains      = ceil(C / G)
ngt         = ceil(grains / E)          grain tables
dir_sectors = ceil(ngt * 4 / 512)
gt_sectors  = E * 4 / 512               4 at E = 512
rgd         = 21                        header field, every case measured
rgd_gt      = rgd + dir_sectors
gd          = rgd_gt + ngt * gt_sectors
gd_gt       = gd + dir_sectors
overhead    = round_up(gd_gt + ngt * gt_sectors, G)
```

| Capacity | `ngt` | `dir_sectors` | `rgd` | `rgd_gt` | `gd` | `gd_gt` | `overhead` |
|---|---|---|---|---|---|---|---|
| 1 MiB | 1 | 1 | 21 | 22 | 26 | 27 | 128 |
| 1 GiB | 32 | 1 | 21 | 22 | 150 | 151 | 384 |
| 2 GiB | 64 | 1 | 21 | 22 | 278 | 279 | 640 |

### Directory entries

Entries are 4-byte little-endian sector offsets. Each directory addresses
the grain tables that immediately follow *itself*, not the far copy:

```
entry[k] = D + dir_sectors + k * gt_sectors      D = the directory's own offset
```

So the two copies of one extent share no entry value (a 2 GiB extent has
redundant entries `22, 26, ..., 274` and primary entries `279, 283, ...,
531`). A directory occupies whole sectors, so it has more slots than the
extent has grain tables; the surplus slots are zero.

### Fresh extents

Nothing is allocated at create time, so every entry of every grain table of
a freshly created extent is zero. Only the directories are non-zero.

### Grain size

`qemu-img` exposes no grain or cluster size option for this format, so only
the 64 KiB grain has an oracle, although instar's planner accepts grains
from 4 KiB to 64 KiB.

## Multi-extent output: resolving a position in the guest

A multi-extent output (`twoGbMaxExtent*`) is one output device whose
address space is the extent files laid end to end. The host publishes
the layout to the guest as an `OutputConfig` table at
`OUTPUT_CONFIG_ADDR`, one `OutputExtent` entry per extent. The host
side of that, which lays out and writes the table and owns the extent
files, is described in
[the host-side section below](#multi-extent-output-the-host-side). No
operation asks for a multi-extent output yet, so nothing exercises
either side outside tests. Read-side extent handling is in
[vmdk-extents.md](/components/instar/vmdk/vmdk-extents/).

### Span versus reserved run

Each entry states two lengths, and they are not the same quantity:

* `virtual_span` is how many bytes of the **virtual disk** the extent
  covers. It is what the descriptor's extent line declares, in sectors,
  and the spans of successive extents sum to the image's capacity.
* `reserved_length` is how many bytes of the **output device's address
  space** the host set aside for the extent's file. It is a budget for a
  file that does not exist yet, not a measurement of one that does.

A flat extent's file is its sectors byte for byte, so its run is
naturally about its span. A sparse extent's file is not: it holds a
header, a grain directory and grain tables before any data, and then
only the grains that were actually allocated. A run legitimately
shorter than the span it covers (little data, many unallocated grains)
is therefore ordinary, and so is a run longer than the span (metadata
counted on top of the data). How the two relate depends on the sparse
geometry, which is not built yet, so no rule in `extents_are_sound`
relates them. The table's rules constrain each length on its own: the
runs must tile the device with no gaps or overlaps, each length must be
a whole number of sectors, and neither may be zero. The spans are not
checked for tiling because there is nothing they could disagree with:
an entry states no virtual offset, so the spans lie end to end by
construction, in the order the walk subtracts them.

Anything that reports a length, or that lays out a descriptor, must say
which of the two it means. Treating a ceiling as a measurement
produces an image with every file present and every length plausible
that holds the wrong bytes.

### Resolving a virtual offset

`OutputConfig::locate_virtual` takes an offset into the virtual disk
and returns an `OutputLocation`:

| Field | Meaning |
|-------|---------|
| `extent_index` | Which table entry covers the offset, in table order. |
| `extent` | The entry itself. |
| `within` | Bytes into that extent's **span**. Not an offset into the file. |
| `device_offset` | A device address: the entry's `device_offset` plus `within`, added once and checked. Whether it is *this byte's* address depends on the extent's kind — see below. |
| `remaining_in_span` | Span bytes left from the located byte, counting it, so never zero. One of the two bounds a write clamps to, so it stops at the extent boundary rather than straddling two files. |

`within` and `remaining_in_span` are in span terms; `device_offset` is
a device address. Two consequences a writer has to act on.

**`remaining_in_span` is not the whole bound.** It says nothing about
how much room the run has left, so where an extent's run is shorter
than its span, a write clamped to `remaining_in_span` alone runs past
the end of the run into the next extent's. A writer clamps to the
smaller of `remaining_in_span` and `reserved_length - within`, and
computes the second itself because no field carries it.
`locate_virtual` refuses a byte whose *start* is outside the run; the
length of a write is the caller's to bound.

**`device_offset` is the located byte's own address only for a
`FLAT` extent**, whose file is its sectors byte for byte, so that its
span offset is also its file offset. A `SPARSE` extent's file leads
with a header, a grain directory and grain tables, so a virtual byte's
position in it is the sparse geometry's to decide and diverges from its
span offset at the first byte. For such an extent `device_offset` is a
valid address inside the extent's run, but not where that byte's data
belongs. A sparse writer therefore takes the extent and its base from
a location and the file position from its own geometry, which is not
built yet: as it stands `locate_virtual` resolves a flat output
directly, and for a sparse one only names the extent. Tracked as
[#1036](https://github.com/shakenfist/instar/issues/1036).

It returns nothing, rather than a wrong answer, for three inputs:

* an offset at or past the end of the last span, which belongs to no
  extent rather than to the last one;
* a device address that would overflow, which is refused instead of
  wrapped back to the start of the device;
* a byte inside the span but past the end of the reserved run, because
  the address computed for it has left the run this extent was given.
  The table permits that shape, and for a flat extent it means the
  host reserved less than the extent's sectors need: instar
  disagreeing with itself (the host computed and published that
  layout), so a caller reports it as an internal inconsistency, not as
  bad input. For a sparse extent a run shorter than its span is
  ordinary, so most of such an extent's span is refused here — right
  about the address, and of no use to a sparse writer, per #1036
  above.

`OutputConfig::extent_of` is the same walk keyed the other way, from a
device address to the run containing it. For every byte the two name
the same extent.

### Gating the table before use

A guest calls `verify_output_config` once before trusting the table.
It returns the table, or nothing, and in the nothing case names the
reason through `debug_print`. It refuses, in this order:

1. no page published at all;
2. a page shorter than the `OutputConfig` structure;
3. a page this build does not read (wrong magic, version or count);
4. a table that is not what the host lays out (`extents_are_sound`);
5. a table reserving more bytes than the output device holds. The
   device's capacity is a sector count, so the comparison is made in
   bytes: capacity multiplied by sector size.

There is no per-operation error code for these refusals yet, because no
operation consumes the table.

## Multi-extent output: the host side

The host computes the extent table, writes it to the guest's
`OutputConfig` page, opens the extent files as one writable store, and
decides when a descriptor may be written. Nothing in an operation calls
any of this yet; it is covered by unit tests only.

### Laying out the table

Each requested extent states its virtual span and kind. The host reserves
a run for it by rounding the span up to the **output device's sector
size**, not to the ABI's 512 bytes, and lays the runs end to end from
device offset zero. The device sector size is 65536 by default. Rounding
to the device's sectors is what keeps every run boundary on a sector
boundary: the guest writes in whole device sectors, so a boundary inside
a sector would leave a sector no write could reach, because every write
covering it would span two runs. The layout refuses a zero span, a span
that is not whole 512-byte sectors, more extents than the table holds, and
a sector size that is not a whole number of 512-byte sectors. The page
writer refuses all of those again, plus a run or a device capacity that
is not whole device sectors and a reserved total larger than the device.
A total exactly equal to the capacity is accepted. The capacity is in
bytes, which is what the device is built with, since virtio advertises a
sector count rounded up and a capacity that is not whole sectors would
advertise a last sector the device only partly has.

The guest's `extents_are_sound` holds runs only to 512 bytes, so the
host rule is deliberately the stricter one.

A sparse extent reserves its span rounded up and **nothing more**. It
gets no room for its own header, grain directory or grain tables,
because how much a sparse extent needs is not decided anywhere yet.
That is why the layout takes a request structure rather than a pair of
numbers: the headroom will arrive as a field on `OutputExtentRequest`,
and no caller's call has to change shape for it. Until it does, a
sparse split output cannot be written, whatever the rest of this
section can do.

### Writing through the store

A writable multi-extent store is opened with one file per extent, each
extended to its reserved length at open, each created mode 0644 as
every other output file is. The open refuses a reserved run of no bytes
and one that is not whole 512-byte sectors -- the extent table's own
rules, applied here because a store outside them has an address space
no table the guest accepts could describe. A write is routed by device
offset to the single member whose run contains it. A write that begins in
no run, or that begins in one and ends in another, is refused rather than
clamped or divided: the guest has computed offsets that its own table says
are impossible, and dividing the write would hide that. A zero-length
write is accepted.

Once any write fails, the store refuses every later write and refuses to
be finalised. Finalising trims each member to its final length, syncs
every member, and returns a token, `FinalisedExtents`; after that the
store refuses further writes and a second finalise.

### Descriptor last

The descriptor of a split image is the only file that says what the
other files are, so it is written last, and only from the token above.
A failed extent write or a failed finalise issues no token, so no
descriptor exists, and what a failure leaves behind is a set of extent
files that nothing names rather than an image that is half there. The
descriptor builder additionally refuses a token that counts a different
number of extents from the descriptor it is building.

This is what lets `create`, which removes the files it made, and
`convert`, which keeps a partial output, each keep their own cleanup
policy safely. The type makes the token unforgeable but cannot make a
future function ask for one, so a descriptor written without going
through the token-taking builder is something review has to catch.

Before any member is opened, every derived path is checked, including that
none already exists, because opening a member extends it to its reserved
length and so destroys a longer file that was already there.

## References

- qemu source: `block/vmdk.c`
- VMware VDDK Technical Note 5.0
- See also: `vmdk-extents.md`, `vmdk-grain-tables.md`, `vmdk-compression.md`
