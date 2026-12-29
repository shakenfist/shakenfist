# Per-format implementation notes

What instar's parsers support for each disk image format, and the
deliberate limits. For the qemu-img parity comparison and the coverage
matrix, see [format-coverage.md](/components/instar/format-coverage/); for user-facing
reference, see the per-command pages listed in [index.md](/components/instar/index/).

## Format Support

**Measurable target formats**: raw, qcow2 (qemu-img-parity),
vmdk, vpc (VHD), vhdx (instar-only — qemu-img does not
implement `measure` for these targets).

**Creatable target formats**: raw (host-only —
`open + ftruncate + posix_fallocate`), qcow2 (qemu-img
info-equivalent modulo `refcount_bits` / `compat` / `zstd`
hardcodes), vmdk monolithicSparse + streamOptimized +
monolithicFlat (the last written on the host), vpc dynamic + fixed
(modulo CHS `virtual_size` rounding), vhdx dynamic + fixed.
Backing-file references supported on qcow2, vmdk, vpc, vhdx
(matches qemu-img's permission set). See
[docs/create.md](/components/instar/create/) for the user reference and
[docs/quirks.md](/components/instar/quirks/) for the documented writer
divergences.

## qcow2

QEMU Copy-On-Write version 2/3. Supported features:
- Sparse allocation with cluster sizes 512B-2MB (cluster_bits 9-21)
- Compression (zlib, zstd) for clusters up to 2MB
- Backing file chains (automatic flattening)
- Refcount widths: 1, 2, 4, 8, 16, 32, 64 bits
- Extended L2 entries (16-byte with subcluster bitmaps;
  full subcluster support — the bitmap is parsed for
  per-subcluster data reading: Normal, Zero, and
  Unallocated states; the read path narrows I/O for mixed-
  subcluster clusters when sector_size ≤ subcluster_size).
  Output with `--extended-l2` writes 16-byte L2 entries with
  `incompatible_features` bit 4 and per-subcluster sparse
  bitmaps (`compute_subcluster_bitmap()`).
- Incompatible feature bit validation
- External data files (metadata/data separation, chain discovery with allowlist)
- Legacy AES-128-CBC encryption (crypt_method=1) decryption via `--qcow2-password`
- LUKS-in-QCOW2 encryption (crypt_method=2) decryption via `--luks-passphrase`
- LUKS-encrypted output (crypt_method=2) via `--luks-encrypt-passphrase`
  (AES-256-XTS with PBKDF2-SHA256 key derivation, LUKS v1 headers)
- Snapshot table parsing, detection, and extraction via `--snapshot`

### qcow2 write infrastructure

In-place mutation of an existing qcow2 (used by `commit`, `rebase`
safe mode and `bench -w`) runs on two shared `no_std` crates: the
**`crates/qcow2-write`** planner (pure, I/O-free, address-free —
turns a write into a typed step program; handles the envelope,
classification, allocate-on-write and copy-on-write) and the
**`crates/qcow2-write-exec`** executor (the literal step interpreter
plus the byte-range/device layer). Refcount growth is split the same
way across each crate's `growth` module. The maintainer reference for
this machinery — the step-program ABI, the write envelope, COW, growth
and the crash-ordering contract — is
[docs/qcow2/qcow2-write-planner.md](/components/instar/qcow2/qcow2-write-planner/).

## raw

Simple byte-for-byte disk representation. No metadata, just data.

## vmdk

VMware Virtual Machine Disk. Supported sub-formats for input/output:
- monolithicSparse (input, output, check)
- streamOptimized (input, output with `-c`, check)
- monolithicFlat (input and output): two-file descriptor + flat extent.
  The VMM detects the descriptor prefix on the host, parses the
  extent line via `vmdk::parse_descriptor_extents`, validates
  the flat path against the backing-file allowlist, and attaches
  the descriptor and the flat extent as one virtio-block device.
  The chain config's extent table names the extent, and the guest
  reads through it. Output via `--subformat monolithicFlat`.
- twoGbMaxExtentFlat (input, `create` and `convert` output):
  multi-extent flat descriptors with multiple flat extent files. The
  descriptor and its extents are attached as one virtio-block device,
  and reads are dispatched to the correct extent from the chain
  config's extent table. `create` writes it on the host with no guest,
  since a flat extent's file is its sectors byte for byte; `convert`
  writes it too, as described in
  [convert.md](/components/instar/convert/#split-vmdk-output).
- twoGbMaxExtentSparse (input, `create` and `convert` output):
  multi-extent descriptors whose extents are sparse VMDKs, attached the
  same way; each extent keeps its own header, grain directory and grain
  tables. `create` writes it with the host cutting the extents,
  publishing an output extent table and writing the descriptor last,
  and the guest writing each extent's header and both grain
  directories; `convert` writes it too, as described in
  [convert.md](/components/instar/convert/#split-vmdk-output). Either split subformat is
  written as at most 64 extents, 128 GiB. The limit is instar's own:
  the guest's extent table is a fixed 64-entry array, and qemu-img has
  no such ceiling. Both split subformats' descriptors carry qemu's
  `ddb.*` lines, which the other subformats omit; see
  [create.md](/components/instar/create/#vmdk-descriptors-omit-qemus-ddb-lines).
- monolithicFlat with `parentFileNameHint=` (input): descriptors
  referencing a parent are followed as a backing chain, enabling
  flat images in overlay hierarchies.

The check operation performs full structural validation: grain directory
and grain table walk, grain offset bounds checking, compressed grain
marker validation (LBA consistency and compressed size bounds),
redundant grain directory (RGD) cross-check, overlap detection via
1-bit-per-grain bitmap, streamOptimized footer validation, fragmentation
measurement, and multi-extent detection.

## vhd

Microsoft Virtual Hard Disk. Supported sub-formats:
- Fixed (type 2): raw data with 512-byte footer appended
- Dynamic (type 3): BAT-based block allocation with 2 MiB blocks (input,
  output, check)

The check operation performs full structural validation: footer cookie
and checksum, format version and feature flag validation, dynamic header
cookie/checksum/version, BAT offset and entry bounds checking, overlap
detection via 1-bit-per-block bitmap, fragmentation tracking, fixed VHD
size validation, and footer copy consistency (start vs end of file).

Reads apply a placement rule to BAT entries, as the VHDX reader does
below. A block — its 512-byte sector bitmap followed by its payload — is
refused when its byte range overlaps a region the image declares for its
own metadata: the footer copy at offset 0, the dynamic header the footer
locates, the BAT the dynamic header locates, or -- in a differencing VHD
-- the platform data space of any sound parent locator the dynamic
header declares. A block laid over a locator served the parent's path to
the guest as payload, which `qemu-img convert` still does. A locator the
parse marks defective is not a region: nothing reads its bytes as a
locator, so there is no structure there to serve. The region guarded is the
declared platform data *space*, for any platform code, and the locator
parse does not bound that space against the image length: an image that
declares an implausible space has every block inside it refused, which is
deliberately the safe direction. All four BAT consumers
apply it, so `convert`, `dd`, `compare`, `bench` and `rebase` (through
`block_lookup` and `differencing_block_lookup`), `map` (`map_extents`)
and `measure` (`scan_allocation`) give one answer about one image rather
than three. A BAT entry of 0, for instance, puts a block's bitmap on the
footer copy and its payload on the dynamic header, and instar used to
serve the image's own `cxsparse` dynamic header to the guest as data.

This is deliberately stricter than qemu, which reads such a block out
(measured with qemu-img 10.0.13: `qemu-img convert` of a VHD whose first
BAT entry is 0 yields the image's own header bytes as guest payload). It
is the rule instar already applied to a VHD *locator*, whose data is
refused for overlapping the footer or the dynamic header, and to a VHDX
payload block; a VHD block is the one of the three that reaches the
guest as payload.

The trailing footer is not one of the regions: it is located by the
file's length rather than declared by the image, and the guest knows
that length only as a sector count rounded up past end-of-file, so a
range computed from it would refuse legitimate blocks in an image whose
sector size is above 512. Reads are bounded by the input capacity
regardless.

## vhdx

Microsoft VHDX Virtual Hard Disk v2 (Hyper-V). Supported:
- Dynamic VHDX: BAT-based block allocation (input, output, check)
- Fixed VHDX: every payload block present at a fixed offset (input,
  output, check)

The block size defaults from the virtual size, following qemu: 8 MiB at
or below 1 GiB, 16 MiB above 1 GiB, 32 MiB above 100 GiB and 64 MiB
above 32 TiB (see `default_block_size` in the vhdx crate). It can be set
explicitly to any power of two from 1 MiB to 256 MiB. The options for
creating, converting to and measuring each subformat are in
[docs/create.md](/components/instar/create/), [docs/convert.md](/components/instar/convert/) and
[docs/measure.md](/components/instar/measure/).

A fixed image has every payload BAT entry set to
`PAYLOAD_BLOCK_FULLY_PRESENT`, each pointing at its fixed offset, so the
file is laid out in full up front. All-zero blocks are left as holes so
the file stays sparse, and the file length is the start of the data
region plus the virtual size.

A dynamic image's file always covers the regions its own region table
declares. instar's dynamic writers pack payload from the end of the
metadata region, so an image with no payload block allocated -- an
all-zero or fully sparse source -- ends exactly there: 4,194,304 bytes
for the default layout. `create` has always done this; `convert` ended
after the metadata it had written instead, 917,504 bytes inside the
extent its own region table declared, until
[#883](https://github.com/shakenfist/instar/issues/883) was fixed.
Neither tool's validation catches such a file -- qemu validates BAT
entry offsets against the file length but not region-table extents, so
`qemu-img info` and `instar check` both accept it -- but a reader that
reads the region the image declares, rather than inferring it, gets a
short read.

**Divergence from qemu-img.** qemu truncates a dynamic file to
`fixed_data_start`, which is the end of the metadata region plus a 4 MiB
"buffer for future expansion" (`vhdx_create_bat`, `block/vhdx.c`, qemu
7.0.0), so a payload-free dynamic image qemu writes is 8,388,608 bytes
where instar's is 4,194,304. Both are well-formed: the extra 4 MiB is
space qemu reserves and nothing reads. instar's writers place payload at
the earlier offset, and `create` and `convert` agree with each other,
which is the property that matters.

VHDX uses CRC-32C (Castagnoli) checksums, GUID-identified metadata,
64-bit BAT entries with interleaved sector bitmap entries, and 1MB-aligned
structures. All on-disk fields are little-endian.

The metadata table must not declare two items that overlap each other
(SPEC(VHDX) 2.6.1.2: an item "MUST NOT overlap with any other region in
the file"), and an image whose table does is refused. Overlapping items
have no single meaning: which item's bytes a reader uses depends on the
reader, so the same file can describe two different disks. Neither
oracle refuses them — libvhdi reads a clean overlap of two items as a
sound image, and qemu-img cannot open a differencing VHDX at all — so
this rule follows the specification rather than an implementation. It
covers the items instar reads, each over the length the table declares
for it; items instar does not recognise, and a GUID listed twice, are
not checked.

A differencing image's parent locator is honoured only when its
`LocatorType` GUID is the one SPEC(VHDX) 2.6.2.6 defines, and only when
the locator item itself carries no structural defect. A locator
declaring any other type is a file stating that it is not a VHDX parent
locator, and instar used to read the parent path out of it anyway and
report it as the file `convert` would open; libvhdi refuses the whole
image for it ("unsupported type indicator"). instar reports no parent
instead, which every composing operation then refuses by name, as it
does for a differencing image with no parent behind it.

The check operation performs full structural validation: file identifier
signature check, dual header CRC-32C validation with active header
selection by sequence number, dirty log detection, region table 1 and 2
CRC-32C validation with cross-consistency check, GUID-based metadata
parsing, BAT entry validation (offset bounds, 1MB alignment, overlap
detection, state validation), and fragmentation tracking. A payload
block whose BAT entry names a byte range inside the image's own
declared regions, or file offset zero, is counted as a corruption
rather than validated as ordinary data — `check` tests this against
the same region table it parses for itself, independently of the
reads' version of the rule below.

Reads apply the same overlap rule, on every VHDX image rather than
only under `check` — "reads" meaning the guest chain walker,
`block_lookup` and `sector_bitmap_lookup`, which is what `convert`,
`dd`, `compare`, `bench` and `rebase` use, and `map` and `measure`'s
own whole-BAT walks, `map_extents` and `scan_allocation`, which apply
the identical predicate rather than a narrower one. A payload block, or
a differencing child's sector-bitmap block, is refused when its byte
range overlaps any entry in the region table — the BAT region, the
metadata region, or anything else the writer declared, recognised by
instar or not. A conforming writer never places payload on top of the
structures the image declares, so this costs a well-formed image
nothing; a malformed one is refused rather than read.

"Any entry" is any of the first eight, which is the same cap the region
scan itself uses; SPEC(VHDX) permits up to 2047 entries, and an image
declaring more has only its first eight checked. That cap is not
somewhere an image can hide a region instar relies on, because the same
scan is what locates the BAT and the metadata region: declare either
past the eighth entry and the image does not open at all. What a longer
table can keep out of the overlap test is an unrecognised region, whose
bytes instar never reads as structure. A BAT entry
naming file offset 0 is refused separately, because the file
identifier that lives there is fixed structure rather than a region
table entry and so overlaps nothing. A region entry whose
`offset + length` overflows 64 bits counts as overlapping every block,
which makes the whole image unreadable: an image that cannot say where
its own regions end cannot be used to bound anything.

## luks

LUKS encrypted containers (v1 and v2). The info operation parses:
- Version, cipher name, cipher mode, hash algorithm
- UUID, payload offset, master key length, active key slots
- LUKS v2: JSON metadata area for cipher/hash extraction

With `--luks-passphrase`, LUKS v1 and v2 containers are decrypted inside
the KVM guest using pure-Rust RustCrypto crates (software AES, no
hardware acceleration needed in bare-metal). Key derivation uses PBKDF2
(v1) or Argon2id (v2, requires `--max-guest-memory` for the 1GB+ working
memory). The decrypted first block is passed through format detection to
report the inner format and virtual size.

A container's virtual size is its payload: the file's length less the
header before it, rounded up to a whole 512-byte sector, which is what
`qemu-img info` reports. It is taken from the file's own length and not
from the device's capacity, which is that length rounded up to a whole
input sector -- a 64 KiB rounding that added 28 KiB of payload to every
LUKS image qemu-img writes, whose length is 36864 bytes past a sector
(issue #1150).

The convert operation supports decrypting native LUKS containers
(`--luks-passphrase`) and LUKS-in-QCOW2 images (crypt_method=2). Both
use AES-XTS-plain64 for payload decryption. Native LUKS containers
wrapping QCOW2 images are transparently handled: the convert operation
detects the inner QCOW2 format and wraps the CallTable I/O function
pointers to offset and decrypt reads, allowing the qcow2 crate to
process the inner image without modification. LUKS v2 containers
using Argon2id KDF require `--max-guest-memory` to allocate the
working memory needed for key derivation.

## vdi

VirtualBox Disk Image. Read-only input for convert / compare / dd /
bench (`src/crates/vdi/`), both
dynamic and static images. Key structures: a single header
(validated against qemu's 12 open-time rules) plus a flat block
map, walked with an allocation-order lookup through the standard
sector-cached read path. Discarded and unallocated block-map
entries read as zeros, and reads at or past device capacity
zero-fill rather than error, matching qemu's lack of length
validation. `check` still refuses VDI (exit 63); `map`, `measure`,
and `resize` are unchanged refusals. See
[docs/format-coverage.md](/components/instar/format-coverage/) and
[docs/quirks/vdi.md](/components/instar/quirks/vdi/) for the full parity and quirks
detail.

## parallels

Parallels disk images. Read-only input for convert / compare / dd /
bench (`src/crates/parallels/`),
both the legacy "WithoutFreeSpace" (v1) and "WithouFreSpacExt"
(v2/ext) magics. Key structures: a header (tracks, catalog/BAT
size, `ext_off`) plus a per-magic BAT (sector-valued under v1,
cluster-valued under v2), walked through the standard sector-cached
read path. BAT value 0 and offsets beyond BAT coverage read as
zeros; `ext_off != 0` is refused at init (a deliberate divergence —
instar does not parse the format extension). `check` still refuses
Parallels (exit 63); `map`, `measure`, and `resize` are unchanged
refusals. See [docs/format-coverage.md](/components/instar/format-coverage/)
and [docs/quirks/parallels.md](/components/instar/quirks/parallels/) for the full parity and
quirks detail.

## qcow1 (qcow)

QEMU's original copy-on-write format ("qcow", superseded by qcow2
but not formally deprecated by qemu). Read-only input for convert /
compare / dd / bench (`src/crates/qcow1/`), including backing chains and compressed clusters. Key
structures: a header plus two-level (L1/L2) block lookup, with
compressed clusters as raw DEFLATE (no zlib wrapper) — distinct
from qcow2's zlib-first decompression helper. QCOW1 is the first
non-QCOW2 backing format: unallocated clusters fall through to the
next chain device rather than zero-filling. `check` still refuses
QCOW1 (exit 63) — genuine parity, since qemu's own qcow driver also
refuses checks. `map` and `measure` stay refusals (a deliberate
divergence; qemu supports both on qcow1). See
[docs/format-coverage.md](/components/instar/format-coverage/) and
[docs/quirks/qcow1.md](/components/instar/quirks/qcow1/) for the full parity and quirks
detail.

## dmg

Apple UDIF disk image. Read-only input for convert / compare / dd /
bench (`src/crates/dmg/`). Key
structures: the koly trailer (shared trailer helpers), the
XML-plist or resource-fork chunk table, and per-sector chunk
lookup. Supports zlib, raw, zero and ignore chunks; ADC, bzip2,
LZFSE and zstd get a typed refusal (see `docs/quirks/dmg.md`).
The read-error model inverts the posture of every other format:
most malformed inputs are refused rather than best-effort parsed.
DMG is supported at any backing-chain position. `check` still
refuses DMG (exit 63), but the refusal reports format `"raw"`, not
`"dmg"`, matching qemu-img's passthrough divergence. See
[docs/format-coverage.md](/components/instar/format-coverage/) and
[docs/quirks/dmg.md](/components/instar/quirks/dmg/) for the full parity and quirks
detail.

