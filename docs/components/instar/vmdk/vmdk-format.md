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
`twoGbMaxExtentSparse`) use this layout and set the `RGD` flag. The layout
is identical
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

instar has two sparse writers and only one of them produces this layout.
Each extent of a `create -o subformat=twoGbMaxExtentSparse` image does:
it sets the `RGD` flag, places both directories where the formula above
says, and its file ends at the `overhead` the formula gives. The
single-extent writer behind `monolithicSparse` and `streamOptimized`
does not — it writes neither the redundant directory nor any grain
tables, which is a divergence a user can hit today
([create.md](/components/instar/create/#vmdk-monolithicsparse-omits-the-redundant-grain-directory-and-both-copies-of-the-grain-tables),
#1082).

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

**Neither writer writes those zeros, and nor does qemu-img.** The two
grain table regions, the extent's own 20-sector descriptor area and the
padding up to the first grain are left as holes, so three regions of a
fresh extent are written and no more: the header, the redundant
directory and the primary directory. instar's extents start as files
the host extended to their whole reserved run, so every byte of them
already reads as zero before the guest writes anything, and the host
trims each one back to its `overhead` afterwards.
`filefrag -v` on a 2 GiB extent `qemu-img` created reports exactly
three 4 KiB blocks, at the header, the redundant directory and the
primary directory, and `SEEK_DATA`/`SEEK_HOLE` agrees; a 2 GiB extent
of a `5G` image allocates 12,288 bytes either way, where writing the
table regions out would have allocated 262,144 bytes more per extent at
the default grain. Measured with qemu-img 10.0.13 on ext4 with 4 KiB
blocks — how a hole is accounted for is a property of the filesystem,
not of the format — and asserted as an equality between instar's
extents and `qemu-img`'s in
`tests/test_create_vmdk_split_sparse.py`, since a writer that filled
the tables with zeros would still have allocated less than the extent's
apparent length.

### Grain size

`qemu-img` exposes no grain or cluster size option for this format, so only
the 64 KiB grain has an oracle, although instar's planner accepts grains
from 4 KiB to 64 KiB and `create -o subformat=twoGbMaxExtentSparse`
accepts one. An image at a non-default grain is not therefore
instar-only: qemu-img 10.0.13 reports the grain as the image's cluster
size, checks it clean and converts it. That is one version and not the
80 the pins cover; see
[create.md](/components/instar/create/#vmdk-grain_size-is-instars-own-option-and-qemu-img-can-only-read-the-result).

## Multi-extent output: resolving a position in the guest

A multi-extent output (`twoGbMaxExtent*`) is one output device whose
address space is the extent files laid end to end. The host publishes
the layout to the guest as an `OutputConfig` table at
`OUTPUT_CONFIG_ADDR`, one `OutputExtent` entry per extent. The host
side of that, which lays out and writes the table and owns the extent
files, is described in
[the host-side section below](#multi-extent-output-the-host-side).
`create -o subformat=twoGbMaxExtentSparse` and `convert -O vmdk` with
either split subformat publish an output extent table (convert's flat
path publishes it against a Raw target); the in-place operations do
not, and `create -o subformat=twoGbMaxExtentFlat` writes its extents
on the host without a guest or a table. Read-side extent handling is in
[vmdk-extents.md](/components/instar/vmdk/vmdk-extents/).

### Span versus reserved run

Each entry states two lengths, and they are not the same quantity:

* `virtual_span` is how many bytes of the **virtual disk** the extent
  covers. It is what the descriptor's extent line declares, in sectors,
  and the spans of successive extents sum to the image's capacity.
* `reserved_length` is how many bytes of the **output device's address
  space** the host set aside for the extent's file. It is a budget for a
  file that does not exist yet, not a measurement of one that does.

A flat extent's file is its sectors byte for byte, so its run must
hold its span. A sparse extent's *file* may well end up shorter than
its span (little data, many unallocated grains), but its *run* is a
ceiling, so it has to hold the worst case: a header, a grain directory
and grain tables, and then every grain allocated. The rule is
`OutputExtent::run_holds`, which takes the metadata length from the
caller that computed the geometry and answers whether the run holds
that metadata as well as the whole span. The host reserves on exactly
that rule, and both sparse writers ask it before they write a byte,
refusing the whole output rather than the one extent.

`extents_are_sound` applies the same method with the metadata length
the table itself can vouch for: zero for a flat extent, so its run must
hold its span, and one sector for a sparse one, whose file has at least
a header in front of its grains. The exact sparse figure depends on the
grain size, which an entry does not carry and the `shared` crate cannot
compute -- it has no dependencies at all -- so the gate holds the floor
and the writers hold the rest
([#1036](https://github.com/shakenfist/instar/issues/1036)). The
table's other rules constrain each length separately: the runs must
tile the device with no gaps or overlaps, each length must be a whole
number of sectors, and neither may be zero. The spans are not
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
how much room the run has left. A table the gate accepts has no run
shorter than its span, but `locate_virtual` does not require that it
was gated, and on one that was not, a write clamped to
`remaining_in_span` alone runs past the end of the run into the next
extent's. A writer clamps to the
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
the table and the file position from its own geometry, and the only
sparse writer there is does not call `locate_virtual` at all: each
write it makes is addressed as the entry's own `device_offset` plus a
file offset the geometry gives. So `locate_virtual` resolves a flat
output directly, and for a sparse one only names the extent. The
mix-up it cannot catch is a span passed where a run was meant: both
are `u64` and are distinguished only by position.

It returns nothing, rather than a wrong answer, for three inputs:

* an offset at or past the end of the last span, which belongs to no
  extent rather than to the last one;
* a device address that would overflow, which is refused instead of
  wrapped back to the start of the device;
* a byte inside the span but past the end of the reserved run, because
  the address computed for it has left the run this extent was given.
  A gated table cannot have that shape, so it is reached only by a
  caller walking a table that was never checked; for a flat extent it
  means instar disagreeing with itself, and a caller reports it as an
  internal inconsistency, not as bad input.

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
5. a table reserving a run that is not a whole number of the **output
   device's** sectors. `extents_are_sound` holds a run to a whole
   512-byte VMDK sector, because that is the unit a descriptor states a
   span in, and it takes `&self` and so cannot ask the device how large
   its sectors are; the gate can, and a run boundary inside a device
   sector leaves a sector no write can reach, since every write
   covering it spans two runs and is refused. A device reporting a
   sector size of zero is refused here too, because no non-zero run is
   a multiple of zero.
6. a table reserving more bytes than the output device holds. The
   device's capacity is a sector count, so the comparison is made in
   bytes: capacity multiplied by sector size.

Every one of these is instar disagreeing with itself about a layout
instar computed, so a create reports them all as the one code
`CreateResult::ERROR_OUTPUT_CONFIG_UNSOUND`, which the host renders as
a line saying the fault is instar's and that no size or option the user
passed explains it. The message each refusal prints is the detail
`--verbose` shows a developer; the codes carry no payload, so the
rendered line cannot name which rule failed.

## Multi-extent output: the host side

The host computes the extent table, writes it to the guest's
`OutputConfig` page, opens the extent files as one writable store, and
decides when a descriptor may be written.
Its callers are `create -o subformat=twoGbMaxExtentSparse`, in
`src/vmm/src/vmdk_create.rs`, and `convert -O vmdk` with either split
subformat, in `src/vmm/src/vmdk_convert.rs`, which imports
`open_vmdk_split_extents` from the create module. `tests/test_create_vmdk_split_sparse.py`,
`tests/test_convert_vmdk_split_flat.py` and
`tests/test_convert_vmdk_split_sparse.py` are where the whole of it is
exercised end to end; the unit tests remain the only thing that reaches
the refusals a laid-out table makes unreachable.

### Laying out the table

Each requested extent states its virtual span, its kind, and the length
of the metadata its file needs in front of that span. The host reserves
a run for it by rounding span plus metadata up to the **output device's
sector size**, not to the ABI's 512 bytes, and lays the runs end to end
from device offset zero. The device sector size is whatever the
operation built its output device with: `create` forces 512 and refuses
any other `--sector-size`, so under the only caller there is the device
sector and the VMDK sector are the same 512 bytes and every run is
trivially whole device sectors. 65536 is `convert`'s
`--output-sector-size` default, which is where a device sector larger
than a VMDK sector will first arrive. Rounding
to the device's sectors is what keeps every run boundary on a sector
boundary: the guest writes in whole device sectors, so a boundary inside
a sector would leave a sector no write could reach, because every write
covering it would span two runs. The layout refuses an empty request
list, a zero span, a span
that is not whole 512-byte sectors, more extents than the table holds,
a sector size that is not a whole number of 512-byte sectors, and a
flat request that asks for metadata room, since a flat extent's file is
its span byte for byte. The page
writer refuses all of those again, plus a run or a device capacity that
is not whole device sectors and a reserved total larger than the device.
A total exactly equal to the capacity is accepted. The capacity is in
bytes, which is what the device is built with, since virtio advertises a
sector count rounded up and a capacity that is not whole sectors would
advertise a last sector the device only partly has.

The guest's `extents_are_sound` holds runs only to 512 bytes, so the
host rule is the stricter one; the gate that calls that predicate
applies the device's own sector size as well, so the guest arrives at
the same rule from the device rather than from the table.

### One value, not four

The layout hands back a single `OutputExtentTable` carrying the
extents, the capacity the output device must be built with, and the
sector size the runs were rounded to. Everything downstream reads that
one value: the page writer takes it, the store's member lengths come
from its own `members` method, and the split opener derives the image's
virtual size and checks the extent cutting it publishes against it.
No constructor outside the host's own unit tests takes the three parts
separately.

That is deliberate, and it is the whole of the type's purpose. These
used to be four independently supplied quantities -- the requests, the
sector size, the member lengths and the device's capacity -- and a
caller that computed any of them twice could open a store whose
boundaries were not the boundaries the guest resolves against. Both
halves would have been internally consistent, so neither the host's
routing nor the guest's gate could have noticed: the symptom would have
been a write landing in the wrong file and the operation reporting
success. A refusal the writer or the store constructor makes against a
run no extent table could describe is therefore now unreachable from a
laid-out table, and reachable only from a table a test assembles from
parts.

A sparse extent reserves **its span plus its metadata**, rounded up to
a whole device sector. The metadata length is a field on
`OutputExtentRequest`, which is why the layout takes a request
structure rather than a pair of numbers: the headroom arrived without
any caller's call changing shape. A flat extent states no metadata
length, and one that does is refused, because a flat extent's file
holds its span and nothing else.

How much a sparse extent needs is the geometry's answer, and it is the
same arithmetic that places the extent's four metadata regions: the
redundant grain directory, its grain tables, the primary directory and
its tables, rounded up to the next grain boundary. See
[the sparse extent geometry](#sparse-extent-geometry).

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

The final length may be stated or left to stand. A fresh sparse extent
*is* its metadata, because an empty image allocates no grain, so
`create` states each extent's `overhead` in bytes — a number it has
from the geometry before the guest runs, rather than one it measures
afterwards. Left at the run it was opened with, each extent of a split
sparse image would claim about 2.15 GB where `qemu-img`'s claims a few
hundred kilobytes, and the descriptor would name extents a thousand
times longer than qemu's.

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
