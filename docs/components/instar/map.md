# `instar map` — emit the allocation map of a disk image

`instar map` emits the allocation map of a disk image as a stream of
contiguous `(start, length, state)` extents covering
`[0, virtual_size)`, mirroring `qemu-img map`'s output. It is the
safe, sandboxed equivalent of `qemu-img map`, with byte-for-byte
output parity across the cross-version qemu-img baseline matrix
modulo a small number of documented divergences. Single-image v1;
backing-chain `depth` composition is deferred to a follow-up.

The image may be an `http://` or `https://` URL; see [remote-input.md](/components/instar/remote-input/).

The host renderer streams each extent to stdout as the in-guest
parser walks the source's allocation metadata — host memory stays
O(1) regardless of how fragmented the source is.

## Synopsis

```
instar map [OPTIONS] <INPUT>
```

Common options:

```
  -f, --format <FMT>              Source format override (usually auto-detected)
      --output <FORMAT>           human (default) | json
      --start-offset <OFFSET>     Emit extents starting at OFFSET bytes
      --max-length <LEN>          Stop emission at OFFSET + LEN bytes
      --sector-size <N>           Source sector size (default: 65536)
      --qemu-version <VERSION>    Emulate this qemu-img version's output
```

`--image-opts` is explicitly rejected; the positional `<INPUT>`
filename is the only supported source specification.

The full flag surface is reported by `instar map --help`.

## Output format

Both renderers consume the same in-guest extent stream and produce
output that matches `qemu-img map` byte-for-byte (modulo the
divergences below).

### Human (default)

```
$ instar map fragmented.qcow2
Offset          Length          Mapped to       File
0               0x10000         0x50000         fragmented.qcow2
0x80000         0x10000         0x60000         fragmented.qcow2
```

Four fixed-width 16-character columns plus a trailing filename
column. Only extents with `data: true` emit a row; holes and
zero-reading extents are elided, as `qemu-img map` elides them.
Offsets use lowercase `0x` hex, except a literal `0` for zero
values. The trailing newline after the last row matches qemu-img.

### JSON (`--output=json`)

```
$ instar map --output=json fragmented.qcow2
[{ "start": 0, "length": 65536, "depth": 0, "present": true, "zero": false, "data": true, "compressed": false, "offset": 327680},
{ "start": 65536, "length": 458752, "depth": 0, "present": false, "zero": true, "data": false, "compressed": false},
{ "start": 524288, "length": 65536, "depth": 0, "present": true, "zero": false, "data": true, "compressed": false, "offset": 393216},
{ "start": 589824, "length": 458752, "depth": 0, "present": false, "zero": true, "data": false, "compressed": false}]
```

One JSON object per extent, comma-separated, opened by `[` and
closed by `]\n`. Every extent — including holes — is emitted in
JSON mode. Field semantics:

| Field        | Meaning                                                   |
|--------------|-----------------------------------------------------------|
| `start`      | Virtual offset of the extent's first byte.                |
| `length`     | Extent length in bytes (never zero).                      |
| `depth`      | Backing-chain depth. Always `0` in v1.                    |
| `present`    | The extent is mapped to backing storage.                  |
| `zero`       | The extent reads as zero.                                 |
| `data`       | The extent contains data (not unconditional zero-fill).   |
| `compressed` | The extent is backed by a compressed cluster. Always `false` in v1 — see "Known divergences" below. |
| `offset`     | File offset of the extent's first byte. Emitted when the state names a host location (`data`, `zero-at` and `hole-at` below), and omitted (not `null`) otherwise, so a `present: false` extent can carry one. |

#### The `compressed` field is version-dependent

qemu-img added `compressed` in **8.2.0**; before that the key is absent
entirely rather than emitted as `false`. instar matches whichever
qemu-img it detects, so on Debian 12 (7.2) or Ubuntu 22.04 (6.2) the
output above has no `compressed` key at all:

```
$ instar map --output=json --qemu-version 8.1 fragmented.qcow2
[{ "start": 0, "length": 65536, "depth": 0, "present": true, "zero": false, "data": true, "offset": 327680},
{ "start": 65536, "length": 458752, "depth": 0, "present": false, "zero": true, "data": false}]
```

Use `--qemu-version` to emulate a specific version explicitly; without
it instar detects the installed qemu-img, exactly as `instar info`
does.

The parser emits one of five states per extent. The combination
`(present, zero, data)` and whether `offset` is emitted distinguish
them:

| State     | Meaning                                                    | `present` | `zero` | `data` | `offset` |
|-----------|------------------------------------------------------------|-----------|--------|--------|----------|
| `data`    | Backed by bytes in the source file                         | `true`    | `false`| `true` | yes      |
| `zero`    | Recorded as zero in the metadata                           | `true`    | `true` | `false`| no       |
| `zero-at` | As `zero`, but the metadata also names a host cluster      | `true`    | `true` | `false`| yes      |
| `hole`    | Unallocated                                                | `false`   | `true` | `false`| no       |
| `hole-at` | As `hole`, but the metadata names a host cluster the extent does not use | `false` | `true` | `false`| yes |

Only qcow2 produces `zero-at` and `hole-at`; they are qemu's
`ZERO_ALLOC` and `UNALLOCATED_ALLOC` subcluster types, for which
`qemu-img map` also prints an `offset`. The parser's state names are
`MapExtentState`'s variants in `src/shared/src/lib.rs` (`Data`,
`ZeroAllocated`, `ZeroAllocatedAt`, `Hole`, `HoleAt`), and the
sections below use them.

## Per-format extent classification

Each parser walks the format's on-disk allocation metadata and emits
one extent per coalesced run of same-state clusters. The canonical
implementation lives in `<format>::map_extents` in
`src/crates/<format>/src/lib.rs`.

### qcow2

L1 table → L2 tables walk. Each L2 entry, or with extended L2 each
run of same-typed subclusters, is classified by `subcluster_type()`,
the same transcription of qemu's `qcow2_get_subcluster_type` that the
read path uses, and maps to the state `qemu-img map` reports for that
type:

- `NORMAL`: `Data` at the host offset. With an external data file the
  offset is into the data file, and an entry of `QCOW_OFLAG_COPIED`
  at host offset 0 is a normal cluster at offset 0.
- `ZERO_ALLOC` (the standard-L2 `QCOW_OFLAG_ZERO` bit, or an
  extended-L2 zero bit, in an entry with a host offset):
  `ZeroAllocatedAt` the host offset.
- `ZERO_PLAIN` (the same without a host offset): `ZeroAllocated`.
- `UNALLOCATED_ALLOC` (extended L2 only: a subcluster with neither
  bitmap bit set, in an entry with a host offset): `HoleAt` the host
  offset.
- `UNALLOCATED_PLAIN` (no host offset): `Hole`.
- `COMPRESSED`: `Data` with the compressed-payload file offset (see
  the compressed-cluster divergence below).
- `INVALID`: refused; see "Refused qcow2 L2 entries" below.

With extended L2 a run's offset is the entry's host offset plus the
run's offset into the cluster. Consecutive same-state clusters merge
when their file offsets are contiguous, matching qemu-img.

### vmdk

Grain directory → grain table walk. Per grain-table entry:

- Allocated grain: `Data` with the grain's file offset.
- Zero-grain sentinel (`0xFFFFFFFE`), or `1` when the header sets
  the zeroed-grain flag: `ZeroAllocated`.
- Unallocated entry: `Hole`.

Single-extent monolithic layouts only — descriptor-driven
multi-extent sources are refused host-side (see below).

### vhd

BAT walk. Per BAT entry:

- `0xFFFFFFFF` (unallocated): `Hole`. Note: this is reported as a
  hole faithful to the on-disk BAT marker; qemu-img reports the
  same region as `ZeroAllocated`. See "Known divergences" below.
- Other entries: `Data` with the block's file offset.

Fixed-subformat VHDs emit one extent covering the virtual size.

### vhdx

BAT walk, skipping interleaved sector-bitmap entries by the
`chunk_ratio`. Per payload BAT entry:

- `PAYLOAD_BLOCK_FULLY_PRESENT`: `Data` with the block's file
  offset, refused instead if the offset is zero (the file identifier
  and headers live there) or the block's byte range overlaps any
  region the image's own region table declares, such as the BAT or
  metadata region. See "Malformed block tables" below.
- `PAYLOAD_BLOCK_PARTIALLY_PRESENT`: treated as `Data` (per-sector
  bitmap walk is future work; see below).
- `PAYLOAD_BLOCK_ZERO`: `ZeroAllocated`.
- `PAYLOAD_BLOCK_NOT_PRESENT` / `PAYLOAD_BLOCK_UNDEFINED` /
  `PAYLOAD_BLOCK_UNMAPPED`, and any reserved state: `Hole`.

### raw

Single fully-allocated extent covering the virtual size. The no_std
raw parser cannot call `SEEK_HOLE` from inside the guest, so on-disk
sparseness is not reflected (see below), and the virtual size the
extent covers is the virtio device's capacity rounded up to the input
sector size rather than the file's own length (see below as well).

## Malformed block tables

`map`'s VHDX and VHD walks refuse a block whose table entry names a
byte range that is the image's own structure, rather than reporting
it as `Data`. For VHDX that is file offset zero, where the file
identifier and headers live, or a range overlapping any region the
image's region table declares (the BAT region, the metadata region,
or one this build does not recognise); for VHD it is a BAT entry
whose block overlaps a region the image declares, which at an entry
of zero is the footer copy and the dynamic header. This is the same
test the guest chain walker already applies when reading such a block
for `convert`, `dd`, `compare`, `bench` and `rebase`; `map`'s own
whole-table walk did not apply it until recently, so it could report
a block one of those operations already refused to read:

```
map: source block table names a block inside the image's own
structure (at file offset zero, or overlapping a region the image
declares); the format is recognised, the image is malformed
```

Exit 1, the same as any other refused source. The format is
recognised and the image parsed far enough to walk its BAT, so the
message deliberately does not say "unrecognised" — that would send a
user hunting a format problem that is not there. A block declared
immediately past the last region in the table is unaffected and
still maps normally. See
[docs/format-internals.md § vhdx](/components/instar/format-internals/#vhdx) for the
predicate both the readers and this walk share.

The VHD half said `map: I/O failure walking the source` until
recently, which named the one thing that had not gone wrong: nothing
failed to read, and what was read disagrees with itself. The two
formats now answer alike.

## Refused qcow2 L2 entries

`map` refuses a qcow2 image whose L2 table holds an entry `qemu-img
map` fails on with `EIO`, rather than mapping it. There are two
kinds, and the message for each keeps qemu's wording:

- An entry `subcluster_type()` classifies as invalid: an extended-L2
  bitmap with an allocation bit set in an entry with no host cluster,
  or a subcluster both allocated and zero.

  ```
  map: Invalid cluster entry found at virtual offset 65536 (0x10000): corrupt qcow2 L2 entry
  ```

- In an image with an external data file, an entry that breaks one of
  qemu's data-file rules: a compressed entry, or one whose host cluster
  offset is not its guest cluster offset (qemu maps a data file one to
  one, and applies this to zero and unallocated entries that name a
  host cluster as well).

  ```
  map: Compressed cluster entry found in image with external data file at virtual offset N (0x...)
  map: External data file host cluster offset does not match guest cluster offset at virtual offset N (0x...)
  ```

- An entry that breaks one of qemu's two host-offset corruption rules,
  which apply to every qcow2 image rather than only to one with a data
  file: a host cluster offset that is not a multiple of the cluster
  size, or the all-zeroes flag in a v2 image, where the flag does not
  exist.

  ```
  map: Cluster allocation offset unaligned at virtual offset N (0x...)
  map: Zero cluster entry found in pre-v3 image at virtual offset N (0x...)
  ```

The offset is the virtual offset of the cluster the entry describes.
Exit 1; as on any other failure, the extents before the refused entry
stay on stdout. `measure` refuses the same entries, and the reading
operations refuse them when a read reaches one. See
[docs/quirks/image-structure.md § Invalid qcow2 subcluster entries are refused, as in qemu-img](/components/instar/quirks/image-structure/#invalid-qcow2-subcluster-entries-are-refused-as-in-qemu-img).

## An extent in an unrecognised state is refused

The guest names each extent's state, and the host renders only the
states it knows. An extent in any other state is refused rather than
printed as data:

```
map: the guest reported an extent at offset N in an unrecognised state 'S'; refusing to render it as data
```

Exit 1. As on any other failure, the extents before the refused one stay
on stdout, so in JSON mode the array is left unterminated: a consumer
must check the exit status before parsing.

## Known divergences from qemu-img

The divergences from `qemu-img map` are below (with the parity findings measured alongside them), each with its rationale
and future-work pointer. The canonical list of integration-test cases
skipped due to them is `KNOWN_MAP_DIVERGENCES` in `tests/test_map.py`.

### DMG sources are refused

A source whose final 512-byte window holds a koly trailer is refused
host-side before the guest starts, with `map: DMG source images are not
supported (use qemu-img map instead)`. `qemu-img map` also declines a DMG,
so this is a divergent refusal in message only. Only a local path is
probed; an `http(s)://` source still reaches the guest and is mapped as
raw. See [quirks/detection.md#dmg-in-the-in-place-ops-refused-on-content-1001](/components/instar/quirks/detection/#dmg-in-the-in-place-ops-refused-on-content-1001).

### Raw source sparseness is not detected

`qemu-img map` calls `lseek(SEEK_HOLE)` / `lseek(SEEK_DATA)`
on the underlying file for raw sources and reports the
sparse vs. dense regions as separate extents
(`present: true, zero: true, data: false` for the sparse
runs). instar's no_std raw walker has no syscall surface
inside the guest and reports one fully-allocated `data:
true` extent covering the file's own bytes -- plus, where
the file's length is not a whole sector, the padding to the
virtual size as a zero extent, which qemu-img reports too
(#907). A host-side `SEEK_HOLE` pre-pass that feeds an
extent list through `MapConfig` is tracked as future work.

### VHD unallocated blocks are reported as `present: false`

`qemu-img map` reports a dynamic VHD's unallocated BAT entries
(`0xFFFFFFFF`) as `present: true, zero: true, data: false` —
the same `ZeroAllocated` convention it applies to raw sparse
runs. instar's vhd walker reports them as `present: false,
zero: true, data: false` (`Hole`), faithful to the on-disk
BAT marker. Functionally equivalent for downstream consumers
that care only about which bytes contain data; visually
different in the `present` field. Tool authors comparing the two
binaries should prefer `data` and `zero` over `present` for
backwards-compatible behaviour. The `KNOWN_MAP_DIVERGENCES` (`hyperv-dynamic-vhd`,
`virtualpc-vhd`) and the differential fuzzer
(`MAP_FIELD_SKIPS` in `scripts/differential-fuzz.py`)
both skip the `present` field on vpc sources for this
reason.

### VHDX `PAYLOAD_BLOCK_PARTIALLY_PRESENT` is reported as `data: true`

`qemu-img map` walks the per-sector bitmap for partially-
present VHDX blocks and emits per-sector extents. instar's vhdx walker treats `PARTIALLY_PRESENT` as fully
present (same posture as `scan_allocation`) and reports
the entire block as one `data: true` extent. The
per-sector-bitmap walk is tracked as future work.

### VHDX blocks in a zero state are reported as `zero: true`

`qemu-img create -f vhdx -o block_state_zero=on` (the default)
leaves every payload BAT entry in `PAYLOAD_BLOCK_ZERO`, which
the VHDX specification says reads as zeros. instar's walker
reads the BAT and reports such an extent `zero: true, data:
false`; `qemu-img map --output=json` does not consult the BAT
state and reports the same extent as `data: true`. Both
statements are true of the same block — instar describes what
the block contains, qemu-img describes that the file has space
for it — so neither is being corrected. It is a `fixed`
subformat image where this is most visible, because the blocks
are there in full and still read as zeros.

Where the blocks genuinely hold data (`block_state_zero=off`
with content written into them) the two walkers agree that the
extent is data, and instar additionally reports the payload
block's offset in the file, which qemu-img leaves out of the
extent.

Both shapes are recorded in `KNOWN_MAP_DIVERGENCES`
(`vhdx-fixed-16M`, `vhdx-fixed-17M`,
`vhdx-dynamic-131041M-block-1M` for the first;
`vhdx-fixed-16M-bsz-off-data`, `vhdx-fixed-17M-bsz-off-data`
for the second), for `json` only: `qemu-img map` without
`--output=json` exits non-zero on these files ("File contains
external, encrypted or compressed clusters").

### VMDK multi-extent sources are refused

**This applies to `map` and `measure` only.** `qemu-img map`
reads the VMDK descriptor and walks the multi-extent layout.
instar's `map` and `measure` refuse a descriptor-driven source
(monolithicFlat or either `twoGbMaxExtent` subformat) in a
host-side pre-check, `peek_is_vmdk_descriptor`, before launching
the guest, pointing the user at `qemu-img` as the workaround. The
refusal is policy, not inability: the guest reads a descriptor
through the chain config's extent table for the commands that do
support it, and what these two would need is the walk each of them
uses instead -- `map`'s allocation walk and `measure`'s source
scanner -- neither of which has been taught that table. The
message names the descriptor rather than a subformat, because
every descriptor-driven source is refused. Other commands do read
these images:
`info`, `check`, `compare` and `convert` attach the descriptor
and its extents as one device and read through the extent table
in the chain config.

### VMDK extents instar refuses and qemu-img reads

This concerns the commands that read a descriptor, not `map`; see
[the `convert` divergence](/components/instar/convert/#vmdk-extents-instar-refuses-and-qemu-img-reads).

### qcow2 v3 standard-L2 `QCOW_OFLAG_ZERO` honoured (fixed)

**No divergence from qemu-img.** In qcow2 v3 (compat=1.1) images that
use *standard* L2 tables (8-byte entries, not extended L2), the
`QCOW_OFLAG_ZERO` bit (bit 0) on an L2 entry makes the cluster
`QCOW2_CLUSTER_ZERO_PLAIN` when `host_offset == 0` and
`QCOW2_CLUSTER_ZERO_ALLOC` when it is not. `qemu-img map` reports both
as `present: true, zero: true, data: false`, and prints an `"offset"`
for `ZERO_ALLOC` only (measured on qemu-img 10.0.13 with `qemu-io
write -z`).

instar's `classify_qcow2_l2_standard` takes the cluster type from the
same `subcluster_type()` classifier the read path uses, so it reports
a zero-flag entry as `zero` without a host offset and as `zero-at`,
carrying the `"offset"`, with one. The chain reader's `cluster_lookup`
returns `ClusterLookup::Zero` for both and zero-fills the cluster.
Extended-L2 zero bits go through the same classifier and map the same
way, and a subcluster with neither bitmap bit set in a cluster with a
host offset maps as `hole-at`, also carrying the `"offset"`, as
`qemu-img map` reports it. With an external data file, cluster 0
maps as data at offset 0.

`measure` does not count zero-flag clusters as allocated, matching
`qemu-img measure`.

### qcow2 compressed clusters report `compressed: false`

`qemu-img map` emits `compressed: true` for extents that
back compressed-cluster L2 entries. instar's qcow2
walker classifies compressed clusters as `Data` with the
compressed-payload file offset, but does not carry the
compressed bit through the FFI / protobuf path. The renderer emits `compressed: false` for every extent
unconditionally. Extending `MapExtentRecord` and
`MapExtentMessage` with a `compressed: bool` field is
tracked as future work; once landed, the differential
fuzzer will catch any remaining divergence on
compressed-cluster sources. The `file_offset` field for compressed
clusters also does not have the nb_sectors-1 bits stripped.

### Backing-chain `depth` is always 0 in v1

`qemu-img map` walks the backing chain when present and
emits a non-zero `depth` field in JSON output for extents
that resolve through a parent image. instar's walkers report the active layer only and refuse sources
that carry a backing/parent reference (qcow2
`backing_file_offset != 0`, vhd `disk_type ==
DISK_TYPE_DIFFERENCING`, vhdx `has_parent`). Chain
composition is tracked as a follow-up in
this page's [future-work list](#future-work), and by
[#641](https://github.com/shakenfist/instar/issues/641). Today the
`depth` JSON field is always `0`.

### `--image-opts` is rejected

`qemu-img map --image-opts driver=qcow2,file.filename=...`
accepts a descriptor-based source specification. instar does
not support this form and errors out before launching the
guest. Use the positional `FILENAME` argument instead.

### Window filter is byte-level, not cluster-aligned

`qemu-img map --start-offset=N --max-length=M` silently
clamps `--start-offset` to a cluster boundary on output
(the extent containing the offset is emitted in full
starting from the cluster boundary). instar's
`clip_to_window` operates at the byte level, which can
produce a leading partial extent that qemu-img would not.
Functionally equivalent for downstream consumers that
care about byte ranges; visually different in human
output.

### Trailing newline after JSON `]`

`qemu-img map --output=json` emits a single trailing
newline after the closing `]`. instar matches this
byte-for-byte. (An earlier draft of this page
incorrectly stated "no trailing newline" based on a
misread of `cat -A` output — `cat -A` places the `$`
end-of-line marker *before* each newline, including the
trailing one, which made the trailing newline easy to
miss in spot-check verification. The full baseline
sweep surfaced the discrepancy and corrected the
renderer.)

### Partial output on guest failure

The renderer writes the human header (or the JSON `[`)
before any `MapExtentMessage` arrives. If the guest fails
to start, or reports an error code mid-stream, the user
sees a partial table or an unclosed JSON array on stdout
plus a clear stderr message and a non-zero exit code.
JSON consumers should always check the process exit code
before parsing stdout. The trade-off keeps the streaming
path clean — the alternative (buffer everything host-side
until the success path is known) defeats the streaming
memory bound.

## Future work

- **Backing-chain `depth` composition.** v1 refuses chain sources;
  follow-up work feeds multiple parser iterators into a
  shadowing walker that emits the correct `depth` per extent. The
  protobuf already reserves the field.
- **Raw `SEEK_HOLE` / `SEEK_DATA` host-side prepass.** Same shape as
  the analogous `measure` follow-up: the VMM does the `lseek` scan
  before launching the guest and passes a precomputed sparse-extent
  list via `MapConfig`.
- **VHDX per-sector bitmap walk** for `PAYLOAD_BLOCK_PARTIALLY_PRESENT`.
- **VMDK multi-extent descriptor propagation** for descriptor-driven
  layouts.
- **qcow2 compressed-cluster sub-classification** — carry the
  compressed bit through the FFI and renderer; strip the
  `nb_sectors-1` bits from the file offset to match qemu-img's
  high-bit-set marker convention.
- **`-l SNAPSHOT` snapshot-targeted mapping** — reuses convert's
  snapshot machinery.
- **`--image-opts` parsing** — deferred until a real user requests
  it.

## Examples

Default human output:

```
instar map disk.qcow2
```

JSON for scripting:

```
instar map --output=json disk.qcow2
```

Window slice — emit only the extents covering bytes `[1 MiB, 5 MiB)`:

```
instar map --start-offset=1M --max-length=4M disk.qcow2
```

Format hint (skip auto-detection):

```
instar map -f vmdk disk.vmdk
```

Stream into `jq` to extract just the data extents:

```
instar map --output=json disk.qcow2 | jq '.[] | select(.data == true)'
```
